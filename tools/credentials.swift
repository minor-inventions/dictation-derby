// Local, non-synchronizing generic passwords. The private pipe carries
// credential bytes. Command arguments contain only an operation and provider.
import Foundation
import Security

let args = CommandLine.arguments
guard args.count == 3, ["elevenlabs", "openai", "livekit"].contains(args[2]) else { exit(1) }
var query: [String: Any] = [
    kSecClass as String: kSecClassGenericPassword,
    kSecAttrService as String: "com.minor-inventions.dictation-derby.tts",
    kSecAttrAccount as String: args[2],
    kSecAttrSynchronizable as String: false
]
let status: OSStatus
var result: CFTypeRef?
switch args[1] {
case "add":
    guard isatty(STDIN_FILENO) == 0 else { exit(1) }
    let bytes = FileHandle.standardInput.readDataToEndOfFile()
    guard !bytes.isEmpty && bytes.count <= 8192 else { exit(1) }
    query[kSecValueData as String] = bytes
    status = SecItemAdd(query as CFDictionary, nil)
case "status", "get":
    query[kSecMatchLimit as String] = kSecMatchLimitOne
    if args[1] == "get" {
        guard isatty(STDOUT_FILENO) == 0 else { exit(1) }
        query[kSecReturnData as String] = true
    } else {
        query[kSecReturnAttributes as String] = true
    }
    status = SecItemCopyMatching(query as CFDictionary, &result)
case "remove":
    status = SecItemDelete(query as CFDictionary)
default:
    exit(1)
}
if status == errSecItemNotFound { exit(2) }
if status == errSecDuplicateItem { exit(3) }
guard status == errSecSuccess else { exit(1) }
if args[1] == "get" {
    guard let bytes = result as? Data else { exit(1) }
    FileHandle.standardOutput.write(bytes)
}
