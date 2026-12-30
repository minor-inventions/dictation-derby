import AVFoundation
import AppKit
import DerbyCore

func checkAudio(_ data: Data) throws {
  guard let audio = try? AVAudioPlayer(data: data), audio.duration > 0, audio.duration <= 120,
    audio.numberOfChannels == 1, (8000...48000).contains(audio.format.sampleRate)
  else {
    throw Problem("Expected decodable mono WAV audio at 8–48 kHz up to 120 seconds.")
  }
}

func simulate(_ apps: [Adapter], _ clips: [Clip], suite: Suite?) throws -> Report {
  var session = Session(
    apps: apps.count, clips: clips.count, calibrate: false, repeats: suite?.repeats)
  while case .measure(_, let clip) = session.step {
    var observation = Observation(id: clips[clip].id)
    observation.stop(at: 1)
    observation.change("partial", at: 1.125)
    observation.change("simulated " + clips[clip].id, at: 1.25)
    guard let result = observation.result(at: 1.75) else { throw Problem("Simulation failed") }
    session.record(result)
  }
  return Report(apps: apps, trials: session.trials, simulation: true, suite: suite)
}

func emit<T: Encodable>(_ value: T) throws {
  let encoder = JSONEncoder()
  encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
  FileHandle.standardOutput.write(try encoder.encode(value))
}

@MainActor
func run(_ args: [String]) throws -> Int32 {
  let root = URL(fileURLWithPath: FileManager.default.currentDirectoryPath)
  if args == ["--doctor"] {
    let audio = try corpus(at: root) + [calibrationClip(at: root)]
    for clip in audio {
      try checkAudio(clip.audio)
    }
    try emit(["loopback": (try? route()) != nil, "posting": CGPreflightPostEventAccess()])
    return 0
  }
  let suiteModes = ["--simulate-suite", "--guided-suite"]
  let modes = suiteModes + ["--simulate", "--live", "--check", "--calibrate", "--guided-live"]
  guard args.count == 2, modes.contains(args[0]) else {
    throw Problem("Usage: derby-mac --doctor or " + modes.joined(separator: "|") + " config.json")
  }
  let mode = args[0]
  let data = try args[1] == "-" ? FileHandle.standardInput.readToEnd() ?? Data()
    : Data(contentsOf: URL(fileURLWithPath: args[1]))
  let suite = try suiteModes.contains(mode)
    ? Suite(data: data, root: root, live: mode == "--guided-suite") : nil
  let apps = try suite?.apps ?? Adapter.load(data)
  let simulation = mode == "--simulate" || mode == "--simulate-suite"
  if !simulation && apps.contains(where: { $0.version.lowercased() == "example" }) {
    throw Problem("Replace example app metadata with real versions. Run ./derby setup.")
  }
  if mode == "--check" { return 0 }
  let clips = try mode == "--calibrate" ? [] : suite?.clips ?? corpus(at: root)
  try suite?.preflight(checkAudio)
  if simulation {
    if suite == nil {
      for clip in clips { try checkAudio(clip.audio) }
    }
    try emit(simulate(apps, clips, suite: suite))
    return 0
  }
  let warmup = try mode == "--live" ? nil : calibrationClip(at: root)
  let device = try route()
  guard CGPreflightPostEventAccess() else {
    throw Problem("Shortcut posting unavailable. Run ./derby doctor to check permissions.")
  }
  let app = NSApplication.shared
  app.setActivationPolicy(.regular)
  let runner = Runner(
    apps: apps, clips: clips, warmup: warmup, routeID: device, repeats: suite?.repeats)
  runner.run()
  let session = runner.session
  if mode != "--calibrate" && (warmup == nil || session.calibrated) {
    try emit(Report(
      apps: apps, trials: session.trials, simulation: false, calibrated: session.calibrated,
      suite: suite))
  }
  if !session.complete {
    fputs("Run incomplete. Verify recording stopped before continuing.\n", stderr)
    return 1
  }
  return 0
}

MainActor.assumeIsolated {
  do {
    exit(try run(Array(CommandLine.arguments.dropFirst())))
  } catch is DecodingError {
    fputs("Derby: Invalid configuration or suite manifest. Check the supplied fields.\n", stderr)
    exit(2)
  } catch {
    fputs("Derby: \(error)\n", stderr)
    exit(2)
  }
}
