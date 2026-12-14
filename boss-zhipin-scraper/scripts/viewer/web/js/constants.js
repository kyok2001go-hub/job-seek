// Pure constants and stateless helpers for BOSS job viewer.

export const NONE_DETAIL_SENTINEL = "__none__";
export const ACTIVE_WEIGHT = {
  "在线": 10,
  "刚刚活跃": 9,
  "今日活跃": 8,
  "今天活跃": 8,
  "昨日活跃": 7.5,
  "昨天活跃": 7.5,
  "3日内活跃": 7,
  "本周活跃": 6,
  "7日内活跃": 6,
  "近一周活跃": 6,
  "2周内活跃": 5,
  "半月内活跃": 5,
  "本月活跃": 4,
  "1月内活跃": 4,
  "近一月活跃": 4,
  "2月内活跃": 3,
  "3月内活跃": 2,
  "近三月活跃": 2,
  "半年前活跃": 1,
  "近半年活跃": 1,
};

export const SIGNAL_FLAG_LABELS = {
  ZOMBIE_ACTIVE: "疑似僵尸岗",
  AGENCY_OUTSOURCE: "猎头/外包代招",
  CROSS_COMPANY_DUP: "跨公司重复JD",
  LONG_HANGING: "长期挂岗≥30天",
  LOW_ACTIVE: "活跃度偏低",
};
export const PROCESS_STATUS_VALUES = ["待评估", "已打招呼待回复", "待投递", "已投递", "已回复沟通中", "已约面", "不考虑", "岗位已关闭"];
export const DEFAULT_PROCESS_STATUS = "待评估";
export const PRIORITY_VALUES = ["", "1", "2", "3"];
export const DEFAULT_PRIORITY = "";
export const PERSONA_OVERRIDE_VALUES = ["", "A", "B", "C"];
export const APPLIED_TEMPLATE_VALUES = ["", "M1", "M2", "M3", "PATCH", "FULL"];
export const DOMAIN_UNCLASSIFIED_LABEL = "未识别";
export const MATCH_TEMPLATE_LABELS = {
  M1: "M1·企业AI平台与提效",
  M2: "M2·行业垂直AI与SaaS",
  M3: "M3·C端AI与AIGC增长",
  NONE: "无合适母版",
};
export const PERSONA_LABELS = {
  A: "A·企业AI平台与提效",
  B: "B·行业垂直AI落地",
  C: "C·C端AI与AIGC增长",
};
export const MODULE_SHORT_LABELS = {
  eval_metric: "评测闭环",
  ai_coding: "AI Coding",
  data_rag_depth: "深度RAG/数据",
  pmo_team: "交付带教",
  overseas_hard: "海外运营硬要求",
};
export const MATCH_TIER_LABELS = {
  DIRECT_SEND: "直投推荐",
  PATCH_REUSE: "微调推荐",
  FULL_TAILOR: "深度定制",
  SKIP: "硬伤跳过",
};
export const MATCH_TIER_SHORT_LABELS = {
  DIRECT_SEND: "直投",
  PATCH_REUSE: "微调",
  FULL_TAILOR: "全定制",
  SKIP: "跳过",
};
export const LOCAL_ANN_STORAGE_KEY = "boss_viewer_annotations_v1";
export const VIEWER_UI_STATE_STORAGE_KEY = "boss_viewer_ui_state_v1";

export function safeHttpUrl(url) {
  if (!url || typeof url !== "string") return "";
  const trimmed = url.trim();
  if (/^https?:\/\//i.test(trimmed)) return trimmed;
  return "";
}

export function parseSalaryBounds(salary) {
  const s = String(salary || "").trim();
  const range = s.match(/^(\d+(?:\.\d+)?)\s*[-~]\s*(\d+(?:\.\d+)?)\s*[Kk]/);
  if (range) return { min: parseFloat(range[1]), max: parseFloat(range[2]) };
  const single = s.match(/^(\d+(?:\.\d+)?)\s*[Kk]/);
  if (single) {
    const val = parseFloat(single[1]);
    return { min: val, max: val };
  }
  return { min: null, max: null };
}

export function parseDistrict(location, cityName) {
  const parts = String(location || "").split("·").map(s => s.trim()).filter(Boolean);
  if (parts.length >= 2) return parts[1];
  if (parts.length === 1) {
    if (cityName && parts[0] === String(cityName).trim()) return "未标注";
    return parts[0];
  }
  return "未标注";
}

export function splitTags(raw) {
  if (!raw) return [];
  if (Array.isArray(raw)) return raw.map(v => String(v || "").trim()).filter(Boolean);
  return String(raw).replace(/｜/g, "|").split("|").map(s => s.trim()).filter(Boolean);
}

export function parseExpAndDegree(tagsRaw) {
  let exp = "";
  let degree = "";
  for (const t of splitTags(tagsRaw)) {
    if (!exp && (t.includes("年") || t.includes("应届") || t.includes("在校") || t.includes("经验"))) {
      exp = t;
    } else if (!degree && ["初中及以下", "中专/中技", "高中", "大专", "本科", "硕士", "博士", "学历不限"].includes(t)) {
      degree = t;
    }
  }
  return { exp, degree };
}

export function activeRank(status) {
  const s = String(status || "").trim();
  if (!s) return 0;
  if (ACTIVE_WEIGHT[s] !== undefined) return ACTIVE_WEIGHT[s];
  const dayMatch = s.match(/^(\d+)\s*[日天]内活跃$/);
  if (dayMatch) {
    const days = parseInt(dayMatch[1], 10);
    if (days <= 1) return 8;
    if (days <= 3) return 7;
    if (days <= 7) return 6;
    if (days <= 14) return 5;
    return 4;
  }
  const weekMatch = s.match(/^(\d+)\s*周内活跃$/);
  if (weekMatch) {
    const weeks = parseInt(weekMatch[1], 10);
    if (weeks <= 1) return 6;
    if (weeks <= 2) return 5;
    return 4;
  }
  const monthMatch = s.match(/^(\d+)\s*个?月内活跃$/);
  if (monthMatch) {
    const months = parseInt(monthMatch[1], 10);
    if (months <= 1) return 4;
    if (months <= 2) return 3;
    if (months <= 3) return 2;
    return 1;
  }
  if (s.includes("在线")) return 10;
  if (s.endsWith("活跃")) return 1;
  return 1;
}

export function annotationKeyForJob(job, detail, idx) {
  const jid = String((job && job.job_id) || "").trim();
  if (jid) return jid;
  const link = String((job && job.job_link) || (detail && (detail.job_link || detail.link)) || "").trim();
  if (link) return link;
  return `__idx_${idx}`;
}

export function normalizeAnnotation(raw) {
  if (!raw || typeof raw !== "object") {
    return {
      starred: false,
      priority: DEFAULT_PRIORITY,
      status: DEFAULT_PROCESS_STATUS,
      note: "",
      persona_override: "",
      applied_template: "",
      updated_at: "",
    };
  }
  const status = PROCESS_STATUS_VALUES.includes(raw.status) ? raw.status : DEFAULT_PROCESS_STATUS;
  const rawPrio = raw.priority === undefined || raw.priority === null ? "" : String(raw.priority).trim();
  const priority = PRIORITY_VALUES.includes(rawPrio) ? rawPrio : DEFAULT_PRIORITY;
  const rawPo = raw.persona_override === undefined || raw.persona_override === null ? "" : String(raw.persona_override).trim().toUpperCase();
  const persona_override = PERSONA_OVERRIDE_VALUES.includes(rawPo) ? rawPo : "";
  const rawAt = raw.applied_template === undefined || raw.applied_template === null ? "" : String(raw.applied_template).trim().toUpperCase();
  const applied_template = APPLIED_TEMPLATE_VALUES.includes(rawAt) ? rawAt : "";
  return {
    starred: Boolean(raw.starred),
    priority,
    status,
    note: typeof raw.note === "string" ? raw.note : "",
    persona_override,
    applied_template,
    updated_at: String(raw.updated_at || ""),
  };
}

export function priorityClassName(priority) {
  if (priority === "1") return "priority-1";
  if (priority === "2") return "priority-2";
  if (priority === "3") return "priority-3";
  return "priority-none";
}

export function statusClassName(status) {
  if (status === "已打招呼待回复") return "status-greeted";
  if (status === "待投递") return "status-todo";
  if (status === "已投递" || status === "已回复沟通中" || status === "已约面") return "status-applied";
  if (status === "不考虑") return "status-ignored";
  if (status === "岗位已关闭") return "status-closed";
  return "status-pending";
}

export function formatTimestampDisplay(raw) {
  const s = String(raw || "").trim();
  if (!s) return "";
  return s.replace("T", " ").slice(0, 16);
}

export function diffLabelForCsv(diffInfo) {
  if (!diffInfo) return "无变化";
  const ctype = diffInfo.change_type || "UNCHANGED";
  if (ctype === "CLOSED") return "已停招";
  if (ctype === "ADDED") return "新增";
  if (ctype === "UPDATED" && Array.isArray(diffInfo.changes) && diffInfo.changes.length) {
    return `有更新(${diffInfo.changes.length}项)`;
  }
  return "无变化";
}
