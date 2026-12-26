import Foundation
import os
// The extension also has to link AppKit/UIKit (see OTHER_LDFLAGS in project.yml): Safari's
// content-blocker extension point needs their PlugInKit subsystem. Without it the process
// starts but never gets the request, and Safari's reload fails after ~90s with SFErrorDomain 3.

private let logger = Logger(subsystem: "com.ka0923s.ultimateblocker", category: "blocker")

/// Hands Safari the bundled rule list, plus a last rule that turns everything off on the sites
/// in the allowlist. Safari compiles it once and applies it without running our code.
final class ContentBlockerRequestHandler: NSObject, NSExtensionRequestHandling {
    func beginRequest(with context: NSExtensionContext) {
        let bundle = Bundle.main.bundleIdentifier ?? "?"
        guard let url = Bundle.main.url(forResource: "blockerList", withExtension: "json"),
              let provider = NSItemProvider(contentsOf: url) else {
            logger.error("\(bundle, privacy: .public): blockerList.json missing")
            context.cancelRequest(withError: CocoaError(.fileNoSuchFile))
            return
        }
        let item = NSExtensionItem()
        item.attachments = [attachment(bundled: url, fallback: provider, bundle: bundle)]
        context.completeRequest(returningItems: [item]) { expired in
            logger.info("\(bundle, privacy: .public): request completed, expired=\(expired)")
        }
    }

    /// The bundled list as is, or a copy with the allowlist rule appended when the list isn't empty.
    private func attachment(bundled url: URL, fallback: NSItemProvider, bundle: String) -> NSItemProvider {
        let sites = Allowlist.domains
        guard !sites.isEmpty else {
            logger.info("\(bundle, privacy: .public): handing over blockerList.json, no allowlist")
            return fallback
        }
        let out = FileManager.default.temporaryDirectory.appendingPathComponent("blockerList-\(bundle)-\(UUID().uuidString).json")
        do {
            try writeMergedRules(bundled: url, to: out, sites: sites)
        } catch {
            logger.error("\(bundle, privacy: .public): can't write merged list: \(String(describing: error), privacy: .public)")
            return fallback
        }
        logger.info("\(bundle, privacy: .public): handing over blockerList.json + allowlist of \(sites.count) sites")
        return NSItemProvider(contentsOf: out) ?? fallback
    }

    /// Appends the small allowlist rule without materializing the 8-17 MB bundled JSON.
    /// Content-blocker extensions have a very small jetsam memory budget; Data(contentsOf:)
    /// plus the copied output could otherwise kill the extension before Safari receives rules.
    private func writeMergedRules(bundled url: URL, to out: URL, sites: [String]) throws {
        guard let rule = Allowlist.blockerRule(for: sites) else { return }
        let size = (try FileManager.default.attributesOfItem(atPath: url.path)[.size] as? NSNumber)?.uint64Value ?? 0
        guard size > 0 else { throw CocoaError(.fileReadCorruptFile) }
        let input = try FileHandle(forReadingFrom: url)
        defer { input.closeFile() }

        // Find the final JSON-array closing bracket by inspecting only a small tail.
        let tailLength = min(size, 256)
        input.seek(toFileOffset: size - tailLength)
        let tail = input.readData(ofLength: Int(tailLength))
        guard let tailIndex = tail.lastIndex(of: UInt8(ascii: "]")) else { throw CocoaError(.fileReadCorruptFile) }
        let copyLength = size - tailLength + UInt64(tailIndex)
        input.seek(toFileOffset: 0)

        let staging = out.deletingLastPathComponent().appendingPathComponent(out.lastPathComponent + ".staging")
        try? FileManager.default.removeItem(at: staging)
        guard FileManager.default.createFile(atPath: staging.path, contents: nil) else { throw CocoaError(.fileWriteUnknown) }
        let output = try FileHandle(forWritingTo: staging)
        defer { output.closeFile() }

        var remaining = copyLength
        while remaining > 0 {
            let chunk = input.readData(ofLength: Int(min(remaining, 256 * 1024)))
            guard !chunk.isEmpty else { throw CocoaError(.fileReadCorruptFile) }
            try output.write(contentsOf: chunk)
            remaining -= UInt64(chunk.count)
        }
        // Bundled lists are never empty, so the inserted rule always needs a comma.
        try output.write(contentsOf: Data(",".utf8))
        try output.write(contentsOf: Data(rule.utf8))
        try output.write(contentsOf: Data("]".utf8))
        try? FileManager.default.removeItem(at: out)
        try FileManager.default.moveItem(at: staging, to: out)
    }
}
