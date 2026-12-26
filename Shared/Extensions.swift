import Foundation

/// Bundle identifiers of the extensions embedded in UltimateBlocker.app. Must match project.yml.
enum UltimateBlockerExtension: String, CaseIterable, Identifiable {
    case youtube = "com.ka0923s.ultimateblocker.youtube"
    case advanced = "com.ka0923s.ultimateblocker.advanced"
    case ads = "com.ka0923s.ultimateblocker.ads"
    case privacy = "com.ka0923s.ultimateblocker.privacy"
    case privacyPlus = "com.ka0923s.ultimateblocker.privacyplus"
    case cosmetic = "com.ka0923s.ultimateblocker.cosmetic"
    case annoyances = "com.ka0923s.ultimateblocker.annoyances"
    case security = "com.ka0923s.ultimateblocker.security"

    var id: String { rawValue }

    var title: String {
        switch self {
        case .youtube: "UltimateBlocker for YouTube"
        case .advanced: "UltimateBlocker Advanced"
        case .ads: "UltimateBlocker Ads"
        case .privacy: "UltimateBlocker Privacy"
        case .privacyPlus: "UltimateBlocker Privacy Plus"
        case .cosmetic: "UltimateBlocker Page Cleaner"
        case .annoyances: "UltimateBlocker Annoyances"
        case .security: "UltimateBlocker Security"
        }
    }

    /// Localized in the app (App/Localizable.xcstrings); extensions don't show it.
    var subtitle: String {
        switch self {
        case .youtube: String(localized: "No ads on YouTube, optional background playback")
        case .advanced: String(localized: "Repairs pages and counters anti-adblock scripts")
        case .ads: String(localized: "Blocks ad networks on every site")
        case .privacy: String(localized: "Blocks tracker and analytics requests; use with Privacy Plus")
        case .privacyPlus: String(localized: "Blocks tracker, telemetry and badware domains; use with Privacy")
        case .cosmetic: String(localized: "Hides leftover ad slots and banners")
        case .annoyances: String(localized: "Hides cookie notices, pop-ups and social widgets")
        case .security: String(localized: "Blocks phishing and malicious sites")
        }
    }

    var symbol: String {
        switch self {
        case .youtube: "play.rectangle.fill"
        case .advanced: "wand.and.stars"
        case .ads: "shield.lefthalf.filled"
        case .privacy: "eye.slash.fill"
        case .privacyPlus: "eye.trianglebadge.exclamationmark.fill"
        case .cosmetic: "sparkles"
        case .annoyances: "bell.slash.fill"
        case .security: "checkmark.shield.fill"
        }
    }

    var filterKey: String? {
        switch self {
        case .youtube, .advanced: nil
        case .ads: "Ads"
        case .privacy: "Privacy"
        case .privacyPlus: "PrivacyPlus"
        case .cosmetic: "Cosmetic"
        case .annoyances: "Annoyances"
        case .security: "Security"
        }
    }

    var isContentBlocker: Bool { self != .youtube && self != .advanced }
}
