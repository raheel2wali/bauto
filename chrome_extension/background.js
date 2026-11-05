// BAuto Tab Helper v1.2
// 1) Closes duplicate tabs showing the same URL in this profile.
// 2) Waits for tab navigation to complete and extracts visible page data
//    (Gmail inbox or website text), then sends it to BAuto receiver (port 8765).

const MARKER_HOST = "bauto.invalid";
const RECEIVER_URL = "http://127.0.0.1:8765/api/page_content";
const handled = new Set();
const pendingExtractions = new Map(); // tabId -> { taskId, targetUrl, timer }

function urlKey(u) {
  try {
    const x = new URL(u);
    if (!x.protocol.startsWith("http")) return null;
    return x.hostname.replace(/^www\./, "") + x.pathname.replace(/\/+$/, "");
  } catch (e) {
    return null;
  }
}

// Function injected into tab to extract content
function pageExtractorScript() {
  try {
    // 1) Gmail extraction
    if (location.hostname.includes("mail.google.com")) {
      const rows = document.querySelectorAll("table.F.cf.zt tbody tr");
      if (rows && rows.length > 0) {
        const emails = [];
        rows.forEach((r, idx) => {
          if (idx >= 25) return;
          const sender = r.querySelector("span.bA4 span.yP, span.bA4 span.zF, .yX span")?.innerText?.trim() || "Unknown";
          const subject = r.querySelector("span.bog")?.innerText?.trim() || "No Subject";
          const snippet = r.querySelector("span.y2")?.innerText?.trim() || "";
          const timeEl = r.querySelector(".xW.xY span[title], .xW span") || r.querySelector(".xW");
          const time = timeEl ? (timeEl.getAttribute("title") || timeEl.innerText?.trim()) : "";
          emails.push(`Email ${idx + 1}: Sender: "${sender}", Subject: "${subject}", Snippet: "${snippet}", Time/Date: "${time}"`);
        });
        return "Gmail Inbox Data:\n" + emails.join("\n");
      }
    }
    // 2) Generic website text
    return document.body ? document.body.innerText.slice(0, 12000) : "";
  } catch (err) {
    return "Error reading page: " + err.message;
  }
}

async function sendToReceiver(taskId, targetUrl, content) {
  try {
    await fetch(RECEIVER_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ taskId: taskId, url: targetUrl, content: content }),
    });
    return true;
  } catch (e) {
    console.warn("BAuto: fetch to receiver failed:", e);
    return false;
  }
}

async function pollAndExtract(tabId, taskId, targetUrl) {
  // Retry polling up to 8 times with 1.2s intervals to let Gmail rows or dynamic JS load
  for (let attempt = 1; attempt <= 8; attempt++) {
    try {
      await new Promise((r) => setTimeout(r, 1200));

      const results = await chrome.scripting.executeScript({
        target: { tabId: tabId },
        func: pageExtractorScript,
      });

      const content = results && results[0] ? results[0].result : "";
      const isGmail = targetUrl.includes("mail.google.com");
      const hasEmails = content && content.includes("Email 1:");

      // For Gmail, wait until emails are parsed unless attempts are nearly exhausted
      if (!isGmail || hasEmails || attempt >= 6) {
        if (content && content.trim().length > 0) {
          const sent = await sendToReceiver(taskId, targetUrl, content);
          if (sent) {
            pendingExtractions.delete(tabId);
            return;
          }
        }
      }
    } catch (e) {
      console.warn(`BAuto poll attempt ${attempt} error:`, e);
    }
  }

  // Fallback: send whatever is on the page so Python receiver does not time out
  try {
    const results = await chrome.scripting.executeScript({
      target: { tabId: tabId },
      func: () => (document.body ? document.body.innerText.slice(0, 10000) : "Page opened."),
    });
    const fallbackContent = results && results[0] ? results[0].result : "Page opened.";
    await sendToReceiver(taskId, targetUrl, fallbackContent);
  } catch (e) {
    console.warn("BAuto final fallback error:", e);
  }
  pendingExtractions.delete(tabId);
}

// When the navigated tab finishes loading, trigger extraction
chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (changeInfo.status === "complete" && pendingExtractions.has(tabId)) {
    const info = pendingExtractions.get(tabId);
    pollAndExtract(tabId, info.taskId, info.targetUrl);
  }
});

async function handle(tabId, rawUrl) {
  let marker;
  try {
    marker = new URL(rawUrl);
  } catch (e) {
    return;
  }
  if (marker.hostname !== MARKER_HOST) return;
  if (handled.has(tabId)) return;
  handled.add(tabId);
  setTimeout(() => handled.delete(tabId), 15000);

  const target = marker.searchParams.get("url");
  const taskId = marker.searchParams.get("task_id") || "default";
  if (!target) return;
  const key = urlKey(target);

  try {
    // 1) Close old tabs with the same URL (this profile only)
    const tabs = await chrome.tabs.query({});
    const oldIds = tabs
      .filter((t) => t.id !== tabId && key && urlKey(t.url || t.pendingUrl || "") === key)
      .map((t) => t.id);
    if (oldIds.length) {
      await chrome.tabs.remove(oldIds);
    }
  } catch (e) {
    console.warn("BAuto: could not close old tabs", e);
  }

  // 2) Register tab for extraction upon completion
  pendingExtractions.set(tabId, { taskId: taskId, targetUrl: target });

  // 3) Open the real URL in this tab
  try {
    await chrome.tabs.update(tabId, { url: target, active: true });
    // Also start a safety timer in case onUpdated status "complete" doesn't fire
    setTimeout(() => {
      if (pendingExtractions.has(tabId)) {
        pollAndExtract(tabId, taskId, target);
      }
    }, 4000);
  } catch (e) {
    console.warn("BAuto: could not open target", e);
    pendingExtractions.delete(tabId);
  }
}

chrome.webNavigation.onBeforeNavigate.addListener(
  (d) => {
    if (d.frameId === 0) handle(d.tabId, d.url);
  },
  { url: [{ hostEquals: MARKER_HOST }] }
);

chrome.tabs.onCreated.addListener((tab) => {
  if (tab.pendingUrl) handle(tab.id, tab.pendingUrl);
});

chrome.tabs.onUpdated.addListener((tabId, info) => {
  if (info.url) handle(tabId, info.url);
});
