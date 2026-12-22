(() => {
  "use strict";

  const toast = document.getElementById("toast");
  let timer;

  // The address of this page, without tracking parameters or #hash
  const pageUrl = () => location.href.split(/[?#]/)[0];

  function notify(message, duration = 2500) {
    clearTimeout(timer);
    toast.textContent = message;
    toast.classList.add("show");
    timer = setTimeout(() => toast.classList.remove("show"), duration);
  }

  // For older browsers and non-HTTPS pages, where navigator.clipboard is unavailable
  function legacyCopy(text) {
    const previous = document.activeElement;
    const area = document.createElement("textarea");
    area.value = text;
    area.readOnly = true;
    area.style.cssText = "position:fixed;opacity:0;top:0;left:0";
    document.body.appendChild(area);
    area.select();
    area.setSelectionRange(0, text.length);
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (error) { console.warn(error); }
    area.remove();
    previous?.focus();
    return ok;
  }

  async function copyLink() {
    const url = pageUrl();
    let ok = false;
    try {
      await navigator.clipboard.writeText(url);
      ok = true;
    } catch {
      ok = legacyCopy(url);
    }
    if (ok) notify("Link copied");
    else notify(`Couldn't copy. Select this link: ${url}`, 12000);
  }

  async function share() {
    if (navigator.share) {
      try {
        await navigator.share({
          title: "Jiaxun (@jiaxunquotes)",
          text: "Anime Edits | Quotes | Motivation",
          url: pageUrl()
        });
        return;
      } catch (error) {
        if (error.name === "AbortError") return; // closed the share sheet
      }
    }
    await copyLink();
  }

  document.getElementById("copy").addEventListener("click", copyLink);
  document.getElementById("share").addEventListener("click", share);
  document.getElementById("year").textContent = new Date().getFullYear();
})();
