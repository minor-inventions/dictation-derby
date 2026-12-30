import AVFoundation
import AppKit
import DerbyCore

func simulate(_ apps: [Adapter], _ clips: [Clip]) throws -> Report {
  var trials = Array(repeating: [Trial](), count: apps.count)
  for (app, clip) in order(apps: apps.count, clips: clips.count) {
    guard try AVAudioPlayer(data: clips[clip].audio).duration > 0 else {
      throw Problem("Invalid WAV")
    }
    var observation = Observation(id: clips[clip].id)
    observation.stop(at: 1)
    observation.change("partial", at: 1.125)
    observation.change("simulated " + clips[clip].id, at: 1.25)
    guard let result = observation.result(at: 1.75) else { throw Problem("Simulation failed") }
    trials[app].append(result)
  }
  return Report(apps: apps, trials: trials, simulation: true)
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
      guard try AVAudioPlayer(data: clip.audio).duration > 0 else { throw Problem("Invalid WAV") }
    }
    try emit(["loopback": (try? route()) != nil, "posting": CGPreflightPostEventAccess()])
    return 0
  }
  let modes = ["--simulate", "--live", "--check", "--calibrate", "--guided-live"]
  guard args.count == 2, modes.contains(args[0]) else {
    throw Problem("Usage: derby-mac --doctor or " + modes.joined(separator: "|") + " config.json")
  }
  let mode = args[0]
  let data = try args[1] == "-" ? FileHandle.standardInput.readToEnd() ?? Data()
    : Data(contentsOf: URL(fileURLWithPath: args[1]))
  let apps = try Adapter.load(data)
  if mode == "--simulate" {
    try emit(simulate(apps, corpus(at: root)))
    return 0
  }
  guard !apps.contains(where: { $0.version.lowercased() == "example" }) else {
    throw Problem("Replace example app metadata with real versions. Run ./derby setup.")
  }
  if mode == "--check" { return 0 }
  let clips = try mode == "--calibrate" ? [] : corpus(at: root)
  let warmup = try mode == "--live" ? nil : calibrationClip(at: root)
  let device = try route()
  guard CGPreflightPostEventAccess() else {
    throw Problem("Shortcut posting unavailable. Run ./derby doctor to check permissions.")
  }
  let app = NSApplication.shared
  app.setActivationPolicy(.regular)
  let runner = Runner(apps: apps, clips: clips, warmup: warmup, routeID: device)
  runner.run()
  let session = runner.session
  if mode != "--calibrate" && (warmup == nil || session.calibrated) {
    try emit(Report(apps: apps, trials: session.trials, simulation: false, calibrated: session.calibrated))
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
    fputs("Derby: Invalid app configuration. Check NATIVE.md or run ./derby setup.\n", stderr)
    exit(2)
  } catch {
    fputs("Derby: \(error)\n", stderr)
    exit(2)
  }
}
