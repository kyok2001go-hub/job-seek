"use strict";

(() => {
  const DEBOUNCE_MS = 500;
  const BENEFIT_NOISE = new Set([
    "五险一金", "补充医疗保险", "定期体检", "加班补助", "全勤奖", "年终奖",
    "股票期权", "带薪年假", "员工旅游", "免费班车", "餐补", "通讯补贴",
    "交通补助", "包吃", "包住", "零食下午茶", "节日福利", "生日福利",
    "弹性工作", "团建", "租房补贴", "绩效奖金", "保底工资", "定期团建",
    "BOSS直聘", "来自BOSS直聘", "微信扫码分享", "举报", "收藏", "立即沟通", "感兴趣",
  ]);

  let lastFingerprint = "";
  let debounceTimer = null;
  let lastHref = location.href;
  const PUA_RE = /[\uE000-\uF8FF]/;
  const passiveMetaByEncId = new Map();

  function cleanPlainSalary(raw) {
    const s = String(raw || "").replace(/\s+/g, " ").trim();
    if (!s || PUA_RE.test(s) || !/\d/.test(s)) return "";
    return s;
  }

  window.addEventListener("message", (event) => {
    if (event.source !== window || event.origin !== window.location.origin) return;
    const data = event.data;
    if (!data || data.__bossStudioTap !== true || !Array.isArray(data.items)) return;
    let updated = false;
    for (const item of data.items) {
      if (!item || typeof item !== "object" || !item.encrypt_job_id) continue;
      const encId = String(item.encrypt_job_id).trim();
      const prev = passiveMetaByEncId.get(encId) || {};
      const next = { ...prev };
      for (const k of [
        "salary",
        "salary_source",
        "location",
        "work_address",
        "company_industry",
        "company_scale",
        "company_stage",
        "company_intro",
        "company_full_name",
        "established_date",
        "registered_capital",
        "boss_title",
        "boss_active_status",
        "job_status",
      ]) {
        const val = String(item[k] || "").trim();
        if (val) next[k] = val;
      }
      for (const bk of ["goldHunter", "proxyJob", "atsDirectPost", "anonymous"]) {
        if (item[bk] === true) next[bk] = true;
      }
      passiveMetaByEncId.set(encId, next);
      updated = true;
    }
    if (updated) {
      scheduleScan();
    }
  });

  function isJobDetailPage() {
    return /\/job_detail\/[A-Za-z0-9~_-]+\.html/i.test(location.pathname || "");
  }

  function cleanText(raw) {
    return String(raw || "")
      .replace(/\r\n/g, "\n")
      .replace(/[ \t]+/g, " ")
      .replace(/\n{3,}/g, "\n\n")
      .trim();
  }

  function isVisible(el) {
    if (!el || !(el instanceof Element)) return false;
    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden") return false;
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  }

  function pickFirstText(selectors, root = document) {
    for (const sel of selectors) {
      const nodes = root.querySelectorAll(sel);
      for (const node of nodes) {
        if (!isVisible(node)) continue;
        const txt = cleanText(node.innerText || node.textContent || "");
        if (txt) return txt;
      }
    }
    return "";
  }

  function parseTitleAndCompanyFromDocTitle() {
    // BOSS detail page <title> pattern: 「ai负责人（跨境电商）招聘」_雷特科技招聘-BOSS直聘
    const raw = String(document.title || "").trim();
    const m = raw.match(/「(.+?)招聘」[_＿-](.+?)招聘/);
    if (m) {
      return { title: cleanText(m[1]), company: cleanText(m[2]) };
    }
    const m2 = raw.match(/^(.+?)招聘[_＿-](.+?)招聘/);
    if (m2) {
      return { title: cleanText(m2[1]), company: cleanText(m2[2]) };
    }
    return { title: "", company: "" };
  }

  function findActiveListCard() {
    if (isJobDetailPage()) return null;
    const selectors = [
      ".job-card-box.active",
      ".job-card-box.selected",
      ".job-card-wrapper.active",
      ".rec-job-list li.active",
      ".search-job-result li.active",
      "[class*='job-card'][class*='active']",
      "[class*='job-card'][class*='select']",
    ];
    for (const sel of selectors) {
      const el = document.querySelector(sel);
      if (el && isVisible(el)) return el;
    }
    return null;
  }

  function findDetailRoot() {
    // On standalone /job_detail/ pages, header (.job-banner) and body (.job-box) are siblings,
    // so keep document as root to avoid missing .info-primary title/salary/location.
    if (isJobDetailPage()) {
      return document;
    }
    const candidates = [
      ".job-detail-box",
      ".job-detail-container",
      ".job-detail-body",
      ".detail-content",
    ];
    for (const sel of candidates) {
      const el = document.querySelector(sel);
      if (el && isVisible(el)) return el;
    }
    return document;
  }

  function extractJdText(detailRoot) {
    // 1. Standalone /job_detail/ page has multiple .job-sec-text blocks:
    //    one for "职位描述" and another (often longer!) for "公司介绍".
    //    Always anchor to the section whose heading is "职位描述" first.
    const sections = detailRoot.querySelectorAll(".job-detail-section, .job-sec");
    for (const sec of sections) {
      if (!isVisible(sec)) continue;
      const heading = sec.querySelector("h3, h2, .title");
      const headText = heading ? cleanText(heading.innerText || heading.textContent || "") : "";
      const secText = cleanText(sec.innerText || sec.textContent || "");
      const isJobDescSection = headText.includes("职位描述") || (!headText && secText.startsWith("职位描述"));
      const isCompanyIntro = headText.includes("公司介绍") || headText.includes("工商信息") || headText.includes("工作地址");
      if (isJobDescSection && !isCompanyIntro) {
        const innerDesc = sec.querySelector(".job-sec-text, .desc, .text");
        if (innerDesc && isVisible(innerDesc)) {
          const txt = cleanText(innerDesc.innerText || innerDesc.textContent || "");
          if (txt.length >= 15) return txt;
        }
        const stripped = secText.replace(/^职位描述\s*/, "").trim();
        if (stripped.length >= 15) return stripped;
      }
    }

    // 2. Dual-pane list page (.job-detail-box .desc / .job-detail-body .desc)
    const dualPaneSelectors = [
      ".job-detail-box .desc",
      ".job-detail-body .desc",
      ".job-detail-container .desc",
    ];
    for (const sel of dualPaneSelectors) {
      const nodes = detailRoot.querySelectorAll(sel);
      for (const node of nodes) {
        if (!isVisible(node)) continue;
        const txt = cleanText(node.innerText || node.textContent || "");
        if (txt.length >= 15) return txt;
      }
    }

    // 3. Final fallback: first visible .job-sec-text NOT inside a "公司介绍" block
    const fallbackNodes = detailRoot.querySelectorAll(".job-sec-text, [class*='job-sec-text']");
    for (const node of fallbackNodes) {
      if (!isVisible(node)) continue;
      const parentSec = node.closest(".job-detail-section, .job-sec, section");
      const parentHead = parentSec && parentSec.querySelector("h3, h2, .title");
      const parentHeadText = parentHead ? cleanText(parentHead.innerText || parentHead.textContent || "") : "";
      if (parentHeadText.includes("公司介绍") || parentHeadText.includes("工商信息")) {
        continue;
      }
      const txt = cleanText(node.innerText || node.textContent || "");
      if (txt.length >= 15) return txt;
    }
    return "";
  }

  const CITY_NOISE = new Set([
    "北京", "上海", "深圳", "广州", "杭州", "成都", "武汉", "南京", "苏州", "西安",
    "重庆", "天津", "长沙", "厦门", "珠海", "东莞", "佛山", "合肥", "郑州", "青岛",
    "大连", "宁波", "无锡", "福州", "济南", "沈阳", "昆明", "南昌", "全国",
  ]);

  function isNoiseTag(t, locationText = "") {
    if (!t || t.length < 2 || t.length > 22) return true;
    if (BENEFIT_NOISE.has(t) || CITY_NOISE.has(t)) return true;
    if (/^\d+[-~]\d+年$|^\d+年以上$|^经验不限$|^应届/.test(t)) return true;
    if (/^(本科|硕士|博士|大专|学历不限|中专|高中)$/.test(t)) return true;
    if (/^\d+[-~]\d+K|薪$/.test(t)) return true;
    if (locationText && (locationText === t || locationText.startsWith(t + "·") || locationText.startsWith(t))) {
      return true;
    }
    return false;
  }

  function extractSkillTags(detailRoot, activeCard, locationText = "") {
    // Only target JD skill-tag lists; avoid .job-detail-info .tag-list (city/exp/degree)
    const selectors = [
      ".job-label-list li",
      "[class*='label-list'] li",
      ".job-detail-body .job-keyword-list li",
      ".job-detail-body .tag-list li",
      ".job-keyword-list li",
      ".job-keyword-list span",
      "[class*='keyword-list'] li",
      ".job-tags .tag-all span",
    ];
    const seen = new Set();
    const out = [];
    const roots = [detailRoot];
    if (activeCard) roots.push(activeCard);

    for (const root of roots) {
      for (const sel of selectors) {
        root.querySelectorAll(sel).forEach((node) => {
          if (!isVisible(node)) return;
          if (node.closest(".job-detail-info, .info-primary")) return;
          const t = cleanText(node.innerText || node.textContent || "");
          if (isNoiseTag(t, locationText)) return;
          if (!seen.has(t)) {
            seen.add(t);
            out.push(t);
          }
        });
      }
    }
    return out.slice(0, 20);
  }

  function isCompanyStageOrScale(t) {
    return /^\d+[-~]\d+人|^\d+人以上|轮|已上市|不需要融资|未融资|融资/.test(t);
  }

  function extractIndustry(detailRoot, activeCard, companyName = "") {
    const normCo = cleanText(companyName);
    const isSameAsCompany = (t) => Boolean(normCo && (t === normCo || normCo.includes(t) || t.includes(normCo)));

    // 1. Standalone detail page right sidebar (.sider-company)
    const industryLink = document.querySelector(".sider-company a[ka*='industry'], .sider-company .icon-industry");
    if (industryLink) {
      const parentTxt = cleanText(
        industryLink.tagName === "A"
          ? industryLink.innerText
          : (industryLink.parentElement && industryLink.parentElement.innerText) || ""
      );
      if (parentTxt && parentTxt.length <= 40 && !isCompanyStageOrScale(parentTxt) && !isSameAsCompany(parentTxt)) {
        return parentTxt;
      }
    }

    // 2. Standalone detail page fallback: scan .sider-company p lines
    const siderLines = document.querySelectorAll(".sider-company p");
    for (const p of siderLines) {
      if (!isVisible(p)) continue;
      const t = cleanText(p.innerText || p.textContent || "");
      if (t && t.length >= 2 && t.length <= 24 && !isCompanyStageOrScale(t) && !isSameAsCompany(t) && !/查看全部|公司/.test(t)) {
        return t;
      }
    }

    // 3. Dual-pane detail company block or active list card company tags
    const companyTagContainers = [
      detailRoot.querySelector(".job-detail-company"),
      detailRoot.querySelector("[class*='company-info']"),
      activeCard,
    ].filter(Boolean);
    for (const container of companyTagContainers) {
      const tags = [];
      container.querySelectorAll(".company-tag-list li, .company-info-tag li, [class*='company-tag'] li, [class*='company-tag'] span").forEach((el) => {
        if (!isVisible(el)) return;
        const t = cleanText(el.innerText || el.textContent || "");
        if (t && t.length >= 2 && t.length <= 24 && !isCompanyStageOrScale(t) && !isSameAsCompany(t)) {
          tags.push(t);
        }
      });
      if (tags.length) return tags[0];
    }

    return "";
  }

  function extractJobIdAndUrl(activeCard) {
    let url = location.href;
    const matchFromHref = url.match(/\/job_detail\/([A-Za-z0-9~_-]+)\.html/);
    if (matchFromHref) {
      return {
        encrypt_job_id: matchFromHref[1],
        job_url: `https://www.zhipin.com/job_detail/${matchFromHref[1]}.html`,
      };
    }
    if (activeCard) {
      const linkEl = activeCard.querySelector("a[href*='/job_detail/']");
      if (linkEl && linkEl.href) {
        url = linkEl.href;
        const m = url.match(/\/job_detail\/([A-Za-z0-9~_-]+)\.html/);
        if (m) {
          return {
            encrypt_job_id: m[1],
            job_url: `https://www.zhipin.com/job_detail/${m[1]}.html`,
          };
        }
      }
    }
    const detailLink = document.querySelector(".job-detail-box a[href*='/job_detail/'], .job-detail-container a[href*='/job_detail/']");
    if (detailLink && detailLink.href) {
      url = detailLink.href;
      const m = url.match(/\/job_detail\/([A-Za-z0-9~_-]+)\.html/);
      if (m) {
        return {
          encrypt_job_id: m[1],
          job_url: `https://www.zhipin.com/job_detail/${m[1]}.html`,
        };
      }
    }
    return { encrypt_job_id: "", job_url: url };
  }

  function extractExpAndDegreeTags(detailRoot, activeCard) {
    const out = [];
    const seen = new Set();
    const expRe = /^(\d+[-~]\d+年|\d+年以上|经验不限|在校\/应届|应届生|1年以内)$/;
    const degRe = /^(本科|硕士|博士|大专|学历不限|中专\/中技|高中|MBA\/EMBA)$/;
    const selectors = [
      ".job-banner .info-primary p span",
      ".info-primary p span",
      ".job-detail-info .tag-list li",
      ".job-detail-info .tag-list span",
      ".job-detail-header .tag-list li",
      ".job-detail-header .tag-list span",
      ".job-detail-info p span",
    ];
    const roots = [detailRoot];
    if (activeCard) roots.push(activeCard);
    for (const root of roots) {
      for (const sel of selectors) {
        root.querySelectorAll(sel).forEach((el) => {
          if (!isVisible(el)) return;
          const t = cleanText(el.innerText || el.textContent || "");
          if ((expRe.test(t) || degRe.test(t)) && !seen.has(t)) {
            seen.add(t);
            out.push(t);
          }
        });
      }
    }
    if (activeCard && out.length < 2) {
      activeCard.querySelectorAll(".tag-list li, .job-info .tag-list li, span").forEach((el) => {
        if (!isVisible(el)) return;
        const t = cleanText(el.innerText || el.textContent || "");
        if ((expRe.test(t) || degRe.test(t)) && !seen.has(t)) {
          seen.add(t);
          out.push(t);
        }
      });
    }
    return out.join(" | ");
  }

  function extractCompanyMeta(detailRoot, activeCard) {
    let company_scale = "";
    let company_stage = "";
    let company_link = "";

    const scaleRe = /(\d+[-~]\d+人|\d+人以上|少于\d+人)/;
    const stageRe = /^(未融资|天使轮|A轮|B轮|C轮|D轮及以上|已上市|不需要融资)$/;

    const containers = [
      document.querySelector(".sider-company"),
      detailRoot.querySelector(".job-detail-company"),
      detailRoot.querySelector("[class*='company-info']"),
      activeCard,
    ].filter(Boolean);

    for (const c of containers) {
      if (!company_link) {
        const a = c.querySelector("a[href*='/gongsi/']");
        if (a && a.href) company_link = a.href.split("?")[0];
      }
      c.querySelectorAll("p, li, span").forEach((node) => {
        if (!isVisible(node)) return;
        const t = cleanText(node.innerText || node.textContent || "");
        if (!t || t.length > 24) return;
        if (!company_scale && scaleRe.test(t)) {
          company_scale = t.match(scaleRe)[1];
        }
        if (!company_stage && stageRe.test(t)) {
          company_stage = t;
        }
      });
    }
    return { company_scale, company_stage, company_link };
  }

  function extractBossInfo(detailRoot) {
    let boss_active_status = pickFirstText(
      [
        ".boss-active-time",
        ".boss-online-tag",
        ".job-boss-info .boss-active-time",
        ".job-detail-boss .boss-active-time",
        "[class*='boss-active']",
      ],
      detailRoot
    );
    if (!boss_active_status) {
      boss_active_status = pickFirstText([".boss-active-time", ".boss-online-tag"], document);
    }

    let boss_title = "";
    const attrText = pickFirstText(
      [
        ".job-boss-info .boss-info-attr",
        ".boss-info-attr",
        ".job-detail-boss .boss-title",
      ],
      document
    );
    if (attrText) {
      const parts = attrText.split(/[·|｜]/).map((s) => s.trim()).filter(Boolean);
      if (parts.length >= 2) {
        boss_title = parts[parts.length - 1];
      } else if (parts.length === 1 && /经理|总监|HR|招聘|专家|负责人|主管|CEO|CTO|创始人|合伙人/i.test(parts[0])) {
        boss_title = parts[0];
      }
    }
    return { boss_title, boss_active_status };
  }

  function extractWelfare() {
    const out = [];
    const seen = new Set();
    const selectors = [
      ".job-banner .job-tags span",
      ".job-tags .tag-all span",
      ".welfare-tag",
    ];
    for (const sel of selectors) {
      document.querySelectorAll(sel).forEach((el) => {
        if (!isVisible(el)) return;
        const t = cleanText(el.innerText || el.textContent || "");
        if (t && t.length >= 2 && t.length <= 14 && t !== "..." && !seen.has(t)) {
          seen.add(t);
          out.push(t);
        }
      });
    }
    return out.slice(0, 15).join(" | ");
  }

  function extractCompanyIntro(detailRoot) {
    const sections = document.querySelectorAll(".job-detail-section, .job-sec");
    for (const sec of sections) {
      if (!isVisible(sec)) continue;
      const heading = sec.querySelector("h3, h2, .title");
      const headText = heading ? cleanText(heading.innerText || heading.textContent || "") : "";
      if (!headText.includes("公司介绍")) continue;
      const inner = sec.querySelector(".job-sec-text, .desc, .text");
      const raw = inner ? cleanText(inner.innerText || inner.textContent || "") : "";
      if (raw) {
        return raw.replace(/查看全部\s*$/, "").trim().slice(0, 4000);
      }
    }
    const dualIntro = pickFirstText([".job-detail-company .company-intro", ".company-detail-intro"], detailRoot);
    return dualIntro ? dualIntro.slice(0, 4000) : "";
  }

  function extractBusinessInfo() {
    let established_date = "";
    let registered_capital = "";
    let company_full_name = "";

    const timeEl = document.querySelector(".level-list .res-time, .business-detail .res-time");
    if (timeEl && isVisible(timeEl)) {
      const txt = cleanText(timeEl.innerText || timeEl.textContent || "");
      established_date = txt.replace(/^成立(?:时间|日期)[：:\s]*/, "").trim();
    }
    const fundEl = document.querySelector(".level-list .company-fund, .business-detail .company-fund");
    if (fundEl && isVisible(fundEl)) {
      const txt = cleanText(fundEl.innerText || fundEl.textContent || "");
      registered_capital = txt.replace(/^注册(?:资金|资本)[：:\s]*/, "").trim();
    }
    const nameEl = document.querySelector(".level-list .company-name, .business-detail .company-name");
    if (nameEl && isVisible(nameEl)) {
      const txt = cleanText(nameEl.innerText || nameEl.textContent || "");
      company_full_name = txt.replace(/^(?:企业名称|公司全称)[：:\s]*/, "").trim();
    }

    // Fallback: scan all li items under工商信息 / level-list
    if (!established_date || !registered_capital || !company_full_name) {
      document.querySelectorAll(".level-list li, .business-detail li, .company-business li").forEach((li) => {
        if (!isVisible(li)) return;
        const t = cleanText(li.innerText || li.textContent || "").replace(/\n+/g, " ");
        if (!established_date && /成立(?:时间|日期)/.test(t)) {
          const m = t.match(/(\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?)/);
          established_date = m ? m[1] : t.replace(/^.*成立(?:时间|日期)[：:\s]*/, "").trim();
        }
        if (!registered_capital && /注册(?:资金|资本)/.test(t)) {
          registered_capital = t.replace(/^.*注册(?:资金|资本)[：:\s]*/, "").trim();
        }
        if (!company_full_name && /(?:企业名称|公司全称)/.test(t)) {
          company_full_name = t.replace(/^.*(?:企业名称|公司全称)[：:\s]*/, "").trim();
        }
      });
    }

    return { established_date, registered_capital, company_full_name };
  }

  function extractWorkAddress(detailRoot) {
    return pickFirstText(
      [
        ".location-address",
        ".job-address-desc",
        ".job-location .location-address",
        "[class*='address-desc']",
      ],
      detailRoot
    ) || pickFirstText([".location-address", ".job-address-desc"], document);
  }

  function extractBossChatStatus(detailRoot) {
    const selectors = [
      ".btn-startchat",
      ".op-btn-chat",
      ".job-detail-op a",
      ".job-detail-op button",
      ".job-op a.btn",
      ".job-op button",
    ];
    for (const sel of selectors) {
      const nodes = detailRoot.querySelectorAll(sel);
      for (const node of nodes) {
        if (!isVisible(node)) continue;
        const txt = cleanText(node.innerText || node.textContent || "");
        if (txt.includes("继续沟通")) return "contacted";
        if (txt.includes("立即沟通")) return "not_contacted";
      }
    }
    return "unknown";
  }

  function detectJobClosedInDom(detailRoot) {
    const statusText = pickFirstText(
      [".job-status", ".job-banner .job-status", ".job-detail-header .job-status", ".btn-startchat", ".op-btn-chat"],
      detailRoot
    );
    if (/已关闭|停止招聘|已停招|已下线/.test(statusText)) {
      return "closed";
    }
    return "open";
  }

  function extractCurrentJobPayload() {
    const detailRoot = findDetailRoot();
    const activeCard = findActiveListCard();
    const docMeta = isJobDetailPage() ? parseTitleAndCompanyFromDocTitle() : { title: "", company: "" };

    const jd = extractJdText(detailRoot);
    if (!jd || jd.length < 15) {
      return null;
    }

    let title = pickFirstText(
      [
        ".job-banner .info-primary .name h1",
        ".info-primary .name h1",
        ".job-banner h1",
        ".job-detail-info .job-name",
        ".job-detail-info .name",
        ".job-detail-header .job-name",
        ".job-detail-header .name",
        ".job-detail-box .job-name",
        ".job-detail-box .name",
        "[class*='job-detail'] [class*='job-name']",
        "h1",
      ],
      detailRoot
    );
    if (!title && activeCard) {
      title = pickFirstText([".job-name", ".job-title", "a.job-name"], activeCard);
    }
    if (!title && docMeta.title) {
      title = docMeta.title;
    }

    let salary = pickFirstText(
      [
        ".job-banner .info-primary .salary",
        ".info-primary .salary",
        ".job-detail-info .job-salary",
        ".job-detail-info .salary",
        ".job-detail-header .job-salary",
        ".job-detail-header .salary",
        "[class*='job-detail'] [class*='salary']",
      ],
      detailRoot
    );
    if (!salary && activeCard) {
      salary = pickFirstText([".salary", ".job-salary"], activeCard);
    }

    let company = pickFirstText(
      [
        ".sider-company .company-info a[title]",
        ".sider-company .company-info a",
        ".sider-company .company-info",
        ".job-detail-company .company-name",
        ".company-info .name",
      ],
      document
    );
    if (!company && activeCard) {
      company = pickFirstText([".boss-name", ".company-name a", ".company-name"], activeCard);
    }
    if (!company && docMeta.company) {
      company = docMeta.company;
    }
    if (!company) {
      const bossAttr = pickFirstText([".boss-info-attr", ".job-boss-info .boss-info-attr"], detailRoot);
      if (bossAttr) {
        company = bossAttr.split(/[·\s]+/)[0] || "";
      }
    }

    let locationText = pickFirstText(
      [
        ".job-banner .info-primary .text-city",
        ".info-primary .text-city",
        ".job-detail-info .job-area",
        ".job-detail-info .text-city",
      ],
      detailRoot
    );
    if (!locationText && activeCard) {
      locationText = pickFirstText([".company-location", ".job-area"], activeCard);
    }
    if (!locationText) {
      locationText = pickFirstText([".job-address-desc"], detailRoot);
    }

    const { encrypt_job_id, job_url } = extractJobIdAndUrl(activeCard);
    const passiveMeta = (encrypt_job_id && passiveMetaByEncId.get(encrypt_job_id)) || {};

    const cleanCompany = company.replace(/\s+/g, " ").trim();
    const resolvedLocation = passiveMeta.location || locationText.replace(/\s+/g, " ").trim();
    const industry = extractIndustry(detailRoot, activeCard, cleanCompany);
    const skills = extractSkillTags(detailRoot, activeCard, resolvedLocation);
    const tags = extractExpAndDegreeTags(detailRoot, activeCard);
    const { company_scale, company_stage, company_link } = extractCompanyMeta(detailRoot, activeCard);
    const { boss_title, boss_active_status } = extractBossInfo(detailRoot);
    const welfare = extractWelfare();
    const domCompanyIntro = extractCompanyIntro(detailRoot);
    const bizInfo = extractBusinessInfo();
    const domWorkAddress = extractWorkAddress(detailRoot);
    const boss_chat_status = extractBossChatStatus(detailRoot);
    const domJobStatus = detectJobClosedInDom(detailRoot);

    const cleanDomSalary = cleanPlainSalary(salary);
    const passiveSalary = cleanPlainSalary(passiveMeta.salary);
    const resolvedSalary = cleanDomSalary || passiveSalary;
    const resolvedSalarySource = cleanDomSalary
      ? "dom_plain"
      : (passiveSalary ? (passiveMeta.salary_source || "api_passive") : "");
    // Prefer authoritative API industry/scale/stage over heuristic DOM guesses on list pages
    const resolvedIndustry = passiveMeta.company_industry || industry || "";
    const resolvedScale = passiveMeta.company_scale || company_scale || "";
    const resolvedStage = passiveMeta.company_stage || company_stage || "";
    const resolvedBossTitle = passiveMeta.boss_title || boss_title || "";
    const resolvedBossActive = passiveMeta.boss_active_status || boss_active_status || "";
    const resolvedCompanyIntro = domCompanyIntro || passiveMeta.company_intro || "";
    const resolvedEstablished = bizInfo.established_date || passiveMeta.established_date || "";
    const resolvedCapital = bizInfo.registered_capital || passiveMeta.registered_capital || "";
    const resolvedFullName = bizInfo.company_full_name || passiveMeta.company_full_name || "";
    const resolvedWorkAddress = domWorkAddress || passiveMeta.work_address || "";
    const resolvedJobStatus = (domJobStatus === "closed" || passiveMeta.job_status === "closed") ? "closed" : "open";

    return {
      encrypt_job_id,
      job_url,
      title: title.replace(/\s+/g, " ").trim(),
      company: cleanCompany,
      salary: resolvedSalary,
      salary_source: resolvedSalarySource,
      location: resolvedLocation,
      tags,
      boss_title: resolvedBossTitle,
      boss_active_status: resolvedBossActive,
      boss_chat_status,
      job_status: resolvedJobStatus,
      goldHunter: Boolean(passiveMeta.goldHunter),
      proxyJob: Boolean(passiveMeta.proxyJob),
      atsDirectPost: Boolean(passiveMeta.atsDirectPost),
      anonymous: Boolean(passiveMeta.anonymous),
      industry: resolvedIndustry,
      company_industry: resolvedIndustry,
      company_scale: resolvedScale,
      company_stage: resolvedStage,
      company_link,
      welfare,
      company_intro: resolvedCompanyIntro,
      established_date: resolvedEstablished,
      registered_capital: resolvedCapital,
      company_full_name: resolvedFullName,
      work_address: resolvedWorkAddress,
      skills,
      jd,
    };
  }

  function makeFingerprint(payload) {
    if (!payload) return "";
    return [
      payload.encrypt_job_id,
      payload.title,
      payload.company,
      payload.salary,
      payload.industry,
      payload.work_address,
      payload.established_date,
      payload.boss_chat_status,
      (payload.skills || []).join(","),
      payload.jd.slice(0, 120),
      payload.jd.length,
    ].join("::");
  }

  function scanAndNotify(force = false) {
    const payload = extractCurrentJobPayload();
    if (!payload) return null;
    const fp = makeFingerprint(payload);
    if (!force && fp === lastFingerprint) {
      return payload;
    }
    lastFingerprint = fp;
    try {
      chrome.runtime.sendMessage({
        type: "BOSS_JD_DETECTED",
        payload,
      }).catch(() => {});
    } catch {
      // Extension context may be invalidated after reload.
    }
    return payload;
  }

  function scheduleScan() {
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(() => {
      scanAndNotify(false);
    }, DEBOUNCE_MS);
  }

  const observer = new MutationObserver(() => {
    if (location.href !== lastHref) {
      lastHref = location.href;
      lastFingerprint = "";
    }
    scheduleScan();
  });

  if (document.body) {
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      characterData: false,
    });
  }

  setTimeout(() => scanAndNotify(false), 800);

  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (!message || message.type !== "RESCAN_BOSS_JD") return false;
    const payload = extractCurrentJobPayload();
    if (payload) {
      lastFingerprint = makeFingerprint(payload);
      sendResponse({ ok: true, payload });
    } else {
      sendResponse({
        ok: false,
        error: "当前 BOSS 页面暂未检测到职位 JD（请点击一条职位卡片展开右侧详情，或选中 JD 右键速评）",
      });
    }
    return false;
  });
})();
