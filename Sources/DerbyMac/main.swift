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

MainActor.assumeIsolated {
  do {
    let args = CommandLine.arguments
    guard args.count == 3, ["--simulate", "--live"].contains(args[1]) else {
      throw Problem("Usage: derby-mac --simulate|--live config.json (from the Derby root)")
    }
    let apps = try Adapter.load(Data(contentsOf: URL(fileURLWithPath: args[2])))
    let clips = try corpus(at: URL(fileURLWithPath: FileManager.default.currentDirectoryPath))
    let report: Report
    var complete = true
    if args[1] == "--simulate" {
      report = try simulate(apps, clips)
    } else {
      guard !apps.contains(where: { $0.version == "example" }) else {
        throw Problem("Replace example app metadata before a live run.")
      }
      let device = try route()
      guard CGPreflightPostEventAccess() else { throw Problem("Shortcut posting unavailable") }
      let app = NSApplication.shared
      app.setActivationPolicy(.regular)
      let runner = Runner(apps: apps, clips: clips, routeID: device)
      runner.run()
      report = Report(apps: apps, trials: runner.trials, simulation: false)
      complete = runner.complete
    }
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
    FileHandle.standardOutput.write(try encoder.encode(report))
    if !complete {
      fputs("Run incomplete. Verify recording stopped before continuing.\n", stderr)
      exit(1)
    }
  } catch {
    fputs("Derby: \(error)\n", stderr)
    exit(2)
  }
}
