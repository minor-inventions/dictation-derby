import XCTest

@testable import DerbyCore

final class ObservationTests: XCTestCase {
  func testStreamingText() {
    var observation = Observation(id: "clip")
    observation.change("ready", at: 0)
    XCTAssertNil(observation.result(at: 2))
    observation.stop(at: 2)
    XCTAssertNil(observation.result(at: 2.49))
    let row = observation.result(at: 2.5)
    XCTAssertEqual(row?.wait_ms, 0)
    XCTAssertEqual(row?.first_ms, 0)
  }

  func testLateRevisionResetsQuietWindow() {
    var observation = Observation(id: "clip")
    observation.stop(at: 1)
    observation.change("draft", at: 1.125)
    observation.change("done", at: 1.5)
    observation.change("done", at: 1.875)
    XCTAssertNil(observation.result(at: 1.99))
    let row = observation.result(at: 2)
    XCTAssertEqual(row?.text, "done")
    XCTAssertEqual(row?.first_ms, 125)
    XCTAssertEqual(row?.wait_ms, 500)
  }

  func testTimeoutOmitsPartialText() {
    for text in ["", "  \n", "late"] {
      var observation = Observation(id: "clip")
      observation.stop(at: 0)
      observation.change(text, at: 9.75)
      let result = observation.result(at: 10.5)
      XCTAssertEqual(result?.status, "timeout")
      XCTAssertNil(result?.text)
      XCTAssertNil(result?.wait_ms)
    }
  }

  func testExactDeadline() {
    var observation = Observation(id: "clip")
    observation.stop(at: 0)
    observation.change("ok", at: 9.5)
    XCTAssertEqual(observation.result(at: 10.01)?.status, "ok")
  }

  func testRotation() {
    let pairs = order(apps: 3, clips: 3)
    XCTAssertEqual(pairs.map { $0.app }, [0, 1, 2, 1, 2, 0, 2, 0, 1])
    for app in 0...2 {
      XCTAssertEqual(pairs.filter { $0.app == app }.map { $0.clip }, [0, 1, 2])
    }
  }

  private var root: URL {
    URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
      .deletingLastPathComponent()
  }

  func testCorpusAndTamper() throws {
    XCTAssertEqual(try corpus(at: root).count, 6)
    let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: dir) }
    try Data("[]".utf8).write(to: dir.appendingPathComponent("v1.json"))
    XCTAssertThrowsError(try corpus(at: dir))
  }

  func testConfig() throws {
    let json = try String(
      contentsOf: root.appendingPathComponent("native.example.json"), encoding: .utf8)
    XCTAssertEqual(try Adapter.load(Data(json.utf8)).count, 2)
    for (old, new) in [
      ("App B", "App A"), ("toggle", "other"), ("49", "12"),
      ("option", "shift"), ("\"control\",", ""),
    ] {
      let invalid = json.replacingOccurrences(of: old, with: new)
      XCTAssertThrowsError(try Adapter.load(Data(invalid.utf8)))
    }
  }
}

extension ObservationTests {
  func testCancelReleasesExactlyOnce() {
    for toggle in [true, false] {
      var gesture = Gesture(toggle: toggle)
      XCTAssertEqual(gesture.stop(), [])
      XCTAssertEqual(gesture.start(), toggle ? [true, false] : [true])
      XCTAssertEqual(gesture.start(), [])
      XCTAssertEqual(gesture.stop(), toggle ? [true, false] : [false])
      XCTAssertEqual(gesture.stop(), [])
    }
  }
}

extension ObservationTests {
  func testOptionHold() throws {
    for code in [58, 61] {
      let config = """
        [{"name":"Test","version":"1","processing":"local","keyCode":\(code),"modifiers":[],"gesture":"hold"}]
        """
      XCTAssertEqual(try Adapter.load(Data(config.utf8)).first?.keyCode, UInt16(code))
      for invalid in [
        config.replacingOccurrences(of: "hold", with: "toggle"),
        config.replacingOccurrences(of: "[]", with: "[\"option\"]"),
      ] {
        XCTAssertThrowsError(try Adapter.load(Data(invalid.utf8)))
      }
    }
  }
}
