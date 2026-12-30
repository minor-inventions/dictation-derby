import XCTest
@testable import DerbyCore

final class CalibrationTests: XCTestCase {
  private let warm = Trial(id: "warmup", status: "ok", text: "private calibration text")

  func testWarmupIsPinnedAndSeparate() throws {
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
      .deletingLastPathComponent().deletingLastPathComponent()
    let clip = try calibrationClip(at: root)
    XCTAssertFalse(try corpus(at: root).contains { $0.id == clip.id || $0.audio == clip.audio })
    let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: dir) }
    let sub = dir.appendingPathComponent("clips/detail-v1")
    try FileManager.default.createDirectory(at: sub, withIntermediateDirectories: true)
    try Data([0]).write(to: sub.appendingPathComponent(clip.id + ".wav"))
    XCTAssertThrowsError(try calibrationClip(at: dir))
  }

  func testGuidedRunRequiresEveryConfirmationAndPreservesRotation() {
    var session = Session(apps: 2, clips: 6, calibrate: true)
    for app in 0..<2 {
      session.confirm()
      XCTAssertEqual(session.step, .calibrate(app))
      session.record(warm)
      XCTAssertEqual(session.step, .confirm(app))
      XCTAssertFalse(session.calibrated)
      session.confirm()
    }
    XCTAssertTrue(session.calibrated)
    for (app, clip) in order(apps: 2, clips: 6) {
      XCTAssertEqual(session.step, .measure(app, clip))
      session.record(Trial(id: String(clip), status: "ok"))
    }
    XCTAssertTrue(session.complete)
    XCTAssertEqual(session.step, .finished)
    for trials in session.trials {
      XCTAssertEqual(trials.map(\.id), (0..<6).map(String.init))
    }
  }

  func testCalibrationOnlyAndCancellationNeverScore() {
    for status in ["ok", "timeout", "error"] {
      var session = Session(apps: 1, clips: 0, calibrate: true)
      session.record(Trial(id: "warmup", status: status))
      session.confirm()
      XCTAssertEqual(session.complete, status == "ok")
      XCTAssertEqual(session.step, .finished)
      XCTAssertTrue(session.trials[0].isEmpty)
    }
    var session = Session(apps: 2, clips: 6, calibrate: true)
    session.record(warm)
    session.record(Trial(id: "cancel", status: "error"))
    session.confirm()
    XCTAssertEqual(session.step, .finished)
    XCTAssertFalse(session.complete)
    XCTAssertFalse(session.calibrated)
    XCTAssertTrue(session.trials.allSatisfy(\.isEmpty))
  }

  func testUnguidedPartialReport() {
    var session = Session(apps: 2, clips: 6, calibrate: false)
    XCTAssertEqual(session.step, .measure(0, 0))
    session.record(Trial(id: "plain", status: "timeout"))
    XCTAssertEqual(session.step, .finished)
    XCTAssertFalse(session.complete)
    XCTAssertEqual(session.trials[0].first?.status, "timeout")
    XCTAssertTrue(session.trials[1].isEmpty)
  }
}
