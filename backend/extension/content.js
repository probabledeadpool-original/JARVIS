(() => {
  const DEBOUNCE_MS = 1200;
  const MAX_SEEN = 500;
  const seenLocal = new Set();
  let scanTimer = null;

  function detectPlatform() {
    const host = window.location.hostname.toLowerCase();
    if (host.includes("mail.google.com")) return "gmail";
    if (host.includes("web.whatsapp.com")) return "whatsapp";
    if (host.includes("discord.com")) return "discord";
    if (host.includes("app.slack.com")) return "slack";
    return null;
  }

  function cleanText(el) {
    return (el && el.innerText ? el.innerText : "").replace(/\s+/g, " ").trim();
  }

  function extractGmail() {
    const rows = document.querySelectorAll("tr.zA.zE");
    const items = [];
    rows.forEach((row) => {
      const senderEl = row.querySelector(".yW span[email], .yW .zF, .yX.xY span");
      const subjectEl = row.querySelector(".bog, .y6 span");
      const snippetEl = row.querySelector(".y2");
      const sender = cleanText(senderEl);
      const subject = cleanText(subjectEl);
      const text = cleanText(snippetEl) || subject;
      if (sender || subject || text) {
        items.push({ source: "gmail", sender, subject, text });
      }
    });
    return items;
  }

  function extractWhatsApp() {
    const badges = document.querySelectorAll(
      'span[aria-label*="unread" i], [data-testid="icon-unread-count"]'
    );
    const items = [];
    badges.forEach((badge) => {
      const row = badge.closest('[data-testid="cell-frame-container"], [role="listitem"], [role="row"]');
      if (!row) return;
      const titleEl = row.querySelector('span[title], [data-testid="cell-frame-title"]');
      const msgEl = row.querySelector('[data-testid="last-msg-status"] ~ span, span[dir="ltr"], span[dir="auto"]');
      const sender = cleanText(titleEl);
      const text = cleanText(msgEl) || cleanText(row);
      if (sender || text) {
        items.push({ source: "whatsapp", sender, subject: "", text });
      }
    });
    return items;
  }

  function extractDiscord() {
    const unreadNodes = document.querySelectorAll(
      '[class*="unread" i], [aria-label*="unread" i]'
    );
    const items = [];
    unreadNodes.forEach((node) => {
      const label = node.getAttribute("aria-label") || "";
      const text = cleanText(node) || label;
      if (!text || text.length < 2) return;
      items.push({
        source: "discord",
        sender: label || "Discord Channel",
        subject: "",
        text,
      });
    });
    return items;
  }

  function extractSlack() {
    const unreadItems = document.querySelectorAll(
      '.p-channel_sidebar__channel--unread, [data-qa*="unread" i], [aria-label*="unread" i]'
    );
    const items = [];
    unreadItems.forEach((node) => {
      const text = cleanText(node) || node.getAttribute("aria-label") || "";
      if (!text) return;
      items.push({
        source: "slack",
        sender: text.slice(0, 80),
        subject: "",
        text,
      });
    });
    return items;
  }

  function harvestUnread(platform) {
    let raw = [];
    if (platform === "gmail") raw = extractGmail();
    else if (platform === "whatsapp") raw = extractWhatsApp();
    else if (platform === "discord") raw = extractDiscord();
    else if (platform === "slack") raw = extractSlack();

    const fresh = [];
    for (const item of raw) {
      const sig = `${item.source}|${item.sender}|${item.subject}|${item.text.slice(0, 120)}`;
      if (seenLocal.has(sig)) continue;
      seenLocal.add(sig);
      if (seenLocal.size > MAX_SEEN) {
        const oldest = seenLocal.values().next().value;
        seenLocal.delete(oldest);
      }
      fresh.push({
        ...item,
        timestamp: new Date().toISOString(),
      });
    }

    if (fresh.length > 0 && chrome && chrome.runtime && chrome.runtime.sendMessage) {
      chrome.runtime.sendMessage({
        type: "UNREAD_MESSAGES",
        source: platform,
        url: window.location.href,
        messages: fresh,
      });
    }
  }

  const platform = detectPlatform();
  if (!platform) return;

  const scheduleScan = () => {
    if (scanTimer !== null) clearTimeout(scanTimer);
    scanTimer = setTimeout(() => {
      scanTimer = null;
      harvestUnread(platform);
    }, DEBOUNCE_MS);
  };

  const observer = new MutationObserver(scheduleScan);
  if (document.body) {
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
      attributeFilter: ["class", "aria-label"],
    });
  }

  scheduleScan();
})();
