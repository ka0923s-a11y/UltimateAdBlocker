import SafariServices

/// Asks Safari to recompile content blockers, e.g. after the allowlist changed or an app update
/// shipped new lists. Used by the app and by the extension's native handler.
/// Main actor: SFContentBlockerManager opens its XPC connection lazily, and two first calls from
/// different threads crash the app (_xpc_api_misuse in xpc_connection_resume).
@MainActor
enum ContentBlockers {
    /// Returns Safari's error, nil if the rules loaded.
    static func reload(_ ext: UltimateBlockerExtension) async -> String? {
        guard ext.isContentBlocker else { return nil }
        return await withCheckedContinuation { cont in
            SFContentBlockerManager.reloadContentBlocker(withIdentifier: ext.rawValue) { error in
                cont.resume(returning: error.map { ($0 as NSError).localizedDescription })
            }
        }
    }

    /// Reloads every blocker; returns the errors by bundle id (empty when all loaded).
    /// This deliberately does not gate reloads on getStateOfContentBlocker: state queries
    /// can fail or be unavailable inside an extension process, and treating that as "off"
    /// silently drops allowlist updates. Safari already invokes a blocker's handler when it
    /// is enabled; a redundant reload of a disabled blocker is harmless compared with losing
    /// the user's allowlist change.
    static func reloadAll() async -> [String: String] {
        var errors: [String: String] = [:]
        for ext in UltimateBlockerExtension.allCases where ext.isContentBlocker {
            if let error = await reload(ext) { errors[ext.rawValue] = error }
        }
        return errors
    }
}
