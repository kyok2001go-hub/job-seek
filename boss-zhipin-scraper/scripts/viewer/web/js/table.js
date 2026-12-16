import { openOutputFolderForJob, saveAnnotationPatch } from "./api.js";
import {
  PRIORITY_VALUES,
  PROCESS_STATUS_VALUES,
  SIGNAL_FLAG_LABELS,
  activeRank,
  priorityClassName,
  safeHttpUrl,
  statusClassName,
} from "./constants.js";
import { createDomainTagElement, el, getAnnotation, getOutputInfo, hooks, rowJobId, state } from "./state.js";

export function makeDiffBadge(diffInfo) {
  const span = document.createElement("span");
  if (!diffInfo) {
    span.className = "badge badge-diff-unchanged";
    span.textContent = "无变化";
    return span;
  }
  const ctype = diffInfo.change_type || "UNCHANGED";
  if (ctype === "CLOSED") {
    span.className = "badge badge-diff-closed";
    span.textContent = "已停招";
    span.title = diffInfo.close_reason || "详情页检测已停止招聘";
    return span;
  }
  if (ctype === "ADDED") {
    span.className = "badge badge-diff-added";
    span.textContent = "新增";
    span.title = state.mode === "pool" ? "在已选最新批次中首次出现" : "相对对比基准批次新增";
    return span;
  }
  if (ctype === "UPDATED" && Array.isArray(diffInfo.changes) && diffInfo.changes.length) {
    span.className = "badge badge-diff-updated";
    span.textContent = `有更新 · ${diffInfo.changes.length}项`;
    span.title = diffInfo.changes.map(c => `${c.label}: ${c.old} → ${c.new}`).join("\n");
    return span;
  }
  span.className = "badge badge-diff-unchanged";
  span.textContent = "无变化";
  return span;
}

export function renderMissingBanner() {
  el.missingJobsBanner.textContent = "";
  const missing = state.missingJobs || [];
  if (!missing.length) {
    el.missingJobsBanner.classList.remove("open");
    return;
  }
  el.missingJobsBanner.classList.add("open");
  const importantCount = missing.filter(
    m => m.starred || m.status === "已打招呼待回复" || m.status === "待投递" || m.status === "已投递"
  ).length;
  const detailsEl = document.createElement("details");
  const summary = document.createElement("summary");
  summary.style.cursor = "pointer";
  summary.style.fontWeight = "600";
  summary.textContent = `对比基准批次（${state.compareFile}）：有 ${missing.length} 个岗位在本轮中未再出现（疑似下线）`
    + (importantCount ? `，其中 ${importantCount} 个为你已标星或标记投递状态` : "");
  detailsEl.appendChild(summary);

  const ul = document.createElement("ul");
  ul.className = "missing-list";
  for (const m of missing.slice(0, 30)) {
    const li = document.createElement("li");
    const tags = [];
    if (m.starred) tags.push("★已标星");
    if (m.status && m.status !== "待评估") tags.push(m.status);
    const prefix = tags.length ? `[${tags.join(" · ")}] ` : "";
    li.textContent = `${prefix}${m.boss_name || "-"} - ${m.title || "-"}（${m.salary || "-"}）`;
    ul.appendChild(li);
  }
  if (missing.length > 30) {
    const more = document.createElement("li");
    more.textContent = `... 其余 ${missing.length - 30} 个已省略`;
    ul.appendChild(more);
  }
  detailsEl.appendChild(ul);
  el.missingJobsBanner.appendChild(detailsEl);
}

export function renderStats() {
  const total = state.mergedRows.length;
  const shown = state.filteredRows.length;
  const withJd = state.filteredRows.filter(r => r.hasJd).length;
  const addedCount = state.filteredRows.filter(r => r.diff && r.diff.change_type === "ADDED").length;
  const updatedCount = state.filteredRows.filter(r => r.diff && r.diff.change_type === "UPDATED").length;
  const closedCount = state.filteredRows.filter(r => r.diff && r.diff.change_type === "CLOSED").length;
  const activeTodayCount = state.filteredRows.filter(r => r.activeScore >= 8).length;
  const hasSignals = state.filteredRows.some(r => r.signal !== null);
  const tierBestCount = state.filteredRows.filter(r => r.signalTier === "优").length;
  const flaggedCount = state.filteredRows.filter(r => r.signal && Array.isArray(r.signal.flags) && r.signal.flags.length > 0).length;
  const starredCount = state.filteredRows.filter(r => getAnnotation(r.annKey).starred).length;
  const greetedCount = state.filteredRows.filter(r => getAnnotation(r.annKey).status === "已打招呼待回复").length;
  const todoCount = state.filteredRows.filter(r => getAnnotation(r.annKey).status === "待投递").length;
  const appliedCount = state.filteredRows.filter(r => getAnnotation(r.annKey).status === "已投递").length;
  const ignoredCount = state.filteredRows.filter(r => getAnnotation(r.annKey).status === "不考虑").length;
  const closedStatusCount = state.filteredRows.filter(r => getAnnotation(r.annKey).status === "岗位已关闭").length;
  const resumeGeneratedCount = state.filteredRows.filter(r => Boolean(getOutputInfo(rowJobId(r)))).length;

  el.statsBadges.textContent = "";
  const items = [
    ["当前显示", `${shown} / ${total} 条`],
    ["已配对 JD", `${withJd} 条`],
    ["已生成简历", `${resumeGeneratedCount} 条`],
    ["新增 / 有更新", `${addedCount} / ${updatedCount} 条`],
  ];
  if (closedCount > 0) {
    items.push(["已停招", `${closedCount} 条`]);
  }
  items.push(["今日内活跃", `${activeTodayCount} 条`]);
  if (hasSignals) {
    items.push(["优 · 高价值", `${tierBestCount} 条`]);
    items.push(["风险红旗", `${flaggedCount} 条`]);
  }
  const hasMatches = state.filteredRows.some(r => r.match !== null);
  if (hasMatches) {
    const directCnt = state.filteredRows.filter(r => r.matchTier === "DIRECT_SEND").length;
    const patchCnt = state.filteredRows.filter(r => r.matchTier === "PATCH_REUSE").length;
    items.push(["直投 / 微调", `${directCnt} / ${patchCnt} 条`]);

    const pCounts = { A: 0, B: 0, C: 0 };
    for (const r of state.filteredRows) {
      const pCode = r.match && r.match.persona && r.match.persona.primary;
      if (pCode && pCounts[pCode] !== undefined) pCounts[pCode] += 1;
    }
    if (pCounts.A + pCounts.B + pCounts.C > 0) {
      items.push(["画像 A/B/C", `${pCounts.A}/${pCounts.B}/${pCounts.C}`]);
    }
  }
  // V3.2: 画像 × 母版 投递与回复转化闭环统计
  const SENT_STATUSES = new Set(["已打招呼待回复", "已投递", "已回复沟通中", "已约面"]);
  const POSITIVE_REPLY_STATUSES = new Set(["已回复沟通中", "已约面"]);
  const sentRows = state.filteredRows.filter(r => SENT_STATUSES.has(getAnnotation(r.annKey).status));
  const repliedRows = sentRows.filter(r => POSITIVE_REPLY_STATUSES.has(getAnnotation(r.annKey).status));
  if (repliedRows.length > 0) {
    const ratePct = Math.round((repliedRows.length / sentRows.length) * 100);
    items.push(["回复转化", `${repliedRows.length}/${sentRows.length} (${ratePct}%)`]);
  }
  items.push(["已标星", `${starredCount} 条`]);
  if (greetedCount > 0) {
    items.push(["已打招呼待回复", `${greetedCount} 条`]);
  }
  items.push(["待投递 / 已投递", `${todoCount} / ${appliedCount} 条`]);
  if (ignoredCount > 0) {
    items.push(["不考虑", `${ignoredCount} 条`]);
  }
  if (closedStatusCount > 0) {
    items.push(["岗位已关闭", `${closedStatusCount} 条`]);
  }
  el.exportCsvBtn.textContent = `导出 CSV (${shown} 条)`;
  el.exportCsvBtn.disabled = shown === 0;
  for (const [label, value] of items) {
    const span = document.createElement("span");
    span.appendChild(document.createTextNode(`${label}：`));
    const strong = document.createElement("span");
    strong.className = "stat-num";
    strong.textContent = value;
    span.appendChild(strong);
    el.statsBadges.appendChild(span);
  }
}

export function makeActiveCell(status) {
  const span = document.createElement("span");
  if (!status) {
    span.className = "active-pill active-none";
    span.textContent = "-";
    return span;
  }
  const score = activeRank(status);
  const cls = score >= 8 ? "active-high" : (score >= 6 ? "active-mid" : "active-low");
  span.className = `active-pill ${cls}`;
  span.textContent = status;
  return span;
}

export function renderTable() {
  const prevScrollLeft = el.tableContainer.scrollLeft;
  el.tableContainer.textContent = "";

  if (state.mode === "pool" && state.poolConfirmedFiles.size === 0) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    const h3 = document.createElement("h3");
    h3.textContent = "尚未合并任何批次";
    const p = document.createElement("p");
    p.textContent = "为避免误操作，多批次合并池默认锁定且不加载列表。请点击上方「选择批次」勾选需要合并的列表文件，再点击「确认合并」。";
    empty.append(h3, p);
    el.tableContainer.appendChild(empty);
    return;
  }

  if (state.mergedRows.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    const h3 = document.createElement("h3");
    h3.textContent = "暂无可展示的岗位数据";
    const p = document.createElement("p");
    p.textContent = "请在终端先执行一次抓取，或点击右上角“导入本地 JSON”选择已有的 boss_jobs_*.json 文件。";
    const code = document.createElement("div");
    code.className = "empty-cmd";
    code.textContent = 'python scripts/boss_cdp_raw.py --keyword "AI Agent" --city 上海 --pages 3';
    empty.append(h3, p, code);
    el.tableContainer.appendChild(empty);
    return;
  }

  if (state.filteredRows.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    const h3 = document.createElement("h3");
    h3.textContent = "没有符合当前筛选条件的岗位";
    const p = document.createElement("p");
    p.textContent = "尝试清空搜索关键词或放宽最低起薪、区域等条件。";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-primary";
    btn.textContent = "重置筛选条件";
    btn.addEventListener("click", () => hooks.resetFilters?.());
    empty.append(h3, p, btn);
    el.tableContainer.appendChild(empty);
    return;
  }

  const table = document.createElement("table");
  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");

  const columns = [
    { key: "select", label: "选岗" },
    { key: "signal", label: "有效性" },
    { key: "match", label: "母版匹配" },
    { key: "diff_scraped", label: "变更状态 / 抓取时间" },
    { key: "resume_file", label: "简历文件" },
    { key: "title", label: "岗位名称（title）" },
    { key: "salary", label: "薪资（salary）" },
    { key: "boss_name", label: "公司名称（boss_name）" },
    { key: "company_scale", label: "规模 / 融资 / 行业" },
    { key: "location", label: "工作地点（location）" },
    { key: "tags", label: "经验学历（tags）" },
    { key: "boss_active", label: "招聘者 / 活跃度" },
    { key: "skills", label: "技能标签（skills）" },
  ];
  const extraDefs = [
    ["job_id", "job_id"],
    ["salary_source", "salary_source"],
    ["welfare", "welfare（福利）"],
    ["job_labels", "job_labels"],
    ["is_new", "is_new"],
  ];
  for (const [k, label] of extraDefs) {
    if (state.extraCols.has(k)) columns.push({ key: k, label });
  }
  columns.push(
    { key: "star", label: "标星", stickyClass: "col-sticky-right col-sticky-star" },
    { key: "priority", label: "优先级", stickyClass: "col-sticky-right col-sticky-priority" },
    { key: "process_status", label: "处理状态", stickyClass: "col-sticky-right col-sticky-status" },
    { key: "note", label: "备注", stickyClass: "col-sticky-right col-sticky-note" },
  );

  for (const col of columns) {
    const th = document.createElement("th");
    if (col.stickyClass) th.className = col.stickyClass;
    if (col.key === "select") {
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.id = "selectAllCheck";
      cb.title = "全选 / 取消全选当前筛选结果";
      cb.setAttribute("aria-label", "全选当前筛选结果");
      const allSelected = state.filteredRows.length > 0 && state.filteredRows.every(r => state.selectedKeys.has(r.annKey));
      cb.checked = allSelected;
      cb.addEventListener("change", () => {
        if (cb.checked) {
          for (const r of state.filteredRows) state.selectedKeys.add(r.annKey);
        } else {
          for (const r of state.filteredRows) state.selectedKeys.delete(r.annKey);
        }
        renderTable();
        hooks.syncSelectionControls?.();
      });
      th.appendChild(cb);
    } else {
      th.textContent = col.label;
    }
    headRow.appendChild(th);
  }
  thead.appendChild(headRow);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  state.filteredRows.forEach((row, filteredIdx) => {
    const j = row.job;
    const ann = getAnnotation(row.annKey);
    row.annotation = ann;
    const tr = document.createElement("tr");
    if (ann.status === "岗位已关闭") {
      tr.classList.add("row-status-closed");
    }

    // 1. 勾选刷新
    const tdSel = document.createElement("td");
    const selCb = document.createElement("input");
    selCb.type = "checkbox";
    selCb.checked = state.selectedKeys.has(row.annKey);
    selCb.setAttribute("aria-label", `选择 ${j.title || ""}`);
    selCb.addEventListener("click", (e) => e.stopPropagation());
    selCb.addEventListener("change", () => {
      if (selCb.checked) state.selectedKeys.add(row.annKey);
      else state.selectedKeys.delete(row.annKey);
      hooks.syncSelectionControls?.();
      const headerCb = document.getElementById("selectAllCheck");
      if (headerCb) {
        headerCb.checked = state.filteredRows.length > 0 && state.filteredRows.every(r => state.selectedKeys.has(r.annKey));
      }
    });
    tdSel.appendChild(selCb);
    tr.appendChild(tdSel);

    // 2. 有效性评级
    const tdSig = document.createElement("td");
    if (row.signal) {
      const wrap = document.createElement("div");
      wrap.className = "signal-cell";
      const pill = document.createElement("span");
      pill.className = `tier-pill tier-${row.signal.tier}`;
      pill.textContent = `${row.signal.tier} · ${row.signal.score}`;
      const tipLines = [row.signal.tier_label || ""];
      if (Array.isArray(row.signal.positives) && row.signal.positives.length) {
        tipLines.push(`+ ${row.signal.positives.slice(0, 2).join("；")}`);
      }
      if (Array.isArray(row.signal.risks) && row.signal.risks.length) {
        tipLines.push(`! ${row.signal.risks.slice(0, 2).join("；")}`);
      }
      pill.title = tipLines.filter(Boolean).join("\n");
      wrap.appendChild(pill);

      if (Array.isArray(row.signal.flags) && row.signal.flags.length) {
        for (const fcode of row.signal.flags.slice(0, 2)) {
          const fc = document.createElement("span");
          fc.className = "flag-chip";
          fc.textContent = SIGNAL_FLAG_LABELS[fcode] || fcode;
          wrap.appendChild(fc);
        }
      }
      tdSig.appendChild(wrap);
    } else {
      tdSig.textContent = "-";
    }
    tr.appendChild(tdSig);

    // 2.5 离线母版匹配与路由档位
    const tdMatch = document.createElement("td");
    if (row.match) {
      const m = row.match;
      const mWrap = document.createElement("div");
      mWrap.className = "match-cell";
      const badge = document.createElement("span");
      const tier = m.route_tier || "PATCH_REUSE";
      if (tier === "DIRECT_SEND") {
        badge.className = "match-badge match-badge-direct";
        badge.textContent = `${m.score}分 · ${m.best_template}直投`;
      } else if (tier === "PATCH_REUSE") {
        badge.className = "match-badge match-badge-patch";
        badge.textContent = `${m.score}分 · ${m.best_template}微调`;
      } else if (tier === "FULL_TAILOR") {
        badge.className = "match-badge match-badge-full";
        badge.textContent = `${m.score}分 · 需全定制`;
      } else {
        badge.className = "match-badge match-badge-skip";
        const hfCnt = Array.isArray(m.hard_fails) ? m.hard_fails.length : 0;
        badge.textContent = hfCnt ? `${m.score ?? 0}分 · 跳过（${hfCnt}硬伤）` : `${m.score ?? 0}分 · 跳过`;
      }
      const ts = m.template_scores || {};
      const sub = m.sub_scores || {};
      const missStr = Array.isArray(m.missing_keywords) && m.missing_keywords.length
        ? m.missing_keywords.join("、")
        : "无";
      const hfStr = Array.isArray(m.hard_fails) && m.hard_fails.length
        ? m.hard_fails.join("、")
        : "无";
      badge.title = `M1=${ts.M1 ?? "-"} / M2=${ts.M2 ?? "-"} / M3=${ts.M3 ?? "-"} | 原型${sub.archetype ?? 0} + 词覆盖${sub.keywords ?? 0} + 行业${sub.domain ?? 0} | 缺口词: ${missStr} | 硬门槛: ${hfStr}`;
      mWrap.appendChild(badge);
      tdMatch.appendChild(mWrap);
    } else {
      tdMatch.textContent = "-";
    }
    tr.appendChild(tdMatch);

    // 3. 变更状态 / 抓取时间（合并列上下展示）
    const tdDiffScraped = document.createElement("td");
    const diffScrapedWrap = document.createElement("div");
    diffScrapedWrap.className = "diff-scraped-cell";
    diffScrapedWrap.appendChild(makeDiffBadge(row.diff));
    const scrapedLine = document.createElement("span");
    scrapedLine.className = "scraped-time-cell";
    scrapedLine.textContent = row.latestScrapedAt || "-";
    if (row.latestScrapedAt) {
      const srcHint = [row.latestScrapedSource, row.latestScrapedFile].filter(Boolean).join(" · ");
      scrapedLine.title = srcHint ? `${row.latestScrapedAt}（${srcHint}）` : row.latestScrapedAt;
    }
    diffScrapedWrap.appendChild(scrapedLine);
    tdDiffScraped.appendChild(diffScrapedWrap);
    tr.appendChild(tdDiffScraped);

    // 4. 简历文件（点击已生成直接打开最新输出文件夹）
    const tdResume = document.createElement("td");
    const curJobId = rowJobId(row);
    const outInfo = getOutputInfo(curJobId);
    if (outInfo) {
      const resBtn = document.createElement("button");
      resBtn.type = "button";
      resBtn.className = "resume-cell-btn";
      resBtn.textContent = outInfo.count > 1 ? `已生成 · ${outInfo.count}` : "已生成";
      resBtn.title = `最新目录：${outInfo.latest_dir_name}（共 ${outInfo.count} 份，点击打开文件夹）`;
      resBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        openOutputFolderForJob(curJobId);
      });
      tdResume.appendChild(resBtn);
    } else {
      const noneSpan = document.createElement("span");
      noneSpan.className = "resume-cell-none";
      noneSpan.textContent = "无";
      tdResume.appendChild(noneSpan);
    }
    tr.appendChild(tdResume);

    // 5. 岗位名称（点击弹窗）
    const tdTitle = document.createElement("td");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "job-title-btn";
    btn.textContent = j.title || "(未命名岗位)";
    btn.addEventListener("click", () => hooks.openModal?.(filteredIdx));
    tdTitle.appendChild(btn);

    const badges = document.createElement("div");
    badges.className = "title-badges";
    const bJd = document.createElement("span");
    bJd.className = `badge ${row.hasJd ? "badge-jd" : "badge-nojd"}`;
    bJd.textContent = row.hasJd ? "已配对 JD" : "无详情";
    badges.appendChild(bJd);
    if (row.diff) {
      const mm = row.diff.merge_meta;
      if (state.mode === "pool" && mm && mm.seen_count > 1) {
        const bSrc = document.createElement("span");
        bSrc.className = "badge badge-source";
        bSrc.textContent = `出现 ${mm.seen_count} 批`;
        bSrc.title = (mm.source_keywords || []).join(" / ");
        badges.appendChild(bSrc);
      }
    }
    tdTitle.appendChild(badges);
    tr.appendChild(tdTitle);

    // 2. 薪资
    const tdSalary = document.createElement("td");
    const salSpan = document.createElement("span");
    salSpan.className = "salary-text";
    salSpan.textContent = j.salary || "-";
    if (j.salary_source) salSpan.title = `salary_source: ${j.salary_source}`;
    tdSalary.appendChild(salSpan);
    tr.appendChild(tdSalary);

    // 3. 公司名称 + 业务领域标签
    const tdCompany = document.createElement("td");
    const companyNameWrap = document.createElement("div");
    companyNameWrap.className = "company-name-line";
    const companyUrl = safeHttpUrl(j.company_link);
    if (companyUrl) {
      const a = document.createElement("a");
      a.className = "company-link";
      a.href = companyUrl;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.textContent = j.boss_name || "-";
      companyNameWrap.appendChild(a);
    } else {
      companyNameWrap.textContent = j.boss_name || "-";
    }
    tdCompany.appendChild(companyNameWrap);
    if (Array.isArray(row.domainItems) && row.domainItems.length > 0) {
      const domRow = document.createElement("div");
      domRow.className = "domain-tags-row";
      for (const item of row.domainItems) {
        domRow.appendChild(createDomainTagElement(item));
      }
      tdCompany.appendChild(domRow);
    }
    tr.appendChild(tdCompany);

    // 4. 规模 / 融资 / 行业
    const tdCompMeta = document.createElement("td");
    tdCompMeta.textContent = j.company_scale || "-";
    const subMeta = [j.company_stage, j.company_industry].filter(Boolean).join(" · ");
    if (subMeta) {
      const sub = document.createElement("span");
      sub.className = "sub-text";
      sub.textContent = subMeta;
      tdCompMeta.appendChild(sub);
    }
    tr.appendChild(tdCompMeta);

    // 5. 地点
    const tdLoc = document.createElement("td");
    tdLoc.textContent = j.location || "-";
    tr.appendChild(tdLoc);

    // 6. 经验学历
    const tdTags = document.createElement("td");
    tdTags.textContent = j.tags || "-";
    tr.appendChild(tdTags);

    // 7. 招聘者 & 活跃度
    const tdBoss = document.createElement("td");
    tdBoss.appendChild(makeActiveCell(row.resolvedActive));
    if (j.boss_title) {
      const sub = document.createElement("span");
      sub.className = "sub-text";
      sub.textContent = j.boss_title;
      tdBoss.appendChild(sub);
    }
    tr.appendChild(tdBoss);

    // 8. 技能标签
    const tdSkills = document.createElement("td");
    if (row.mergedSkills.length) {
      const wrap = document.createElement("div");
      wrap.className = "tag-list";
      for (const s of row.mergedSkills.slice(0, 8)) {
        const chip = document.createElement("span");
        chip.className = "tag-chip";
        chip.textContent = s;
        wrap.appendChild(chip);
      }
      if (row.mergedSkills.length > 8) {
        const more = document.createElement("span");
        more.className = "tag-chip";
        more.textContent = `+${row.mergedSkills.length - 8}`;
        wrap.appendChild(more);
      }
      tdSkills.appendChild(wrap);
    } else {
      tdSkills.textContent = "-";
    }
    tr.appendChild(tdSkills);

    // 额外可选原始列
    for (const [k] of extraDefs) {
      if (!state.extraCols.has(k)) continue;
      const td = document.createElement("td");
      if (k === "job_id" || k === "salary_source") td.className = "mono-cell";
      const val = j[k];
      if (val === undefined || val === null || val === "") {
        td.textContent = "-";
      } else if (typeof val === "boolean") {
        td.textContent = String(val);
      } else {
        td.textContent = String(val);
      }
      tr.appendChild(td);
    }

    // 右侧固定操作列：标星 / 处理状态 / 备注
    const tdStar = document.createElement("td");
    tdStar.className = "col-sticky-right col-sticky-star";
    const starBtn = document.createElement("button");
    starBtn.type = "button";
    starBtn.className = `star-btn${ann.starred ? " starred" : ""}`;
    starBtn.textContent = ann.starred ? "★" : "☆";
    starBtn.title = ann.starred ? "取消标星" : "标星收藏";
    starBtn.setAttribute("aria-label", ann.starred ? "取消标星" : "标星收藏");
    starBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      saveAnnotationPatch(row, { starred: !ann.starred });
    });
    tdStar.appendChild(starBtn);
    tr.appendChild(tdStar);

    const tdPriority = document.createElement("td");
    tdPriority.className = "col-sticky-right col-sticky-priority";
    const prioSel = document.createElement("select");
    prioSel.className = `priority-select ${priorityClassName(ann.priority)}`;
    prioSel.setAttribute("aria-label", "优先级");
    for (const pv of PRIORITY_VALUES) {
      const opt = document.createElement("option");
      opt.value = pv;
      opt.textContent = pv;
      prioSel.appendChild(opt);
    }
    prioSel.value = ann.priority || "";
    prioSel.addEventListener("click", (e) => e.stopPropagation());
    prioSel.addEventListener("change", () => {
      saveAnnotationPatch(row, { priority: prioSel.value });
    });
    tdPriority.appendChild(prioSel);
    tr.appendChild(tdPriority);

    const tdStatus = document.createElement("td");
    tdStatus.className = "col-sticky-right col-sticky-status";
    const statusSel = document.createElement("select");
    statusSel.className = `status-select ${statusClassName(ann.status)}`;
    statusSel.setAttribute("aria-label", "处理状态");
    for (const st of PROCESS_STATUS_VALUES) {
      const opt = document.createElement("option");
      opt.value = st;
      opt.textContent = st;
      statusSel.appendChild(opt);
    }
    statusSel.value = ann.status;
    statusSel.addEventListener("click", (e) => e.stopPropagation());
    statusSel.addEventListener("change", () => {
      saveAnnotationPatch(row, { status: statusSel.value });
    });
    tdStatus.appendChild(statusSel);
    tr.appendChild(tdStatus);

    const tdNote = document.createElement("td");
    tdNote.className = "col-sticky-right col-sticky-note";
    const noteBtn = document.createElement("button");
    noteBtn.type = "button";
    noteBtn.className = `note-cell-btn${ann.note ? " has-note" : ""}`;
    noteBtn.textContent = ann.note ? ann.note : "+ 备注";
    noteBtn.title = ann.note ? ann.note : "点击添加人工备注";
    noteBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      hooks.openNoteModal?.(row);
    });
    tdNote.appendChild(noteBtn);
    tr.appendChild(tdNote);

    tbody.appendChild(tr);
  });

  table.appendChild(tbody);
  el.tableContainer.appendChild(table);
  el.tableContainer.scrollLeft = prevScrollLeft;
}
