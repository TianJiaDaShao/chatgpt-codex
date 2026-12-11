import Foundation
import Security

let service = "local.chatgpt-codex.bridge"
let lookup: [String: Any] = [
    kSecClass as String: kSecClassGenericPassword,
    kSecAttrService as String: service,
    kSecAttrAccount as String: NSUserName(),
]

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}

func checked(_ status: OSStatus) {
    guard status == errSecSuccess else {
        fail("Keychain error \(status): \(SecCopyErrorMessageString(status, nil) as String? ?? "unknown")")
    }
}

switch CommandLine.arguments.dropFirst().first {
case "set":
    guard let value = readLine(), value.hasPrefix("sk-"), value.count >= 20,
          value.rangeOfCharacter(from: .whitespacesAndNewlines) == nil else {
        fail("Expected an OpenAI runtime key on stdin.")
    }
    let data = Data(value.utf8)
    var item = lookup
    item[kSecValueData as String] = data
    let status = SecItemAdd(item as CFDictionary, nil)
    if status == errSecDuplicateItem {
        checked(SecItemUpdate(lookup as CFDictionary, [kSecValueData as String: data] as CFDictionary))
    } else {
        checked(status)
    }
case "get":
    var item = lookup
    item[kSecReturnData as String] = true
    item[kSecMatchLimit as String] = kSecMatchLimitOne
    var found: CFTypeRef?
    checked(SecItemCopyMatching(item as CFDictionary, &found))
    guard let data = found as? Data, !data.isEmpty else { fail("Runtime key is missing.") }
    FileHandle.standardOutput.write(data)
case "delete":
    let status = SecItemDelete(lookup as CFDictionary)
    if status != errSecItemNotFound { checked(status) }
default:
    fail("Usage: keychain-key set|get|delete")
}
