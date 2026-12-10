import { SIGNAL_FLAG_LABELS, diffLabelForCsv } from "./constants.js";
import { getAnnotation, getOutputInfo, rowJobId, showToast, state } from "./state.js";

export function csvEscape(value) {
  const str = value === null || value === undefined ? "" : String(value);
  if (/[",\r\n]/.test(str)) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
}

export function buildCsvContent(rows) {
  const headers = [
    "有效性评级",
    "有效性评分",
    "风险红旗",
    "标星状态",
    "优先级",
    "处理状态",
    "备注",
    "抓取时间",
    "变更状态",
    "简历文件",
    "岗位名称",
    "薪资",
    "公司名称",
    "公司规模",
    "融资阶段",
    "所属行业",
    "业务领域",
    "工作地点",
    "经验学历",
    "招聘者职位",
    "招聘者活跃度",
    "技能标签",
    "福利待遇",
    "是否本轮新增(is_new)",
    "岗位原链接",
    "公司主页",
    "job_id",
    "match_score",
    "best_template",
    "route_tier",
    "missing_keywords",
  ];
  const lines = [headers.map(csvEscape).join(",")];
  for (const r of rows) {
    const j = r.job || {};
    const d = r.detail || {};
    const sig = r.signal;
    const ann = getAnnotation(r.annKey);
    const flagsText = sig && Array.isArray(sig.flags)
      ? sig.flags.map(f => SIGNAL_FLAG_LABELS[f] || f).join(" | ")
      : "";
    const jobUrl = j.job_link || d.job_link || d.link || "";
    const m = r.match;
    const record = [
      sig ? sig.tier : "",
      sig ? sig.score : "",
      flagsText,
      ann.starred ? "已标星" : "未标星",
      ann.priority || "",
      ann.status,
      ann.note,
      r.latestScrapedAt || "",
      diffLabelForCsv(r.diff),
      getOutputInfo(rowJobId(r)) ? "已生成" : "无",
      j.title || "",
      j.salary || d.salary || "",
      j.boss_name || d.company || "",
      j.company_scale || "",
      j.company_stage || "",
      j.company_industry || "",
      (r.domainTags || []).join(" | "),
      j.location || d.location || "",
      j.tags || d.tags_list || "",
      j.boss_title || "",
      r.resolvedActive || "",
      r.mergedSkills.join(" | "),
      j.welfare || "",
      j.is_new === true ? "是" : "否",
      jobUrl,
      j.company_link || "",
      j.job_id || "",
      m ? m.score : "",
      m ? m.best_template : "",
      m ? m.route_tier : "",
      m && Array.isArray(m.missing_keywords) ? m.missing_keywords.join(" | ") : "",
    ];
    lines.push(record.map(csvEscape).join(","));
  }
  return "\uFEFF" + lines.join("\r\n");
}

export function defaultExportFilename() {
  const now = new Date();
  const pad = n => String(n).padStart(2, "0");
  const stamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}_${pad(now.getHours())}${pad(now.getMinutes())}`;
  const rawKw = String((state.meta && state.meta.keyword) || "jobs").trim();
  const safeKw = rawKw.replace(/[\\/:*?"<>|\s]+/g, "_").replace(/^_+|_+$/g, "") || "jobs";
  return `boss_export_${safeKw}_${stamp}.csv`;
}

export async function exportFilteredCsv() {
  const rows = state.filteredRows;
  if (!rows.length) {
    showToast("当前筛选结果为空，无法导出");
    return;
  }
  const csvText = buildCsvContent(rows);
  const filename = defaultExportFilename();
  const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });

  if (typeof window.showSaveFilePicker === "function") {
    try {
      const handle = await window.showSaveFilePicker({
        id: "boss-viewer-export",
        suggestedName: filename,
        types: [
          {
            description: "CSV 表格文件",
            accept: { "text/csv": [".csv"] },
          },
        ],
      });
      const writable = await handle.createWritable();
      await writable.write(blob);
      await writable.close();
      showToast(`已导出 ${rows.length} 条到 ${handle.name || filename}`);
      return;
    } catch (err) {
      if (err && err.name === "AbortError") {
        return;
      }
      // Picker 意外失败时回退标准下载
    }
  }

  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  showToast(`已开始下载 ${rows.length} 条 CSV（保存到浏览器默认下载目录）`);
}
