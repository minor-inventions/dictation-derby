import AVFoundation
import AppKit
import DerbyCore

private var now: Double { ProcessInfo.processInfo.systemUptime }

@MainActor
final class Runner: NSObject, NSApplicationDelegate, NSTextViewDelegate, NSWindowDelegate,
  AVAudioPlayerDelegate
{
  private let apps: [Adapter]
  private let clips: [Clip]
  private let routeID: AudioDeviceID
  private let warmup: Clip?
  private let race: Bool
  private var checkpoint: RaceCheckpoint?
  private var pauseRequested = false
  private var awaitingOperator = false
  private(set) var session: Session
  private var current: (app: Adapter, clip: Clip)? {
    switch session.step {
    case .calibrate(let app):
      return warmup.map { (apps[app], $0) }
    case .measure(let app, let clip):
      return (apps[app], clips[clip])
    default: return nil
    }
  }

  private let window = NSWindow(
    contentRect: NSRect(x: 0, y: 0, width: 610, height: 365),
    styleMask: [.titled, .closable], backing: .buffered, defer: false)
  private let title = NSTextField(labelWithString: "")
  private let status = NSTextField(labelWithString: "")
  private let field = NSTextView(frame: NSRect(x: 24, y: 92, width: 562, height: 174))
  private let button = NSButton()
  private let cancel = NSButton()
  private var player: AVAudioPlayer?
  private var shortcut: Shortcut?
  private var observation: Observation?
  private var timer: Timer?
  private var deadline: Double = 0
  private enum Phase { case ready, starting, playing, waiting, settling, finished }
  private var phase = Phase.ready

  init(
    apps: [Adapter], clips: [Clip], warmup: Clip?, routeID: AudioDeviceID, repeats: Int?,
    race: Bool
  ) {
    self.apps = apps
    self.clips = clips
    self.routeID = routeID
    self.warmup = warmup
    self.race = race
    session = Session(
      apps: apps.count, clips: clips.count, calibrate: warmup != nil, repeats: repeats)
    super.init()
  }

  func run() {
    NSApp.delegate = self
    // A bare AppKit executable has no Edit menu to dispatch Command-V.
    let menu = NSMenu()
    let appMenu = NSMenu()
    appMenu.addItem(
      withTitle: "Quit Derby", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
    menu.addItem(withTitle: "", action: nil, keyEquivalent: "").submenu = appMenu
    let edit = NSMenu(title: "Edit")
    edit.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
    edit.addItem(
      withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
    menu.addItem(withTitle: "", action: nil, keyEquivalent: "").submenu = edit
    NSApp.mainMenu = menu
    window.title = race ? "Dictation Derby • Supervised race" : "Dictation Derby"
    window.isReleasedWhenClosed = false
    window.delegate = self
    title.font = .systemFont(ofSize: 21, weight: .semibold)
    title.frame = NSRect(x: 24, y: 309, width: 562, height: 32)
    status.frame = NSRect(x: 24, y: 277, width: 562, height: 23)
    field.isRichText = false
    field.isAutomaticSpellingCorrectionEnabled = false
    field.isAutomaticTextReplacementEnabled = false
    field.isAutomaticQuoteSubstitutionEnabled = false
    field.isAutomaticDashSubstitutionEnabled = false
    field.isContinuousSpellCheckingEnabled = false
    field.isGrammarCheckingEnabled = false
    field.allowsUndo = false
    field.font = .systemFont(ofSize: 19)
    field.textContainerInset = NSSize(width: 12, height: 12)
    field.delegate = self
    button.title = "Run this clip"
    button.target = self
    button.action = #selector(begin)
    button.frame = NSRect(x: 400, y: 23, width: 186, height: 40)
    cancel.title = race ? "End race (Esc)" : "End run"
    cancel.target = self
    cancel.action = #selector(abortRun)
    cancel.frame = NSRect(x: 24, y: 23, width: 120, height: 40)
    var escapeMonitor: Any?
    if race {
      button.refusesFirstResponder = true
      cancel.refusesFirstResponder = true
      // Also catch Escape while the shortcut's modifier flags are active.
      escapeMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
        guard event.keyCode == 53 else { return event }
        self?.abortRun()
        return nil
      }
    }
    defer { if let escapeMonitor { NSEvent.removeMonitor(escapeMonitor) } }
    for view in [title, status, field, button, cancel] { window.contentView?.addSubview(view) }
    ready()
    window.center()
    window.makeKeyAndOrderFront(nil)
    NSApp.activate()
    NSApp.run()
  }

  private func ready() {
    phase = .ready
    field.isEditable = false
    button.isEnabled = true
    switch session.step {
    case .confirm(let app):
      title.stringValue = "Did " + apps[app].name + " insert this and stop?"
      status.stringValue = "Expect “Invite Nina Patel to lunch.” If the wrong app responded, end the run."
      button.title = "Confirm and continue"
    case .calibrate(let app):
      field.string = ""
      title.stringValue = "Calibrate " + apps[app].name + "  ·  unscored"
      status.stringValue = "Check the virtual input, watch this app start and stop, and keep focus here."
      button.title = "Play calibration"
    case .measure(let app, let clip):
      let round = session.repeats.map { "Round \(session.round)/\($0)  ·  " } ?? ""
      title.stringValue =
        "\(apps[app].name)  /  \(round)Clip \(clip + 1)  ·  \(session.remaining) left"
      if race {
        status.stringValue = "Watch every start and stop. Holds advance automatically. Esc ends the race."
        button.title = "Start race"
      } else {
        status.stringValue = "Check loopback and shortcut. Keep this window focused during playback."
        button.title = "Run this clip"
      }
    case .finished: stopSession()
    }
  }

  @objc private func begin() {
    guard phase == .ready else {
      guard race, session.calibrated, phase != .finished else { return }
      if awaitingOperator {
        settle(confirmed: true)
      } else {
        pauseRequested = true
        button.title = "Pause requested"
        button.isEnabled = false
      }
      return
    }
    if case .confirm = session.step {
      field.string = ""
      session.confirm()
      ready()
      return
    }
    guard let item = current else { return }
    do {
      guard CGPreflightPostEventAccess(), try route() == routeID else {
        return fail("Shortcut access or route changed")
      }
      let audio = try AVAudioPlayer(data: item.clip.verifiedAudio())
      audio.delegate = self
      guard audio.prepareToPlay() else { return fail("Audio unavailable") }
      player = audio
      field.string = ""
      field.isEditable = true
      guard window.makeFirstResponder(field), focused else { return fail("Editor lost focus") }
      let keys = try Shortcut(item.app)
      if race && session.calibrated {
        let toggle = item.app.gesture == "toggle"
        button.title = toggle ? "Wait for stop check" : "Pause after clip"
        button.isEnabled = !toggle && session.remaining > 1
      } else {
        button.isEnabled = false
      }
      observation = Observation(id: item.clip.id)
      shortcut = keys
      phase = .starting
      status.stringValue = "Starting dictation…"
      keys.start()
      deadline = now + 0.5
      timer = Timer.scheduledTimer(
        timeInterval: 0.01, target: self, selector: #selector(tick),
        userInfo: nil, repeats: true)
    } catch { fail("Could not prepare trial") }
  }

  private var focused: Bool { window.isKeyWindow && window.firstResponder === field }

  func textDidChange(_ notification: Notification) {
    if race && (phase == .settling || phase == .starting) {
      return fail("Unexpected text outside the scoring window")
    }
    observation?.change(field.string, at: now)
  }

  @objc private func tick() {
    guard focused else { return fail("Editor lost focus") }
    guard (try? route()) == routeID else { return fail("Audio route changed") }
    if race && !CGPreflightPostEventAccess() { return fail("Shortcut access lost") }
    switch phase {
    case .starting where race && !field.string.isEmpty:
      fail("Unexpected text before playback")
    case .starting where now >= deadline:
      phase = .playing
      status.stringValue = "Playing clip…"
      guard let player else { return fail("Audio unavailable") }
      deadline = now + max(15, player.duration + 5)
      if !player.play() { fail("Playback failed") }
    case .playing where now >= deadline:
      fail("Playback timeout")
    case .waiting:
      observation?.change(field.string, at: now)
      guard let trial = observation?.result(at: now) else { return }
      guard race, trial.status == "ok" else { return finish(trial) }
      // Calibration already has an explicit operator check for every gesture.
      let toggle = session.calibrated && current?.app.gesture == "toggle"
      checkpoint = RaceCheckpoint(trial, at: now, toggle: toggle)
      phase = .settling
      status.stringValue = "Checking for late changes… Watch the app and verify it stopped."
    case .settling:
      settle()
    default: break
    }
  }

  private func settle(confirmed: Bool = false) {
    guard phase == .settling, let checkpoint else { return }
    // A button event can arrive between timer checks.
    if confirmed && (!focused || (try? route()) != routeID || !CGPreflightPostEventAccess()) {
      return fail("Editor, route or shortcut access changed")
    }
    let decision = checkpoint.check(
      at: now, text: field.string, paused: pauseRequested, confirmed: confirmed)
    switch decision {
    case .waiting: break
    case .paused, .confirmStop:
      guard !awaitingOperator else { return }
      awaitingOperator = true
      button.isEnabled = true
      if case .confirmStop = decision {
        status.stringValue = "Did the toggle app stop? End the race if unsure."
        button.title = "Stopped — continue"
      } else {
        status.stringValue = "Paused. Check the app is idle. Keep the editor focused."
        button.title = "Resume race"
      }
    case .finish(let trial):
      finish(trial)
    }
  }

  func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) {
    guard player === self.player, phase == .playing else { return }
    guard flag, focused, (try? route()) == routeID else { return fail("Playback interrupted") }
    observation?.change(field.string, at: now)
    phase = .waiting
    observation?.stop(at: now)
    release()
    status.stringValue = "Waiting for stable text…"
  }

  private func release() {
    let keys = shortcut
    shortcut = nil
    keys?.stop()
  }

  private func fail(_ reason: String) {
    guard phase != .finished else { return }
    finish(Trial(id: current?.clip.id ?? "calibration", status: "error", reason: reason))
  }

  private func finish(_ trial: Trial) {
    let advance = race && session.calibrated && trial.status == "ok"
    phase = .finished
    checkpoint = nil
    pauseRequested = false
    awaitingOperator = false
    timer?.invalidate()
    timer = nil
    player?.stop()
    player = nil
    release()
    observation = nil
    session.record(trial)
    if trial.status != "ok" {
      fputs("Derby: " + (trial.reason ?? "No stable text. Check the app input and shortcut.") + "\n", stderr)
    }
    ready()
    if advance, case .measure = session.step { begin() }
  }

  private func stopSession() {
    phase = .finished
    NSApp.stop(nil)
    if let wake = NSEvent.otherEvent(
      with: .applicationDefined, location: .zero, modifierFlags: [],
      timestamp: now, windowNumber: 0, context: nil, subtype: 0, data1: 0, data2: 0)
    {
      NSApp.postEvent(wake, atStart: true)
    }
  }

  func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
    abortRun()
    return .terminateCancel
  }

  @objc private func abortRun() {
    // Cancelling before Start race should leave every scored trial unattempted.
    if race && session.calibrated && phase == .ready { return stopSession() }
    fail("Operator cancelled")
  }
  func windowWillClose(_ notification: Notification) { abortRun() }
  func windowDidResignKey(_ notification: Notification) {
    if phase != .ready && phase != .finished { fail("Window lost focus") }
  }
}
