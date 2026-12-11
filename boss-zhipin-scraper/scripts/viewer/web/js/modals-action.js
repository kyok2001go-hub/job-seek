import { fetchMasterGreetings, saveAnnotationPatch, saveMasterCustomGreeting } from "./api.js";
import { MATCH_TEMPLATE_LABELS } from "./constants.js";
import { parseGreetingSections } from "./modal-artifacts.js";
import { copyTextWithFallback, el, getAnnotation, hooks, showToast, state } from "./state.js";

function syncBodyModalOpenState() {
  if (
    !el.detailModal.classList.contains("open")
    && !el.noteModal.classList.contains("open")
    && !el.batchStatusModal.classList.contains("open")
    && !el.batchPriorityModal.classList.contains("open")
    && !el.masterGreetingModal.classList.contains("open")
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
