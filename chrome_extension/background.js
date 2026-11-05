// BAuto Tab Helper v1.1
// 1) Closes duplicate tabs showing the same URL in this profile.
// 2) Extracts visible page data (Gmail inbox or website text) and sends it
//    to BAuto local receiver for AI processing.

const MARKER_HOST = "bauto.invalid";
const RECEIVER_URL = "http://127.0.0.1:54321/api/page_content";
const handled = new Set();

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
    // Generic website content
    return document.body ? document.body.innerText.slice(0, 10000) : "";
  } catch (err) {
    return "Error reading page: " + err.message;
  }
}

async function extractAndSend(tabId, taskId, targetUrl) {
  try {
    // Wait 3 seconds for dynamic JS / inbox elements to settle
    await new Promise((r) => setTimeout(r, 3000));
    const results = await chrome.scripting.executeScript({
      target: { tabId: tabId },
      func: pageExtractorScript,
    });
    const content = results && results[0] ? results[0].result : "";
    if (content) {
      await fetch(RECEIVER_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ taskId: taskId, url: targetUrl, content: content }),
      });
    }
  } catch (e) {
    console.warn("BAuto: could not extract/send page content", e);
  }
}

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

  // 2) Open the real URL in this tab
  try {
    await chrome.tabs.update(tabId, { url: target, active: true });
    // Trigger content extraction after load
    extractAndSend(tabId, taskId, target);
  } catch (e) {
    console.warn("BAuto: could not open target", e);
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
