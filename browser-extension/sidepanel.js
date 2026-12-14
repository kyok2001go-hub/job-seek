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

  const el = {
    healthDot: document.getElementById("healthDot"),
    healthText: document.getElementById("healthText"),
    rescanBtn: document.getElementById("rescanBtn"),
    offlineCard: document.getElementById("offlineCard"),
    startCmdText: document.getElementById("startCmdText"),
    copyCmdBtn: document.getElementById("copyCmdBtn"),
    retryHealthBtn: document.getElementById("retryHealthBtn"),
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
    matchRecTpl: document.getElementById("matchRecTpl"),
    matchTierBadge: document.getElementById("matchTierBadge"),
    matchReason: document.getElementById("matchReason"),
    tplGrid: document.getElementById("tplGrid"),
    dimLine: document.getElementById("dimLine"),
    hardFailBox: document.getElementById("hardFailBox"),
    matchMetaLines: document.getElementById("matchMetaLines"),
    saveBar: document.getElementById("saveBar"),
    saveJobBtn: document.getElementById("saveJobBtn"),
    autoStarCheck: document.getElementById("autoStarCheck"),
    savedStatusBadge: document.getElementById("savedStatusBadge"),
    bossChatBadge: document.getElementById("bossChatBadge"),
    markGreetedBtn: document.getElementById("markGreetedBtn"),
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
  let savingJob = false;
  let toastTimer = null;

  // Restore auto-star preference
  if (chrome.storage && chrome.storage.local && el.autoStarCheck) {
    chrome.storage.local.get("autoStarOnSave", (stored) => {
      if (typeof stored.autoStarOnSave === "boolean") {
        el.autoStarCheck.checked = stored.autoStarOnSave;
      }
    });
    el.autoStarCheck.addEventListener("change", () => {
      chrome.storage.local.set({ autoStarOnSave: Boolean(el.autoStarCheck.checked) }).catch(() => {});
    });
  }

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
    if (!rec) {
      const empty = document.createElement("div");
      empty.className = "sp-empty-desc";
      empty.textContent = `暂未读取到 ${activeGreetingTpl} 话术文件`;
      el.greetingList.appendChild(empty);
      return;
    }

    if (rec.stale) {
      el.greetingStaleWarn.style.display = "block";
      el.greetingStaleWarn.textContent = `提示：${activeGreetingTpl} 简历母版比话术更新，建议按需同步刷新。`;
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
    title.textContent = `有效性 ${sig.tier || "-"} 级 · ${sig.score ?? 0} 分（${sig.tier_label || ""}）`;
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
      el.workAddressRow.style.display = "block";
      el.workAddressRow.textContent = `📍 ${workAddr}`;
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
    if (persona && persona.primary) {
      const pLine = document.createElement("div");
      const probs = persona.probs || {};
      const p1 = persona.primary;
      const p2 = persona.secondary;
      const p1Pct = typeof probs[p1] === "number" ? `${Math.round(probs[p1] * 100)}%` : "";
      const modeText = persona.override
        ? `${persona.primary_label || p1}（本地已人工锁定）`
        : (persona.mode === "hybrid" && p2
          ? `混合 ${p1}+${p2}（${p1Pct}/${Math.round((probs[p2] || 0) * 100)}%）`
          : `${persona.primary_label || p1}${p1Pct ? " · " + p1Pct : ""}`);
      const pMods = (persona.patchable_modules || []).map((x) => MODULE_SHORT_LABELS[x] || x);
      const modSuffix = pMods.length ? ` ｜ 可插拔补齐：${pMods.join("、")}` : "";
      pLine.textContent = `画像归属：${modeText}${modSuffix}`;
      el.matchMetaLines.appendChild(pLine);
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
    renderSaveBar();
    renderGreetingsPanel();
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

    if (inAny && jobId) {
      el.savedCmdRow.style.display = "flex";
      el.savedJobIdTag.textContent = `ID: ${jobId}`;
    } else {
      el.savedCmdRow.style.display = "none";
      el.savedJobIdTag.textContent = "";
    }

    // BOSS contacted badge & one-click "已打招呼待回复" button
    const bossContacted = Boolean(currentPayload && currentPayload.boss_chat_status === "contacted");
    const annStatus = String((ls.annotation && ls.annotation.status) || "").trim();
    if (el.bossChatBadge) {
      el.bossChatBadge.style.display = bossContacted ? "inline-block" : "none";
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
    const isMarkGreeted = Boolean(extraOverrides && extraOverrides.status === "已打招呼待回复");
    savingJob = true;
    el.saveJobBtn.disabled = true;
    if (el.markGreetedBtn) el.markGreetedBtn.disabled = true;
    if (isMarkGreeted && el.markGreetedBtn) {
      el.markGreetedBtn.textContent = "记账中...";
    } else {
      el.saveJobBtn.textContent = "保存中...";
    }

    const savePayload = {
      ...currentPayload,
      auto_star: Boolean(el.autoStarCheck && el.autoStarCheck.checked),
      ...(extraOverrides || {}),
    };
    chrome.runtime.sendMessage({ type: "SAVE_EXTENSION_JOB", payload: savePayload }, (resp) => {
      savingJob = false;
      el.saveJobBtn.disabled = false;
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
        if (isMarkGreeted) {
          showToast(`已记账为「已打招呼待回复」（本地池 ${d.total_saved} 条）`);
        } else {
          const verb = d.action === "updated" ? "已更新本地池" : "已保存到本地池";
          showToast(`${verb}（累计 ${d.total_saved} 条）`);
        }
      } else {
        renderSaveBar();
        showToast((resp && resp.error) || "保存到本地池失败");
      }
    });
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
    });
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
  if (el.markGreetedBtn) {
    el.markGreetedBtn.addEventListener("click", () => handleSaveCurrentJob({ status: "已打招呼待回复" }));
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
