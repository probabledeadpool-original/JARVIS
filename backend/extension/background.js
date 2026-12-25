const WS_ENDPOINT = "ws://localhost:8765/ws/extension";
const KEEPALIVE_ALARM = "jarvis-ws-keepalive";
const HEARTBEAT_INTERVAL_MS = 20000;
const MAX_SEEN_KEYS = 500;
const MAX_QUEUE_SIZE = 200;
const STORAGE_KEYS = ["jarvis_pendingQueue", "jarvis_seenKeys"];

let socket = null;
let reconnectDelayMs = 2000;
let reconnectTimer = null;
let heartbeatTimer = null;
let hydrationPromise = null;

const pendingQueue = [];
const seenKeys = new Set();

function persistState() {
  if (!chrome || !chrome.storage || !chrome.storage.local) {
    return;
  }
  try {
    chrome.storage.local.set({
      jarvis_pendingQueue: pendingQueue.slice(-MAX_QUEUE_SIZE),
      jarvis_seenKeys: Array.from(seenKeys).slice(-MAX_SEEN_KEYS),
    });
  } catch (_err) {
    // Ignore transient storage errors
  }
}

async function ensureHydrated() {
  if (hydrationPromise) {
    return hydrationPromise;
  }
  hydrationPromise = (async () => {
    if (!chrome || !chrome.storage || !chrome.storage.local) {
      return;
    }
    try {
      const data = await chrome.storage.local.get(STORAGE_KEYS);
      if (Array.isArray(data.jarvis_seenKeys)) {
        for (const key of data.jarvis_seenKeys) {
          seenKeys.add(key);
        }
      }
      if (Array.isArray(data.jarvis_pendingQueue)) {
        for (const item of data.jarvis_pendingQueue) {
          pendingQueue.push(item);
        }
      }
    } catch (_err) {
      // Ignore storage read failure
    }
  })();
  return hydrationPromise;
}

function rememberKey(key) {
  if (seenKeys.has(key)) {
    return false;
  }
  seenKeys.add(key);
  if (seenKeys.size > MAX_SEEN_KEYS) {
    const oldest = seenKeys.values().next().value;
    seenKeys.delete(oldest);
  }
  persistState();
  return true;
}

function startHeartbeat() {
  stopHeartbeat();
  heartbeatTimer = setInterval(() => {
    if (socket && socket.readyState === WebSocket.OPEN) {
      try {
        socket.send(JSON.stringify({ type: "ping", ts: Date.now() }));
      } catch (_err) {
        // Ignore transient send failure
      }
    }
  }, HEARTBEAT_INTERVAL_MS);
}

function stopHeartbeat() {
  if (heartbeatTimer !== null) {
    clearInterval(heartbeatTimer);
    heartbeatTimer = null;
  }
}

function flushQueue() {
  if (!socket || socket.readyState !== WebSocket.OPEN) {
    return;
  }
  let mutated = false;
  while (pendingQueue.length > 0) {
    const payload = pendingQueue.shift();
    try {
      socket.send(JSON.stringify(payload));
      mutated = true;
    } catch (_err) {
      pendingQueue.unshift(payload);
      break;
    }
  }
  if (mutated) {
    persistState();
  }
}

function scheduleReconnect() {
  if (reconnectTimer !== null) {
    return;
  }
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    connectWebSocket();
  }, reconnectDelayMs);
  reconnectDelayMs = Math.min(reconnectDelayMs * 2, 30000);
}

async function getTargetTab(params) {
  if (params && typeof params.tabId === "number") {
    return chrome.tabs.get(params.tabId);
  }
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tabs || tabs.length === 0) {
    throw new Error("No active tab found");
  }
  return tabs[0];
}

async function executeExtensionCommand(action, params = {}) {
  switch (action) {
    case "open_tab": {
      const url = String(params.url || "");
      if (!url) throw new Error("Missing params.url");
      const tab = await chrome.tabs.create({
        url,
        active: params.active !== false,
      });
      return { id: tab.id, url: tab.url || url, title: tab.title || "" };
    }

    case "switch_tab": {
      const tabId = Number(params.tabId);
      if (!Number.isFinite(tabId)) throw new Error("Missing numeric params.tabId");
      const tab = await chrome.tabs.update(tabId, { active: true });
      if (tab && typeof tab.windowId === "number") {
        try {
          await chrome.windows.update(tab.windowId, { focused: true });
        } catch (_err) {
          // Ignore window focus errors
        }
      }
      return { id: tab.id, url: tab.url || "", title: tab.title || "" };
    }

    case "close_tab": {
      const tabId = Number(params.tabId);
      if (!Number.isFinite(tabId)) throw new Error("Missing numeric params.tabId");
      await chrome.tabs.remove(tabId);
      return { closed: tabId };
    }

    case "list_tabs": {
      const tabs = await chrome.tabs.query({});
      return tabs.map((t) => ({
        id: t.id,
        title: t.title || "",
        url: t.url || "",
        active: Boolean(t.active),
        windowId: t.windowId,
      }));
    }

    case "get_active_page_text": {
      const tab = await getTargetTab(params);
      const maxChars = Number(params.maxChars || 12000);
      const results = await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        func: (limit) => ({
          title: document.title || "",
          url: window.location.href || "",
          text: ((document.body && document.body.innerText) || "").slice(0, limit),
        }),
        args: [maxChars],
      });
      return results && results[0] ? results[0].result : { title: "", url: "", text: "" };
    }

    case "scroll_page": {
      const tab = await getTargetTab(params);
      const deltaY = Number(params.deltaY !== undefined ? params.deltaY : 600);
      const deltaX = Number(params.deltaX || 0);
      const results = await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        func: (dx, dy) => {
          window.scrollBy(dx, dy);
          return { scrollX: window.scrollX, scrollY: window.scrollY };
        },
        args: [deltaX, deltaY],
      });
      return results && results[0] ? results[0].result : { scrolled: true };
    }

    case "click_selector": {
      const selector = String(params.selector || "");
      if (!selector) throw new Error("Missing params.selector");
      const tab = await getTargetTab(params);
      const results = await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        func: (sel) => {
          const el = document.querySelector(sel);
          if (!el) {
            return { clicked: false, error: `Selector not found: ${sel}` };
          }
          el.scrollIntoView({ block: "center", behavior: "instant" });
          el.click();
          return { clicked: true, tag: el.tagName.toLowerCase() };
        },
        args: [selector],
      });
      const res = results && results[0] ? results[0].result : null;
      if (!res || !res.clicked) {
        throw new Error((res && res.error) || `Failed to click ${selector}`);
      }
      return res;
    }

    default:
      throw new Error(`Unsupported command action: ${action}`);
  }
}

async function handleSocketMessage(event) {
  let msg;
  try {
    msg = JSON.parse(event.data);
  } catch (_err) {
    return;
  }
  if (!msg || typeof msg !== "object") {
    return;
  }
  if (msg.type !== "command" && !msg.action) {
    return;
  }

  const cmdId = String(msg.id || "");
  const action = String(msg.action || "");
  const params = msg.params && typeof msg.params === "object" ? msg.params : {};

  let ok = false;
  let result = null;
  let error = null;

  try {
    result = await executeExtensionCommand(action, params);
    ok = true;
  } catch (err) {
    error = err && err.message ? err.message : String(err);
  }

  if (socket && socket.readyState === WebSocket.OPEN) {
    try {
      socket.send(
        JSON.stringify({
          type: "command_result",
          id: cmdId,
          ok,
          result,
          error,
        })
      );
    } catch (_err) {
      // Ignore transient send failures
    }
  }
}

async function connectWebSocket() {
  await ensureHydrated();
  if (
    socket &&
    (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)
  ) {
    return;
  }

  try {
    socket = new WebSocket(WS_ENDPOINT);
  } catch (_err) {
    scheduleReconnect();
    return;
  }

  socket.addEventListener("open", () => {
    reconnectDelayMs = 2000;
    startHeartbeat();
    flushQueue();
  });

  socket.addEventListener("message", handleSocketMessage);

  socket.addEventListener("close", () => {
    stopHeartbeat();
    socket = null;
    scheduleReconnect();
  });

  socket.addEventListener("error", () => {
    if (socket && socket.readyState !== WebSocket.CLOSED) {
      socket.close();
    }
  });
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.alarms.create(KEEPALIVE_ALARM, { periodInMinutes: 0.5 });
  connectWebSocket();
});

chrome.runtime.onStartup.addListener(() => {
  chrome.alarms.create(KEEPALIVE_ALARM, { periodInMinutes: 0.5 });
  connectWebSocket();
});

chrome.alarms.onAlarm.addListener(async (alarm) => {
  if (alarm.name === KEEPALIVE_ALARM) {
    await ensureHydrated();
    await connectWebSocket();
    if (socket && socket.readyState === WebSocket.OPEN) {
      try {
        socket.send(JSON.stringify({ type: "ping", ts: Date.now() }));
      } catch (_err) {
        // Ignore transient send failures
      }
    }
  }
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || message.type !== "UNREAD_MESSAGES") {
    return false;
  }

  (async () => {
    await ensureHydrated();
    const source = message.source || "extension";
    const freshMessages = (message.messages || []).filter((item) => {
      const key = `${source}|${item.sender || ""}|${item.subject || ""}|${(item.text || "").slice(0, 120)}`;
      return rememberKey(key);
    });

    if (freshMessages.length > 0) {
      pendingQueue.push({
        type: "unread_messages",
        source,
        url: message.url || "",
        captured_at: new Date().toISOString(),
        messages: freshMessages,
      });
      if (pendingQueue.length > MAX_QUEUE_SIZE) {
        pendingQueue.splice(0, pendingQueue.length - MAX_QUEUE_SIZE);
      }
      persistState();
      await connectWebSocket();
      flushQueue();
    }

    sendResponse({ queued: freshMessages.length });
  })();

  return true;
});

connectWebSocket();
