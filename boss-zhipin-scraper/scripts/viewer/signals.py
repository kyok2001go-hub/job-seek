#!/usr/bin/env python3
"""Four-dimensional job validity signal engine (activity, authority, JD quality, salary)."""

import json
import os
import re
import threading
from collections import Counter
from datetime import datetime

from .constants import SIDECAR_FILENAMES, _is_safe_json_filename, _parse_snapshot_dt, _read_json_safe


SIGNAL_TIER_ORDER = {"优": 4, "良": 3, "中": 2, "差": 1}
SIGNAL_TIER_LABELS = {
    "优": "高价值 · 建议优先",
    "良": "正常可投 · 信息较完整",
    "中": "存疑待核 · 谨慎沟通",
    "差": "高风险 / 低价值 · 慎投",
}
SIGNAL_FLAG_LABELS = {
    "JOB_CLOSED": "岗位已关闭/停招",
    "ZOMBIE_ACTIVE": "疑似僵尸岗",
    "AGENCY_OUTSOURCE": "猎头/外包代招",
    "CROSS_COMPANY_DUP": "跨公司重复JD",
    "LONG_HANGING": "长期挂岗≥30天",
    "LOW_ACTIVE": "活跃度偏低",
}
SIGNAL_FLAG_CAPS = {
    "JOB_CLOSED": 20,
    "ZOMBIE_ACTIVE": 45,
    "AGENCY_OUTSOURCE": 55,
    "CROSS_COMPANY_DUP": 55,
    "LONG_HANGING": 60,
    "LOW_ACTIVE": 65,
}
HARD_CAP_FLAGS = frozenset({"JOB_CLOSED", "ZOMBIE_ACTIVE", "AGENCY_OUTSOURCE", "CROSS_COMPANY_DUP"})
TRUSTED_PLAIN_SALARY_SOURCES = frozenset({"api", "api_passive", "dom_plain"})
_HISTORY_INDEX_LOCK = threading.Lock()
_HISTORY_INDEX_CACHE = {}

LARGE_COMPANY_SCALES = frozenset({"1000-9999人", "10000人以上"})
MATURE_COMPANY_STAGES = frozenset({"已上市", "D轮及以上", "C轮"})
STARTUP_OR_GROWTH_STAGES = frozenset({"未融资", "天使轮", "A轮", "B轮", "不需要融资"})

_RECRUITER_TITLE_KEYWORDS = (
    "hrbp",
    "hrd",
    "hrm",
    "recruiter",
    "招聘负责人",
    "招聘经理",
    "招聘专家",
    "招聘主管",
    "招聘组长",
    "资深招聘",
    "人力资源总监",
    "人事负责人",
    "人事总监",
    "人事经理",
    "人事主管",
)
_BUSINESS_TITLE_KEYWORDS = (
    "部长",
    "vp",
    "副总裁",
    "总经理",
    "创始人",
    "合伙人",
    "cto",
    "ceo",
    "cpo",
    "首席",
    "主理人",
    "架构师",
    "业务负责人",
    "产品负责人",
    "技术负责人",
    "研发负责人",
    "算法负责人",
    "ai负责人",
)
_NON_BUSINESS_PREFIXES = ("人力", "人事", "行政", "招聘", "后勤")

_ATS_CODE_RE = re.compile(r"[\(（][A-Za-z]{1,3}\d{3,8}[\)）]")
_SALARY_RANGE_RE = re.compile(
    r"^\s*(\d+(?:\.\d+)?)\s*(?:[-~]\s*(\d+(?:\.\d+)?))?\s*[Kk](?:[·•]\s*(\d+)\s*薪)?"
)
_AGENCY_EXPLICIT_PHRASES = (
    "猎头代招",
    "猎头",
    "劳务派遣",
    "人才派遣",
    "人力外包",
    "项目外包",
    "软件外包",
    "外包驻场",
    "驻场开发",
    "驻场产品",
    "驻场服务",
    "驻场办公",
    "外派驻场",
    "灵活用工",
    "第三方外包",
    "甲方驻场",
)
_OUTSOURCE_NEG_PREFIXES = ("不", "非", "无", "拒", "不是", "并非", "无需", "管理", "对接", "协调")
_OUTSOURCE_SAFE_SUFFIXES = ("团队", "商", "供应商", "管理", "人员管理", "研发团队", "开发团队")
_OD_WORD_RE = re.compile(r"(?<![A-Za-z])OD(?![A-Za-z])")
_RESERVE_SOFT_RE = re.compile(r"(?:人才储备|简历储备|储备池|(?<![\w])兼职(?![\w]))")

_RESP_MARKERS = ("岗位职责", "工作职责", "职责描述", "工作内容", "主要职责", "你将负责")
_REQ_MARKERS = ("任职要求", "岗位要求", "职位要求", "任职资格", "资格要求", "我们希望你")
_BULLET_LINE_RE = re.compile(r"(?:^|\n)\s*(?:[1-9]\s*[.、．\)]|[①-⑩•\-])")

_SPECIFIC_DOMAIN_TERMS = (
    "llm", "rag", "agent", "prompt", "fine-tune", "finetune", "sft", "rlhf", "eval",
    "大模型", "智能体", "工作流", "知识库", "评测", "微调", "多模态", "向量", "mcp",
    "prd", "mvp", "roi", "dau", "mau", "gmv", "sop", "kpi", "okr", "api", "sdk", "sql",
    "python", "saas", "erp", "crm", "b端", "c端", "aigc", "nlp", "cv", "ocr", "asr", "tts",
    "中台", "商业化", "增长", "留存", "转化", "风控", "推荐", "搜索", "广告", "硬件", "嵌入式",
    "iot", "aiot", "固件", "供应链", "跨境", "电商", "金融", "医疗", "教育", "合规", "私有化",
)


def _is_truthy_flag(val):
    if val is None or isinstance(val, bool):
        return bool(val)
    if isinstance(val, (int, float)):
        return val != 0
    return str(val).strip().lower() not in ("", "0", "false", "none", "null")


def parse_salary_details(salary):
    """Parse salary text like '30-60K·16薪' into (min_k, max_k, months)."""
    text = str(salary or "").strip()
    m = _SALARY_RANGE_RE.match(text)
    if not m:
        return None, None, None
    lo = float(m.group(1))
    hi = float(m.group(2)) if m.group(2) else lo
    if hi < lo:
        lo, hi = hi, lo
    months = int(m.group(3)) if m.group(3) else None
    return lo, hi, months


def _resolve_active_signal(status, has_detail):
    """Map boss_active_status to (base_score, bucket, flag_code)."""
    s = str(status or "").strip()
    if not s:
        if has_detail:
            return 12, "unknown", None
        return 14, "no_detail", None

    if s in ("在线", "刚刚活跃"):
        return 32, "high", None
    if s in ("今日活跃", "今天活跃", "1日内活跃"):
        return 28, "high", None
    if s in ("昨日活跃", "昨天活跃", "2日内活跃", "3日内活跃"):
        return 23, "recent3d", None
    if s in ("本周活跃", "7日内活跃", "近一周活跃", "1周内活跃"):
        return 16, "week", None
    if s in ("2周内活跃", "半月内活跃"):
        return 8, "low", "LOW_ACTIVE"
    if s in ("本月活跃", "1月内活跃", "近一月活跃"):
        return 3, "zombie", "ZOMBIE_ACTIVE"
    if s in ("2月内活跃", "3月内活跃", "近三月活跃", "半年前活跃", "近半年活跃"):
        return 0, "zombie", "ZOMBIE_ACTIVE"

    day_match = re.match(r"^(\d+)\s*[日天]内活跃$", s)
    if day_match:
        days = int(day_match.group(1))
        if days <= 1:
            return 28, "high", None
        if days <= 3:
            return 23, "recent3d", None
        if days <= 7:
            return 16, "week", None
        if days <= 14:
            return 8, "low", "LOW_ACTIVE"
        return 3, "zombie", "ZOMBIE_ACTIVE"

    week_match = re.match(r"^(\d+)\s*周内活跃$", s)
    if week_match:
        weeks = int(week_match.group(1))
        if weeks <= 1:
            return 16, "week", None
        if weeks <= 2:
            return 8, "low", "LOW_ACTIVE"
        return 3, "zombie", "ZOMBIE_ACTIVE"

    month_match = re.match(r"^(\d+)\s*个?月内活跃$", s)
    if month_match:
        months = int(month_match.group(1))
        return (3 if months <= 1 else 0), "zombie", "ZOMBIE_ACTIVE"

    if "在线" in s:
        return 32, "high", None
    return 12, "unknown", None


def classify_boss_title(boss_title):
    """Classify recruiter title into ('business'|'recruiter'|'general', base_score)."""
    raw = str(boss_title or "").strip()
    lowered = raw.lower()
    if not raw:
        return "general", 5

    # 先识别专职 HR / 招聘，避免“人力资源总监”“招聘负责人”误归入业务负责人
    if any(kw in lowered for kw in _RECRUITER_TITLE_KEYWORDS):
        return "recruiter", 8

    if any(kw in lowered for kw in _BUSINESS_TITLE_KEYWORDS):
        return "business", 10

    if ("总监" in raw or "负责人" in raw) and not any(p in raw for p in _NON_BUSINESS_PREFIXES):
        return "business", 10

    return "general", 5


def detect_agency_or_outsource(job, detail=None):
    """Detect hunter/outsourcing/on-site agency signals without common substring false positives."""
    detail = detail or {}
    if _is_truthy_flag(job.get("goldHunter")) or _is_truthy_flag(detail.get("goldHunter")):
        return True, "平台官方猎头标识（goldHunter）", False
    if _is_truthy_flag(job.get("proxyJob")) or _is_truthy_flag(detail.get("proxyJob")):
        return True, "平台官方代招/外包标识（proxyJob）", False

    blob = "\n".join(
        str(x or "")
        for x in (
            job.get("title"),
            job.get("boss_name"),
            job.get("boss_title"),
            job.get("company_industry"),
            detail.get("jd"),
        )
    )

    for phrase in _AGENCY_EXPLICIT_PHRASES:
        if phrase in blob:
            return True, f"命中猎头/外包/驻场特征词「{phrase}」", False

    for match in re.finditer(r"外包", blob):
        prefix = blob[max(0, match.start() - 4):match.start()]
        suffix = blob[match.end():match.end() + 6]
        if any(prefix.endswith(neg) for neg in _OUTSOURCE_NEG_PREFIXES):
            continue
        if any(suffix.startswith(safe) for safe in _OUTSOURCE_SAFE_SUFFIXES):
            continue
        return True, "描述中存在明确外包岗位指向", False

    if _OD_WORD_RE.search(blob):
        return True, "命中独立词「OD」（疑似驻场/外包）", False

    reserve_match = _RESERVE_SOFT_RE.search(blob)
    return False, "", bool(reserve_match)


def _normalize_company_name(name):
    return re.sub(r"\s+", "", str(name or "")).lower()


def _shingles_for_jd(jd_text, k=12):
    cleaned = re.sub(r"\s+", "", str(jd_text or ""))
    if cleaned.startswith("职位描述"):
        cleaned = cleaned[4:]
    if len(cleaned) < 120:
        return set()
    return {cleaned[i:i + k] for i in range(len(cleaned) - k + 1)}


def detect_cross_company_duplicates(jobs, detail_by_id, detail_by_link, threshold=0.70):
    """Detect near-duplicate JDs posted under different company names."""
    entries = []
    for idx, job in enumerate(jobs):
        if not isinstance(job, dict):
            continue
        jid = str(job.get("job_id") or "").strip()
        link = str(job.get("job_link") or "").strip()
        detail = (jid and detail_by_id.get(jid)) or (link and detail_by_link.get(link)) or {}
        jd_text = str(detail.get("jd") or "").strip()
        if not jd_text:
            continue
        shingles = _shingles_for_jd(jd_text)
        if len(shingles) < 20:
            continue
        key = jid or f"__idx_{idx}"
        company = str(job.get("boss_name") or detail.get("company") or "").strip()
        entries.append({
            "key": key,
            "job_id": jid,
            "company": company,
            "norm_company": _normalize_company_name(company),
            "brand_id": str(job.get("encrypt_brand_id") or "").strip(),
            "title": str(job.get("title") or "").strip(),
            "shingles": shingles,
        })

    duplicates = {}
    n = len(entries)
    for i in range(n):
        a = entries[i]
        sa = a["shingles"]
        la = len(sa)
        for k in range(i + 1, n):
            b = entries[k]
            if a["norm_company"] and a["norm_company"] == b["norm_company"]:
                continue
            if a["brand_id"] and b["brand_id"] and a["brand_id"] == b["brand_id"]:
                continue
            sb = b["shingles"]
            lb = len(sb)
            # 长度比例下界预剪枝
            if min(la, lb) / max(la, lb) < threshold:
                continue
            inter = len(sa & sb)
            if not inter:
                continue
            jaccard = inter / (la + lb - inter)
            if jaccard >= threshold:
                sim = round(jaccard, 2)
                duplicates.setdefault(a["key"], []).append({
                    "company": b["company"] or "(未知公司)",
                    "title": b["title"],
                    "job_id": b["job_id"],
                    "similarity": sim,
                })
                duplicates.setdefault(b["key"], []).append({
                    "company": a["company"] or "(未知公司)",
                    "title": a["title"],
                    "job_id": a["job_id"],
                    "similarity": sim,
                })
    return duplicates


def build_history_stats(
    result_dir,
    current_jobs_file="",
    keyword="",
    city="",
    current_jobs=None,
    current_scraped_at="",
):
    """Read-only scan of historical boss_jobs_*.json for same keyword+city to compute lifespan."""
    stats = {}
    if not result_dir or not os.path.isdir(result_dir):
        return stats

    current_dt = _parse_snapshot_dt(current_jobs_file, current_scraped_at)
    norm_kw = str(keyword or "").strip().lower()
    norm_city = str(city or "").strip().lower()
    if not norm_kw and not norm_city:
        return stats

    snapshots = []
    try:
        names = sorted(os.listdir(result_dir))
    except OSError:
        return stats

    for name in names:
        if not name.startswith("boss_jobs_") or not _is_safe_json_filename(name):
            continue
        path = os.path.join(result_dir, name)
        if not os.path.isfile(path):
            continue
        try:
            payload = _read_json_safe(path)
        except (OSError, json.JSONDecodeError, ValueError):
            continue
        if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
            continue
        p_kw = str(payload.get("keyword") or "").strip().lower()
        p_city = str(payload.get("city") or "").strip().lower()
        if p_kw != norm_kw or p_city != norm_city:
            continue
        snap_dt = _parse_snapshot_dt(name, payload.get("scraped_at", ""))
        if current_dt is not None and snap_dt is not None and snap_dt > current_dt:
            continue
        snapshots.append((snap_dt, name, payload["jobs"]))

    if not snapshots and current_jobs:
        snapshots.append((current_dt, os.path.basename(str(current_jobs_file or "")), current_jobs))

    seen_per_job = {}
    for snap_dt, _name, job_items in snapshots:
        for item in job_items:
            if not isinstance(item, dict):
                continue
            jid = str(item.get("job_id") or "").strip()
            if not jid:
                continue
            bucket = seen_per_job.setdefault(jid, {"dts": [], "salaries": set()})
            if snap_dt is not None:
                bucket["dts"].append(snap_dt)
            sal = str(item.get("salary") or "").strip()
            if sal:
                bucket["salaries"].add(sal)

    if current_jobs:
        for item in current_jobs:
            if not isinstance(item, dict):
                continue
            jid = str(item.get("job_id") or "").strip()
            if not jid:
                continue
            bucket = seen_per_job.setdefault(jid, {"dts": [], "salaries": set()})
            if current_dt is not None and current_dt not in bucket["dts"]:
                bucket["dts"].append(current_dt)
            sal = str(item.get("salary") or "").strip()
            if sal:
                bucket["salaries"].add(sal)

    for jid, info in seen_per_job.items():
        dts = sorted(info["dts"])
        runs = max(len(dts), 1)
        span_days = 0
        first_seen_at = ""
        if dts:
            ref_end = current_dt or dts[-1]
            span_days = max(0, (ref_end.date() - dts[0].date()).days)
            first_seen_at = dts[0].strftime("%Y-%m-%d")
        stats[jid] = {
            "history_runs": runs,
            "history_span_days": span_days,
            "first_seen_at": first_seen_at,
            "salary_changed_in_history": len(info["salaries"]) > 1,
        }
    return stats


def _evaluate_jd_dimension(job, detail, has_jd, jd_text):
    positives = []
    risks = []
    skills_non_empty = bool(str(job.get("skills") or "").strip()) or bool(detail.get("skill_tags"))
    welfare_non_empty = bool(str(job.get("welfare") or "").strip())

    if not has_jd:
        score = 4 + (3 if skills_non_empty else 0) + (3 if welfare_non_empty else 0)
        risks.append("未关联详情 JD，信息密度待补充")
        return min(10, score), 0, positives, risks

    jd_len = len(jd_text)
    if 450 <= jd_len <= 2500:
        len_score = 7
        positives.append(f"JD 篇幅充实（{jd_len} 字）")
    elif 300 <= jd_len < 450 or jd_len > 2500:
        len_score = 5
    elif 180 <= jd_len < 300:
        len_score = 2
        risks.append(f"JD 描述偏短（{jd_len} 字）")
    else:
        len_score = 0
        risks.append(f"JD 过短（{jd_len} 字），信息不足")

    has_resp = any(m in jd_text for m in _RESP_MARKERS)
    has_req = any(m in jd_text for m in _REQ_MARKERS)
    bullet_count = len(_BULLET_LINE_RE.findall(jd_text))
    struct_score = (2 if has_resp else 0) + (2 if has_req else 0) + (2 if bullet_count >= 3 else 0)
    if has_resp and has_req:
        positives.append("岗位职责与任职要求结构完整")
    elif not has_resp and not has_req:
        risks.append("JD 缺少明确的职责/要求分段")

    jd_lower = jd_text.lower()
    term_hits = sum(1 for term in _SPECIFIC_DOMAIN_TERMS if term in jd_lower)
    term_score = min(8, (term_hits // 2) * 2)
    if term_hits >= 6:
        positives.append(f"包含具体业务/技术关键词（{term_hits} 项）")
    elif jd_len < 350 and term_hits < 2:
        risks.append("JD 偏模板化、缺少具体业务或技术细节")

    tag_score = (2 if skills_non_empty else 0) + (2 if welfare_non_empty else 0)
    total = min(25, len_score + struct_score + term_score + tag_score)
    return total, jd_len, positives, risks


def _parse_established_years(established_date, now_dt=None):
    """Parse established date string like '2018-05-12' into age in years (float or None)."""
    raw = str(established_date or "").strip()
    if not raw:
        return None
    m = re.search(r"(\d{4})\s*[-/.年]\s*(\d{1,2})(?:\s*[-/.月]\s*(\d{1,2}))?", raw)
    if not m:
        return None
    try:
        year = int(m.group(1))
        month = max(1, min(12, int(m.group(2))))
        day = max(1, min(28, int(m.group(3) or 1)))
        dt = datetime(year, month, day)
    except ValueError:
        return None
    ref = now_dt or datetime.now()
    delta_days = (ref - dt).days
    if delta_days < 0:
        return 0.0
    return round(delta_days / 365.25, 2)


def _parse_capital_wan(registered_capital):
    """Parse registered capital string like '1000万人民币' into amount in 万元 (float or None)."""
    raw = str(registered_capital or "").replace(",", "").replace("，", "").strip()
    if not raw:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)", raw)
    if not m:
        return None
    val = float(m.group(1))
    if "亿" in raw:
        val *= 10000.0
    elif "万" not in raw and val >= 10000:
        val /= 10000.0
    if "美元" in raw or "USD" in raw.upper():
        val *= 7.0
    return round(val, 2)


def _evaluate_salary_dimension(salary_text, salary_source, company_scale, company_stage):
    positives = []
    risks = []
    min_k, max_k, months = parse_salary_details(salary_text)
    ratio = round(max_k / min_k, 2) if (min_k and max_k and min_k > 0) else None

    src_norm = str(salary_source or "").strip().lower()
    is_trusted_plain = bool(str(salary_text or "").strip()) and src_norm in TRUSTED_PLAIN_SALARY_SOURCES
    src_score = 5 if is_trusted_plain else 0
    if not is_trusted_plain:
        risks.append("薪资非明文可信来源，需核实")

    is_large = str(company_scale or "").strip() in LARGE_COMPANY_SCALES
    is_listed = str(company_stage or "").strip() == "已上市"

    if ratio is None:
        span_score = 3
    elif ratio <= 1.67:
        span_score = 6
        positives.append(f"薪资区间收敛明确（{ratio:.2f}x）")
    elif ratio <= 2.0:
        if is_large:
            span_score = 5
        else:
            span_score = 2
            risks.append(f"非大厂薪资跨度偏宽（{ratio:.2f}x）")
    else:
        span_score = 0
        risks.append(f"薪资跨度过大（{ratio:.2f}x），需防宽薪虚标")

    if months is None:
        months_score = 2
    elif 13 <= months <= 16:
        months_score = 4
        positives.append(f"年薪结构明确（{months} 薪）")
    elif months >= 17:
        if is_large or is_listed:
            months_score = 3
        else:
            months_score = 0
            risks.append(f"高月薪结构（{months} 薪），建议核实底薪占比")
    else:
        months_score = 2

    if is_trusted_plain and span_score >= 5 and months is None:
        positives.append("明文薪资，预算透明度良好")

    total = min(15, src_score + span_score + months_score)
    return total, ratio, months, positives, risks


def evaluate_dataset_signals(jobs, details=None, history_stats=None):
    """Compute transparent 4-dimension validity signals for all jobs without mutating inputs."""
    jobs = jobs if isinstance(jobs, list) else []
    details = details if isinstance(details, list) else []
    history_stats = history_stats if isinstance(history_stats, dict) else {}

    detail_by_id = {}
    detail_by_link = {}
    for d in details:
        if not isinstance(d, dict):
            continue
        jid = str(d.get("job_id") or "").strip()
        link = str(d.get("job_link") or d.get("link") or "").strip()
        if jid and jid not in detail_by_id:
            detail_by_id[jid] = d
        if link and link not in detail_by_link:
            detail_by_link[link] = d

    boss_counts = Counter(
        str(j.get("encrypt_boss_id") or "").strip()
        for j in jobs
        if isinstance(j, dict) and str(j.get("encrypt_boss_id") or "").strip()
    )
    duplicates = detect_cross_company_duplicates(jobs, detail_by_id, detail_by_link)

    signals = {}
    for idx, job in enumerate(jobs):
        if not isinstance(job, dict):
            continue
        jid = str(job.get("job_id") or "").strip()
        link = str(job.get("job_link") or "").strip()
        key = jid or f"__idx_{idx}"
        detail = (jid and detail_by_id.get(jid)) or (link and detail_by_link.get(link)) or {}
        has_detail = bool(detail)
        jd_text = str(detail.get("jd") or "").strip()
        has_jd = bool(jd_text)

        positives = []
        risks = []
        flags = []

        # 停招/已关闭硬红旗检测
        job_status_val = str(job.get("job_status") or detail.get("job_status") or "").strip().lower()
        if job_status_val == "closed":
            flags.append("JOB_CLOSED")
            risks.append("该职位已关闭或停止招聘")

        # 维度一：招聘活跃与时效（35 分）
        effective_active = str(detail.get("boss_active_status") or job.get("boss_active_status") or "").strip()
        active_base, active_bucket, active_flag = _resolve_active_signal(effective_active, has_detail)
        if active_flag:
            flags.append(active_flag)

        if active_bucket == "high":
            positives.append(f"招聘者{effective_active}，响应概率高")
        elif active_bucket == "recent3d":
            positives.append(f"招聘者近 3 日内活跃（{effective_active}）")
        elif active_bucket == "low":
            risks.append(f"活跃度偏低（{effective_active}）")
        elif active_bucket == "zombie":
            risks.append(f"长期未活跃（{effective_active}），疑似僵尸或已停招")
        elif active_bucket == "no_detail":
            risks.append("未关联详情，活跃度未知")

        is_new_flag = job.get("is_new") is True
        new_bonus = 3 if (is_new_flag and active_bucket in ("high", "recent3d")) else 0
        if new_bonus:
            positives.append("本轮新放出岗位（NEW）且近期活跃")

        hist = history_stats.get(jid, {}) if jid else {}
        history_runs = int(hist.get("history_runs") or 1)
        history_span_days = int(hist.get("history_span_days") or 0)
        salary_changed = bool(hist.get("salary_changed_in_history"))
        hanging_penalty = 0
        if history_runs >= 2 and not salary_changed:
            if history_span_days >= 30:
                hanging_penalty = 8
                flags.append("LONG_HANGING")
                risks.append(f"历史已连续挂岗 {history_span_days} 天且未调整，需防长期储备")
            elif history_span_days >= 14:
                hanging_penalty = 4
                risks.append(f"历史已挂岗 {history_span_days} 天，建议确认 HC 进展")

        activity_score = max(0, min(35, active_base + new_bonus - hanging_penalty))

        # 维度二：招聘主体与岗位真实度（25 分）
        boss_title_raw = str(job.get("boss_title") or "").strip()
        role_kind, title_base = classify_boss_title(boss_title_raw)
        is_zombie = "ZOMBIE_ACTIVE" in flags
        title_score = title_base // 2 if is_zombie else title_base
        if role_kind == "business" and not is_zombie:
            positives.append(f"业务/用人负责人直招（{boss_title_raw}）")
        elif role_kind == "recruiter" and not is_zombie:
            positives.append(f"专职招聘对接（{boss_title_raw}）")

        title_text = str(job.get("title") or "")
        has_ats = bool(_ATS_CODE_RE.search(title_text)) or _is_truthy_flag(job.get("atsDirectPost"))
        ats_score = 3 if has_ats else 0
        if has_ats:
            positives.append("含企业内部招聘系统 HC 编号/直连特征")

        scale = str(job.get("company_scale") or "").strip()
        stage = str(job.get("company_stage") or "").strip()
        industry = str(job.get("company_industry") or "").strip()
        org_complete_score = (2 if scale else 0) + (2 if stage else 0)

        # 大厂/成熟背书 vs 初创高活跃直招：二选一最高 4 分，保持均衡
        is_mature_backing = stage in MATURE_COMPANY_STAGES or scale in LARGE_COMPANY_SCALES
        is_startup_direct = (
            stage in STARTUP_OR_GROWTH_STAGES
            and role_kind == "business"
            and active_bucket in ("high", "recent3d")
        )
        if is_mature_backing:
            endorsement_score = 4
            positives.append(f"企业规模/阶段背书清晰（{scale or stage}）")
        elif is_startup_direct:
            endorsement_score = 4
            positives.append("成长/初创团队核心负责人近期直招")
        elif scale and (role_kind == "recruiter" or stage == "不需要融资"):
            endorsement_score = 2
        else:
            endorsement_score = 0

        # V3.1 工商资历与实体透明度平滑融合（不突破维度二 25 分上限）
        established_raw = str(detail.get("established_date") or job.get("established_date") or "").strip()
        capital_raw = str(detail.get("registered_capital") or job.get("registered_capital") or "").strip()
        work_addr_raw = str(detail.get("work_address") or job.get("work_address") or "").strip()
        company_intro_raw = str(detail.get("company_intro") or job.get("company_intro") or "").strip()

        est_years = _parse_established_years(established_raw)
        cap_wan = _parse_capital_wan(capital_raw)
        young_company_penalty = 0
        if est_years is not None and est_years < 1.0 and not is_mature_backing:
            young_company_penalty = 3
            risks.append(f"公司成立不足 1 年（{established_raw}）且规模较小，建议核实业务稳定性")
        elif ((est_years is not None and est_years >= 3.0) or (cap_wan is not None and cap_wan >= 500.0)) and endorsement_score < 4:
            endorsement_score = min(4, endorsement_score + 2)
            biz_note = f"成立 {int(est_years)} 年+" if (est_years is not None and est_years >= 3.0) else f"注册资金 {capital_raw}"
            positives.append(f"实体工商资历较稳健（{biz_note}）")

        loc_parts = [p.strip() for p in str(job.get("location") or "").split("·")]
        has_district = len(loc_parts) >= 2 and bool(loc_parts[1])
        has_biz = len(loc_parts) >= 3 and bool(loc_parts[2])
        loc_score = (2 if has_district else 0) + (1 if has_biz else 0)
        if work_addr_raw and loc_score < 3:
            loc_score = 3
        if not has_district and not work_addr_raw:
            risks.append("工作地点未标注具体区县")

        if len(company_intro_raw) >= 80:
            positives.append("公司业务介绍完整")

        industry_score = 1 if (industry and industry != "其他行业") else 0

        is_agency, agency_reason, is_reserve_soft = detect_agency_or_outsource(job, detail)
        if is_agency:
            flags.append("AGENCY_OUTSOURCE")
            risks.append(agency_reason)
        reserve_penalty = 4 if is_reserve_soft else 0
        if is_reserve_soft:
            risks.append("存在人才储备/兼职表述，建议确认即时编制")

        anon_penalty = 3 if _is_truthy_flag(job.get("anonymous")) else 0
        if anon_penalty:
            risks.append("岗位为匿名发布，主体透明度较低")

        boss_id = str(job.get("encrypt_boss_id") or "").strip()
        boss_job_count = boss_counts.get(boss_id, 1) if boss_id else 1
        if boss_job_count >= 5:
            risks.append(f"同招聘者本批挂出 {boss_job_count} 个岗位，存在铺岗可能")

        authority_score = max(
            0,
            min(
                25,
                title_score
                + ats_score
                + org_complete_score
                + endorsement_score
                + loc_score
                + industry_score
                - reserve_penalty
                - anon_penalty
                - young_company_penalty,
            ),
        )

        # 维度三：JD 信息密度与诚意度（25 分）
        jd_score, jd_len, jd_pos, jd_risks = _evaluate_jd_dimension(job, detail, has_jd, jd_text)
        positives.extend(jd_pos)
        risks.extend(jd_risks)

        dup_list = duplicates.get(key, [])
        if dup_list:
            flags.append("CROSS_COMPANY_DUP")
            top_dup = dup_list[0]
            risks.append(
                f"与「{top_dup['company']}」JD 高度雷同（相似度 {int(round(top_dup['similarity'] * 100))}%）"
            )

        # 维度四：薪酬透明度与合理性（15 分）
        salary_text = str(job.get("salary") or detail.get("salary") or "").strip()
        salary_source = str(job.get("salary_source") or detail.get("salary_source") or "").strip()
        salary_score, ratio, months, sal_pos, sal_risks = _evaluate_salary_dimension(
            salary_text, salary_source, scale, stage
        )
        positives.extend(sal_pos)
        risks.extend(sal_risks)

        # 汇总与红旗封顶
        raw_score = int(round(activity_score + authority_score + jd_score + salary_score))
        final_score = raw_score
        capped_by = []
        for fcode in flags:
            cap = SIGNAL_FLAG_CAPS.get(fcode)
            if cap is not None and final_score > cap:
                final_score = cap
            if fcode in SIGNAL_FLAG_CAPS:
                capped_by.append(fcode)

        has_hard_flag = any(f in HARD_CAP_FLAGS for f in flags)
        if final_score >= 78 and not has_hard_flag:
            tier = "优"
        elif final_score >= 60:
            tier = "良"
        elif final_score >= 40:
            tier = "中"
        else:
            tier = "差"

        signals[key] = {
            "job_id": jid,
            "score": final_score,
            "raw_score": raw_score,
            "tier": tier,
            "tier_label": SIGNAL_TIER_LABELS[tier],
            "capped_by": capped_by,
            "subscores": {
                "activity": activity_score,
                "authority": authority_score,
                "jd_quality": jd_score,
                "salary": salary_score,
            },
            "positives": positives,
            "risks": risks,
            "flags": flags,
            "meta": {
                "effective_active_status": effective_active,
                "salary_span_ratio": ratio,
                "salary_months": months,
                "jd_length": jd_len,
                "duplicate_with": dup_list,
                "history_runs": history_runs,
                "history_span_days": history_span_days,
                "first_seen_at": hist.get("first_seen_at", "") if hist else "",
                "boss_job_count": boss_job_count,
            },
        }

    return signals


def _get_local_history_index(result_dir):
    """Build and cache a lightweight history lifespan + cross-company shingle index for result_dir."""
    if not result_dir or not os.path.isdir(result_dir):
        return {"history_by_id": {}, "shingle_entries": []}

    expanded = os.path.abspath(os.path.expanduser(result_dir))
    try:
        names = sorted(os.listdir(expanded))
    except OSError:
        return {"history_by_id": {}, "shingle_entries": []}

    sig_parts = []
    job_files = []
    detail_files = []
    for name in names:
        if name in SIDECAR_FILENAMES or not _is_safe_json_filename(name):
            continue
        if not (name.startswith("boss_jobs_") or name.startswith("boss_details_")):
            continue
        full = os.path.join(expanded, name)
        try:
            st = os.stat(full)
        except OSError:
            continue
        if not os.path.isfile(full):
            continue
        sig_parts.append((name, st.st_size, st.st_mtime_ns))
        if name.startswith("boss_jobs_"):
            job_files.append((name, full))
        else:
            detail_files.append((name, full))

    cache_key = (expanded, tuple(sig_parts))
    with _HISTORY_INDEX_LOCK:
        cached = _HISTORY_INDEX_CACHE.get(expanded)
        if cached and cached[0] == cache_key:
            return cached[1]

    seen_per_job = {}
    company_by_id = {}
    title_by_id = {}
    brand_by_id = {}
    for name, full in job_files:
        try:
            payload = _read_json_safe(full)
        except (OSError, json.JSONDecodeError, ValueError):
            continue
        if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
            continue
        snap_dt = _parse_snapshot_dt(name, payload.get("scraped_at", ""))
        for item in payload["jobs"]:
            if not isinstance(item, dict):
                continue
            jid = str(item.get("job_id") or "").strip()
            if not jid:
                continue
            bucket = seen_per_job.setdefault(jid, {"dts": [], "salaries": set()})
            if snap_dt is not None:
                bucket["dts"].append(snap_dt)
            sal = str(item.get("salary") or "").strip()
            if sal:
                bucket["salaries"].add(sal)
            if item.get("boss_name") and jid not in company_by_id:
                company_by_id[jid] = str(item.get("boss_name") or "").strip()
            if item.get("title") and jid not in title_by_id:
                title_by_id[jid] = str(item.get("title") or "").strip()
            if item.get("encrypt_brand_id") and jid not in brand_by_id:
                brand_by_id[jid] = str(item.get("encrypt_brand_id") or "").strip()

    now_dt = datetime.now()
    history_by_id = {}
    for jid, info in seen_per_job.items():
        dts = sorted(info["dts"])
        runs = max(len(dts), 1)
        span_days = max(0, (now_dt.date() - dts[0].date()).days) if dts else 0
        first_seen_at = dts[0].strftime("%Y-%m-%d") if dts else ""
        history_by_id[jid] = {
            "history_runs": runs,
            "history_span_days": span_days,
            "first_seen_at": first_seen_at,
            "salary_changed_in_history": len(info["salaries"]) > 1,
        }

    shingle_entries = []
    seen_det_ids = set()
    for _name, full in detail_files:
        try:
            det_list = _read_json_safe(full)
        except (OSError, json.JSONDecodeError, ValueError):
            continue
        if not isinstance(det_list, list):
            continue
        for det in det_list:
            if not isinstance(det, dict):
                continue
            jid = str(det.get("job_id") or "").strip()
            if jid and jid in seen_det_ids:
                continue
            jd_text = str(det.get("jd") or "").strip()
            if len(jd_text) < 120:
                continue
            shingles = _shingles_for_jd(jd_text)
            if len(shingles) < 20:
                continue
            if jid:
                seen_det_ids.add(jid)
            company = str(det.get("company") or company_by_id.get(jid, "")).strip()
            shingle_entries.append({
                "job_id": jid,
                "company": company,
                "norm_company": _normalize_company_name(company),
                "brand_id": brand_by_id.get(jid, ""),
                "title": str(det.get("title") or title_by_id.get(jid, "")).strip(),
                "shingles": shingles,
            })

    built = {"history_by_id": history_by_id, "shingle_entries": shingle_entries}
    with _HISTORY_INDEX_LOCK:
        _HISTORY_INDEX_CACHE[expanded] = (cache_key, built)
    return built


def _find_adhoc_cross_company_duplicates(jd_text, company, job_id, shingle_entries, threshold=0.70):
    shingles = _shingles_for_jd(jd_text)
    if len(shingles) < 20 or not shingle_entries:
        return []
    la = len(shingles)
    norm_co = _normalize_company_name(company)
    matches = []
    for entry in shingle_entries:
        if job_id and entry["job_id"] == job_id:
            continue
        if norm_co and entry["norm_company"] and norm_co == entry["norm_company"]:
            continue
        sb = entry["shingles"]
        lb = len(sb)
        if min(la, lb) / max(la, lb) < threshold:
            continue
        inter = len(shingles & sb)
        if not inter:
            continue
        jaccard = inter / (la + lb - inter)
        if jaccard >= threshold:
            matches.append({
                "company": entry["company"] or "(未知公司)",
                "title": entry["title"],
                "job_id": entry["job_id"],
                "similarity": round(jaccard, 2),
            })
    matches.sort(key=lambda x: x["similarity"], reverse=True)
    return matches[:5]


def evaluate_adhoc_signal(payload, *, result_dir=None, derived_job_id=""):
    """Evaluate single ad-hoc job validity using enhanced rules + local history cross-checks."""
    if not isinstance(payload, dict):
        return None

    jid = str(derived_job_id or payload.get("job_id") or "").strip() or "__adhoc__"
    company = str(payload.get("company") or payload.get("boss_name") or "").strip()
    salary = str(payload.get("salary") or "").strip()
    salary_source = str(payload.get("salary_source") or "").strip()
    if not salary_source and salary:
        salary_source = "dom_plain"

    skills_raw = payload.get("skills")
    if isinstance(skills_raw, list):
        skills_list = [str(s or "").strip() for s in skills_raw if str(s or "").strip()]
        skills_str = " | ".join(skills_list)
    else:
        skills_str = str(skills_raw or "").strip()
        skills_list = [s.strip() for s in re.split(r"[,，、/|；;\n]+", skills_str) if s.strip()]

    jd_text = str(payload.get("jd") or "").strip()
    job = {
        "job_id": jid,
        "title": str(payload.get("title") or "").strip(),
        "boss_name": company,
        "boss_title": str(payload.get("boss_title") or "").strip(),
        "boss_active_status": str(payload.get("boss_active_status") or "").strip(),
        "salary": salary,
        "salary_source": salary_source,
        "location": str(payload.get("location") or "").strip(),
        "company_scale": str(payload.get("company_scale") or "").strip(),
        "company_stage": str(payload.get("company_stage") or "").strip(),
        "company_industry": str(payload.get("company_industry") or payload.get("industry") or "").strip(),
        "skills": skills_str,
        "welfare": str(payload.get("welfare") or "").strip(),
        "job_link": str(payload.get("job_url") or payload.get("job_link") or "").strip(),
        "job_status": str(payload.get("job_status") or "open").strip(),
        "goldHunter": payload.get("goldHunter"),
        "proxyJob": payload.get("proxyJob"),
        "atsDirectPost": payload.get("atsDirectPost"),
        "anonymous": payload.get("anonymous"),
        "is_new": payload.get("is_new"),
    }
    detail = {
        "job_id": jid,
        "company": company,
        "salary": salary,
        "salary_source": salary_source,
        "location": job["location"],
        "boss_active_status": job["boss_active_status"],
        "skill_tags": skills_list,
        "jd": jd_text,
        "job_status": job["job_status"],
        "established_date": str(payload.get("established_date") or "").strip(),
        "registered_capital": str(payload.get("registered_capital") or "").strip(),
        "work_address": str(payload.get("work_address") or "").strip(),
        "company_intro": str(payload.get("company_intro") or "").strip(),
    }

    hist_index = _get_local_history_index(result_dir) if result_dir else {"history_by_id": {}, "shingle_entries": []}
    history_stats = {}
    if jid in hist_index["history_by_id"]:
        rec = dict(hist_index["history_by_id"][jid])
        # Count current real-time view as an observation if span >= 14 days
        rec["history_runs"] = max(int(rec.get("history_runs") or 1), 2 if rec.get("history_span_days", 0) >= 14 else 1)
        history_stats[jid] = rec

    sig_map = evaluate_dataset_signals([job], [detail], history_stats=history_stats)
    sig = sig_map.get(jid)
    if not sig:
        return None

    # Cross-check JD against historical local details from different companies
    dup_list = _find_adhoc_cross_company_duplicates(jd_text, company, jid, hist_index["shingle_entries"])
    if dup_list and "CROSS_COMPANY_DUP" not in sig["flags"]:
        sig["flags"].append("CROSS_COMPANY_DUP")
        top_dup = dup_list[0]
        sig["risks"].append(
            f"与本地历史库「{top_dup['company']}」JD 高度雷同（相似度 {int(round(top_dup['similarity'] * 100))}%）"
        )
        sig["meta"]["duplicate_with"] = dup_list
        cap = SIGNAL_FLAG_CAPS["CROSS_COMPANY_DUP"]
        if sig["score"] > cap:
            sig["score"] = cap
        if "CROSS_COMPANY_DUP" not in sig["capped_by"]:
            sig["capped_by"].append("CROSS_COMPANY_DUP")
        # Recompute tier after cap
        has_hard_flag = any(f in HARD_CAP_FLAGS for f in sig["flags"])
        if sig["score"] >= 78 and not has_hard_flag:
            sig["tier"] = "优"
        elif sig["score"] >= 60:
            sig["tier"] = "良"
        elif sig["score"] >= 40:
            sig["tier"] = "中"
        else:
            sig["tier"] = "差"
        sig["tier_label"] = SIGNAL_TIER_LABELS[sig["tier"]]

    return sig

