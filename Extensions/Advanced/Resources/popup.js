// Toolbar popup: turn UltimateBlocker off (or back on) for the current site. Uses activeTab, so the
// extension sees the tab's address only when the user opens this popup.
const language = navigator.language || "";
const t = /^ja/i.test(language)
  ? {
      on: "このサイトで広告をブロックしています",
      off: "このサイトではUltimateBlockerがオフです",
      turnOff: "このサイトでオフにする",
      turnOn: "再びオンにする",
      working: "ルールを再構築しています。数分かかることがあります。この画面を閉じないでください…",
      reloaded: "ページを再読み込みしました。",
      unsupported: "このページではUltimateBlockerは動作しません。",
      error: "変更できませんでした。UltimateBlockerアプリから試してください。",
    }
  : /^(ru|uk|be)/i.test(language)
    ? {
        on: "UltimateBlocker блокирует рекламу на этом сайте",
        off: "UltimateBlocker выключен на этом сайте",
        turnOff: "Выключить на этом сайте",
        turnOn: "Включить снова",
        working: "Правила пересобираются. Это может занять несколько минут — не закрывайте окно…",
        reloaded: "Страница перезагружена.",
        unsupported: "На этой странице UltimateBlocker не работает.",
        error: "Не получилось. Откройте приложение UltimateBlocker и попробуйте там.",
      }
    : {
        on: "UltimateBlocker is blocking ads on this site",
        off: "UltimateBlocker is off on this site",
        turnOff: "Turn off on this site",
        turnOn: "Turn back on",
        working: "Rebuilding rules. This can take several minutes; keep this popup open…",
        reloaded: "Page reloaded.",
        unsupported: "UltimateBlocker doesn't work on this page.",
        error: "That didn't work. Open the UltimateBlocker app and try there.",
      };

const $ = (id) => document.getElementById(id);
const native = (message) => browser.runtime.sendNativeMessage("com.ka0923s.ultimateblocker", message);

function render(site, off) {
  $("site").textContent = site;
  $("status").textContent = off ? t.off : t.on;
  $("status").className = "status " + (off ? "off" : "on");
  const button = $("toggle");
  button.hidden = false;
  button.disabled = false;
  button.textContent = off ? t.turnOn : t.turnOff;
  button.className = off ? "" : "secondary";
}

async function main() {
  const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
  let host = "";
  try { host = new URL(tab?.url || "").hostname; } catch {}
  if (!host || !/^https?:/.test(tab.url)) {
    $("site").textContent = "";
    $("status").textContent = t.unsupported;
    return;
  }
  const state = await native({ type: "getSite", host });
  if (!state?.ok) {
    $("site").textContent = host;
    $("status").textContent = t.error;
    return;
  }
  let off = state.off;
  render(state.site, off);
  $("toggle").onclick = async () => {
    $("toggle").disabled = true;
    $("note").textContent = t.working;
    const res = await native({ type: "setSite", host, off: !off }).catch(() => null);
    if (!res || res.off === off) {
      $("note").textContent = t.error;
      $("toggle").disabled = false;
      return;
    }
    off = res.off;
    render(res.site, off);
    await browser.runtime.sendMessage({ type: "clear-site-cache", host }).catch(() => {});
    await browser.tabs.reload(tab.id).catch(() => {});
    $("note").textContent = t.reloaded;
  };
}

main().catch(() => { $("status").textContent = t.error; });
