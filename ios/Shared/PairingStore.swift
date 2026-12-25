import Foundation
import Security

protocol PairingStore {
    func load() -> Pairing?
    func save(_ pairing: Pairing)
    func clear()
}

/// The App Group the iPhone app and its widgets share (both entitlements files). It names a folder for the last figures (WidgetStore), and iOS
/// takes it as a Keychain access group too, so the one entitlement also lets the widgets read the pairing.
enum AppGroup {
    static let id = "group.io.github.atombrake.headwind"
    static var folder: URL? { FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: id) }
}

/// The token is a credential, so it lives in the Keychain rather than UserDefaults.
/// AfterFirstUnlock (not WhenUnlocked) so a widget or background refresh can still read it.
struct KeychainPairingStore: PairingStore {
    var service = "io.github.atombrake.headwind.pairing"
    var account = "default"
    /// The access group it's kept in, for the widgets to read it too; nil for the app's own (from before there were widgets).
    var group: String?

    /// The iPhone's pairing, as the app and its widgets share it.
    static let shared = KeychainPairingStore(group: AppGroup.id)
    /// The token of the Watch, as the Watch app and its complications share it. The Watch has its own Keychain and its own App Group folder.
    static let watch = KeychainPairingStore(service: "io.github.atombrake.headwind.watch", account: "watch", group: AppGroup.id)

    enum Reading: Equatable {
        case paired(Pairing)
        case none
        /// It's there or not, but can't be read: the phone hasn't been unlocked since it started.
        case locked
    }

    private var baseQuery: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: service,
         kSecAttrAccount as String: account]
    }

    private func query(in group: String?) -> [String: Any] {
        var query = baseQuery
        if let group { query[kSecAttrAccessGroup as String] = group }
        return query
    }

    /// What's in this store's group. The widgets read this alone: they can't see the app's own group, nor should they move anything.
    func read() -> Reading { read(in: group) }

    private func read(in group: String?) -> Reading {
        var query = query(in: group)
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        if status == errSecInteractionNotAllowed { return .locked }
        guard status == errSecSuccess, let data = result as? Data, let pairing = try? JSONDecoder().decode(Pairing.self, from: data) else {
            return .none
        }
        return .paired(pairing)
    }

    /// The app's reading. A phone paired before there were widgets has its pairing in the app's own group: it's used from there, and moved to
    /// the shared one. If it can't be moved (an app signed without the App Group), it stays where it is and the phone stays paired.
    func load() -> Pairing? {
        if case .paired(let pairing) = read() { return pairing }
        guard group != nil, case .paired(let pairing) = read(in: nil) else { return nil }
        save(pairing)
        return pairing
    }

    func save(_ pairing: Pairing) {
        guard let data = try? JSONEncoder().encode(pairing) else { return }
        if let group, put(data, in: group) {
            removeCopies(outside: group)        // only once the shared one is there
        } else {
            _ = put(data, in: nil)
        }
    }

    private func put(_ data: Data, in group: String?) -> Bool {
        let query = query(in: group)
        let values: [String: Any] = [kSecValueData as String: data, kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly]
        var status = SecItemUpdate(query as CFDictionary, values as CFDictionary)
        if status == errSecItemNotFound {
            status = SecItemAdd(query.merging(values) { $1 } as CFDictionary, nil)
        }
        return status == errSecSuccess
    }

    private func removeCopies(outside group: String) {
        var query = baseQuery
        query[kSecReturnAttributes as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitAll
        var result: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &result) == errSecSuccess, let items = result as? [[String: Any]] else { return }
        for case let other as String in items.map({ $0[kSecAttrAccessGroup as String] }) where other != group {
            SecItemDelete(self.query(in: other) as CFDictionary)
        }
    }

    /// Every copy, in whichever group.
    func clear() {
        SecItemDelete(baseQuery as CFDictionary)
    }
}

/// For previews and tests.
final class MemoryPairingStore: PairingStore {
    var pairing: Pairing?
    init(_ pairing: Pairing? = nil) { self.pairing = pairing }
    func load() -> Pairing? { pairing }
    func save(_ pairing: Pairing) { self.pairing = pairing }
    func clear() { pairing = nil }
}
