import {
  fetchInterviewMasters,
  fetchMasterGreetings,
  saveAnnotationPatch,
  saveCustomIntro,
  saveMasterCustomGreeting,
  scoreAdhocJd,
} from "./api.js";
import { MATCH_TEMPLATE_LABELS } from "./constants.js";
import { parseGreetingSections } from "./modal-artifacts.js";
import { copyTextWithFallback, createDomainTagElement, el, getAnnotation, hooks, showToast, state } from "./state.js";

function syncBodyModalOpenState() {
  if (
    !el.detailModal.classList.contains("open")
    && !el.noteModal.classList.contains("open")
    && !el.batchStatusModal.classList.contains("open")
    && !el.batchPriorityModal.classList.contains("open")
    && !el.masterGreetingModal.classList.contains("open")
    && !el.adhocScoreModal.classList.contains("open")
    && !(el.interviewIntroModal && el.interviewIntroModal.classList.contains("open"))
  ) {
    document.body.classList.remove("modal-open");
  }
}

export function openBatchPriorityModal() {
  const selectedRows = state.mergedRows.filter(r => state.selectedKeys.has(r.annKey));
  if (!selectedRows.length) {
    showToast("请先勾选需要设置优先级的岗位");
    return;
  }
  el.batchPriorityCountText.textContent = `已选择 ${selectedRows.length} 个岗位`;
  el.batchPriorityModalSelect.value = "__unset__";
  el.batchPriorityModalSelect.className = "priority-select priority-none batch-status-modal-select";
  el.batchPriorityConfirmBtn.disabled = true;
  el.batchPriorityModal.classList.add("open");
  document.body.classList.add("modal-open");
  setTimeout(() => el.batchPriorityModalSelect.focus(), 0);
}

export function closeBatchPriorityModal() {
  el.batchPriorityModal.classList.remove("open");
  syncBodyModalOpenState();
}

export function openBatchStatusModal() {
  const selectedRows = state.mergedRows.filter(r => state.selectedKeys.has(r.annKey));
  if (!selectedRows.length) {
    showToast("请先勾选需要修改状态的岗位");
    return;
  }
  el.batchStatusCountText.textContent = `已选择 ${selectedRows.length} 个岗位`;
  el.batchStatusModalSelect.value = "";
  el.batchStatusModalSelect.className = "status-select status-pending batch-status-modal-select";
  el.batchStatusConfirmBtn.disabled = true;
  el.batchStatusModal.classList.add("open");
  document.body.classList.add("modal-open");
  setTimeout(() => el.batchStatusModalSelect.focus(), 0);
}

export function closeBatchStatusModal() {
  el.batchStatusModal.classList.remove("open");
  syncBodyModalOpenState();
}

export function openNoteModal(row) {
  if (!row) return;
  const ann = getAnnotation(row.annKey);
  state.editingNoteKey = row.annKey;
  state.editingNoteRow = row;
  const title = String((row.job && row.job.title) || "(未命名岗位)");
  const company = String((row.job && row.job.boss_name) || (row.detail && row.detail.company) || "");
  el.noteModalSubtitle.textContent = company ? `${title} · ${company}` : title;
  el.noteTextarea.value = ann.note || "";
  el.noteCharCount.textContent = `${el.noteTextarea.value.length} / 2000`;
  el.noteModal.classList.add("open");
  document.body.classList.add("modal-open");
  setTimeout(() => {
    el.noteTextarea.focus();
    const len = el.noteTextarea.value.length;
    el.noteTextarea.setSelectionRange(len, len);
  }, 0);
}

export function closeNoteModal() {
  el.noteModal.classList.remove("open");
  state.editingNoteKey = "";
  state.editingNoteRow = null;
  syncBodyModalOpenState();
}

export async function saveNoteFromModal() {
  const row = state.editingNoteRow;
  if (!row) return;
  const text = el.noteTextarea.value.trim();
  const ok = await saveAnnotationPatch(row, { note: text }, text ? "备注已保存" : "备注已清空");
  if (ok) {
    closeNoteModal();
  }
}

function getMasterTemplateIds() {
  const templates = state.masterGreetingsData && Array.isArray(state.masterGreetingsData.templates)
    ? state.masterGreetingsData.templates
    : [];
  if (templates.length) {
    return templates.map(t => t.id).filter(Boolean);
  }
  return Object.keys(MATCH_TEMPLATE_LABELS).filter(k => k !== "NONE");
}

function getActiveMasterGreetingRecord() {
  const tid = state.activeGreetingTemplate || "M1";
  const data = state.masterGreetingsData;
  if (!data) return null;
  if (data.by_id && data.by_id[tid]) return data.by_id[tid];
  if (Array.isArray(data.templates)) {
    return data.templates.find(t => t.id === tid) || null;
  }
  return null;
}

export function switchMasterGreetingTab(templateId) {
  const tid = String(templateId || "M1").trim().toUpperCase();
  state.activeGreetingTemplate = tid || "M1";
  state.editingCustomGreetingTpl = "";
  renderMasterGreetingModalView();
}

export function cancelCustomGreetingEdit() {
  if (!state.editingCustomGreetingTpl) return;
  state.editingCustomGreetingTpl = "";
  renderMasterGreetingModalView();
}

function buildCustomGreetingCard(activeTid, activeRec) {
  const customText = String((activeRec && activeRec.custom_greeting) || "").trim();
  const customUpdatedAt = String((activeRec && activeRec.custom_updated_at) || "").trim();
  const isEditing = state.editingCustomGreetingTpl === activeTid;

  const card = document.createElement("div");
  card.className = "greeting-card custom-greeting-card";

  const head = document.createElement("div");
  head.className = "greeting-card-head custom-greeting-card-head";

  const titleWrap = document.createElement("div");
  titleWrap.className = "greeting-card-title-wrap";
  const titleEl = document.createElement("div");
  titleEl.className = "greeting-card-title";
  titleEl.textContent = isEditing ? `自定义打招呼用语（${activeTid} · 编辑中）` : "自定义打招呼用语";

  const countBadge = document.createElement("span");
  countBadge.className = "greeting-char-badge";
  countBadge.textContent = customText ? `${customText.replace(/\s+/g, "").length} 字` : "未设置";
  titleWrap.append(titleEl, countBadge);

  if (isEditing) {
    head.appendChild(titleWrap);
    card.appendChild(head);

    const editWrap = document.createElement("div");
    editWrap.className = "custom-greeting-edit-wrap";

    const ta = document.createElement("textarea");
    ta.className = "custom-greeting-textarea";
    ta.maxLength = 2000;
    ta.placeholder = `输入专属于 ${activeTid} 的自定义打招呼用语，保存后可在诊断卡右下角直接点击复制...`;
    ta.value = customText;

    const editBar = document.createElement("div");
    editBar.className = "custom-greeting-edit-bar";

    const charCounter = document.createElement("span");
    charCounter.className = "custom-greeting-char-count";
    const syncCounter = () => {
      const len = ta.value.length;
      const compactLen = ta.value.replace(/\s+/g, "").length;
      charCounter.textContent = `${len} / 2000（正文 ${compactLen} 字）`;
      countBadge.textContent = compactLen ? `${compactLen} 字` : "未设置";
    };
    syncCounter();
    ta.addEventListener("input", syncCounter);

    const actions = document.createElement("div");
    actions.className = "modal-toolbar-group";

    const clearBtn = document.createElement("button");
    clearBtn.type = "button";
    clearBtn.className = "btn btn-sm";
    clearBtn.textContent = "清空";
    clearBtn.addEventListener("click", () => {
      ta.value = "";
      syncCounter();
      ta.focus();
    });

    const cancelBtn = document.createElement("button");
    cancelBtn.type = "button";
    cancelBtn.className = "btn btn-sm";
    cancelBtn.textContent = "取消";
    cancelBtn.addEventListener("click", () => cancelCustomGreetingEdit());

    const saveBtn = document.createElement("button");
    saveBtn.type = "button";
    saveBtn.className = "btn btn-sm btn-primary";
    saveBtn.textContent = "保存 (Ctrl+↵)";

    const performSave = async () => {
      const nextText = ta.value.trim();
      saveBtn.disabled = true;
      try {
        if (state.importedMode && (!state.outputFolders || !state.outputFolders.exists)) {
          if (!state.masterGreetingsData) {
            state.masterGreetingsData = { ok: true, base_dir_name: "base_resumes", templates: [], by_id: {}, custom_greetings: {} };
          }
          if (!state.masterGreetingsData.by_id[activeTid]) {
            state.masterGreetingsData.by_id[activeTid] = { id: activeTid, exists: false, content: "" };
          }
          state.masterGreetingsData.by_id[activeTid].custom_greeting = nextText;
          state.masterGreetingsData.by_id[activeTid].custom_updated_at = nextText ? new Date().toISOString().slice(0, 19).replace("T", " ") : "";
        } else {
          const res = await saveMasterCustomGreeting(activeTid, nextText);
          if (res && res.greetings) {
            state.masterGreetingsData = res.greetings;
            state.masterGreetingsLoaded = true;
          }
        }
        state.editingCustomGreetingTpl = "";
        renderMasterGreetingModalView();
        hooks.refreshModalMatchCard?.();
        showToast(nextText ? `已保存【${activeTid}】自定义打招呼用语` : `已清空【${activeTid}】自定义打招呼用语`);
      } catch (err) {
        showToast(err.message || "保存自定义打招呼用语失败");
      } finally {
        saveBtn.disabled = false;
      }
    };

    saveBtn.addEventListener("click", performSave);
    ta.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
        e.preventDefault();
        performSave();
      }
    });

    actions.append(clearBtn, cancelBtn, saveBtn);
    editBar.append(charCounter, actions);
    editWrap.append(ta, editBar);
    card.appendChild(editWrap);

    setTimeout(() => {
      ta.focus();
      const len = ta.value.length;
      ta.setSelectionRange(len, len);
    }, 0);
    return card;
  }

  const headActions = document.createElement("div");
  headActions.className = "custom-greeting-card-actions";

  const editBtn = document.createElement("button");
  editBtn.type = "button";
  editBtn.className = "btn btn-sm";
  editBtn.textContent = customText ? "编辑" : "+ 设置";
  editBtn.addEventListener("click", () => {
    state.editingCustomGreetingTpl = activeTid;
    renderMasterGreetingModalView();
  });

  const copyBtn = document.createElement("button");
  copyBtn.type = "button";
  copyBtn.className = `btn btn-sm custom-greeting-copy-btn${customText ? "" : " is-disabled"}`;
  copyBtn.textContent = "一键复制";
  if (!customText) {
    copyBtn.setAttribute("aria-disabled", "true");
    copyBtn.title = "请先设置自定义招呼";
    copyBtn.addEventListener("click", () => showToast("请先设置自定义招呼"));
  } else {
    copyBtn.title = customUpdatedAt ? `更新于 ${customUpdatedAt}` : "复制自定义打招呼用语";
    copyBtn.addEventListener("click", () => {
      copyTextWithFallback(customText, `已复制【${activeTid} · 自定义打招呼用语】`);
    });
  }

  headActions.append(editBtn, copyBtn);
  head.append(titleWrap, headActions);

  const bodyEl = document.createElement("div");
  bodyEl.className = customText ? "greeting-card-body" : "greeting-card-body custom-greeting-empty";
  bodyEl.textContent = customText || `暂未设置 ${activeTid} 自定义打招呼用语。点击右上角「+ 设置」保存后，可在诊断卡右下角一键复制。`;

  card.append(head, bodyEl);
  return card;
}

export function renderMasterGreetingModalView() {
  const row = state.activeGreetingRow;
  const bestTpl = row && row.match ? String(row.match.best_template || "").trim().toUpperCase() : "";
  const tplIds = getMasterTemplateIds();
  if (!tplIds.includes(state.activeGreetingTemplate)) {
    state.activeGreetingTemplate = tplIds[0] || "M1";
  }

  el.masterGreetingTabs.textContent = "";
  for (const tid of tplIds) {
    const rec = state.masterGreetingsData && state.masterGreetingsData.by_id
      ? state.masterGreetingsData.by_id[tid]
      : null;
    const tabBtn = document.createElement("button");
    tabBtn.type = "button";
    const isActive = state.activeGreetingTemplate === tid;
    tabBtn.className = `master-greeting-tab${isActive ? " is-active" : ""}`;
    tabBtn.setAttribute("role", "tab");
    tabBtn.setAttribute("aria-selected", isActive ? "true" : "false");

    const labelSpan = document.createElement("span");
    labelSpan.textContent = (rec && rec.label) || MATCH_TEMPLATE_LABELS[tid] || tid;
    tabBtn.appendChild(labelSpan);

    if (bestTpl && bestTpl === tid) {
      const recBadge = document.createElement("span");
      recBadge.className = "match-greeting-rec-tag";
      recBadge.textContent = "推荐";
      tabBtn.appendChild(recBadge);
    }
    tabBtn.addEventListener("click", () => switchMasterGreetingTab(tid));
    el.masterGreetingTabs.appendChild(tabBtn);
  }

  el.masterGreetingBody.textContent = "";
  const activeTid = state.activeGreetingTemplate || "M1";
  const activeRec = getActiveMasterGreetingRecord();

  if (activeRec && activeRec.stale) {
    el.masterGreetingStaleBanner.style.display = "block";
    el.masterGreetingStaleBanner.textContent = `⚠ 提示：${activeRec.id} 母版简历已更新（${activeRec.resume_updated_at || "-"}），当前通用话术更新于 ${activeRec.updated_at || "-"}，建议同步刷新。`;
  } else {
    el.masterGreetingStaleBanner.style.display = "none";
    el.masterGreetingStaleBanner.textContent = "";
  }

  el.masterGreetingBody.appendChild(buildCustomGreetingCard(activeTid, activeRec));

  if (!activeRec || !activeRec.exists || !String(activeRec.content || "").trim()) {
    const expectedName = (activeRec && activeRec.filename) || `${activeTid}_greeting.txt`;
    const empty = document.createElement("div");
    empty.className = "jd-missing";
    empty.textContent = `未找到 ${activeTid} 通用打招呼话术文件（期望路径：resume_studio/02_career_base/base_resumes/${expectedName}）。`;
    el.masterGreetingBody.appendChild(empty);
    el.masterGreetingCopyAllBtn.disabled = true;
    const baseDirName = (state.masterGreetingsData && state.masterGreetingsData.base_dir_name) || "base_resumes";
    el.masterGreetingMeta.textContent = `源文件：${baseDirName}/${expectedName}（尚未创建）`;
    return;
  }

  const rawText = String(activeRec.content || "").trim();
  const sections = parseGreetingSections(rawText);
  if (!sections.length) {
    const card = document.createElement("div");
    card.className = "greeting-card";
    const body = document.createElement("div");
    body.className = "greeting-card-body";
    body.textContent = rawText;
    card.appendChild(body);
    el.masterGreetingBody.appendChild(card);
  } else {
    for (const sec of sections) {
      const card = document.createElement("div");
      card.className = "greeting-card";

      const head = document.createElement("div");
      head.className = "greeting-card-head";

      const titleWrap = document.createElement("div");
      titleWrap.className = "greeting-card-title-wrap";
      const titleEl = document.createElement("div");
      titleEl.className = "greeting-card-title";
      titleEl.textContent = sec.title;

      const compactLen = sec.body.replace(/\s+/g, "").length;
      const countBadge = document.createElement("span");
      countBadge.className = "greeting-char-badge";
      countBadge.textContent = `${compactLen} 字`;
      titleWrap.append(titleEl, countBadge);

      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "btn btn-sm";
      copyBtn.textContent = "一键复制";
      copyBtn.addEventListener("click", () => {
        copyTextWithFallback(sec.body, `已复制【${activeRec.id} · ${sec.title}】`);
      });

      head.append(titleWrap, copyBtn);
      const bodyEl = document.createElement("div");
      bodyEl.className = "greeting-card-body";
      bodyEl.textContent = sec.body;

      card.append(head, bodyEl);
      el.masterGreetingBody.appendChild(card);
    }
  }

  el.masterGreetingCopyAllBtn.disabled = false;
  const baseDirName = (state.masterGreetingsData && state.masterGreetingsData.base_dir_name) || "base_resumes";
  const updPart = activeRec.updated_at ? `（更新于 ${activeRec.updated_at}）` : "";
  el.masterGreetingMeta.textContent = `源文件：${baseDirName}/${activeRec.filename}${updPart} · 修改本地文件后重开即生效`;
}

export async function openMasterGreetingModal(templateId, row) {
  const normalized = String(templateId || "M1").trim().toUpperCase();
  state.activeGreetingTemplate = MATCH_TEMPLATE_LABELS[normalized] && normalized !== "NONE" ? normalized : "M1";
  state.activeGreetingRow = row || null;

  const jobTitle = row && row.job && row.job.title ? String(row.job.title) : "";
  const company = row && row.job && row.job.boss_name
    ? String(row.job.boss_name)
    : (row && row.detail && row.detail.company ? String(row.detail.company) : "");
  const bestTpl = row && row.match ? String(row.match.best_template || "").trim().toUpperCase() : "";
  const parts = [];
  if (jobTitle) parts.push(company ? `${jobTitle} · ${company}` : jobTitle);
  if (bestTpl && bestTpl !== "NONE") {
    parts.push(`当前岗位推荐：${MATCH_TEMPLATE_LABELS[bestTpl] || bestTpl}`);
  }
  el.masterGreetingModalSubtitle.textContent = parts.join(" | ");

  el.masterGreetingStaleBanner.style.display = "none";
  el.masterGreetingStaleBanner.textContent = "";
  el.masterGreetingTabs.textContent = "";
  el.masterGreetingBody.textContent = "";
  el.masterGreetingMeta.textContent = "";
  el.masterGreetingCopyAllBtn.disabled = true;

  el.masterGreetingModal.classList.add("open");
  document.body.classList.add("modal-open");

  if (state.importedMode && (!state.outputFolders || !state.outputFolders.exists)) {
    const warn = document.createElement("div");
    warn.className = "jd-missing";
    warn.textContent = "纯本地导入模式无法读取本地母版话术文件，请通过 job_viewer.py 启动本地服务查看。";
    el.masterGreetingBody.appendChild(warn);
    return;
  }

  const loading = document.createElement("div");
  loading.className = "sub-text";
  loading.textContent = "正在读取本地母版打招呼话术...";
  el.masterGreetingBody.appendChild(loading);

  try {
    const data = await fetchMasterGreetings();
    if (!el.masterGreetingModal.classList.contains("open")) return;
    state.masterGreetingsData = data;
    state.masterGreetingsLoaded = true;
    state.editingCustomGreetingTpl = "";
    renderMasterGreetingModalView();
    hooks.refreshModalMatchCard?.();
  } catch (err) {
    if (!el.masterGreetingModal.classList.contains("open")) return;
    el.masterGreetingBody.textContent = "";
    const errBox = document.createElement("div");
    errBox.className = "jd-missing";
    errBox.textContent = `加载母版话术失败：${err.message || "未知错误"}`;
    el.masterGreetingBody.appendChild(errBox);
  }
}

export function closeMasterGreetingModal() {
  el.masterGreetingModal.classList.remove("open");
  state.activeGreetingRow = null;
  state.editingCustomGreetingTpl = "";
  syncBodyModalOpenState();
}

export function copyActiveMasterGreetingAll() {
  const activeRec = getActiveMasterGreetingRecord();
  if (!activeRec || !String(activeRec.content || "").trim()) {
    showToast("当前母版暂无可复制的通用话术");
    return;
  }
  copyTextWithFallback(
    String(activeRec.content).trim(),
    `已复制 ${activeRec.id} 全部通用话术`
  );
}

function buildAdhocRowFromResult(result) {
  const input = (result && result.input_summary) || {};
  const domain = (result && result.domain) || {};
  const domainItems = Array.isArray(domain.tags) ? domain.tags : [];
  return {
    job: {
      title: input.title || "临时粘贴岗位",
      boss_name: input.company || "",
      company_industry: input.industry || "",
      salary: input.salary || "",
      location: input.location || "",
      skills: Array.isArray(input.skills) ? input.skills.join(" | ") : "",
    },
    detail: {
      company: input.company || "",
      jd: "",
    },
    match: (result && result.match) || null,
    domainItems,
  };
}

function renderAdhocHistoryBar() {
  if (!el.adhocHistoryBar) return;
  el.adhocHistoryBar.textContent = "";
  if (!state.adhocHistory.length) {
    el.adhocHistoryBar.style.display = "none";
    return;
  }
  el.adhocHistoryBar.style.display = "flex";
  const label = document.createElement("span");
  label.className = "adhoc-history-label";
  label.textContent = "最近速评：";
  el.adhocHistoryBar.appendChild(label);

  for (const item of state.adhocHistory) {
    const btn = document.createElement("button");
    btn.type = "button";
    const isActive = state.adhocActiveResult === item.result;
    btn.className = `adhoc-history-pill${isActive ? " is-active" : ""}`;
    const m = (item.result && item.result.match) || {};
    const titleShort = (item.label || "临时JD").slice(0, 14);
    btn.textContent = `${titleShort} · ${m.best_template || "-"} ${m.score ?? 0}分`;
    btn.title = `${item.label || "临时JD"}（点击切回该次评分结果）`;
    btn.addEventListener("click", () => {
      el.adhocTitleInput.value = item.input.title || "";
      el.adhocCompanyInput.value = item.input.company || "";
      el.adhocIndustryInput.value = item.input.industry || "";
      el.adhocJdTextarea.value = item.input.jd || "";
      el.adhocJdCharCount.textContent = `${el.adhocJdTextarea.value.length} 字`;
      state.adhocActiveResult = item.result;
      renderAdhocResultView();
    });
    el.adhocHistoryBar.appendChild(btn);
  }
}

export function renderAdhocResultView() {
  const result = state.adhocActiveResult;
  if (!result || !result.match) {
    el.adhocResultSection.style.display = "none";
    el.adhocResultHeader.textContent = "";
    el.adhocMatchCardMount.textContent = "";
    renderAdhocHistoryBar();
    return;
  }

  el.adhocResultSection.style.display = "block";
  el.adhocResultHeader.textContent = "";

  const input = result.input_summary || {};
  const left = document.createElement("div");
  left.className = "adhoc-result-title-wrap";
  const headText = document.createElement("span");
  headText.className = "adhoc-result-title";
  const titleParts = [input.title || "未填岗位名", input.company || ""].filter(Boolean);
  headText.textContent = titleParts.join(" · ");
  left.appendChild(headText);

  const sig = result.signal || null;
  if (sig && sig.tier) {
    const sigPill = document.createElement("span");
    const hasFlags = Array.isArray(sig.flags) && sig.flags.length > 0;
    sigPill.className = `adhoc-signal-pill tier-${sig.tier}`;
    sigPill.textContent = `有效性 ${sig.tier} · ${sig.score ?? 0}${hasFlags ? " ⚠" : ""}`;
    const sub = sig.subscores || {};
    const riskTip = (sig.risks && sig.risks.length) ? ` | 风险：${sig.risks.slice(0, 2).join("；")}` : "";
    sigPill.title = `活跃 ${sub.activity ?? 0}/35 · 主体 ${sub.authority ?? 0}/25 · JD ${sub.jd_quality ?? 0}/25 · 薪酬 ${sub.salary ?? 0}/15${riskTip}`;
    left.appendChild(sigPill);
  }

  const domain = result.domain || {};
  const domainTags = Array.isArray(domain.tags) ? domain.tags : [];
  if (domainTags.length) {
    const tagsWrap = document.createElement("span");
    tagsWrap.className = "adhoc-result-domains";
    for (const tagItem of domainTags) {
      tagsWrap.appendChild(createDomainTagElement(tagItem));
    }
    left.appendChild(tagsWrap);
  }
  el.adhocResultHeader.appendChild(left);

  const meta = document.createElement("span");
  meta.className = "adhoc-result-meta";
  meta.textContent = `JD ${input.jd_chars || 0} 字 · 耗时 ${result.elapsed_ms ?? 0} ms`;
  el.adhocResultHeader.appendChild(meta);

  if (!String(input.title || "").trim()) {
    const warn = document.createElement("div");
    warn.className = "adhoc-title-warn";
    warn.textContent = "提示：未填「岗位名称」，原型分与领域分可能偏低 10–20 分；补填标题后可与本地离线评分对齐。";
    el.adhocResultHeader.appendChild(warn);
  }

  const pseudoRow = buildAdhocRowFromResult(result);
  hooks.renderModalMatchCardContent?.(el.adhocMatchCardMount, pseudoRow);
  renderAdhocHistoryBar();
}

export function refreshAdhocMatchCard() {
  if (el.adhocScoreModal && el.adhocScoreModal.classList.contains("open") && state.adhocActiveResult) {
    renderAdhocResultView();
  }
}

export function openAdhocScoreModal() {
  if (!el.adhocScoreModal) return;
  el.adhocJdCharCount.textContent = `${el.adhocJdTextarea.value.length} 字`;
  el.adhocScoreModal.classList.add("open");
  document.body.classList.add("modal-open");
  renderAdhocResultView();
  setTimeout(() => {
    if (!el.adhocJdTextarea.value.trim()) {
      el.adhocJdTextarea.focus();
    }
  }, 0);
}

export function closeAdhocScoreModal() {
  if (!el.adhocScoreModal) return;
  el.adhocScoreModal.classList.remove("open");
  syncBodyModalOpenState();
}

export function clearAdhocScoreForm() {
  el.adhocTitleInput.value = "";
  el.adhocCompanyInput.value = "";
  el.adhocIndustryInput.value = "";
  el.adhocJdTextarea.value = "";
  el.adhocJdCharCount.textContent = "0 字";
  state.adhocActiveResult = null;
  renderAdhocResultView();
  el.adhocJdTextarea.focus();
}

export async function submitAdhocScore() {
  if (state.adhocScoring) return;
  const jd = el.adhocJdTextarea.value.trim();
  if (!jd) {
    showToast("请先粘贴岗位 JD 正文");
    el.adhocJdTextarea.focus();
    return;
  }
  if (state.importedMode && (!state.outputFolders || !state.outputFolders.exists)) {
    showToast("纯本地导入模式无法调用离线评分接口，请通过 job_viewer.py 启动本地服务");
    return;
  }

  const title = el.adhocTitleInput.value.trim();
  const company = el.adhocCompanyInput.value.trim();
  const industryOrSkills = el.adhocIndustryInput.value.trim();

  state.adhocScoring = true;
  el.adhocSubmitBtn.disabled = true;
  el.adhocSubmitBtn.textContent = "评分中...";

  try {
    const data = await scoreAdhocJd({
      title,
      company,
      industry: industryOrSkills,
      skills: industryOrSkills,
      jd,
      include_greetings: true,
      source: "viewer_modal",
    });
    state.adhocActiveResult = data;
    const label = [title, company].filter(Boolean).join("·") || jd.replace(/\s+/g, " ").slice(0, 16);
    state.adhocHistory = [
      {
        label,
        input: { title, company, industry: industryOrSkills, jd },
        result: data,
      },
      ...state.adhocHistory.filter(h => !(h.input.jd === jd && h.input.title === title && h.input.company === company)),
    ].slice(0, 5);
    renderAdhocResultView();
    const m = data.match || {};
    showToast(`评分完成：推荐 ${m.best_template || "NONE"}（${m.score ?? 0} 分 · ${m.route_label || ""}）`);
  } catch (err) {
    showToast(err.message || "即时 JD 评分失败");
  } finally {
    state.adhocScoring = false;
    el.adhocSubmitBtn.disabled = false;
    el.adhocSubmitBtn.textContent = "立即评分 (Ctrl+Enter)";
  }
}

// ---------------------------------------------------------------------------
// V3.3 面试自我介绍、钩子追问树与倒计时演练弹窗
// ---------------------------------------------------------------------------
const INTERVIEW_DURATION_META = [
  { key: "1min", label: "1 分钟极速版", seconds: 90 },
  { key: "2min", label: "2 分钟标准版", seconds: 120 },
  { key: "3min", label: "3 分钟深度版", seconds: 180 },
];
const INTERVIEW_PERSONA_TABS = [
  { key: "A", label: "A · 企业AI平台(M1)" },
  { key: "B", label: "B · 行业垂直AI(M2)" },
  { key: "C", label: "C · C端AI增长(M3)" },
];

let interviewTimerHandle = null;
let interviewTimerRemain = 120;
let interviewTimerRunning = false;

function stopInterviewTimer() {
  if (interviewTimerHandle) {
    clearInterval(interviewTimerHandle);
    interviewTimerHandle = null;
  }
  interviewTimerRunning = false;
}

function resetInterviewTimerForDuration(durKey) {
  stopInterviewTimer();
  const meta = INTERVIEW_DURATION_META.find(d => d.key === durKey) || INTERVIEW_DURATION_META[1];
  interviewTimerRemain = meta.seconds;
}

function formatTimerClock(sec) {
  const neg = sec < 0;
  const abs = Math.abs(sec);
  const mm = String(Math.floor(abs / 60)).padStart(2, "0");
  const ss = String(abs % 60).padStart(2, "0");
  return `${neg ? "-" : ""}${mm}:${ss}`;
}

function getActiveInterviewScriptText() {
  const data = state.interviewMasters;
  const pid = state.activeInterviewPersona || "A";
  const dkey = state.activeInterviewDuration || "2min";
  if (!data) return "";
  const rec = data.by_persona && data.by_persona[pid];
  if (!rec) return "";
  const customEntry = rec.custom && rec.custom[dkey];
  if (customEntry && customEntry.text) return customEntry.text;
  const ver = rec.versions && rec.versions[dkey];
  return (ver && ver.script) || "";
}

export function cancelCustomIntroEdit() {
  if (!state.editingCustomIntroKey) return;
  state.editingCustomIntroKey = "";
  if (el.interviewIntroModal && el.interviewIntroModal.classList.contains("open")) {
    renderInterviewIntroModal();
  }
  const embeddedMount = document.getElementById("modalInterviewEmbeddedLib");
  if (embeddedMount && state.activeModalTab === "interview") {
    const recP = embeddedMount.dataset.recommendedPersona || "";
    const jid = embeddedMount.dataset.jobId || "";
    renderInterviewLibraryContent(embeddedMount, { recommendedPersona: recP, includeTabs: true, jobId: jid });
  }
}

export function closeInterviewIntroModal() {
  stopInterviewTimer();
  state.editingCustomIntroKey = "";
  if (el.interviewIntroModal) {
    el.interviewIntroModal.classList.remove("open");
  }
  syncBodyModalOpenState();
}

export async function copyActiveInterviewScript() {
  const text = getActiveInterviewScriptText();
  if (!text) {
    showToast("当前视图暂无可复制口语稿");
    return;
  }
  await copyTextWithFallback(text, `已复制画像 ${state.activeInterviewPersona}（${state.activeInterviewDuration}）口语稿`);
}

export function renderInterviewLibraryContent(
  container,
  {
    recommendedPersona = "",
    includeTabs = false,
    jobId = "",
    onStateChange = null,
    staleBannerEl = null,
    metaEl = null,
    copyFooterBtn = null,
  } = {},
) {
  if (!container) return;
  const data = state.interviewMasters;
  const activeTab = state.activeInterviewPersona || "A";
  const activeDur = state.activeInterviewDuration || "2min";

  const triggerRerender = () => {
    if (typeof onStateChange === "function") {
      onStateChange();
    } else {
      renderInterviewLibraryContent(container, {
        recommendedPersona,
        includeTabs,
        jobId,
        onStateChange,
        staleBannerEl,
        metaEl,
        copyFooterBtn,
      });
    }
  };

  container.textContent = "";
  if (staleBannerEl) staleBannerEl.style.display = "none";

  if (includeTabs) {
    const tabRow = document.createElement("div");
    tabRow.className = "interview-sub-tabs-row";

    const subTabs = document.createElement("div");
    subTabs.className = "master-greeting-tabs interview-sub-tabs";
    subTabs.setAttribute("role", "tablist");
    for (const tab of INTERVIEW_PERSONA_TABS) {
      const btn = document.createElement("button");
      btn.type = "button";
      const isRec = Boolean(recommendedPersona && recommendedPersona === tab.key);
      btn.className = `master-greeting-tab${activeTab === tab.key ? " is-active" : ""}`;
      btn.textContent = isRec ? `${tab.label} ★` : tab.label;
      btn.setAttribute("role", "tab");
      btn.setAttribute("aria-selected", String(activeTab === tab.key));
      btn.addEventListener("click", () => {
        state.activeInterviewPersona = tab.key;
        state.editingCustomIntroKey = "";
        stopInterviewTimer();
        triggerRerender();
      });
      subTabs.appendChild(btn);
    }
    tabRow.appendChild(subTabs);

    if (jobId) {
      const copyCmdBtn = document.createElement("button");
      copyCmdBtn.type = "button";
      copyCmdBtn.className = "btn btn-sm interview-copy-prep-cmd-btn";
      copyCmdBtn.textContent = "复制「面试准备」指令";
      copyCmdBtn.title = `复制考前 10 分钟微调指令：面试准备 ${jobId}`;
      copyCmdBtn.addEventListener("click", () => {
        copyTextWithFallback(`面试准备 ${jobId}`, `已复制指令：面试准备 ${jobId}`);
      });
      tabRow.appendChild(copyCmdBtn);
    }
    container.appendChild(tabRow);
  }

  if (!data || !data.base_dir_exists) {
    const empty = document.createElement("div");
    empty.className = "artifact-empty";
    empty.textContent = "暂未找到本地面试母版目录（resume_studio/02_career_base/interview_base），请在对话中触发「生成面试母版」。";
    container.appendChild(empty);
    if (metaEl) metaEl.textContent = "";
    if (copyFooterBtn) copyFooterBtn.disabled = true;
    return;
  }

  const rec = data.by_persona && data.by_persona[activeTab];
  if (!rec || !rec.exists) {
    const empty = document.createElement("div");
    empty.className = "artifact-empty";
    empty.textContent = `暂未找到画像 ${activeTab} 的面试母版（${activeTab}_intro.json）。`;
    container.appendChild(empty);
    if (metaEl) metaEl.textContent = "";
    if (copyFooterBtn) copyFooterBtn.disabled = true;
    return;
  }

  if (rec.stale) {
    const staleMsg = `提示：对应简历母版（${rec.template_id || activeTab}）比面试自我介绍母版更新，建议按需运行「重刷面试母版」保持口径同步。`;
    if (staleBannerEl) {
      staleBannerEl.style.display = "block";
      staleBannerEl.textContent = staleMsg;
    } else {
      const banner = document.createElement("div");
      banner.className = "master-greeting-stale-banner";
      banner.textContent = staleMsg;
      container.appendChild(banner);
    }
  }

  // Toolbar: duration switcher + countdown drill timer
  const toolbar = document.createElement("div");
  toolbar.className = "interview-toolbar";

  const durGroup = document.createElement("div");
  durGroup.className = "interview-seg-group";
  for (const d of INTERVIEW_DURATION_META) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `interview-seg-btn${activeDur === d.key ? " active" : ""}`;
    btn.textContent = d.label;
    btn.addEventListener("click", () => {
      state.activeInterviewDuration = d.key;
      state.editingCustomIntroKey = "";
      resetInterviewTimerForDuration(d.key);
      triggerRerender();
    });
    durGroup.appendChild(btn);
  }

  const timerWrap = document.createElement("div");
  timerWrap.className = "interview-timer-wrap";
  const clockSpan = document.createElement("span");
  clockSpan.className = `interview-timer-clock${interviewTimerRemain <= 0 ? " is-over" : ""}`;
  clockSpan.textContent = formatTimerClock(interviewTimerRemain);

  const toggleTimerBtn = document.createElement("button");
  toggleTimerBtn.type = "button";
  toggleTimerBtn.className = "btn btn-sm";
  toggleTimerBtn.textContent = interviewTimerRunning ? "暂停" : "计时演练";
  toggleTimerBtn.addEventListener("click", () => {
    if (interviewTimerRunning) {
      stopInterviewTimer();
      toggleTimerBtn.textContent = "继续计时";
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
  resetTimerBtn.className = "btn btn-sm";
  resetTimerBtn.textContent = "重置";
  resetTimerBtn.addEventListener("click", () => {
    resetInterviewTimerForDuration(activeDur);
    clockSpan.textContent = formatTimerClock(interviewTimerRemain);
    clockSpan.classList.remove("is-over");
    toggleTimerBtn.textContent = "计时演练";
  });

  timerWrap.append(clockSpan, toggleTimerBtn, resetTimerBtn);
  toolbar.append(durGroup, timerWrap);
  container.appendChild(toolbar);

  const ver = (rec.versions && rec.versions[activeDur]) || {};
  const customEntry = (rec.custom && rec.custom[activeDur]) || {};
  const customText = String(customEntry.text || "").trim();
  const baseScript = String(ver.script || "").trim();
  const displayScript = customText || baseScript;
  const compactChars = displayScript.replace(/\s+/g, "").length;
  const cpm = Number(data.speech_chars_per_min) || 230;
  const estSec = compactChars ? Math.max(1, Math.round((compactChars / cpm) * 60)) : 0;
  const estMinStr = `${Math.floor(estSec / 60)}分${String(estSec % 60).padStart(2, "0")}秒`;

  if (copyFooterBtn) copyFooterBtn.disabled = !displayScript;
  if (metaEl) {
    metaEl.textContent = `${rec.label} · ${compactChars} 字 · 预计口述 ${estMinStr}${customText ? "（已启用自定义口语稿）" : "（标准母版）"}`;
  }

  // 1. 脱稿提纲（平铺首位，支持与口语稿一致的在线微调/保存/恢复母版）
  const baseOutline = Array.isArray(ver.outline_4) ? ver.outline_4 : [];
  const customOutline = Array.isArray(customEntry.outline) && customEntry.outline.length ? customEntry.outline : [];
  const hasCustomOutline = customOutline.length > 0;
  const outlineItems = hasCustomOutline ? customOutline : baseOutline;
  const outlineEditKey = `outline_${activeTab}_${activeDur}`;
  const isEditingOutline = state.editingCustomIntroKey === outlineEditKey;

  if (outlineItems.length || isEditingOutline) {
    const outlineCard = document.createElement("div");
    outlineCard.className = `interview-card interview-outline-card${hasCustomOutline ? " is-custom" : ""}`;
    const oHead = document.createElement("div");
    oHead.className = "interview-card-head";
    const oTitle = document.createElement("div");
    oTitle.className = "interview-card-title";
    oTitle.textContent = `1. 脱稿提纲（${ver.label || activeDur} · ${outlineItems.length} 组关键词）${hasCustomOutline ? " · 自定义版" : ""}`;

    const oRight = document.createElement("div");
    oRight.className = "modal-toolbar-group";
    if (!isEditingOutline) {
      const oCopyBtn = document.createElement("button");
      oCopyBtn.type = "button";
      oCopyBtn.className = "btn btn-sm";
      oCopyBtn.textContent = "复制提纲";
      oCopyBtn.disabled = outlineItems.length === 0;
      oCopyBtn.addEventListener("click", () => {
        copyTextWithFallback(outlineItems.map((x, idx) => `${idx + 1}. ${x}`).join("\n"), "已复制脱稿提纲");
      });
      oRight.appendChild(oCopyBtn);

      const oEditBtn = document.createElement("button");
      oEditBtn.type = "button";
      oEditBtn.className = "btn btn-sm";
      oEditBtn.textContent = hasCustomOutline ? "编辑自定义版" : "在线微调";
      oEditBtn.addEventListener("click", () => {
        state.editingCustomIntroKey = outlineEditKey;
        triggerRerender();
      });
      oRight.appendChild(oEditBtn);

      if (hasCustomOutline) {
        const oRevertBtn = document.createElement("button");
        oRevertBtn.type = "button";
        oRevertBtn.className = "btn btn-sm";
        oRevertBtn.textContent = "恢复母版";
        oRevertBtn.addEventListener("click", async () => {
          try {
            await saveCustomIntro(activeTab, activeDur, "", "outline");
            triggerRerender();
            showToast("已恢复标准母版脱稿提纲");
          } catch (err) {
            showToast(err.message || "恢复失败");
          }
        });
        oRight.appendChild(oRevertBtn);
      }
    }
    oHead.append(oTitle, oRight);
    outlineCard.appendChild(oHead);

    if (isEditingOutline) {
      const oTa = document.createElement("textarea");
      oTa.className = "note-textarea interview-outline-textarea";
      oTa.maxLength = 2000;
      oTa.placeholder = "每行输入 1 条脱稿关键词提纲（建议 4 条）...";
      oTa.value = outlineItems.join("\n");

      const oBar = document.createElement("div");
      oBar.className = "note-modal-footer";
      const oCnt = document.createElement("span");
      oCnt.className = "note-char-count";
      const updateOutlineCnt = () => {
        const lines = oTa.value.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
        oCnt.textContent = `${lines.length} 条提纲 · ${oTa.value.replace(/\s+/g, "").length} 字（每行一条）`;
      };
      updateOutlineCnt();
      oTa.addEventListener("input", updateOutlineCnt);

      const oBtns = document.createElement("div");
      oBtns.className = "modal-toolbar-group";
      const oCancelBtn = document.createElement("button");
      oCancelBtn.type = "button";
      oCancelBtn.className = "btn btn-sm";
      oCancelBtn.textContent = "取消";
      oCancelBtn.addEventListener("click", () => {
        state.editingCustomIntroKey = "";
        triggerRerender();
      });

      const oSaveBtn = document.createElement("button");
      oSaveBtn.type = "button";
      oSaveBtn.className = "btn btn-sm btn-primary";
      oSaveBtn.textContent = "保存自定义版";
      oSaveBtn.addEventListener("click", async () => {
        oSaveBtn.disabled = true;
        try {
          await saveCustomIntro(activeTab, activeDur, oTa.value, "outline");
          state.editingCustomIntroKey = "";
          triggerRerender();
          showToast(`已保存画像 ${activeTab}（${activeDur}）自定义脱稿提纲`);
        } catch (err) {
          oSaveBtn.disabled = false;
          showToast(err.message || "保存失败");
        }
      });
      oBtns.append(oCancelBtn, oSaveBtn);
      oBar.append(oCnt, oBtns);
      outlineCard.append(oTa, oBar);
    } else {
      const ol = document.createElement("ol");
      ol.className = "interview-outline-list";
      for (const line of outlineItems) {
        const li = document.createElement("li");
        li.textContent = String(line || "");
        ol.appendChild(li);
      }
      outlineCard.appendChild(ol);
    }
    container.appendChild(outlineCard);
  }

  // 2. 口语稿（平铺第二位，含在线微调与三轮次视角）
  const scriptCard = document.createElement("div");
  scriptCard.className = `interview-card${customText ? " is-custom" : ""}`;
  const mainHead = document.createElement("div");
  mainHead.className = "interview-card-head";

  const headLeft = document.createElement("div");
  headLeft.className = "interview-card-title";
  headLeft.textContent = `2. 口语稿 · ${ver.label || activeDur}（${compactChars} 字 · 约 ${estMinStr}）${customText ? " · 自定义版" : ""}`;

  const headRight = document.createElement("div");
  headRight.className = "modal-toolbar-group";
  const editKey = `script_${activeTab}_${activeDur}`;
  const isEditing = state.editingCustomIntroKey === editKey;
  if (!isEditing) {
    const copyScriptBtn = document.createElement("button");
    copyScriptBtn.type = "button";
    copyScriptBtn.className = "btn btn-sm btn-primary";
    copyScriptBtn.textContent = "复制口语稿";
    copyScriptBtn.disabled = !displayScript;
    copyScriptBtn.addEventListener("click", () => {
      copyTextWithFallback(displayScript, `已复制画像 ${activeTab}（${activeDur}）口语稿`);
    });
    headRight.appendChild(copyScriptBtn);

    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className = "btn btn-sm";
    editBtn.textContent = customText ? "编辑自定义版" : "在线微调";
    editBtn.addEventListener("click", () => {
      state.editingCustomIntroKey = editKey;
      triggerRerender();
    });
    headRight.appendChild(editBtn);

    if (customText) {
      const revertBtn = document.createElement("button");
      revertBtn.type = "button";
      revertBtn.className = "btn btn-sm";
      revertBtn.textContent = "恢复母版";
      revertBtn.addEventListener("click", async () => {
        try {
          await saveCustomIntro(activeTab, activeDur, "");
          triggerRerender();
          showToast("已恢复标准母版口语稿");
        } catch (err) {
          showToast(err.message || "恢复失败");
        }
      });
      headRight.appendChild(revertBtn);
    }
  }
  mainHead.append(headLeft, headRight);
  scriptCard.appendChild(mainHead);

  if (isEditing) {
    const ta = document.createElement("textarea");
    ta.className = "note-textarea interview-edit-textarea";
    ta.maxLength = 2000;
    ta.value = displayScript;
    const bar = document.createElement("div");
    bar.className = "note-modal-footer";
    const cnt = document.createElement("span");
    cnt.className = "note-char-count";
    const updateCnt = () => {
      const len = ta.value.replace(/\s+/g, "").length;
      const s = len ? Math.max(1, Math.round((len / cpm) * 60)) : 0;
      cnt.textContent = `${len} 字 · 约 ${Math.floor(s / 60)}分${String(s % 60).padStart(2, "0")}秒`;
    };
    updateCnt();
    ta.addEventListener("input", updateCnt);

    const btns = document.createElement("div");
    btns.className = "modal-toolbar-group";
    const cancelBtn = document.createElement("button");
    cancelBtn.type = "button";
    cancelBtn.className = "btn btn-sm";
    cancelBtn.textContent = "取消";
    cancelBtn.addEventListener("click", () => {
      state.editingCustomIntroKey = "";
      triggerRerender();
    });

    const saveBtn = document.createElement("button");
    saveBtn.type = "button";
    saveBtn.className = "btn btn-sm btn-primary";
    saveBtn.textContent = "保存自定义版";
    saveBtn.addEventListener("click", async () => {
      saveBtn.disabled = true;
      try {
        await saveCustomIntro(activeTab, activeDur, ta.value);
        state.editingCustomIntroKey = "";
        triggerRerender();
        showToast(`已保存画像 ${activeTab}（${activeDur}）自定义口语稿`);
      } catch (err) {
        saveBtn.disabled = false;
        showToast(err.message || "保存失败");
      }
    });
    btns.append(cancelBtn, saveBtn);
    bar.append(cnt, btns);
    scriptCard.append(ta, bar);
  } else {
    const p = document.createElement("div");
    p.className = "interview-script-text";
    p.textContent = displayScript;
    scriptCard.appendChild(p);
  }

  // Round tips strip
  const roundTips = rec.round_tips || {};
  const roundEntries = [
    ["一面执行", roundTips.round_1],
    ["二面总监", roundTips.round_2],
    ["三面HR", roundTips.round_3],
  ].filter(([, v]) => Boolean(v));
  if (roundEntries.length) {
    const det = document.createElement("details");
    det.className = "interview-details-box";
    const sum = document.createElement("summary");
    sum.textContent = "三轮次视角切换提示（一面执行 / 二面总监 / 三面 HR）";
    det.appendChild(sum);
    for (const [rLbl, rTxt] of roundEntries) {
      const row = document.createElement("div");
      row.className = "interview-round-row";
      const b = document.createElement("strong");
      b.textContent = `${rLbl}：`;
      row.append(b, document.createTextNode(String(rTxt)));
      det.appendChild(row);
    }
    scriptCard.appendChild(det);
  }
  container.appendChild(scriptCard);

  // 3. 关联核心钩子与三层追问树（平铺第三位）
  const allHooks = Array.isArray(data.hooks) ? data.hooks : [];
  const hookMap = new Map(allHooks.map(h => [h.id, h]));
  const orderedHooks = (rec.hook_ids || []).map(id => hookMap.get(id)).filter(Boolean);
  if (orderedHooks.length) {
    const hTitle = document.createElement("div");
    hTitle.className = "interview-section-heading";
    hTitle.textContent = `3. 关联核心钩子与三层追问树（${orderedHooks.length} 个，点击展开 STARI 与口径）`;
    container.appendChild(hTitle);

    for (const hk of orderedHooks) {
      const det = document.createElement("details");
      det.className = "interview-hook-details";
      const sum = document.createElement("summary");
      sum.textContent = `${hk.title} —— ${hk.one_liner || ""}`;
      det.appendChild(sum);

      const inner = document.createElement("div");
      inner.className = "interview-hook-body";

      const stari = hk.stari || {};
      if (stari.insight) {
        const ins = document.createElement("div");
        ins.className = "interview-insight-box";
        const b = document.createElement("strong");
        b.textContent = "核心 Insight：";
        ins.append(b, document.createTextNode(stari.insight));
        inner.appendChild(ins);
      }

      const calibers = Array.isArray(hk.metric_caliber) ? hk.metric_caliber : [];
      if (calibers.length) {
        const calBox = document.createElement("div");
        calBox.className = "interview-caliber-box";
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
          qaBox.className = "interview-qa-item";
          const qLine = document.createElement("div");
          qLine.className = "interview-qa-q";
          qLine.textContent = `[${layerLbl}] ${qa.q || ""}`;
          const aLine = document.createElement("div");
          aLine.className = "interview-qa-a";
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

export function renderInterviewIntroModal() {
  if (!el.interviewIntroModal || !el.interviewIntroTabs || !el.interviewIntroBody) return;
  const activeTab = state.activeInterviewPersona || "A";

  el.interviewIntroTabs.textContent = "";
  for (const tab of INTERVIEW_PERSONA_TABS) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `master-greeting-tab${activeTab === tab.key ? " is-active" : ""}`;
    btn.textContent = tab.label;
    btn.setAttribute("role", "tab");
    btn.setAttribute("aria-selected", String(activeTab === tab.key));
    btn.addEventListener("click", () => {
      state.activeInterviewPersona = tab.key;
      state.editingCustomIntroKey = "";
      stopInterviewTimer();
      renderInterviewIntroModal();
    });
    el.interviewIntroTabs.appendChild(btn);
  }

  renderInterviewLibraryContent(el.interviewIntroBody, {
    includeTabs: false,
    onStateChange: renderInterviewIntroModal,
    staleBannerEl: el.interviewIntroStaleBanner,
    metaEl: el.interviewIntroMeta,
    copyFooterBtn: el.interviewIntroCopyBtn,
  });
}

export async function openInterviewIntroModal(personaHint = "") {
  if (!el.interviewIntroModal) return;
  const cleanP = String(personaHint || "").trim().toUpperCase();
  if (cleanP === "A" || cleanP === "B" || cleanP === "C") {
    state.activeInterviewPersona = cleanP;
  }
  state.editingCustomIntroKey = "";
  resetInterviewTimerForDuration(state.activeInterviewDuration || "2min");
  el.interviewIntroModal.classList.add("open");
  document.body.classList.add("modal-open");
  try {
    await fetchInterviewMasters();
  } catch (err) {
    showToast(err.message || "读取面试母版失败");
  }
  renderInterviewIntroModal();
}
