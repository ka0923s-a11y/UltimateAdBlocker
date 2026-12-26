import SafariServices
import os

private let logger = Logger(subsystem: "com.ka0923s.ultimateblocker", category: "advanced")

/// Native side of the Advanced extension: answers the page-scoped allowlist lookup and
/// the toolbar popup's per-site switch. It also records only the time the extension last ran,
/// so the app can tell whether Safari is really allowing it on web pages; no page or host is stored.
final class SafariWebExtensionHandler: NSObject, NSExtensionRequestHandling {
    func beginRequest(with context: NSExtensionContext) {
        let message = (context.inputItems.first as? NSExtensionItem)?.userInfo?[SFExtensionMessageKey] as? [String: Any]
        let type = message?["type"] as? String

        func reply(_ body: [String: Any]) {
            logger.info("message \(type ?? "nil", privacy: .public) answered")
            let response = NSExtensionItem()
            response.userInfo = [SFExtensionMessageKey: body]
            context.completeRequest(returningItems: [response], completionHandler: nil)
        }

        let host = (message?["host"] as? String).flatMap(Allowlist.normalize)
        switch type {
        case "getAdvancedSettings":
            let now = Date()
            if (UltimateBlockerSettings.advancedLastSeen?.timeIntervalSinceNow ?? -Double.infinity) < -30 {
                UltimateBlockerSettings.advancedLastSeen = now
            }
            reply(["siteOff": host.map { Allowlist.contains($0) } ?? false, "sites": Allowlist.domains])
        case "getSites":
            reply(["ok": true, "sites": Allowlist.domains])
        case "getSite":
            guard let host else { return reply(["ok": false, "error": "no site"]) }
            reply(["ok": true, "site": host, "off": Allowlist.contains(host)])
        case "setSite":
            guard let host, let off = message?["off"] as? Bool else { return reply(["ok": false, "error": "no site"]) }
            Allowlist.set(host, allowed: off)
            Task {
                let errors = await ContentBlockers.reloadAll()
                reply(["ok": errors.isEmpty, "site": host, "off": Allowlist.contains(host), "errors": errors])
            }
        default:
            reply(["error": "unknown message"])
        }
    }
}
