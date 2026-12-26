import Foundation

/// Settings shared between the app and the YouTube extension through the App Group.
/// Group ID must match Config/*-shared.entitlements.
enum UltimateBlockerSettings {
    static let appGroup = "group.com.ka0923s.ultimateblocker"
    static let store = UserDefaults(suiteName: appGroup) ?? .standard

    /// False when the signed app/extensions do not actually share the App Group container.
    /// UserDefaults can otherwise fall back to process-local storage and make the allowlist
    /// look editable in the app while Safari extensions never see the change.
    static var appGroupAvailable: Bool {
        FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: appGroup) != nil
    }

    /// Keep YouTube playing when Safari goes to the background or the screen locks. Off by default.
    static let backgroundPlaybackKey = "youtube.backgroundPlayback"

    static var backgroundPlayback: Bool { store.bool(forKey: backgroundPlaybackKey) }

    /// When the YouTube extension last ran on a YouTube page. iOS gives the app no way to ask
    /// whether a web extension is on and allowed on youtube.com, so the extension says so
    /// itself: its native handler sets this each time a YouTube page asks for the settings.
    /// Only the time is stored, never the page.
    static let youtubeLastSeenKey = "youtube.lastSeen"

    /// When the Advanced extension last ran on any page. Like youtubeLastSeen this is
    /// only a timestamp, used because iOS does not expose web-extension state to the app.
    static let advancedLastSeenKey = "advanced.lastSeen"

    /// Per-extension FilterManifest.generatedAt values for the bundled rules Safari last compiled successfully.
    static let rulesLoadedVersionsKey = "contentBlockers.loadedRulesVersions"

    static var youtubeLastSeen: Date? {
        get {
            let t = store.double(forKey: youtubeLastSeenKey)
            return t > 0 ? Date(timeIntervalSince1970: t) : nil
        }
        set {
            store.set(newValue?.timeIntervalSince1970 ?? 0, forKey: youtubeLastSeenKey)
            store.synchronize()
        }
    }

    static var advancedLastSeen: Date? {
        get {
            let t = store.double(forKey: advancedLastSeenKey)
            return t > 0 ? Date(timeIntervalSince1970: t) : nil
        }
        set {
            store.set(newValue?.timeIntervalSince1970 ?? 0, forKey: advancedLastSeenKey)
            store.synchronize()
        }
    }
}
