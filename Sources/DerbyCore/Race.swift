/// Keep the result provisional until the extra quiet window has elapsed, even
/// for the last clip. A pause or a toggle confirmation leaves the editor under
/// observation. Only a fresh operator action can cross one of those boundaries.
public struct RaceCheckpoint {
  public enum Decision {
    case waiting, paused, confirmStop, finish(Trial)
  }

  public static let cooldown = 1.5
  private let trial: Trial
  private let deadline: Double
  private let toggle: Bool

  public init(_ trial: Trial, at time: Double, toggle: Bool) {
    self.trial = trial
    deadline = time + Self.cooldown
    self.toggle = toggle
  }

  public func check(
    at time: Double, text: String, paused: Bool, confirmed: Bool = false
  ) -> Decision {
    guard trial.status == "ok" else { return .finish(trial) }
    guard let expected = trial.text, text.utf8.elementsEqual(expected.utf8) else {
      return .finish(Trial(id: trial.id, status: "error", reason: "Text changed after settling"))
    }
    guard time >= deadline else { return .waiting }
    if !confirmed {
      if toggle { return .confirmStop }
      if paused { return .paused }
    }
    return .finish(trial)
  }
}
