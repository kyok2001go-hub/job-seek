#!/usr/bin/env python3
"""Zero-token deterministic offline matching, hard-fail gating, and master/history base routing."""

from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Any

from .constants import DEFAULT_OUTPUT_DIR, _read_json_safe
from .domains import _NOISE_MASK_RE, _ascii_rx, evaluate_job_domain

_REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CAREER_BASE_DIR = _REPO_ROOT / "resume_studio" / "02_career_base"
DEFAULT_BASE_RESUMES_DIR = DEFAULT_CAREER_BASE_DIR / "base_resumes"

TEMPLATE_IDS = ("M1", "M2", "M3")
TEMPLATE_LABELS = {
    "M1": "M1·AI应用评测",
    "M2": "M2·B端中台管理",
    "M3": "M3·AI Native C端",
    "NONE": "无合适母版",
}
ROUTE_TIER_LABELS = {
    "DIRECT_SEND": "直投推荐",
    "PATCH_REUSE": "微调推荐",
    "FULL_TAILOR": "深度定制",
    "SKIP": "硬伤跳过",
}

_DUTY_HEADER_RE = re.compile(
    r"(?:岗位职责|工作职责|职责描述|工作内容|主要职责|你将负责)[:：]?"
)
_REQ_HEADER_RE = re.compile(
    r"(?:任职要求|岗位要求|职位要求|任职资格|岗位资格|资格要求|你需要具备|我们希望你)[:：]?"
)
_BONUS_HEADER_RE = re.compile(
    r"(?:加分项|优先条件|优先考虑|加分条件|有以下经验者优先|优先条件如下)[:：]?"
)
_SOFTENER_RE = re.compile(r"(?:优先|加分|更佳|熟悉即可|了解即可|加分项|非必须|不限)")
_TITLE_OR_TAG_SOFTENER_RE = re.compile(r"(?:优先|加分|更佳|非必须)")
_PM_ROLE_ALLOW_RE = re.compile(
    r"产品经理|产品专家|产品总监|产品负责人|产品策划|AI负责人|AI产品|产品架构|PM\b",
    re.I,
)
_NON_PM_ROLE_RE = re.compile(
    r"架构师|研发工程师|开发工程师|算法工程师|大模型工程师|前端|后端|全栈|测试工程师|QA|运维|SRE|"
    r"设计师|UI|UX|交互设计|视觉设计|原画|美术|"
    r"销售|商务|BD|售前|售后|客户成功|交付|Delivery|实施工程师|"
    r"运营|增长运营|内容运营|HR|招聘|人力|财务|会计|法务|行政|采购|供应链专员",
    re.I,
)

# 6 hard-gap dimensions grounded in guardrails.md (zero false claims of missing skills)
# Format: (code, label, zh_terms, ascii_terms)
_HARD_FAIL_RULES = (
    (
        "HARDWARE_EMBEDDED",
        "端侧/智能硬件量产",
        (
            "AI+硬件", "ai+硬件", "软硬件融合", "软硬件结合", "端侧硬件", "智能硬件",
            "硬件产品", "硬件量产", "嵌入式", "固件", "芯片量产", "传感器",
            "机器人本体", "具身智能", "消费电子硬件", "智能穿戴", "智能眼镜", "ai眼镜",
            "端侧部署", "芯片架构", "结构设计", "工业设计",
        ),
        ("NPU", "DSP", "MCU", "FPGA"),
    ),
    (
        "MODEL_TRAINING",
        "算法/大模型训练微调",
        (
            "模型训练", "预训练", "模型微调", "分布式训练", "算法研发", "量化蒸馏",
            "参数微调", "后训练", "强化学习训练", "基座模型研发", "大模型训练",
        ),
        ("SFT", "RLHF", "DPO", "LoRA", "PyTorch", "TensorFlow", "CUDA"),
    ),
    (
        "AI_INFRA_GATEWAY",
        "AI Infra/算力路由网关",
        (
            "算力路由", "推理引擎", "推理加速", "模型网关", "底层网关", "算力调度",
            "模型推理优化", "推理框架",
        ),
        ("AI Gateway", "vLLM", "TensorRT", "Triton"),
    ),
    (
        "PRESCHOOL_EDU",
        "3-6岁学前/幼教",
        ("幼教", "3-6岁", "3~6岁", "学前教育", "早教", "幼儿园"),
        (),
    ),
    (
        "HARD_SQL_DATA",
        "强SQL/数仓硬要求",
        (
            "精通SQL", "熟练SQL", "熟练使用SQL", "独立写SQL", "熟练编写SQL",
            "数仓建模", "精通Python", "熟练使用Python",
        ),
        ("Hive", "Spark", "Hadoop", "Presto", "ClickHouse"),
    ),
    (
        "VERTICAL_BARRIER",
        "强垂直行业壁垒",
        (
            "临床医疗", "医疗器械注册", "搜广推算法", "推荐系统策略", "风控模型策略",
            "量化交易", "自动驾驶", "智能驾驶", "车载座舱量产", "药物研发",
        ),
        (),
    ),
)

_FORBIDDEN_VOCAB = (
    ("Python", (), ("Python",)),
    ("SQL", (), ("SQL",)),
    ("SFT", (), ("SFT",)),
    ("RLHF", (), ("RLHF",)),
    ("PyTorch", (), ("PyTorch",)),
    ("LangChain", (), ("LangChain",)),
    ("Coze", (), ("Coze",)),
    ("Dify", (), ("Dify",)),
    ("A/B测试", ("a/b测试", "ab测试"), ("A/B Test",)),
    ("AI Gateway", (), ("AI Gateway",)),
    ("NPU", (), ("NPU",)),
    ("嵌入式", ("嵌入式",), ()),
    ("固件", ("固件",), ()),
    ("vLLM", (), ("vLLM",)),
    ("Hive", (), ("Hive",)),
    ("Spark", (), ("Spark",)),
)

def _build_group_rx(groups):
    """Compile multiple (key, asc_terms) pairs into one combined boundary regex."""
    parts = []
    group_map = {}
    for idx, (key, asc) in enumerate(groups):
        cleaned = [re.escape(t) for t in asc if t]
        if cleaned:
            gname = f"G{idx}"
            group_map[gname] = key
            parts.append(f"(?P<{gname}>{'|'.join(cleaned)})")
    if not parts:
        return None, group_map
    rx = re.compile(rf"(?<![A-Za-z0-9])(?:{'|'.join(parts)})(?![A-Za-z0-9])", re.IGNORECASE)
    return rx, group_map


_HARD_FAIL_ASCII_RX, _HARD_FAIL_GROUP_MAP = _build_group_rx(
    [(code, asc) for code, _lbl, _zh, asc in _HARD_FAIL_RULES if asc]
)
_FORBIDDEN_ASCII_RX, _FORBIDDEN_GROUP_MAP = _build_group_rx(
    [(label, asc) for label, _zh, asc in _FORBIDDEN_VOCAB if asc]
)

# 7 capability archetype dimensions (note: avoid noisy generic phrases like "跨团队协作")
_ARCHETYPE_LEXICON = {
    "Agent_RAG_Prompt": (
        ("智能体", "工作流", "知识库", "大模型", "提示词", "知识图谱", "问答", "检索增强", "ai应用", "ai套件", "多智能体", "工具调用", "流程编排"),
        ("Agent", "Workflow", "RAG", "Prompt", "LLM", "MCP", "Multi-Agent", "Function Calling"),
    ),
    "Eval_Metric": (
        ("评测", "评估", "坏例", "消融", "回归测试", "评测集", "指标体系", "效果优化", "校准", "回放", "真值"),
        ("Badcase", "Replay", "Eval", "MAE"),
    ),
    "B_SaaS_Arch": (
        ("b端", "多租户", "权限", "中台", "中后台", "工作台", "架构解耦", "商业化", "企业级", "企业服务", "租户", "企服"),
        ("SaaS", "ERP", "CRM", "SCRM", "B2B"),
    ),
    "PMO_TeamMgmt": (
        ("带教", "团队管理", "初级产品", "项目管理", "版本治理", "交付管控", "研发协同", "统筹产研", "产品负责人"),
        ("PMO",),
    ),
    "C_UX_Growth": (
        ("c端", "用户增长", "留存", "转化", "交互体验", "消费级", "出海", "海外", "营销agent", "互动", "产品感"),
        ("DAU", "ToC", "C2C", "CapCut", "Global"),
    ),
    "AIGC_Multimodal": (
        ("多模态", "视频", "音频", "字幕", "生图", "文生图", "文生视频", "剪辑", "内容创作", "播客", "思维导图", "短剧"),
        ("AIGC", "TTS", "ASR"),
    ),
    "Builder_Proto": (
        ("全栈", "开源", "独立开发", "原型", "产品构想", "个人项目", "从0到1", "快速验证"),
        ("Vibe Coding", "VibeCoding", "AI Coding", "AICoding", "AI Native", "Demo", "Cursor", "0-1"),
    ),
}

_ARCH_ZH = {
    dim: tuple(t.lower() for t in zh)
    for dim, (zh, _asc) in _ARCHETYPE_LEXICON.items()
}
_ARCH_ASCII_RX, _ARCH_GROUP_MAP = _build_group_rx(
    [(dim, asc) for dim, (_zh, asc) in _ARCHETYPE_LEXICON.items() if asc]
)
_HARD_FAIL_ZH_LIST = [
    (code, label, tuple(t.lower() for t in zh))
    for code, label, zh, _asc in _HARD_FAIL_RULES
]
_HARD_FAIL_LABEL_BY_CODE = {code: label for code, label, _zh, _asc in _HARD_FAIL_RULES}
_FORBIDDEN_ZH_LIST = [
    (label, tuple(t.lower() for t in zh))
    for label, zh, _asc in _FORBIDDEN_VOCAB
]

# Weights for the 3 Pareto master templates across the 7 dimensions
_TEMPLATE_DIM_WEIGHTS = {
    "M1": {
        "Agent_RAG_Prompt": 1.35,
        "Eval_Metric": 1.45,
        "B_SaaS_Arch": 0.65,
        "PMO_TeamMgmt": 0.35,
        "C_UX_Growth": 0.25,
        "AIGC_Multimodal": 0.45,
        "Builder_Proto": 0.85,
    },
    "M2": {
        "Agent_RAG_Prompt": 0.70,
        "Eval_Metric": 0.30,
        "B_SaaS_Arch": 1.45,
        "PMO_TeamMgmt": 1.45,
        "C_UX_Growth": 0.20,
        "AIGC_Multimodal": 0.15,
        "Builder_Proto": 0.25,
    },
    "M3": {
        "Agent_RAG_Prompt": 0.75,
        "Eval_Metric": 0.35,
        "B_SaaS_Arch": 0.25,
        "PMO_TeamMgmt": 0.20,
        "C_UX_Growth": 1.45,
        "AIGC_Multimodal": 1.40,
        "Builder_Proto": 1.25,
    },
}

# Title / top-tag archetype anchors (prevent generic body words causing M2 ties on C-end Agent roles)
_TITLE_ANCHORS = {
    "M1": (("智能体", "知识库", "评测", "评估", "工作流", "大模型", "企业ai"), ("Agent", "RAG", "Eval", "LLM")),
    "M2": (("b端", "中台", "中后台", "企服", "工作台", "商业化", "项目"), ("SaaS", "ERP", "CRM", "SCRM", "B2B", "PMO")),
    "M3": (("c端", "出海", "海外", "消费级", "互动", "内容", "营销", "剪辑", "生图", "语音", "社区"), ("AIGC", "AI Native", "C端", "ToC", "TTS")),
}
_COMPILED_TITLE_ANCHORS = {
    tpl: (tuple(t.lower() for t in zh), _ascii_rx(asc))
    for tpl, (zh, asc) in _TITLE_ANCHORS.items()
}

# Legal skill vocabulary backed by candidate's career facts (~35 standard terms)
# Each entry: (display_term, zh_terms, ascii_terms)
_LEGAL_VOCAB = (
    ("Agent", ("智能体", "多智能体", "工具调用"), ("Agent", "Multi-Agent", "Function Calling")),
    ("Workflow", ("工作流", "流程编排"), ("Workflow",)),
    ("RAG", ("检索增强",), ("RAG",)),
    ("Prompt", ("提示词",), ("Prompt",)),
    ("大模型", ("大模型", "大语言模型"), ("LLM",)),
    ("知识库", ("知识库", "垂直知识库"), ()),
    ("知识图谱", ("知识图谱",), ()),
    ("评测体系", ("评测", "模型评测", "效果评估", "评测集"), ("Eval",)),
    ("Badcase分析", ("坏例", "badcase归因"), ("Badcase",)),
    ("消融验证", ("消融", "消融实验", "对比实验"), ()),
    ("多模态", ("多模态",), ()),
    ("AIGC", ("图像生成", "文生图", "视频摘要", "内容生成"), ("AIGC",)),
    ("音视频内容", ("音视频", "视频字幕", "音频", "视频"), ()),
    ("AI交互体验", ("互动", "交互体验", "对话体验"), ()),
    ("AI Coding", ("全栈", "原型验证", "开源项目"), ("AI Coding", "AICoding", "Vibe Coding", "VibeCoding", "AI Native")),
    ("SaaS", ("多端saas", "企业服务", "企服"), ("SaaS",)),
    ("B端架构", ("b端", "系统架构", "架构解耦"), ("B2B",)),
    ("C端产品", ("c端", "消费级", "c端体验"), ("ToC",)),
    ("中台", ("中台", "中后台", "工作台"), ()),
    ("多租户权限", ("多租户", "权限隔离", "权限管理", "rbac"), ()),
    ("商业化", ("商业化", "分层定价", "付费转化", "会员定价", "会员体系"), ()),
    ("SCRM", (), ("SCRM", "CRM")),
    ("ERP", (), ("ERP",)),
    ("DAU增长", ("用户增长", "留存", "活跃度", "裂变", "用户分层"), ("DAU",)),
    ("0-1落地", ("从0到1", "0到1", "从零到一"), ("0-1",)),
    ("在线教育", ("在线教育", "教研", "训练营", "学习路径", "题库", "实训"), ()),
    ("数据分析", ("数据分析", "指标体系", "数据看板", "归因分析", "漏斗分析", "埋点", "指标搭建"), ()),
    ("项目管理", ("项目管理", "版本治理", "敏捷", "跨团队协作", "排期"), ("PMO",)),
    ("团队带教", ("带教", "初级产品", "团队管理"), ()),
    ("灰度发布", ("灰度", "灰度发布", "小迭代"), ()),
    ("批量提效", ("批量", "效率提升", "后台提效"), ()),
    ("出海/海外", ("出海", "海外", "国际化", "全球化", "跨境", "独立站"), ("Global", "Shopify")),
    ("用户反馈闭环", ("用户反馈", "工单归因", "满意度"), ()),
    ("防泄露验证", ("防泄露", "留出验证", "回放"), ("Replay",)),
    ("防幻觉安全", ("防幻觉", "幻觉", "内容安全", "安全合规", "护栏"), ()),
)

_LEGAL_ZH_LIST = [
    (label, tuple(t.lower() for t in zh))
    for label, zh, _asc in _LEGAL_VOCAB
    if zh
]
_LEGAL_ASCII_RX, _LEGAL_GROUP_MAP = _build_group_rx(
    [(label, asc) for label, _zh, asc in _LEGAL_VOCAB if asc]
)


def _extract_legal_terms(text_raw: str) -> list[str]:
    if not text_raw:
        return []
    text_lower = text_raw.lower()
    seen: set[str] = set()
    for label, zh_terms in _LEGAL_ZH_LIST:
        for term in zh_terms:
            if term in text_lower:
                seen.add(label)
                break
    if _LEGAL_ASCII_RX is not None:
        for m in _LEGAL_ASCII_RX.finditer(text_raw):
            label = _LEGAL_GROUP_MAP.get(m.lastgroup or "")
            if label:
                seen.add(label)
    return [label for label, _zh, _asc in _LEGAL_VOCAB if label in seen]

# Cold-start baseline keyword sets per master template (used when base_resumes/*.json not generated yet)
_COLD_START_TEMPLATE_TERMS = {
    "M1": {
        "Agent", "Workflow", "RAG", "Prompt", "大模型", "知识库", "评测体系", "Badcase分析",
        "消融验证", "多模态", "AIGC", "AI Coding", "SaaS", "B端架构", "多租户权限",
        "商业化", "DAU增长", "0-1落地", "在线教育", "数据分析", "项目管理", "批量提效",
        "用户反馈闭环", "防泄露验证", "防幻觉安全",
    },
    "M2": {
        "大模型", "Workflow", "知识库", "SaaS", "B端架构", "中台", "多租户权限",
        "商业化", "SCRM", "DAU增长", "0-1落地", "在线教育", "数据分析",
        "项目管理", "团队带教", "灰度发布", "批量提效", "用户反馈闭环", "AIGC",
    },
    "M3": {
        "Agent", "Workflow", "Prompt", "大模型", "多模态", "AIGC", "音视频内容",
        "AI交互体验", "AI Coding", "C端产品", "DAU增长", "0-1落地", "在线教育",
        "用户反馈闭环", "评测体系", "消融验证", "防泄露验证", "出海/海外", "防幻觉安全",
    },
}

_DOMAIN_AFFINITY = {
    "在线教育": 20,
    "Agent/AI平台": 19,
    "CRM/企服/SaaS": 18,
    "AIGC/多模态": 18,
    "工业/制造/芯片": 15,
    "广告/营销/增长": 14,
    "社交/文娱/游戏": 13,
    "电商/消费/零售": 13,
    "跨境/出海": 13,
    "ERP/供应链/物流": 12,
    "语音/对话AI": 12,
    "搜索/推荐/数据": 11,
    "政务/安全/通信": 9,
    "本地生活/文旅/服务": 9,
    "金融/风控/财税": 8,
    "房产/建筑/物业": 8,
    "能源/化工/环保": 7,
    "智能硬件/AIoT": 6,
    "医疗/大健康": 6,
    "汽车/智驾/出行": 5,
}


def _strip_prefix_and_noise(jd_text: str, skills_text: str) -> str:
    text = str(jd_text or "")
    if skills_text:
        tokens = [t.strip() for t in str(skills_text).replace("｜", "|").split("|") if t.strip()]
        prefix = " ".join(tokens)
        if prefix and text.startswith(prefix):
            text = text[len(prefix):].lstrip()
    return _NOISE_MASK_RE.sub(" ", text)


def slice_jd_sections(job: dict[str, Any], detail: dict[str, Any] | None = None) -> dict[str, str]:
    """Slice job + detail into weighted structural zones with noise masking."""
    j = job if isinstance(job, dict) else {}
    d = detail if isinstance(detail, dict) else {}

    title = str(j.get("title") or "").strip()
    skills = str(j.get("skills") or "").strip()
    skill_tags = d.get("skill_tags") if isinstance(d.get("skill_tags"), list) else []
    tags_joined = " ".join(str(x or "").strip() for x in skill_tags if str(x or "").strip())

    raw_jd = _strip_prefix_and_noise(str(d.get("jd") or ""), skills)
    lines = [ln.strip() for ln in raw_jd.splitlines() if ln.strip()]
    first_line = lines[0] if lines else ""
    top_tag_line = first_line if ("|" in first_line or "｜" in first_line) and len(first_line) <= 80 else ""

    title_and_tags = " | ".join(p for p in (title, skills, tags_joined, top_tag_line) if p)

    req_match = _REQ_HEADER_RE.search(raw_jd)
    if req_match:
        pre_req = raw_jd[: req_match.start()].strip()
        post_req = raw_jd[req_match.end():].strip()
    else:
        pre_req = raw_jd
        post_req = ""

    duty_match = _DUTY_HEADER_RE.search(pre_req)
    duty_text = pre_req[duty_match.end():].strip() if duty_match else pre_req
    duty_opening = duty_text[:240]

    bonus_match = _BONUS_HEADER_RE.search(post_req)
    if bonus_match:
        req_main = post_req[: bonus_match.start()].strip()
        bonus_text = post_req[bonus_match.end():].strip()
    else:
        req_main = post_req
        bonus_text = ""

    return {
        "title": title,
        "title_and_tags": title_and_tags,
        "duty_text": duty_text,
        "duty_opening": duty_opening,
        "req_main": req_main,
        "bonus_text": bonus_text,
        "full_clean": raw_jd,
    }


def _is_softened(text: str, start: int, end: int, rx: re.Pattern) -> bool:
    ctx_lo = max(0, start - 8)
    ctx_hi = min(len(text), end + 8)
    return bool(rx.search(text[ctx_lo:ctx_hi]))


def detect_hard_fails(sections: dict[str, str], job: dict[str, Any] | None = None, detail: dict[str, Any] | None = None) -> tuple[list[dict[str, str]], list[str]]:
    """Detect full-position Hard Fails (title, duty_opening/duty, req_main) with 6-char softening."""
    hard_fails_by_code: dict[str, tuple[int, dict[str, str]]] = {}
    zones = (
        (0, "title", sections.get("title_and_tags", ""), _TITLE_OR_TAG_SOFTENER_RE),
        (1, "duty_opening", sections.get("duty_opening", ""), _TITLE_OR_TAG_SOFTENER_RE),
        (2, "duty_text", sections.get("duty_text", ""), _SOFTENER_RE),
        (3, "req_main", sections.get("req_main", ""), _SOFTENER_RE),
    )

    for z_ord, zone_name, z_text, soft_rx in zones:
        if not z_text:
            continue
        z_lower = z_text.lower()
        # 1. Chinese literals
        for code, label, zh_terms in _HARD_FAIL_ZH_LIST:
            if code in hard_fails_by_code:
                continue
            for term in zh_terms:
                idx = z_lower.find(term)
                while idx != -1:
                    if not _is_softened(z_text, idx, idx + len(term), soft_rx):
                        hard_fails_by_code[code] = (
                            z_ord,
                            {
                                "code": code,
                                "label": label,
                                "zone": zone_name,
                                "token": z_text[idx:idx + len(term)],
                                "summary": f"{label}({z_text[idx:idx + len(term)]})",
                            },
                        )
                        break
                    idx = z_lower.find(term, idx + len(term))
                if code in hard_fails_by_code:
                    break
        # 2. Combined ASCII boundary scan (1 pass per zone)
        if _HARD_FAIL_ASCII_RX is not None:
            for m in _HARD_FAIL_ASCII_RX.finditer(z_text):
                code = _HARD_FAIL_GROUP_MAP.get(m.lastgroup or "")
                if not code or code in hard_fails_by_code:
                    continue
                if not _is_softened(z_text, m.start(), m.end(), soft_rx):
                    tok = m.group(0)
                    label = _HARD_FAIL_LABEL_BY_CODE[code]
                    hard_fails_by_code[code] = (
                        z_ord,
                        {
                            "code": code,
                            "label": label,
                            "zone": zone_name,
                            "token": tok,
                            "summary": f"{label}({tok})",
                        },
                    )

    hard_fails = [
        hard_fails_by_code[code][1]
        for code, _lbl, _zh in _HARD_FAIL_ZH_LIST
        if code in hard_fails_by_code
    ]

    # Detect non-softened Forbidden words in core sections (title + duty_text + req_main)
    core_blob = "\n".join(
        p for p in (sections.get("title_and_tags", ""), sections.get("duty_text", ""), sections.get("req_main", "")) if p
    )
    core_lower = core_blob.lower()
    forbidden_seen: set[str] = set()
    for label, zh_terms in _FORBIDDEN_ZH_LIST:
        for term in zh_terms:
            idx = core_lower.find(term)
            while idx != -1:
                if not _is_softened(core_blob, idx, idx + len(term), _SOFTENER_RE):
                    forbidden_seen.add(label)
                    break
                idx = core_lower.find(term, idx + len(term))
            if label in forbidden_seen:
                break
    if _FORBIDDEN_ASCII_RX is not None and core_blob:
        for m in _FORBIDDEN_ASCII_RX.finditer(core_blob):
            label = _FORBIDDEN_GROUP_MAP.get(m.lastgroup or "")
            if label and label not in forbidden_seen:
                if not _is_softened(core_blob, m.start(), m.end(), _SOFTENER_RE):
                    forbidden_seen.add(label)

    forbidden_hits = [label for label, _zh, _asc in _FORBIDDEN_VOCAB if label in forbidden_seen]
    return hard_fails, forbidden_hits


def _load_redacted_names() -> list[str]:
    guardrails_path = DEFAULT_CAREER_BASE_DIR / "guardrails.md"
    if not guardrails_path.is_file():
        return []
    try:
        text = guardrails_path.read_text(encoding="utf-8")
    except OSError:
        return []
    names: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not any(tag in stripped for tag in ("禁写客户", "脱敏名单", "禁写名称")):
            continue
        cleaned_line = re.sub(r"（[^）]*）\s*。?\s*$", "", stripped)
        for token in re.findall(r"`([^`]+)`", cleaned_line):
            clean = token.strip()
            if not clean or "/" in clean or re.search(r"\.(?:md|py|json|docx|txt)$", clean, re.IGNORECASE):
                continue
            if clean not in names:
                names.append(clean)
    return names


def _resume_json_to_text(data: dict[str, Any]) -> str:
    parts: list[str] = []
    if data.get("target_role"):
        parts.append(str(data["target_role"]))
    for sec in ("work_experiences", "project_experiences"):
        for entry in data.get(sec) or []:
            if not isinstance(entry, dict):
                continue
            for k in ("company", "name", "role", "summary"):
                if entry.get(k):
                    parts.append(str(entry[k]))
            for b in entry.get("bullets") or []:
                if b:
                    parts.append(str(b))
    return "\n".join(parts)


def load_base_candidates(
    base_resumes_dir: str | Path | None = None,
    outputs_dir: str | Path | None = None,
    redacted_names: list[str] | None = None,
) -> dict[str, Any]:
    """Pre-scan master base_resumes/manifest.json and audited historical 04_outputs/*/tailored_experience.json once."""
    base_dir = Path(base_resumes_dir) if base_resumes_dir is not None else DEFAULT_BASE_RESUMES_DIR
    out_dir = Path(outputs_dir) if outputs_dir is not None else Path(DEFAULT_OUTPUT_DIR)
    blacklist = _load_redacted_names() if redacted_names is None else [x.strip() for x in redacted_names if str(x).strip()]

    master_terms = {tpl: set(terms) for tpl, terms in _COLD_START_TEMPLATE_TERMS.items()}
    candidates: list[dict[str, Any]] = []

    manifest_path = base_dir / "manifest.json"
    if manifest_path.is_file():
        try:
            manifest = _read_json_safe(str(manifest_path))
        except (OSError, ValueError):
            manifest = {}
        entries = manifest.get("masters") if isinstance(manifest, dict) else None
        if isinstance(entries, dict):
            iter_items = [{"template": k, **(v if isinstance(v, dict) else {})} for k, v in entries.items()]
        elif isinstance(entries, list):
            iter_items = entries
        else:
            iter_items = []
        for item in iter_items:
            if not isinstance(item, dict):
                continue
            tpl = str(item.get("template") or item.get("id") or "").strip().upper()
            rel_json = str(item.get("json_path") or item.get("json") or "").strip()
            if not rel_json:
                continue
            cand_path = Path(rel_json) if os.path.isabs(rel_json) else (base_dir / rel_json)
            if not cand_path.is_file():
                continue
            try:
                jdata = _read_json_safe(str(cand_path))
            except (OSError, ValueError):
                continue
            if not isinstance(jdata, dict) or not jdata.get("work_experiences"):
                continue
            text = _resume_json_to_text(jdata)
            terms = set(_extract_legal_terms(text))
            if tpl in master_terms and terms:
                master_terms[tpl] = terms
            candidates.append({
                "path": str(cand_path),
                "display_path": str(item.get("display_path") or cand_path.as_posix()),
                "source": "master",
                "template": tpl if tpl in TEMPLATE_IDS else "",
                "job_id": "",
                "target_role": str(jdata.get("target_role") or ""),
                "terms": terms,
                "domains": set(item.get("domains") or []),
            })

    if out_dir.is_dir():
        try:
            subdirs = sorted((d for d in out_dir.iterdir() if d.is_dir() and not d.name.startswith(".")), key=lambda p: p.name, reverse=True)
        except OSError:
            subdirs = []
        for subdir in subdirs:
            exp_json = subdir / "tailored_experience.json"
            if not exp_json.is_file():
                continue
            try:
                jdata = _read_json_safe(str(exp_json))
            except (OSError, ValueError):
                continue
            if not isinstance(jdata, dict) or not isinstance(jdata.get("work_experiences"), list) or not jdata["work_experiences"]:
                continue
            text = _resume_json_to_text(jdata)
            if blacklist and any(name in text for name in blacklist):
                continue
            terms = set(_extract_legal_terms(text))
            hist_domains: set[str] = set()
            snap_path = subdir / "jd_snapshot.json"
            snap_jid = str(jdata.get("job_id") or "")
            if snap_path.is_file():
                try:
                    snap = _read_json_safe(str(snap_path))
                    if isinstance(snap, dict):
                        snap_jid = str(snap.get("job_id") or snap_jid)
                        dom = evaluate_job_domain({"title": snap.get("title", ""), "company_industry": snap.get("company_industry", "")}, snap)
                        hist_domains.update(dom.get("tags") or [])
                except (OSError, ValueError):
                    pass
            try:
                rel_disp = exp_json.relative_to(_REPO_ROOT).as_posix()
            except ValueError:
                rel_disp = exp_json.as_posix()
            candidates.append({
                "path": str(exp_json),
                "display_path": rel_disp,
                "source": "history",
                "template": "",
                "job_id": snap_jid,
                "target_role": str(jdata.get("target_role") or ""),
                "terms": terms,
                "domains": hist_domains,
            })

    return {
        "master_terms": master_terms,
        "candidates": candidates,
        "has_masters": any(c["source"] == "master" for c in candidates),
    }


def select_best_patch_base(
    jd_legal_terms: list[str],
    best_template: str,
    domain_tags: list[str],
    base_pool: dict[str, Any],
    job_id: str = "",
) -> tuple[str, str]:
    """Select the closest base JSON from master base_resumes and audited 04_outputs history."""
    candidates = (base_pool or {}).get("candidates") or []
    if not candidates:
        return "", "cold_start"

    jd_set = set(jd_legal_terms)
    dom_set = set(domain_tags or [])
    best_cand = None
    best_rank = (-1, -1, -1)

    for cand in candidates:
        overlap_kw = len(jd_set & cand["terms"]) if jd_set else 0
        overlap_dom = len(dom_set & cand["domains"]) if dom_set else 0
        tpl_match = 1 if (best_template in TEMPLATE_IDS and cand.get("template") == best_template) else 0
        same_job = 1 if (job_id and cand.get("job_id") == job_id) else 0
        # Rank prefers keyword coverage + domain affinity + matching template archetype (+ same-job tiebreak)
        rank = (
            overlap_kw * 3 + overlap_dom * 5 + tpl_match * 4 + same_job * 2,
            1 if cand["source"] == "history" else 0,
            overlap_kw,
        )
        if rank > best_rank:
            best_rank = rank
            best_cand = cand

    if best_cand is None:
        return "", "cold_start"
    return best_cand["display_path"], best_cand["source"]


def _compute_archetype_scores(sections: dict[str, str]) -> tuple[dict[str, int], dict[str, float]]:
    zones = (
        ("title", sections.get("title_and_tags", ""), 3.0),
        ("duty", sections.get("duty_text", ""), 1.5),
        ("req", sections.get("req_main", ""), 1.0),
        ("bonus", sections.get("bonus_text", ""), 0.4),
    )

    dim_strength: dict[str, float] = {dim: 0.0 for dim in _ARCHETYPE_LEXICON}
    for _zname, ztext, zw in zones:
        if not ztext:
            continue
        zlow = ztext.lower()
        zone_asc_dims: dict[str, int] = {}
        if _ARCH_ASCII_RX is not None:
            for m in _ARCH_ASCII_RX.finditer(ztext):
                d = _ARCH_GROUP_MAP.get(m.lastgroup or "")
                if d and zone_asc_dims.get(d, 0) < 1:
                    zone_asc_dims[d] = 1
        for dim, zh_terms in _ARCH_ZH.items():
            hit_count = zone_asc_dims.get(dim, 0)
            for t in zh_terms:
                if t in zlow:
                    hit_count += 1
                    if hit_count >= 3:
                        break
            if hit_count:
                dim_strength[dim] += zw * min(hit_count, 3)

    for dim in dim_strength:
        dim_strength[dim] = min(6.0, dim_strength[dim])

    total_signal = sum(dim_strength.values())
    title_text = sections.get("title_and_tags", "")
    title_low = title_text.lower()
    has_pm_title = bool(_PM_ROLE_ALLOW_RE.search(title_text))

    raw_scores: dict[str, int] = {}
    for tpl in TEMPLATE_IDS:
        weights = _TEMPLATE_DIM_WEIGHTS[tpl]
        weighted_sum = sum(dim_strength[d] * weights[d] for d in _ARCHETYPE_LEXICON)
        if total_signal <= 0.1:
            base = 6.0 if has_pm_title else 0.0
        else:
            # Normalize against both absolute signal depth and relative share
            abs_part = min(28.0, weighted_sum * 2.1)
            rel_part = min(10.0, (weighted_sum / (total_signal + 1.5)) * 10.5)
            base = abs_part + rel_part

        zh_anc, asc_anc = _COMPILED_TITLE_ANCHORS[tpl]
        anc_hits = sum(1 for t in zh_anc if t in title_low)
        if asc_anc is not None:
            anc_hits += len(asc_anc.findall(title_text))
        title_bonus = min(8.0, anc_hits * 3.0)
        raw_scores[tpl] = max(0, min(40, int(round(base + title_bonus))))

    return raw_scores, dim_strength


def evaluate_job_match(
    job: dict[str, Any],
    detail: dict[str, Any] | None = None,
    *,
    domain_info: dict[str, Any] | None = None,
    annotation: dict[str, Any] | None = None,
    base_pool: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate offline template match (M1/M2/M3), hard fails, route tier, and base recommendation."""
    j = job if isinstance(job, dict) else {}
    d = detail if isinstance(detail, dict) else {}
    pool = base_pool if base_pool is not None else load_base_candidates()

    sections = slice_jd_sections(j, d)
    hard_fails, forbidden_hits = detect_hard_fails(sections, j, d)
    dom = domain_info if isinstance(domain_info, dict) else evaluate_job_domain(j, d)
    domain_tags = list(dom.get("tags") or [])

    arch_scores, dim_strength = _compute_archetype_scores(sections)
    total_signal = sum(dim_strength.values())

    # Extract core JD legal keywords prioritized across title + duty + req_main
    priority_text = "\n".join(
        p for p in (sections["title_and_tags"], sections["duty_text"], sections["req_main"]) if p
    )
    jd_legal_terms = _extract_legal_terms(priority_text)
    if not jd_legal_terms and sections["bonus_text"]:
        jd_legal_terms = _extract_legal_terms(sections["bonus_text"])

    master_terms = pool.get("master_terms") or _COLD_START_TEMPLATE_TERMS

    # Role mismatch gate: block obvious non-PM titles (architect/engineer/designer/sales/delivery)
    title_raw = str(j.get("title") or "").strip()
    role_mismatch = bool(
        title_raw and _NON_PM_ROLE_RE.search(title_raw) and not _PM_ROLE_ALLOW_RE.search(title_raw)
    )
    if role_mismatch:
        hard_fails = list(hard_fails) + [
            {
                "code": "ROLE_MISMATCH",
                "label": "非目标职能",
                "zone": "title",
                "token": title_raw,
                "summary": f"非目标职能({title_raw})",
            }
        ]

    has_any_signal = (total_signal > 0.1) or bool(jd_legal_terms) or bool(domain_tags)

    # Dim 3: Industry/domain affinity (0-20)
    if domain_tags:
        domain_score = max(_DOMAIN_AFFINITY.get(tag, 12) for tag in domain_tags)
    elif has_any_signal:
        domain_score = 8
    else:
        domain_score = 0

    # Dim 4: Penalty
    hf_count = len(hard_fails)
    hf_penalty = -35 if hf_count >= 2 else (-15 if hf_count == 1 else 0)
    # Count forbidden terms not already represented by a Hard Fail category
    non_role_hf = hf_count - (1 if role_mismatch else 0)
    fb_penalty = -min(12, max(0, len(forbidden_hits) - non_role_hf) * 3) if forbidden_hits else 0
    total_penalty = max(-35, hf_penalty + fb_penalty)

    template_scores: dict[str, int] = {}
    tpl_details: dict[str, dict[str, Any]] = {}
    for tpl in TEMPLATE_IDS:
        t_vocab = master_terms.get(tpl, _COLD_START_TEMPLATE_TERMS[tpl])
        if jd_legal_terms:
            hit_cnt = sum(1 for kw in jd_legal_terms if kw in t_vocab)
            kw_score = min(30, int(round(30 * (hit_cnt / len(jd_legal_terms)))))
            missing = [kw for kw in jd_legal_terms if kw not in t_vocab][:5]
        else:
            kw_score = 0
            missing = []

        raw_total = arch_scores[tpl] + kw_score + domain_score + total_penalty
        capped = max(0, min(100, raw_total))
        if not has_any_signal:
            capped = 0
        elif role_mismatch or hf_count >= 2:
            capped = min(45, capped)
        elif hf_count == 1:
            capped = min(79, capped)

        template_scores[tpl] = capped
        tpl_details[tpl] = {
            "archetype": arch_scores[tpl],
            "keywords": kw_score,
            "domain": domain_score,
            "penalty": total_penalty,
            "missing": missing,
        }

    # Select best template (tie-breaker: M1 > M3 > M2)
    tie_pref = {"M1": 3, "M3": 2, "M2": 1}
    raw_best_tpl = max(TEMPLATE_IDS, key=lambda t: (template_scores[t], arch_scores[t], tie_pref[t]))
    best_score = template_scores[raw_best_tpl]
    best_sub = tpl_details[raw_best_tpl]
    missing_kws = best_sub["missing"]

    if role_mismatch or hf_count >= 2 or best_score < 50:
        grade = "C"
    elif hf_count == 0 and best_score >= 80:
        grade = "A"
    else:
        grade = "B"

    ann_prio = str((annotation or {}).get("priority") or "").strip()
    if grade == "C" or best_score < 50:
        route_tier = "SKIP"
    elif ann_prio == "1" or best_score < 65:
        route_tier = "FULL_TAILOR"
    elif grade == "A" and best_score >= 80 and len(missing_kws) <= 1:
        route_tier = "DIRECT_SEND"
    else:
        route_tier = "PATCH_REUSE"

    best_template = "NONE" if route_tier == "SKIP" else raw_best_tpl
    jid = str(j.get("job_id") or d.get("job_id") or "").strip()
    rec_base, rec_source = (
        ("", "cold_start")
        if route_tier == "SKIP"
        else select_best_patch_base(jd_legal_terms, raw_best_tpl, domain_tags, pool, job_id=jid)
    )

    hard_fail_labels = [hf["summary"] for hf in hard_fails]
    reason_parts: list[str] = []
    if hard_fail_labels:
        reason_parts.append(f"硬门槛: {'/'.join(hard_fail_labels[:2])}")
    if jd_legal_terms:
        reason_parts.append(f"命中 {'/'.join(jd_legal_terms[:4])}")
    if missing_kws:
        reason_parts.append(f"缺口 {'/'.join(missing_kws[:3])}")
    elif route_tier == "DIRECT_SEND":
        reason_parts.append("核心词全覆盖可直投")
    if forbidden_hits:
        reason_parts.append(f"隔离 {'/'.join(forbidden_hits[:3])}")

    return {
        "best_template": best_template,
        "best_template_label": TEMPLATE_LABELS[best_template],
        "score": best_score,
        "grade": grade,
        "route_tier": route_tier,
        "route_label": ROUTE_TIER_LABELS[route_tier],
        "template_scores": template_scores,
        "sub_scores": {
            "archetype": best_sub["archetype"],
            "keywords": best_sub["keywords"],
            "domain": best_sub["domain"],
            "penalty": best_sub["penalty"],
        },
        "hard_fails": hard_fail_labels,
        "forbidden_hits": forbidden_hits,
        "missing_keywords": missing_kws,
        "recommended_base": rec_base,
        "recommended_base_source": rec_source,
        "reason": (
            "；".join(reason_parts)
            if reason_parts
            else ("未检测到有效岗位或业务领域信号" if not has_any_signal else "通用 AI/SaaS 岗位匹配")
        ),
    }


def evaluate_dataset_matches(
    jobs: list[dict[str, Any]] | None,
    details: list[dict[str, Any]] | None = None,
    *,
    domains: dict[str, Any] | None = None,
    annotations: dict[str, Any] | None = None,
    base_resumes_dir: str | Path | None = None,
    outputs_dir: str | Path | None = None,
) -> dict[str, dict[str, Any]]:
    """Batch-score all jobs using a single cached scan of master + historical resume bases."""
    jobs_list = jobs if isinstance(jobs, list) else []
    details_list = details if isinstance(details, list) else []
    domains_map = domains if isinstance(domains, dict) else {}
    ann_map = annotations if isinstance(annotations, dict) else {}

    by_id: dict[str, dict[str, Any]] = {}
    by_link: dict[str, dict[str, Any]] = {}
    for det in details_list:
        if not isinstance(det, dict):
            continue
        jid = str(det.get("job_id") or "").strip()
        link = str(det.get("job_link") or det.get("link") or "").strip()
        if jid and jid not in by_id:
            by_id[jid] = det
        if link and link not in by_link:
            by_link[link] = det

    base_pool = load_base_candidates(base_resumes_dir=base_resumes_dir, outputs_dir=outputs_dir)

    result: dict[str, dict[str, Any]] = {}
    for idx, job in enumerate(jobs_list):
        if not isinstance(job, dict):
            continue
        jid = str(job.get("job_id") or "").strip()
        link = str(job.get("job_link") or "").strip()
        key = jid or link or f"__idx_{idx}"
        dom_key = jid or f"__idx_{idx}"
        detail = (jid and by_id.get(jid)) or (link and by_link.get(link)) or None
        dom_info = domains_map.get(dom_key) or domains_map.get(key)
        ann = ann_map.get(key)
        result[key] = evaluate_job_match(
            job,
            detail,
            domain_info=dom_info,
            annotation=ann,
            base_pool=base_pool,
        )
    return result


def _normalize_adhoc_skills(raw_skills: Any) -> list[str]:
    if isinstance(raw_skills, list):
        items = [str(s or "").strip() for s in raw_skills]
    elif isinstance(raw_skills, str):
        items = [s.strip() for s in re.split(r"[,，、/|；;\n]+", raw_skills)]
    else:
        items = []
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out[:30]


def evaluate_adhoc_jd(
    payload: dict[str, Any],
    *,
    base_resumes_dir: str | Path | None = None,
    outputs_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Score a single ad-hoc JD payload (from viewer modal or browser extension) in memory."""
    if not isinstance(payload, dict):
        raise ValueError("请求体必须为 JSON 对象")

    jd_text = str(payload.get("jd") or "").strip()
    if not jd_text:
        raise ValueError("请输入岗位 JD 内容")

    t0 = time.perf_counter()
    title = str(payload.get("title") or "").strip()[:120]
    company = str(payload.get("company") or "").strip()[:120]
    industry = str(payload.get("industry") or "").strip()[:120]
    salary = str(payload.get("salary") or "").strip()[:60]
    location = str(payload.get("location") or "").strip()[:80]
    source = str(payload.get("source") or "viewer_modal").strip()[:40] or "viewer_modal"
    skills_list = _normalize_adhoc_skills(payload.get("skills") if payload.get("skills") is not None else payload.get("tags"))
    skills_str = " | ".join(skills_list)

    job = {
        "job_id": str(payload.get("job_id") or "").strip()[:64],
        "title": title,
        "boss_name": company,
        "company_industry": industry,
        "salary": salary,
        "location": location,
        "skills": skills_str,
        "tags": skills_str,
        "job_link": str(payload.get("job_url") or payload.get("job_link") or "").strip()[:300],
    }
    detail = {
        "job_id": job["job_id"],
        "company": company,
        "salary": salary,
        "location": location,
        "skill_tags": skills_list,
        "tags_list": skills_str,
        "jd": jd_text,
        "job_link": job["job_link"],
    }

    domain_info = evaluate_job_domain(job, detail)
    base_pool = load_base_candidates(base_resumes_dir=base_resumes_dir, outputs_dir=outputs_dir)
    match_info = evaluate_job_match(
        job,
        detail,
        domain_info=domain_info,
        annotation=None,
        base_pool=base_pool,
    )

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
    return {
        "ok": True,
        "elapsed_ms": elapsed_ms,
        "source": source,
        "input_summary": {
            "title": title,
            "company": company,
            "industry": industry,
            "salary": salary,
            "location": location,
            "skills": skills_list,
            "jd_chars": len(jd_text),
        },
        "domain": domain_info,
        "match": match_info,
    }
