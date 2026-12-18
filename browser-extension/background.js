"use strict";

const DEFAULT_SERVER_ORIGIN = "http://127.0.0.1:8765";
const CONTEXT_MENU_ID = "boss-score-selection";
const FETCH_TIMEOUT_MS = 5000;

// In-memory cache per tab for active session; MV3 worker may sleep, sidepanel can trigger RESCAN.
const tabStates = new Map();

const TIER_BADGE_COLORS = {
  DIRECT_SEND: "#16a34a",
  PATCH_REUSE: "#2563eb",
  FULL_TAILOR: "#d97706",
  SKIP: "#64748b",
};

function setupExtensionBehaviors() {
  if (chrome.sidePanel && chrome.sidePanel.setPanelBehavior) {
    chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {});
  }
  if (chrome.contextMenus) {
    chrome.contextMenus.removeAll(() => {
      chrome.contextMenus.create({
        id: CONTEXT_MENU_ID,
        title: "评估选中 JD（BOSS 匹配引擎）",
        contexts: ["selection"],
      });
    });
  }
}

chrome.runtime.onInstalled.addListener(setupExtensionBehaviors);
chrome.runtime.onStartup.addListener(setupExtensionBehaviors);

async function getServerOrigin() {
  try {
    const stored = await chrome.storage.local.get("serverOrigin");
    const raw = String(stored.serverOrigin || "").trim().replace(/\/+$/, "");
    if (/^http:\/\/(127\.0\.0\.1|localhost):\d{2,5}$/.test(raw)) {
      return raw;
    }
  } catch {
    // fallback to default
  }
  return DEFAULT_SERVER_ORIGIN;
}

async function fetchJsonWithTimeout(url, options = {}, timeoutMs = FETCH_TIMEOUT_MS) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const resp = await fetch(url, { ...options, signal: controller.signal, cache: "no-store" });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.error || `本地服务返回错误 (${resp.status})`);
    }
    return data;
  } catch (err) {
    if (err && err.name === "AbortError") {
      throw new Error("连接本地服务超时，请确认 job_viewer.py 正在运行");
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

async function checkLocalHealth() {
  const origin = await getServerOrigin();
  try {
    const data = await fetchJsonWithTimeout(`${origin}/api/health`, { method: "GET" });
    return { online: Boolean(data && data.ok), origin, info: data };
  } catch (err) {
    return { online: false, origin, error: err.message || "无法连接本地服务" };
  }
}

async function requestScoreAdhoc(payload) {
  const origin = await getServerOrigin();
  return fetchJsonWithTimeout(`${origin}/api/score-adhoc`, {
    method: "POST",
    headers: { "Content-Type": "application/json; charset=utf-8" },
    body: JSON.stringify(payload || {}),
  });
}

async function requestOpenMasterFolder(templateId) {
  const origin = await getServerOrigin();
  return fetchJsonWithTimeout(`${origin}/api/open-master-folder`, {
    method: "POST",
    headers: { "Content-Type": "application/json; charset=utf-8" },
    body: JSON.stringify({ template: String(templateId || "").trim().toUpperCase() }),
  });
}

async function requestOpenOutputFolder(jobId, dirName = "") {
  const origin = await getServerOrigin();
  return fetchJsonWithTimeout(`${origin}/api/open-output-folder`, {
    method: "POST",
    headers: { "Content-Type": "application/json; charset=utf-8" },
    body: JSON.stringify({
      job_id: String(jobId || "").trim(),
      dir_name: String(dirName || "").trim(),
    }),
  });
}

async function requestSaveMasterCustomGreeting(templateId, text) {
  const origin = await getServerOrigin();
  return fetchJsonWithTimeout(`${origin}/api/master-custom-greeting`, {
    method: "POST",
    headers: { "Content-Type": "application/json; charset=utf-8" },
    body: JSON.stringify({
      template: String(templateId || "").trim().toUpperCase(),
      text: String(text || ""),
    }),
  });
}

async function requestSaveExtensionJob(payload) {
  const origin = await getServerOrigin();
  return fetchJsonWithTimeout(`${origin}/api/save-extension-job`, {
    method: "POST",
    headers: { "Content-Type": "application/json; charset=utf-8" },
    body: JSON.stringify(payload || {}),
  });
}

async function requestInterviewMasters() {
  const origin = await getServerOrigin();
  return fetchJsonWithTimeout(`${origin}/api/interview-masters`, { method: "GET" });
}

async function requestSaveInterviewCustomIntro(payload) {
  const origin = await getServerOrigin();
  return fetchJsonWithTimeout(`${origin}/api/interview-custom-intro`, {
    method: "POST",
    headers: { "Content-Type": "application/json; charset=utf-8" },
    body: JSON.stringify(payload || {}),
  });
}

async function requestJobOutputArtifacts(jobId, dirName = "") {
  const origin = await getServerOrigin();
  const params = new URLSearchParams();
  if (jobId) params.set("job_id", String(jobId));
  if (dirName) params.set("dir_name", String(dirName));
  return fetchJsonWithTimeout(`${origin}/api/output-artifacts?${params.toString()}`, { method: "GET" });
}

function queryBossJobUrlsInWindow(windowId) {
  return new Promise((resolve) => {
    if (!chrome.tabs || !chrome.tabs.query) {
      resolve([]);
      return;
    }
    const q = typeof windowId === "number" ? { windowId } : { currentWindow: true };
    chrome.tabs.query(q, (tabs) => {
      const urls = [];
      const seen = new Set();
      for (const t of tabs || []) {
        const u = String((t && t.url) || "").trim();
        if (/^https?:\/\/(?:www\.)?zhipin\.com\/job_detail\/[A-Za-z0-9~_-]+\.html/i.test(u) && !seen.has(u)) {
          seen.add(u);
          urls.push(u);
        }
      }
      resolve(urls);
    });
  });
}

async function requestBatchGreetPreview(payload) {
  const origin = await getServerOrigin();
  return fetchJsonWithTimeout(
    `${origin}/api/batch-greet/preview`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json; charset=utf-8" },
      body: JSON.stringify(payload || {}),
    },
    18000
  );
}

async function requestBatchGreetStart(payload) {
  const origin = await getServerOrigin();
  return fetchJsonWithTimeout(
    `${origin}/api/batch-greet/start`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json; charset=utf-8" },
      body: JSON.stringify(payload || {}),
    },
    10000
  );
}

async function requestBatchGreetStop() {
  const origin = await getServerOrigin();
  return fetchJsonWithTimeout(`${origin}/api/batch-greet/stop`, {
    method: "POST",
    headers: { "Content-Type": "application/json; charset=utf-8" },
    body: JSON.stringify({}),
  });
}

async function requestBatchGreetStatus() {
  const origin = await getServerOrigin();
  return fetchJsonWithTimeout(`${origin}/api/batch-greet/status`, { method: "GET" });
}

const SEVERE_SIGNAL_FLAGS = new Set([
  "JOB_CLOSED",
  "ZOMBIE_ACTIVE",
  "AGENCY_OUTSOURCE",
  "CROSS_COMPANY_DUP",
]);

function updateTabBadge(tabId, match, signal) {
  if (typeof tabId !== "number" || !chrome.action) return;
  if (!match || typeof match.score !== "number") {
    chrome.action.setBadgeText({ tabId, text: "" }).catch(() => {});
    return;
  }
  const flags = (signal && Array.isArray(signal.flags)) ? signal.flags : [];
  const hasSevereRisk = flags.some((f) => SEVERE_SIGNAL_FLAGS.has(f));
  const isClosed = flags.includes("JOB_CLOSED");
  const color = hasSevereRisk ? "#dc2626" : (TIER_BADGE_COLORS[match.route_tier] || "#2563eb");
  const text = isClosed ? "停" : String(match.score);
  chrome.action.setBadgeText({ tabId, text }).catch(() => {});
  chrome.action.setBadgeBackgroundColor({ tabId, color }).catch(() => {});
}

function broadcastState(tabId, windowId, entry) {
  chrome.runtime.sendMessage({
    type: "SIDEPANEL_STATE_UPDATED",
    tabId,
    windowId,
    state: entry,
  }).catch(() => {
    // Sidepanel might not be open; ignore.
  });
}

async function scoreAndStoreForTab(tabId, windowId, payload) {
  const prev = tabStates.get(tabId) || {};
  const pending = {
    ...prev,
    windowId,
    payload,
    loading: true,
    error: "",
    updatedAt: Date.now(),
  };
  tabStates.set(tabId, pending);
  broadcastState(tabId, windowId, pending);

  try {
    const result = await requestScoreAdhoc({
      ...payload,
      include_greetings: true,
    });
    const next = {
      windowId,
      payload,
      result,
      loading: false,
      error: "",
      offline: false,
      updatedAt: Date.now(),
    };
    tabStates.set(tabId, next);
    updateTabBadge(tabId, result.match, result.signal);
    broadcastState(tabId, windowId, next);
    return next;
  } catch (err) {
    const msg = (err && err.message) || "评分请求失败";
    const isNetworkErr = /Failed to fetch|NetworkError|超时|无法连接/i.test(msg);
    const failed = {
      windowId,
      payload,
      result: null,
      loading: false,
      error: isNetworkErr ? "未检测到本地服务（127.0.0.1:8765）" : msg,
      offline: isNetworkErr,
      updatedAt: Date.now(),
    };
    tabStates.set(tabId, failed);
    updateTabBadge(tabId, null);
    broadcastState(tabId, windowId, failed);
    return failed;
  }
}

if (chrome.contextMenus) {
  chrome.contextMenus.onClicked.addListener(async (info, tab) => {
    if (info.menuItemId !== CONTEXT_MENU_ID) return;
    const text = String(info.selectionText || "").trim();
    if (!text || !tab || typeof tab.id !== "number") return;

    if (chrome.sidePanel && chrome.sidePanel.open) {
      chrome.sidePanel.open({ tabId: tab.id }).catch(() => {});
    }
    await scoreAndStoreForTab(tab.id, tab.windowId, {
      title: "",
      company: "",
      jd: text,
      job_url: tab.url || "",
      source: "extension_selection",
    });
  });
}

function queryActiveTabForWindow(windowId, callback) {
  const queryInfo = typeof windowId === "number"
    ? { active: true, windowId }
    : { active: true, currentWindow: true };
  chrome.tabs.query(queryInfo, (tabs) => {
    callback((tabs && tabs[0]) || null);
  });
}

chrome.tabs.onRemoved.addListener((tabId) => {
  tabStates.delete(tabId);
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!message || typeof message !== "object") return false;

  if (message.type === "BOSS_JD_DETECTED") {
    const tabId = sender && sender.tab ? sender.tab.id : null;
    const windowId = sender && sender.tab ? sender.tab.windowId : null;
    if (typeof tabId !== "number") {
      sendResponse({ ok: false });
      return false;
    }
    scoreAndStoreForTab(tabId, windowId, {
      ...message.payload,
      source: "extension_boss",
    }).then((entry) => sendResponse({ ok: true, entry }));
    return true;
  }

  if (message.type === "CHECK_HEALTH") {
    checkLocalHealth().then((status) => sendResponse(status));
    return true;
  }

  if (message.type === "GET_ACTIVE_TAB_STATE") {
    queryActiveTabForWindow(message.windowId, (tab) => {
      if (!tab || typeof tab.id !== "number") {
        sendResponse({ ok: false, tabId: null, windowId: null, state: null });
        return;
      }
      sendResponse({
        ok: true,
        tabId: tab.id,
        windowId: tab.windowId,
        url: tab.url || "",
        state: tabStates.get(tab.id) || null,
      });
    });
    return true;
  }

  if (message.type === "REQUEST_RESCAN") {
    queryActiveTabForWindow(message.windowId, (tab) => {
      if (!tab || typeof tab.id !== "number") {
        sendResponse({ ok: false, error: "未找到当前活动标签页" });
        return;
      }
      if (!/^https:\/\/www\.zhipin\.com\//i.test(tab.url || "")) {
        sendResponse({ ok: false, notBoss: true, error: "当前标签页不是 BOSS 直聘网页，可使用下方手动粘贴或划词右键评估" });
        return;
      }
      chrome.tabs.sendMessage(tab.id, { type: "RESCAN_BOSS_JD" }, (resp) => {
        if (chrome.runtime.lastError) {
          sendResponse({ ok: false, error: "当前 BOSS 页面尚未就绪，请刷新页面后重试" });
          return;
        }
        if (resp && resp.ok && resp.payload && resp.payload.jd) {
          scoreAndStoreForTab(tab.id, tab.windowId, {
            ...resp.payload,
            source: "extension_boss",
          }).then((entry) => sendResponse({ ok: true, tabId: tab.id, windowId: tab.windowId, entry }));
        } else {
          sendResponse({ ok: false, error: (resp && resp.error) || "当前页面暂未识别到职位 JD 正文" });
        }
      });
    });
    return true;
  }

  if (message.type === "MANUAL_SCORE") {
    queryActiveTabForWindow(message.windowId, (tab) => {
      const tabId = tab && typeof tab.id === "number" ? tab.id : -1;
      const windowId = tab && typeof tab.windowId === "number" ? tab.windowId : message.windowId;
      scoreAndStoreForTab(tabId, windowId, {
        ...(message.payload || {}),
        source: "extension_manual",
      }).then((entry) => sendResponse({ ok: true, tabId, windowId, entry }));
    });
    return true;
  }

  if (message.type === "OPEN_MASTER_FOLDER") {
    requestOpenMasterFolder(message.template)
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: err.message || "打开母版文件夹失败" }));
    return true;
  }

  if (message.type === "OPEN_OUTPUT_FOLDER") {
    requestOpenOutputFolder(message.jobId, message.dirName)
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: err.message || "打开定制简历文件夹失败" }));
    return true;
  }

  if (message.type === "SAVE_MASTER_CUSTOM_GREETING") {
    requestSaveMasterCustomGreeting(message.template, message.text)
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: err.message || "保存自定义招呼语失败" }));
    return true;
  }

  if (message.type === "SAVE_EXTENSION_JOB") {
    requestSaveExtensionJob(message.payload)
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: err.message || "保存到本地池失败" }));
    return true;
  }

  if (message.type === "GET_INTERVIEW_MASTERS") {
    requestInterviewMasters()
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: err.message || "读取面试母版失败" }));
    return true;
  }

  if (message.type === "SAVE_INTERVIEW_CUSTOM_INTRO") {
    requestSaveInterviewCustomIntro(message.payload)
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: err.message || "保存自定义面试内容失败" }));
    return true;
  }

  if (message.type === "GET_JOB_OUTPUT_ARTIFACTS") {
    requestJobOutputArtifacts(message.jobId, message.dirName)
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: err.message || "读取岗位产物失败" }));
    return true;
  }

  if (message.type === "BATCH_GREET_PREVIEW") {
    queryBossJobUrlsInWindow(message.windowId)
      .then((urls) =>
        requestBatchGreetPreview({
          ...(message.payload || {}),
          target_urls: urls,
        }).then((data) => sendResponse({ ok: true, data, windowUrlsCount: urls.length }))
      )
      .catch((err) => sendResponse({ ok: false, error: err.message || "扫描岗位标签页失败" }));
    return true;
  }

  if (message.type === "BATCH_GREET_START") {
    queryBossJobUrlsInWindow(message.windowId)
      .then((urls) =>
        requestBatchGreetStart({
          ...(message.payload || {}),
          target_urls: urls,
        }).then((data) => sendResponse({ ok: true, data }))
      )
      .catch((err) => sendResponse({ ok: false, error: err.message || "启动自动打招呼失败" }));
    return true;
  }

  if (message.type === "BATCH_GREET_STOP") {
    requestBatchGreetStop()
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: err.message || "停止自动打招呼失败" }));
    return true;
  }

  if (message.type === "BATCH_GREET_STATUS") {
    requestBatchGreetStatus()
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: err.message || "查询自动打招呼状态失败" }));
    return true;
  }

  return false;
});
