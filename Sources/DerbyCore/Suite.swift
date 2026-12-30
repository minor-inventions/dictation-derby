import CryptoKit
import Foundation

/// Validated input for the opt-in suite modes. Keep paths and prompts out of reports.
public struct Suite {
  static let developerManifest = "7b5180cff8b811123adf032fe1808b68f95db9d7bacde04894fba075b8b4e3c8"

  public let apps: [Adapter]
  public let `protocol`, manifest: String
  public let repeats: Int
  public let clips: [Clip]

  private struct Request: Decodable {
    let apps: [Adapter]
    let `protocol`, manifest: String
    let directory: String?
    let repeats: Int
    let allowHumanAudio: Bool?
  }

  private struct Row: Decodable {
    let id, audio, sha256: String
  }

  public init(data: Data, root: URL, live: Bool) throws {
    let request = try JSONDecoder().decode(Request.self, from: data)
    apps = try Adapter.validated(request.apps)
    self.protocol = request.protocol
    manifest = request.manifest
    repeats = request.repeats
    guard (1...10).contains(repeats) else { throw Problem("Use 1 through 10 repeats.") }
    if request.protocol == "v1" {
      guard request.manifest == DerbyCore.manifest else { throw Problem("Wrong v1 digest.") }
      clips = try corpus(at: root)
      return
    }
    guard ["developer-v1", "human-v1"].contains(request.protocol) else {
      throw Problem("Unsupported suite.")
    }
    if request.protocol == "developer-v1" && request.manifest != Self.developerManifest {
      throw Problem("Wrong developer-v1 digest.")
    }
    if live && request.protocol == "human-v1" && request.allowHumanAudio != true {
      throw Problem("Human audio playback requires explicit permission.")
    }
    guard let directory = request.directory, directory.hasPrefix("/"), !directory.contains("\0") else {
      throw Problem("Expected an absolute suite directory.")
    }
    let base = URL(fileURLWithPath: directory, isDirectory: true)
    let bytes = try verified(base.appendingPathComponent("manifest.json"), digest: request.manifest)
    let rows = try JSONDecoder().decode([Row].self, from: bytes)
    guard (1...256).contains(rows.count), Set(rows.map(\.id)).count == rows.count else {
      throw Problem("Expected 1 through 256 distinct suite clips.")
    }
    clips = try rows.map { row in
      guard row.id.wholeMatch(of: #/[a-z0-9]+(?:-[a-z0-9]+)*/#) != nil,
        row.audio == row.id + ".wav"
      else { throw Problem("Invalid suite clip ID or filename.") }
      return Clip(id: row.id, sha256: row.sha256, file: base.appendingPathComponent(row.audio))
    }
  }

  /// Verify the full corpus and decode one clip at a time before any shortcut.
  public func preflight(_ check: (Data) throws -> Void) throws {
    var total = 0
    for clip in clips {
      try autoreleasepool {
        let data = try clip.verifiedAudio()
        total += data.count
        guard total <= 300 * 1024 * 1024 else { throw Problem("Suite audio exceeds 300 MiB.") }
        try check(data)
      }
    }
  }
}

private func verified(_ file: URL, digest: String) throws -> Data {
  // The importer caps each WAV at 120 s of mono 48 kHz PCM16 (under 12 MiB).
  // Keep a bounded copy so playback uses the exact bytes checked.
  guard let attrs = try? FileManager.default.attributesOfItem(atPath: file.path),
    attrs[.type] as? FileAttributeType == .typeRegular,
    let size = attrs[.size] as? Int, size <= 16 * 1024 * 1024,
    let data = try? Data(contentsOf: file),
    SHA256.hash(data: data).map({ String(format: "%02x", $0) }).joined() == digest
  else { throw Problem("Missing or changed suite file. Recheck the manifest and audio.") }
  return data
}

extension Clip {
  /// External recordings are checked again immediately before each playback.
  public func verifiedAudio() throws -> Data {
    guard let file else { return audio }
    let data = try verified(file, digest: sha256)
    guard data.starts(with: "RIFF".utf8), data.dropFirst(8).starts(with: "WAVE".utf8) else {
      throw Problem("Expected WAV audio.")
    }
    return data
  }
}
