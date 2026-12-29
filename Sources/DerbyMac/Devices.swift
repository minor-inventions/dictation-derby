import AVFoundation
import AppKit
import Carbon
import CoreAudio
import DerbyCore

private func value<T>(_ id: AudioObjectID, _ key: AudioObjectPropertySelector, _ initial: T) throws
  -> T
{
  var address = AudioObjectPropertyAddress(
    mSelector: key, mScope: kAudioObjectPropertyScopeGlobal,
    mElement: kAudioObjectPropertyElementMain)
  var size = UInt32(MemoryLayout<T>.size)
  var result = initial
  let status = withUnsafeMutablePointer(to: &result) {
    AudioObjectGetPropertyData(id, &address, 0, nil, &size, UnsafeMutableRawPointer($0))
  }
  guard status == noErr else { throw Problem("Cannot verify audio routing.") }
  return result
}

func route() throws -> AudioDeviceID {
  let system = AudioObjectID(kAudioObjectSystemObject)
  let input = try value(system, kAudioHardwarePropertyDefaultInputDevice, AudioDeviceID(0))
  let output = try value(system, kAudioHardwarePropertyDefaultOutputDevice, AudioDeviceID(0))
  guard input != 0, input == output,
    try value(output, kAudioDevicePropertyTransportType, UInt32(0))
      == kAudioDeviceTransportTypeVirtual
  else { throw Problem("Select the same virtual loopback as default input and output.") }
  return output
}

final class Shortcut {
  let down, up: CGEvent
  private var gesture: Gesture

  init(_ app: Adapter) throws {
    let source = CGEventSource(stateID: .hidSystemState)
    guard let down = CGEvent(keyboardEventSource: source, virtualKey: app.keyCode, keyDown: true),
      let up = CGEvent(keyboardEventSource: source, virtualKey: app.keyCode, keyDown: false)
    else { throw Problem("Could not prepare shortcut.") }
    let flags: [String: CGEventFlags] = [
      "control": .maskControl, "command": .maskCommand,
      "option": .maskAlternate, "shift": .maskShift,
    ]
    down.flags = app.modifiers.reduce(CGEventFlags()) { $0.union(flags[$1]!) }
    up.flags = down.flags
    if app.keyCode == 58 || app.keyCode == 61 {
      down.type = .flagsChanged
      up.type = .flagsChanged
      // Keep the non-coalesced flag on both edges, as on hardware modifier events.
      let side = app.keyCode == 58 ? NX_DEVICELALTKEYMASK : NX_DEVICERALTKEYMASK
      down.flags = [.maskAlternate, CGEventFlags(rawValue: UInt64(side) | 0x100)]
      up.flags = CGEventFlags(rawValue: 0x100)
    }
    self.down = down
    self.up = up
    gesture = Gesture(toggle: app.gesture == "toggle")
  }

  func start() {
    for pressed in gesture.start() { (pressed ? down : up).post(tap: .cghidEventTap) }
  }

  func stop() {
    for pressed in gesture.stop() { (pressed ? down : up).post(tap: .cghidEventTap) }
  }
}
