import {
  LOCAL_ANN_STORAGE_KEY,
  PROCESS_STATUS_VALUES,
  VIEWER_UI_STATE_STORAGE_KEY,
  normalizeAnnotation,
} from "./constants.js";

export const state = {
  catalog: null,
  mode: "single",
  jobsFile: "",
  jobsFiles: [],
  poolEditing: false,
  poolConfirmedFiles: new Set(),
  poolDraftFiles: new Set(),
  detailsFile: "",
  compareFile: "",
  meta: {},
  jobs: [],
  details: [],
  signals: {},
  domains: {},
  matches: {},
  annotations: {},
  diff: {},
  missingJobs: [],
  selectedKeys: new Set(),
  selectedDistricts: new Set(),
  availableDistricts: [],
  selectedScales: new Set(),
  availableScales: [],
  selectedDomains: new Set(),
  availableDomains: [],
  domainCounts: new Map(),
  selectedExps: new Set(),
  availableExps: [],
  selectedDegrees: new Set(),
  availableDegrees: [],
  selectedActives: new Set(),
  availableActives: [],
  selectedSignals: new Set(),
  availableSignals: ["优", "良", "中", "差"],
  selectedMatchTemplates: new Set(),
  availableMatchTemplates: ["M1", "M2", "M3", "NONE"],
  selectedMatchTiers: new Set(),
  availableMatchTiers: ["DIRECT_SEND", "PATCH_REUSE", "FULL_TAILOR", "SKIP"],
  selectedStatuses: new Set(),
  availableStatuses: [...PROCESS_STATUS_VALUES],
  detailMapById: new Map(),
  detailMapByLink: new Map(),
  mergedRows: [],
  filteredRows: [],
  activeModalIndex: -1,
  editingNoteKey: "",
  editingNoteRow: null,
  extraCols: new Set(),
  importedMode: false,
  filterPanelCollapsed: false,
  outputFolders: { exists: false, by_job_id: {}, by_prefix8: {}, total_folders: 0 },
  artifactsCache: new Map(),
  activeModalTab: "jd",
  activeGreetingTemplate: "M1",
  activeGreetingRow: null,
  masterGreetingsData: null,
  masterGreetingsLoaded: false,
  editingCustomGreetingTpl: "",
  interviewMasters: null,
  activeInterviewPersona: "A",
  activeInterviewDuration: "2min",
  activeInterviewView: "script",
  editingCustomIntroKey: "",
  adhocHistory: [],
  adhocActiveResult: null,
  adhocScoring: false,
  serverBootId: "",
  restoringUiState: false,
};

export const el = {
  filterPanel: document.getElementById("filterPanel"),
  filterGrid: document.getElementById("filterGrid"),
  toggleFilterPanelBtn: document.getElementById("toggleFilterPanelBtn"),
  resultDirText: document.getElementById("resultDirText"),
  adhocScoreBtn: document.getElementById("adhocScoreBtn"),
  refreshBtn: document.getElementById("refreshBtn"),
  modeSingleBtn: document.getElementById("modeSingleBtn"),
  modePoolBtn: document.getElementById("modePoolBtn"),
  singleControls: document.getElementById("singleControls"),
  poolPickerPanel: document.getElementById("poolPickerPanel"),
  poolEditBtn: document.getElementById("poolEditBtn"),
  poolEditActions: document.getElementById("poolEditActions"),
  poolSelectAllBtn: document.getElementById("poolSelectAllBtn"),
  poolClearBtn: document.getElementById("poolClearBtn"),
  poolCancelBtn: document.getElementById("poolCancelBtn"),
  poolApplyBtn: document.getElementById("poolApplyBtn"),
  poolFileList: document.getElementById("poolFileList"),
  jobsFileSelect: document.getElementById("jobsFileSelect"),
  detailsFileSelect: document.getElementById("detailsFileSelect"),
  compareFileSelect: document.getElementById("compareFileSelect"),
  importJobsInput: document.getElementById("importJobsInput"),
  importDetailsInput: document.getElementById("importDetailsInput"),
  metaStrip: document.getElementById("metaStrip"),
  searchInput: document.getElementById("searchInput"),
  searchJdPill: document.getElementById("searchJdPill"),
  searchJdCheck: document.getElementById("searchJdCheck"),
  districtFilterBox: document.getElementById("districtFilterBox"),
  districtFilterBtn: document.getElementById("districtFilterBtn"),
  districtFilterMenu: document.getElementById("districtFilterMenu"),
  districtSelectAllBtn: document.getElementById("districtSelectAllBtn"),
  districtClearBtn: document.getElementById("districtClearBtn"),
  districtFilterList: document.getElementById("districtFilterList"),
  minSalarySelect: document.getElementById("minSalarySelect"),
  minSalaryCustom: document.getElementById("minSalaryCustom"),
  scaleFilterBox: document.getElementById("scaleFilterBox"),
  scaleFilterBtn: document.getElementById("scaleFilterBtn"),
  scaleFilterMenu: document.getElementById("scaleFilterMenu"),
  scaleSelectAllBtn: document.getElementById("scaleSelectAllBtn"),
  scaleClearBtn: document.getElementById("scaleClearBtn"),
  scaleFilterList: document.getElementById("scaleFilterList"),
  domainFilterBox: document.getElementById("domainFilterBox"),
  domainFilterBtn: document.getElementById("domainFilterBtn"),
  domainFilterMenu: document.getElementById("domainFilterMenu"),
  domainSelectAllBtn: document.getElementById("domainSelectAllBtn"),
  domainClearBtn: document.getElementById("domainClearBtn"),
  domainFilterList: document.getElementById("domainFilterList"),
  expFilterBox: document.getElementById("expFilterBox"),
  expFilterBtn: document.getElementById("expFilterBtn"),
  expFilterMenu: document.getElementById("expFilterMenu"),
  expSelectAllBtn: document.getElementById("expSelectAllBtn"),
  expClearBtn: document.getElementById("expClearBtn"),
  expFilterList: document.getElementById("expFilterList"),
  degreeFilterBox: document.getElementById("degreeFilterBox"),
  degreeFilterBtn: document.getElementById("degreeFilterBtn"),
  degreeFilterMenu: document.getElementById("degreeFilterMenu"),
  degreeSelectAllBtn: document.getElementById("degreeSelectAllBtn"),
  degreeClearBtn: document.getElementById("degreeClearBtn"),
  degreeFilterList: document.getElementById("degreeFilterList"),
  activeFilterBox: document.getElementById("activeFilter"),
  activeFilterBtn: document.getElementById("activeFilterBtn"),
  activeFilterMenu: document.getElementById("activeFilterMenu"),
  activeSelectAllBtn: document.getElementById("activeSelectAllBtn"),
  activeClearBtn: document.getElementById("activeClearBtn"),
  activeFilterList: document.getElementById("activeFilterList"),
  signalFilterBox: document.getElementById("signalFilter"),
  signalFilterBtn: document.getElementById("signalFilterBtn"),
  signalFilterMenu: document.getElementById("signalFilterMenu"),
  signalSelectAllBtn: document.getElementById("signalSelectAllBtn"),
  signalClearBtn: document.getElementById("signalClearBtn"),
  signalFilterList: document.getElementById("signalFilterList"),
  matchTemplateFilterBox: document.getElementById("matchTemplateFilterBox"),
  matchTemplateFilterBtn: document.getElementById("matchTemplateFilterBtn"),
  matchTemplateFilterMenu: document.getElementById("matchTemplateFilterMenu"),
  matchTemplateSelectAllBtn: document.getElementById("matchTemplateSelectAllBtn"),
  matchTemplateClearBtn: document.getElementById("matchTemplateClearBtn"),
  matchTemplateFilterList: document.getElementById("matchTemplateFilterList"),
  matchTierFilterBox: document.getElementById("matchTierFilterBox"),
  matchTierFilterBtn: document.getElementById("matchTierFilterBtn"),
  matchTierFilterMenu: document.getElementById("matchTierFilterMenu"),
  matchTierSelectAllBtn: document.getElementById("matchTierSelectAllBtn"),
  matchTierClearBtn: document.getElementById("matchTierClearBtn"),
  matchTierFilterList: document.getElementById("matchTierFilterList"),
  starFilter: document.getElementById("starFilter"),
  priorityFilter: document.getElementById("priorityFilter"),
  statusFilterBox: document.getElementById("statusFilter"),
  statusFilterBtn: document.getElementById("statusFilterBtn"),
  statusFilterMenu: document.getElementById("statusFilterMenu"),
  statusSelectActiveBtn: document.getElementById("statusSelectActiveBtn"),
  statusSelectAllBtn: document.getElementById("statusSelectAllBtn"),
  statusClearBtn: document.getElementById("statusClearBtn"),
  statusFilterList: document.getElementById("statusFilterList"),
  diffFilter: document.getElementById("diffFilter"),
  resumeFilter: document.getElementById("resumeFilter"),
  sortSelect: document.getElementById("sortSelect"),
  onlyJdPill: document.getElementById("onlyJdPill"),
  onlyJdCheck: document.getElementById("onlyJdCheck"),
  resetFilterBtn: document.getElementById("resetFilterBtn"),
  statsBadges: document.getElementById("statsBadges"),
  exportCsvBtn: document.getElementById("exportCsvBtn"),
  selectStarredBtn: document.getElementById("selectStarredBtn"),
  selectTodoBtn: document.getElementById("selectTodoBtn"),
  clearSelectionBtn: document.getElementById("clearSelectionBtn"),
  selectedCountText: document.getElementById("selectedCountText"),
  batchPriorityBtn: document.getElementById("batchPriorityBtn"),
  batchStatusBtn: document.getElementById("batchStatusBtn"),
  generateRefreshBtn: document.getElementById("generateRefreshBtn"),
  refreshCmdBanner: document.getElementById("refreshCmdBanner"),
  refreshCmdText: document.getElementById("refreshCmdText"),
  copyRefreshCmdBtn: document.getElementById("copyRefreshCmdBtn"),
  closeRefreshBannerBtn: document.getElementById("closeRefreshBannerBtn"),
  missingJobsBanner: document.getElementById("missingJobsBanner"),
  columnPickerBtn: document.getElementById("columnPickerBtn"),
  columnDropdown: document.getElementById("columnDropdown"),
  tableContainer: document.getElementById("tableContainer"),
  detailModal: document.getElementById("detailModal"),
  modalTitle: document.getElementById("modalTitle"),
  modalDomainTags: document.getElementById("modalDomainTags"),
  modalCompanyRow: document.getElementById("modalCompanyRow"),
  modalSalaryLine: document.getElementById("modalSalaryLine"),
  modalMetaChips: document.getElementById("modalMetaChips"),
  modalCloseBtn: document.getElementById("modalCloseBtn"),
  prevJobBtn: document.getElementById("prevJobBtn"),
  nextJobBtn: document.getElementById("nextJobBtn"),
  modalIndexText: document.getElementById("modalIndexText"),
  modalOutputFolderBtn: document.getElementById("modalOutputFolderBtn"),
  modalStarBtn: document.getElementById("modalStarBtn"),
  modalPrioritySelect: document.getElementById("modalPrioritySelect"),
  modalStatusSelect: document.getElementById("modalStatusSelect"),
  copyJobIdBtn: document.getElementById("copyJobIdBtn"),
  copyJdBtn: document.getElementById("copyJdBtn"),
  openBossLink: document.getElementById("openBossLink"),
  modalTabs: document.getElementById("modalTabs"),
  modalTabJd: document.getElementById("modalTabJd"),
  modalJumpMatch: document.getElementById("modalJumpMatch"),
  modalJumpSignal: document.getElementById("modalJumpSignal"),
  modalJumpNote: document.getElementById("modalJumpNote"),
  modalTabCompany: document.getElementById("modalTabCompany"),
  modalTabGreeting: document.getElementById("modalTabGreeting"),
  modalTabAnalysis: document.getElementById("modalTabAnalysis"),
  modalTabInterview: document.getElementById("modalTabInterview"),
  modalBody: document.getElementById("modalBody"),
  noteModal: document.getElementById("noteModal"),
  noteModalSubtitle: document.getElementById("noteModalSubtitle"),
  noteCloseBtn: document.getElementById("noteCloseBtn"),
  noteTextarea: document.getElementById("noteTextarea"),
  noteCharCount: document.getElementById("noteCharCount"),
  noteClearBtn: document.getElementById("noteClearBtn"),
  noteCancelBtn: document.getElementById("noteCancelBtn"),
  noteSaveBtn: document.getElementById("noteSaveBtn"),
  batchStatusModal: document.getElementById("batchStatusModal"),
  batchStatusCloseBtn: document.getElementById("batchStatusCloseBtn"),
  batchStatusCountText: document.getElementById("batchStatusCountText"),
  batchStatusModalSelect: document.getElementById("batchStatusModalSelect"),
  batchStatusCancelBtn: document.getElementById("batchStatusCancelBtn"),
  batchStatusConfirmBtn: document.getElementById("batchStatusConfirmBtn"),
  batchPriorityModal: document.getElementById("batchPriorityModal"),
  batchPriorityCloseBtn: document.getElementById("batchPriorityCloseBtn"),
  batchPriorityCountText: document.getElementById("batchPriorityCountText"),
  batchPriorityModalSelect: document.getElementById("batchPriorityModalSelect"),
  batchPriorityCancelBtn: document.getElementById("batchPriorityCancelBtn"),
  batchPriorityConfirmBtn: document.getElementById("batchPriorityConfirmBtn"),
  masterGreetingModal: document.getElementById("masterGreetingModal"),
  masterGreetingModalTitle: document.getElementById("masterGreetingModalTitle"),
  masterGreetingModalSubtitle: document.getElementById("masterGreetingModalSubtitle"),
  masterGreetingOpenDirBtn: document.getElementById("masterGreetingOpenDirBtn"),
  masterGreetingCloseBtn: document.getElementById("masterGreetingCloseBtn"),
  masterGreetingTabs: document.getElementById("masterGreetingTabs"),
  masterGreetingStaleBanner: document.getElementById("masterGreetingStaleBanner"),
  masterGreetingBody: document.getElementById("masterGreetingBody"),
  masterGreetingMeta: document.getElementById("masterGreetingMeta"),
  masterGreetingCopyAllBtn: document.getElementById("masterGreetingCopyAllBtn"),
  masterGreetingCancelBtn: document.getElementById("masterGreetingCancelBtn"),
  adhocScoreModal: document.getElementById("adhocScoreModal"),
  adhocScoreCloseBtn: document.getElementById("adhocScoreCloseBtn"),
  adhocTitleInput: document.getElementById("adhocTitleInput"),
  adhocCompanyInput: document.getElementById("adhocCompanyInput"),
  adhocIndustryInput: document.getElementById("adhocIndustryInput"),
  adhocJdTextarea: document.getElementById("adhocJdTextarea"),
  adhocJdCharCount: document.getElementById("adhocJdCharCount"),
  adhocHistoryBar: document.getElementById("adhocHistoryBar"),
  adhocClearBtn: document.getElementById("adhocClearBtn"),
  adhocSubmitBtn: document.getElementById("adhocSubmitBtn"),
  adhocResultSection: document.getElementById("adhocResultSection"),
  adhocResultHeader: document.getElementById("adhocResultHeader"),
  adhocMatchCardMount: document.getElementById("adhocMatchCardMount"),
  interviewIntroBtn: document.getElementById("interviewIntroBtn"),
  interviewIntroModal: document.getElementById("interviewIntroModal"),
  interviewIntroModalSubtitle: document.getElementById("interviewIntroModalSubtitle"),
  interviewIntroCloseBtn: document.getElementById("interviewIntroCloseBtn"),
  interviewIntroCancelBtn: document.getElementById("interviewIntroCancelBtn"),
  interviewIntroCopyBtn: document.getElementById("interviewIntroCopyBtn"),
  interviewIntroTabs: document.getElementById("interviewIntroTabs"),
  interviewIntroStaleBanner: document.getElementById("interviewIntroStaleBanner"),
  interviewIntroBody: document.getElementById("interviewIntroBody"),
  interviewIntroMeta: document.getElementById("interviewIntroMeta"),
  toast: document.getElementById("toast"),
};

export function showToast(text) {
  el.toast.textContent = text;
  el.toast.classList.add("show");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.toast.classList.remove("show"), 2200);
}

export function rowJobId(row) {
  if (!row) return "";
  const j = row.job || {};
  const d = row.detail || {};
  return String(j.job_id || d.job_id || "").trim();
}

export function getOutputInfo(jobId) {
  const id = String(jobId || "").trim();
  if (!id || !state.outputFolders) return null;
  const byId = state.outputFolders.by_job_id || {};
  if (byId[id]) return byId[id];
  const byPrefix = state.outputFolders.by_prefix8 || {};
  if (id.length >= 6) {
    return byPrefix[id.slice(0, 8).toLowerCase()] || null;
  }
  return null;
}

export function getAnnotation(key) {
  return normalizeAnnotation(state.annotations && state.annotations[key]);
}

export function loadLocalAnnotations() {
  try {
    const raw = window.localStorage.getItem(LOCAL_ANN_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return {};
  }
}

export function saveLocalAnnotations(items) {
  try {
    window.localStorage.setItem(LOCAL_ANN_STORAGE_KEY, JSON.stringify(items || {}));
  } catch {
    // 忽略浏览器隐私模式配额限制
  }
}

export const MULTI_FILTER_STATE_KEYS = [
  "selectedDistricts",
  "selectedScales",
  "selectedDomains",
  "selectedExps",
  "selectedDegrees",
  "selectedActives",
  "selectedSignals",
  "selectedMatchTemplates",
  "selectedMatchTiers",
  "selectedStatuses",
];

export function clearViewerUiState() {
  try {
    window.localStorage.removeItem(VIEWER_UI_STATE_STORAGE_KEY);
  } catch {
    // 忽略浏览器隐私模式存储限制
  }
}

export function saveViewerUiState() {
  if (state.importedMode || state.restoringUiState || !state.serverBootId) return;
  const multiFilters = {};
  for (const key of MULTI_FILTER_STATE_KEYS) {
    multiFilters[key] = state[key] instanceof Set ? Array.from(state[key]) : [];
  }
  const snapshot = {
    boot_id: state.serverBootId,
    mode: state.mode === "pool" ? "pool" : "single",
    jobsFile: state.jobsFile || "",
    detailsFile: state.detailsFile || "",
    compareFile: state.compareFile || "",
    poolConfirmedFiles: Array.from(state.poolConfirmedFiles),
    search: el.searchInput ? el.searchInput.value : "",
    searchJd: Boolean(el.searchJdCheck && el.searchJdCheck.checked),
    minSalarySelect: el.minSalarySelect ? el.minSalarySelect.value : "",
    minSalaryCustom: el.minSalaryCustom ? el.minSalaryCustom.value : "",
    starFilter: el.starFilter ? el.starFilter.value : "",
    priorityFilter: el.priorityFilter ? el.priorityFilter.value : "",
    diffFilter: el.diffFilter ? el.diffFilter.value : "",
    resumeFilter: el.resumeFilter ? el.resumeFilter.value : "",
    sortSelect: el.sortSelect ? el.sortSelect.value : "default",
    onlyJd: Boolean(el.onlyJdCheck && el.onlyJdCheck.checked),
    filterPanelCollapsed: Boolean(state.filterPanelCollapsed),
    extraCols: Array.from(state.extraCols),
    selectedKeys: Array.from(state.selectedKeys),
    multiFilters,
  };
  try {
    window.localStorage.setItem(VIEWER_UI_STATE_STORAGE_KEY, JSON.stringify(snapshot));
  } catch {
    // 忽略浏览器隐私模式配额限制
  }
}

export function loadViewerUiState(expectedBootId) {
  if (!expectedBootId) {
    clearViewerUiState();
    return null;
  }
  try {
    const raw = window.localStorage.getItem(VIEWER_UI_STATE_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || parsed.boot_id !== expectedBootId) {
      clearViewerUiState();
      return null;
    }
    return parsed;
  } catch {
    clearViewerUiState();
    return null;
  }
}

export async function copyTextWithFallback(text, successMessage) {
  try {
    await navigator.clipboard.writeText(text);
    showToast(successMessage);
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    document.body.removeChild(ta);
    showToast(successMessage);
  }
}

export function createDomainTagElement(item) {
  const span = document.createElement("span");
  const tier = item && item.tier ? item.tier : "raw";
  const cls = tier === "vertical"
    ? "domain-tag-vertical"
    : (tier === "ai_form" ? "domain-tag-ai" : "domain-tag-raw");
  span.className = `domain-tag ${cls}`;
  span.textContent = (item && item.name) || "";
  const ev = item && Array.isArray(item.evidence) ? item.evidence.filter(Boolean) : [];
  if (ev.length) {
    const scorePart = typeof item.score === "number" ? `（评分 ${item.score}）` : "";
    span.title = `命中依据：${ev.join(" · ")}${scorePart}`;
  }
  return span;
}

export const hooks = {
  applyFiltersAndRender: null,
  renderMetaStrip: null,
  refreshDynamicFilters: null,
  populateCatalogSelectors: null,
  setViewMode: null,
  clearLoadedDatasetForPool: null,
  syncSelectionControls: null,
  resetFilters: null,
  openModal: null,
  openNoteModal: null,
  syncModalAnnotationControls: null,
  closeBatchStatusModal: null,
  closeBatchPriorityModal: null,
  openMasterGreetingModal: null,
  refreshModalMatchCard: null,
  renderPoolPicker: null,
  renderTable: null,
  syncFilterPanelCollapseUI: null,
};
