// Executes matching AdGuard scriptlets in the page's MAIN world.
// Rules and the GPL-licensed scriptlet library are loaded before this file.
(function () {
  const library = globalThis.ultimateBlockerScriptlets;
  const entries = globalThis.ultimateBlockerScriptletRules;
  if (!library || !Array.isArray(entries) || !/^https?:$/.test(location.protocol)) return;

  const host = location.hostname.toLowerCase().replace(/\.$/, "");
  if (!host) return;
  const ancestorHost = (() => {
    try {
      if (window.parent === window || !document.referrer) return "";
      return new URL(document.referrer).hostname.toLowerCase().replace(/\.$/, "");
    } catch (_) {
      return "";
    }
  })();

  function registrableHost(value) {
    const parts = String(value || "").split(".").filter(Boolean);
    if (parts.length <= 2 || value.includes(":")) return value;
    const second = parts[parts.length - 2];
    const tld = parts[parts.length - 1];
    const organizationalPrefixes = new Set(["com", "co", "net", "org", "edu", "gov", "ac", "or", "ne", "go", "gob", "mil"]);
    const platformPublicSuffixes = new Set([
      "github.io", "gitlab.io", "blogspot.com", "wordpress.com", "amazonaws.com",
      "cloudfront.net", "netlify.app", "vercel.app", "pages.dev", "web.app",
      "firebaseapp.com", "herokuapp.com", "azurewebsites.net", "workers.dev",
      "r2.dev", "trycloudflare.com", "appspot.com", "weebly.com", "wixsite.com",
    ]);
    for (let length = 2; length <= Math.min(3, parts.length - 1); length += 1) {
      if (platformPublicSuffixes.has(parts.slice(-length).join("."))) return parts.slice(-(length + 1)).join(".");
    }
    if (tld.length === 2 && organizationalPrefixes.has(second) && parts.length >= 3) return parts.slice(-3).join(".");
    return parts.slice(-2).join(".");
  }

  function entityHost(host) {
    const parts = String(host || "").split(".").filter(Boolean);
    if (parts.length <= 2 || host.includes(":")) return parts[0] || host;
    for (let length = 2; length <= Math.min(3, parts.length - 1); length += 1) {
      if (platformPublicSuffixes.has(parts.slice(-length).join("."))) return parts.slice(0, -length).join(".");
    }
    const second = parts[parts.length - 2];
    const tld = parts[parts.length - 1];
    if (tld.length === 2 && organizationalPrefixes.has(second) && parts.length >= 3) return parts.slice(0, -2).join(".");
    return parts.slice(0, -1).join(".");
  }

  function hostMatchesOn(targetHost, domain) {
    if (domain.length > 2 && domain.startsWith("/") && domain.endsWith("/")) {
      try {
        return new RegExp(domain.slice(1, -1), "i").test(targetHost);
      } catch (_) {
        return false;
      }
    }
    if (domain === "*") return true;
    if (domain.endsWith(".*")) {
      const base = domain.slice(0, -2);
      const entity = entityHost(targetHost);
      return entity === base || entity.endsWith("." + base);
    }
    return targetHost === domain || targetHost.endsWith("." + domain);
  }

  function hostMatches(domain) {
    if (domain.endsWith(">>")) {
      return Boolean(ancestorHost) && hostMatchesOn(ancestorHost, domain.slice(0, -2));
    }
    return hostMatchesOn(host, domain);
  }

  const appliedScriptlets = globalThis.ultimateBlockerScriptletsApplied || new Set();
  globalThis.ultimateBlockerScriptletsApplied = appliedScriptlets;

  function apply(scriptlet) {
    const key = scriptlet.name + "\n" + JSON.stringify(scriptlet.args || []);
    if (scriptlet.excluded?.some(hostMatches) || appliedScriptlets.has(key)) return;
    appliedScriptlets.add(key);
    const invoke = library.getScriptletFunction(scriptlet.name);
    if (typeof invoke !== "function") return;
    const ruleText = "#%#//scriptlet('" + scriptlet.name + "'" +
      (scriptlet.args.length ? ", '" + scriptlet.args.join("', '") + "'" : "") + ")";
    try {
      invoke({
        name: scriptlet.name,
        args: scriptlet.args,
        domainName: host,
        engine: "ultimateblocker-advanced",
        ruleText,
        uniqueId: "ultimateblocker",
        verbose: false,
      }, scriptlet.args);
    } catch (_) {
      // Broken third-party scriptlet input must never break the page.
    }
  }

  for (const entry of entries) {
    if (!entry.domains?.some(hostMatches) || entry.excluded?.some(hostMatches)) continue;
    for (const scriptlet of entry.scriptlets || []) apply(scriptlet);
  }

  const appliedInline = globalThis.ultimateBlockerInlineApplied || new Set();
  globalThis.ultimateBlockerInlineApplied = appliedInline;
  for (const entry of globalThis.ultimateBlockerInlineRules || []) {
    if (!entry.domains?.some(hostMatches) || entry.excluded?.some(hostMatches)) continue;
    for (const script of entry.scripts || []) {
      if (script.excluded?.some(hostMatches) || appliedInline.has(script.code)) continue;
      appliedInline.add(script.code);
      try {
        (0, eval)(script.code);
      } catch (_) {}
    }
  }
})();
