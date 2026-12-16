import { fetchInterviewMasters, fetchJobArtifacts, openMasterFolder, preloadMasterGreetings, saveAnnotationPatch } from "./api.js";
import {
  MATCH_TEMPLATE_LABELS,
  MATCH_TIER_LABELS,
  MODULE_SHORT_LABELS,
  PERSONA_LABELS,
  priorityClassName,
  safeHttpUrl,
  splitTags,
  statusClassName,
} from "./constants.js";
import { renderModalOutputTab, renderSafeMarkdown } from "./modal-artifacts.js";
import { openMasterGreetingModal, openNoteModal, renderInterviewLibraryContent } from "./modals-action.js";
import {
  copyTextWithFallback,
  createDomainTagElement,
  el,
  getAnnotation,
  getOutputInfo,
  rowJobId,
  showToast,
  state,
} from "./state.js";
import { makeActiveCell, makeDiffBadge } from "./table.js";

export function syncModalAnnotationControls(row) {
  if (!row) return;
  const ann = getAnnotation(row.annKey);
  row.annotation = ann;
  el.modalStarBtn.textContent = ann.starred ? "★ 已标星" : "☆ 标星";
  el.modalStarBtn.classList.toggle("btn-star-active", ann.starred);
  el.modalPrioritySelect.value = ann.priority || "";
  el.modalPrioritySelect.className = `priority-select modal-priority-select ${priorityClassName(ann.priority)}`;
  el.modalStatusSelect.value = ann.status;
  el.modalStatusSelect.className = `status-select ${statusClassName(ann.status)}`;
  if (el.modalJumpNote) {
    const hasNote = Boolean(ann.note);
    el.modalJumpNote.classList.toggle("has-note", hasNote);
    el.modalJumpNote.title = hasNote ? "定位到我的备注（已有备注）" : "定位到我的备注";
  }
  const noteCard = document.getElementById("modalNoteCard");
  if (noteCard) {
    renderModalNoteCardContent(noteCard, row);
  }
}

export function renderHighlightedText(container, text, query) {
  container.textContent = "";
  if (!query) {
    container.textContent = text;
    return;
  }
  const lowerText = text.toLowerCase();
  const lowerQuery = query.toLowerCase();
  let cursor = 0;
  let pos = lowerText.indexOf(lowerQuery, cursor);
  while (pos !== -1) {
    if (pos > cursor) {
      container.appendChild(document.createTextNode(text.slice(cursor, pos)));
    }
    const mark = document.createElement("mark");
    mark.className = "hl";
    mark.textContent = text.slice(pos, pos + query.length);
    container.appendChild(mark);
    cursor = pos + query.length;
    pos = lowerText.indexOf(lowerQuery, cursor);
  }
  if (cursor < text.length) {
    container.appendChild(document.createTextNode(text.slice(cursor)));
  }
}

export function buildRawKeyValueTable(obj) {
  const table = document.createElement("table");
  table.className = "raw-table";
  const tbody = document.createElement("tbody");
  for (const [key, value] of Object.entries(obj || {})) {
    const tr = document.createElement("tr");
    const th = document.createElement("th");
    th.textContent = key;
    const td = document.createElement("td");
    if (value === null || value === undefined) {
      td.textContent = "null";
    } else if (typeof value === "object") {
      td.textContent = JSON.stringify(value, null, 2);
    } else {
      td.textContent = String(value);
    }
    tr.append(th, td);
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
  return table;
}

export function syncModalTabsUI(row) {
  const outInfo = getOutputInfo(rowJobId(row));
  const hasGreeting = Boolean(outInfo && outInfo.has_greeting);
  const hasAnalysis = Boolean(outInfo && (outInfo.has_match_analysis || outInfo.has_patch_note));
  if (el.modalTabGreeting) {
    el.modalTabGreeting.hidden = !hasGreeting;
    el.modalTabGreeting.disabled = !hasGreeting;
    el.modalTabGreeting.title = hasGreeting
      ? `查看最新打招呼话术（${outInfo.latest_dir_name}）`
      : "暂无已生成的打招呼话术";
  }
  if (el.modalTabAnalysis) {
    el.modalTabAnalysis.hidden = !hasAnalysis;
    el.modalTabAnalysis.disabled = !hasAnalysis;
    el.modalTabAnalysis.title = hasAnalysis
      ? `查看最新匹配分析与面试稿（${outInfo.latest_dir_name}）`
      : "暂无已生成的匹配分析与面试稿";
  }

  if (
    (state.activeModalTab === "greeting" && !hasGreeting)
    || (state.activeModalTab === "analysis" && !hasAnalysis)
  ) {
    state.activeModalTab = "jd";
  }
  const hasInterviewPrep = Boolean(outInfo && outInfo.has_interview_prep);
  if (el.modalTabInterview) {
    el.modalTabInterview.textContent = hasInterviewPrep ? "面试准备 · 有" : "面试准备";
    el.modalTabInterview.title = hasInterviewPrep
      ? `查看本岗考前定制面试准备稿（${outInfo.latest_dir_name}）`
      : "查看对应画像通用自我介绍母版，或复制考前微调指令";
  }
  const d = (row && row.detail) || {};
  const hasCompanyIntro = Boolean(String(d.company_intro || "").trim());
  if (el.modalTabCompany) {
    el.modalTabCompany.textContent = hasCompanyIntro ? "公司介绍 · 有" : "公司介绍";
    el.modalTabCompany.title = hasCompanyIntro
      ? "查看公司工商信息、办公地址与公司介绍"
      : "查看公司基本信息（暂未收录公司介绍正文）";
  }
  const pairs = [
    ["jd", el.modalTabJd],
    ["company", el.modalTabCompany],
    ["greeting", el.modalTabGreeting],
    ["analysis", el.modalTabAnalysis],
    ["interview", el.modalTabInterview],
  ];
  for (const [key, btn] of pairs) {
    if (!btn) continue;
    const isActive = state.activeModalTab === key;
    btn.classList.toggle("active", isActive);
    btn.setAttribute("aria-selected", String(isActive));
  }

  if (el.modalJumpMatch) {
    if (row && row.match) {
      const m = row.match;
      const bestCode = String(m.best_template || "").trim().toUpperCase();
      el.modalJumpMatch.textContent = !bestCode || bestCode === "NONE"
        ? `匹配 ${m.score} 分`
        : `匹配 ${m.score} 分 · ${bestCode}`;
      el.modalJumpMatch.className = `modal-tab modal-tab-jump modal-tab-match match-tier-${m.route_tier || "SKIP"}`;
      el.modalJumpMatch.title = `定位到离线匹配诊断（${m.route_label || ""}）`;
    } else {
      el.modalJumpMatch.textContent = "匹配诊断";
      el.modalJumpMatch.className = "modal-tab modal-tab-jump modal-tab-match";
      el.modalJumpMatch.title = "定位到离线匹配诊断";
    }
  }
  if (el.modalJumpSignal) {
    if (row && row.signal) {
      el.modalJumpSignal.textContent = `有效性 ${row.signal.tier} · ${row.signal.score}`;
      el.modalJumpSignal.className = `modal-tab modal-tab-jump modal-tab-signal tier-${row.signal.tier}`;
      el.modalJumpSignal.title = `定位到岗位有效性诊断（${row.signal.tier_label || row.signal.tier + "级"}）`;
    } else {
      el.modalJumpSignal.textContent = "有效性诊断";
      el.modalJumpSignal.className = "modal-tab modal-tab-jump modal-tab-signal";
      el.modalJumpSignal.title = "定位到岗位有效性诊断";
    }
  }
  if (el.modalJumpNote) {
    const hasNote = Boolean(row && getAnnotation(row.annKey).note);
    el.modalJumpNote.textContent = "备注";
    el.modalJumpNote.classList.toggle("has-note", hasNote);
    el.modalJumpNote.title = hasNote ? "定位到我的备注（已有备注）" : "定位到我的备注";
  }
}

export function renderActiveModalTab(options = {}) {
  const row = state.filteredRows[state.activeModalIndex];
  if (!row) return;
  syncModalTabsUI(row);
  if (state.activeModalTab === "jd") {
    renderModalJdBody(row);
  } else if (state.activeModalTab === "company") {
    renderModalCompanyBody(row);
  } else if (state.activeModalTab === "greeting") {
    renderModalOutputTab("greeting", row);
  } else if (state.activeModalTab === "analysis") {
    renderModalOutputTab("analysis", row);
  } else if (state.activeModalTab === "interview") {
    renderModalInterviewBody(row);
  }
  if (!options.skipScrollReset) {
    el.modalBody.scrollTop = 0;
  }
}

export async function renderModalInterviewBody(row) {
  el.modalBody.textContent = "";
  const jid = rowJobId(row);
  const outInfo = getOutputInfo(jid);
  const m = (row && row.match) || {};
  const personaCode = String((m.persona && m.persona.primary) || "A").toUpperCase();
  const validPersona = ["A", "B", "C"].includes(personaCode) ? personaCode : "A";

  if (outInfo && outInfo.has_interview_prep) {
    const mdMount = document.createElement("div");
    mdMount.className = "interview-prep-mount interview-card";
    mdMount.textContent = "正在读取 interview_prep.md...";
    el.modalBody.appendChild(mdMount);
    try {
      const data = await fetchJobArtifacts(jid, outInfo.latest_dir_name);
      const prepMd = String((data && data.interview_prep) || "").trim();
      if (prepMd) {
        renderSafeMarkdown(mdMount, prepMd);
      } else {
        mdMount.remove();
      }
    } catch (err) {
      mdMount.textContent = err.message || "读取 interview_prep.md 失败";
    }
  }

  // 直接置顶内嵌【A / B / C / 防御卡】次级 Tab 与平铺内容，默认高亮选中最匹配画像
  const libWrap = document.createElement("div");
  libWrap.id = "modalInterviewEmbeddedLib";
  libWrap.className = "interview-embedded-lib interview-intro-body";
  libWrap.dataset.recommendedPersona = validPersona;
  libWrap.dataset.jobId = jid || "";
  libWrap.textContent = "正在加载面试自我介绍与追问弹药库...";
  el.modalBody.appendChild(libWrap);

  state.activeInterviewPersona = validPersona;
  state.editingCustomIntroKey = "";

  try {
    await fetchInterviewMasters();
    renderInterviewLibraryContent(libWrap, {
      recommendedPersona: validPersona,
      includeTabs: true,
      jobId: jid,
    });
  } catch (err) {
    libWrap.textContent = err.message || "加载面试自我介绍母版失败";
  }
}

export function renderModalCompanyBody(row) {
  el.modalBody.textContent = "";
  const j = (row && row.job) || {};
  const d = (row && row.detail) || {};

  const companyName = String(d.company_full_name || j.boss_name || d.company || "").trim() || "未标注企业名称";
  const shortName = String(j.boss_name || d.company || "").trim();
  const established = String(d.established_date || "").trim();
  const capital = String(d.registered_capital || "").trim();
  const workAddress = String(d.work_address || "").trim();
  const intro = String(d.company_intro || "").trim();

  const infoCard = document.createElement("div");
  infoCard.className = "company-info-card";

  const infoHead = document.createElement("div");
  infoHead.className = "company-card-head";
  const headTitle = document.createElement("div");
  headTitle.className = "company-card-title";
  headTitle.textContent = "公司工商与办公信息";
  infoHead.appendChild(headTitle);
  const compUrl = safeHttpUrl(j.company_link);
  if (compUrl) {
    const link = document.createElement("a");
    link.className = "btn btn-sm";
    link.href = compUrl;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = "打开 BOSS 公司页";
    infoHead.appendChild(link);
  }
  infoCard.appendChild(infoHead);

  const grid = document.createElement("div");
  grid.className = "company-info-grid";
  const fields = [
    ["企业名称", shortName && companyName !== shortName ? `${companyName}（${shortName}）` : companyName],
    ["所属行业", String(j.company_industry || "").trim() || "未标注"],
    ["成立日期", established || "暂未收录"],
    ["注册资金", capital || "暂未收录"],
    ["人员规模", String(j.company_scale || "").trim() || "未标注"],
    ["融资阶段", String(j.company_stage || "").trim() || "未标注"],
  ];
  for (const [label, val] of fields) {
    const cell = document.createElement("div");
    cell.className = "company-info-cell";
    const kEl = document.createElement("span");
    kEl.className = "company-info-key";
    kEl.textContent = label;
    const vEl = document.createElement("span");
    vEl.className = "company-info-val";
    vEl.textContent = val;
    cell.append(kEl, vEl);
    grid.appendChild(cell);
  }
  infoCard.appendChild(grid);

  const addrRow = document.createElement("div");
  addrRow.className = "company-address-row";
  const addrLeft = document.createElement("div");
  addrLeft.className = "company-address-text";
  const addrKey = document.createElement("span");
  addrKey.className = "company-info-key";
  addrKey.textContent = "办公地址：";
  const addrVal = document.createElement("span");
  addrVal.className = "company-info-val";
  addrVal.textContent = workAddress || String(j.location || d.location || "").trim() || "暂未收录";
  addrLeft.append(addrKey, addrVal);
  addrRow.appendChild(addrLeft);

  if (workAddress) {
    const copyAddrBtn = document.createElement("button");
    copyAddrBtn.type = "button";
    copyAddrBtn.className = "btn btn-sm";
    copyAddrBtn.textContent = "复制地址";
    copyAddrBtn.addEventListener("click", () => copyTextWithFallback(workAddress, "已复制办公地址"));
    addrRow.appendChild(copyAddrBtn);
  }
  infoCard.appendChild(addrRow);
  el.modalBody.appendChild(infoCard);

  const introCard = document.createElement("div");
  introCard.className = "company-intro-card";
  const introHead = document.createElement("div");
  introHead.className = "company-card-head";
  const introTitle = document.createElement("div");
  introTitle.className = "company-card-title";
  introTitle.textContent = intro ? `公司介绍（${intro.length} 字）` : "公司介绍";
  introHead.appendChild(introTitle);
  if (intro) {
    const copyIntroBtn = document.createElement("button");
    copyIntroBtn.type = "button";
    copyIntroBtn.className = "btn btn-sm";
    copyIntroBtn.textContent = "复制公司介绍";
    copyIntroBtn.addEventListener("click", () => copyTextWithFallback(intro, "已复制公司介绍"));
    introHead.appendChild(copyIntroBtn);
  }
  introCard.appendChild(introHead);

  if (intro) {
    const introBody = document.createElement("div");
    introBody.className = "company-intro-body";
    introBody.textContent = intro;
    introCard.appendChild(introBody);
  } else {
    const empty = document.createElement("div");
    empty.className = "jd-missing";
    empty.textContent = "该岗位暂未收录公司介绍正文（可在 BOSS 独立详情页点击插件「保存到本地池 / 更新本地池」自动补齐，且与 JD 评分严格隔离）。";
    introCard.appendChild(empty);
  }
  el.modalBody.appendChild(introCard);
}

export function jumpToModalJdSection(sectionId) {
  const row = state.filteredRows[state.activeModalIndex];
  if (!row) return;
  if (state.activeModalTab !== "jd") {
    state.activeModalTab = "jd";
    renderActiveModalTab({ skipScrollReset: true });
  }
  const target = document.getElementById(sectionId);
  if (!target) return;
  const bodyRect = el.modalBody.getBoundingClientRect();
  const targetRect = target.getBoundingClientRect();
  const nextTop = Math.max(0, el.modalBody.scrollTop + (targetRect.top - bodyRect.top) - 12);
  el.modalBody.scrollTo({ top: nextTop, behavior: "smooth" });
  target.classList.remove("modal-section-flash");
  void target.offsetWidth;
  target.classList.add("modal-section-flash");
}

export function openModal(filteredIdx) {
  if (filteredIdx < 0 || filteredIdx >= state.filteredRows.length) return;
  state.activeModalIndex = filteredIdx;
  const row = state.filteredRows[filteredIdx];
  const j = row.job;
  const d = row.detail;

  // 标题与业务领域标签
  el.modalTitle.textContent = "";
  el.modalTitle.appendChild(document.createTextNode(j.title || "(未命名岗位)"));
  el.modalDomainTags.textContent = "";
  for (const item of (row.domainItems || [])) {
    el.modalDomainTags.appendChild(createDomainTagElement(item));
  }

  // 公司名称（大字号醒目区分，固定最多约10字宽度，hover 显示全称）
  el.modalCompanyRow.textContent = "";
  const companyName = String(j.boss_name || (d && d.company) || "").trim();
  if (companyName) {
    const companyUrl = safeHttpUrl(j.company_link);
    const compEl = document.createElement(companyUrl ? "a" : "span");
    compEl.className = "modal-company-name";
    compEl.textContent = companyName;
    compEl.title = companyUrl ? `${companyName}（点击打开公司主页）` : companyName;
    if (companyUrl) {
      compEl.href = companyUrl;
      compEl.target = "_blank";
      compEl.rel = "noopener noreferrer";
    }
    el.modalCompanyRow.appendChild(compEl);
    el.modalCompanyRow.style.display = "inline-flex";
  } else {
    el.modalCompanyRow.style.display = "none";
  }

  // 薪资行
  el.modalSalaryLine.textContent = "";
  const sal = document.createElement("span");
  sal.className = "modal-salary";
  sal.textContent = j.salary || (d && d.salary) || "薪资未标注";
  el.modalSalaryLine.appendChild(sal);
  if (j.salary_source) {
    const src = document.createElement("span");
    src.className = "badge badge-nojd";
    src.textContent = `salary_source: ${j.salary_source}`;
    el.modalSalaryLine.appendChild(src);
  }
  el.modalSalaryLine.appendChild(makeActiveCell(row.resolvedActive));
  el.modalSalaryLine.appendChild(makeDiffBadge(row.diff));
  const scrapedPill = document.createElement("span");
  scrapedPill.className = "scraped-time-pill";
  scrapedPill.textContent = `抓取：${row.latestScrapedAt || "-"}`;
  if (row.latestScrapedAt) {
    const srcInfo = [row.latestScrapedSource, row.latestScrapedFile].filter(Boolean).join(" · ");
    scrapedPill.title = srcInfo ? `最新获取时间：${row.latestScrapedAt}（${srcInfo}）` : `最新获取时间：${row.latestScrapedAt}`;
  }
  el.modalSalaryLine.appendChild(scrapedPill);
  const modalJobId = String(j.job_id || (d && d.job_id) || "").trim();
  if (modalJobId) {
    const jobIdPill = document.createElement("span");
    jobIdPill.className = "job-id-pill";
    jobIdPill.textContent = `ID: ${modalJobId}`;
    jobIdPill.title = `岗位唯一标识 job_id：${modalJobId}`;
    el.modalSalaryLine.appendChild(jobIdPill);
  }

  // 元信息胶囊
  el.modalMetaChips.textContent = "";
  const metaParts = [
    j.company_scale,
    j.company_stage,
    j.company_industry,
    j.location || (d && d.location),
    (d && d.tags_list) || j.tags,
    j.boss_title ? `招聘者：${j.boss_title}` : "",
  ].filter(Boolean);
  for (const text of metaParts) {
    const chip = document.createElement("span");
    chip.className = "meta-chip";
    chip.textContent = text;
    el.modalMetaChips.appendChild(chip);
  }

  // 工具栏状态与【简历文件】按钮
  el.prevJobBtn.disabled = filteredIdx <= 0;
  el.nextJobBtn.disabled = filteredIdx >= state.filteredRows.length - 1;
  el.modalIndexText.textContent = `${filteredIdx + 1} / ${state.filteredRows.length}`;
  el.copyJobIdBtn.disabled = !modalJobId;
  el.copyJdBtn.disabled = !row.hasJd;

  const outInfo = getOutputInfo(modalJobId);
  el.modalOutputFolderBtn.disabled = !outInfo;
  el.modalOutputFolderBtn.classList.toggle("has-output", Boolean(outInfo));
  if (outInfo) {
    el.modalOutputFolderBtn.textContent = outInfo.count > 1 ? `简历文件 · ${outInfo.count}` : "简历文件：已生成";
    el.modalOutputFolderBtn.title = `最新目录：${outInfo.latest_dir_name}（点击打开文件夹）`;
  } else {
    el.modalOutputFolderBtn.textContent = "简历文件：无";
    el.modalOutputFolderBtn.title = "该岗位暂无已生成的简历文件夹";
  }
  syncModalAnnotationControls(row);

  const jobUrl = safeHttpUrl(j.job_link || (d && (d.job_link || d.link)));
  if (jobUrl) {
    el.openBossLink.href = jobUrl;
    el.openBossLink.style.display = "inline-flex";
  } else {
    el.openBossLink.style.display = "none";
  }

  state.activeModalTab = "jd";
  renderActiveModalTab();
  el.detailModal.classList.add("open");
  document.body.classList.add("modal-open");
}

export function renderModalMatchCardContent(container, row) {
  container.textContent = "";
  const m = row && row.match;
  if (!m) {
    const note = document.createElement("div");
    note.className = "jd-missing";
    note.textContent = "离线导入模式下暂未生成母版匹配诊断（通过 job_viewer.py 本地服务加载可查看完整评分与一键指令）。";
    container.appendChild(note);
    return;
  }

  const card = document.createElement("div");
  card.className = "match-card";

  const head = document.createElement("div");
  head.className = "match-card-head";
  const titleWrap = document.createElement("div");
  titleWrap.className = "signal-card-title";
  titleWrap.appendChild(document.createTextNode("离线匹配诊断卡"));

  const tier = m.route_tier || "PATCH_REUSE";
  const badgeCls = tier === "DIRECT_SEND"
    ? "match-badge-direct"
    : (tier === "PATCH_REUSE" ? "match-badge-patch" : (tier === "FULL_TAILOR" ? "match-badge-full" : "match-badge-skip"));
  const badge = document.createElement("span");
  badge.className = `match-badge ${badgeCls}`;
  badge.textContent = `${m.score ?? 0}分 · ${m.route_label || MATCH_TIER_LABELS[tier] || tier}`;
  titleWrap.appendChild(badge);

  const bestCode = String(m.best_template || "").trim().toUpperCase();
  const bestDisplay = bestCode && bestCode !== "NONE"
    ? bestCode
    : (m.best_template_label || MATCH_TEMPLATE_LABELS.NONE || "无合适母版");
  const tplLabel = document.createElement("span");
  tplLabel.className = "match-rec-template";
  tplLabel.textContent = `推荐母版：${bestDisplay}`;
  tplLabel.title = m.best_template_label || MATCH_TEMPLATE_LABELS[bestCode] || bestDisplay;
  titleWrap.appendChild(tplLabel);
  head.appendChild(titleWrap);

  const cmdBar = document.createElement("div");
  cmdBar.className = "match-cmd-bar";
  const jid = rowJobId(row);
  if (jid) {
    const patchBtn = document.createElement("button");
    patchBtn.type = "button";
    patchBtn.className = "btn btn-sm btn-primary";
    patchBtn.textContent = "复制微调指令";
    patchBtn.addEventListener("click", () => {
      const baseArg = m.recommended_base ? ` --base "${m.recommended_base}"` : "";
      copyTextWithFallback(`微调简历 ${jid}${baseArg}`, `已复制微调指令（${jid.slice(0, 8)}）`);
    });
    cmdBar.appendChild(patchBtn);

    const fullBtn = document.createElement("button");
    fullBtn.type = "button";
    fullBtn.className = "btn btn-sm";
    fullBtn.textContent = "复制全定制指令";
    fullBtn.addEventListener("click", () => {
      copyTextWithFallback(`定制简历 ${jid}`, `已复制全定制指令（${jid.slice(0, 8)}）`);
    });
    cmdBar.appendChild(fullBtn);

    if (tier === "DIRECT_SEND") {
      const greetBtn = document.createElement("button");
      greetBtn.type = "button";
      greetBtn.className = "btn btn-sm";
      greetBtn.textContent = "复制招呼语指令";
      greetBtn.title = `建议直接上传 ${m.best_template} 母版 PDF，仅生成破冰招呼语`;
      greetBtn.addEventListener("click", () => {
        copyTextWithFallback(`仅生成招呼语 ${jid}`, `已复制招呼语指令（推荐直投 ${m.best_template} 母版）`);
      });
      cmdBar.appendChild(greetBtn);
    }
  }
  head.appendChild(cmdBar);
  card.appendChild(head);

  if (m.reason) {
    const reasonEl = document.createElement("div");
    reasonEl.className = "match-reason-line";
    reasonEl.textContent = m.reason;
    card.appendChild(reasonEl);
  }

  const tplScores = m.template_scores || {};
  const sub = m.sub_scores || {};
  const fit = m.fit_scores || null;
  const persona = m.persona || null;
  const liveTplLabels = (state.masterGreetingsData && state.masterGreetingsData.template_labels) || MATCH_TEMPLATE_LABELS;

  if (persona && persona.primary) {
    const pBar = document.createElement("div");
    pBar.className = "match-persona-bar";

    const pLeft = document.createElement("div");
    pLeft.className = "match-persona-chips";

    const probs = persona.probs || {};
    const p1 = persona.primary;
    const p2 = persona.secondary;
    const p1Pct = typeof probs[p1] === "number" ? `${Math.round(probs[p1] * 100)}%` : "";
    const mainChip = document.createElement("span");
    mainChip.className = `match-persona-pill is-persona-${p1}`;
    if (persona.override) {
      mainChip.textContent = `画像：${PERSONA_LABELS[p1] || p1}（人工锁定）`;
    } else if (persona.mode === "hybrid" && p2) {
      const p2Pct = typeof probs[p2] === "number" ? `${Math.round(probs[p2] * 100)}%` : "";
      mainChip.textContent = `混合画像：${p1}+${p2}（${p1Pct}/${p2Pct}）`;
    } else if (persona.mode === "generic") {
      mainChip.textContent = `泛信号兜底：${PERSONA_LABELS[p1] || p1}`;
    } else {
      mainChip.textContent = `画像：${PERSONA_LABELS[p1] || p1}${p1Pct ? " · " + p1Pct : ""}`;
    }
    mainChip.title = `Stage 1 概率分布：A=${Math.round((probs.A || 0) * 100)}% / B=${Math.round((probs.B || 0) * 100)}% / C=${Math.round((probs.C || 0) * 100)}%`;
    pLeft.appendChild(mainChip);

    if (persona.b_subtype && (p1 === "B" || p2 === "B")) {
      const bTag = document.createElement("span");
      bTag.className = "match-module-pill";
      bTag.textContent = persona.b_subtype === "vertical_deep" ? "B类·行业纵深" : "B类·通用SaaS";
      pLeft.appendChild(bTag);
    }

    for (const mod of (persona.patchable_modules || [])) {
      const mTag = document.createElement("span");
      mTag.className = "match-module-pill is-patchable";
      mTag.textContent = `可补模块：${MODULE_SHORT_LABELS[mod] || mod}`;
      pLeft.appendChild(mTag);
    }
    for (const umod of (persona.unpatchable_modules || [])) {
      const uTag = document.createElement("span");
      uTag.className = "match-module-pill is-unpatchable";
      uTag.textContent = `硬缺口：${MODULE_SHORT_LABELS[umod] || umod}`;
      pLeft.appendChild(uTag);
    }
    if (Array.isArray(persona.evidence) && persona.evidence.length) {
      const evSpan = document.createElement("span");
      evSpan.className = "match-evidence-text";
      evSpan.textContent = `依据：${persona.evidence.slice(0, 2).join(" / ")}`;
      pLeft.appendChild(evSpan);
    }
    pBar.appendChild(pLeft);

    if (row && row.annKey) {
      const ann = getAnnotation(row.annKey);
      const ctrlWrap = document.createElement("div");
      ctrlWrap.className = "match-persona-controls";

      const poSelect = document.createElement("select");
      poSelect.className = "filter-select match-inline-select";
      poSelect.title = "人工纠正该岗位的目标画像归属（用于校准逻辑回归与重路由）";
      for (const [val, text] of [
        ["", "画像：自动判定"],
        ["A", "纠偏 → A·企业平台提效"],
        ["B", "纠偏 → B·行业垂直落地"],
        ["C", "纠偏 → C·C端与AIGC"],
      ]) {
        const opt = document.createElement("option");
        opt.value = val;
        opt.textContent = text;
        poSelect.appendChild(opt);
      }
      poSelect.value = ann.persona_override || "";
      poSelect.addEventListener("change", async () => {
        const nextPo = poSelect.value;
        const ok = await saveAnnotationPatch(
          row,
          { persona_override: nextPo },
          nextPo ? `已将岗位画像锁定为 ${nextPo}` : "已恢复自动画像判定"
        );
        if (ok && m.persona) {
          m.persona.override = nextPo;
          if (nextPo) {
            m.persona.primary = nextPo;
            m.persona.mode = "single";
            const poToTpl = { A: "M1", B: "M2", C: "M3" };
            if (m.route_tier !== "SKIP" && poToTpl[nextPo]) {
              m.best_template = poToTpl[nextPo];
              m.best_template_label = liveTplLabels[m.best_template] || m.best_template;
              row.matchTemplate = m.best_template;
            }
          }
          renderModalMatchCardContent(container, row);
          syncModalTabsUI(row);
        }
      });

      const atSelect = document.createElement("select");
      atSelect.className = "filter-select match-inline-select";
      atSelect.title = "记录实际投递所用母版或定制方式，用于统计各画像×母版的回复/约面率";
      for (const [val, text] of [
        ["", "实投简历：未记录"],
        ["M1", "实投：M1 母版"],
        ["M2", "实投：M2 母版"],
        ["M3", "实投：M3 母版"],
        ["PATCH", "实投：Patch 微调"],
        ["FULL", "实投：全量定制"],
      ]) {
        const opt = document.createElement("option");
        opt.value = val;
        opt.textContent = text;
        atSelect.appendChild(opt);
      }
      atSelect.value = ann.applied_template || "";
      atSelect.addEventListener("change", () => {
        saveAnnotationPatch(
          row,
          { applied_template: atSelect.value },
          atSelect.value ? `已记录实投方式：${atSelect.value}` : "已清空实投记录"
        );
      });

      ctrlWrap.append(poSelect, atSelect);
      pBar.appendChild(ctrlWrap);
    }
    card.appendChild(pBar);
  }

  const tplGrid = document.createElement("div");
  tplGrid.className = "match-tpl-grid";
  for (const tid of ["M1", "M2", "M3"]) {
    const pill = document.createElement("button");
    pill.type = "button";
    const isBest = m.best_template === tid;
    const lblText = liveTplLabels[tid] || tid;
    pill.className = `match-tpl-pill match-tpl-btn${isBest ? " is-best" : ""}`;
    pill.title = `点击打开母版文件夹（${lblText}）`;
    const nameSpan = document.createElement("span");
    nameSpan.textContent = lblText;
    const valSpan = document.createElement("strong");
    valSpan.textContent = `${tplScores[tid] ?? "-"} 分`;
    pill.append(nameSpan, valSpan);
    pill.addEventListener("click", () => openMasterFolder(tid));
    tplGrid.appendChild(pill);
  }
  const dimPill = document.createElement("div");
  dimPill.className = "match-tpl-pill match-dim-pill";
  if (fit) {
    dimPill.textContent = `维度：词覆盖 ${fit.F1_coverage ?? 0}/45 · 模块 ${fit.F2_modules ?? 0}/25 · 亲和 ${fit.F3_affinity ?? 0}/30 · 惩罚 ${fit.F4_penalty ?? 0}`;
  } else {
    dimPill.textContent = `维度：原型 ${sub.archetype ?? 0}/40 · 词覆盖 ${sub.keywords ?? 0}/30 · 行业 ${sub.domain ?? 0}/20 · 惩罚 ${sub.penalty ?? 0}`;
  }
  tplGrid.appendChild(dimPill);
  card.appendChild(tplGrid);

  if (Array.isArray(m.hard_fails) && m.hard_fails.length) {
    const hfBar = document.createElement("div");
    hfBar.className = "match-hardfail-bar";
    hfBar.textContent = `Hard Fail 预警：${m.hard_fails.join(" · ")}`;
    card.appendChild(hfBar);
  }

  const detailMeta = document.createElement("div");
  detailMeta.className = "match-detail-meta";
  const missList = Array.isArray(m.missing_keywords) ? m.missing_keywords : [];
  const fbList = Array.isArray(m.forbidden_hits) ? m.forbidden_hits : [];
  const missSpan = document.createElement("span");
  missSpan.textContent = `合法缺口词：${missList.length ? missList.join("、") : "无（核心词全覆盖）"}`;
  detailMeta.appendChild(missSpan);

  const fbSpan = document.createElement("span");
  fbSpan.textContent = `Forbidden 隔离提醒：${fbList.length ? fbList.join("、") : "无"}`;
  detailMeta.appendChild(fbSpan);

  const srcLabels = { master: "固定母版", history: "历史已过审成稿", cold_start: "冷启动原型兜底" };
  const baseSpan = document.createElement("span");
  baseSpan.className = "match-base-path";
  const srcText = srcLabels[m.recommended_base_source] || m.recommended_base_source || "兜底";
  baseSpan.textContent = `复用底稿(${srcText})：${m.recommended_base || "母版尚未生成（将按原型冷启动兜底）"}`;
  detailMeta.appendChild(baseSpan);

  if (tier === "DIRECT_SEND" && m.best_template && m.best_template !== "NONE") {
    const directTip = document.createElement("span");
    directTip.className = "match-direct-tip";
    directTip.textContent = `建议直接上传 ${m.best_template} 母版 PDF，无需重写整份简历`;
    detailMeta.appendChild(directTip);
  }

  card.appendChild(detailMeta);

  const greetingBar = document.createElement("div");
  greetingBar.className = "match-greeting-bar";

  const greetingLeft = document.createElement("div");
  greetingLeft.className = "match-greeting-group";
  const greetingLabel = document.createElement("span");
  greetingLabel.className = "match-greeting-label";
  greetingLabel.textContent = "母版通用话术：";
  greetingLeft.appendChild(greetingLabel);

  const tplKeys = Object.keys(MATCH_TEMPLATE_LABELS).filter(k => k !== "NONE");
  for (const tid of tplKeys) {
    const gBtn = document.createElement("button");
    gBtn.type = "button";
    const isBest = m.best_template === tid;
    gBtn.className = `btn btn-sm match-greeting-btn${isBest ? " is-best" : ""}`;
    gBtn.title = `点击查看并复制 ${MATCH_TEMPLATE_LABELS[tid] || tid} 通用打招呼话术`;

    const txtSpan = document.createElement("span");
    txtSpan.textContent = `${tid} 招呼语`;
    gBtn.appendChild(txtSpan);
    if (isBest) {
      const recTag = document.createElement("span");
      recTag.className = "match-greeting-rec-tag";
      recTag.textContent = "推荐";
      gBtn.appendChild(recTag);
    }
    gBtn.addEventListener("click", () => openMasterGreetingModal(tid, row));
    greetingLeft.appendChild(gBtn);
  }
  greetingBar.appendChild(greetingLeft);

  const customRight = document.createElement("div");
  customRight.className = "match-custom-greeting-group";
  const byId = (state.masterGreetingsData && state.masterGreetingsData.by_id) || {};
  for (const tid of tplKeys) {
    const cText = byId[tid] ? String(byId[tid].custom_greeting || "").trim() : "";
    const cBtn = document.createElement("button");
    cBtn.type = "button";
    const isBest = m.best_template === tid;
    if (cText) {
      cBtn.className = `btn btn-sm match-custom-greeting-btn${isBest ? " is-best" : ""}`;
      cBtn.textContent = `${tid}自定义招呼`;
      cBtn.title = `点击直接复制 ${tid} 自定义打招呼用语`;
      cBtn.addEventListener("click", () => {
        copyTextWithFallback(cText, `已复制【${tid}自定义招呼】`);
      });
    } else {
      cBtn.className = "btn btn-sm match-custom-greeting-btn is-disabled";
      cBtn.textContent = `${tid}自定义招呼`;
      cBtn.setAttribute("aria-disabled", "true");
      cBtn.title = "请先设置自定义招呼";
      cBtn.dataset.tip = "请先设置自定义招呼";
      cBtn.addEventListener("click", () => {
        showToast("请先设置自定义招呼");
      });
    }
    customRight.appendChild(cBtn);
  }
  greetingBar.appendChild(customRight);
  card.appendChild(greetingBar);

  if (!state.masterGreetingsLoaded && !state.importedMode) {
    preloadMasterGreetings().catch(() => {});
  }

  container.appendChild(card);
}

export function refreshModalMatchCard() {
  if (!el.detailModal.classList.contains("open") || state.activeModalTab !== "jd") return;
  const row = state.filteredRows[state.activeModalIndex];
  if (!row) return;
  const matchSec = document.getElementById("modalMatchCard");
  if (!matchSec) return;
  renderModalMatchCardContent(matchSec, row);
}

export function renderModalJdBody(row) {
  const j = row.job;
  const d = row.detail;

  // 弹窗主体
  el.modalBody.textContent = "";

  // 0. 离线匹配诊断卡（置于 JD 之前，保持 JD -> 福利 -> 有效性 -> Diff -> 备注 -> 原始字段既有相对顺序）
  const matchSec = document.createElement("div");
  matchSec.className = "modal-section";
  matchSec.id = "modalMatchCard";
  renderModalMatchCardContent(matchSec, row);
  el.modalBody.appendChild(matchSec);

  // 1. JD 正文（标题行内附技能标签，超出省略，hover 气泡显示全部）
  const jdSec = document.createElement("div");
  jdSec.className = "modal-section";
  jdSec.id = "modalJdSection";
  const jdHeadRow = document.createElement("div");
  jdHeadRow.className = "jd-heading-row";
  const jdH = document.createElement("h3");
  jdH.className = "section-heading";
  jdH.textContent = "职位描述正文（jd）";
  jdHeadRow.appendChild(jdH);

  if (row.mergedSkills.length) {
    const skillsWrap = document.createElement("div");
    skillsWrap.className = "jd-inline-skills-wrap";
    const skillsText = document.createElement("span");
    skillsText.className = "jd-inline-skills-text";
    skillsText.tabIndex = 0;
    skillsText.textContent = row.mergedSkills.join(" · ");
    skillsWrap.appendChild(skillsText);

    const tooltip = document.createElement("div");
    tooltip.className = "jd-inline-skills-tooltip";
    tooltip.setAttribute("role", "tooltip");
    for (const s of row.mergedSkills) {
      const chip = document.createElement("span");
      chip.className = "tag-chip";
      chip.textContent = s;
      tooltip.appendChild(chip);
    }
    skillsWrap.appendChild(tooltip);
    jdHeadRow.appendChild(skillsWrap);
  }
  jdSec.appendChild(jdHeadRow);

  if (row.hasJd) {
    const jdBox = document.createElement("div");
    jdBox.className = "jd-box";
    const query = el.searchJdCheck.checked ? el.searchInput.value.trim() : "";
    renderHighlightedText(jdBox, String(d.jd), query);
    jdSec.appendChild(jdBox);
  } else {
    const warn = document.createElement("div");
    warn.className = "jd-missing";
    warn.textContent = "暂无该岗位的详情 JD 数据（当前详情文件中未匹配到对应 job_id / job_link，仅展示列表字段）。";
    jdSec.appendChild(warn);
  }
  el.modalBody.appendChild(jdSec);

  // 2. 福利待遇（welfare）
  const welfareTags = splitTags(j.welfare);
  if (welfareTags.length) {
    const sec = document.createElement("div");
    sec.className = "modal-section";
    const h = document.createElement("h3");
    h.className = "section-heading";
    h.textContent = "福利待遇（welfare）";
    const list = document.createElement("div");
    list.className = "tag-list";
    list.style.maxWidth = "none";
    for (const w of welfareTags) {
      const chip = document.createElement("span");
      chip.className = "tag-chip";
      chip.textContent = w;
      list.appendChild(chip);
    }
    sec.append(h, list);
    el.modalBody.appendChild(sec);
  }

  // 3. 岗位有效性诊断卡
  const sigSec = document.createElement("div");
  sigSec.className = "modal-section";
  sigSec.id = "modalSignalCard";
  if (row.signal) {
    const sig = row.signal;
    const card = document.createElement("div");
    card.className = "signal-card";

    const head = document.createElement("div");
    head.className = "signal-card-head";
    const titleWrap = document.createElement("div");
    titleWrap.className = "signal-card-title";
    titleWrap.appendChild(document.createTextNode("岗位有效性诊断"));

    const pill = document.createElement("span");
    pill.className = `tier-pill tier-${sig.tier}`;
    pill.textContent = `${sig.tier} · ${sig.score} 分`;
    titleWrap.appendChild(pill);

    const labelSpan = document.createElement("span");
    labelSpan.className = "sub-text";
    labelSpan.style.margin = "0";
    labelSpan.textContent = sig.tier_label || "";
    titleWrap.appendChild(labelSpan);

    if (Array.isArray(sig.capped_by) && sig.capped_by.length && sig.raw_score > sig.score) {
      const capNote = document.createElement("span");
      capNote.className = "flag-chip";
      capNote.textContent = `红旗封顶（原 ${sig.raw_score} → ${sig.score}）`;
      titleWrap.appendChild(capNote);
    }
    head.appendChild(titleWrap);

    if (sig.meta && sig.meta.history_runs > 1) {
      const histSpan = document.createElement("span");
      histSpan.className = "sub-text";
      histSpan.style.margin = "0";
      histSpan.textContent = `历史出现 ${sig.meta.history_runs} 轮 · 在架跨度 ${sig.meta.history_span_days} 天`;
      head.appendChild(histSpan);
    }
    card.appendChild(head);

    const sub = sig.subscores || {};
    const barDefs = [
      ["活跃与时效", sub.activity ?? 0, 35],
      ["主体与真实度", sub.authority ?? 0, 25],
      ["JD 信息密度", sub.jd_quality ?? 0, 25],
      ["薪酬合理性", sub.salary ?? 0, 15],
    ];
    const barsWrap = document.createElement("div");
    barsWrap.className = "signal-bars";
    for (const [bLabel, bVal, bMax] of barDefs) {
      const item = document.createElement("div");
      item.className = "signal-bar-item";
      const lbl = document.createElement("div");
      lbl.className = "signal-bar-label";
      const s1 = document.createElement("span");
      s1.textContent = bLabel;
      const s2 = document.createElement("span");
      s2.textContent = `${bVal} / ${bMax}`;
      lbl.append(s1, s2);
      const track = document.createElement("div");
      track.className = "signal-bar-track";
      const fill = document.createElement("div");
      fill.className = "signal-bar-fill";
      fill.style.width = `${Math.max(0, Math.min(100, Math.round((bVal / bMax) * 100)))}%`;
      track.appendChild(fill);
      item.append(lbl, track);
      barsWrap.appendChild(item);
    }
    card.appendChild(barsWrap);

    const reasonsWrap = document.createElement("div");
    reasonsWrap.className = "signal-reasons";

    const posCol = document.createElement("div");
    const posTitle = document.createElement("div");
    posTitle.className = "signal-reason-title";
    posTitle.textContent = "正向依据";
    const posUl = document.createElement("ul");
    posUl.className = "signal-reason-list pos";
    const posItems = Array.isArray(sig.positives) && sig.positives.length ? sig.positives : ["暂无明显正向加分项"];
    for (const txt of posItems) {
      const li = document.createElement("li");
      li.textContent = txt;
      posUl.appendChild(li);
    }
    posCol.append(posTitle, posUl);

    const riskCol = document.createElement("div");
    const riskTitle = document.createElement("div");
    riskTitle.className = "signal-reason-title";
    riskTitle.textContent = "风险提醒";
    const riskUl = document.createElement("ul");
    riskUl.className = "signal-reason-list risk";
    const riskItems = Array.isArray(sig.risks) && sig.risks.length ? sig.risks : ["暂无明显风险红旗"];
    for (const txt of riskItems) {
      const li = document.createElement("li");
      li.textContent = txt;
      riskUl.appendChild(li);
    }
    riskCol.append(riskTitle, riskUl);

    reasonsWrap.append(posCol, riskCol);
    card.appendChild(reasonsWrap);
    sigSec.appendChild(card);
  } else {
    const note = document.createElement("div");
    note.className = "jd-missing";
    note.textContent = "离线导入模式下暂未生成服务端有效性诊断（通过本地目录模式加载可查看完整评分与历史快照诊断）。";
    sigSec.appendChild(note);
  }
  el.modalBody.appendChild(sigSec);

  // 4. 跨批次变更与来源记录（紧邻岗位有效性诊断，无变更时不显示）
  if (row.diff && ((row.diff.changes && row.diff.changes.length) || row.diff.change_type === "CLOSED" || (row.diff.merge_meta && row.diff.merge_meta.seen_count > 1))) {
    const diffSec = document.createElement("div");
    diffSec.className = "modal-section";
    diffSec.id = "modalDiffCard";
    const dCard = document.createElement("div");
    dCard.className = "diff-card";

    const dHead = document.createElement("h3");
    dHead.className = "section-heading";
    dHead.textContent = row.diff.change_type === "CLOSED"
      ? "岗位变更记录（已停招）"
      : "跨批次变更与来源记录";
    dCard.appendChild(dHead);

    if (row.diff.change_type === "CLOSED") {
      const closedRow = document.createElement("div");
      closedRow.className = "diff-closed-row";
      const p = document.createElement("div");
      p.className = "flag-chip";
      p.textContent = row.diff.close_reason || "详情页检测该职位已停止招聘";
      closedRow.appendChild(p);
      if (getAnnotation(row.annKey).status !== "岗位已关闭") {
        const markClosedBtn = document.createElement("button");
        markClosedBtn.type = "button";
        markClosedBtn.className = "btn btn-sm";
        markClosedBtn.textContent = "同步标为「岗位已关闭」";
        markClosedBtn.addEventListener("click", async () => {
          markClosedBtn.disabled = true;
          const ok = await saveAnnotationPatch(row, { status: "岗位已关闭" }, "已标记为「岗位已关闭」");
          if (ok) {
            markClosedBtn.remove();
          } else {
            markClosedBtn.disabled = false;
          }
        });
        closedRow.appendChild(markClosedBtn);
      }
      dCard.appendChild(closedRow);
    }

    if (row.diff.changes && row.diff.changes.length) {
      const ul = document.createElement("ul");
      ul.className = "diff-change-list";
      for (const c of row.diff.changes) {
        const li = document.createElement("li");
        li.textContent = `${c.label}：${c.old} → ${c.new}`;
        ul.appendChild(li);
      }
      dCard.appendChild(ul);
    }

    const mm = row.diff.merge_meta;
    if (mm) {
      const metaLine = document.createElement("div");
      metaLine.className = "sub-text";
      metaLine.style.marginTop = "8px";
      const kws = (mm.source_keywords || []).join(" / ") || "-";
      metaLine.textContent = `来源关键词：${kws} ｜ 出现批次数：${mm.seen_count} ｜ 首次：${mm.first_seen_at || "-"} ｜ 最近：${mm.last_seen_at || "-"}`;
      dCard.appendChild(metaLine);
    }

    diffSec.appendChild(dCard);
    el.modalBody.appendChild(diffSec);
  }

  // 5. 我的备注（note）
  const noteSec = document.createElement("div");
  noteSec.className = "modal-section";
  noteSec.id = "modalNoteCard";
  renderModalNoteCardContent(noteSec, row);
  el.modalBody.appendChild(noteSec);

  // 6. 原始字段全览
  const rawSec = document.createElement("div");
  rawSec.className = "modal-section";
  const detailsEl = document.createElement("details");
  detailsEl.className = "raw-fields-panel";
  const summaryEl = document.createElement("summary");
  summaryEl.textContent = "查看全部原始字段（boss_details / boss_jobs 原始键值）";
  detailsEl.appendChild(summaryEl);

  const rawGroups = document.createElement("div");
  rawGroups.className = "raw-groups";

  if (d) {
    const dWrap = document.createElement("div");
    const dTitle = document.createElement("div");
    dTitle.className = "section-heading";
    dTitle.textContent = "详情原始字段（boss_details）";
    dWrap.append(dTitle, buildRawKeyValueTable(d));
    rawGroups.appendChild(dWrap);
  }

  const jWrap = document.createElement("div");
  const jTitle = document.createElement("div");
  jTitle.className = "section-heading";
  jTitle.textContent = "列表原始字段（boss_jobs）";
  jWrap.append(jTitle, buildRawKeyValueTable(j));
  rawGroups.appendChild(jWrap);

  detailsEl.appendChild(rawGroups);
  rawSec.appendChild(detailsEl);
  el.modalBody.appendChild(rawSec);
}

export function renderModalNoteCardContent(container, row) {
  container.textContent = "";
  const ann = getAnnotation(row.annKey);
  const card = document.createElement("div");
  card.className = "modal-note-card";

  const head = document.createElement("div");
  head.className = "modal-note-head";
  const heading = document.createElement("h3");
  heading.className = "section-heading";
  heading.style.margin = "0";
  heading.textContent = "我的备注（note）";
  const editBtn = document.createElement("button");
  editBtn.type = "button";
  editBtn.className = "btn btn-sm";
  editBtn.textContent = ann.note ? "编辑备注" : "+ 添加备注";
  editBtn.addEventListener("click", () => openNoteModal(row));
  head.append(heading, editBtn);
  card.appendChild(head);

  if (ann.note) {
    const p = document.createElement("p");
    p.className = "modal-note-text";
    p.textContent = ann.note;
    card.appendChild(p);
  } else {
    const empty = document.createElement("div");
    empty.className = "modal-note-empty";
    empty.textContent = "暂无备注，点击右上角按钮记录沟通情况、内推线索或面经要点。";
    card.appendChild(empty);
  }
  container.appendChild(card);
}

export function closeModal() {
  el.detailModal.classList.remove("open");
  if (
    !el.noteModal.classList.contains("open")
    && !el.batchStatusModal.classList.contains("open")
    && !el.batchPriorityModal.classList.contains("open")
    && !el.masterGreetingModal.classList.contains("open")
  ) {
    document.body.classList.remove("modal-open");
  }
  state.activeModalIndex = -1;
}
