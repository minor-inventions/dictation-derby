import CryptoKit
import XCTest
@testable import DerbyCore

final class SuiteTests: XCTestCase {
  private let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
    .deletingLastPathComponent().deletingLastPathComponent()

  private func hash(_ data: Data) -> String {
    SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
  }

  private func suite(
    _ name: String, _ digest: String, directory: String = "/", repeats: Int = 1,
    live: Bool = false, permission: Any? = nil
  ) throws -> Suite {
    let apps = try Data(contentsOf: root.appendingPathComponent("native.example.json"))
    var fields: [String: Any] = [
      "apps": try JSONSerialization.jsonObject(with: apps),
      "protocol": name, "manifest": digest, "directory": directory, "repeats": repeats,
    ]
    fields["allowHumanAudio"] = permission
    return try Suite(data: JSONSerialization.data(withJSONObject: fields), root: root, live: live)
  }

  func testRepeatScheduleAfterOneWarmupPerApp() throws {
    var session = Session(apps: 3, clips: 2, calibrate: true, repeats: 3)
    for app in 0..<3 {
      XCTAssertEqual(session.step, .calibrate(app))
      session.record(Trial(id: "warmup", status: "ok"))
      session.confirm()
    }
    let expected = [[0, 1, 2, 1, 2, 0], [1, 2, 0, 2, 0, 1], [2, 0, 1, 0, 1, 2]]
    for (round, apps) in expected.enumerated() {
      for (i, app) in apps.enumerated() {
        XCTAssertEqual(session.round, round + 1)
        XCTAssertEqual(session.remaining, 18 - round * 6 - i)
        XCTAssertEqual(session.step, .measure(app, i / 3))
        session.record(Trial(id: String(i / 3), status: "ok"))
      }
    }
    XCTAssertEqual(session.remaining, 0)
    XCTAssertTrue(session.complete)
    for trials in session.trials {
      XCTAssertEqual(trials.map(\.id), ["0", "1", "0", "1", "0", "1"])
      XCTAssertEqual(trials.map(\.repeat), [1, 1, 2, 2, 3, 3])
    }
  }

  func testCancellationAtRoundBoundaryPreservesOnlyAttemptedTrials() throws {
    let input = try suite("v1", manifest, repeats: 2)
    var session = Session(apps: 2, clips: 6, calibrate: false, repeats: input.repeats)
    for (_, clip) in order(apps: 2, clips: 6) {
      session.record(Trial(id: input.clips[clip].id, status: "ok"))
    }
    XCTAssertEqual(session.step, .measure(1, 0))
    session.record(Trial(id: "plain", status: "error", reason: "Operator cancelled"))
    XCTAssertEqual(session.step, .finished)
    XCTAssertFalse(session.complete)
    XCTAssertEqual(session.trials.map(\.count), [6, 7])
    let report = Report(apps: input.apps, trials: session.trials, simulation: false, suite: input)
    let raw = try JSONEncoder().encode(report)
    let json = try XCTUnwrap(JSONSerialization.jsonObject(with: raw) as? [String: Any])
    XCTAssertEqual(json["repeats"] as? Int, 2)
    let entries = try XCTUnwrap(json["reports"] as? [[String: Any]])
    let trials = try XCTUnwrap(entries[1]["trials"] as? [[String: Any]])
    XCTAssertEqual(trials.last?["repeat"] as? Int, 2)
    XCTAssertEqual(trials.last?["status"] as? String, "error")
    XCTAssertNil(trials.last?["text"])
  }

  func testLegacyReportHasNoRepeatKeys() throws {
    let input = try suite("v1", manifest)
    var session = Session(apps: 2, clips: 6, calibrate: false)
    session.record(Trial(id: "plain", status: "ok"))
    let result = Report(apps: input.apps, trials: session.trials, simulation: true)
    let raw = try JSONEncoder().encode(result)
    XCTAssertFalse(String(decoding: raw, as: UTF8.self).contains("repeat"))
    XCTAssertEqual(result.runner, "derby-mac-2")
  }

  func testPinnedSuitesAndRepeatBounds() throws {
    XCTAssertThrowsError(try suite("v1", "wrong"))
    XCTAssertThrowsError(try suite("v1", manifest, repeats: 0))
    XCTAssertThrowsError(try suite("v1", manifest, repeats: 11))
    XCTAssertThrowsError(try suite("other", manifest))
    let dir = root.appendingPathComponent("suites/developer-v1")
    let input = try suite("developer-v1", Suite.developerManifest, directory: dir.path, repeats: 10)
    XCTAssertEqual(input.clips.count, 16)
    try input.preflight { XCTAssertFalse($0.isEmpty) }
    XCTAssertTrue(input.clips.allSatisfy { $0.audio.isEmpty })
    let result = Report(apps: input.apps, trials: [[], []], simulation: true, suite: input)
    XCTAssertEqual(result.protocol, "developer-v1")
    XCTAssertEqual(result.manifest, Suite.developerManifest)
    XCTAssertEqual(result.runner, "derby-mac-3")
  }

  func testHumanOptInAndAudioRecheck() throws {
    let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: dir) }
    let audio = try corpus(at: root)[0].audio
    let wav = dir.appendingPathComponent("clip-001.wav")
    try audio.write(to: wav)
    let row = ["id": "clip-001", "audio": "clip-001.wav", "sha256": hash(audio)]
    func write(_ rows: [[String: String]]) throws -> String {
      let data = try JSONSerialization.data(withJSONObject: rows)
      try data.write(to: dir.appendingPathComponent("manifest.json"))
      return hash(data)
    }
    let digest = try write([row])
    XCTAssertThrowsError(try suite("developer-v1", digest, directory: dir.path, live: true))
    XCTAssertThrowsError(try suite("human-v1", "wrong", directory: dir.path))
    XCTAssertThrowsError(try suite("human-v1", digest, directory: dir.path, live: true))
    for denied: Any in [false, "true", 1] {
      XCTAssertThrowsError(try suite("human-v1", digest, directory: dir.path, live: true,
                                     permission: denied))
    }
    let input = try suite("human-v1", digest, directory: dir.path, live: true, permission: true)
    try input.preflight { XCTAssertEqual($0, audio) }
    try Data([1]).write(to: wav)
    XCTAssertThrowsError(try input.clips[0].verifiedAudio())
    XCTAssertThrowsError(try input.preflight { _ in })
    try FileManager.default.removeItem(at: wav)
    try FileManager.default.createSymbolicLink(
      at: wav, withDestinationURL: root.appendingPathComponent("clips/plain.wav"))
    XCTAssertThrowsError(try input.preflight { _ in })

    for invalid in [[], [row, row], [row.merging(["audio": "../clip-001.wav"]) { _, v in v }],
                    [["id": "../escape", "audio": "../escape.wav", "sha256": hash(audio)]]] {
      let invalidDigest = try write(invalid)
      XCTAssertThrowsError(try suite("human-v1", invalidDigest, directory: dir.path))
    }
  }
}
