import {
  batchUpdatePriority,
  batchUpdateStatus,
  bootstrapFromServer,
  fetchCatalogAndLoad,
  fetchCatalogOnly,
  generateRefreshCommand,
  openMasterFolder,
  openOutputFolderForJob,
  preloadMasterGreetings,
  rebuildMergedRows,
  saveAnnotationPatch,
} from "./api.js";
import { PROCESS_STATUS_VALUES, priorityClassName, statusClassName } from "./constants.js";
import { exportFilteredCsv } from "./csv.js";
import {
  MULTI_FILTERS,
  applyFiltersAndRender,
  clearLoadedDatasetForPool,
  clearMultiFilterFixedPosition,
  closeAllMultiFilterMenus,
  hasAnyActiveFilter,
  populateCatalogSelectors,
  refreshDynamicFilters,
  renderMetaStrip,
  renderMultiFilter,
  renderPoolPicker,
  resetFilters,
  setViewMode,
  syncFilterPanelCollapseUI,
  syncSelectionControls,
} from "./filters.js";
import {
  closeModal,
  jumpToModalJdSection,
  openModal,
  refreshModalMatchCard,
  renderActiveModalTab,
  renderModalMatchCardContent,
  syncModalAnnotationControls,
} from "./modal-detail.js";
import {
  cancelCustomGreetingEdit,
  cancelCustomIntroEdit,
  clearAdhocScoreForm,
  closeAdhocScoreModal,
  closeBatchPriorityModal,
  closeBatchStatusModal,
  closeInterviewIntroModal,
  closeMasterGreetingModal,
  closeNoteModal,
  copyActiveInterviewScript,
  copyActiveMasterGreetingAll,
  openAdhocScoreModal,
  openBatchPriorityModal,
  openBatchStatusModal,
  openInterviewIntroModal,
  openMasterGreetingModal,
  openNoteModal,
  refreshAdhocMatchCard,
  saveNoteFromModal,
  submitAdhocScore,
} from "./modals-action.js";
import {
  copyTextWithFallback,
  el,
  getAnnotation,
  hooks,
  loadLocalAnnotations,
  rowJobId,
  saveViewerUiState,
  showToast,
  state,
} from "./state.js";
import { renderTable } from "./table.js";

// Wire UI callbacks into state.hooks to preserve acyclic ES module dependencies.
Object.assign(hooks, {
  applyFiltersAndRender,
  renderMetaStrip,
  refreshDynamicFilters,
  populateCatalogSelectors,
  setViewMode,
  clearLoadedDatasetForPool,
  syncSelectionControls,
  resetFilters,
  openModal,
  openNoteModal,
  syncModalAnnotationControls,
  closeBatchStatusModal,
  closeBatchPriorityModal,
  openMasterGreetingModal,
  refreshModalMatchCard: () => {
    refreshModalMatchCard();
    refreshAdhocMatchCard();
  },
  renderModalMatchCardContent,
  renderPoolPicker,
  renderTable,
  syncFilterPanelCollapseUI,
});

// 事件绑定
el.refreshBtn.addEventListener("click", () => {
  if (state.mode === "pool" && state.poolConfirmedFiles.size === 0) {
    fetchCatalogOnly()
      .then(() => showToast("已刷新本地目录"))
      .catch(err => showToast(err.message));
    return;
  }
  if (state.mode === "pool") {
    const confirmed = Array.from(state.poolConfirmedFiles).join(",");
    fetchCatalogAndLoad(confirmed, undefined, undefined, "pool")
      .then(() => showToast("已刷新本地目录与合并池数据"))
      .catch(err => showToast(err.message));
    return;
  }
  const currentJobs = el.jobsFileSelect.value || undefined;
  const currentDetails = el.detailsFileSelect.value || undefined;
  const currentCompare = el.compareFileSelect.value || undefined;
  fetchCatalogAndLoad(currentJobs, currentDetails, currentCompare, "single")
    .then(() => showToast("已刷新本地目录"))
    .catch(err => showToast(err.message));
});

el.modeSingleBtn.addEventListener("click", () => {
  if (state.mode === "single") return;
  state.poolEditing = false;
  setViewMode("single");
  const first = el.jobsFileSelect.value || (state.catalog && state.catalog.jobs_files[0] && state.catalog.jobs_files[0].filename);
  if (first) {
    fetchCatalogAndLoad(first, undefined, undefined, "single").catch(err => showToast(err.message));
  }
});

el.modePoolBtn.addEventListener("click", () => {
  if (state.mode === "pool") return;
  state.poolEditing = false;
  state.poolConfirmedFiles.clear();
  state.poolDraftFiles.clear();
  setViewMode("pool");
  clearLoadedDatasetForPool();
  if (state.catalog) renderPoolPicker(state.catalog);
});

el.poolEditBtn.addEventListener("click", () => {
  state.poolEditing = true;
  state.poolDraftFiles = new Set(state.poolConfirmedFiles);
  if (state.catalog) renderPoolPicker(state.catalog);
});

el.poolCancelBtn.addEventListener("click", () => {
  state.poolEditing = false;
  state.poolDraftFiles = new Set(state.poolConfirmedFiles);
  if (state.catalog) renderPoolPicker(state.catalog);
});

el.poolSelectAllBtn.addEventListener("click", () => {
  if (!state.catalog || !state.poolEditing) return;
  state.poolDraftFiles = new Set((state.catalog.jobs_files || []).map(f => f.filename));
  renderPoolPicker(state.catalog);
});

el.poolClearBtn.addEventListener("click", () => {
  if (!state.poolEditing) return;
  state.poolDraftFiles.clear();
  if (state.catalog) renderPoolPicker(state.catalog);
});

el.poolApplyBtn.addEventListener("click", () => {
  const list = Array.from(state.poolDraftFiles);
  if (!list.length) return;
  fetchCatalogAndLoad(list.join(","), undefined, undefined, "pool")
    .then(() => showToast(`已合并加载 ${list.length} 批数据`))
    .catch(err => showToast(err.message));
});

el.jobsFileSelect.addEventListener("change", () => {
  const nextJobs = el.jobsFileSelect.value;
  if (!nextJobs) return;
  fetchCatalogAndLoad(nextJobs, undefined, undefined, "single").catch(err => showToast(err.message));
});

el.detailsFileSelect.addEventListener("change", () => {
  const currentJobs = el.jobsFileSelect.value;
  if (!currentJobs) return;
  fetchCatalogAndLoad(currentJobs, el.detailsFileSelect.value, el.compareFileSelect.value, "single").catch(err => showToast(err.message));
});

el.compareFileSelect.addEventListener("change", () => {
  const currentJobs = el.jobsFileSelect.value;
  if (!currentJobs) return;
  fetchCatalogAndLoad(currentJobs, el.detailsFileSelect.value, el.compareFileSelect.value, "single").catch(err => showToast(err.message));
});

el.importJobsInput.addEventListener("change", async (e) => {
  const file = e.target.files && e.target.files[0];
  if (!file) return;
  try {
    const payload = JSON.parse(await file.text());
    if (Array.isArray(payload)) {
      state.jobs = payload;
      state.meta = { keyword: "本地导入", city: "", total: payload.length };
    } else if (payload && Array.isArray(payload.jobs)) {
      state.jobs = payload.jobs;
      state.meta = {
        keyword: payload.keyword || "",
        city: payload.city || "",
        filter_desc: payload.filter_desc || [],
        company_filter: payload.company_filter || "",
        scraped_at: payload.scraped_at || "",
        total: payload.total || payload.jobs.length,
      };
    } else {
      throw new Error("所选文件不是有效的列表 JSON");
    }
    state.importedMode = true;
    state.poolEditing = false;
    setViewMode("single");
    state.jobsFile = file.name;
    state.jobsFiles = [file.name];
    state.compareFile = "";
    state.signals = {};
    state.domains = {};
    state.matches = {};
    state.diff = {};
    state.missingJobs = [];
    state.annotations = loadLocalAnnotations();
    rebuildMergedRows();
    refreshDynamicFilters();
    renderMetaStrip();
    applyFiltersAndRender();
    showToast(`已导入列表：${file.name}`);
  } catch (err) {
    showToast(err.message || "读取列表 JSON 失败");
  } finally {
    e.target.value = "";
  }
});

el.importDetailsInput.addEventListener("change", async (e) => {
  const file = e.target.files && e.target.files[0];
  if (!file) return;
  try {
    const payload = JSON.parse(await file.text());
    if (!Array.isArray(payload)) {
      throw new Error("详情文件必须是 JSON 数组");
    }
    state.details = payload;
    state.detailsFile = `${file.name}（本地导入）`;
    state.signals = {};
    state.domains = {};
    state.matches = {};
    state.diff = {};
    rebuildMergedRows();
    renderMetaStrip();
    applyFiltersAndRender();
    showToast(`已导入详情：${file.name}`);
  } catch (err) {
    showToast(err.message || "读取详情 JSON 失败");
  } finally {
    e.target.value = "";
  }
});

[
  el.searchInput,
  el.searchJdCheck,
  el.minSalarySelect,
  el.minSalaryCustom,
  el.starFilter,
  el.priorityFilter,
  el.diffFilter,
  el.resumeFilter,
  el.sortSelect,
  el.onlyJdCheck,
].forEach(node => {
  const evt = node.tagName === "INPUT" && (node.type === "text" || node.type === "number") ? "input" : "change";
  node.addEventListener(evt, applyFiltersAndRender);
});

el.toggleFilterPanelBtn.addEventListener("click", () => {
  state.filterPanelCollapsed = !state.filterPanelCollapsed;
  el.columnDropdown.classList.remove("open");
  closeAllMultiFilterMenus();
  syncFilterPanelCollapseUI();
});

for (const cfg of MULTI_FILTERS) {
  cfg.btn.addEventListener("click", (e) => {
    e.stopPropagation();
    el.columnDropdown.classList.remove("open");
    closeAllMultiFilterMenus(cfg.key);
    const isOpen = cfg.menu.classList.toggle("open");
    cfg.btn.setAttribute("aria-expanded", String(isOpen));
    if (isOpen && state.filterPanelCollapsed) {
      const rect = cfg.btn.getBoundingClientRect();
      cfg.menu.style.position = "fixed";
      cfg.menu.style.top = `${Math.round(rect.bottom + 6)}px`;
      cfg.menu.style.left = `${Math.max(12, Math.min(Math.round(rect.left), window.innerWidth - 270))}px`;
      cfg.menu.style.zIndex = "60";
    } else {
      clearMultiFilterFixedPosition(cfg);
    }
  });
  cfg.menu.addEventListener("click", (e) => e.stopPropagation());
  cfg.selectAllBtn.addEventListener("click", () => {
    state[cfg.selectedKey] = new Set(state[cfg.availableKey] || []);
    renderMultiFilter(cfg);
    applyFiltersAndRender();
  });
  cfg.clearBtn.addEventListener("click", () => {
    state[cfg.selectedKey].clear();
    renderMultiFilter(cfg);
    applyFiltersAndRender();
  });
}

if (el.statusSelectActiveBtn) {
  el.statusSelectActiveBtn.addEventListener("click", () => {
    const statusCfg = MULTI_FILTERS.find(c => c.key === "status");
    state.selectedStatuses = new Set(
      PROCESS_STATUS_VALUES.filter(v => v !== "不考虑" && v !== "岗位已关闭")
    );
    if (statusCfg) renderMultiFilter(statusCfg);
    applyFiltersAndRender();
  });
}

el.minSalarySelect.addEventListener("change", () => {
  if (el.minSalarySelect.value) el.minSalaryCustom.value = "";
});
el.minSalaryCustom.addEventListener("input", () => {
  if (el.minSalaryCustom.value.trim()) el.minSalarySelect.value = "";
});

el.resetFilterBtn.addEventListener("click", resetFilters);
el.exportCsvBtn.addEventListener("click", () => {
  exportFilteredCsv().catch(err => showToast(err.message || "导出 CSV 失败"));
});

el.selectStarredBtn.addEventListener("click", () => {
  for (const r of state.filteredRows) {
    if (getAnnotation(r.annKey).starred) state.selectedKeys.add(r.annKey);
  }
  renderTable();
  syncSelectionControls();
});
el.selectTodoBtn.addEventListener("click", () => {
  for (const r of state.filteredRows) {
    if (getAnnotation(r.annKey).status === "待投递") state.selectedKeys.add(r.annKey);
  }
  renderTable();
  syncSelectionControls();
});
el.clearSelectionBtn.addEventListener("click", () => {
  state.selectedKeys.clear();
  renderTable();
  syncSelectionControls();
});
el.batchPriorityBtn.addEventListener("click", openBatchPriorityModal);
el.batchPriorityModalSelect.addEventListener("change", () => {
  const val = el.batchPriorityModalSelect.value;
  el.batchPriorityModalSelect.className = `priority-select ${val && val !== "__unset__" ? priorityClassName(val) : "priority-none"} batch-status-modal-select`;
  el.batchPriorityConfirmBtn.disabled = val === "__unset__";
});
el.batchPriorityConfirmBtn.addEventListener("click", () => {
  batchUpdatePriority().catch(err => showToast(err.message || "批量设置优先级失败"));
});
el.batchPriorityCloseBtn.addEventListener("click", closeBatchPriorityModal);
el.batchPriorityCancelBtn.addEventListener("click", closeBatchPriorityModal);
el.batchPriorityModal.addEventListener("click", (e) => {
  if (e.target === el.batchPriorityModal) closeBatchPriorityModal();
});
el.batchStatusBtn.addEventListener("click", openBatchStatusModal);
el.batchStatusModalSelect.addEventListener("change", () => {
  const val = el.batchStatusModalSelect.value;
  el.batchStatusModalSelect.className = `status-select ${val ? statusClassName(val) : "status-pending"} batch-status-modal-select`;
  el.batchStatusConfirmBtn.disabled = !val;
});
el.batchStatusConfirmBtn.addEventListener("click", () => {
  batchUpdateStatus().catch(err => showToast(err.message || "批量修改处理状态失败"));
});
el.batchStatusCloseBtn.addEventListener("click", closeBatchStatusModal);
el.batchStatusCancelBtn.addEventListener("click", closeBatchStatusModal);
el.batchStatusModal.addEventListener("click", (e) => {
  if (e.target === el.batchStatusModal) closeBatchStatusModal();
});
el.generateRefreshBtn.addEventListener("click", () => {
  generateRefreshCommand().catch(err => showToast(err.message || "生成指令失败"));
});
el.copyRefreshCmdBtn.addEventListener("click", async () => {
  const cmd = el.refreshCmdText.textContent || "";
  if (!cmd) return;
  try {
    await navigator.clipboard.writeText(cmd);
    showToast("已复制终端更新指令");
  } catch {
    showToast("请手动选中上方命令框复制");
  }
});
el.closeRefreshBannerBtn.addEventListener("click", () => {
  el.refreshCmdBanner.classList.remove("open");
});

el.columnPickerBtn.addEventListener("click", (e) => {
  e.stopPropagation();
  closeAllMultiFilterMenus();
  el.columnDropdown.classList.toggle("open");
});
el.columnDropdown.addEventListener("click", (e) => e.stopPropagation());
el.columnDropdown.querySelectorAll("input[data-col]").forEach(cb => {
  cb.addEventListener("change", () => {
    const col = cb.getAttribute("data-col");
    if (cb.checked) state.extraCols.add(col);
    else state.extraCols.delete(col);
    renderTable();
    saveViewerUiState();
  });
});
document.addEventListener("click", () => {
  el.columnDropdown.classList.remove("open");
  closeAllMultiFilterMenus();
});

el.modalCloseBtn.addEventListener("click", closeModal);
el.detailModal.addEventListener("click", (e) => {
  if (e.target === el.detailModal) closeModal();
});
el.prevJobBtn.addEventListener("click", () => openModal(state.activeModalIndex - 1));
el.nextJobBtn.addEventListener("click", () => openModal(state.activeModalIndex + 1));
el.modalOutputFolderBtn.addEventListener("click", () => {
  const row = state.filteredRows[state.activeModalIndex];
  if (!row) return;
  openOutputFolderForJob(rowJobId(row));
});
el.modalTabJd.addEventListener("click", () => {
  state.activeModalTab = "jd";
  renderActiveModalTab();
});
el.modalJumpMatch.addEventListener("click", () => jumpToModalJdSection("modalMatchCard"));
el.modalJumpSignal.addEventListener("click", () => jumpToModalJdSection("modalSignalCard"));
el.modalJumpNote.addEventListener("click", () => jumpToModalJdSection("modalNoteCard"));
el.modalTabCompany.addEventListener("click", () => {
  state.activeModalTab = "company";
  renderActiveModalTab();
});
el.modalTabGreeting.addEventListener("click", () => {
  if (el.modalTabGreeting.disabled) return;
  state.activeModalTab = "greeting";
  renderActiveModalTab();
});
el.modalTabAnalysis.addEventListener("click", () => {
  if (el.modalTabAnalysis.disabled) return;
  state.activeModalTab = "analysis";
  renderActiveModalTab();
});
if (el.modalTabInterview) {
  el.modalTabInterview.addEventListener("click", () => {
    state.activeModalTab = "interview";
    renderActiveModalTab();
  });
}

el.modalStarBtn.addEventListener("click", () => {
  const row = state.filteredRows[state.activeModalIndex];
  if (!row) return;
  const ann = getAnnotation(row.annKey);
  saveAnnotationPatch(row, { starred: !ann.starred });
});

el.modalPrioritySelect.addEventListener("change", () => {
  const row = state.filteredRows[state.activeModalIndex];
  if (!row) return;
  saveAnnotationPatch(row, { priority: el.modalPrioritySelect.value });
});

el.modalStatusSelect.addEventListener("change", () => {
  const row = state.filteredRows[state.activeModalIndex];
  if (!row) return;
  saveAnnotationPatch(row, { status: el.modalStatusSelect.value });
});

el.noteCloseBtn.addEventListener("click", closeNoteModal);
el.noteCancelBtn.addEventListener("click", closeNoteModal);
el.noteModal.addEventListener("click", (e) => {
  if (e.target === el.noteModal) closeNoteModal();
});
el.noteTextarea.addEventListener("input", () => {
  el.noteCharCount.textContent = `${el.noteTextarea.value.length} / 2000`;
});
el.noteClearBtn.addEventListener("click", () => {
  el.noteTextarea.value = "";
  el.noteCharCount.textContent = "0 / 2000";
  el.noteTextarea.focus();
});
el.noteSaveBtn.addEventListener("click", saveNoteFromModal);

el.masterGreetingCloseBtn.addEventListener("click", closeMasterGreetingModal);
el.masterGreetingCancelBtn.addEventListener("click", closeMasterGreetingModal);
el.masterGreetingModal.addEventListener("click", (e) => {
  if (e.target === el.masterGreetingModal) closeMasterGreetingModal();
});
el.masterGreetingOpenDirBtn.addEventListener("click", () => {
  openMasterFolder(state.activeGreetingTemplate || "M1");
});
el.masterGreetingCopyAllBtn.addEventListener("click", copyActiveMasterGreetingAll);

el.adhocScoreBtn.addEventListener("click", openAdhocScoreModal);
el.adhocScoreCloseBtn.addEventListener("click", closeAdhocScoreModal);
el.adhocScoreModal.addEventListener("click", (e) => {
  if (e.target === el.adhocScoreModal) closeAdhocScoreModal();
});
el.adhocClearBtn.addEventListener("click", clearAdhocScoreForm);
el.adhocSubmitBtn.addEventListener("click", submitAdhocScore);
el.adhocJdTextarea.addEventListener("input", () => {
  el.adhocJdCharCount.textContent = `${el.adhocJdTextarea.value.length} 字`;
});

if (el.interviewIntroBtn) {
  el.interviewIntroBtn.addEventListener("click", () => openInterviewIntroModal());
}
if (el.interviewIntroCloseBtn) {
  el.interviewIntroCloseBtn.addEventListener("click", closeInterviewIntroModal);
}
if (el.interviewIntroCancelBtn) {
  el.interviewIntroCancelBtn.addEventListener("click", closeInterviewIntroModal);
}
if (el.interviewIntroModal) {
  el.interviewIntroModal.addEventListener("click", (e) => {
    if (e.target === el.interviewIntroModal) closeInterviewIntroModal();
  });
}
if (el.interviewIntroCopyBtn) {
  el.interviewIntroCopyBtn.addEventListener("click", copyActiveInterviewScript);
}

el.copyJobIdBtn.addEventListener("click", async () => {
  const row = state.filteredRows[state.activeModalIndex];
  if (!row) return;
  const jobId = String((row.job && row.job.job_id) || (row.detail && row.detail.job_id) || "").trim();
  if (!jobId) return;
  await copyTextWithFallback(jobId, `已复制 job_id：${jobId}`);
});

el.copyJdBtn.addEventListener("click", async () => {
  const row = state.filteredRows[state.activeModalIndex];
  if (!row || !row.hasJd) return;
  await copyTextWithFallback(String(row.detail.jd), "已复制 JD 正文");
});

document.addEventListener("keydown", (e) => {
  if (el.interviewIntroModal && el.interviewIntroModal.classList.contains("open")) {
    if (e.key === "Escape") {
      e.preventDefault();
      if (state.editingCustomIntroKey) cancelCustomIntroEdit();
      else closeInterviewIntroModal();
    }
    return;
  }
  if (el.masterGreetingModal.classList.contains("open")) {
    if (e.key === "Escape") {
      e.preventDefault();
      if (state.editingCustomGreetingTpl) cancelCustomGreetingEdit();
      else closeMasterGreetingModal();
    }
    return;
  }
  if (el.adhocScoreModal.classList.contains("open")) {
    if (e.key === "Escape") {
      e.preventDefault();
      closeAdhocScoreModal();
    } else if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      submitAdhocScore();
    }
    return;
  }
  if (el.batchPriorityModal.classList.contains("open")) {
    if (e.key === "Escape") {
      e.preventDefault();
      closeBatchPriorityModal();
    }
    return;
  }
  if (el.batchStatusModal.classList.contains("open")) {
    if (e.key === "Escape") {
      e.preventDefault();
      closeBatchStatusModal();
    }
    return;
  }
  if (el.noteModal.classList.contains("open")) {
    if (e.key === "Escape") {
      e.preventDefault();
      closeNoteModal();
    } else if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      saveNoteFromModal();
    }
    return;
  }
  if (el.detailModal.classList.contains("open")) {
    if (e.key === "Escape") {
      if (state.editingCustomIntroKey) cancelCustomIntroEdit();
      else closeModal();
      return;
    }
    const tag = (e.target && e.target.tagName) ? e.target.tagName.toUpperCase() : "";
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    if (e.key === "ArrowLeft" && state.activeModalIndex > 0) openModal(state.activeModalIndex - 1);
    else if (e.key === "ArrowRight" && state.activeModalIndex < state.filteredRows.length - 1) openModal(state.activeModalIndex + 1);
    return;
  }
  if (e.key === "Escape") {
    el.columnDropdown.classList.remove("open");
    closeAllMultiFilterMenus();
  }
});

window.addEventListener("beforeunload", (e) => {
  saveViewerUiState();
  const hasPool = state.mode === "pool" && state.poolConfirmedFiles.size > 0;
  const hasSelection = state.selectedKeys.size > 0;
  const hasEditing = el.noteModal.classList.contains("open") || Boolean(state.editingCustomGreetingTpl);
  if (hasPool || hasSelection || hasAnyActiveFilter() || hasEditing) {
    e.preventDefault();
    e.returnValue = "";
  }
});

preloadMasterGreetings().catch(() => {});

bootstrapFromServer().catch(err => {
  el.resultDirText.textContent = "加载失败";
  showToast(err.message || "无法连接本地服务");
});
