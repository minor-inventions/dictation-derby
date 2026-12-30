import XCTest
@testable import DerbyCore

final class RaceTests: XCTestCase {
  private let done = Trial(id: "plain", status: "ok", text: "Café", wait: 300, first: 100)

  func testHoldWaitsWithoutInflatingObservedLatency() {
    let checkpoint = RaceCheckpoint(done, at: 2, toggle: false)
    guard case .waiting = checkpoint.check(at: 3.49, text: "Café", paused: false, confirmed: true)
    else { return XCTFail("A button event must not bypass the cooldown") }
    guard case .finish(let trial) = checkpoint.check(at: 3.5, text: "Café", paused: false)
    else { return XCTFail("A settled hold trial should advance automatically") }
    XCTAssertEqual(trial.status, "ok")
    XCTAssertEqual(trial.first_ms, 100)
    XCTAssertEqual(trial.wait_ms, 300)
  }

  func testTogglesAlwaysRequireStopConfirmationAndPauseRequiresResume() {
    for toggle in [true, false] {
      let checkpoint = RaceCheckpoint(done, at: 2, toggle: toggle)
      for time in [3.5, 200.0] {
        let action = checkpoint.check(at: time, text: "Café", paused: !toggle)
        switch (toggle, action) {
        case (true, .confirmStop), (false, .paused): break
        default: XCTFail("Operator verification must not expire")
        }
      }
      guard case .finish(let trial) = checkpoint.check(
        at: 201, text: "Café", paused: !toggle, confirmed: true)
      else { return XCTFail("Expected manual continuation") }
      XCTAssertEqual(trial.status, "ok")
    }
  }

  func testLateChangeFailsEvenOnLastClipOrResume() {
    for (time, changed) in [(2.1, ""), (3.5, "Late paste"), (60, "Cafe\u{301}")] {
      var session = Session(apps: 1, clips: 1, calibrate: true, repeats: 1)
      session.record(Trial(id: "warmup", status: "ok"))
      session.confirm()
      let checkpoint = RaceCheckpoint(done, at: 2, toggle: true)
      let decision = checkpoint.check(at: time, text: changed, paused: true, confirmed: true)
      guard case .finish(let failed) = decision else { return XCTFail("Missed late change") }
      session.record(failed)
      XCTAssertEqual(session.step, .finished)
      XCTAssertFalse(session.complete)
      XCTAssertEqual(session.trials[0].count, 1)
      XCTAssertEqual(session.trials[0].first?.status, "error")
      XCTAssertNil(session.trials[0].first?.text)
      XCTAssertNil(session.trials[0].first?.wait_ms)
    }
  }

  func testFailureCannotBeConfirmedAsSuccess() {
    for status in ["timeout", "error", "ok"] {
      let checkpoint = RaceCheckpoint(Trial(id: "plain", status: status), at: 0, toggle: true)
      guard case .finish(let failed) = checkpoint.check(
        at: 10, text: "late", paused: true, confirmed: true)
      else { return XCTFail("A failed or missing observation must terminate the race") }
      XCTAssertEqual(failed.status, status == "timeout" ? "timeout" : "error")
      XCTAssertNil(failed.text)
    }
  }

  func testCancellationDuringFinalCheckpointNeverCommitsProvisionalText() {
    var session = Session(apps: 2, clips: 1, calibrate: true, repeats: 1)
    for _ in 0..<2 {
      session.record(Trial(id: "warmup", status: "ok"))
      session.confirm()
    }
    session.record(done)
    let checkpoint = RaceCheckpoint(done, at: 1, toggle: false)
    guard case .paused = checkpoint.check(at: 4, text: "Café", paused: true)
    else { return XCTFail("Expected pause") }
    XCTAssertFalse(session.complete)
    XCTAssertEqual(session.remaining, 1)
    session.record(Trial(id: done.id, status: "error", reason: "Operator cancelled"))
    session.record(done)
    XCTAssertEqual(session.step, .finished)
    XCTAssertFalse(session.complete)
    XCTAssertEqual(session.trials.map { $0.map(\.status) }, [["ok"], ["error"]])
    XCTAssertNil(session.trials[1].first?.text)
  }

  func testRaceMetadataIsOptInForSingleRoundV1() throws {
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
      .deletingLastPathComponent().deletingLastPathComponent()
    let apps = try Data(contentsOf: root.appendingPathComponent("native.example.json"))
    let request: [String: Any] = [
      "protocol": "v1", "manifest": manifest, "repeats": 1,
      "apps": try JSONSerialization.jsonObject(with: apps),
    ]
    let suite = try Suite(data: JSONSerialization.data(withJSONObject: request), root: root, live: true)
    for race in [true, false] {
      let report = Report(
        apps: suite.apps, trials: [[], []], simulation: false, calibrated: true, suite: suite, race: race)
      let json = try XCTUnwrap(JSONSerialization.jsonObject(
        with: JSONEncoder().encode(report)) as? [String: Any])
      XCTAssertEqual(json["runner"] as? String, race ? "derby-mac-4" : "derby-mac-3")
      XCTAssertEqual(json["race"] as? Bool, race ? true : nil)
      XCTAssertEqual(json["mode"] as? String, "native-key-event")
      XCTAssertEqual(json["warmup"] as? String, "detail-v1/" + calibrationID)
      XCTAssertEqual(json["repeats"] as? Int, 1)
    }
  }
}
