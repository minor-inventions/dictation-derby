// Single-use microphone helper for record.py. Only run after explicit consent.
import AVFoundation
import Darwin
import Foundation

func message(_ text: String) {
  FileHandle.standardError.write(Data((text + "\n").utf8))
}

guard CommandLine.arguments.count == 3, CommandLine.arguments[1] == "--record",
  isatty(STDIN_FILENO) == 1, isatty(STDERR_FILENO) == 1
else {
  message("Use ./derby record in an interactive terminal.")
  exit(2)
}
let output = URL(fileURLWithPath: CommandLine.arguments[2])
var info = stat()
guard output.pathExtension == "wav", lstat(output.path, &info) != 0, errno == ENOENT else {
  message("Choose a new WAV file.")
  exit(2)
}
guard await AVCaptureDevice.requestAccess(for: .audio) else {
  message("Microphone unavailable. Check Privacy & Security → Microphone for your terminal.")
  exit(2)
}

let settings: [String: Any] = [
  AVFormatIDKey: kAudioFormatLinearPCM,
  AVSampleRateKey: 16_000.0,
  AVNumberOfChannelsKey: 1,
  AVLinearPCMBitDepthKey: 16,
  AVLinearPCMIsFloatKey: false,
  AVLinearPCMIsBigEndianKey: false,
]
do {
  umask(0o077)
  let recorder = try AVAudioRecorder(url: output, settings: settings)
  guard recorder.record(forDuration: 120) else {
    message("Could not start the microphone. Check your default sound input.")
    exit(2)
  }
  message("Recording now. Press Return to stop. Automatic stop after 120 seconds.")
  var input = pollfd(fd: STDIN_FILENO, events: Int16(POLLIN), revents: 0)
  let deadline = ProcessInfo.processInfo.systemUptime + 120
  while recorder.isRecording && ProcessInfo.processInfo.systemUptime < deadline {
    let ready = poll(&input, 1, 100)
    if ready == 0 || (ready < 0 && errno == EINTR) { continue }
    recorder.stop()
    guard ready > 0, input.revents & Int16(POLLIN) != 0, readLine() != nil else {
      exit(130)
    }
    break
  }
  recorder.stop()
  message("Recording stopped.")
} catch {
  message("Could not record a WAV. Check your default sound input and available storage.")
  exit(2)
}
