// Early document_start runner for AdGuard inline JavaScript rules. These rules
// are often anti-adblock countermeasures that must win before page scripts run.
(() => {
  if (globalThis.ultimateBlockerInlineEarly === true) return;
  globalThis.ultimateBlockerInlineEarly = true;
  const host = location.hostname.toLowerCase().replace(/\.$/, "");
  const ancestorHost = (() => {
    try {
      if (window.parent === window || !document.referrer) return "";
      return new URL(document.referrer).hostname.toLowerCase().replace(/\.$/, "");
    } catch (_) {
      return "";
    }
  })();
  const regexDomainCache = new Map();
  const organizationalPrefixes = new Set(["com", "co", "net", "org", "edu", "gov", "ac", "or", "ne", "go", "gob", "mil"]);
  const platformPublicSuffixes = new Set([
    "github.io", "gitlab.io", "blogspot.com", "wordpress.com", "amazonaws.com",
    "cloudfront.net", "netlify.app", "vercel.app", "pages.dev", "web.app",
    "firebaseapp.com", "herokuapp.com", "azurewebsites.net", "workers.dev",
    "r2.dev", "trycloudflare.com", "appspot.com", "weebly.com", "wixsite.com",
  ]);

  function registrableHost(value) {
    const parts = String(value || "").split(".").filter(Boolean);
    if (parts.length <= 2 || value.includes(":")) return value;
    for (let length = 2; length <= Math.min(3, parts.length - 1); length += 1) {
      if (platformPublicSuffixes.has(parts.slice(-length).join("."))) return parts.slice(-(length + 1)).join(".");
    }
    const second = parts[parts.length - 2];
    const tld = parts[parts.length - 1];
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

  function hostMatches(domain, value = host, ancestor = ancestorHost) {
    if (domain.endsWith(">>")) {
      return Boolean(ancestor) && hostMatches(domain.slice(0, -2), ancestor, "");
    }
    if (domain.length > 2 && domain.startsWith("/") && domain.endsWith("/")) {
      let regex = regexDomainCache.get(domain);
      if (regex === undefined) {
        try {
          regex = new RegExp(domain.slice(1, -1), "i");
        } catch (_) {
          regex = null;
        }
        regexDomainCache.set(domain, regex);
      }
      return regex ? regex.test(value) : false;
    }
    if (domain === "*") return true;
    if (domain.endsWith(".*")) {
      const base = domain.slice(0, -2);
      const entity = entityHost(value);
      return entity === base || entity.endsWith("." + base);
    }
    return value === domain || value.endsWith("." + domain);
  }

  const rules = globalThis.ultimateBlockerInlineRules || [];
  const exact = new Map();
  const wildcard = [];
  rules.forEach((entry, index) => {
    for (const domain of entry.domains || []) {
      if (domain === "*" || domain.endsWith(".*") || domain.endsWith(">>") || (domain.startsWith("/") && domain.endsWith("/"))) wildcard.push([domain, index]);
      else {
        if (!exact.has(domain)) exact.set(domain, []);
        exact.get(domain).push(index);
      }
    }
  });
  const found = new Set();
  const labels = host.split(".");
  for (let i = 0; i < labels.length - 1; i += 1) {
    for (const index of exact.get(labels.slice(i).join(".")) || []) found.add(index);
  }
  for (const [domain, index] of wildcard) {
    if (hostMatches(domain)) found.add(index);
  }
  const applied = globalThis.ultimateBlockerInlineApplied || new Set();
  globalThis.ultimateBlockerInlineApplied = applied;
  for (const index of [...found].sort((a, b) => a - b)) {
    const entry = rules[index];
    if (!(entry.domains || []).some((domain) => hostMatches(domain))) continue;
    if ((entry.excluded || []).some((domain) => hostMatches(domain))) continue;
    for (const script of entry.scripts || []) {
      if ((script.excluded || []).some((domain) => hostMatches(domain))) continue;
      const code = script.code;
      if (typeof code !== "string" || applied.has(code)) continue;
      applied.add(code);
      try {
        (0, eval)(code);
      } catch (_) {}
    }
  }
})();
