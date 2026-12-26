import SwiftUI

struct ContentView: View {
    @Environment(\.scenePhase) private var scenePhase
    @State private var states: [UltimateBlockerExtension: Bool?] = [:]
    @State private var reloads: [UltimateBlockerExtension: ReloadResult] = [:]
    @State private var reloading = false
    @State private var reloadAgain = false
    @State private var reloadAgainForce = false
    @State private var refreshing = false
    @State private var refreshAgain = false
    @State private var showSetup = false
    @AppStorage(UltimateBlockerSettings.backgroundPlaybackKey, store: UltimateBlockerSettings.store) private var backgroundPlayback = false
    @State private var sites = Allowlist.domains
    @State private var youtubeSeen = UltimateBlockerSettings.youtubeLastSeen
    @State private var advancedSeen = UltimateBlockerSettings.advancedLastSeen

    /// Content blockers are the only iOS extensions whose state Safari exposes.
    /// nil means "SafariServices could not answer", not "the user turned it off".
    private func contentBlockerState(_ ext: UltimateBlockerExtension) -> Bool? {
        guard let stored = states[ext] else { return nil }
        return stored
    }
    private var offCount: Int {
        var count = 0
        for ext in UltimateBlockerExtension.allCases where ext.isContentBlocker {
            if contentBlockerState(ext) == false { count += 1 }
        }
        return count
    }
    private var unknownCount: Int {
        var count = 0
        for ext in UltimateBlockerExtension.allCases where ext.isContentBlocker {
            if contentBlockerState(ext) == nil { count += 1 }
        }
        return count
    }
    private var checked: Bool { !states.isEmpty }
    private var allSet: Bool { checked && offCount == 0 && unknownCount == 0 }
    /// Nothing says the YouTube extension is off, but it has never run on a YouTube page either:
    /// it may be off (iOS can't tell us) or not allowed on youtube.com (no OS can).
    private var youtubeUnconfirmed: Bool {
        #if DEBUG
        // App Store screenshots show a finished setup, not the "open YouTube once" reminder.
        if ProcessInfo.processInfo.arguments.contains("-UltimateBlockerScreenshots") { return false }
        #endif
        return youtubeSeen == nil && states[.youtube] != .some(false)
    }
    private var advancedUnconfirmed: Bool {
        #if DEBUG
        if ProcessInfo.processInfo.arguments.contains("-UltimateBlockerScreenshots") { return false }
        #endif
        return advancedSeen == nil && states[.advanced] != .some(false)
    }

    var body: some View {
        NavigationStack {
            Form {
                StatusHeader(checked: checked, offCount: offCount, unknownCount: unknownCount,
                             youtubeUnconfirmed: youtubeUnconfirmed, advancedUnconfirmed: advancedUnconfirmed)

                Section {
                    if allSet && !showSetup {
                        Button("Show setup steps") { withAnimation { showSetup = true } }
                    } else {
                        SetupSteps()
                    }
                } header: {
                    Text("Set up")
                }

                Section {
                    ForEach(UltimateBlockerExtension.allCases) { ext in
                        ExtensionRow(ext: ext, enabled: states[ext] ?? nil, reload: reloads[ext],
                                     seen: ext == .youtube ? youtubeSeen : (ext == .advanced ? advancedSeen : nil),
                                     unconfirmed: (ext == .youtube && youtubeUnconfirmed) || (ext == .advanced && advancedUnconfirmed))
                    }
                } header: {
                    Text("Extensions")
                } footer: {
                    HStack {
                        Text("UltimateBlocker reloads rules automatically when the filters change.")
                        Spacer()
                        Button(reloading ? "Refreshing…" : "Refresh now") { Task { await reloadRules(force: true) } }
                            .disabled(reloading)
                            .font(.footnote)
                    }
                }

                Section {
                    Toggle(isOn: $backgroundPlayback) {
                        Label("Keep playing in the background", systemImage: "play.circle")
                    }
                } header: {
                    Text("YouTube")
                } footer: {
                    Text("When off, YouTube pauses as usual when you leave Safari or lock the screen. Applies the next time a YouTube page loads.")
                }

                AllowlistSection(sites: $sites) { await reloadRules(force: true) }

                AboutSection()
            }
            .formStyle(.grouped)
            .navigationTitle("UltimateBlocker")
            #if os(iOS)
            // The status header already says "UltimateBlocker"; the Mac keeps it as the window title.
            .toolbar(.hidden, for: .navigationBar)
            #endif
            // A readable column on iPad and wide Mac windows, on the same grouped background.
            .frame(maxWidth: 720)
            .frame(maxWidth: .infinity)
            .background(groupedBackground.ignoresSafeArea())
            .refreshable { await refresh() }
        }
        .task { await reloadRules() }
        .onChange(of: scenePhase) { _, phase in
            // Coming back from Safari's settings or popup: extensions or the allowlist may have changed.
            if phase == .active {
                sites = Allowlist.domains
                youtubeSeen = UltimateBlockerSettings.youtubeLastSeen
                advancedSeen = UltimateBlockerSettings.advancedLastSeen
                Task { await reloadRules() }
            }
        }
    }

    #if os(macOS)
    private static let webExtensionStateKnown = true
    #else
    private static let webExtensionStateKnown = false
    #endif

    private var groupedBackground: Color {
        #if os(iOS)
        Color(uiColor: .systemGroupedBackground)
        #else
        Color(nsColor: .windowBackgroundColor)
        #endif
    }

    /// Makes Safari recompile every blocker's rules. With the much larger bundled lists this is
    /// expensive, so launch only does it when the generated filter manifest changed; manual
    /// refreshes and allowlist edits force it.
    private func reloadRules(force: Bool = false) async {
        #if DEBUG
        // Screenshot mode: Safari can't reload blockers in the simulator; don't show its errors.
        if ProcessInfo.processInfo.arguments.contains("-UltimateBlockerScreenshots") { await refresh(); return }
        #endif
        let filterVersion = FilterManifest.bundled?.rulesVersion ?? FilterManifest.bundled?.generatedAt ?? "bundled"
        // The compiled rule set also depends on the allowlist. Include it in the
        // per-blocker version so an interrupted popup reload is reconciled the next
        // time the app opens instead of being mistaken for an up-to-date filter compile.
        let rulesVersion = filterVersion + "\u{2}" + Allowlist.domains.joined(separator: "\u{1}")
        // Rule compilation can take minutes on a phone. Refresh the independently
        // collected enabled/disabled state before even checking for an in-flight
        // reload; otherwise returning from Safari's settings during first-run
        // compilation would leave the old off/unknown state on screen for minutes.
        await refresh()
        guard !reloading else {
            // A quick succession of allowlist edits must not be lost: Safari may already
            // have read the old value for the in-flight compile, so run once more. A forced
            // edit must also upgrade that follow-up pass; otherwise the first pass can mark
            // the unchanged filter version as loaded and the repeat would skip the compile.
            reloadAgain = true
            reloadAgainForce = reloadAgainForce || force
            return
        }
        reloading = true
        var currentForce = force
        let key = UltimateBlockerSettings.rulesLoadedVersionsKey
        repeat {
            reloadAgain = false
            reloadAgainForce = false
            var versions = UltimateBlockerSettings.store.dictionary(forKey: key) as? [String: String] ?? [:]
            for ext in UltimateBlockerExtension.allCases where ext.isContentBlocker {
                // A definite "off" does not need a multi-megabyte recompile. Unknown states
                // are not treated as off: SafariServices errors must not drop allowlist updates.
                // Forced refreshes are user/allowlist actions, so they always reach Safari.
                if !currentForce {
                    let enabled = await ExtensionStatus.isEnabled(ext)
                    guard enabled != false else { continue }
                }
                if !currentForce && versions[ext.rawValue] == rulesVersion { continue }
                let error = await ExtensionStatus.reload(ext)
                reloads[ext] = error.map(ReloadResult.failed) ?? .loaded(Date())
                if error == nil { versions[ext.rawValue] = rulesVersion }
            }
            UltimateBlockerSettings.store.set(versions, forKey: key)
            UltimateBlockerSettings.store.synchronize()
            if reloadAgainForce { currentForce = true }
        } while reloadAgain
        reloading = false
        // Close the tiny race where another edit arrives after the repeat condition
        // was evaluated but before the in-flight flag was cleared.
        if reloadAgain { await reloadRules(force: force) }
        await refresh()
    }

    /// One refresh at a time: launch, pull-to-refresh and coming back to the app can all ask at
    /// once, and overlapping SafariServices calls are what crashed the app on launch.
    private func refresh() async {
        #if DEBUG
        // App Store screenshots: `-UltimateBlockerScreenshots` shows everything as turned on.
        if ProcessInfo.processInfo.arguments.contains("-UltimateBlockerScreenshots") {
            states = Dictionary(uniqueKeysWithValues: UltimateBlockerExtension.allCases.map { ($0, $0.isContentBlocker || Self.webExtensionStateKnown ? true : nil) })
            return
        }
        #endif
        if refreshing { refreshAgain = true; return }
        refreshing = true
        repeat {
            refreshAgain = false
            var next: [UltimateBlockerExtension: Bool?] = [:]
            for ext in UltimateBlockerExtension.allCases {
                // updateValue deliberately stores a nil state as an explicit "unknown"
                // value. Optional dictionary subscript assignment is easy to read as
                // key removal when the dictionary's Value itself is Optional.
                next.updateValue(await ExtensionStatus.isEnabled(ext), forKey: ext)
            }
            withAnimation { states = next }
        } while refreshAgain
        refreshing = false
        // Same coalescing race as reloadRules: do not drop a refresh requested in
        // the gap between the loop condition and clearing the in-flight flag.
        if refreshAgain { await refresh() }
    }
}

// MARK: - Status

private struct StatusHeader: View {
    let checked: Bool
    let offCount: Int
    let unknownCount: Int
    let youtubeUnconfirmed: Bool
    let advancedUnconfirmed: Bool

    var body: some View {
        Section {
            HStack(spacing: 16) {
                Image("Logo")
                    .resizable()
                    .frame(width: 64, height: 64)
                    .clipShape(RoundedRectangle(cornerRadius: 15, style: .continuous))
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 4) {
                    Text("UltimateBlocker").font(.title2.bold())
                    status
                }
            }
            .padding(.vertical, 6)
        }
    }

    @ViewBuilder private var status: some View {
        if !checked {
            Label("Checking Safari…", systemImage: "ellipsis.circle")
                .foregroundStyle(.secondary)
        } else if offCount > 0 {
            Label("Turn on \(offCount) more extensions in Safari", systemImage: "exclamationmark.circle.fill")
                .foregroundStyle(.orange)
        } else if unknownCount > 0 {
            Label("Safari didn't confirm \(unknownCount) content blockers. Check Settings → Apps → Safari → Extensions.", systemImage: "questionmark.circle")
                .foregroundStyle(.orange)
        } else if youtubeUnconfirmed || advancedUnconfirmed {
            Label("Content blockers are on. Open a website and youtube.com in Safari to confirm the web extensions.", systemImage: "checkmark.circle")
                .foregroundStyle(.secondary)
        } else {
            Label("All set. Safari is blocking ads.", systemImage: "checkmark.seal.fill")
                .foregroundStyle(.green)
        }
    }
}

// MARK: - Setup

private struct SetupSteps: View {
    var body: some View {
        #if os(macOS)
        step(1, "In Safari, choose Safari → Settings → Extensions.")
        step(2, "Turn on all eight UltimateBlocker extensions.")
        step(3, "Select UltimateBlocker Advanced → Edit Websites, and set All Websites to Allow.")
        step(4, "Select UltimateBlocker for YouTube → Edit Websites, and set youtube.com to Allow.")
        Button("Open Safari Settings…") { ExtensionStatus.openSafariSettings(for: .youtube) }
        #else
        step(1, "Open Settings → Apps → Safari → Extensions.")
        step(2, "Turn on all six UltimateBlocker content blockers.")
        step(3, "Turn on UltimateBlocker Advanced and allow it on all websites.")
        step(4, "Turn on UltimateBlocker for YouTube and allow it on youtube.com.")
        step(5, "Come back here: the status above updates by itself.")
        #endif
    }

    private func step(_ number: Int, _ text: LocalizedStringKey) -> some View {
        Label { Text(text) } icon: { Image(systemName: "\(number).circle.fill").foregroundStyle(.tint) }
    }
}

// MARK: - Extensions

private struct ExtensionRow: View {
    let ext: UltimateBlockerExtension
    let enabled: Bool?
    let reload: ReloadResult?
    var seen: Date? = nil
    var unconfirmed = false

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: ext.symbol)
                .font(.title3)
                .foregroundStyle(.tint)
                .frame(width: 28)
            VStack(alignment: .leading, spacing: 2) {
                Text(ext.title)
                Text(ext.subtitle).font(.caption).foregroundStyle(.secondary)
                if ext == .advanced, let advanced = FilterManifest.bundled?.advanced {
                    Text("\(advanced.rules) rules").font(.caption2).foregroundStyle(.tertiary)
                } else if let blocker = FilterManifest.bundled?.blocker(for: ext.filterKey) {
                    Text("\(blocker.rules) rules").font(.caption2).foregroundStyle(.tertiary)
                }
                if case .failed(let error) = reload {
                    Text("Safari didn't load the rules: \(error)").font(.caption).foregroundStyle(.red)
                }
                if let seen {
                    if ext == .youtube {
                        Text("Last ran on YouTube \(seen, format: .relative(presentation: .named))").font(.caption).foregroundStyle(.secondary)
                    } else {
                        Text("Advanced rules ran \(seen, format: .relative(presentation: .named))").font(.caption).foregroundStyle(.secondary)
                    }
                } else if unconfirmed {
                    if ext == .youtube {
                        Text("Hasn't run on YouTube yet. Turn it on, allow youtube.com, then open a video in Safari.").font(.caption).foregroundStyle(.orange)
                    } else {
                        Text("Hasn't run yet. Turn it on, allow websites, then open a page in Safari.").font(.caption).foregroundStyle(.orange)
                    }
                }
            }
            Spacer(minLength: 8)
            switch seen != nil && enabled == nil ? .some(true) : enabled {
            case .some(true):
                Image(systemName: "checkmark.circle.fill").foregroundStyle(.green).accessibilityLabel("On")
            case .some(false):
                Text("Off").font(.callout).foregroundStyle(.secondary)
            case .none:
                Text(ext.isContentBlocker ? "Unknown" : "In Settings").font(.caption).foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 2)
    }
}

enum ReloadResult {
    case loaded(Date)
    case failed(String)
}

// MARK: - About

private struct AboutSection: View {
    private var version: String {
        let info = Bundle.main.infoDictionary
        return "\(info?["CFBundleShortVersionString"] as? String ?? "?") (\(info?["CFBundleVersion"] as? String ?? "?"))"
    }

    var body: some View {
        Section {
            Link(destination: URL(string: "https://github.com/nikolaikushner/rinse")!) {
                Label("Upstream source code and license", systemImage: "chevron.left.forwardslash.chevron.right")
            }
        } header: {
            Text("About")
        } footer: {
            Text("Version \(version) · UltimateBlocker collects no data.")
        }
    }
}

#Preview {
    ContentView()
}
