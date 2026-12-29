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
  private var queue: [(app: Int, clip: Int)]
  private(set) var trials: [[Trial]]
  private(set) var complete = false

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
  private enum Phase { case ready, starting, playing, waiting, finished }
  private var phase = Phase.ready

  init(apps: [Adapter], clips: [Clip], routeID: AudioDeviceID) {
    self.apps = apps
    self.clips = clips
    self.routeID = routeID
    queue = order(apps: apps.count, clips: clips.count)
    trials = Array(repeating: [], count: apps.count)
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
    window.title = "Dictation Derby"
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
    cancel.title = "End run"
    cancel.target = self
    cancel.action = #selector(abortRun)
    cancel.frame = NSRect(x: 24, y: 23, width: 120, height: 40)
    for view in [title, status, field, button, cancel] { window.contentView?.addSubview(view) }
    ready()
    window.center()
    window.makeKeyAndOrderFront(nil)
    NSApp.activate()
    NSApp.run()
  }

  private func ready() {
    phase = .ready
    let item = queue[0]
    let app = apps[item.app]
    title.stringValue = "\(app.name)   /   \(clips[item.clip].id)   ·   \(queue.count) left"
    status.stringValue = "Check loopback and shortcut. Keep this window focused during playback."
    field.isEditable = false
    button.isEnabled = true
  }

  @objc private func begin() {
    guard phase == .ready else { return }
    let item = queue[0]
    do {
      guard CGPreflightPostEventAccess(), try route() == routeID else {
        return fail("Shortcut access or route changed")
      }
      let audio = try AVAudioPlayer(data: clips[item.clip].audio)
      audio.delegate = self
      guard audio.prepareToPlay() else { return fail("Audio unavailable") }
      player = audio
      field.string = ""
      field.isEditable = true
      guard window.makeFirstResponder(field), focused else { return fail("Editor lost focus") }
      let keys = try Shortcut(apps[item.app])
      button.isEnabled = false
      observation = Observation(id: clips[item.clip].id)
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
    observation?.change(field.string, at: now)
  }

  @objc private func tick() {
    guard focused else { return fail("Editor lost focus") }
    guard (try? route()) == routeID else { return fail("Audio route changed") }
    switch phase {
    case .starting where now >= deadline:
      phase = .playing
      status.stringValue = "Playing synthetic clip…"
      deadline = now + 15
      if player?.play() != true { fail("Playback failed") }
    case .playing where now >= deadline:
      fail("Playback timeout")
    case .waiting:
      observation?.change(field.string, at: now)
      if let trial = observation?.result(at: now) { finish(trial) }
    default: break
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
    finish(Trial(id: clips[queue[0].clip].id, status: "error", reason: reason))
  }

  private func finish(_ trial: Trial) {
    phase = .finished
    timer?.invalidate()
    timer = nil
    player?.stop()
    player = nil
    release()
    observation = nil
    trials[queue.removeFirst().app].append(trial)
    if trial.status == "ok" && !queue.isEmpty { return ready() }
    complete = trial.status == "ok" && queue.isEmpty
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

  @objc private func abortRun() { fail("Operator cancelled") }
  func windowWillClose(_ notification: Notification) { abortRun() }
  func windowDidResignKey(_ notification: Notification) {
    if phase != .ready && phase != .finished { fail("Window lost focus") }
  }
}
