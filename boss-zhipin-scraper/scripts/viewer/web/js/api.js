import {
  DEFAULT_PROCESS_STATUS,
  MATCH_TEMPLATE_LABELS,
  NONE_DETAIL_SENTINEL,
  activeRank,
  annotationKeyForJob,
  formatTimestampDisplay,
  normalizeAnnotation,
  parseDistrict,
  parseExpAndDegree,
  parseSalaryBounds,
  splitTags,
} from "./constants.js";
import {
  MULTI_FILTER_STATE_KEYS,
  el,
  getAnnotation,
  getOutputInfo,
  hooks,
  loadViewerUiState,
  saveLocalAnnotations,
  saveViewerUiState,
  showToast,
  state,
} from "./state.js";

export async function openOutputFolderForJob(jobId) {
  const info = getOutputInfo(jobId);
  if (!info) {
    showToast("该岗位暂无已生成的简历文件夹");
    return;
  }
  if (state.importedMode && (!state.outputFolders || !state.outputFolders.exists)) {
    showToast("纯本地导入模式无法打开本地目录，请通过 job_viewer.py 服务访问");
    return;
  }
  try {
    const resp = await fetch("/api/open-output-folder", {
      method: "POST",
      headers: { "Content-Type": "application/json; charset=utf-8" },
      body: JSON.stringify({
        job_id: String(jobId || "").trim(),
        dir_name: info.latest_dir_name || "",
      }),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.error || "打开简历文件夹失败");
    }
    showToast(`已打开最新简历文件夹：${data.dir_name || info.latest_dir_name}`);
  } catch (err) {
    showToast(err.message || "打开简历文件夹失败");
  }
}

export async function openMasterFolder(templateId) {
  const tid = String(templateId || "").trim().toUpperCase();
  if (state.importedMode && (!state.outputFolders || !state.outputFolders.exists)) {
    showToast("纯本地导入模式无法打开本地目录，请通过 job_viewer.py 服务访问");
    return;
  }
  try {
    const resp = await fetch("/api/open-master-folder", {
      method: "POST",
      headers: { "Content-Type": "application/json; charset=utf-8" },
      body: JSON.stringify({ template: tid }),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.error || "打开母版文件夹失败");
    }
    showToast(`已打开母版文件夹（${tid || "ALL"}）：${data.dir_name || "base_resumes"}`);
  } catch (err) {
    showToast(err.message || "打开母版文件夹失败");
  }
}

export async function fetchMasterGreetings() {
  const resp = await fetch("/api/master-greetings", { cache: "no-store" });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.error || "读取母版打招呼话术失败");
  }
  return data;
}

export async function saveMasterCustomGreeting(templateId, text) {
  const resp = await fetch("/api/master-custom-greeting", {
    method: "POST",
    headers: { "Content-Type": "application/json; charset=utf-8" },
    body: JSON.stringify({
      template: String(templateId || "").trim().toUpperCase(),
      text: String(text || ""),
    }),
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.error || "保存自定义打招呼用语失败");
  }
  return data;
}

export async function fetchInterviewMasters() {
  const resp = await fetch("/api/interview-masters", { cache: "no-store" });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.error || "读取面试自我介绍母版失败");
  }
  state.interviewMasters = data;
  return data;
}

export async function saveCustomIntro(persona, duration, text, field = "script") {
  const resp = await fetch("/api/interview-custom-intro", {
    method: "POST",
    headers: { "Content-Type": "application/json; charset=utf-8" },
    body: JSON.stringify({
      persona: String(persona || "").trim().toUpperCase(),
      duration: String(duration || "").trim().toLowerCase(),
      field: String(field || "script").trim().toLowerCase(),
      text: String(text || ""),
    }),
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.error || "保存自定义自我介绍失败");
  }
  if (data.interview_masters) {
    state.interviewMasters = data.interview_masters;
  }
  return data;
}

export async function scoreAdhocJd(payload) {
  const resp = await fetch("/api/score-adhoc", {
    method: "POST",
    headers: { "Content-Type": "application/json; charset=utf-8" },
    body: JSON.stringify(payload || {}),
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.error || "即时 JD 评分失败");
  }
  if (data.greetings) {
    state.masterGreetingsData = data.greetings;
    state.masterGreetingsLoaded = true;
    if (data.greetings.template_labels && typeof data.greetings.template_labels === "object") {
      Object.assign(MATCH_TEMPLATE_LABELS, data.greetings.template_labels);
    }
  }
  return data;
}

export async function preloadMasterGreetings() {
  if (state.importedMode && (!state.outputFolders || !state.outputFolders.exists)) {
    return null;
  }
  try {
    const data = await fetchMasterGreetings();
    state.masterGreetingsData = data;
    state.masterGreetingsLoaded = true;
    if (data && data.template_labels && typeof data.template_labels === "object") {
      Object.assign(MATCH_TEMPLATE_LABELS, data.template_labels);
    }
    hooks.refreshModalMatchCard?.();
    return data;
  } catch {
    return null;
  }
}

export async function fetchJobArtifacts(jobId) {
  const info = getOutputInfo(jobId);
  if (!info) return null;
  const cacheKey = `${info.latest_dir_name || ""}::${jobId}`;
  if (state.artifactsCache.has(cacheKey)) {
    return state.artifactsCache.get(cacheKey);
  }
  const params = new URLSearchParams({
    job_id: String(jobId || "").trim(),
    dir_name: info.latest_dir_name || "",
  });
  const resp = await fetch(`/api/output-artifacts?${params.toString()}`);
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.error || "读取岗位产物失败");
  }
  state.artifactsCache.set(cacheKey, data);
  return data;
}

export async function saveAnnotationPatch(row, patch, successMsg) {
  if (!row) return false;
  const key = row.annKey;
  const prev = state.annotations[key] ? { ...state.annotations[key] } : null;
  const nextItem = normalizeAnnotation({
    ...getAnnotation(key),
    ...patch,
    updated_at: new Date().toISOString().slice(0, 19),
  });
  const isDefault = (
    !nextItem.starred
    && !nextItem.priority
    && nextItem.status === DEFAULT_PROCESS_STATUS
    && !nextItem.note
    && !nextItem.persona_override
    && !nextItem.applied_template
  );
  if (isDefault) {
    delete state.annotations[key];
  } else {
    state.annotations[key] = nextItem;
  }
  row.annotation = nextItem;

  if (state.importedMode) {
    saveLocalAnnotations(state.annotations);
    hooks.applyFiltersAndRender?.();
    if (state.activeModalIndex >= 0 && state.filteredRows[state.activeModalIndex] === row) {
      hooks.syncModalAnnotationControls?.(row);
    }
    if (successMsg) showToast(successMsg);
    return true;
  }

  try {
    const resp = await fetch("/api/annotations", {
      method: "POST",
      headers: { "Content-Type": "application/json; charset=utf-8" },
      body: JSON.stringify({ key, ...patch }),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.error || "保存标注失败");
    }
    if (data.removed) {
      delete state.annotations[key];
    } else if (data.item) {
      state.annotations[key] = normalizeAnnotation(data.item);
    }
    row.annotation = getAnnotation(key);
    hooks.applyFiltersAndRender?.();
    if (state.activeModalIndex >= 0) {
      const activeRow = state.filteredRows.find(r => r.annKey === key) || row;
      if (el.detailModal.classList.contains("open")) {
        hooks.syncModalAnnotationControls?.(activeRow);
      }
    }
    if (successMsg) showToast(successMsg);
    return true;
  } catch (err) {
    if (prev) state.annotations[key] = prev;
    else delete state.annotations[key];
    row.annotation = getAnnotation(key);
    hooks.applyFiltersAndRender?.();
    if (el.detailModal.classList.contains("open")) {
      hooks.syncModalAnnotationControls?.(row);
    }
    showToast(err.message || "保存失败");
    return false;
  }
}

export async function batchUpdateStatus() {
  const selectedRows = state.mergedRows.filter(r => state.selectedKeys.has(r.annKey));
  if (!selectedRows.length) {
    showToast("请先勾选需要修改状态的岗位");
    return false;
  }
  const targetStatus = el.batchStatusModalSelect.value;
  if (!targetStatus) {
    showToast("请先选择目标处理状态");
    return false;
  }
  const keys = selectedRows.map(r => r.annKey);
  const nowIso = new Date().toISOString().slice(0, 19);

  if (state.importedMode) {
    for (const row of selectedRows) {
      const nextItem = normalizeAnnotation({
        ...getAnnotation(row.annKey),
        status: targetStatus,
        updated_at: nowIso,
      });
      const isDefault = (
    !nextItem.starred
    && !nextItem.priority
    && nextItem.status === DEFAULT_PROCESS_STATUS
    && !nextItem.note
    && !nextItem.persona_override
    && !nextItem.applied_template
  );
      if (isDefault) delete state.annotations[row.annKey];
      else state.annotations[row.annKey] = nextItem;
      row.annotation = nextItem;
    }
    saveLocalAnnotations(state.annotations);
    hooks.closeBatchStatusModal?.();
    hooks.applyFiltersAndRender?.();
    if (el.detailModal.classList.contains("open") && state.activeModalIndex >= 0) {
      hooks.syncModalAnnotationControls?.(state.filteredRows[state.activeModalIndex]);
    }
    showToast(`已将 ${keys.length} 个岗位的处理状态修改为「${targetStatus}」`);
    return true;
  }

  const resp = await fetch("/api/annotations", {
    method: "POST",
    headers: { "Content-Type": "application/json; charset=utf-8" },
    body: JSON.stringify({ keys, status: targetStatus }),
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.error || "批量修改处理状态失败");
  }
  for (const rk of (data.removed_keys || [])) {
    delete state.annotations[rk];
  }
  const returnedItems = data.items || {};
  for (const [k, v] of Object.entries(returnedItems)) {
    state.annotations[k] = normalizeAnnotation(v);
  }
  for (const row of selectedRows) {
    row.annotation = getAnnotation(row.annKey);
  }
  hooks.closeBatchStatusModal?.();
  hooks.applyFiltersAndRender?.();
  if (el.detailModal.classList.contains("open") && state.activeModalIndex >= 0) {
    hooks.syncModalAnnotationControls?.(state.filteredRows[state.activeModalIndex]);
  }
  showToast(`已将 ${keys.length} 个岗位的处理状态修改为「${targetStatus}」`);
  return true;
}

export async function batchUpdatePriority() {
  const selectedRows = state.mergedRows.filter(r => state.selectedKeys.has(r.annKey));
  if (!selectedRows.length) {
    showToast("请先勾选需要设置优先级的岗位");
    return false;
  }
  const rawVal = el.batchPriorityModalSelect.value;
  if (rawVal === "__unset__") {
    showToast("请先选择目标优先级");
    return false;
  }
  const targetPriority = rawVal;
  const keys = selectedRows.map(r => r.annKey);
  const nowIso = new Date().toISOString().slice(0, 19);
  const doneMsg = targetPriority
    ? `已将 ${keys.length} 个岗位的优先级设置为「${targetPriority}」`
    : `已清空 ${keys.length} 个岗位的优先级`;

  if (state.importedMode) {
    for (const row of selectedRows) {
      const nextItem = normalizeAnnotation({
        ...getAnnotation(row.annKey),
        priority: targetPriority,
        updated_at: nowIso,
      });
      const isDefault = (
    !nextItem.starred
    && !nextItem.priority
    && nextItem.status === DEFAULT_PROCESS_STATUS
    && !nextItem.note
    && !nextItem.persona_override
    && !nextItem.applied_template
  );
      if (isDefault) delete state.annotations[row.annKey];
      else state.annotations[row.annKey] = nextItem;
      row.annotation = nextItem;
    }
    saveLocalAnnotations(state.annotations);
    hooks.closeBatchPriorityModal?.();
    hooks.applyFiltersAndRender?.();
    if (el.detailModal.classList.contains("open") && state.activeModalIndex >= 0) {
      hooks.syncModalAnnotationControls?.(state.filteredRows[state.activeModalIndex]);
    }
    showToast(doneMsg);
    return true;
  }

  const resp = await fetch("/api/annotations", {
    method: "POST",
    headers: { "Content-Type": "application/json; charset=utf-8" },
    body: JSON.stringify({ keys, priority: targetPriority }),
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.error || "批量设置优先级失败");
  }
  for (const rk of (data.removed_keys || [])) {
    delete state.annotations[rk];
  }
  const returnedItems = data.items || {};
  for (const [k, v] of Object.entries(returnedItems)) {
    state.annotations[k] = normalizeAnnotation(v);
  }
  for (const row of selectedRows) {
    row.annotation = getAnnotation(row.annKey);
  }
  hooks.closeBatchPriorityModal?.();
  hooks.applyFiltersAndRender?.();
  if (el.detailModal.classList.contains("open") && state.activeModalIndex >= 0) {
    hooks.syncModalAnnotationControls?.(state.filteredRows[state.activeModalIndex]);
  }
  showToast(doneMsg);
  return true;
}

export function rebuildMergedRows() {
  const byId = new Map();
  const byLink = new Map();
  for (const d of state.details) {
    if (!d || typeof d !== "object") continue;
    const jid = String(d.job_id || "").trim();
    const link = String(d.job_link || d.link || "").trim();
    if (jid && !byId.has(jid)) byId.set(jid, d);
    if (link && !byLink.has(link)) byLink.set(link, d);
  }
  state.detailMapById = byId;
  state.detailMapByLink = byLink;

  const noise = new Set(["BOSS直聘", "boss", "BOSS", "来自BOSS直聘"]);
  state.mergedRows = state.jobs.map((job, idx) => {
    const jid = String(job.job_id || "").trim();
    const link = String(job.job_link || "").trim();
    const detail = (jid && byId.get(jid)) || (link && byLink.get(link)) || null;
    const salaryText = job.salary || (detail && detail.salary) || "";
    const bounds = parseSalaryBounds(salaryText);
    const district = parseDistrict(job.location || (detail && detail.location) || "", state.meta && state.meta.city);
    const { exp, degree } = parseExpAndDegree(job.tags || (detail && detail.tags_list) || "");
    const resolvedActive = String((detail && detail.boss_active_status) || job.boss_active_status || "").trim();

    const skillSet = [];
    const seenSkill = new Set();
    for (const s of splitTags(job.skills).concat(detail && Array.isArray(detail.skill_tags) ? detail.skill_tags : [])) {
      if (!s || noise.has(s)) continue;
      const key = s.toLowerCase();
      if (!seenSkill.has(key)) {
        seenSkill.add(key);
        skillSet.push(s);
      }
    }

    const sig = (jid && state.signals && state.signals[jid]) || (state.signals && state.signals[`__idx_${idx}`]) || null;
    const domainInfo = (jid && state.domains && state.domains[jid]) || (state.domains && state.domains[`__idx_${idx}`]) || null;
    const domainTags = (domainInfo && Array.isArray(domainInfo.tags)) ? domainInfo.tags : [];
    const domainItems = (domainInfo && Array.isArray(domainInfo.items)) ? domainInfo.items : [];
    const matchInfo = (jid && state.matches && state.matches[jid]) || (link && state.matches && state.matches[link]) || (state.matches && state.matches[`__idx_${idx}`]) || null;
    const annKey = annotationKeyForJob(job, detail, idx);
    const annotation = getAnnotation(annKey);
    const diffInfo = (state.diff && state.diff[annKey]) || null;

    const fallbackRawTs = String((job && job.saved_at) || (detail && detail.refreshed_at) || (state.meta && state.meta.scraped_at) || "").trim();
    const latestScrapedAt = (diffInfo && diffInfo.latest_scraped_at) || formatTimestampDisplay(fallbackRawTs);
    const latestScrapedTs = (diffInfo && diffInfo.latest_scraped_ts) || fallbackRawTs;
    const latestScrapedSource = (diffInfo && diffInfo.latest_scraped_source)
      || (job && job.saved_at ? "插件收藏" : (detail && detail.refreshed_at ? "定点刷新" : (fallbackRawTs ? "列表批次" : "")));
    const latestScrapedFile = (diffInfo && diffInfo.latest_scraped_file) || "";

    return {
      rawIndex: idx,
      annKey,
      annotation,
      diff: diffInfo,
      latestScrapedAt,
      latestScrapedTs,
      latestScrapedSource,
      latestScrapedFile,
      job,
      detail,
      signal: sig,
      signalScore: sig ? sig.score : -1,
      signalTier: sig ? sig.tier : "",
      domainInfo,
      domainTags,
      domainItems,
      match: matchInfo,
      matchScore: matchInfo ? Number(matchInfo.score ?? -1) : -1,
      matchTemplate: matchInfo ? String(matchInfo.best_template || "") : "",
      matchTier: matchInfo ? String(matchInfo.route_tier || "") : "",
      hasJd: Boolean(detail && String(detail.jd || "").trim()),
      district,
      exp,
      degree,
      minSalary: bounds.min,
      maxSalary: bounds.max,
      resolvedActive,
      activeScore: activeRank(resolvedActive),
      mergedSkills: skillSet,
    };
  });
}

export async function fetchCatalogOnly() {
  const catalogResp = await fetch("/api/files");
  if (!catalogResp.ok) throw new Error("获取目录文件列表失败");
  const catalog = await catalogResp.json();
  state.catalog = catalog;
  state.serverBootId = String(catalog.server_boot_id || "").trim();
  state.outputFolders = catalog.output_folders || { exists: false, by_job_id: {}, by_prefix8: {}, total_folders: 0 };
  state.artifactsCache.clear();
  const validSet = new Set((catalog.jobs_files || []).map(f => f.filename));
  for (const name of Array.from(state.poolConfirmedFiles)) {
    if (!validSet.has(name)) state.poolConfirmedFiles.delete(name);
  }
  for (const name of Array.from(state.poolDraftFiles)) {
    if (!validSet.has(name)) state.poolDraftFiles.delete(name);
  }
  hooks.populateCatalogSelectors?.(catalog, state.jobsFile, state.detailsFile, state.compareFile);
  return catalog;
}

export async function fetchCatalogAndLoad(jobsFile, detailsFile, compareFile, modeOverride) {
  const catalogResp = await fetch("/api/files");
  if (!catalogResp.ok) throw new Error("获取目录文件列表失败");
  const catalog = await catalogResp.json();
  state.catalog = catalog;
  state.serverBootId = String(catalog.server_boot_id || "").trim();
  state.outputFolders = catalog.output_folders || { exists: false, by_job_id: {}, by_prefix8: {}, total_folders: 0 };
  state.artifactsCache.clear();
  state.importedMode = false;

  if (!catalog.jobs_files.length) {
    state.poolConfirmedFiles.clear();
    state.poolDraftFiles.clear();
    state.poolEditing = false;
    hooks.populateCatalogSelectors?.(catalog, "", "", "");
    hooks.clearLoadedDatasetForPool?.();
    state.annotations = {};
    return;
  }

  let targetJobs = jobsFile || catalog.jobs_files[0].filename;
  if (modeOverride === "pool" && jobsFile) {
    const validSet = new Set(catalog.jobs_files.map(f => f.filename));
    const kept = String(jobsFile).split(",").map(s => s.trim()).filter(s => s && validSet.has(s));
    if (!kept.length) {
      state.poolConfirmedFiles.clear();
      state.poolDraftFiles.clear();
      state.poolEditing = false;
      hooks.setViewMode?.("pool");
      hooks.populateCatalogSelectors?.(catalog, "", "", "");
      hooks.clearLoadedDatasetForPool?.();
      return;
    }
    targetJobs = kept.join(",");
  }

  const params = new URLSearchParams({ jobs: targetJobs });
  if (detailsFile !== undefined && detailsFile !== null) {
    params.set("details", detailsFile);
  }
  if (compareFile !== undefined && compareFile !== null) {
    params.set("compare", compareFile);
  }
  if (modeOverride) {
    params.set("mode", modeOverride);
  }

  const dataResp = await fetch(`/api/data?${params.toString()}`);
  if (!dataResp.ok) {
    const err = await dataResp.json().catch(() => ({}));
    throw new Error(err.error || "加载数据集失败");
  }
  const data = await dataResp.json();
  state.mode = data.mode === "pool" ? "pool" : "single";
  hooks.setViewMode?.(state.mode);
  state.jobsFile = data.jobs_file;
  state.jobsFiles = Array.isArray(data.jobs_files) ? data.jobs_files : [data.jobs_file].filter(Boolean);
  if (state.mode === "pool") {
    state.poolConfirmedFiles = new Set(state.jobsFiles);
    state.poolDraftFiles = new Set(state.jobsFiles);
    state.poolEditing = false;
  }
  state.detailsFile = data.details_file;
  state.compareFile = data.compare_file || "";
  state.meta = data.meta || {};
  state.jobs = Array.isArray(data.jobs) ? data.jobs : [];
  state.details = Array.isArray(data.details) ? data.details : [];
  state.signals = (data.signals && typeof data.signals === "object") ? data.signals : {};
  state.domains = (data.domains && typeof data.domains === "object") ? data.domains : {};
  state.matches = (data.matches && typeof data.matches === "object") ? data.matches : {};
  state.annotations = (data.annotations && typeof data.annotations === "object") ? data.annotations : {};
  state.diff = (data.diff && typeof data.diff === "object") ? data.diff : {};
  state.missingJobs = Array.isArray(data.missing_jobs) ? data.missing_jobs : [];

  hooks.populateCatalogSelectors?.(catalog, state.jobsFile, state.detailsFile, state.compareFile);
  rebuildMergedRows();
  hooks.refreshDynamicFilters?.();
  hooks.renderMetaStrip?.();
  hooks.applyFiltersAndRender?.();
}

export async function bootstrapFromServer() {
  state.restoringUiState = true;
  let restoredMsg = "";
  try {
    const catalog = await fetchCatalogOnly();
    const saved = loadViewerUiState(state.serverBootId);
    if (!saved) {
      await fetchCatalogAndLoad();
      return;
    }

    if (el.searchInput) el.searchInput.value = String(saved.search || "");
    if (el.searchJdCheck) el.searchJdCheck.checked = Boolean(saved.searchJd);
    if (el.minSalarySelect) el.minSalarySelect.value = String(saved.minSalarySelect || "");
    if (el.minSalaryCustom) el.minSalaryCustom.value = String(saved.minSalaryCustom || "");
    if (el.starFilter) el.starFilter.value = String(saved.starFilter || "");
    if (el.priorityFilter) el.priorityFilter.value = String(saved.priorityFilter || "");
    if (el.diffFilter) el.diffFilter.value = String(saved.diffFilter || "");
    if (el.resumeFilter) el.resumeFilter.value = String(saved.resumeFilter || "");
    if (el.sortSelect) el.sortSelect.value = String(saved.sortSelect || "default");
    if (el.onlyJdCheck) el.onlyJdCheck.checked = Boolean(saved.onlyJd);

    state.filterPanelCollapsed = Boolean(saved.filterPanelCollapsed);
    hooks.syncFilterPanelCollapseUI?.();

    const extraColsSet = new Set(Array.isArray(saved.extraCols) ? saved.extraCols : []);
    state.extraCols = extraColsSet;
    if (el.columnDropdown) {
      el.columnDropdown.querySelectorAll("input[data-col]").forEach(cb => {
        const col = cb.getAttribute("data-col");
        cb.checked = extraColsSet.has(col);
      });
    }

    const savedMulti = (saved.multiFilters && typeof saved.multiFilters === "object") ? saved.multiFilters : {};
    for (const key of MULTI_FILTER_STATE_KEYS) {
      const arr = Array.isArray(savedMulti[key]) ? savedMulti[key] : [];
      state[key] = new Set(arr);
    }

    const validJobs = new Set((catalog.jobs_files || []).map(f => f.filename));
    const validDetails = new Set((catalog.details_files || []).map(f => f.filename));

    if (saved.mode === "pool") {
      const keptPool = (Array.isArray(saved.poolConfirmedFiles) ? saved.poolConfirmedFiles : [])
        .filter(f => validJobs.has(f));
      if (keptPool.length > 0) {
        await fetchCatalogAndLoad(keptPool.join(","), undefined, undefined, "pool");
        restoredMsg = `已恢复上次多批次合并池（${keptPool.length} 批）与筛选状态`;
      } else {
        state.poolConfirmedFiles.clear();
        state.poolDraftFiles.clear();
        state.poolEditing = false;
        hooks.setViewMode?.("pool");
        hooks.clearLoadedDatasetForPool?.();
        hooks.renderPoolPicker?.(catalog);
        restoredMsg = "已恢复多批次合并池视图与筛选状态";
      }
    } else {
      const targetJobs = validJobs.has(saved.jobsFile) ? saved.jobsFile : undefined;
      const targetDetails = (saved.detailsFile === NONE_DETAIL_SENTINEL || validDetails.has(saved.detailsFile))
        ? saved.detailsFile
        : undefined;
      const targetCompare = (saved.compareFile === "" || validJobs.has(saved.compareFile))
        ? saved.compareFile
        : undefined;
      await fetchCatalogAndLoad(targetJobs, targetDetails, targetCompare, "single");
      restoredMsg = "已恢复上次浏览批次、筛选与勾选状态";
    }

    const savedSelected = Array.isArray(saved.selectedKeys) ? saved.selectedKeys : [];
    if (savedSelected.length && state.mergedRows.length) {
      const validKeys = new Set(state.mergedRows.map(r => r.annKey));
      state.selectedKeys = new Set(savedSelected.filter(k => validKeys.has(k)));
      hooks.renderTable?.();
      hooks.syncSelectionControls?.();
    }
  } finally {
    state.restoringUiState = false;
    saveViewerUiState();
  }
  if (restoredMsg) {
    showToast(restoredMsg);
  }
}

export async function generateRefreshCommand() {
  const selectedRows = state.mergedRows.filter(r => state.selectedKeys.has(r.annKey));
  if (!selectedRows.length) {
    showToast("请先勾选需要更新的岗位");
    return;
  }
  if (selectedRows.length > 100) {
    showToast("单次最多选择 100 个岗位进行定点更新");
    return;
  }
  const payload = {
    source_files: state.jobsFiles,
    jobs: selectedRows.map(r => r.job),
  };
  const resp = await fetch("/api/refresh-targets", {
    method: "POST",
    headers: { "Content-Type": "application/json; charset=utf-8" },
    body: JSON.stringify(payload),
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.error || "生成更新清单失败");
  }
  el.refreshCmdText.textContent = data.command || "";
  el.refreshCmdBanner.classList.add("open");
  try {
    await navigator.clipboard.writeText(data.command || "");
    showToast(`已生成 ${data.count} 条更新清单，并复制终端命令`);
  } catch {
    showToast(`已生成 ${data.count} 条更新清单，请点击“再次复制”命令`);
  }
}
