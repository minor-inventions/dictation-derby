import CryptoKit
import Foundation

public struct Problem: Error, CustomStringConvertible {
  public let description: String
  public init(_ message: String) { description = message }
}

public struct Clip: Decodable {
  public let id: String
  let sha256: String
  public var audio = Data()
  var file: URL?
  enum CodingKeys: CodingKey { case id, sha256 }
}

public let manifest = "5c032dd45c2924bd0e92cc6ff283cbd347427ab729439fceea78733a9784d1c3"

public func corpus(at root: URL) throws -> [Clip] {
  func verified(_ file: String, _ expected: String) throws -> Data {
    let data = try Data(contentsOf: root.appendingPathComponent(file))
    let digest = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    guard digest == expected else { throw Problem("Changed Derby v1 file: " + file) }
    return data
  }
  var clips = try JSONDecoder().decode([Clip].self, from: verified("v1.json", manifest))
  for i in clips.indices {
    clips[i].audio = try verified("clips/" + clips[i].id + ".wav", clips[i].sha256)
  }
  return clips
}

public struct Adapter: Codable {
  public let name, version, processing: String
  public let keyCode: UInt16
  public let modifiers: Set<String>
  public let gesture: String

  public static func load(_ data: Data) throws -> [Adapter] {
    try validated(JSONDecoder().decode([Adapter].self, from: data))
  }

  static func validated(_ apps: [Adapter]) throws -> [Adapter] {
    guard !apps.isEmpty, Set(apps.map(\.name)).count == apps.count else {
      throw Problem("Each app needs a distinct name.")
    }
    var shortcuts = Set<String>()
    for app in apps {
      let shortcut = app.modifiers.sorted().joined(separator: "+") + String(app.keyCode)
      let space =
        app.keyCode == 49 && app.modifiers.isSubset(of: ["option", "control", "shift", "command"])
        && (app.modifiers.contains("control") || app.modifiers.contains("option"))
      let option = [58, 61].contains(app.keyCode) && app.modifiers.isEmpty && app.gesture == "hold"
      guard
        [app.name, app.version, app.processing].allSatisfy({
          !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        }), ["hold", "toggle"].contains(app.gesture),
        space || option,
        shortcuts.insert(shortcut).inserted
      else {
        throw Problem("Use distinct Option/Control + Space shortcuts or hold a lone Option key.")
      }
    }
    return apps
  }
}

public struct Trial: Codable {
  public let id, status: String
  public let text: String?
  public let wait_ms, first_ms: Double?
  public let reason: String?
  public internal(set) var `repeat`: Int?

  public init(
    id: String, status: String, text: String? = nil, wait: Double? = nil,
    first: Double? = nil, reason: String? = nil
  ) {
    self.id = id
    self.status = status
    self.text = text
    self.wait_ms = wait
    self.first_ms = first
    self.reason = reason
  }
}

/// Monotonic seconds. Record only mutations of our document. Text already
/// displayed at key-up has zero remaining wait unless a later revision arrives.
public struct Observation {
  public let id: String
  private var text = ""
  private var first: Double?
  private var last: Double = 0
  private var stopped: Double?

  public init(id: String) { self.id = id }

  public mutating func change(_ value: String, at time: Double) {
    guard !value.utf8.elementsEqual(text.utf8) else { return }
    text = value
    last = time
    if first == nil && !blank { first = time }
  }

  public mutating func stop(at time: Double) { stopped = time }

  private var blank: Bool { text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }

  public func result(at time: Double) -> Trial? {
    guard let stop = stopped else { return nil }
    let stable = max(stop, last) + 0.5
    if !blank, stable <= stop + 10, time >= stable {
      return Trial(
        id: id, status: "ok", text: text,
        wait: max(0, last - stop) * 1000, first: max(0, (first ?? last) - stop) * 1000)
    }
    return time >= stop + 10 ? Trial(id: id, status: "timeout") : nil
  }
}

public struct Report: Encodable {
  public struct Entry: Encodable {
    public let app: Adapter
    public var trials: [Trial] = []
  }
  public let reports: [Entry]
  public let mode: String
  public let platform = ProcessInfo.processInfo.operatingSystemVersionString
  public let `protocol`, manifest, runner: String
  public let repeats: Int?
  public let warmup: String?
  public let race: Bool?
  public init(
    apps: [Adapter], trials: [[Trial]], simulation: Bool, calibrated: Bool = false,
    suite: Suite? = nil, race: Bool = false
  ) {
    self.protocol = suite?.protocol ?? "v1"
    manifest = suite?.manifest ?? DerbyCore.manifest
    self.race = race ? true : nil
    runner = race ? "derby-mac-4" : (suite == nil ? "derby-mac-2" : "derby-mac-3")
    repeats = suite?.repeats
    warmup = calibrated ? "detail-v1/" + calibrationID : nil
    reports = zip(apps, trials).map { Entry(app: $0, trials: $1) }
    mode = simulation ? "native-simulation" : "native-key-event"
  }
}

public func order(apps: Int, clips: Int, roundIndex: Int = 0) -> [(app: Int, clip: Int)] {
  (0..<clips).flatMap { clip in
    (0..<apps).map { ((clip + roundIndex + $0) % apps, clip) }
  }
}

/// A cancelled hold must release Space. A cancelled toggle needs one more tap.
public struct Gesture {
  private let toggle: Bool
  private var active = false
  public init(toggle: Bool) { self.toggle = toggle }
  public mutating func start() -> [Bool] {
    guard !active else { return [] }
    active = true
    return toggle ? [true, false] : [true]
  }
  public mutating func stop() -> [Bool] {
    guard active else { return [] }
    active = false
    return toggle ? [true, false] : [false]
  }
}
