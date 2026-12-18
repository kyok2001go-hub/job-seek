"use strict";

(() => {
  const TEMPLATE_SHORT_LABELS = {
    M1: "M1·企业AI平台与提效",
    M2: "M2·行业垂直AI与SaaS",
    M3: "M3·C端AI与AIGC增长",
    NONE: "无合适母版",
  };
  const MODULE_SHORT_LABELS = {
    eval_metric: "评测闭环",
    ai_coding: "AI Coding",
    data_rag_depth: "深度RAG/数据",
    pmo_team: "交付带教",
    overseas_hard: "海外运营硬要求",
  };

  const SOURCE_LABELS = {
    extension_boss: "BOSS 网页自动识别",
    extension_selection: "划词右键速评",
    extension_manual: "手动粘贴速评",
  };

  const SIGNAL_FLAG_LABELS = {
    JOB_CLOSED: "岗位已关闭/停招",
    ZOMBIE_ACTIVE: "疑似僵尸岗",
    AGENCY_OUTSOURCE: "猎头/外包代招",
    CROSS_COMPANY_DUP: "跨公司重复JD",
    LONG_HANGING: "长期挂岗≥30天",
    LOW_ACTIVE: "活跃度偏低",
  };

  const INTERVIEW_PERSONA_TABS = [
    { key: "A", shortLabel: "A·平台提效", fullLabel: "A · 企业AI平台与提效" },
    { key: "B", shortLabel: "B·垂直SaaS", fullLabel: "B · 行业垂直AI与SaaS" },
    { key: "C", shortLabel: "C·C端增长", fullLabel: "C · C端AI与AIGC增长" },
  ];

  const INTERVIEW_DURATION_META = [
    { key: "1min", label: "1分钟", seconds: 60 },
    { key: "2min", label: "2分钟", seconds: 120 },
    { key: "3min", label: "3分钟", seconds: 180 },
  ];

  const el = {
    healthDot: document.getElementById("healthDot"),
    healthText: document.getElementById("healthText"),
    rescanBtn: document.getElementById("rescanBtn"),
    offlineCard: document.getElementById("offlineCard"),
    startCmdText: document.getElementById("startCmdText"),
    copyCmdBtn: document.getElementById("copyCmdBtn"),
    retryHealthBtn: document.getElementById("retryHealthBtn"),
    batchGreetCard: document.getElementById("batchGreetCard"),
    batchGreetBadge: document.getElementById("batchGreetBadge"),
    toggleBatchGreetPanelBtn: document.getElementById("toggleBatchGreetPanelBtn"),
    startBatchGreetBtn: document.getElementById("startBatchGreetBtn"),
    stopBatchGreetBtn: document.getElementById("stopBatchGreetBtn"),
    batchGreetPanel: document.getElementById("batchGreetPanel"),
    emptyCard: document.getElementById("emptyCard"),
    emptyTitle: document.getElementById("emptyTitle"),
    emptyDesc: document.getElementById("emptyDesc"),
    resultMain: document.getElementById("resultMain"),
    jobTitle: document.getElementById("jobTitle"),
    jobSalary: document.getElementById("jobSalary"),
    jobMeta: document.getElementById("jobMeta"),
    signalPopover: document.getElementById("signalPopover"),
    companyBizRow: document.getElementById("companyBizRow"),
    workAddressRow: document.getElementById("workAddressRow"),
    domainTags: document.getElementById("domainTags"),
    mainTabs: document.getElementById("mainTabs"),
    mainTabMatch: document.getElementById("mainTabMatch"),
    mainTabInterview: document.getElementById("mainTabInterview"),
    matchTabPane: document.getElementById("matchTabPane"),
    interviewTabPane: document.getElementById("interviewTabPane"),
    interviewPane: document.getElementById("interviewPane"),
    matchRecTpl: document.getElementById("matchRecTpl"),
    matchTierBadge: document.getElementById("matchTierBadge"),
    matchReason: document.getElementById("matchReason"),
    tplGrid: document.getElementById("tplGrid"),
    dimLine: document.getElementById("dimLine"),
    hardFailBox: document.getElementById("hardFailBox"),
    matchMetaLines: document.getElementById("matchMetaLines"),
    saveBar: document.getElementById("saveBar"),
    saveStatusRow: document.getElementById("saveStatusRow"),
    saveJobBtn: document.getElementById("saveJobBtn"),
    toggleStarBtn: document.getElementById("toggleStarBtn"),
    savedStatusBadge: document.getElementById("savedStatusBadge"),
    bossChatBadge: document.getElementById("bossChatBadge"),
    markGreetedBtn: document.getElementById("markGreetedBtn"),
    openTailoredDirBtn: document.getElementById("openTailoredDirBtn"),
    savedCmdRow: document.getElementById("savedCmdRow"),
    savedJobIdTag: document.getElementById("savedJobIdTag"),
    copyPatchCmdBtn: document.getElementById("copyPatchCmdBtn"),
    copyFullCmdBtn: document.getElementById("copyFullCmdBtn"),
    openMasterDirBtn: document.getElementById("openMasterDirBtn"),
    greetingTabs: document.getElementById("greetingTabs"),
    greetingStaleWarn: document.getElementById("greetingStaleWarn"),
    greetingList: document.getElementById("greetingList"),
    manualTitle: document.getElementById("manualTitle"),
    manualCompany: document.getElementById("manualCompany"),
    manualJd: document.getElementById("manualJd"),
    manualClearBtn: document.getElementById("manualClearBtn"),
    manualSubmitBtn: document.getElementById("manualSubmitBtn"),
    toast: document.getElementById("toast"),
  };

  let myWindowId = null;
  let activeTabId = null;
  let currentPayload = null;
  let currentResult = null;
  let activeGreetingTpl = "M1";
  let editingCustomGreetingTpl = "";
  let savingCustomGreeting = false;
  let activeMainTab = "match";
  let interviewMastersData = null;
  let interviewPrepMdCache = { jobId: "", text: "" };
  let activeInterviewPersona = "A";
  let activeInterviewDuration = "2min";
  let editingCustomIntroKey = "";
  let savingCustomIntro = false;
  let interviewTimerHandle = null;
  let interviewTimerRemain = 120;
  let interviewTimerRunning = false;
  let savingJob = false;
  let toastTimer = null;
  let batchGreetPollTimer = null;
  let batchGreetPreviewing = false;
  let batchGreetStopping = false;
  let batchGreetPanelExpanded = false;
  let batchGreetHasPanelContent = false;

  function resolveOwnWindowId() {
    return new Promise((resolve) => {
      if (typeof myWindowId === "number") {
        resolve(myWindowId);
        return;
      }
      if (chrome.windows && chrome.windows.getCurrent) {
        chrome.windows.getCurrent((win) => {
          if (win && typeof win.id === "number") {
            myWindowId = win.id;
          }
          resolve(myWindowId);
        });
      } else {
        resolve(null);
      }
    });
  }

  function showToast(msg) {
    el.toast.textContent = String(msg || "");
    el.toast.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.toast.classList.remove("show"), 2000);
  }

  async function copyText(text, okMsg) {
    try {
      await navigator.clipboard.writeText(String(text || ""));
      showToast(okMsg || "已复制到剪贴板");
    } catch {
      showToast("复制失败，请手动选中复制");
    }
  }

  function parseGreetingSections(content) {
    const raw = String(content || "").trim();
    if (!raw) return [];
    const lines = raw.split(/\r?\n/);
    const sections = [];
    let current = null;
    for (const line of lines) {
      const m = line.trim().match(/^【(.+?)】$/);
      if (m) {
        if (current) sections.push(current);
        current = { title: m[1].trim(), lines: [] };
      } else {
        if (!current) current = { title: "通用打招呼话术", lines: [] };
        current.lines.push(line);
      }
    }
    if (current) sections.push(current);
    return sections
      .map((s) => ({ title: s.title, body: s.lines.join("\n").trim() }))
      .filter((s) => s.body);
  }

  function setHealthUi(online, detail) {
    el.healthDot.classList.toggle("online", Boolean(online));
    el.healthDot.classList.toggle("offline", !online);
    el.healthText.textContent = online ? "本地引擎在线" : "本地引擎离线";
    el.offlineCard.style.display = online ? "none" : "block";
    if (!online && detail) {
      el.healthText.title = detail;
    }
  }

  function renderGreetingsPanel() {
    el.greetingTabs.textContent = "";
    el.greetingList.textContent = "";
    el.greetingStaleWarn.style.display = "none";

    const greetings = currentResult && currentResult.greetings;
    const byId = (greetings && greetings.by_id) || {};
    const recTpl = String((currentResult && currentResult.match && currentResult.match.best_template) || "").toUpperCase();

    for (const tid of ["M1", "M2", "M3"]) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `sp-gtab${activeGreetingTpl === tid ? " is-active" : ""}`;
      btn.textContent = recTpl === tid ? `${tid} ★` : tid;
      btn.addEventListener("click", () => {
        activeGreetingTpl = tid;
        editingCustomGreetingTpl = "";
        renderGreetingsPanel();
      });
      el.greetingTabs.appendChild(btn);
    }

    const rec = byId[activeGreetingTpl];
    if (rec && rec.stale) {
      el.greetingStaleWarn.style.display = "block";
      el.greetingStaleWarn.textContent = `提示：${activeGreetingTpl} 简历母版比话术更新，建议按需同步刷新。`;
    }

    const kwCard = createJdKeywordsCard(activeGreetingTpl);
    if (kwCard) {
      el.greetingList.appendChild(kwCard);
    }

    if (!rec) {
      const empty = document.createElement("div");
      empty.className = "sp-empty-desc";
      empty.textContent = `暂未读取到 ${activeGreetingTpl} 话术文件`;
      el.greetingList.appendChild(empty);
      return;
    }

    const customText = String(rec.custom_greeting || "").trim();
    el.greetingList.appendChild(createCustomGreetingCard(activeGreetingTpl, customText));

    const sections = parseGreetingSections(rec.content);
    if (!sections.length) {
      const empty = document.createElement("div");
      empty.className = "sp-empty-desc";
      empty.textContent = `${activeGreetingTpl} 暂无通用话术内容`;
      el.greetingList.appendChild(empty);
      return;
    }
    for (const sec of sections) {
      const charCount = sec.body.replace(/\s+/g, "").length;
      el.greetingList.appendChild(createGreetingItemCard(`${sec.title}（${charCount}字）`, sec.body, false));
    }
  }

  function updateLocalCustomGreetingCache(templateId, savedText) {
    const greetings = currentResult && currentResult.greetings;
    if (!greetings) return;
    if (greetings.by_id && greetings.by_id[templateId]) {
      greetings.by_id[templateId].custom_greeting = savedText;
    }
    if (Array.isArray(greetings.templates)) {
      const item = greetings.templates.find((t) => t && t.id === templateId);
      if (item) item.custom_greeting = savedText;
    }
  }

  function saveCustomGreeting(templateId, rawText, saveBtn) {
    if (savingCustomGreeting) return;
    const text = String(rawText || "").trim();
    if (text.length > 2000) {
      showToast("自定义招呼语不能超过 2000 字");
      return;
    }
    savingCustomGreeting = true;
    if (saveBtn) {
      saveBtn.disabled = true;
      saveBtn.textContent = "保存中...";
    }
    chrome.runtime.sendMessage(
      { type: "SAVE_MASTER_CUSTOM_GREETING", template: templateId, text },
      (resp) => {
        savingCustomGreeting = false;
        if (resp && resp.ok) {
          const saved = String((resp.data && resp.data.text) ?? text).trim();
          updateLocalCustomGreetingCache(templateId, saved);
          editingCustomGreetingTpl = "";
          renderGreetingsPanel();
          showToast(saved ? `已保存 ${templateId} 自定义招呼语` : `已清空 ${templateId} 自定义招呼语`);
        } else {
          if (saveBtn) {
            saveBtn.disabled = false;
            saveBtn.textContent = "保存";
          }
          showToast((resp && resp.error) || "保存自定义招呼语失败");
        }
      }
    );
  }

  function handleKeywordChipClick(word) {
    const text = String(word || "").trim();
    if (!text) return;
    if (editingCustomGreetingTpl && editingCustomGreetingTpl === activeGreetingTpl) {
      const textarea = el.greetingList.querySelector(".sp-custom-textarea");
      if (textarea) {
        const start = typeof textarea.selectionStart === "number" ? textarea.selectionStart : textarea.value.length;
        const end = typeof textarea.selectionEnd === "number" ? textarea.selectionEnd : start;
        const nextVal = textarea.value.slice(0, start) + text + textarea.value.slice(end);
        if (nextVal.length <= 2000) {
          textarea.value = nextVal;
          const pos = start + text.length;
          textarea.focus();
          textarea.setSelectionRange(pos, pos);
          textarea.dispatchEvent(new Event("input", { bubbles: true }));
          showToast(`已插入：${text}`);
          return;
        }
      }
    }
    copyText(text, `已复制关键词：${text}`);
  }

  function createJdKeywordsCard(templateId) {
    const gk = currentResult && currentResult.match && currentResult.match.greeting_keywords;
    if (!gk || typeof gk !== "object") return null;

    const byTpl = (gk.by_template && gk.by_template[templateId]) || {};
    const rawColored = Array.isArray(byTpl.items) ? byTpl.items : [];
    const matched = Array.isArray(byTpl.matched) ? byTpl.matched : [];
    const patchable = Array.isArray(byTpl.patchable) ? byTpl.patchable : [];
    const domainTags = Array.isArray(gk.domain_tags) ? gk.domain_tags : [];
    const skillTags = Array.isArray(gk.skill_tags) ? gk.skill_tags : [];
    const forbidden = Array.isArray(gk.forbidden) ? gk.forbidden : [];

    if (!rawColored.length && !matched.length && !patchable.length && !domainTags.length && !skillTags.length && !forbidden.length) {
      return null;
    }

    const box = document.createElement("div");
    box.className = "sp-greet-item sp-jd-kw-card";

    const head = document.createElement("div");
    head.className = "sp-greet-item-head";

    const titleWrap = document.createElement("div");
    titleWrap.className = "sp-jd-kw-title-wrap";
    const tSpan = document.createElement("span");
    tSpan.className = "sp-greet-item-title";
    tSpan.textContent = "JD 原文高价值词";
    const subSpan = document.createElement("span");
    subSpan.className = "sp-jd-kw-hint";
    subSpan.textContent = editingCustomGreetingTpl === templateId ? "点词插入编辑框" : "点词复制 · 绿=母版已覆盖";
    titleWrap.append(tSpan, subSpan);

    const copyPack = [];
    const seenPack = new Set();
    const packSource = rawColored.length
      ? rawColored.map((it) => it && it.text)
      : [...domainTags, ...matched, ...skillTags];
    for (const w of packSource) {
      if (w && !seenPack.has(w)) {
        seenPack.add(w);
        copyPack.push(w);
      }
    }

    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "sp-btn sp-btn-xs";
    copyBtn.textContent = "复制词包";
    copyBtn.disabled = copyPack.length === 0;
    copyBtn.title = "一键复制当前岗位 JD 提取的高价值原始关键词（不含未实操红线词）";
    copyBtn.addEventListener("click", () => {
      if (!copyPack.length) return;
      copyText(copyPack.join("、"), `已复制 ${copyPack.length} 个 JD 高价值词`);
    });

    head.append(titleWrap, copyBtn);
    box.appendChild(head);

    const chipsWrap = document.createElement("div");
    chipsWrap.className = "sp-jd-kw-chips";

    const appendChip = (text, cls, title) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `sp-jd-kw-chip ${cls}`;
      btn.textContent = text;
      btn.title = title;
      btn.addEventListener("click", () => handleKeywordChipClick(text));
      chipsWrap.appendChild(btn);
    };

    if (rawColored.length) {
      for (const item of rawColored) {
        if (!item || !item.text) continue;
        const cls = item.kind === "matched"
          ? "is-matched"
          : (item.kind === "patchable" ? "is-patchable" : "is-domain");
        appendChip(item.text, cls, item.hint || "JD 原文高价值词（点击复制/插入）");
      }
    } else {
      for (const w of matched) {
        appendChip(w, "is-matched", `${templateId} 已覆盖的 JD 核心词（放心直写，点击复制/插入）`);
      }
      for (const w of domainTags) {
        appendChip(w, "is-domain", "当前岗位业务领域（适合开篇点出行业场景，点击复制/插入）");
      }
      for (const w of patchable) {
        appendChip(w, "is-patchable", `${templateId} 未重点展示但事实库可补齐（按需提及，点击复制/插入）`);
      }
      for (const w of skillTags) {
        appendChip(w, "is-skill", "BOSS 职位自带技能标签（轻量参考，点击复制/插入）");
      }
    }

    if (chipsWrap.childElementCount > 0) {
      box.appendChild(chipsWrap);
    }

    if (forbidden.length) {
      const fbRow = document.createElement("div");
      fbRow.className = "sp-jd-kw-forbidden";
      fbRow.textContent = `避开未实操：${forbidden.join("、")}`;
      box.appendChild(fbRow);
    }

    return box;
  }

  function createCustomGreetingCard(templateId, customText) {
    const isEditing = editingCustomGreetingTpl === templateId;
    const box = document.createElement("div");
    box.className = "sp-greet-item is-custom";

    const head = document.createElement("div");
    head.className = "sp-greet-item-head";
    const tSpan = document.createElement("span");
    tSpan.className = "sp-greet-item-title";
    const charCount = customText.replace(/\s+/g, "").length;
    tSpan.textContent = customText
      ? `自定义招呼语（${charCount}字）`
      : "自定义招呼语（未设置）";

    const actions = document.createElement("div");
    actions.className = "sp-custom-actions";

    if (!isEditing) {
      const editBtn = document.createElement("button");
      editBtn.type = "button";
      editBtn.className = "sp-btn sp-btn-sm";
      editBtn.textContent = "编辑";
      editBtn.addEventListener("click", () => {
        editingCustomGreetingTpl = templateId;
        renderGreetingsPanel();
      });

      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "sp-btn sp-greet-copy-btn sp-btn-primary";
      copyBtn.textContent = "复制";
      copyBtn.disabled = !customText;
      copyBtn.title = customText ? `复制 ${templateId} 自定义招呼语` : "请先点击编辑录入自定义招呼语";
      copyBtn.addEventListener("click", () => {
        if (!customText) return;
        copyText(customText, `已复制 ${templateId} 自定义招呼语`);
      });

      actions.append(editBtn, copyBtn);
    }
    head.append(tSpan, actions);
    box.appendChild(head);

    if (isEditing) {
      const wrap = document.createElement("div");
      wrap.className = "sp-custom-edit-wrap";

      const textarea = document.createElement("textarea");
      textarea.className = "sp-custom-textarea";
      textarea.rows = 5;
      textarea.maxLength = 2000;
      textarea.placeholder = `输入 ${templateId} 自定义打招呼用语（保存后与本地看岗页实时同步，Ctrl+Enter 保存 / Esc 取消）...`;
      textarea.value = customText;

      const bar = document.createElement("div");
      bar.className = "sp-custom-edit-bar";

      const counter = document.createElement("span");
      counter.className = "sp-custom-char-count";
      counter.textContent = `${textarea.value.length} / 2000`;

      textarea.addEventListener("input", () => {
        counter.textContent = `${textarea.value.length} / 2000`;
      });

      const btnGroup = document.createElement("div");
      btnGroup.className = "sp-custom-actions";

      const clearBtn = document.createElement("button");
      clearBtn.type = "button";
      clearBtn.className = "sp-btn sp-btn-sm";
      clearBtn.textContent = "清空";
      clearBtn.addEventListener("click", () => {
        textarea.value = "";
        counter.textContent = "0 / 2000";
        textarea.focus();
      });

      const cancelBtn = document.createElement("button");
      cancelBtn.type = "button";
      cancelBtn.className = "sp-btn sp-btn-sm";
      cancelBtn.textContent = "取消";
      cancelBtn.addEventListener("click", () => {
        editingCustomGreetingTpl = "";
        renderGreetingsPanel();
      });

      const saveBtn = document.createElement("button");
      saveBtn.type = "button";
      saveBtn.className = "sp-btn sp-btn-sm sp-btn-primary";
      saveBtn.textContent = "保存";
      saveBtn.addEventListener("click", () => {
        saveCustomGreeting(templateId, textarea.value, saveBtn);
      });

      textarea.addEventListener("keydown", (e) => {
        if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
          e.preventDefault();
          saveCustomGreeting(templateId, textarea.value, saveBtn);
        } else if (e.key === "Escape") {
          e.preventDefault();
          editingCustomGreetingTpl = "";
          renderGreetingsPanel();
        }
      });

      btnGroup.append(clearBtn, cancelBtn, saveBtn);
      bar.append(counter, btnGroup);
      wrap.append(textarea, bar);
      box.appendChild(wrap);

      setTimeout(() => {
        textarea.focus();
        const len = textarea.value.length;
        textarea.setSelectionRange(len, len);
      }, 0);
    } else {
      const body = document.createElement("div");
      body.className = customText ? "sp-greet-item-body" : "sp-greet-item-body sp-custom-empty";
      body.textContent = customText || "尚未设置自定义打招呼用语，点击右上角「编辑」录入（与本地看岗页实时同步）。";
      box.appendChild(body);
    }

    return box;
  }

  function createGreetingItemCard(title, bodyText, isCustom) {
    const box = document.createElement("div");
    box.className = `sp-greet-item${isCustom ? " is-custom" : ""}`;

    const head = document.createElement("div");
    head.className = "sp-greet-item-head";
    const tSpan = document.createElement("span");
    tSpan.className = "sp-greet-item-title";
    tSpan.textContent = title;
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = `sp-btn sp-greet-copy-btn${isCustom ? " sp-btn-primary" : ""}`;
    copyBtn.textContent = "复制";
    copyBtn.addEventListener("click", () => copyText(bodyText, `已复制：${title}`));
    head.append(tSpan, copyBtn);

    const body = document.createElement("div");
    body.className = "sp-greet-item-body";
    body.textContent = bodyText;

    box.append(head, body);
    return box;
  }

  function closeSignalPopover() {
    if (el.signalPopover) {
      el.signalPopover.style.display = "none";
      el.signalPopover.textContent = "";
    }
  }

  function renderSignalPopover(sig) {
    if (!el.signalPopover || !sig) return;
    el.signalPopover.textContent = "";

    const head = document.createElement("div");
    head.className = "sp-pop-head";
    const title = document.createElement("span");
    title.className = "sp-pop-title";
    title.textContent = `有效性 ${sig.tier || "-"} · ${sig.score ?? 0} 分（${sig.tier_label || ""}）`;
    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "sp-pop-close";
    closeBtn.textContent = "×";
    closeBtn.setAttribute("aria-label", "关闭有效性明细");
    closeBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      closeSignalPopover();
    });
    head.append(title, closeBtn);
    el.signalPopover.appendChild(head);

    const flags = Array.isArray(sig.flags) ? sig.flags : [];
    if (flags.length) {
      const fBox = document.createElement("div");
      fBox.className = "sp-pop-flags";
      const flagNames = flags.map((f) => SIGNAL_FLAG_LABELS[f] || f).join(" · ");
      const capNote = (typeof sig.raw_score === "number" && sig.raw_score > sig.score)
        ? `（原始 ${sig.raw_score} 分 → 封顶 ${sig.score} 分）`
        : "";
      fBox.textContent = `红旗预警：${flagNames}${capNote}`;
      el.signalPopover.appendChild(fBox);
    }

    const sub = sig.subscores || {};
    const dimBox = document.createElement("div");
    dimBox.className = "sp-pop-dims";
    dimBox.textContent = `活跃 ${sub.activity ?? 0}/35 · 主体 ${sub.authority ?? 0}/25 · JD ${sub.jd_quality ?? 0}/25 · 薪酬 ${sub.salary ?? 0}/15`;
    el.signalPopover.appendChild(dimBox);

    const meta = sig.meta || {};
    if (meta.first_seen_at && meta.history_span_days > 0) {
      const histLine = document.createElement("div");
      histLine.className = "sp-pop-dims";
      histLine.textContent = `本地历史：首次见于 ${meta.first_seen_at}（已跨 ${meta.history_span_days} 天 · 出现 ${meta.history_runs || 1} 次）`;
      el.signalPopover.appendChild(histLine);
    }

    const risks = Array.isArray(sig.risks) ? sig.risks : [];
    if (risks.length) {
      const rLabel = document.createElement("div");
      rLabel.className = "sp-pop-section-label";
      rLabel.textContent = `风险提示（${risks.length}）`;
      const rUl = document.createElement("ul");
      rUl.className = "sp-pop-list is-risk";
      for (const r of risks) {
        const li = document.createElement("li");
        li.textContent = r;
        rUl.appendChild(li);
      }
      el.signalPopover.append(rLabel, rUl);
    }

    const positives = Array.isArray(sig.positives) ? sig.positives : [];
    if (positives.length) {
      const pLabel = document.createElement("div");
      pLabel.className = "sp-pop-section-label";
      pLabel.textContent = `正面信号（${positives.length}）`;
      const pUl = document.createElement("ul");
      pUl.className = "sp-pop-list is-pos";
      for (const p of positives) {
        const li = document.createElement("li");
        li.textContent = p;
        pUl.appendChild(li);
      }
      el.signalPopover.append(pLabel, pUl);
    }

    el.signalPopover.style.display = "block";
  }

  function renderResult(result) {
    closeSignalPopover();
    currentResult = result;
    if (!result || !result.match) {
      el.resultMain.style.display = "none";
      el.emptyCard.style.display = "block";
      return;
    }

    el.emptyCard.style.display = "none";
    el.resultMain.style.display = "block";

    const input = result.input_summary || {};
    const m = result.match;
    const domain = result.domain || {};

    el.jobTitle.textContent = input.title || "未识别到岗位名称";
    const localSalary = (result.local_status && result.local_status.saved_salary) || "";
    const displaySalary = input.salary || localSalary;
    if (displaySalary) {
      el.jobSalary.textContent = displaySalary;
      el.jobSalary.style.color = "";
    } else if (result.source === "extension_boss") {
      el.jobSalary.textContent = "薪资未明文";
      el.jobSalary.style.color = "#94a3b8";
    } else {
      el.jobSalary.textContent = "";
      el.jobSalary.style.color = "";
    }

    const skillsCount = Array.isArray(input.skills) ? input.skills.length : 0;
    el.jobMeta.textContent = "";
    if (input.company) {
      const compSpan = document.createElement("span");
      compSpan.className = "sp-company-highlight";
      compSpan.textContent = input.company;
      el.jobMeta.appendChild(compSpan);
    }
    const sig = result.signal || null;
    if (sig && sig.tier) {
      const sigBtn = document.createElement("button");
      sigBtn.type = "button";
      const hasFlag = Array.isArray(sig.flags) && sig.flags.length > 0;
      sigBtn.className = `sp-signal-pill sp-signal-tier-${sig.tier}`;
      sigBtn.textContent = `有效性 ${sig.tier} · ${sig.score ?? 0}${hasFlag ? " ⚠" : ""}`;
      sigBtn.title = "点击查看岗位有效性四维明细与红旗诊断";
      sigBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        if (el.signalPopover && el.signalPopover.style.display === "block") {
          closeSignalPopover();
        } else {
          renderSignalPopover(sig);
        }
      });
      el.jobMeta.appendChild(sigBtn);
    }
    const metaParts = [
      input.location,
      input.industry,
      skillsCount ? `技能${skillsCount}项` : "",
      SOURCE_LABELS[result.source] || result.source,
      `${input.jd_chars || 0}字 · ${result.elapsed_ms ?? 0}ms`,
    ].filter(Boolean);
    if (metaParts.length) {
      const restSpan = document.createElement("span");
      restSpan.className = "sp-job-meta-rest";
      restSpan.textContent = metaParts.join(" · ");
      el.jobMeta.appendChild(restSpan);
    }
    el.jobMeta.title = skillsCount ? `已提取技能标签：${input.skills.join("、")}` : "";

    // Row 1 under company: established_date + registered_capital (fallback to local saved_company_meta)
    const savedMeta = (result.local_status && result.local_status.saved_company_meta) || {};
    const established = String((currentPayload && currentPayload.established_date) || savedMeta.established_date || "").trim();
    const capital = String((currentPayload && currentPayload.registered_capital) || savedMeta.registered_capital || "").trim();
    const bizParts = [];
    if (established) bizParts.push(`成立：${established}`);
    if (capital) bizParts.push(`注册资金：${capital}`);
    if (bizParts.length) {
      el.companyBizRow.style.display = "block";
      el.companyBizRow.textContent = bizParts.join(" · ");
    } else {
      el.companyBizRow.style.display = "none";
      el.companyBizRow.textContent = "";
    }

    // Row 2 under company: work_address on its own line
    const workAddr = String((currentPayload && currentPayload.work_address) || savedMeta.work_address || "").trim();
    if (workAddr) {
      el.workAddressRow.style.display = "flex";
      el.workAddressRow.textContent = "";
      const addrSpan = document.createElement("span");
      addrSpan.className = "sp-work-addr-text";
      addrSpan.textContent = `📍 ${workAddr}`;
      const mapBtn = document.createElement("button");
      mapBtn.type = "button";
      mapBtn.className = "sp-work-addr-map-btn";
      mapBtn.textContent = "地图";
      mapBtn.title = `在百度地图中搜索：${workAddr}`;
      mapBtn.addEventListener("click", () => {
        const encodedAddr = encodeURIComponent(workAddr);
        const mapUrl = `https://map.baidu.com/search/${encodedAddr}/?querytype=s&da_src=shareurl&wd=${encodedAddr}&from=webmap`;
        openBatchGreetJobUrl(mapUrl);
      });
      el.workAddressRow.append(addrSpan, mapBtn);
    } else {
      el.workAddressRow.style.display = "none";
      el.workAddressRow.textContent = "";
    }

    el.domainTags.textContent = "";
    for (const item of (domain.tags || [])) {
      const tag = document.createElement("span");
      tag.className = "sp-domain-pill";
      tag.textContent = typeof item === "string" ? item : (item.name || "");
      if (tag.textContent) el.domainTags.appendChild(tag);
    }

    const liveLabels = (result.greetings && result.greetings.template_labels) || TEMPLATE_SHORT_LABELS;
    const bestCode = String(m.best_template || "NONE").toUpperCase();
    el.matchRecTpl.textContent = `推荐：${bestCode === "NONE" ? "无合适母版" : (liveLabels[bestCode] || bestCode)}`;
    el.matchRecTpl.title = m.best_template_label || liveLabels[bestCode] || bestCode;

    const tier = m.route_tier || "PATCH_REUSE";
    el.matchTierBadge.className = `sp-tier-badge sp-tier-${tier}`;
    el.matchTierBadge.textContent = `${m.score ?? 0}分 · ${m.route_label || tier}`;

    el.matchReason.textContent = m.reason || "";

    el.tplGrid.textContent = "";
    const scores = m.template_scores || {};
    for (const tid of ["M1", "M2", "M3"]) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `sp-tpl-btn${bestCode === tid ? " is-best" : ""}`;
      btn.title = `点击打开本地 ${tid} 母版文件夹`;
      const nameSpan = document.createElement("span");
      nameSpan.className = "sp-tpl-name";
      nameSpan.textContent = tid;
      const scoreSpan = document.createElement("span");
      scoreSpan.className = "sp-tpl-score";
      scoreSpan.textContent = `${scores[tid] ?? "-"} 分`;
      btn.append(nameSpan, scoreSpan);
      btn.addEventListener("click", () => {
        chrome.runtime.sendMessage({ type: "OPEN_MASTER_FOLDER", template: tid }, (resp) => {
          if (resp && resp.ok) showToast(`已打开母版目录（${tid}）`);
          else showToast((resp && resp.error) || "打开母版目录失败");
        });
      });
      el.tplGrid.appendChild(btn);
    }

    const sub = m.sub_scores || {};
    const fit = m.fit_scores || null;
    if (fit) {
      el.dimLine.textContent = `词覆盖 ${fit.F1_coverage ?? 0}/45 · 模块 ${fit.F2_modules ?? 0}/25 · 亲和 ${fit.F3_affinity ?? 0}/30 · 惩罚 ${fit.F4_penalty ?? 0}`;
    } else {
      el.dimLine.textContent = `原型 ${sub.archetype ?? 0}/40 · 词覆盖 ${sub.keywords ?? 0}/30 · 行业 ${sub.domain ?? 0}/20 · 惩罚 ${sub.penalty ?? 0}`;
    }

    if (Array.isArray(m.hard_fails) && m.hard_fails.length) {
      el.hardFailBox.style.display = "block";
      el.hardFailBox.textContent = `Hard Fail 预警：${m.hard_fails.join(" · ")}`;
    } else {
      el.hardFailBox.style.display = "none";
      el.hardFailBox.textContent = "";
    }

    el.matchMetaLines.textContent = "";
    const persona = m.persona || null;
    if (persona && Array.isArray(persona.patchable_modules) && persona.patchable_modules.length) {
      const pMods = persona.patchable_modules.map((x) => MODULE_SHORT_LABELS[x] || x);
      const modLine = document.createElement("div");
      modLine.textContent = `可插拔补齐：${pMods.join("、")}`;
      el.matchMetaLines.appendChild(modLine);
    }
    const missList = Array.isArray(m.missing_keywords) ? m.missing_keywords : [];
    const fbList = Array.isArray(m.forbidden_hits) ? m.forbidden_hits : [];

    const line1 = document.createElement("div");
    line1.textContent = `合法缺口词：${missList.length ? missList.join("、") : "无（核心词全覆盖）"}`;
    const line2 = document.createElement("div");
    line2.textContent = `Forbidden 隔离：${fbList.length ? fbList.join("、") : "无"}`;
    el.matchMetaLines.append(line1, line2);

    if (!String(input.title || "").trim()) {
      const warn = document.createElement("div");
      warn.className = "sp-title-warn";
      warn.textContent = "提示：当前未识别到岗位名称，原型/领域分可能偏低 10–20 分。";
      el.matchMetaLines.appendChild(warn);
    }

    activeGreetingTpl = ["M1", "M2", "M3"].includes(bestCode) ? bestCode : "M1";
    editingCustomGreetingTpl = "";
    const recPersona = String((m.persona && m.persona.primary) || "A").toUpperCase();
    activeInterviewPersona = ["A", "B", "C"].includes(recPersona) ? recPersona : "A";
    editingCustomIntroKey = "";
    interviewPrepMdCache = { jobId: "", text: "" };
    stopInterviewTimer();
    resetInterviewTimerForDuration(activeInterviewDuration);
    activeMainTab = "match";
    const hasPrep = Boolean(result && result.local_status && result.local_status.has_interview_prep);
    if (el.mainTabInterview) {
      el.mainTabInterview.textContent = hasPrep ? "面试准备 · 有" : "面试准备";
    }
    syncMainTabsUI();
    renderSaveBar();
    renderGreetingsPanel();
  }

  function sendRuntimeMessage(payload) {
    return new Promise((resolve) => {
      chrome.runtime.sendMessage(payload, (resp) => {
        if (chrome.runtime.lastError) {
          resolve({ ok: false, error: chrome.runtime.lastError.message || "扩展通信异常" });
          return;
        }
        resolve(resp || { ok: false, error: "无响应" });
      });
    });
  }

  function stopInterviewTimer() {
    if (interviewTimerHandle) {
      clearInterval(interviewTimerHandle);
      interviewTimerHandle = null;
    }
    interviewTimerRunning = false;
  }

  function resetInterviewTimerForDuration(durKey) {
    stopInterviewTimer();
    const meta = INTERVIEW_DURATION_META.find((d) => d.key === durKey) || INTERVIEW_DURATION_META[1];
    interviewTimerRemain = meta.seconds;
  }

  function formatTimerClock(sec) {
    const neg = sec < 0;
    const abs = Math.abs(sec);
    const mm = String(Math.floor(abs / 60)).padStart(2, "0");
    const ss = String(abs % 60).padStart(2, "0");
    return `${neg ? "-" : ""}${mm}:${ss}`;
  }

  function appendInlineFormatted(parent, text) {
    const raw = String(text || "");
    const pattern = /(\*\*[^*]+\*\*|`[^`]+`)/g;
    let lastIdx = 0;
    let match;
    while ((match = pattern.exec(raw)) !== null) {
      if (match.index > lastIdx) {
        parent.appendChild(document.createTextNode(raw.slice(lastIdx, match.index)));
      }
      const token = match[0];
      if (token.startsWith("**") && token.endsWith("**") && token.length > 4) {
        const strong = document.createElement("strong");
        strong.textContent = token.slice(2, -2);
        parent.appendChild(strong);
      } else if (token.startsWith("`") && token.endsWith("`") && token.length > 2) {
        const code = document.createElement("code");
        code.textContent = token.slice(1, -1);
        parent.appendChild(code);
      } else {
        parent.appendChild(document.createTextNode(token));
      }
      lastIdx = pattern.lastIndex;
    }
    if (lastIdx < raw.length) {
      parent.appendChild(document.createTextNode(raw.slice(lastIdx)));
    }
  }

  function renderSafeMarkdown(container, mdText) {
    container.textContent = "";
    const wrap = document.createElement("div");
    wrap.className = "sp-md-render";
    const lines = String(mdText || "").split(/\r?\n/);
    let i = 0;
    while (i < lines.length) {
      const trimmed = lines[i].trim();
      if (!trimmed) {
        i += 1;
        continue;
      }
      if (/^---+$/.test(trimmed)) {
        wrap.appendChild(document.createElement("hr"));
        i += 1;
        continue;
      }
      const hMatch = trimmed.match(/^(#{1,3})\s+(.+)$/);
      if (hMatch) {
        const lvl = hMatch[1].length;
        const hEl = document.createElement(lvl === 1 ? "h1" : (lvl === 2 ? "h2" : "h3"));
        appendInlineFormatted(hEl, hMatch[2].trim());
        wrap.appendChild(hEl);
        i += 1;
        continue;
      }
      if (trimmed.startsWith(">")) {
        const qLines = [];
        while (i < lines.length && lines[i].trim().startsWith(">")) {
          qLines.push(lines[i].trim().replace(/^>\s?/, ""));
          i += 1;
        }
        const bq = document.createElement("blockquote");
        appendInlineFormatted(bq, qLines.join(" "));
        wrap.appendChild(bq);
        continue;
      }
      if (/^[-*]\s+/.test(trimmed)) {
        const ul = document.createElement("ul");
        while (i < lines.length && /^[-*]\s+/.test(lines[i].trim())) {
          const li = document.createElement("li");
          appendInlineFormatted(li, lines[i].trim().replace(/^[-*]\s+/, ""));
          ul.appendChild(li);
          i += 1;
        }
        wrap.appendChild(ul);
        continue;
      }
      if (/^\d+\.\s+/.test(trimmed)) {
        const ol = document.createElement("ol");
        while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
          const li = document.createElement("li");
          appendInlineFormatted(li, lines[i].trim().replace(/^\d+\.\s+/, ""));
          ol.appendChild(li);
          i += 1;
        }
        wrap.appendChild(ol);
        continue;
      }
      const p = document.createElement("p");
      appendInlineFormatted(p, trimmed);
      wrap.appendChild(p);
      i += 1;
    }
    container.appendChild(wrap);
  }

  function syncMainTabsUI() {
    const isMatch = activeMainTab !== "interview";
    if (el.mainTabMatch) {
      el.mainTabMatch.classList.toggle("is-active", isMatch);
      el.mainTabMatch.setAttribute("aria-selected", String(isMatch));
    }
    if (el.mainTabInterview) {
      el.mainTabInterview.classList.toggle("is-active", !isMatch);
      el.mainTabInterview.setAttribute("aria-selected", String(!isMatch));
    }
    if (el.matchTabPane) {
      el.matchTabPane.style.display = isMatch ? "flex" : "none";
    }
    if (el.interviewTabPane) {
      el.interviewTabPane.style.display = isMatch ? "none" : "flex";
    }
    document.body.classList.toggle("sp-no-save-bar", !isMatch);
  }

  function switchMainTab(tabKey) {
    const next = tabKey === "interview" ? "interview" : "match";
    if (activeMainTab === next) return;
    activeMainTab = next;
    if (next !== "interview") {
      stopInterviewTimer();
      editingCustomIntroKey = "";
    }
    syncMainTabsUI();
    if (next === "interview") {
      loadAndRenderInterviewPane();
    }
  }

  async function saveCustomIntroValue(persona, duration, text, field = "script") {
    if (savingCustomIntro) return;
    savingCustomIntro = true;
    try {
      const resp = await sendRuntimeMessage({
        type: "SAVE_INTERVIEW_CUSTOM_INTRO",
        payload: { persona, duration, text, field },
      });
      if (!resp.ok || !resp.data) {
        throw new Error(resp.error || "保存失败");
      }
      if (interviewMastersData && interviewMastersData.by_persona && interviewMastersData.by_persona[persona]) {
        const rec = interviewMastersData.by_persona[persona];
        if (!rec.custom) rec.custom = {};
        if (resp.data.custom && typeof resp.data.custom === "object") {
          rec.custom = resp.data.custom;
        } else {
          if (!rec.custom[duration]) rec.custom[duration] = {};
          if (field === "outline") {
            const lines = String(text || "").split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
            rec.custom[duration].outline = lines;
          } else {
            rec.custom[duration].text = String(text || "").trim();
          }
        }
      }
      return resp.data;
    } finally {
      savingCustomIntro = false;
    }
  }

  async function loadAndRenderInterviewPane() {
    if (!el.interviewPane) return;
    el.interviewPane.textContent = "";
    const loading = document.createElement("div");
    loading.className = "sp-empty-desc";
    loading.textContent = "正在加载面试自我介绍与追问弹药库...";
    el.interviewPane.appendChild(loading);

    const ls = (currentResult && currentResult.local_status) || {};
    const jid = String(ls.job_id || "").trim();
    const hasPrep = Boolean(ls.has_interview_prep && jid);

    const tasks = [sendRuntimeMessage({ type: "GET_INTERVIEW_MASTERS" })];
    if (hasPrep && interviewPrepMdCache.jobId !== jid) {
      tasks.push(sendRuntimeMessage({
        type: "GET_JOB_OUTPUT_ARTIFACTS",
        jobId: jid,
        dirName: ls.latest_output_dir || "",
      }));
    }

    const [mastersResp, prepResp] = await Promise.all(tasks);
    if (activeMainTab !== "interview") return;

    if (mastersResp && mastersResp.ok && mastersResp.data) {
      interviewMastersData = mastersResp.data;
    } else if (!interviewMastersData) {
      el.interviewPane.textContent = "";
      const errEl = document.createElement("div");
      errEl.className = "sp-empty-desc";
      errEl.textContent = (mastersResp && mastersResp.error) || "读取本地面试母版失败";
      el.interviewPane.appendChild(errEl);
      return;
    }

    if (prepResp && prepResp.ok && prepResp.data) {
      interviewPrepMdCache = {
        jobId: jid,
        text: String(prepResp.data.interview_prep || "").trim(),
      };
    }

    renderInterviewPane();
  }

  function renderInterviewPane() {
    if (!el.interviewPane) return;
    const container = el.interviewPane;
    container.textContent = "";

    const data = interviewMastersData;
    const m = (currentResult && currentResult.match) || {};
    const recPersona = String((m.persona && m.persona.primary) || "A").toUpperCase();
    const validRecPersona = ["A", "B", "C"].includes(recPersona) ? recPersona : "A";
    const ls = (currentResult && currentResult.local_status) || {};
    const jid = String(ls.job_id || "").trim();

    // 0. If job has dedicated interview_prep.md, render it on top
    if (jid && interviewPrepMdCache.jobId === jid && interviewPrepMdCache.text) {
      const prepCard = document.createElement("div");
      prepCard.className = "sp-iv-section sp-iv-prep-md";
      renderSafeMarkdown(prepCard, interviewPrepMdCache.text);
      container.appendChild(prepCard);
    }

    // Sub-tabs row: A / B / C + optional copy prep command
    const subTabs = document.createElement("div");
    subTabs.className = "sp-greeting-tabs sp-iv-subtabs";
    subTabs.setAttribute("role", "tablist");
    for (const tab of INTERVIEW_PERSONA_TABS) {
      const btn = document.createElement("button");
      btn.type = "button";
      const isRec = validRecPersona === tab.key;
      const isActive = activeInterviewPersona === tab.key;
      btn.className = `sp-gtab sp-iv-tab${isActive ? " is-active" : ""}`;
      btn.textContent = isRec ? `${tab.shortLabel} ★` : tab.shortLabel;
      btn.title = isRec ? `${tab.fullLabel}（当前岗位最匹配）` : tab.fullLabel;
      btn.setAttribute("role", "tab");
      btn.setAttribute("aria-selected", String(isActive));
      btn.addEventListener("click", () => {
        activeInterviewPersona = tab.key;
        editingCustomIntroKey = "";
        stopInterviewTimer();
        renderInterviewPane();
      });
      subTabs.appendChild(btn);
    }
    container.appendChild(subTabs);

    if (jid) {
      const cmdRow = document.createElement("div");
      cmdRow.className = "sp-iv-cmd-row";
      const copyCmdBtn = document.createElement("button");
      copyCmdBtn.type = "button";
      copyCmdBtn.className = "sp-btn sp-btn-xs";
      copyCmdBtn.textContent = "复制「面试准备」指令";
      copyCmdBtn.title = `复制考前 10 分钟微调指令：面试准备 ${jid}`;
      copyCmdBtn.addEventListener("click", () => {
        copyText(`面试准备 ${jid}`, `已复制指令：面试准备 ${jid}`);
      });
      cmdRow.appendChild(copyCmdBtn);
      container.appendChild(cmdRow);
    }

    if (!data || !data.base_dir_exists) {
      const empty = document.createElement("div");
      empty.className = "sp-empty-desc";
      empty.textContent = "暂未找到本地面试母版目录（interview_base），请在对话中触发「生成面试母版」。";
      container.appendChild(empty);
      return;
    }

    const rec = data.by_persona && data.by_persona[activeInterviewPersona];
    if (!rec || !rec.exists) {
      const empty = document.createElement("div");
      empty.className = "sp-empty-desc";
      empty.textContent = `暂未找到画像 ${activeInterviewPersona} 的面试母版。`;
      container.appendChild(empty);
      return;
    }

    if (rec.stale) {
      const stale = document.createElement("div");
      stale.className = "sp-stale-warn";
      stale.textContent = `提示：对应简历母版（${rec.template_id || activeInterviewPersona}）比面试母版更新，建议按需重刷。`;
      container.appendChild(stale);
    }

    // Toolbar: duration switcher + countdown drill timer
    const toolbar = document.createElement("div");
    toolbar.className = "sp-iv-toolbar";

    const durGroup = document.createElement("div");
    durGroup.className = "sp-iv-seg-group";
    for (const d of INTERVIEW_DURATION_META) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `sp-iv-seg-btn${activeInterviewDuration === d.key ? " is-active" : ""}`;
      btn.textContent = d.label;
      btn.addEventListener("click", () => {
        activeInterviewDuration = d.key;
        editingCustomIntroKey = "";
        resetInterviewTimerForDuration(d.key);
        renderInterviewPane();
      });
      durGroup.appendChild(btn);
    }

    const timerWrap = document.createElement("div");
    timerWrap.className = "sp-iv-timer-wrap";
    const clockSpan = document.createElement("span");
    clockSpan.className = `sp-iv-clock${interviewTimerRemain <= 0 ? " is-over" : ""}`;
    clockSpan.textContent = formatTimerClock(interviewTimerRemain);

    const toggleTimerBtn = document.createElement("button");
    toggleTimerBtn.type = "button";
    toggleTimerBtn.className = "sp-btn sp-btn-xs";
    toggleTimerBtn.textContent = interviewTimerRunning ? "暂停" : "计时";
    toggleTimerBtn.addEventListener("click", () => {
      if (interviewTimerRunning) {
        stopInterviewTimer();
        toggleTimerBtn.textContent = "继续";
      } else {
        interviewTimerRunning = true;
        toggleTimerBtn.textContent = "暂停";
        interviewTimerHandle = setInterval(() => {
          interviewTimerRemain -= 1;
          clockSpan.textContent = formatTimerClock(interviewTimerRemain);
          clockSpan.classList.toggle("is-over", interviewTimerRemain <= 0);
        }, 1000);
      }
    });

    const resetTimerBtn = document.createElement("button");
    resetTimerBtn.type = "button";
    resetTimerBtn.className = "sp-btn sp-btn-xs";
    resetTimerBtn.textContent = "重置";
    resetTimerBtn.addEventListener("click", () => {
      resetInterviewTimerForDuration(activeInterviewDuration);
      clockSpan.textContent = formatTimerClock(interviewTimerRemain);
      clockSpan.classList.remove("is-over");
      toggleTimerBtn.textContent = "计时";
    });

    timerWrap.append(clockSpan, toggleTimerBtn, resetTimerBtn);
    toolbar.append(durGroup, timerWrap);
    container.appendChild(toolbar);

    const ver = (rec.versions && rec.versions[activeInterviewDuration]) || {};
    const customEntry = (rec.custom && rec.custom[activeInterviewDuration]) || {};
    const customText = String(customEntry.text || "").trim();
    const baseScript = String(ver.script || "").trim();
    const displayScript = customText || baseScript;
    const compactChars = displayScript.replace(/\s+/g, "").length;
    const cpm = Number(data.speech_chars_per_min) || 230;
    const estSec = compactChars ? Math.max(1, Math.round((compactChars / cpm) * 60)) : 0;
    const estMinStr = `${Math.floor(estSec / 60)}分${String(estSec % 60).padStart(2, "0")}秒`;

    // 1. 脱稿提纲
    const baseOutline = Array.isArray(ver.outline_4) ? ver.outline_4 : [];
    const customOutline = Array.isArray(customEntry.outline) && customEntry.outline.length ? customEntry.outline : [];
    const hasCustomOutline = customOutline.length > 0;
    const outlineItems = hasCustomOutline ? customOutline : baseOutline;
    const outlineEditKey = `outline_${activeInterviewPersona}_${activeInterviewDuration}`;
    const isEditingOutline = editingCustomIntroKey === outlineEditKey;

    if (outlineItems.length || isEditingOutline) {
      const outlineCard = document.createElement("div");
      outlineCard.className = `sp-iv-section${hasCustomOutline ? " is-custom" : ""}`;

      const oHead = document.createElement("div");
      oHead.className = "sp-iv-head";
      const oTitle = document.createElement("div");
      oTitle.className = "sp-iv-title";
      oTitle.textContent = `1. 脱稿提纲（${outlineItems.length} 组）${hasCustomOutline ? " · 自定义" : ""}`;

      const oActions = document.createElement("div");
      oActions.className = "sp-iv-actions";
      if (!isEditingOutline) {
        const oCopyBtn = document.createElement("button");
        oCopyBtn.type = "button";
        oCopyBtn.className = "sp-btn sp-btn-xs";
        oCopyBtn.textContent = "复制";
        oCopyBtn.disabled = outlineItems.length === 0;
        oCopyBtn.addEventListener("click", () => {
          copyText(outlineItems.map((x, idx) => `${idx + 1}. ${x}`).join("\n"), "已复制脱稿提纲");
        });
        oActions.appendChild(oCopyBtn);

        const oEditBtn = document.createElement("button");
        oEditBtn.type = "button";
        oEditBtn.className = "sp-btn sp-btn-xs";
        oEditBtn.textContent = hasCustomOutline ? "编辑" : "微调";
        oEditBtn.addEventListener("click", () => {
          editingCustomIntroKey = outlineEditKey;
          renderInterviewPane();
        });
        oActions.appendChild(oEditBtn);

        if (hasCustomOutline) {
          const oRevertBtn = document.createElement("button");
          oRevertBtn.type = "button";
          oRevertBtn.className = "sp-btn sp-btn-xs";
          oRevertBtn.textContent = "恢复";
          oRevertBtn.addEventListener("click", async () => {
            try {
              await saveCustomIntroValue(activeInterviewPersona, activeInterviewDuration, "", "outline");
              renderInterviewPane();
              showToast("已恢复标准母版脱稿提纲");
            } catch (err) {
              showToast(err.message || "恢复失败");
            }
          });
          oActions.appendChild(oRevertBtn);
        }
      }
      oHead.append(oTitle, oActions);
      outlineCard.appendChild(oHead);

      if (isEditingOutline) {
        const oTa = document.createElement("textarea");
        oTa.className = "sp-textarea sp-iv-textarea";
        oTa.rows = 4;
        oTa.maxLength = 2000;
        oTa.placeholder = "每行输入 1 条脱稿关键词提纲（建议 4 条）...";
        oTa.value = outlineItems.join("\n");

        const oFoot = document.createElement("div");
        oFoot.className = "sp-iv-edit-foot";
        const oCnt = document.createElement("span");
        oCnt.className = "sp-iv-cnt";
        const updateOCnt = () => {
          const lines = oTa.value.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
          oCnt.textContent = `${lines.length} 条 · ${oTa.value.replace(/\s+/g, "").length} 字`;
        };
        updateOCnt();
        oTa.addEventListener("input", updateOCnt);

        const oBtns = document.createElement("div");
        oBtns.className = "sp-iv-actions";
        const oCancelBtn = document.createElement("button");
        oCancelBtn.type = "button";
        oCancelBtn.className = "sp-btn sp-btn-xs";
        oCancelBtn.textContent = "取消";
        oCancelBtn.addEventListener("click", () => {
          editingCustomIntroKey = "";
          renderInterviewPane();
        });
        const oSaveBtn = document.createElement("button");
        oSaveBtn.type = "button";
        oSaveBtn.className = "sp-btn sp-btn-xs sp-btn-primary";
        oSaveBtn.textContent = "保存";
        oSaveBtn.addEventListener("click", async () => {
          oSaveBtn.disabled = true;
          try {
            await saveCustomIntroValue(activeInterviewPersona, activeInterviewDuration, oTa.value, "outline");
            editingCustomIntroKey = "";
            renderInterviewPane();
            showToast(`已保存画像 ${activeInterviewPersona} 自定义脱稿提纲`);
          } catch (err) {
            oSaveBtn.disabled = false;
            showToast(err.message || "保存失败");
          }
        });
        oBtns.append(oCancelBtn, oSaveBtn);
        oFoot.append(oCnt, oBtns);
        outlineCard.append(oTa, oFoot);
      } else {
        const ol = document.createElement("ol");
        ol.className = "sp-iv-outline-list";
        for (const line of outlineItems) {
          const li = document.createElement("li");
          li.textContent = String(line || "");
          ol.appendChild(li);
        }
        outlineCard.appendChild(ol);
      }
      container.appendChild(outlineCard);
    }

    // 2. 口语稿
    const scriptCard = document.createElement("div");
    scriptCard.className = `sp-iv-section${customText ? " is-custom" : ""}`;
    const sHead = document.createElement("div");
    sHead.className = "sp-iv-head";
    const sTitle = document.createElement("div");
    sTitle.className = "sp-iv-title";
    sTitle.textContent = `2. 口语稿（${compactChars}字·约${estMinStr}）${customText ? " · 自定义" : ""}`;

    const sActions = document.createElement("div");
    sActions.className = "sp-iv-actions";
    const scriptEditKey = `script_${activeInterviewPersona}_${activeInterviewDuration}`;
    const isEditingScript = editingCustomIntroKey === scriptEditKey;
    if (!isEditingScript) {
      const sCopyBtn = document.createElement("button");
      sCopyBtn.type = "button";
      sCopyBtn.className = "sp-btn sp-btn-xs sp-btn-primary";
      sCopyBtn.textContent = "复制";
      sCopyBtn.disabled = !displayScript;
      sCopyBtn.addEventListener("click", () => {
        copyText(displayScript, `已复制画像 ${activeInterviewPersona}（${activeInterviewDuration}）口语稿`);
      });
      sActions.appendChild(sCopyBtn);

      const sEditBtn = document.createElement("button");
      sEditBtn.type = "button";
      sEditBtn.className = "sp-btn sp-btn-xs";
      sEditBtn.textContent = customText ? "编辑" : "微调";
      sEditBtn.addEventListener("click", () => {
        editingCustomIntroKey = scriptEditKey;
        renderInterviewPane();
      });
      sActions.appendChild(sEditBtn);

      if (customText) {
        const sRevertBtn = document.createElement("button");
        sRevertBtn.type = "button";
        sRevertBtn.className = "sp-btn sp-btn-xs";
        sRevertBtn.textContent = "恢复";
        sRevertBtn.addEventListener("click", async () => {
          try {
            await saveCustomIntroValue(activeInterviewPersona, activeInterviewDuration, "", "script");
            renderInterviewPane();
            showToast("已恢复标准母版口语稿");
          } catch (err) {
            showToast(err.message || "恢复失败");
          }
        });
        sActions.appendChild(sRevertBtn);
      }
    }
    sHead.append(sTitle, sActions);
    scriptCard.appendChild(sHead);

    if (isEditingScript) {
      const sTa = document.createElement("textarea");
      sTa.className = "sp-textarea sp-iv-textarea";
      sTa.rows = 8;
      sTa.maxLength = 2000;
      sTa.value = displayScript;

      const sFoot = document.createElement("div");
      sFoot.className = "sp-iv-edit-foot";
      const sCnt = document.createElement("span");
      sCnt.className = "sp-iv-cnt";
      const updateSCnt = () => {
        const len = sTa.value.replace(/\s+/g, "").length;
        const sec = len ? Math.max(1, Math.round((len / cpm) * 60)) : 0;
        sCnt.textContent = `${len} 字 · 约 ${Math.floor(sec / 60)}分${String(sec % 60).padStart(2, "0")}秒`;
      };
      updateSCnt();
      sTa.addEventListener("input", updateSCnt);

      const sBtns = document.createElement("div");
      sBtns.className = "sp-iv-actions";
      const sCancelBtn = document.createElement("button");
      sCancelBtn.type = "button";
      sCancelBtn.className = "sp-btn sp-btn-xs";
      sCancelBtn.textContent = "取消";
      sCancelBtn.addEventListener("click", () => {
        editingCustomIntroKey = "";
        renderInterviewPane();
      });
      const sSaveBtn = document.createElement("button");
      sSaveBtn.type = "button";
      sSaveBtn.className = "sp-btn sp-btn-xs sp-btn-primary";
      sSaveBtn.textContent = "保存";
      sSaveBtn.addEventListener("click", async () => {
        sSaveBtn.disabled = true;
        try {
          await saveCustomIntroValue(activeInterviewPersona, activeInterviewDuration, sTa.value, "script");
          editingCustomIntroKey = "";
          renderInterviewPane();
          showToast(`已保存画像 ${activeInterviewPersona} 自定义口语稿`);
        } catch (err) {
          sSaveBtn.disabled = false;
          showToast(err.message || "保存失败");
        }
      });
      sBtns.append(sCancelBtn, sSaveBtn);
      sFoot.append(sCnt, sBtns);
      scriptCard.append(sTa, sFoot);
    } else {
      const p = document.createElement("div");
      p.className = "sp-iv-script-text";
      p.textContent = displayScript;
      scriptCard.appendChild(p);
    }

    const roundTips = rec.round_tips || {};
    const roundEntries = [
      ["一面执行", roundTips.round_1],
      ["二面总监", roundTips.round_2],
      ["三面HR", roundTips.round_3],
    ].filter(([, v]) => Boolean(v));
    if (roundEntries.length) {
      const det = document.createElement("details");
      det.className = "sp-iv-details";
      const sum = document.createElement("summary");
      sum.textContent = "三轮次视角切换提示（一面 / 二面 / HR）";
      det.appendChild(sum);
      for (const [rLbl, rTxt] of roundEntries) {
        const row = document.createElement("div");
        row.className = "sp-iv-round-row";
        const b = document.createElement("strong");
        b.textContent = `${rLbl}：`;
        row.append(b, document.createTextNode(String(rTxt)));
        det.appendChild(row);
      }
      scriptCard.appendChild(det);
    }
    container.appendChild(scriptCard);

    // 3. 关联核心钩子与三层追问树
    const allHooks = Array.isArray(data.hooks) ? data.hooks : [];
    const hookMap = new Map(allHooks.map((h) => [h.id, h]));
    const orderedHooks = (rec.hook_ids || []).map((id) => hookMap.get(id)).filter(Boolean);
    if (orderedHooks.length) {
      const hHeading = document.createElement("div");
      hHeading.className = "sp-iv-hooks-heading";
      hHeading.textContent = `3. 关联核心钩子与三层追问树（${orderedHooks.length} 个）`;
      container.appendChild(hHeading);

      for (const hk of orderedHooks) {
        const det = document.createElement("details");
        det.className = "sp-iv-hook";
        const sum = document.createElement("summary");
        sum.textContent = `${hk.title} —— ${hk.one_liner || ""}`;
        det.appendChild(sum);

        const inner = document.createElement("div");
        inner.className = "sp-iv-hook-body";

        const stari = hk.stari || {};
        if (stari.insight) {
          const ins = document.createElement("div");
          ins.className = "sp-iv-insight";
          const b = document.createElement("strong");
          b.textContent = "核心 Insight：";
          ins.append(b, document.createTextNode(stari.insight));
          inner.appendChild(ins);
        }

        const calibers = Array.isArray(hk.metric_caliber) ? hk.metric_caliber : [];
        if (calibers.length) {
          const calBox = document.createElement("div");
          calBox.className = "sp-iv-caliber";
          for (const c of calibers) {
            const line = document.createElement("div");
            const b = document.createElement("strong");
            b.textContent = `口径【${c.metric}】：`;
            line.append(b, document.createTextNode(`${c.baseline} → ${c.outcome}`));
            calBox.appendChild(line);
          }
          inner.appendChild(calBox);
        }

        const fups = hk.followups || {};
        for (const [layerKey, layerLbl] of [["L1_why", "L1 为什么做"], ["L2_how", "L2 怎么做的"], ["L3_reflect", "L3 结果与复盘"]]) {
          const qaList = Array.isArray(fups[layerKey]) ? fups[layerKey] : [];
          for (const qa of qaList) {
            const qaBox = document.createElement("div");
            qaBox.className = "sp-iv-qa";
            const qLine = document.createElement("div");
            qLine.className = "sp-iv-qa-q";
            qLine.textContent = `[${layerLbl}] ${qa.q || ""}`;
            const aLine = document.createElement("div");
            aLine.className = "sp-iv-qa-a";
            aLine.textContent = qa.a || "";
            qaBox.append(qLine, aLine);
            inner.appendChild(qaBox);
          }
        }

        det.appendChild(inner);
        container.appendChild(det);
      }
    }
  }

  function renderSaveBar() {
    if (!el.saveBar) return;
    const ls = (currentResult && currentResult.local_status) || {};
    const jobId = String(ls.job_id || "").trim();
    const inExt = Boolean(ls.in_extension_batch);
    const inAny = Boolean(ls.in_any_local_batch);

    if (inExt) {
      el.saveJobBtn.textContent = "🔄 更新本地池";
      el.saveJobBtn.className = "sp-btn sp-btn-sm sp-save-btn";
      el.savedStatusBadge.style.display = "inline-block";
      el.savedStatusBadge.textContent = "✅ 已在插件收藏";
    } else if (inAny) {
      el.saveJobBtn.textContent = "💾 同步到插件收藏";
      el.saveJobBtn.className = "sp-btn sp-btn-sm sp-save-btn";
      el.savedStatusBadge.style.display = "inline-block";
      el.savedStatusBadge.textContent = "✅ 本地库已有";
    } else {
      el.saveJobBtn.textContent = "💾 保存到本地池";
      el.saveJobBtn.className = "sp-btn sp-btn-sm sp-btn-primary sp-save-btn";
      el.savedStatusBadge.style.display = "none";
      el.savedStatusBadge.textContent = "";
    }

    const isStarred = Boolean(ls.annotation && ls.annotation.starred);
    if (el.toggleStarBtn) {
      el.toggleStarBtn.textContent = isStarred ? "★ 已标星" : "☆ 标星";
      el.toggleStarBtn.className = `sp-btn sp-btn-sm sp-star-btn${isStarred ? " is-starred" : ""}`;
      el.toggleStarBtn.title = isStarred
        ? "本地已标星（点击取消标星）"
        : (inAny ? "点击标星该岗位" : "点击标星并自动导入本地池");
    }

    if (el.openTailoredDirBtn) {
      const hasTailored = Boolean(ls.has_tailored_resume || ls.latest_output_dir);
      if (hasTailored && (jobId || ls.latest_output_dir)) {
        const cnt = Number(ls.output_count || 1);
        el.openTailoredDirBtn.style.display = "inline-flex";
        el.openTailoredDirBtn.textContent = cnt > 1 ? `📄 已定制简历(${cnt})` : "📄 已定制简历";
        el.openTailoredDirBtn.title = ls.latest_output_dir
          ? `点击打开定制简历文件夹：${ls.latest_output_dir}`
          : "点击打开该岗位的定制简历文件夹";
      } else {
        el.openTailoredDirBtn.style.display = "none";
      }
    }

    if (inAny && jobId) {
      el.savedCmdRow.style.display = "flex";
      el.savedJobIdTag.textContent = `ID: ${jobId}`;
    } else {
      el.savedCmdRow.style.display = "none";
      el.savedJobIdTag.textContent = "";
    }

    // BOSS contacted badge & status row visibility
    const bossContacted = Boolean(currentPayload && currentPayload.boss_chat_status === "contacted");
    const annStatus = String((ls.annotation && ls.annotation.status) || "").trim();
    if (el.bossChatBadge) {
      el.bossChatBadge.style.display = bossContacted ? "inline-flex" : "none";
    }
    if (el.saveStatusRow) {
      el.saveStatusRow.style.display = (inAny || bossContacted) ? "flex" : "none";
    }
    if (el.markGreetedBtn) {
      if (annStatus === "已打招呼待回复") {
        el.markGreetedBtn.textContent = "✅ 已打招呼待回复";
        el.markGreetedBtn.className = "sp-btn sp-btn-sm sp-greeted-btn is-done";
        el.markGreetedBtn.title = "本地已记账为「已打招呼待回复」（点击可同步最新字段）";
      } else if (annStatus === "已投递") {
        el.markGreetedBtn.textContent = "✅ 本地状态：已投递";
        el.markGreetedBtn.className = "sp-btn sp-btn-sm sp-greeted-btn is-done";
        el.markGreetedBtn.title = "点击可改为「已打招呼待回复」并同步字段";
      } else {
        el.markGreetedBtn.textContent = "📩 标为已打招呼待回复";
        el.markGreetedBtn.className = `sp-btn sp-btn-sm sp-greeted-btn${bossContacted ? " is-highlight" : ""}`;
        el.markGreetedBtn.title = "一键保存到本地池并将处理状态记为「已打招呼待回复」";
      }
    }
  }

  function handleSaveCurrentJob(extraOverrides = null) {
    if (savingJob || !currentPayload || !currentPayload.jd) {
      showToast("当前暂无可保存的岗位 JD");
      return;
    }
    const overrides = extraOverrides || {};
    const isMarkGreeted = overrides.status === "已打招呼待回复";
    const isToggleStar = typeof overrides.starred === "boolean";
    const targetStar = Boolean(overrides.starred);
    const wasInAny = Boolean(currentResult && currentResult.local_status && currentResult.local_status.in_any_local_batch);

    savingJob = true;
    el.saveJobBtn.disabled = true;
    if (el.toggleStarBtn) el.toggleStarBtn.disabled = true;
    if (el.markGreetedBtn) el.markGreetedBtn.disabled = true;
    if (isToggleStar && el.toggleStarBtn) {
      el.toggleStarBtn.textContent = targetStar ? "标星中..." : "取消中...";
    } else if (isMarkGreeted && el.markGreetedBtn) {
      el.markGreetedBtn.textContent = "记账中...";
    } else {
      el.saveJobBtn.textContent = "保存中...";
    }

    const savePayload = {
      ...currentPayload,
      ...overrides,
    };
    chrome.runtime.sendMessage({ type: "SAVE_EXTENSION_JOB", payload: savePayload }, (resp) => {
      savingJob = false;
      el.saveJobBtn.disabled = false;
      if (el.toggleStarBtn) el.toggleStarBtn.disabled = false;
      if (el.markGreetedBtn) el.markGreetedBtn.disabled = false;
      if (resp && resp.ok && resp.data) {
        const d = resp.data;
        if (currentResult) {
          currentResult.local_status = {
            ...(currentResult.local_status || {}),
            job_id: d.job_id,
            encrypt_job_id: d.encrypt_job_id || "",
            job_link: d.job_link || "",
            in_extension_batch: true,
            in_any_local_batch: true,
            annotation: d.annotation || null,
          };
        }
        renderSaveBar();
        if (isToggleStar) {
          if (targetStar) {
            showToast(wasInAny ? "★ 已标星该岗位" : `★ 已标星并导入本地池（累计 ${d.total_saved} 条）`);
          } else {
            showToast("☆ 已取消标星");
          }
        } else if (isMarkGreeted) {
          showToast(`已记账为「已打招呼待回复」（本地池 ${d.total_saved} 条）`);
        } else {
          const verb = d.action === "updated" ? "已更新本地池" : "已保存到本地池";
          showToast(`${verb}（累计 ${d.total_saved} 条）`);
        }
      } else {
        renderSaveBar();
        showToast((resp && resp.error) || (isToggleStar ? "更新标星状态失败" : "保存到本地池失败"));
      }
    });
  }

  function handleToggleStar() {
    const ls = (currentResult && currentResult.local_status) || {};
    const curStarred = Boolean(ls.annotation && ls.annotation.starred);
    handleSaveCurrentJob({ starred: !curStarred });
  }

  function applyTabEntry(entry) {
    if (!entry) {
      el.resultMain.style.display = "none";
      el.emptyCard.style.display = "block";
      el.emptyTitle.textContent = "等待识别 BOSS 岗位 JD";
      el.emptyDesc.textContent = "在 BOSS 直聘网页点击任意职位卡片，侧边栏将自动计算 M1–M3 匹配度；也可在任意网页选中 JD 右键「评估选中 JD」。";
      return;
    }
    if (entry.loading) {
      el.emptyCard.style.display = "block";
      el.emptyTitle.textContent = "正在计算 M1–M3 匹配度...";
      el.emptyDesc.textContent = (entry.payload && entry.payload.title) || "请稍候";
      return;
    }
    if (entry.offline) {
      setHealthUi(false, entry.error);
      return;
    }
    if (entry.error) {
      el.resultMain.style.display = "none";
      el.emptyCard.style.display = "block";
      el.emptyTitle.textContent = "暂未获取到评分结果";
      el.emptyDesc.textContent = entry.error;
      return;
    }
    setHealthUi(true);
    currentPayload = entry.payload || null;
    renderResult(entry.result);
  }

  async function checkHealthAndSync() {
    await resolveOwnWindowId();
    chrome.runtime.sendMessage({ type: "CHECK_HEALTH" }, (health) => {
      const online = Boolean(health && health.online);
      setHealthUi(online, health && health.error);
      if (!online) return;

      chrome.runtime.sendMessage({ type: "GET_ACTIVE_TAB_STATE", windowId: myWindowId }, (resp) => {
        if (!resp || !resp.ok) return;
        activeTabId = resp.tabId;
        if (typeof myWindowId !== "number" && typeof resp.windowId === "number") {
          myWindowId = resp.windowId;
        }
        if (resp.state && resp.state.result) {
          applyTabEntry(resp.state);
        } else if (/^https:\/\/www\.zhipin\.com\//i.test(resp.url || "")) {
          triggerRescan(true);
        } else {
          applyTabEntry(null);
        }
      });
      syncBatchGreetStatus(true);
    });
  }

  // ============================================================
  // V3.3.1 批量自动打招呼控制条（预览确认 / 一键启停 / 1.5s 进度轮询）
  // ============================================================

  function stopBatchGreetPolling() {
    if (batchGreetPollTimer) {
      clearInterval(batchGreetPollTimer);
      batchGreetPollTimer = null;
    }
  }

  function startBatchGreetPolling() {
    stopBatchGreetPolling();
    batchGreetPollTimer = setInterval(() => {
      syncBatchGreetStatus(false);
    }, 1500);
  }

  function setBatchGreetButtons(isRunning, isStopping = false) {
    if (el.startBatchGreetBtn) {
      el.startBatchGreetBtn.style.display = isRunning ? "none" : "inline-flex";
      el.startBatchGreetBtn.disabled = batchGreetPreviewing;
      el.startBatchGreetBtn.textContent = batchGreetPreviewing ? "扫描中..." : "▶ 开始自动打招呼";
    }
    if (el.stopBatchGreetBtn) {
      el.stopBatchGreetBtn.style.display = isRunning ? "inline-flex" : "none";
      el.stopBatchGreetBtn.disabled = isStopping || batchGreetStopping;
      el.stopBatchGreetBtn.textContent = isStopping || batchGreetStopping ? "正在停止..." : "⏹ 停止自动打招呼";
    }
  }

  function openBatchGreetJobUrl(rawUrl) {
    const u = String(rawUrl || "").trim();
    if (!/^https?:\/\//i.test(u)) return;
    if (chrome.tabs && chrome.tabs.create) {
      const opts = typeof myWindowId === "number" ? { url: u, windowId: myWindowId } : { url: u };
      chrome.tabs.create(opts);
    } else {
      window.open(u, "_blank", "noopener,noreferrer");
    }
  }

  function createBatchGreetItemRow(it) {
    const box = document.createElement("div");
    const hasUrl = /^https?:\/\//i.test(String((it && it.url) || "").trim());
    box.className = `sp-bgreet-item${hasUrl ? " is-clickable" : ""}`;
    if (hasUrl) {
      box.title = "点击在新标签页打开该岗位详情";
      box.addEventListener("click", () => openBatchGreetJobUrl(it.url));
    }
    const head = document.createElement("div");
    head.className = "sp-bgreet-item-head";
    const left = document.createElement("span");
    left.textContent = it.company ? `${it.company} · ${it.title || ""}` : (it.title || it.encrypt_job_id || "岗位");
    const right = document.createElement("span");
    right.textContent = formatBatchGreetItemBadge(it);
    head.append(left, right);
    const reason = document.createElement("div");
    reason.className = "sp-bgreet-item-reason";
    reason.textContent = it.reason || "";
    box.append(head, reason);
    return box;
  }

  function formatBatchGreetItemBadge(item) {
    const st = String((item && item.status) || "");
    if (st === "SENT") return item.closed_tab ? "✅ 已发并关闭" : "✅ 已发";
    if (st === "ABORTED_RISK") return "🛑 风控熔断";
    if (st === "READY") return `✅ ${item.template || ""} ${item.score || 0}分`;
    if (st === "PENDING_OPEN") return "⏳ 待打开评估";
    if (st.startsWith("SKIPPED_")) return "⏭ 跳过";
    if (st === "STOPPED") return "⏹ 已停止";
    return "⚠ 异常";
  }

  function setBatchGreetPanelVisible(visible) {
    batchGreetPanelExpanded = Boolean(visible);
    if (el.batchGreetPanel) {
      el.batchGreetPanel.style.display = batchGreetPanelExpanded && batchGreetHasPanelContent ? "flex" : "none";
    }
    if (el.toggleBatchGreetPanelBtn) {
      el.toggleBatchGreetPanelBtn.style.display = batchGreetHasPanelContent ? "inline-flex" : "none";
      el.toggleBatchGreetPanelBtn.textContent = batchGreetPanelExpanded ? "收起" : "展开";
    }
  }

  function renderBatchGreetPreview(data) {
    if (!el.batchGreetPanel) return;
    el.batchGreetPanel.textContent = "";
    batchGreetHasPanelContent = true;
    setBatchGreetPanelVisible(true);

    if (!data || !data.ok) {
      const warn = document.createElement("div");
      warn.className = "sp-bgreet-warn";
      warn.textContent = (data && data.error) || "未检测到 Edge/Chrome 9222 调试端口。请先用带 --remote-debugging-port=9222 的调试快捷方式启动浏览器并保持 BOSS 登录态。";
      el.batchGreetPanel.appendChild(warn);

      const row = document.createElement("div");
      row.className = "sp-bgreet-confirm-row";
      const closeBtn = document.createElement("button");
      closeBtn.type = "button";
      closeBtn.className = "sp-btn sp-btn-xs";
      closeBtn.textContent = "关闭提示";
      closeBtn.addEventListener("click", () => {
        setBatchGreetPanelVisible(false);
      });
      row.appendChild(closeBtn);
      el.batchGreetPanel.appendChild(row);
      return;
    }

    const total = Number(data.total_tabs || 0);
    const sendable = Number(data.sendable_count || 0);
    const pendingOpen = Number(data.pending_open_count || 0);
    const skipped = Number(data.skipped_count || 0);

    const summary = document.createElement("div");
    summary.className = "sp-bgreet-summary";
    if (total === 0) {
      summary.textContent = "当前窗口与调试窗口均未检测到 BOSS 岗位详情页（/job_detail/*.html）。请先打开一批目标岗位再试。";
    } else {
      const parts = [`共发现 ${total} 个岗位页`];
      if (sendable > 0) parts.push(`可直接发送 ${sendable}`);
      if (pendingOpen > 0) parts.push(`待调试窗口打开评估 ${pendingOpen}`);
      if (skipped > 0) parts.push(`跳过 ${skipped}`);
      summary.textContent = `${parts.join(" · ")}（发送成功后将自动关闭标签页并记账）。`;
    }
    el.batchGreetPanel.appendChild(summary);

    const items = Array.isArray(data.items) ? data.items : [];
    if (items.length) {
      const list = document.createElement("div");
      list.className = "sp-bgreet-list";
      for (const it of items) {
        list.appendChild(createBatchGreetItemRow(it));
      }
      el.batchGreetPanel.appendChild(list);
    }

    const row = document.createElement("div");
    row.className = "sp-bgreet-confirm-row";
    const cancelBtn = document.createElement("button");
    cancelBtn.type = "button";
    cancelBtn.className = "sp-btn sp-btn-xs";
    cancelBtn.textContent = "取消";
    cancelBtn.addEventListener("click", () => {
      setBatchGreetPanelVisible(false);
    });
    row.appendChild(cancelBtn);

    if (sendable + pendingOpen > 0) {
      const confirmBtn = document.createElement("button");
      confirmBtn.type = "button";
      confirmBtn.className = "sp-btn sp-btn-xs sp-btn-primary";
      confirmBtn.textContent = `确认开始（${sendable + pendingOpen} 个）`;
      confirmBtn.addEventListener("click", () => handleStartBatchGreetConfirmed(confirmBtn));
      row.appendChild(confirmBtn);
    }
    el.batchGreetPanel.appendChild(row);
  }

  function renderBatchGreetRuntimeStatus(st, silentWhenIdle = false) {
    if (!st || !el.batchGreetPanel) return;
    const stateName = String(st.state || "idle");
    const isRunning = stateName === "running" || stateName === "stopping";
    const prog = st.progress || { done: 0, total: 0, sent: 0, skipped: 0, failed: 0 };

    setBatchGreetButtons(isRunning, stateName === "stopping");

    if (el.batchGreetBadge) {
      if (stateName === "idle") {
        el.batchGreetBadge.style.display = "none";
        el.batchGreetBadge.textContent = "";
      } else {
        el.batchGreetBadge.style.display = "inline-block";
        el.batchGreetBadge.className = `sp-bgreet-badge${isRunning ? " is-running" : (stateName === "aborted_risk" ? " is-risk" : "")}`;
        if (stateName === "running") {
          el.batchGreetBadge.textContent = `运行中 ${prog.done}/${prog.total}`;
        } else if (stateName === "stopping") {
          el.batchGreetBadge.textContent = "停止中";
        } else if (stateName === "completed") {
          el.batchGreetBadge.textContent = `已完成 · 发${prog.sent}`;
        } else if (stateName === "stopped") {
          el.batchGreetBadge.textContent = `已停止 · 发${prog.sent}`;
        } else if (stateName === "aborted_risk") {
          el.batchGreetBadge.textContent = "风控熔断";
        }
      }
    }

    if (isRunning) {
      if (!batchGreetPollTimer) startBatchGreetPolling();
    } else {
      batchGreetStopping = false;
      stopBatchGreetPolling();
    }

    if (stateName === "idle" && silentWhenIdle) {
      return;
    }

    el.batchGreetPanel.textContent = "";
    batchGreetHasPanelContent = true;
    setBatchGreetPanelVisible(isRunning ? true : (batchGreetPanelExpanded || !silentWhenIdle));

    const pct = prog.total > 0 ? Math.min(100, Math.round((prog.done / prog.total) * 100)) : 0;
    const track = document.createElement("div");
    track.className = "sp-bgreet-progress-track";
    const fill = document.createElement("div");
    fill.className = "sp-bgreet-progress-fill";
    fill.style.width = `${pct}%`;
    track.appendChild(fill);
    el.batchGreetPanel.appendChild(track);

    const summary = document.createElement("div");
    summary.className = "sp-bgreet-summary";
    summary.textContent = `进度 ${prog.done}/${prog.total} · 已发 ${prog.sent} · 跳过 ${prog.skipped} · 异常 ${prog.failed}`;
    el.batchGreetPanel.appendChild(summary);

    if (st.current_item) {
      const cur = document.createElement("div");
      cur.className = "sp-bgreet-current";
      cur.textContent = st.current_item;
      el.batchGreetPanel.appendChild(cur);
    }

    if (st.error) {
      const warn = document.createElement("div");
      warn.className = "sp-bgreet-warn";
      warn.textContent = stateName === "aborted_risk" ? `🛑 风控熔断已中止：${st.error}` : st.error;
      el.batchGreetPanel.appendChild(warn);
    }

    const items = Array.isArray(st.items) ? st.items : [];
    if (items.length) {
      const list = document.createElement("div");
      list.className = "sp-bgreet-list";
      for (const it of items) {
        list.appendChild(createBatchGreetItemRow(it));
      }
      el.batchGreetPanel.appendChild(list);
    }

    if (!isRunning) {
      const row = document.createElement("div");
      row.className = "sp-bgreet-confirm-row";
      const closeBtn = document.createElement("button");
      closeBtn.type = "button";
      closeBtn.className = "sp-btn sp-btn-xs";
      closeBtn.textContent = "收起";
      closeBtn.addEventListener("click", () => {
        setBatchGreetPanelVisible(false);
      });
      row.appendChild(closeBtn);
      el.batchGreetPanel.appendChild(row);
    }
  }

  async function syncBatchGreetStatus(silentWhenIdle = false) {
    const resp = await sendRuntimeMessage({ type: "BATCH_GREET_STATUS" });
    if (resp && resp.ok && resp.data) {
      renderBatchGreetRuntimeStatus(resp.data, silentWhenIdle);
    }
  }

  async function handleRequestBatchGreetPreview() {
    if (batchGreetPreviewing) return;
    await resolveOwnWindowId();
    batchGreetPreviewing = true;
    setBatchGreetButtons(false);
    try {
      const resp = await sendRuntimeMessage({ type: "BATCH_GREET_PREVIEW", windowId: myWindowId });
      if (resp && resp.ok && resp.data) {
        renderBatchGreetPreview(resp.data);
      } else {
        renderBatchGreetPreview({ ok: false, error: (resp && resp.error) || "扫描岗位标签页失败" });
      }
    } finally {
      batchGreetPreviewing = false;
      setBatchGreetButtons(false);
    }
  }

  async function handleStartBatchGreetConfirmed(btn) {
    if (btn) {
      btn.disabled = true;
      btn.textContent = "启动中...";
    }
    await resolveOwnWindowId();
    const resp = await sendRuntimeMessage({
      type: "BATCH_GREET_START",
      windowId: myWindowId,
      payload: { close_after_send: true, sync_local: true },
    });
    if (resp && resp.ok && resp.data) {
      showToast("已启动批量自动打招呼");
      renderBatchGreetRuntimeStatus(resp.data, false);
      startBatchGreetPolling();
    } else {
      showToast((resp && resp.error) || "启动失败");
      if (btn) {
        btn.disabled = false;
        btn.textContent = "确认开始";
      }
    }
  }

  async function handleStopBatchGreet() {
    if (batchGreetStopping) return;
    batchGreetStopping = true;
    setBatchGreetButtons(true, true);
    const resp = await sendRuntimeMessage({ type: "BATCH_GREET_STOP" });
    if (resp && resp.ok && resp.data) {
      showToast("已发送停止指令，将在当前安全点停止");
      renderBatchGreetRuntimeStatus(resp.data, false);
    } else {
      batchGreetStopping = false;
      showToast((resp && resp.error) || "停止请求失败");
    }
  }

  async function triggerRescan(silent = false) {
    await resolveOwnWindowId();
    chrome.runtime.sendMessage({ type: "REQUEST_RESCAN", windowId: myWindowId }, (resp) => {
      if (resp && resp.ok && resp.entry) {
        activeTabId = resp.tabId;
        applyTabEntry(resp.entry);
        if (!silent) showToast("已重新读取并评分");
      } else if (!silent && resp && resp.error) {
        showToast(resp.error);
      }
    });
  }

  async function submitManualScore() {
    const jd = el.manualJd.value.trim();
    if (!jd) {
      showToast("请先粘贴 JD 正文");
      el.manualJd.focus();
      return;
    }
    await resolveOwnWindowId();
    el.manualSubmitBtn.disabled = true;
    el.manualSubmitBtn.textContent = "评分中...";
    chrome.runtime.sendMessage(
      {
        type: "MANUAL_SCORE",
        windowId: myWindowId,
        payload: {
          title: el.manualTitle.value.trim(),
          company: el.manualCompany.value.trim(),
          jd,
        },
      },
      (resp) => {
        el.manualSubmitBtn.disabled = false;
        el.manualSubmitBtn.textContent = "立即评分";
        if (resp && resp.ok && resp.entry) {
          applyTabEntry(resp.entry);
          showToast("手动速评完成");
        } else {
          showToast((resp && resp.error) || "评分失败");
        }
      }
    );
  }

  // Event bindings
  if (el.toggleBatchGreetPanelBtn) {
    el.toggleBatchGreetPanelBtn.addEventListener("click", () => {
      setBatchGreetPanelVisible(!batchGreetPanelExpanded);
    });
  }
  if (el.batchGreetBadge) {
    el.batchGreetBadge.addEventListener("click", () => {
      if (batchGreetHasPanelContent) {
        setBatchGreetPanelVisible(!batchGreetPanelExpanded);
      }
    });
  }
  if (el.startBatchGreetBtn) {
    el.startBatchGreetBtn.addEventListener("click", handleRequestBatchGreetPreview);
  }
  if (el.stopBatchGreetBtn) {
    el.stopBatchGreetBtn.addEventListener("click", handleStopBatchGreet);
  }
  if (el.mainTabMatch) {
    el.mainTabMatch.addEventListener("click", () => switchMainTab("match"));
  }
  if (el.mainTabInterview) {
    el.mainTabInterview.addEventListener("click", () => switchMainTab("interview"));
  }
  el.rescanBtn.addEventListener("click", () => triggerRescan(false));
  el.retryHealthBtn.addEventListener("click", checkHealthAndSync);
  el.copyCmdBtn.addEventListener("click", () => {
    copyText(el.startCmdText.textContent.trim(), "已复制启动命令");
  });
  el.openMasterDirBtn.addEventListener("click", () => {
    chrome.runtime.sendMessage({ type: "OPEN_MASTER_FOLDER", template: activeGreetingTpl }, (resp) => {
      if (resp && resp.ok) showToast(`已打开母版目录（${activeGreetingTpl}）`);
      else showToast((resp && resp.error) || "打开母版目录失败");
    });
  });
  el.manualClearBtn.addEventListener("click", () => {
    el.manualTitle.value = "";
    el.manualCompany.value = "";
    el.manualJd.value = "";
    el.manualJd.focus();
  });
  el.manualSubmitBtn.addEventListener("click", submitManualScore);
  el.saveJobBtn.addEventListener("click", () => handleSaveCurrentJob());
  if (el.toggleStarBtn) {
    el.toggleStarBtn.addEventListener("click", handleToggleStar);
  }
  if (el.markGreetedBtn) {
    el.markGreetedBtn.addEventListener("click", () => handleSaveCurrentJob({ status: "已打招呼待回复" }));
  }
  if (el.openTailoredDirBtn) {
    el.openTailoredDirBtn.addEventListener("click", () => {
      const ls = (currentResult && currentResult.local_status) || {};
      const jid = String(ls.job_id || "").trim();
      const dirName = String(ls.latest_output_dir || "").trim();
      if (!jid && !dirName) return;
      chrome.runtime.sendMessage({ type: "OPEN_OUTPUT_FOLDER", jobId: jid, dirName }, (resp) => {
        if (resp && resp.ok) showToast(`已打开定制简历文件夹${dirName ? `（${dirName}）` : ""}`);
        else showToast((resp && resp.error) || "打开定制简历文件夹失败");
      });
    });
  }
  el.copyPatchCmdBtn.addEventListener("click", () => {
    const ls = (currentResult && currentResult.local_status) || {};
    const m = (currentResult && currentResult.match) || {};
    const jid = String(ls.job_id || "").trim();
    if (!jid) return;
    const baseArg = m.recommended_base ? ` --base "${m.recommended_base}"` : "";
    copyText(`微调简历 ${jid}${baseArg}`, `已复制微调指令（${jid.slice(0, 8)}）`);
  });
  el.copyFullCmdBtn.addEventListener("click", () => {
    const ls = (currentResult && currentResult.local_status) || {};
    const jid = String(ls.job_id || "").trim();
    if (!jid) return;
    copyText(`定制简历 ${jid}`, `已复制全定制指令（${jid.slice(0, 8)}）`);
  });
  el.manualJd.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      submitManualScore();
    }
  });

  chrome.runtime.onMessage.addListener((message) => {
    if (!message || message.type !== "SIDEPANEL_STATE_UPDATED") return;
    // Strictly isolate updates to this sidepanel's own window and active tab
    if (typeof myWindowId === "number" && typeof message.windowId === "number" && message.windowId !== myWindowId) {
      return;
    }
    if (activeTabId === null || message.tabId === activeTabId) {
      applyTabEntry(message.state);
    }
  });

  if (chrome.tabs && chrome.tabs.onActivated) {
    chrome.tabs.onActivated.addListener((activeInfo) => {
      if (typeof myWindowId === "number" && activeInfo.windowId !== myWindowId) {
        return;
      }
      activeTabId = activeInfo.tabId;
      document.addEventListener("click", (e) => {
    if (!el.signalPopover || el.signalPopover.style.display !== "block") return;
    if (!el.signalPopover.contains(e.target)) {
      closeSignalPopover();
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeSignalPopover();
  });

  checkHealthAndSync();
    });
  }

  document.addEventListener("click", (e) => {
    if (!el.signalPopover || el.signalPopover.style.display !== "block") return;
    if (!el.signalPopover.contains(e.target)) {
      closeSignalPopover();
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeSignalPopover();
  });

  checkHealthAndSync();
})();
