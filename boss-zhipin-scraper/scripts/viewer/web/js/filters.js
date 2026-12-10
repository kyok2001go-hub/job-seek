import { rebuildMergedRows } from "./api.js";
import {
  DOMAIN_UNCLASSIFIED_LABEL,
  MATCH_TEMPLATE_LABELS,
  MATCH_TIER_LABELS,
  NONE_DETAIL_SENTINEL,
  activeRank,
} from "./constants.js";
import { el, getAnnotation, getOutputInfo, rowJobId, state } from "./state.js";
import { renderMissingBanner, renderStats, renderTable } from "./table.js";

export const MULTI_FILTERS = [
  {
    key: "district",
    label: "区域",
    emptyText: "暂无可选区域",
    selectedKey: "selectedDistricts",
    availableKey: "availableDistricts",
    box: el.districtFilterBox,
    btn: el.districtFilterBtn,
    menu: el.districtFilterMenu,
    selectAllBtn: el.districtSelectAllBtn,
    clearBtn: el.districtClearBtn,
    list: el.districtFilterList,
  },
  {
    key: "scale",
    label: "规模",
    emptyText: "暂无可选规模",
    selectedKey: "selectedScales",
    availableKey: "availableScales",
    box: el.scaleFilterBox,
    btn: el.scaleFilterBtn,
    menu: el.scaleFilterMenu,
    selectAllBtn: el.scaleSelectAllBtn,
    clearBtn: el.scaleClearBtn,
    list: el.scaleFilterList,
  },
  {
    key: "domain",
    label: "业务领域",
    emptyText: "暂无识别领域",
    selectedKey: "selectedDomains",
    availableKey: "availableDomains",
    box: el.domainFilterBox,
    btn: el.domainFilterBtn,
    menu: el.domainFilterMenu,
    selectAllBtn: el.domainSelectAllBtn,
    clearBtn: el.domainClearBtn,
    list: el.domainFilterList,
    optionLabel: (val) => {
      const cnt = state.domainCounts.get(val);
      return cnt !== undefined ? `${val} (${cnt})` : val;
    },
  },
  {
    key: "exp",
    label: "年限",
    emptyText: "暂无可选年限",
    selectedKey: "selectedExps",
    availableKey: "availableExps",
    box: el.expFilterBox,
    btn: el.expFilterBtn,
    menu: el.expFilterMenu,
    selectAllBtn: el.expSelectAllBtn,
    clearBtn: el.expClearBtn,
    list: el.expFilterList,
  },
  {
    key: "degree",
    label: "学历",
    emptyText: "暂无可选学历",
    selectedKey: "selectedDegrees",
    availableKey: "availableDegrees",
    box: el.degreeFilterBox,
    btn: el.degreeFilterBtn,
    menu: el.degreeFilterMenu,
    selectAllBtn: el.degreeSelectAllBtn,
    clearBtn: el.degreeClearBtn,
    list: el.degreeFilterList,
  },
  {
    key: "active",
    label: "活跃度",
    emptyText: "暂无可选活跃度",
    selectedKey: "selectedActives",
    availableKey: "availableActives",
    box: el.activeFilterBox,
    btn: el.activeFilterBtn,
    menu: el.activeFilterMenu,
    selectAllBtn: el.activeSelectAllBtn,
    clearBtn: el.activeClearBtn,
    list: el.activeFilterList,
  },
  {
    key: "signal",
    label: "有效性",
    emptyText: "暂无可选评级",
    selectedKey: "selectedSignals",
    availableKey: "availableSignals",
    box: el.signalFilterBox,
    btn: el.signalFilterBtn,
    menu: el.signalFilterMenu,
    selectAllBtn: el.signalSelectAllBtn,
    clearBtn: el.signalClearBtn,
    list: el.signalFilterList,
    optionLabel: (val) => `${val} 级`,
  },
  {
    key: "matchTemplate",
    label: "推荐母版",
    emptyText: "暂无推荐母版",
    selectedKey: "selectedMatchTemplates",
    availableKey: "availableMatchTemplates",
    box: el.matchTemplateFilterBox,
    btn: el.matchTemplateFilterBtn,
    menu: el.matchTemplateFilterMenu,
    selectAllBtn: el.matchTemplateSelectAllBtn,
    clearBtn: el.matchTemplateClearBtn,
    list: el.matchTemplateFilterList,
    optionLabel: (val) => MATCH_TEMPLATE_LABELS[val] || val,
  },
  {
    key: "matchTier",
    label: "投递档位",
    emptyText: "暂无投递档位",
    selectedKey: "selectedMatchTiers",
    availableKey: "availableMatchTiers",
    box: el.matchTierFilterBox,
    btn: el.matchTierFilterBtn,
    menu: el.matchTierFilterMenu,
    selectAllBtn: el.matchTierSelectAllBtn,
    clearBtn: el.matchTierClearBtn,
    list: el.matchTierFilterList,
    optionLabel: (val) => MATCH_TIER_LABELS[val] || val,
  },
];

export function syncMultiFilterButton(cfg) {
  const selected = Array.from(state[cfg.selectedKey]);
  if (selected.length === 0) {
    cfg.btn.textContent = `${cfg.label}：全部 ▾`;
    cfg.btn.title = `点击选择${cfg.label}（支持多选）`;
  } else if (cfg.key === "signal") {
    cfg.btn.textContent = `${cfg.label}：${selected.join("/")} ▾`;
    cfg.btn.title = `已选${cfg.label}：${selected.map(v => `${v} 级`).join("、")}`;
  } else {
    const labelFor = (v) => (cfg.optionLabel ? cfg.optionLabel(v) : v);
    const firstLabel = labelFor(selected[0]);
    if (selected.length === 1) {
      cfg.btn.textContent = `${cfg.label}：${firstLabel} ▾`;
      cfg.btn.title = `已选${cfg.label}：${firstLabel}`;
    } else {
      cfg.btn.textContent = `${cfg.label}：${firstLabel} 等${selected.length}项 ▾`;
      cfg.btn.title = `已选${cfg.label}：${selected.map(labelFor).join("、")}`;
    }
  }
  cfg.btn.classList.toggle("filter-active", selected.length > 0);
}

export function renderMultiFilter(cfg) {
  cfg.list.textContent = "";
  const values = state[cfg.availableKey] || [];
  if (!values.length) {
    const empty = document.createElement("div");
    empty.className = "sub-text";
    empty.style.margin = "4px 2px";
    empty.textContent = cfg.emptyText;
    cfg.list.appendChild(empty);
    syncMultiFilterButton(cfg);
    return;
  }
  const selectedSet = state[cfg.selectedKey];
  for (const val of values) {
    const label = document.createElement("label");
    label.className = "multi-filter-option";
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.value = val;
    cb.checked = selectedSet.has(val);
    cb.addEventListener("change", () => {
      if (cb.checked) selectedSet.add(val);
      else selectedSet.delete(val);
      syncMultiFilterButton(cfg);
      applyFiltersAndRender();
    });
    const text = document.createElement("span");
    text.textContent = cfg.optionLabel ? cfg.optionLabel(val) : val;
    label.append(cb, text);
    cfg.list.appendChild(label);
  }
  syncMultiFilterButton(cfg);
}

export function clearMultiFilterFixedPosition(cfg) {
  cfg.menu.style.position = "";
  cfg.menu.style.top = "";
  cfg.menu.style.left = "";
  cfg.menu.style.zIndex = "";
}

export function closeAllMultiFilterMenus(exceptKey = null) {
  for (const cfg of MULTI_FILTERS) {
    if (exceptKey && cfg.key === exceptKey) continue;
    cfg.menu.classList.remove("open");
    cfg.btn.setAttribute("aria-expanded", "false");
    clearMultiFilterFixedPosition(cfg);
  }
}

export function sortScaleValues(values) {
  const rank = (val) => {
    const m = String(val).match(/\d+/);
    return m ? parseInt(m[0], 10) : Number.MAX_SAFE_INTEGER;
  };
  return Array.from(values).sort((a, b) => (rank(a) - rank(b)) || a.localeCompare(b, "zh-CN"));
}

export function sortExpValues(values) {
  const EXP_ORDER = new Map([
    ["经验不限", 0],
    ["在校/应届", 1],
    ["应届生", 1],
    ["1年以内", 2],
    ["1-3年", 3],
    ["3-5年", 4],
    ["5-10年", 5],
    ["10年以上", 6],
  ]);
  const rank = (val) => {
    if (EXP_ORDER.has(val)) return EXP_ORDER.get(val);
    const m = String(val).match(/\d+/);
    return m ? (10 + parseInt(m[0], 10)) : 999;
  };
  return Array.from(values).sort((a, b) => (rank(a) - rank(b)) || a.localeCompare(b, "zh-CN"));
}

export function sortDegreeValues(values) {
  const DEG_ORDER = new Map([
    ["学历不限", 0],
    ["不限", 0],
    ["初中及以下", 1],
    ["中专/中技", 2],
    ["高中", 3],
    ["大专", 4],
    ["本科", 5],
    ["硕士", 6],
    ["博士", 7],
  ]);
  const rank = (val) => (DEG_ORDER.has(val) ? DEG_ORDER.get(val) : 999);
  return Array.from(values).sort((a, b) => (rank(a) - rank(b)) || a.localeCompare(b, "zh-CN"));
}

export function sortActiveValues(values) {
  const rank = (val) => (val === "未标注" ? -1 : activeRank(val));
  return Array.from(values).sort((a, b) => (rank(b) - rank(a)) || a.localeCompare(b, "zh-CN"));
}

export function refreshDynamicFilters() {
  const districts = new Set();
  const scales = new Set();
  const exps = new Set();
  const degrees = new Set();
  const actives = new Set();
  const domainCounts = new Map();
  let unclassifiedCount = 0;
  for (const r of state.mergedRows) {
    if (r.district) districts.add(r.district);
    const scale = String(r.job.company_scale || "").trim();
    if (scale) scales.add(scale);
    if (r.exp) exps.add(r.exp);
    if (r.degree) degrees.add(r.degree);
    actives.add(r.resolvedActive || "未标注");
    const tags = Array.isArray(r.domainTags) ? r.domainTags : [];
    if (tags.length === 0) {
      unclassifiedCount += 1;
    } else {
      for (const tag of tags) {
        domainCounts.set(tag, (domainCounts.get(tag) || 0) + 1);
      }
    }
  }
  const sortedDomains = Array.from(domainCounts.keys()).sort(
    (a, b) => (domainCounts.get(b) - domainCounts.get(a)) || a.localeCompare(b, "zh-CN")
  );
  if (unclassifiedCount > 0) {
    sortedDomains.push(DOMAIN_UNCLASSIFIED_LABEL);
    domainCounts.set(DOMAIN_UNCLASSIFIED_LABEL, unclassifiedCount);
  }
  state.availableDistricts = Array.from(districts);
  state.availableScales = sortScaleValues(scales);
  state.availableDomains = sortedDomains;
  state.domainCounts = domainCounts;
  state.availableExps = sortExpValues(exps);
  state.availableDegrees = sortDegreeValues(degrees);
  state.availableActives = sortActiveValues(actives);
  state.availableSignals = ["A", "B", "C", "D"];
  state.availableMatchTemplates = ["M1", "M2", "M3", "NONE"];
  state.availableMatchTiers = ["DIRECT_SEND", "PATCH_REUSE", "FULL_TAILOR", "SKIP"];

  for (const cfg of MULTI_FILTERS) {
    const valid = new Set(state[cfg.availableKey]);
    const selected = state[cfg.selectedKey];
    for (const sel of Array.from(selected)) {
      if (!valid.has(sel)) selected.delete(sel);
    }
    renderMultiFilter(cfg);
  }
}

export function renderMetaStrip() {
  el.metaStrip.textContent = "";
  if (state.mode === "pool" && state.poolConfirmedFiles.size === 0) {
    const span = document.createElement("span");
    span.className = "meta-item";
    const strong = document.createElement("strong");
    strong.textContent = "当前模式：";
    span.appendChild(strong);
    span.appendChild(document.createTextNode("多批次合并池（未合并，请点击上方「选择批次」勾选并确认）"));
    el.metaStrip.appendChild(span);
    return;
  }
  const items = [];
  const meta = state.meta || {};
  if (state.mode === "pool") {
    items.push(["当前模式", `多批次合并池（已合并 ${state.jobsFiles.length} 份文件 → 去重 ${state.jobs.length} 条）`]);
  }
  if (meta.keyword || meta.city) {
    items.push(["搜索目标", `${meta.keyword || "-"} @ ${meta.city || "-"}`]);
  }
  if (Array.isArray(meta.filter_desc) && meta.filter_desc.length) {
    items.push(["抓取筛选", meta.filter_desc.join(" | ")]);
  }
  if (meta.company_filter) {
    items.push(["公司过滤", meta.company_filter]);
  }
  if (meta.scraped_at) {
    items.push(["最近抓取", String(meta.scraped_at).replace("T", " ").slice(0, 19)]);
  }
  items.push(["详情来源", state.detailsFile || "未关联详情文件"]);
  if (state.mode === "single") {
    items.push(["对比基准", state.compareFile || "未对比"]);
  }

  for (const [k, v] of items) {
    const span = document.createElement("span");
    span.className = "meta-item";
    const strong = document.createElement("strong");
    strong.textContent = `${k}：`;
    span.appendChild(strong);
    span.appendChild(document.createTextNode(v));
    el.metaStrip.appendChild(span);
  }
}

export function syncFilterHighlights() {
  const searchActive = el.searchInput.value.trim() !== "";
  const searchJdActive = el.searchJdCheck.checked;
  const districtActive = state.selectedDistricts.size > 0;
  const minSalarySelectActive = el.minSalarySelect.value !== "";
  const minSalaryCustomActive = el.minSalaryCustom.value.trim() !== "";
  const scaleActive = state.selectedScales.size > 0;
  const expActive = state.selectedExps.size > 0;
  const degreeActive = state.selectedDegrees.size > 0;
  const activeFilterActive = state.selectedActives.size > 0;
  const signalActive = state.selectedSignals.size > 0;
  const matchTemplateActive = state.selectedMatchTemplates.size > 0;
  const matchTierActive = state.selectedMatchTiers.size > 0;
  const starActive = el.starFilter.value !== "";
  const priorityActive = el.priorityFilter.value !== "";
  const statusActive = el.statusFilter.value !== "";
  const diffActive = el.diffFilter.value !== "";
  const resumeActive = el.resumeFilter.value !== "";
  const sortActive = el.sortSelect.value !== "default";
  const onlyJdActive = el.onlyJdCheck.checked;

  el.searchInput.classList.toggle("filter-active", searchActive);
  el.minSalarySelect.classList.toggle("filter-active", minSalarySelectActive);
  el.minSalaryCustom.classList.toggle("filter-active", minSalaryCustomActive);
  el.starFilter.classList.toggle("filter-active", starActive);
  el.priorityFilter.classList.toggle("filter-active", priorityActive);
  el.statusFilter.classList.toggle("filter-active", statusActive);
  el.diffFilter.classList.toggle("filter-active", diffActive);
  el.resumeFilter.classList.toggle("filter-active", resumeActive);
  el.sortSelect.classList.toggle("filter-active", sortActive);

  el.searchJdPill.classList.toggle("filter-is-modified", searchJdActive);
  for (const cfg of MULTI_FILTERS) {
    syncMultiFilterButton(cfg);
    cfg.box.classList.toggle("filter-is-modified", state[cfg.selectedKey].size > 0);
  }
  el.minSalarySelect.classList.toggle("filter-is-modified", minSalarySelectActive);
  el.minSalaryCustom.classList.toggle("filter-is-modified", minSalaryCustomActive);
  el.starFilter.classList.toggle("filter-is-modified", starActive);
  el.priorityFilter.classList.toggle("filter-is-modified", priorityActive);
  el.statusFilter.classList.toggle("filter-is-modified", statusActive);
  el.diffFilter.classList.toggle("filter-is-modified", diffActive);
  el.resumeFilter.classList.toggle("filter-is-modified", resumeActive);
  el.sortSelect.classList.toggle("filter-is-modified", sortActive);
  el.onlyJdPill.classList.toggle("filter-is-modified", onlyJdActive);

  const anyModified = (
    searchActive || searchJdActive || districtActive || minSalarySelectActive ||
    minSalaryCustomActive || scaleActive || expActive || degreeActive ||
    activeFilterActive || signalActive || matchTemplateActive || matchTierActive || starActive || priorityActive || statusActive ||
    diffActive || resumeActive || sortActive || onlyJdActive
  );
  el.resetFilterBtn.classList.toggle("filter-is-modified", anyModified);
}

export function syncFilterPanelCollapseUI() {
  const collapsed = Boolean(state.filterPanelCollapsed);
  el.filterPanel.classList.toggle("collapsed", collapsed);
  el.toggleFilterPanelBtn.setAttribute("aria-expanded", String(!collapsed));
  el.toggleFilterPanelBtn.textContent = collapsed ? "展开筛选 ▾" : "收起筛选 ▴";
  if (collapsed && el.filterGrid) {
    el.filterGrid.scrollLeft = 0;
  }
}

export function syncSelectionControls() {
  const count = state.selectedKeys.size;
  el.selectedCountText.textContent = `已选 ${count} 个`;
  el.batchPriorityBtn.disabled = count === 0;
  el.batchPriorityBtn.textContent = "设置优先级";
  el.batchStatusBtn.disabled = count === 0;
  el.batchStatusBtn.textContent = count > 0 ? `批量修改状态 (${count} 个)` : "批量修改状态";
  el.generateRefreshBtn.textContent = `生成定点更新指令 (${count} 个)`;
  el.generateRefreshBtn.disabled = count === 0;
}

export function applyFiltersAndRender() {
  syncFilterHighlights();
  const q = el.searchInput.value.trim().toLowerCase();
  const searchJd = el.searchJdCheck.checked;
  const customK = el.minSalaryCustom.value.trim();
  const minK = customK !== "" ? parseFloat(customK) : (el.minSalarySelect.value ? parseFloat(el.minSalarySelect.value) : null);
  const starMode = el.starFilter.value;
  const priorityMode = el.priorityFilter.value;
  const statusMode = el.statusFilter.value;
  const diffMode = el.diffFilter.value;
  const resumeMode = el.resumeFilter.value;
  const onlyJd = el.onlyJdCheck.checked;
  const sortBy = el.sortSelect.value;

  let rows = state.mergedRows.filter(r => {
    const j = r.job;
    const ann = getAnnotation(r.annKey);
    r.annotation = ann;
    const ctype = (r.diff && r.diff.change_type) || "UNCHANGED";
    if (state.selectedDistricts.size > 0 && !state.selectedDistricts.has(r.district)) return false;
    if (minK !== null && !Number.isNaN(minK)) {
      if (r.minSalary === null || r.minSalary < minK) return false;
    }
    if (state.selectedScales.size > 0 && !state.selectedScales.has(String(j.company_scale || "").trim())) return false;
    if (state.selectedDomains.size > 0) {
      const tags = Array.isArray(r.domainTags) ? r.domainTags : [];
      const domainMatch = tags.length === 0
        ? state.selectedDomains.has(DOMAIN_UNCLASSIFIED_LABEL)
        : tags.some(t => state.selectedDomains.has(t));
      if (!domainMatch) return false;
    }
    if (state.selectedExps.size > 0 && !state.selectedExps.has(r.exp)) return false;
    if (state.selectedDegrees.size > 0 && !state.selectedDegrees.has(r.degree)) return false;
    if (state.selectedActives.size > 0 && !state.selectedActives.has(r.resolvedActive || "未标注")) return false;
    if (state.selectedSignals.size > 0) {
      if (!r.signal || !state.selectedSignals.has(r.signalTier)) return false;
    }
    if (state.selectedMatchTemplates.size > 0) {
      if (!r.match || !state.selectedMatchTemplates.has(r.matchTemplate)) return false;
    }
    if (state.selectedMatchTiers.size > 0) {
      if (!r.match || !state.selectedMatchTiers.has(r.matchTier)) return false;
    }
    if (starMode === "starred" && !ann.starred) return false;
    if (starMode === "unstarred" && ann.starred) return false;
    if (priorityMode === "has" && !ann.priority) return false;
    if (priorityMode === "empty" && ann.priority) return false;
    if (priorityMode && priorityMode !== "has" && priorityMode !== "empty" && ann.priority !== priorityMode) {
      return false;
    }
    if (statusMode === "__exclude_ignored__") {
      if (ann.status === "不考虑") return false;
    } else if (statusMode && ann.status !== statusMode) {
      return false;
    }
    if (diffMode) {
      if (diffMode === "ADDED" && ctype !== "ADDED") return false;
      if (diffMode === "UPDATED" && ctype !== "UPDATED") return false;
      if (diffMode === "CHANGED" && ctype !== "ADDED" && ctype !== "UPDATED") return false;
      if (diffMode === "CLOSED" && ctype !== "CLOSED") return false;
    }
    if (resumeMode) {
      const hasOutput = Boolean(getOutputInfo(rowJobId(r)));
      if (resumeMode === "generated" && !hasOutput) return false;
      if (resumeMode === "none" && hasOutput) return false;
    }
    if (onlyJd && !r.hasJd) return false;

    if (q) {
      const haystacks = [
        j.title,
        j.boss_name,
        j.location,
        j.skills,
        j.welfare,
        j.company_industry,
        (r.domainTags || []).join(" "),
        r.mergedSkills.join(" "),
        ann.note,
      ];
      if (searchJd && r.detail && r.detail.jd) {
        haystacks.push(r.detail.jd);
      }
      const matched = haystacks.some(v => String(v || "").toLowerCase().includes(q));
      if (!matched) return false;
    }
    return true;
  });

  rows = rows.slice();
  if (sortBy === "priority_asc") {
    const prioRank = (r) => {
      const p = getAnnotation(r.annKey).priority;
      return p === "1" ? 1 : (p === "2" ? 2 : (p === "3" ? 3 : 99));
    };
    rows.sort((a, b) => prioRank(a) - prioRank(b) || a.rawIndex - b.rawIndex);
  } else if (sortBy === "scraped_desc") {
    rows.sort((a, b) => (b.latestScrapedTs || "").localeCompare(a.latestScrapedTs || "") || a.rawIndex - b.rawIndex);
  } else if (sortBy === "signal_desc") {
    rows.sort((a, b) => b.signalScore - a.signalScore || b.activeScore - a.activeScore || (b.minSalary ?? -1) - (a.minSalary ?? -1) || a.rawIndex - b.rawIndex);
  } else if (sortBy === "match_desc") {
    rows.sort((a, b) => b.matchScore - a.matchScore || b.signalScore - a.signalScore || a.rawIndex - b.rawIndex);
  } else if (sortBy === "min_desc") {
    rows.sort((a, b) => (b.minSalary ?? -1) - (a.minSalary ?? -1) || (b.maxSalary ?? -1) - (a.maxSalary ?? -1) || a.rawIndex - b.rawIndex);
  } else if (sortBy === "min_asc") {
    rows.sort((a, b) => (a.minSalary ?? 1e9) - (b.minSalary ?? 1e9) || (a.maxSalary ?? 1e9) - (b.maxSalary ?? 1e9) || a.rawIndex - b.rawIndex);
  } else if (sortBy === "max_desc") {
    rows.sort((a, b) => (b.maxSalary ?? -1) - (a.maxSalary ?? -1) || (b.minSalary ?? -1) - (a.minSalary ?? -1) || a.rawIndex - b.rawIndex);
  } else if (sortBy === "active_desc") {
    rows.sort((a, b) => b.activeScore - a.activeScore || (b.minSalary ?? -1) - (a.minSalary ?? -1) || a.rawIndex - b.rawIndex);
  }

  state.filteredRows = rows;
  renderStats();
  renderMissingBanner();
  renderTable();
  syncSelectionControls();
}

export function resetFilters() {
  el.searchInput.value = "";
  el.searchJdCheck.checked = false;
  for (const cfg of MULTI_FILTERS) {
    state[cfg.selectedKey].clear();
    renderMultiFilter(cfg);
  }
  el.minSalarySelect.value = "";
  el.minSalaryCustom.value = "";
  el.starFilter.value = "";
  el.priorityFilter.value = "";
  el.statusFilter.value = "";
  el.diffFilter.value = "";
  el.resumeFilter.value = "";
  el.sortSelect.value = "default";
  el.onlyJdCheck.checked = false;
  applyFiltersAndRender();
}

export function setViewMode(nextMode) {
  state.mode = nextMode === "pool" ? "pool" : "single";
  const isPool = state.mode === "pool";
  el.modeSingleBtn.classList.toggle("active", !isPool);
  el.modePoolBtn.classList.toggle("active", isPool);
  el.singleControls.style.display = isPool ? "none" : "grid";
  el.poolPickerPanel.classList.toggle("open", isPool);
}

export function clearLoadedDatasetForPool() {
  state.jobsFile = "";
  state.jobsFiles = [];
  state.detailsFile = "";
  state.compareFile = "";
  state.meta = {};
  state.jobs = [];
  state.details = [];
  state.signals = {};
  state.domains = {};
  state.matches = {};
  state.availableDomains = [];
  state.domainCounts = new Map();
  state.diff = {};
  state.missingJobs = [];
  state.selectedKeys.clear();
  rebuildMergedRows();
  refreshDynamicFilters();
  renderMetaStrip();
  applyFiltersAndRender();
}

export function updatePoolApplyLabel() {
  const draftCount = state.poolDraftFiles.size;
  el.poolApplyBtn.textContent = `确认合并 (${draftCount} 批)`;
  el.poolApplyBtn.disabled = draftCount === 0;
  el.poolEditBtn.style.display = state.poolEditing ? "none" : "inline-flex";
  el.poolEditActions.style.display = state.poolEditing ? "flex" : "none";
}

export function renderPoolPicker(catalog) {
  el.poolFileList.textContent = "";
  const files = (catalog && catalog.jobs_files) || [];
  const activeSet = state.poolEditing ? state.poolDraftFiles : state.poolConfirmedFiles;
  for (const f of files) {
    const isChecked = activeSet.has(f.filename);
    const label = document.createElement("label");
    label.className = `pool-file-item${isChecked ? " selected" : ""}${state.poolEditing ? "" : " locked"}`;
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.value = f.filename;
    cb.checked = isChecked;
    cb.disabled = !state.poolEditing;
    cb.addEventListener("change", () => {
      if (!state.poolEditing) return;
      if (cb.checked) state.poolDraftFiles.add(f.filename);
      else state.poolDraftFiles.delete(f.filename);
      label.classList.toggle("selected", cb.checked);
      updatePoolApplyLabel();
    });
    const text = document.createElement("span");
    const timeLabel = (f.scraped_at || f.mtime_text || "").replace("T", " ").slice(0, 16);
    const kw = [f.keyword, f.city].filter(Boolean).join(" @ ") || f.filename;
    text.textContent = `[${timeLabel}] ${kw} (${f.count}条)`;
    label.append(cb, text);
    el.poolFileList.appendChild(label);
  }
  updatePoolApplyLabel();
}

export function populateCatalogSelectors(catalog, selectedJobs, selectedDetails, selectedCompare) {
  el.resultDirText.textContent = catalog.result_dir || "-";
  el.resultDirText.title = catalog.result_dir || "";

  el.jobsFileSelect.textContent = "";
  if (!catalog.jobs_files.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "目录中暂无 boss_jobs_*.json";
    el.jobsFileSelect.appendChild(opt);
  } else {
    for (const f of catalog.jobs_files) {
      const opt = document.createElement("option");
      opt.value = f.filename;
      const timeLabel = (f.scraped_at || f.mtime_text || "").replace("T", " ").slice(0, 16);
      const kw = [f.keyword, f.city].filter(Boolean).join(" @ ") || f.filename;
      opt.textContent = `[${timeLabel}] ${kw} (${f.count} 条) — ${f.filename}`;
      el.jobsFileSelect.appendChild(opt);
    }
    if (selectedJobs && state.mode === "single") el.jobsFileSelect.value = selectedJobs;
  }

  el.detailsFileSelect.textContent = "";
  const noneOpt = document.createElement("option");
  noneOpt.value = NONE_DETAIL_SENTINEL;
  noneOpt.textContent = "不关联详情文件（仅看列表）";
  el.detailsFileSelect.appendChild(noneOpt);

  for (const f of catalog.details_files) {
    const opt = document.createElement("option");
    opt.value = f.filename;
    opt.textContent = `${f.filename} (${f.count} 条)`;
    el.detailsFileSelect.appendChild(opt);
  }
  el.detailsFileSelect.value = selectedDetails || NONE_DETAIL_SENTINEL;

  el.compareFileSelect.textContent = "";
  const noCmp = document.createElement("option");
  noCmp.value = NONE_DETAIL_SENTINEL;
  noCmp.textContent = "不对比历史批次";
  el.compareFileSelect.appendChild(noCmp);
  for (const f of catalog.jobs_files) {
    if (state.mode === "single" && f.filename === selectedJobs) continue;
    const opt = document.createElement("option");
    opt.value = f.filename;
    const timeLabel = (f.scraped_at || f.mtime_text || "").replace("T", " ").slice(0, 16);
    const kw = [f.keyword, f.city].filter(Boolean).join(" @ ") || f.filename;
    opt.textContent = `[${timeLabel}] ${kw} (${f.count}条)`;
    el.compareFileSelect.appendChild(opt);
  }
  el.compareFileSelect.value = selectedCompare || NONE_DETAIL_SENTINEL;

  renderPoolPicker(catalog);
}
