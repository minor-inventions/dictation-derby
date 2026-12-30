import CryptoKit
import Foundation

/// An unscored warmup from detail-v1, outside the six v1 trials.
public let calibrationID = "en-us-invite-0"

public func calibrationClip(at root: URL) throws -> Clip {
  let digest = "acc3119cd71387e6efbd6a8fda2a81661e8febdac8fbcb5c5c2d89a7d3b30085"
  let audio = try Data(contentsOf: root.appendingPathComponent("clips/detail-v1/\(calibrationID).wav"))
  guard SHA256.hash(data: audio).map({ String(format: "%02x", $0) }).joined() == digest else {
    throw Problem("Calibration audio changed. Restore the original detail-v1 clips.")
  }
  return Clip(id: calibrationID, sha256: digest, audio: audio)
}

/// Keep each warmup pending until the operator verifies the intended app stopped.
/// Only the scored phase may append trials, including errors on early termination.
public struct Session {
  public enum Step: Equatable {
    case calibrate(Int), confirm(Int), measure(Int, Int), finished
  }

  public private(set) var step: Step
  public private(set) var trials: [[Trial]]
  public private(set) var complete = false
  public private(set) var calibrated = false
  public let repeats: Int?
  public private(set) var round = 1
  private let clipCount: Int
  private var queue: ArraySlice<(app: Int, clip: Int)>
  public var remaining: Int {
    queue.count + ((repeats ?? 1) - round) * clipCount * trials.count
  }

  public init(apps: Int, clips: Int, calibrate: Bool, repeats: Int? = nil) {
    precondition(apps > 0 && (calibrate || clips > 0) && (1...10).contains(repeats ?? 1))
    self.repeats = repeats
    clipCount = clips
    trials = Array(repeating: [], count: apps)
    queue = order(apps: apps, clips: clips)[...]
    step = calibrate ? .calibrate(0) : .measure(0, 0)
  }

  public mutating func record(_ trial: Trial) {
    switch step {
    case .calibrate(let app):
      step = trial.status == "ok" ? .confirm(app) : .finished
    case .confirm:
      step = .finished // Cancelled while the operator inspected the text.
    case .measure(let app, _):
      var measured = trial
      measured.repeat = repeats == nil ? nil : round
      trials[app].append(measured)
      queue.removeFirst()
      if trial.status == "ok" { advance() } else { step = .finished }
    case .finished: break
    }
  }

  public mutating func confirm() {
    guard case .confirm(let app) = step else { return }
    if app + 1 < trials.count {
      step = .calibrate(app + 1)
    } else {
      calibrated = true
      advance()
    }
  }

  private mutating func advance() {
    if queue.isEmpty, round < (repeats ?? 1), clipCount > 0 {
      round += 1
      queue = order(apps: trials.count, clips: clipCount, roundIndex: round - 1)[...]
    }
    if let next = queue.first {
      step = .measure(next.app, next.clip)
    } else {
      complete = true
      step = .finished
    }
  }
}
