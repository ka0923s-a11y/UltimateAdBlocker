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

    static func isEnabled(_ ext: UltimateBlockerExtension) async -> Bool {
        await withCheckedContinuation { cont in
            SFContentBlockerManager.getStateOfContentBlocker(withIdentifier: ext.rawValue) { state, _ in
                cont.resume(returning: state?.isEnabled ?? false)
            }
        }
    }

    /// Reloads every enabled blocker; returns the errors by bundle id (empty when all loaded).
    /// Disabled blockers skip the expensive compile because Safari is not using their rules.
    static func reloadAll() async -> [String: String] {
        var errors: [String: String] = [:]
        for ext in UltimateBlockerExtension.allCases where ext.isContentBlocker {
            guard await isEnabled(ext) else { continue }
            if let error = await reload(ext) { errors[ext.rawValue] = error }
        }
        return errors
    }
}
