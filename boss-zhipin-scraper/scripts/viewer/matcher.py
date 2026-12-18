#!/usr/bin/env python3
"""V3.2 Zero-token two-stage job persona classifier (A/B/C), scoped fit scorer (F1-F4), and master/history base router."""

from __future__ import annotations

import math
import os
import re
import time
import unicodedata
from pathlib import Path
from typing import Any

from .constants import DEFAULT_OUTPUT_DIR, _read_json_safe
from .domains import _NOISE_MASK_RE, _ascii_rx, evaluate_job_domain

_REPO_ROOT = Path(__file__).resolve().parents[3]
_SCRAPER_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_WEIGHTS_PATH = _SCRAPER_ROOT / "data" / "persona_weights.json"
DEFAULT_CAREER_BASE_DIR = _REPO_ROOT / "resume_studio" / "02_career_base"
DEFAULT_BASE_RESUMES_DIR = DEFAULT_CAREER_BASE_DIR / "base_resumes"

PERSONA_IDS = ("A", "B", "C")
TEMPLATE_IDS = ("M1", "M2", "M3")
PERSONA_TO_TEMPLATE = {"A": "M1", "B": "M2", "C": "M3"}
TEMPLATE_TO_PERSONA = {"M1": "A", "M2": "B", "M3": "C"}

PERSONA_LABELS = {
    "A": "A·企业AI平台与提效",
    "B": "B·行业垂直AI落地",
    "C": "C·C端AI与AIGC增长",
}
TEMPLATE_LABELS = {
    "M1": "M1·企业AI平台与提效",
    "M2": "M2·行业垂直AI与SaaS",
    "M3": "M3·C端AI与AIGC增长",
    "NONE": "无合适母版",
}
ROUTE_TIER_LABELS = {
    "DIRECT_SEND": "直投推荐",
    "PATCH_REUSE": "微调推荐",
    "FULL_TAILOR": "深度定制",
    "SKIP": "硬伤跳过",
}

_DUTY_HEADER_RE = re.compile(
    r"(?:岗位职责|工作职责|职责描述|工作内容|主要职责|核心职责|你将负责|你会做什么)[:：]?"
)
_REQ_HEADER_RE = re.compile(
    r"(?:任职要求|岗位要求|职位要求|任职资格|岗位资格|资格要求|你需要具备|我们希望你|能力要求)[:：]?"
)
_BONUS_HEADER_RE = re.compile(
    r"(?:加分项|优先条件|优先考虑|加分条件|有以下经验者优先|优先条件如下)[:：]?"
)
_SOFTENER_RE = re.compile(r"(?:优先|加分|更佳|熟悉即可|了解即可|加分项|非必须|不限)")
_TITLE_OR_TAG_SOFTENER_RE = re.compile(r"(?:优先|加分|更佳|非必须)")
_PM_ROLE_ALLOW_RE = re.compile(
    r"产品经理|产品专家|产品总监|产品负责人|产品策划|产品合伙人|解决方案经理|AI负责人|AI产品|产品架构|AI教练|PM\b",
    re.I,
)
_NON_PM_ROLE_RE = re.compile(
    r"架构师|研发工程师|开发工程师|算法工程师|大模型工程师|agent工程师|前端|后端|全栈|测试工程师|测评专员|QA|运维|SRE|"
    r"技术专家|研究员|实习生|"
    r"设计师|体验设计|UI|UX|交互设计|视觉设计|原画|美术|"
    r"销售|商务|BD|售前工程师|售后工程师|客户成功|交付经理|Delivery|实施工程师|"
    r"运营专员|增长运营|内容运营|HR|招聘|人力|财务|会计|法务|行政|采购|供应链专员",
    re.I,
)

# 6 baseline hard-gap dimensions grounded in guardrails.md + 7th dynamic industry-years barrier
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

# Rule 7: Hard requirement of >=3 years in a non-home vertical domain (without OR-fallback to B2B/SaaS/AI)
_FOREIGN_INDUSTRY_YEARS_RE = re.compile(
    r"(?:[3-9]|1\d|[三四五六七八九十])\s*年(?:及)?以上[^，。；\n]{0,12}?"
    r"(跨境电商|亚马逊|独立站|供应链|仓储物流|国际物流|清关|通关|关务|金融|证券|银行|保险|信贷|风控|财税|审计|"
    r"法律|法务|知识产权|专利|医疗|医药|医院|临床|HR\s*SaaS|人力资源系统|政务|车联网|智能座舱|广告投放|买量)"
    r"[^，。；\n]{0,12}?(?:经验|背景|经历)",
    re.I,
)
_OR_HOME_DOMAIN_RE = re.compile(
    r"(?:或|/|、)[^，。；\n]{0,10}?(?:B端|To\s*B|SaaS|企服|企业服务|AI产品|大模型|智能体|平台产品|互联网产品|教育)",
    re.I,
)

# General industry-years feature for Stage 1 Persona B classification (includes general B2B/verticals)
_ANY_VERTICAL_YEARS_RE = re.compile(
    r"(?:\d+|[一二三四五六七八九十])\s*年(?:及)?以上[^，。；\n]{0,14}?"
    r"(?:跨境|电商|亚马逊|供应链|仓储|物流|ERP|CRM|SCRM|金融|银行|保险|风控|财税|法律|法务|知识产权|医疗|医药|"
    r"教育|教研|客服|呼叫中心|工单|人力资源|招聘|物业|地产|制造业|工业|硬件|行业)"
    r"[^，。；\n]{0,12}?(?:经验|背景|经历)",
    re.I,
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


_ASCII_WORD_RX = re.compile(r"[A-Za-z0-9]+")


class _AsciiScanner:
    """Fast C-skipping ASCII boundary matcher mathematically equivalent to (?<![A-Za-z0-9])TERM(?![A-Za-z0-9])."""

    __slots__ = ("unigrams", "prefixes")

    def __init__(self, groups: list[tuple[str, tuple[str, ...]]]):
        self.unigrams: dict[str, list[str]] = {}
        self.prefixes: dict[str, list[tuple[str, str]]] = {}
        for key, asc_terms in groups:
            for raw_t in asc_terms:
                if not raw_t:
                    continue
                t_low = raw_t.lower()
                words = _ASCII_WORD_RX.findall(t_low)
                if not words:
                    continue
                if len(words) == 1 and words[0] == t_low:
                    lst = self.unigrams.setdefault(t_low, [])
                    if key not in lst:
                        lst.append(key)
                else:
                    plst = self.prefixes.setdefault(words[0], [])
                    if (t_low, key) not in plst:
                        plst.append((t_low, key))

    def scan(self, text: str):
        """Yield (key, start, end, matched_raw) across text."""
        if not text:
            return
        t_low = text.lower()
        n = len(t_low)
        unigrams = self.unigrams
        prefixes = self.prefixes
        for m in _ASCII_WORD_RX.finditer(t_low):
            w = m.group(0)
            s = m.start()
            e = m.end()
            u_keys = unigrams.get(w)
            if u_keys:
                raw_tok = text[s:e]
                for k in u_keys:
                    yield k, s, e, raw_tok
            p_entries = prefixes.get(w)
            if p_entries:
                for term_low, k in p_entries:
                    te = s + len(term_low)
                    if te <= n and t_low.startswith(term_low, s):
                        if te == n or not (t_low[te].isascii() and t_low[te].isalnum()):
                            yield k, s, te, text[s:te]


def _build_group_rx(groups):
    """Build fast _AsciiScanner pair (scanner, empty_map) keeping legacy 2-tuple signature."""
    cleaned_groups = [(key, tuple(t for t in asc if t)) for key, asc in groups if asc]
    if not cleaned_groups:
        return None, {}
    return _AsciiScanner(cleaned_groups), {}


def _build_zh_lookup_rx(pairs: list[tuple[str, tuple[str, ...]]]) -> tuple[re.Pattern | None, dict[str, list[str]]]:
    """Compile all Chinese literal phrases into a single C-level alternation regex + term->keys lookup."""
    term_to_keys: dict[str, list[str]] = {}
    for key, terms in pairs:
        for raw_t in terms:
            low = raw_t.strip().lower()
            if not low:
                continue
            lst = term_to_keys.setdefault(low, [])
            if key not in lst:
                lst.append(key)
    if not term_to_keys:
        return None, term_to_keys
    ordered = sorted(term_to_keys.keys(), key=len, reverse=True)
    rx = re.compile("|".join(re.escape(t) for t in ordered))
    return rx, term_to_keys


_HARD_FAIL_ASCII_RX, _HARD_FAIL_GROUP_MAP = _build_group_rx(
    [(code, asc) for code, _lbl, _zh, asc in _HARD_FAIL_RULES if asc]
)
_FORBIDDEN_ASCII_RX, _FORBIDDEN_GROUP_MAP = _build_group_rx(
    [(label, asc) for label, _zh, asc in _FORBIDDEN_VOCAB if asc]
)
_HARD_FAIL_ZH_LIST = [
    (code, label, tuple(t.lower() for t in zh))
    for code, label, zh, _asc in _HARD_FAIL_RULES
]
def _group_by_first_char(pairs: list[tuple[str, tuple[str, ...]]]) -> dict[str, list[tuple[str, str]]]:
    """Index (term_lower, owner_key) by first character for O(1) character-set pruning."""
    by_ch: dict[str, list[tuple[str, str]]] = {}
    for key, terms in pairs:
        for raw_t in terms:
            low = raw_t.strip().lower()
            if not low:
                continue
            lst = by_ch.setdefault(low[0], [])
            if (low, key) not in lst:
                lst.append((low, key))
    return by_ch


_HARD_FAIL_BY_CH = _group_by_first_char([(code, zh) for code, _lbl, zh, _asc in _HARD_FAIL_RULES if zh])
_FORBIDDEN_BY_CH = _group_by_first_char([(label, zh) for label, zh, _asc in _FORBIDDEN_VOCAB if zh])
_HARD_FAIL_LABEL_BY_CODE = {code: label for code, label, _zh, _asc in _HARD_FAIL_RULES}
_FORBIDDEN_ZH_LIST = [
    (label, tuple(t.lower() for t in zh))
    for label, zh, _asc in _FORBIDDEN_VOCAB
]

# ============================================================================
# Stage 1: Pure JD-side Persona Feature Definitions (13 features -> A / B / C)
# ============================================================================

_PERSONA_FEATURE_SPECS: tuple[tuple[str, str, tuple[str, ...], tuple[str, ...]], ...] = (
    (
        "f01_internal_user",
        "对内业务线/员工赋能",
        (
            "公司内部", "集团内部", "企业内部", "企业内系统", "内部业务", "内部团队", "内部员工",
            "负责内部", "内部智能", "内部平台", "内部应用", "自研内部", "赋能集团", "集团业务",
            "各业务线", "多条业务线", "跨业务线", "多业务线", "各业务单元", "业务单元", "业务单位",
            "业务部门", "深入业务一线", "一线业务", "业务现场", "业务需求方", "现有业务系统",
            "横向产品", "跨部门需求收敛", "组织赋能", "用户培训与赋能", "内部数字化", "员工提效",
            "办公提效", "内部系统", "人工团队", "内部工具", "场景bp", "业务bp", "ai bp",
        ),
        ("AIBP",),
    ),
    (
        "f02_platform_mid",
        "AI平台/中台/工作流编排",
        (
            "ai中台", "ai 中台", "aigc中台", "数据中台", "知识中台", "业务中台", "能力中台", "技术中台",
            "智能体平台", "大模型平台", "公共平台", "公共能力", "公共服务", "公司级", "集团级", "能力底座",
            "平台化沉淀", "工作流平台", "中后台", "工具链", "低代码", "智能工作台", "业务助理",
            "企业级智能体", "企业级ai平台", "内部ai应用平台",
        ),
        ("Agent平台", "Copilot", "LLMOps"),
    ),
    (
        "f03_internal_kpi",
        "研发运营人效/采纳复用指标",
        (
            "降本提效", "降本增效", "提效降本", "人效", "自动化覆盖率", "流程自动化", "复用率", "采纳率",
            "渗透率", "研发效能", "智能产研", "研发协同", "研发流程自动化", "流程拆解", "业务验收",
            "智能化升级", "智能化转型", "ai教练", "ai转型", "推广赋能",
        ),
        ("PLM", "ALM", "OA", "ITSM", "RPA", "PMO", "UAT", "DevOps", "AIOps"),
    ),
    (
        "f04_solution_ka",
        "企业解决方案/流程改造",
        (
            "赋能方案", "业务流程改造", "数字化转型", "需求收敛", "流程梳理", "流程重构",
            "私有化", "政企",
        ),
        ("KA", "FDE"),
    ),
    (
        "f05_external_b2b",
        "外部企业/商家客户与SaaS商业化",
        (
            "企业客户", "b端客户", "外部客户", "客户价值", "客户需求", "售前", "商家", "卖家", "店铺",
            "租户", "多租户", "企业服务", "企服", "b端产品", "b端场景", "g端", "买方", "品牌方", "代理商",
            "采购决策", "询价", "结算", "权益管理", "销售追踪", "标准产品", "可配置能力", "客户续费",
            "续费率", "分层定价", "客户访谈", "客户满意度", "商业化落地",
        ),
        ("SaaS", "B2B", "ARR", "ToB"),
    ),
    (
        "f06_vertical_biz",
        "垂直行业业务链路",
        (
            "跨境电商", "跨境", "独立站", "亚马逊", "刊登", "选品", "供应链", "仓储", "物控",
            "物流", "履约", "逆向物流", "通关", "销售智能体", "销售线索", "智能客服", "客服机器人",
            "在线机器人", "智能外呼", "工单管理", "工单系统", "售后", "金融领域", "金融投研", "智能投研",
            "投研", "分析报告", "反欺诈", "风控", "财税", "保险", "合同审查", "法律检索", "合规", "文书处理",
            "知识产权", "专利", "医疗", "医学", "临床", "营养师", "食养", "健康管理",
            "在线教育", "教学平台", "教研", "题库", "训练营", "物业", "房产", "政务", "招聘系统",
            "工业ai", "制造业", "机械臂", "具身智能", "机器人", "软硬件", "整机", "工程设计", "图纸",
        ),
        ("ERP", "CRM", "SCRM", "WMS", "TMS", "OMS", "HIS", "BOM", "K12", "CAD"),
    ),
    # f07_industry_years handled via _ANY_VERTICAL_YEARS_RE
    (
        "f08_toc_consumer",
        "C端消费者/创作者/娱乐陪伴",
        (
            "c端", "to c", "消费级", "个人用户", "消费者", "内容创作者", "创作者", "大众用户", "年轻用户",
            "海外用户", "全球用户", "玩家", "乐迷", "家长端", "社交媒体", "内容社区", "互动娱乐", "生成游戏",
            "ai陪伴", "虚拟陪伴", "情感陪伴", "ai伴侣", "活人感", "角色扮演", "ai社交", "原生产品",
            "ai原生",
        ),
        ("ToC", "C2C", "EVE"),
    ),
    (
        "f09_multimodal_aigc",
        "多模态AIGC生成/个人效率交互",
        (
            "多模态", "图像生成", "视频生成", "文生图", "文生视频", "图生视频", "视觉效果", "高审美",
            "修图", "剪辑", "混剪", "批量成片", "数字人", "短剧", "音乐", "音频", "语音合成",
            "播客", "短视频", "思维导图", "在线文档", "个人笔记", "信息组织", "沉浸", "视觉交互",
        ),
        ("AIGC", "TTS", "ASR", "CapCut", "Mapify"),
    ),
    (
        "f10_toc_growth_kpi",
        "用户增长/留存订阅/营销投放转化",
        (
            "用户增长", "应用增长", "日活", "月活", "留存率", "次留", "周留", "活跃度", "会员订阅",
            "订阅变现", "付费转化率", "病毒传播", "社交裂变", "分享率", "完播率", "产品感",
            "广告投放", "买量", "营销素材", "营销内容", "达人营销", "红人营销", "落地页",
        ),
        ("DAU", "MAU", "IAP", "IAA", "ARPU", "ARPPU", "LTV", "CTR", "CVR"),
    ),
)

_TITLE_PERSONA_RULES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "f11_title_a": (
        ("中台", "ai平台", "智能体平台", "企业效率", "研发效能", "智能产研", "内部", "ai教练", "底座", "场景bp", "业务bp", "ai bp"),
        ("PMO", "AIBP"),
    ),
    "f12_title_b": (
        (
            "b端", "企服", "跨境", "供应链", "物流", "客服", "金融", "投研", "法律", "知产", "知识产权",
            "医疗", "医学", "教育", "物业", "工业", "硬件", "智能硬件", "机械臂", "具身智能", "行业", "履约",
        ),
        ("SaaS", "ERP", "CRM", "SCRM", "B2B", "ToB"),
    ),
    "f13_title_c": (
        (
            "c端", "to c", "消费级", "ai原生", "原生产品", "陪伴", "社交", "生成游戏", "游戏", "音乐", "视频",
            "短剧", "全球化", "海外", "出海", "应用增长", "增长", "营销",
        ),
        ("ToC", "AIGC", "AI Native", "CapCut"),
    ),
}

_FEAT_ZH_MAP: dict[str, tuple[str, ...]] = {
    fid: tuple(t.lower() for t in zh)
    for fid, _lbl, zh, _asc in _PERSONA_FEATURE_SPECS
}
_FEAT_BY_CH = _group_by_first_char([(fid, zh) for fid, _lbl, zh, _asc in _PERSONA_FEATURE_SPECS if zh])
_FEAT_LABEL_MAP: dict[str, str] = {
    fid: lbl for fid, lbl, _zh, _asc in _PERSONA_FEATURE_SPECS
}
_FEAT_LABEL_MAP.update({
    "f07_industry_years": "垂直行业年限要求",
    "f11_title_a": "标题锚定平台/中台/提效",
    "f12_title_b": "标题锚定B端/行业/SaaS",
    "f13_title_c": "标题锚定C端/AIGC/增长",
})
_FEAT_ASCII_RX, _FEAT_ASCII_GROUP = _build_group_rx(
    [(fid, asc) for fid, _lbl, _zh, asc in _PERSONA_FEATURE_SPECS if asc]
)
_COMPILED_TITLE_PERSONA_ZH = {
    fid: tuple(t.lower() for t in zh)
    for fid, (zh, _asc) in _TITLE_PERSONA_RULES.items()
}
_TITLE_PERSONA_ASCII_RX, _TITLE_PERSONA_GROUP = _build_group_rx(
    [(fid, asc) for fid, (_zh, asc) in _TITLE_PERSONA_RULES.items() if asc]
)

# Cross-cutting modules (do NOT participate in Stage 1 A/B/C competition)
_CROSS_MODULE_SPECS: tuple[tuple[str, str, bool, tuple[str, ...], tuple[str, ...]], ...] = (
    (
        "eval_metric",
        "评测与Badcase闭环",
        True,
        ("评测体系", "评测集", "评估体系", "效果评估", "坏例", "badcase归因", "消融", "回归测试", "离线评测", "准确率校准"),
        ("Badcase", "Eval", "Replay"),
    ),
    (
        "ai_coding",
        "AI Coding/快速原型",
        True,
        ("独立开发", "全栈原型", "开源项目", "快速原型验证", "手搓demo"),
        ("AI Coding", "AICoding", "Vibe Coding", "VibeCoding", "Cursor", "Claude Code"),
    ),
    (
        "data_rag_depth",
        "复杂RAG/数据采集闭环",
        True,
        ("检索增强", "知识图谱", "文档解析", "切片策略", "重排", "数据闭环", "数据飞轮", "标注体系"),
        ("RAG", "GraphRAG", "Rerank"),
    ),
    (
        "pmo_team",
        "团队带教/敏捷交付治理",
        True,
        ("团队带教", "带教", "指导初级", "团队管理", "版本治理", "敏捷交付", "交付管控"),
        ("PMO",),
    ),
)

_COMPILED_CROSS_MODULES_ZH: tuple[tuple[str, tuple[str, ...]], ...] = tuple(
    (mid, tuple(t.lower() for t in m_zh))
    for mid, _mlbl, _patchable, m_zh, _m_asc in _CROSS_MODULE_SPECS
)
_CROSS_MOD_ASCII_RX, _CROSS_MOD_GROUP = _build_group_rx(
    [(mid, m_asc) for mid, _mlbl, _patchable, _m_zh, m_asc in _CROSS_MODULE_SPECS if m_asc]
)

# Hard unpatchable overseas operations / spoken work-language qualification demand
_OVERSEAS_HARD_REQ_RE = re.compile(
    r"(?:海外(?:市场|运营|增长|推广|商业化|本地化|用户运营|投放)(?:经验|经历|背景)|"
    r"出海(?:产品|运营|增长|商业化|投放|本地化)(?:经验|经历|背景)|"
    r"(?:欧美|北美|东南亚|日韩)市场[^，。；\n]{0,8}?(?:经验|背景)|"
    r"英语(?:可作为工作语言|作为工作语言|口语流利|流利沟通|听说读写流利|母语水平)|"
    r"英文(?:可作为工作语言|作为工作语言|口语流利|会议沟通))",
    re.I,
)

# Module-to-focus_highlights card ID recommendations for gap_brief.json
MODULE_CARD_HINTS: dict[str, tuple[str, ...]] = {
    "eval_metric": ("F-3", "A-1c"),
    "ai_coding": ("F-1", "G-1", "G-2"),
    "data_rag_depth": ("A-1b", "F-2"),
    "pmo_team": ("A-3", "B-6"),
}
PERSONA_CARD_HINTS: dict[str, tuple[str, ...]] = {
    "A": ("A-1c", "A-1b", "B-2", "A-3", "B-6", "F-3"),
    "B": ("A-2", "A-1b", "A-1c", "A-4", "B-1", "B-3", "F-1"),
    "C": ("A-1b", "A-5", "B-1", "B-5", "G-1", "G-2", "F-1"),
}

# ============================================================================
# Legal skill vocabulary backed by candidate's career facts (~34 standard terms)
# ============================================================================
_LEGAL_VOCAB = (
    ("Agent", ("智能体", "多智能体", "工具调用"), ("Agent", "Multi-Agent", "Function Calling")),
    ("Workflow", ("工作流", "流程编排"), ("Workflow",)),
    ("RAG", ("检索增强",), ("RAG",)),
    ("Prompt", ("提示词",), ("Prompt",)),
    ("大模型", ("大模型", "大语言模型"), ("LLM",)),
    ("知识库", ("知识库", "垂直知识库"), ()),
    ("知识图谱", ("知识图谱",), ()),
    ("评测体系", ("评测", "模型评测", "效果评估", "评测集", "测评体系", "离线评测"), ("Eval",)),
    ("Badcase分析", ("坏例", "badcase归因", "消融实验", "消融验证", "否决 7+", "否决7+", "考后讲题分析", "防幻觉审校"), ("Badcase",)),
    ("消融验证", ("消融", "消融实验", "对比实验"), ()),
    ("多模态", ("多模态",), ()),
    ("AIGC", ("图像生成", "文生图", "视频摘要", "内容生成", "智能总结", "字幕总结", "ai帮写", "ai 帮写", "内容创作"), ("AIGC",)),
    ("音视频内容", ("音视频", "视频字幕", "音频", "视频"), ()),
    ("AI交互体验", ("互动", "交互体验", "对话体验", "文档对话", "文档问答", "多轮问答", "学习体验", "自主学习"), ()),
    ("AI Coding", ("全栈", "原型验证", "开源项目"), ("AI Coding", "AICoding", "Vibe Coding", "VibeCoding", "AI Native")),
    ("SaaS", ("多端saas", "企业服务", "企服"), ("SaaS",)),
    ("B端架构", ("b端", "系统架构", "架构解耦"), ("B2B",)),
    ("C端产品", ("c端", "消费级", "c端体验", "电巢学堂", "散户学员", "tob/toc"), ("ToC",)),
    ("中台", ("中台", "中后台", "工作台"), ()),
    ("多租户权限", ("多租户", "权限隔离", "权限管理", "数据隔离", "租户隔离", "rbac"), ()),
    ("商业化", ("商业化", "分层定价", "付费转化", "会员定价", "会员体系"), ()),
    ("SCRM", (), ("SCRM", "CRM")),
    ("ERP", (), ("ERP",)),
    ("DAU增长", ("用户增长", "留存", "活跃度", "裂变", "用户分层"), ("DAU",)),
    ("0-1落地", ("从0到1", "0到1", "从零到一"), ("0-1",)),
    ("在线教育", ("在线教育", "教研", "训练营", "学习路径", "题库", "实训"), ()),
    ("数据分析", ("数据分析", "指标体系", "数据看板", "归因分析", "漏斗分析", "埋点", "指标搭建", "业务数据", "数据归因", "大盘数据", "考试数据分析"), ()),
    ("项目管理", ("项目管理", "版本治理", "敏捷", "跨团队协作", "排期", "统筹 7 人", "统筹7人", "研发交付治理", "敏捷交付", "迭代交付"), ("PMO",)),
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
_LEGAL_BY_CH = _group_by_first_char([(label, zh) for label, zh, _asc in _LEGAL_VOCAB if zh])
_LEGAL_ASCII_RX, _LEGAL_GROUP_MAP = _build_group_rx(
    [(label, asc) for label, _zh, asc in _LEGAL_VOCAB if asc]
)
_PATCHABLE_LEGAL_SET = frozenset(label for label, _zh, _asc in _LEGAL_VOCAB if label != "出海/海外")


def _extract_legal_terms(text_raw: str) -> list[str]:
    if not text_raw:
        return []
    text_lower = text_raw.lower()
    seen: set[str] = set()
    for ch in set(text_lower):
        entries = _LEGAL_BY_CH.get(ch)
        if not entries:
            continue
        for term, lbl in entries:
            if lbl not in seen and term in text_lower:
                seen.add(lbl)
    if _LEGAL_ASCII_RX is not None:
        for label, _s, _e, _tok in _LEGAL_ASCII_RX.scan(text_raw):
            seen.add(label)
    return [label for label, _zh, _asc in _LEGAL_VOCAB if label in seen]


# Cold-start baseline keyword sets per master template (M1<->A, M2<->B, M3<->C)
_COLD_START_TEMPLATE_TERMS = {
    "M1": {
        "Agent", "Workflow", "RAG", "Prompt", "大模型", "知识库", "评测体系", "Badcase分析",
        "消融验证", "多模态", "SaaS", "B端架构", "中台", "多租户权限", "0-1落地",
        "在线教育", "数据分析", "项目管理", "团队带教", "灰度发布", "批量提效",
        "用户反馈闭环", "防泄露验证", "防幻觉安全",
    },
    "M2": {
        "Agent", "Workflow", "RAG", "Prompt", "大模型", "知识库", "评测体系", "消融验证",
        "SaaS", "B端架构", "中台", "多租户权限", "商业化", "DAU增长", "0-1落地",
        "在线教育", "数据分析", "项目管理", "灰度发布", "批量提效", "用户反馈闭环",
        "防泄露验证", "防幻觉安全",
    },
    "M3": {
        "Agent", "Workflow", "RAG", "Prompt", "大模型", "知识库", "多模态", "AIGC",
        "音视频内容", "AI交互体验", "AI Coding", "C端产品", "DAU增长", "0-1落地",
        "在线教育", "数据分析", "灰度发布", "批量提效", "用户反馈闭环", "评测体系",
        "消融验证", "防泄露验证", "防幻觉安全",
    },
}

_COLD_START_PRIMARY_TERMS = {
    "M1": {
        "Agent", "Workflow", "RAG", "Prompt", "大模型", "知识库", "中台", "B端架构",
        "批量提效", "项目管理", "团队带教", "防幻觉安全", "评测体系",
    },
    "M2": {
        "SaaS", "多租户权限", "B端架构", "商业化", "Agent", "Workflow", "RAG", "知识库",
        "0-1落地", "在线教育", "防幻觉安全", "用户反馈闭环", "DAU增长",
    },
    "M3": {
        "C端产品", "多模态", "AIGC", "音视频内容", "AI交互体验", "AI Coding", "DAU增长",
        "0-1落地", "用户反馈闭环", "Agent", "Prompt",
    },
}

_COLD_START_TEMPLATE_MODULES = {
    "M1": {"eval_metric", "data_rag_depth", "pmo_team"},
    "M2": {"eval_metric", "data_rag_depth", "pmo_team"},
    "M3": {"ai_coding", "eval_metric"},
}

# Domain affinity lookup for Persona B vertical distance (0-30 scale)
_B_VERTICAL_AFFINITY_30 = {
    "在线教育": 30,
    "CRM/企服/SaaS": 28,
    "Agent/AI平台": 27,
    "AIGC/多模态": 25,
    "工业/制造/芯片": 23,
    "语音/对话AI": 22,
    "广告/营销/增长": 21,
    "电商/消费/零售": 20,
    "搜索/推荐/数据": 18,
    "ERP/供应链/物流": 17,
    "跨境/出海": 16,
    "房产/建筑/物业": 16,
    "社交/文娱/游戏": 16,
    "本地生活/文旅/服务": 15,
    "政务/安全/通信": 12,
    "金融/风控/财税": 11,
    "能源/化工/环保": 11,
    "智能硬件/AIoT": 10,
    "医疗/大健康": 8,
    "汽车/智驾/出行": 8,
}

# ============================================================================
# Persona weights loader with mtime cache (zero third-party dependency)
# ============================================================================
_DEFAULT_WEIGHTS_FALLBACK: dict[str, Any] = {
    "temperature": 2.2,
    "generic_energy_threshold": 1.15,
    "hybrid_margin_threshold": 0.15,
    "softener_discount": 0.4,
    "zone_weights": {
        "title": 3.5,
        "tags": 2.0,
        "duty_opening": 2.2,
        "duty_rest": 1.0,
        "req_main": 0.8,
        "bonus_text": 0.3,
    },
    "zone_caps": {
        "title": 2,
        "tags": 3,
        "duty_opening": 3,
        "duty_rest": 3,
        "req_main": 3,
        "bonus_text": 2,
    },
    "bias": {"A": -0.0025, "B": -0.0003, "C": 0.0028},
    "feature_order": [
        "f01_internal_user", "f02_platform_mid", "f03_internal_kpi", "f04_solution_ka",
        "f05_external_b2b", "f06_vertical_biz", "f07_industry_years", "f08_toc_consumer",
        "f09_multimodal_aigc", "f10_toc_growth_kpi", "f11_title_a", "f12_title_b", "f13_title_c",
    ],
    "weights": {
        "A": {
            "f01_internal_user": 2.4663, "f02_platform_mid": 2.0508, "f03_internal_kpi": 1.8523,
            "f04_solution_ka": 1.0512, "f05_external_b2b": 0.1401, "f06_vertical_biz": -0.4443,
            "f07_industry_years": -0.3490, "f08_toc_consumer": -1.4568, "f09_multimodal_aigc": -0.4005,
            "f10_toc_growth_kpi": -0.7996, "f11_title_a": 1.7488, "f12_title_b": -0.5028, "f13_title_c": -0.8038,
        },
        "B": {
            "f01_internal_user": -0.6685, "f02_platform_mid": 0.1980, "f03_internal_kpi": -0.1003,
            "f04_solution_ka": 0.6992, "f05_external_b2b": 1.8636, "f06_vertical_biz": 2.2485,
            "f07_industry_years": 2.5990, "f08_toc_consumer": -1.2041, "f09_multimodal_aigc": -0.2016,
            "f10_toc_growth_kpi": 0.1494, "f11_title_a": -0.4488, "f12_title_b": 1.7492, "f13_title_c": -0.7523,
        },
        "C": {
            "f01_internal_user": -1.5478, "f02_platform_mid": -0.6488, "f03_internal_kpi": -0.8522,
            "f04_solution_ka": -1.3006, "f05_external_b2b": -1.2538, "f06_vertical_biz": -0.8541,
            "f07_industry_years": -0.6000, "f08_toc_consumer": 2.4609, "f09_multimodal_aigc": 1.8520,
            "f10_toc_growth_kpi": 1.7502, "f11_title_a": -0.8002, "f12_title_b": -0.7464, "f13_title_c": 1.8562,
        },
    },
}

_WEIGHTS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


def load_persona_weights(weights_path: str | Path | None = None) -> dict[str, Any]:
    """Load persona weight matrix JSON with mtime caching, falling back to built-in W_0."""
    target = Path(weights_path) if weights_path is not None else DEFAULT_WEIGHTS_PATH
    key = str(target.resolve()) if target.exists() else ""
    if key and target.is_file():
        try:
            mtime = target.stat().st_mtime
            cached = _WEIGHTS_CACHE.get(key)
            if cached and cached[0] == mtime:
                return cached[1]
            loaded = _read_json_safe(str(target))
            if isinstance(loaded, dict) and isinstance(loaded.get("weights"), dict):
                merged = {**_DEFAULT_WEIGHTS_FALLBACK, **loaded}
                _WEIGHTS_CACHE[key] = (mtime, merged)
                return merged
        except (OSError, ValueError):
            pass
    return _DEFAULT_WEIGHTS_FALLBACK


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

    title = str(j.get("title") or d.get("title") or "").strip()
    skills = str(j.get("skills") or "").strip()
    skill_tags = d.get("skill_tags") if isinstance(d.get("skill_tags"), list) else []
    tags_joined = " ".join(str(x or "").strip() for x in skill_tags if str(x or "").strip())

    raw_jd = _strip_prefix_and_noise(str(d.get("jd") or ""), skills)
    lines = [ln.strip() for ln in raw_jd.splitlines() if ln.strip()]
    first_line = lines[0] if lines else ""
    top_tag_line = first_line if ("|" in first_line or "｜" in first_line) and len(first_line) <= 80 else ""

    tags_only = " | ".join(p for p in (skills, tags_joined, top_tag_line) if p)
    title_and_tags = " | ".join(p for p in (title, tags_only) if p)

    req_match = _REQ_HEADER_RE.search(raw_jd)
    if req_match:
        pre_req = raw_jd[: req_match.start()].strip()
        post_req = raw_jd[req_match.end():].strip()
    else:
        pre_req = raw_jd
        post_req = ""

    duty_match = _DUTY_HEADER_RE.search(pre_req)
    duty_text = pre_req[duty_match.end():].strip() if duty_match else pre_req
    duty_opening = duty_text[:320]
    duty_rest = duty_text[320:]

    bonus_match = _BONUS_HEADER_RE.search(post_req)
    if bonus_match:
        req_main = post_req[: bonus_match.start()].strip()
        bonus_text = post_req[bonus_match.end():].strip()
    else:
        req_main = post_req
        bonus_text = ""

    return {
        "title": title,
        "tags_only": tags_only,
        "title_and_tags": title_and_tags,
        "duty_text": duty_text,
        "duty_opening": duty_opening,
        "duty_rest": duty_rest,
        "req_main": req_main,
        "bonus_text": bonus_text,
        "full_clean": raw_jd,
    }


def _is_softened(text: str, start: int, end: int, rx: re.Pattern, window: int = 8) -> bool:
    ctx_lo = max(0, start - window)
    ctx_hi = min(len(text), end + window)
    return bool(rx.search(text[ctx_lo:ctx_hi]))


def detect_hard_fails(
    sections: dict[str, str],
    job: dict[str, Any] | None = None,
    detail: dict[str, Any] | None = None,
) -> tuple[list[dict[str, str]], list[str]]:
    """Detect full-position Hard Fails (7 categories incl. foreign industry years) with softening."""
    hard_fails_by_code: dict[str, tuple[int, dict[str, str]]] = {}
    zones = (
        (0, "title", sections.get("title_and_tags", ""), _TITLE_OR_TAG_SOFTENER_RE),
        (1, "duty_opening", sections.get("duty_opening", ""), _TITLE_OR_TAG_SOFTENER_RE),
        (2, "duty_text", sections.get("duty_rest", ""), _SOFTENER_RE),
        (3, "req_main", sections.get("req_main", ""), _SOFTENER_RE),
    )

    all_core_low = "\n".join(z[2] for z in zones if z[2]).lower()
    present_hf_pairs: list[tuple[str, str]] = []
    for ch in set(all_core_low):
        entries = _HARD_FAIL_BY_CH.get(ch)
        if entries:
            for term, code in entries:
                if term in all_core_low:
                    present_hf_pairs.append((term, code))

    title_head = (sections.get("title_and_tags") or "").splitlines()[0] if sections.get("title_and_tags") else ""
    soft_hw_app_exempt = bool(
        re.search(r"软件产品|AI\s*应用|SaaS|平台", title_head, re.I)
        and not re.search(r"硬件产品|PDT|嵌入式|固件|芯片|结构|供应链|端侧量产|硬件方向", title_head, re.I)
    )

    for z_ord, zone_name, z_text, soft_rx in zones:
        if not z_text:
            continue
        z_lower = z_text.lower()
        zone_has_soft = bool(soft_rx.search(z_text))
        for term, code in present_hf_pairs:
            if code in hard_fails_by_code:
                continue
            if code == "HARDWARE_EMBEDDED" and soft_hw_app_exempt and term in ("智能硬件", "软硬件结合", "软硬件融合"):
                continue
            idx = z_lower.find(term)
            while idx != -1:
                if not (zone_has_soft and _is_softened(z_text, idx, idx + len(term), soft_rx)):
                    tok = z_text[idx: idx + len(term)]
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
                    break
                idx = z_lower.find(term, idx + len(term))
        if _HARD_FAIL_ASCII_RX is not None:
            for code, ms, me, tok in _HARD_FAIL_ASCII_RX.scan(z_text):
                if code in hard_fails_by_code:
                    continue
                if not (zone_has_soft and _is_softened(z_text, ms, me, soft_rx)):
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

    # Rule 7: Foreign vertical industry >= 3 years hard barrier in req_main or duty_text
    for z_ord, z_name in ((3, "req_main"), (2, "duty_text")):
        z_text = sections.get(z_name, "")
        if not z_text or "年" not in z_text or "INDUSTRY_YEARS_BARRIER" in hard_fails_by_code:
            continue
        for m in _FOREIGN_INDUSTRY_YEARS_RE.finditer(z_text):
            clause = m.group(0)
            ctx_clause = z_text[max(0, m.start() - 6): min(len(z_text), m.end() + 14)]
            if _SOFTENER_RE.search(ctx_clause) or _OR_HOME_DOMAIN_RE.search(ctx_clause):
                continue
            ind_tok = m.group(1)
            hard_fails_by_code["INDUSTRY_YEARS_BARRIER"] = (
                z_ord,
                {
                    "code": "INDUSTRY_YEARS_BARRIER",
                    "label": "异质行业年限门槛",
                    "zone": z_name,
                    "token": clause[:22],
                    "summary": f"异质行业年限门槛({ind_tok})",
                },
            )
            break

    ordered_codes = [code for code, _lbl, _zh in _HARD_FAIL_ZH_LIST] + ["INDUSTRY_YEARS_BARRIER"]
    hard_fails = [hard_fails_by_code[c][1] for c in ordered_codes if c in hard_fails_by_code]

    core_blob = "\n".join(
        p for p in (sections.get("title_and_tags", ""), sections.get("duty_text", ""), sections.get("req_main", "")) if p
    )
    core_lower = core_blob.lower()
    core_has_soft = bool(core_blob and _SOFTENER_RE.search(core_blob))
    forbidden_seen: set[str] = set()
    for label, zh_terms in _FORBIDDEN_ZH_LIST:
        for term in zh_terms:
            idx = core_lower.find(term)
            while idx != -1:
                if not (core_has_soft and _is_softened(core_blob, idx, idx + len(term), _SOFTENER_RE)):
                    forbidden_seen.add(label)
                    break
                idx = core_lower.find(term, idx + len(term))
            if label in forbidden_seen:
                break
    if _FORBIDDEN_ASCII_RX is not None and core_blob:
        for label, ms, me, _tok in _FORBIDDEN_ASCII_RX.scan(core_blob):
            if label not in forbidden_seen:
                if not (core_has_soft and _is_softened(core_blob, ms, me, _SOFTENER_RE)):
                    forbidden_seen.add(label)

    forbidden_hits = [label for label, _zh, _asc in _FORBIDDEN_VOCAB if label in forbidden_seen]
    return hard_fails, forbidden_hits


# ============================================================================
# Stage 1 Classifier: Pure JD-side feature extraction & Softmax persona model
# ============================================================================

def _parse_company_scale_min(scale_raw: str) -> int:
    s = str(scale_raw or "").strip()
    if not s:
        return 0
    if "10000" in s:
        return 10000
    m = re.search(r"(\d+)\s*[-~]\s*(\d+)", s)
    if m:
        return int(m.group(1))
    m_single = re.search(r"(\d+)", s)
    return int(m_single.group(1)) if m_single else 0


def extract_persona_features(
    sections: dict[str, str],
    weights_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Extract 13 log-saturated Stage 1 scene features + cross-cutting module_needs."""
    cfg = weights_cfg if isinstance(weights_cfg, dict) else load_persona_weights()
    zw_map = cfg.get("zone_weights") or _DEFAULT_WEIGHTS_FALLBACK["zone_weights"]
    cap_map = cfg.get("zone_caps") or _DEFAULT_WEIGHTS_FALLBACK["zone_caps"]
    soft_disc = float(cfg.get("softener_discount", 0.4))
    feat_order = cfg.get("feature_order") or _DEFAULT_WEIGHTS_FALLBACK["feature_order"]

    zones = (
        ("title", sections.get("title", ""), _TITLE_OR_TAG_SOFTENER_RE),
        ("tags", sections.get("tags_only", ""), _TITLE_OR_TAG_SOFTENER_RE),
        ("duty_opening", sections.get("duty_opening", ""), _SOFTENER_RE),
        ("duty_rest", sections.get("duty_rest", ""), _SOFTENER_RE),
        ("req_main", sections.get("req_main", ""), _SOFTENER_RE),
        ("bonus_text", sections.get("bonus_text", ""), None),
    )

    weighted_sums: dict[str, float] = {fid: 0.0 for fid in feat_order}
    sample_tokens: dict[str, str] = {}
    opening_internal_hit = False
    opening_external_hit = False

    # Pre-filter active Chinese feature terms once against combined text
    full_blob_low = "\n".join(z[1] for z in zones if z[1]).lower()
    active_feat_terms: list[tuple[str, str]] = []
    for ch in set(full_blob_low):
        entries = _FEAT_BY_CH.get(ch)
        if entries:
            for term, fid in entries:
                if term in full_blob_low:
                    active_feat_terms.append((term, fid))

    for z_name, z_text, soft_rx in zones:
        if not z_text:
            continue
        zw = float(zw_map.get(z_name, 1.0))
        zcap = float(cap_map.get(z_name, 3))
        z_low = z_text.lower()
        zone_has_soft = bool(soft_rx is not None and soft_rx.search(z_text))
        local_hits: dict[str, float] = {}

        # 1. Pre-filtered Chinese phrase hits
        for term, fid in active_feat_terms:
            cur_v = local_hits.get(fid, 0.0)
            if cur_v >= zcap:
                continue
            pos = z_low.find(term)
            if pos != -1:
                is_soft = bool(zone_has_soft and _is_softened(z_text, pos, pos + len(term), soft_rx))
                local_hits[fid] = cur_v + (soft_disc if is_soft else 1.0)
                if fid not in sample_tokens:
                    sample_tokens[fid] = z_text[pos: pos + len(term)]

        # 2. Combined ASCII hits
        if _FEAT_ASCII_RX is not None:
            for fid, ms, me, tok in _FEAT_ASCII_RX.scan(z_text):
                is_soft = bool(zone_has_soft and _is_softened(z_text, ms, me, soft_rx))
                local_hits[fid] = local_hits.get(fid, 0.0) + (soft_disc if is_soft else 1.0)
                if fid not in sample_tokens:
                    sample_tokens[fid] = tok

        # 3. f07_industry_years regex (fast-path guard on '年')
        if "年" in z_text and z_name in ("req_main", "duty_opening", "duty_rest", "title"):
            for m_yr in _ANY_VERTICAL_YEARS_RE.finditer(z_text):
                is_soft = bool(zone_has_soft and _is_softened(z_text, m_yr.start(), m_yr.end(), soft_rx, window=10))
                local_hits["f07_industry_years"] = local_hits.get("f07_industry_years", 0.0) + (soft_disc if is_soft else 1.2)
                if "f07_industry_years" not in sample_tokens:
                    sample_tokens["f07_industry_years"] = m_yr.group(0)[:18]

        if z_name in ("title", "duty_opening"):
            if local_hits.get("f01_internal_user", 0.0) >= 0.9:
                opening_internal_hit = True
            if local_hits.get("f05_external_b2b", 0.0) >= 0.9 or local_hits.get("f08_toc_consumer", 0.0) >= 0.9:
                opening_external_hit = True

        for fid, raw_cnt in local_hits.items():
            if fid in weighted_sums:
                weighted_sums[fid] += zw * min(zcap, raw_cnt)

    internal_gate = bool(opening_internal_hit and not opening_external_hit)

    # 4. Title explicit anchors (f11_title_a, f12_title_b, f13_title_c; add score, do not hard-lock)
    title_raw = sections.get("title", "")
    if title_raw:
        t_low = title_raw.lower()
        has_explicit_b_in_title = any(k in t_low for k in ("b端", "tob", "b2b", "saas", "企服"))
        has_mid_in_title = any(k in t_low for k in ("中台", "内部", "智能体平台", "ai平台", "场景bp", "ai bp")) and not has_explicit_b_in_title
        t_hit_map: dict[str, int] = {}
        for fid, zh_t in _COMPILED_TITLE_PERSONA_ZH.items():
            if fid == "f12_title_b" and has_mid_in_title:
                continue
            for t in zh_t:
                if t in t_low:
                    t_hit_map[fid] = t_hit_map.get(fid, 0) + 1
                    if fid not in sample_tokens:
                        sample_tokens[fid] = t
        if _TITLE_PERSONA_ASCII_RX is not None:
            for fid, _ms, _me, tok in _TITLE_PERSONA_ASCII_RX.scan(title_raw):
                if fid == "f12_title_b" and has_mid_in_title:
                    continue
                t_hit_map[fid] = t_hit_map.get(fid, 0) + 1
                if fid not in sample_tokens:
                    sample_tokens[fid] = tok
        for fid, thits in t_hit_map.items():
            if thits > 0 and fid in weighted_sums:
                mult = 0.25 if (internal_gate and fid in ("f12_title_b", "f13_title_c")) else 1.0
                weighted_sums[fid] += mult * float(zw_map.get("title", 3.5)) * min(2.0, float(thits))

    features: dict[str, float] = {
        fid: round(math.log(1.0 + max(0.0, val)), 4)
        for fid, val in weighted_sums.items()
    }
    total_energy = round(sum(features.values()), 4)

    # Cross-cutting modules (scanned across title + duty + req_main without bonus noise)
    core_text = "\n".join(
        p for p in (sections.get("title_and_tags", ""), sections.get("duty_text", ""), sections.get("req_main", "")) if p
    )
    core_low = core_text.lower()
    core_has_soft = bool(core_text and _SOFTENER_RE.search(core_text))
    mod_seen: set[str] = set()
    for mid, m_zh_low in _COMPILED_CROSS_MODULES_ZH:
        for term in m_zh_low:
            idx = core_low.find(term)
            if idx != -1 and not (core_has_soft and _is_softened(core_text, idx, idx + len(term), _SOFTENER_RE)):
                mod_seen.add(mid)
                break
    if _CROSS_MOD_ASCII_RX is not None and core_text:
        for mid, ms, me, _tok in _CROSS_MOD_ASCII_RX.scan(core_text):
            if mid not in mod_seen:
                if not (core_has_soft and _is_softened(core_text, ms, me, _SOFTENER_RE)):
                    mod_seen.add(mid)
    module_needs: list[str] = [mid for mid, _zh in _COMPILED_CROSS_MODULES_ZH if mid in mod_seen]

    # Unpatchable hard overseas qualification check (fast-path substring guard)
    overseas_hard = False
    if any(k in core_low for k in ("海外", "出海", "欧美", "北美", "东南亚", "日韩", "英语", "英文")):
        for m_ov in _OVERSEAS_HARD_REQ_RE.finditer(core_text):
            if not _is_softened(core_text, m_ov.start(), m_ov.end(), _SOFTENER_RE, window=10):
                overseas_hard = True
                break
    if overseas_hard:
        module_needs.append("overseas_hard")

    b_subtype = (
        "vertical_deep"
        if (features.get("f07_industry_years", 0.0) > 0.1 or features.get("f06_vertical_biz", 0.0) >= 1.35)
        else "general_saas"
    )

    return {
        "features": features,
        "sample_tokens": sample_tokens,
        "internal_gate": internal_gate,
        "total_energy": total_energy,
        "module_needs": module_needs,
        "overseas_hard": overseas_hard,
        "b_subtype": b_subtype,
    }


def _compute_industry_prior(
    industry_raw: str,
    domain_tags: list[str],
    internal_gate: bool,
) -> dict[str, float]:
    """Compute boundary/industry prior (internal boundary gate supersedes external industry prior)."""
    if internal_gate:
        return {"A": 0.95, "B": 0.0, "C": 0.0}
    ind = str(industry_raw or "").strip()
    dom_set = set(domain_tags or [])
    prior = {"A": 0.0, "B": 0.0, "C": 0.0}

    if any(k in ind for k in ("社交", "游戏", "音乐", "影视", "广播", "文娱", "动漫")) or ("社交/文娱/游戏" in dom_set):
        prior["C"] += 0.35
    elif (
        any(k in ind for k in (
            "企业服务", "金融", "医疗", "物流", "快递", "教育", "培训", "物业", "智能硬件",
            "消费电子", "专用设备", "电子商务", "检测", "储能", "能源", "制造", "工业", "半导体", "芯片", "汽车",
        ))
        or bool(dom_set & {
            "CRM/企服/SaaS", "ERP/供应链/物流", "金融/风控/财税", "医疗/大健康", "在线教育",
            "房产/建筑/物业", "跨境/出海", "智能硬件/AIoT", "能源/化工/环保", "工业/制造/芯片", "汽车/智驾/出行",
        })
    ):
        prior["B"] += 0.35
    return prior


def _resolve_generic_fallback_persona(job: dict[str, Any], domain_tags: list[str]) -> str:
    """Route low-signal generic PM JDs using company industry + company scale."""
    ind = str(job.get("company_industry") or "").strip()
    scale_min = _parse_company_scale_min(str(job.get("company_scale") or ""))
    dom_set = set(domain_tags or [])
    if any(k in ind for k in ("社交", "游戏", "音乐", "影视", "文娱")) or ("社交/文娱/游戏" in dom_set):
        return "C"
    if scale_min >= 500 and any(k in ind for k in ("互联网", "软件", "通信", "人工智能", "")):
        return "A"
    return "B"


def classify_job_persona(
    job: dict[str, Any],
    detail: dict[str, Any] | None = None,
    *,
    domain_info: dict[str, Any] | None = None,
    sections: dict[str, str] | None = None,
    annotation: dict[str, Any] | None = None,
    weights_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Stage 1 pure JD-side persona classifier returning A/B/C probabilities, mode, modules, and evidence."""
    j = job if isinstance(job, dict) else {}
    d = detail if isinstance(detail, dict) else {}
    cfg = weights_cfg if isinstance(weights_cfg, dict) else load_persona_weights()
    sec = sections if isinstance(sections, dict) else slice_jd_sections(j, d)
    dom = domain_info if isinstance(domain_info, dict) else evaluate_job_domain(j, d)
    domain_tags = list(dom.get("tags") or [])

    extracted = extract_persona_features(sec, weights_cfg=cfg)
    feats = extracted["features"]
    total_energy = extracted["total_energy"]
    internal_gate = extracted["internal_gate"]

    gen_thresh = float(cfg.get("generic_energy_threshold", 1.15))
    hyb_margin = float(cfg.get("hybrid_margin_threshold", 0.15))
    tau = max(0.2, float(cfg.get("temperature", 2.2)))
    weights = cfg.get("weights") or _DEFAULT_WEIGHTS_FALLBACK["weights"]
    bias = cfg.get("bias") or _DEFAULT_WEIGHTS_FALLBACK["bias"]

    prior = _compute_industry_prior(str(j.get("company_industry") or ""), domain_tags, internal_gate)
    logits: dict[str, float] = {}
    for p in PERSONA_IDS:
        w_p = weights.get(p) or {}
        z = float(bias.get(p, 0.0)) + prior.get(p, 0.0)
        for fid, fval in feats.items():
            if fval > 0:
                z += float(w_p.get(fid, 0.0)) * fval
        logits[p] = round(z, 4)

    max_z = max(logits.values())
    exps = {p: math.exp((logits[p] - max_z) / tau) for p in PERSONA_IDS}
    sum_exp = sum(exps.values()) or 1.0
    probs = {p: round(exps[p] / sum_exp, 4) for p in PERSONA_IDS}

    ranked = sorted(PERSONA_IDS, key=lambda p: (probs[p], logits[p]), reverse=True)
    k1, k2 = ranked[0], ranked[1]
    margin = round(probs[k1] - probs[k2], 4)

    if total_energy < gen_thresh:
        mode = "generic"
        k1 = _resolve_generic_fallback_persona(j, domain_tags)
        k2 = next(p for p in ranked if p != k1)
    elif margin >= hyb_margin:
        mode = "single"
    else:
        mode = "hybrid"

    raw_override = str((annotation or {}).get("persona_override") or "").strip().upper()
    override = raw_override if raw_override in PERSONA_IDS else ""
    if override:
        k1 = override
        if k2 == k1:
            k2 = next(p for p in ranked if p != k1)
        mode = "single"

    # Build top-3 human-readable evidence tags for winning persona k1
    w_win = weights.get(k1) or {}
    contribs: list[tuple[float, str]] = []
    for fid, fval in feats.items():
        c = float(w_win.get(fid, 0.0)) * fval
        if c > 0.15:
            tok = extracted["sample_tokens"].get(fid, "")
            lbl = _FEAT_LABEL_MAP.get(fid, fid)
            contribs.append((c, f"{lbl}({tok})" if tok else lbl))
    contribs.sort(key=lambda x: x[0], reverse=True)
    evidence = [item[1] for item in contribs[:3]]
    if internal_gate and not any("对内" in e for e in evidence):
        evidence.insert(0, "对内边界优先门控")

    industry_subtag = str(dom.get("primary") or (domain_tags[0] if domain_tags else "") or "")

    return {
        "primary": k1,
        "secondary": k2 if mode == "hybrid" else "",
        "runner_up": k2,
        "mode": mode,
        "probs": {p: round(probs[p], 3) for p in PERSONA_IDS},
        "logits": logits,
        "margin": round(margin, 3),
        "confidence_energy": round(total_energy, 3),
        "internal_gate": internal_gate,
        "override": override,
        "b_subtype": extracted["b_subtype"],
        "industry_subtag": industry_subtag,
        "module_needs": extracted["module_needs"],
        "overseas_hard": extracted["overseas_hard"],
        "features": feats,
        "evidence": evidence[:3],
    }


# ============================================================================
# Master & Historical Base Candidate Pool Loader
# ============================================================================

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
    for top_k in ("target_role", "header_tagline"):
        if data.get(top_k):
            parts.append(str(data[top_k]))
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


def _extract_primary_zone_terms(data: dict[str, Any], manifest_item: dict[str, Any] | None = None) -> set[str]:
    """Extract high-weight terms appearing in header_tagline, target_role, or top-screen bullets."""
    parts: list[str] = []
    for top_k in ("target_role", "header_tagline"):
        if data.get(top_k):
            parts.append(str(data[top_k]))
    work = data.get("work_experiences") or []
    if len(work) >= 1 and isinstance(work[0], dict):
        if work[0].get("summary"):
            parts.append(str(work[0]["summary"]))
        for b in (work[0].get("bullets") or [])[:3]:
            if b:
                parts.append(str(b))
    if len(work) >= 2 and isinstance(work[1], dict):
        for b in (work[1].get("bullets") or [])[:2]:
            if b:
                parts.append(str(b))
    proj = data.get("project_experiences") or []
    if len(proj) >= 1 and isinstance(proj[0], dict):
        if proj[0].get("summary"):
            parts.append(str(proj[0]["summary"]))
        for b in (proj[0].get("bullets") or [])[:1]:
            if b:
                parts.append(str(b))
    terms = set(_extract_legal_terms("\n".join(parts)))
    if isinstance(manifest_item, dict):
        for anc in (manifest_item.get("primary_anchors") or []):
            s = str(anc or "").strip()
            if s:
                terms.add(s)
    return terms


def _infer_resume_modules(text: str, terms: set[str], manifest_item: dict[str, Any] | None = None) -> set[str]:
    if isinstance(manifest_item, dict) and isinstance(manifest_item.get("modules_included"), list):
        explicit = {str(x).strip() for x in manifest_item["modules_included"] if str(x).strip()}
        if explicit:
            return explicit
    mods: set[str] = set()
    if terms & {"评测体系", "Badcase分析", "消融验证", "防泄露验证"}:
        mods.add("eval_metric")
    if "AI Coding" in terms or re.search(r"github\.com|开源全栈|AI\s*Coding|Vibe\s*Coding", text, re.I):
        mods.add("ai_coding")
    if ("RAG" in terms and "知识库" in terms) or ("知识图谱" in terms) or ("数据底座" in text):
        mods.add("data_rag_depth")
    if ("团队带教" in terms) or ("项目管理" in terms and re.search(r"\d+\s*人团队|项目经理|带教", text)):
        mods.add("pmo_team")
    return mods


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
    master_primary_terms = {tpl: set(terms) for tpl, terms in _COLD_START_PRIMARY_TERMS.items()}
    master_modules = {tpl: set(mods) for tpl, mods in _COLD_START_TEMPLATE_MODULES.items()}
    master_labels = dict(TEMPLATE_LABELS)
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
            p_terms = _extract_primary_zone_terms(jdata, item)
            mods = _infer_resume_modules(text, terms, item)
            persona_code = str(item.get("persona") or TEMPLATE_TO_PERSONA.get(tpl, "")).strip().upper()
            short_lbl = str(item.get("short_label") or item.get("label") or "").strip()
            if tpl in TEMPLATE_IDS:
                if terms:
                    master_terms[tpl] = terms
                if p_terms:
                    master_primary_terms[tpl] = p_terms
                if mods:
                    master_modules[tpl] = mods
                if short_lbl:
                    master_labels[tpl] = short_lbl
            candidates.append({
                "path": str(cand_path),
                "display_path": str(item.get("display_path") or cand_path.as_posix()),
                "source": "master",
                "template": tpl if tpl in TEMPLATE_IDS else "",
                "persona": persona_code if persona_code in PERSONA_IDS else TEMPLATE_TO_PERSONA.get(tpl, ""),
                "job_id": "",
                "target_role": str(jdata.get("target_role") or ""),
                "terms": terms,
                "primary_terms": p_terms,
                "modules": mods,
                "domains": set(item.get("domains") or []),
            })

    if out_dir.is_dir():
        try:
            subdirs = sorted(
                (d for d in out_dir.iterdir() if d.is_dir() and not d.name.startswith(".")),
                key=lambda p: p.name,
                reverse=True,
            )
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
            p_terms = _extract_primary_zone_terms(jdata)
            mods = _infer_resume_modules(text, terms)
            hist_domains: set[str] = set()
            hist_persona = str(jdata.get("persona") or "").strip().upper()
            snap_path = subdir / "jd_snapshot.json"
            snap_jid = str(jdata.get("job_id") or "")
            if snap_path.is_file():
                try:
                    snap = _read_json_safe(str(snap_path))
                    if isinstance(snap, dict):
                        snap_jid = str(snap.get("job_id") or snap_jid)
                        snap_job = {
                            "title": snap.get("title", ""),
                            "company_industry": snap.get("company_industry", ""),
                            "company_scale": snap.get("company_scale", ""),
                        }
                        dom = evaluate_job_domain(snap_job, snap)
                        hist_domains.update(dom.get("tags") or [])
                        if hist_persona not in PERSONA_IDS and (snap.get("jd") or snap.get("jd_clean")):
                            p_info = classify_job_persona(
                                snap_job,
                                {"jd": snap.get("jd_clean") or snap.get("jd") or "", "skill_tags": snap.get("skill_tags") or []},
                                domain_info=dom,
                            )
                            if p_info["mode"] != "generic":
                                hist_persona = p_info["primary"]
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
                "template": PERSONA_TO_TEMPLATE.get(hist_persona, ""),
                "persona": hist_persona if hist_persona in PERSONA_IDS else "",
                "job_id": snap_jid,
                "target_role": str(jdata.get("target_role") or ""),
                "terms": terms,
                "primary_terms": p_terms,
                "modules": mods,
                "domains": hist_domains,
            })

    return {
        "master_terms": master_terms,
        "master_primary_terms": master_primary_terms,
        "master_modules": master_modules,
        "master_labels": master_labels,
        "candidates": candidates,
        "has_masters": any(c["source"] == "master" for c in candidates),
    }


def select_best_patch_base(
    jd_legal_terms: list[str],
    best_template: str,
    domain_tags: list[str],
    base_pool: dict[str, Any],
    job_id: str = "",
    *,
    persona_primary: str = "",
) -> tuple[str, str]:
    """Select the closest base JSON locked to the winning persona/template (zero cross-persona drift)."""
    candidates = (base_pool or {}).get("candidates") or []
    if not candidates:
        return "", "cold_start"

    target_persona = (
        persona_primary.strip().upper()
        if persona_primary and persona_primary.strip().upper() in PERSONA_IDS
        else TEMPLATE_TO_PERSONA.get(best_template, "")
    )
    has_exact_master = any(
        c["source"] == "master" and c.get("template") == best_template
        for c in candidates
    )

    eligible: list[dict[str, Any]] = []
    for cand in candidates:
        same_job = bool(job_id and cand.get("job_id") == job_id)
        if cand["source"] == "master":
            if has_exact_master and cand.get("template") != best_template:
                continue
            eligible.append(cand)
        else:
            cand_persona = cand.get("persona") or ""
            if same_job or not target_persona or not cand_persona or cand_persona == target_persona:
                eligible.append(cand)

    if not eligible:
        eligible = candidates

    jd_set = set(jd_legal_terms)
    dom_set = set(domain_tags or [])
    best_cand = None
    best_rank = (-1, -1, -1)

    for cand in eligible:
        overlap_kw = len(jd_set & cand["terms"]) if jd_set else 0
        overlap_dom = len(dom_set & cand["domains"]) if dom_set else 0
        tpl_match = 1 if (best_template in TEMPLATE_IDS and cand.get("template") == best_template) else 0
        same_job = 1 if (job_id and cand.get("job_id") == job_id) else 0
        rank = (
            overlap_kw * 3 + overlap_dom * 4 + tpl_match * 6 + same_job * 5,
            1 if cand["source"] == "history" else 0,
            overlap_kw,
        )
        if rank > best_rank:
            best_rank = rank
            best_cand = cand

    if best_cand is None:
        return "", "cold_start"
    return best_cand["display_path"], best_cand["source"]


# ============================================================================
# Stage 2 Scoped Fit Scorer (F1-F4) & 4-Tier Router
# ============================================================================

def _score_template_fit(
    tpl: str,
    persona_info: dict[str, Any],
    jd_legal_terms: list[str],
    domain_tags: list[str],
    pool: dict[str, Any],
    total_penalty: int,
    has_any_signal: bool,
    role_mismatch: bool,
    hf_count: int,
    overseas_hard: bool,
) -> dict[str, Any]:
    """Compute F1-F4 fit score (0-100) for a given template M1/M2/M3."""
    tpl_persona = TEMPLATE_TO_PERSONA[tpl]
    master_terms_map = pool.get("master_terms") or _COLD_START_TEMPLATE_TERMS
    master_prim_map = pool.get("master_primary_terms") or _COLD_START_PRIMARY_TERMS
    master_mod_map = pool.get("master_modules") or _COLD_START_TEMPLATE_MODULES

    t_vocab = master_terms_map.get(tpl, _COLD_START_TEMPLATE_TERMS[tpl])
    p_vocab = master_prim_map.get(tpl, _COLD_START_PRIMARY_TERMS[tpl]) & t_vocab
    t_mods = master_mod_map.get(tpl, _COLD_START_TEMPLATE_MODULES[tpl])

    # F1: Position-weighted anchor coverage (0-45)
    if jd_legal_terms:
        weight_sum = 0.0
        missing: list[str] = []
        for kw in jd_legal_terms:
            if kw in p_vocab:
                weight_sum += 1.0
            elif kw in t_vocab:
                weight_sum += 0.72
            else:
                missing.append(kw)
                if kw in _PATCHABLE_LEGAL_SET:
                    weight_sum += 0.32
        cov_ratio = weight_sum / len(jd_legal_terms)
        # Small breadth damper when JD only matched 1 generic term
        breadth_factor = 0.78 if len(jd_legal_terms) == 1 else (0.92 if len(jd_legal_terms) == 2 else 1.0)
        f1_coverage = min(45, int(round(45.0 * cov_ratio * breadth_factor)))
        missing = missing[:5]
    else:
        f1_coverage = 10 if has_any_signal else 0
        missing = []

    # F2: Cross-cutting module readiness (0-25)
    req_patchable = [m for m in persona_info["module_needs"] if m != "overseas_hard"]
    satisfied_mods = [m for m in req_patchable if m in t_mods]
    missing_patchable_mods = [m for m in req_patchable if m not in t_mods]
    if not has_any_signal:
        f2_modules = 0
    else:
        mod_base = 20 + min(5, len(satisfied_mods) * 3)
        mod_deduct = min(12, len(missing_patchable_mods) * 5)
        f2_modules = max(10, min(25, mod_base - mod_deduct))

    # F3: Scoped domain & scenario affinity (0-30; B-specific vertical distance, neutral for A/C)
    dom_set = set(domain_tags or [])
    if not has_any_signal:
        f3_affinity = 0
    elif tpl_persona == "A":
        f3_affinity = 25
        if dom_set & {"Agent/AI平台", "在线教育", "CRM/企服/SaaS"}:
            f3_affinity = 28
    elif tpl_persona == "C":
        f3_affinity = 25
        if dom_set & {"AIGC/多模态", "在线教育", "社交/文娱/游戏", "广告/营销/增长"}:
            f3_affinity = 28
    else:
        if persona_info["b_subtype"] == "general_saas":
            f3_affinity = 26
            if dom_set & {"在线教育", "CRM/企服/SaaS", "Agent/AI平台"}:
                f3_affinity = 29
        elif domain_tags:
            f3_affinity = max(_B_VERTICAL_AFFINITY_30.get(tag, 15) for tag in domain_tags)
        else:
            f3_affinity = 20

    # Perspective alignment adjustment for non-winning templates in template_scores comparison
    win_p = persona_info["primary"]
    if tpl_persona != win_p:
        prob_gap = max(0.0, persona_info["probs"].get(win_p, 0.34) - persona_info["probs"].get(tpl_persona, 0.33))
        perspective_adj = -min(22, max(3, int(round(prob_gap * 32.0))))
    else:
        perspective_adj = 0

    raw_total = f1_coverage + f2_modules + f3_affinity + total_penalty + perspective_adj
    capped = max(0, min(100, raw_total))
    if not has_any_signal:
        capped = 0
    elif role_mismatch or hf_count >= 2:
        capped = min(45, capped)
    elif hf_count == 1 or overseas_hard:
        capped = min(79, capped)

    return {
        "score": capped,
        "F1_coverage": f1_coverage,
        "F2_modules": f2_modules,
        "F3_affinity": f3_affinity,
        "F4_penalty": total_penalty,
        "missing": missing,
        "patchable_modules": missing_patchable_mods,
    }


_GENERIC_SKILL_TAG_STOPWORDS = frozenset({
    "产品经理", "高级产品经理", "资深产品经理", "ai产品经理", "ai 产品经理", "ai应用产品经理",
    "大模型产品经理", "b端产品经理", "c端产品经理", "策略产品经理", "数据产品经理",
    "产品规划", "产品设计", "产品策划", "产品研发", "产品运营", "产品管理", "产品方案", "产品迭代",
    "产品生命周期", "需求分析", "需求文档", "需求管理", "需求梳理", "需求调研",
    "用户调研", "用户体验", "原型设计", "交互设计", "功能设计", "业务分析", "竞品分析", "市场调研",
    "沟通能力", "沟通协调", "跨部门沟通", "跨部门协作", "团队协作", "团队合作", "团队管理",
    "文档撰写", "项目推动", "项目推进", "项目落地", "落地能力", "执行力", "责任心", "自驱力",
    "抗压能力", "逻辑清晰", "学习能力", "表达能力", "文字表达", "书面表达", "业务理解",
    "相关经验", "行业经验", "工作经验", "产品经验", "项目经验", "优先考虑", "加分项",
    "岗位职责", "任职要求", "工作职责", "岗位要求", "任职资格", "职位描述",
    "本科", "硕士", "博士", "大专", "统招本科", "本科以上", "学历不限", "经验不限",
    "人工智能", "互联网", "计算机", "软件工程", "办公软件", "通用办公",
    "axure", "visio", "xmind", "figma", "sketch", "ppt", "word", "excel", "prd", "mrd", "brd",
    "office", "wps", "pdf", "email", "http", "https", "www", "pc", "app", "ui", "ux", "pm", "hr", "it",
    "ok", "or", "and", "the", "for", "with", "from", "good", "team", "work",
    "系统", "平台", "产品", "业务", "客户", "用户", "数据", "模型", "应用", "工具", "方案", "功能",
    "模块", "流程", "场景", "效果", "体验", "效率", "质量", "成本", "能力", "服务", "内容", "文档",
    "信息", "资源", "团队", "公司", "行业", "市场", "需求", "项目", "工作", "任务", "问题", "目标",
    "指标", "结果", "价值", "增长", "优化", "提升", "推进", "落地", "搭建", "设计", "规划", "管理",
    "运营", "合作", "沟通", "协调", "研发", "开发", "测试", "上线", "迭代", "交付", "赋能", "生态",
    "b端产品", "c端产品", "ai产品", "ai应用", "大模型应用", "大模型产品", "智能化", "数字化",
    "ai", "llm等", "经验", "工程", "验证", "生成", "后端", "前端", "算法", "高频", "清晰",
    "分级", "路线图", "原型", "文档", "数据产品", "商业产品", "策略产品", "内容产品",
    "用户产品", "功能产品", "用增产品", "计算机科学", "ai技术", "ai软件", "ai能力", "ai产品体系",
    "跟进", "到位", "方案设计", "资源有限", "规则复杂", "目标建议", "问题诊断", "准确性", "可用性",
})
_SKILL_TAG_NOISE_RE = re.compile(
    r"^(?:\d+\s*[-~至]\s*\d+\s*年|\d+\s*年以上|\d+\s*年|经验不限|在校|应届|本科|硕士|博士|大专|\d+\s*[kK]\b|\d+[.、)）])"
)
_RAW_KW_BAD_INNER_RE = re.compile(
    r"(?:的|了|也|都|并|且|把|将|被|让|使|向|从|在|对|为|与|和|及|或|等|,|"
    r"能够|具备|熟悉|了解|掌握|擅长|拥有|具有|负责|主导|参与|协助|推动|提升|提高|增强|降低|解决|"
    r"进行|实现|完成|提供|支持|开展|结合|针对|基于|通过|利用|根据|按照|确保|保证|满足|包括|以及|并且|"
    r"同时|或者|如果|需要|要求|以上|以下|相关|良好|较强|优秀|熟练|深入|独立|全面|持续|定期|日常|各类|各种|"
    r"一起|清楚|给出|明确|制定|转化为|切实|经历|团队|人员|同事|工程师|设计师|产品经理|产品经验|围绕|平衡|落成)"
)
_RAW_KW_VERB_OBJ_RE = re.compile(
    r"(?:负责|主导|搭建|构建|设计|规划|落地|打造|推进|完善|重构|优化|探索|研发|开发|统筹|承接|梳理|制定)"
    r"(?:公司|部门|团队|核心|整体|新一代|企业级)?(?:的)?"
    r"([^\n,，。；;、：:（）()【】《》“”\"'!?！？]+)"
)
_RAW_KW_CLAUSE_SPLIT_RE = re.compile(r"[\n,，。；;：:（）()【】《》“”\"'!?！？]+")
_RAW_KW_MIXED_TECH_RE = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(?:AI|AIGC|LLM|LLMs|RAG|GraphRAG|Agentic\s+AI|Agent|Multi-Agent|Workflow|Prompt|SaaS|PaaS|IaaS|"
    r"ERP|WMS|CRM|OMS|MES|PLM|SCM|HRM|OA|BI|CDP|MCP|RPA|OCR|ASR|TTS|NLP|CV|PLG|NAS|ToB|ToC|B2B|B2C|"
    r"Function\s+Calling|AI\s+Coding|Vibe\s+Coding|Prompt\s+Engineering)"
    r"(?:[\u4e00-\u9fff]{0,6})?"
    r"(?=$|[\s,，。；;、：:（）()【】《》“”\"'!?！？/|与和及或等的])",
    re.IGNORECASE,
)
_RAW_KW_QUOTED_RE = re.compile(r"[“\"「『《]([^\n,，。；;”\"」』》]{2,10})[”\"」』》]")
_RAW_KW_TRIM_HEAD_RE = re.compile(
    r"^(?:针对|基于|围绕|关于|通过|利用|核心|主要|关键|相关|具体|整体|内部|外部|具备|熟悉|了解|精通|掌握)"
)
_RAW_KW_TRIM_TAIL_RE = re.compile(
    r"(?:的产品规划|产品规划|的产品设计|产品设计|的需求分析|需求分析|的规划|的设计|的落地|的建设|的搭建|"
    r"的优化|的迭代|的研发|的工作|等工作|等相关工作|等相关|的梳理|的制定|的管理|的统筹|的推进|的交付|"
    r"的运营|的能力|的体验|的效率|的效果|等场景|等能力|等功能|等模块|等业务|等系统|等产品|等工具|等方向|"
    r"等文档|等服务|等技术|产品经|产品经理|产品经验|方向|领域|场景|能力|痛点|问题|工作|任务|需求|目标|"
    r"策略|方案|建设|落地|推进|优化|迭代|研发|开发|管理|运营|等|及|与|和|或)+$"
)
_MODULE_DISPLAY_LABELS = {
    "eval_metric": "评测体系",
    "ai_coding": "AI Coding",
    "data_rag_depth": "RAG/数据深度",
    "pmo_team": "产研交付治理",
}


def _clean_raw_kw_candidate(raw: str, *, allow_verb_trim: bool = True) -> str:
    """Clean and validate an extracted raw JD keyword phrase."""
    norm = unicodedata.normalize("NFKC", str(raw or ""))
    tok = re.sub(r"\s+", " ", norm).strip(" \t\r\n·•・-—_.,;:!?/\\|()（）[]【】<>《》“”\"'「」")
    if not tok:
        return ""
    if allow_verb_trim:
        tok = _RAW_KW_TRIM_HEAD_RE.sub("", tok).strip()
        tok = _RAW_KW_TRIM_TAIL_RE.sub("", tok).strip()
    if not tok or len(tok) < 2 or len(tok) > 16:
        return ""
    # Reject trailing/leading slashes or compound slash noise like '用户/功能产品'
    if "/" in tok and not re.fullmatch(r"[A-Za-z0-9]+/[A-Za-z0-9]+", tok):
        return ""
    # Pure Chinese phrases capped at 8 chars to stay crisp like keywords rather than clauses
    if re.fullmatch(r"[\u4e00-\u9fff]+", tok) and len(tok) > 8:
        return ""
    # Reject pure numbers / years / salaries / bullets
    if re.fullmatch(r"[\d.%+\-~至/]+", tok) or _SKILL_TAG_NOISE_RE.match(tok):
        return ""
    low = re.sub(r"\s+", "", tok).lower()
    if low in _GENERIC_SKILL_TAG_STOPWORDS or tok.lower() in _GENERIC_SKILL_TAG_STOPWORDS:
        return ""
    if _RAW_KW_BAD_INNER_RE.search(tok):
        return ""
    return tok


def _hits_forbidden_raw(tok: str, forbidden_lower: set[str]) -> bool:
    low = tok.lower()
    if low in forbidden_lower:
        return True
    if any(fl in low or low in fl for fl in forbidden_lower if len(fl) >= 2):
        return True
    if any(term in low for _lbl, zh_terms in _FORBIDDEN_ZH_LIST for term in zh_terms):
        return True
    if _FORBIDDEN_ASCII_RX is not None and next(_FORBIDDEN_ASCII_RX.scan(tok), None) is not None:
        return True
    return False


def _extract_legal_spans(text_raw: str) -> list[tuple[str, str]]:
    """Return [(raw_span, legal_label), ...] preserving JD's original wording."""
    if not text_raw:
        return []
    out: list[tuple[str, str]] = []
    seen_pairs: set[tuple[str, str]] = set()
    text_lower = text_raw.lower()
    for ch in set(text_lower):
        entries = _LEGAL_BY_CH.get(ch)
        if not entries:
            continue
        for term, lbl in entries:
            idx = text_lower.find(term)
            if idx != -1:
                raw_span = text_raw[idx: idx + len(term)]
                key = (raw_span.lower(), lbl)
                if key not in seen_pairs:
                    seen_pairs.add(key)
                    out.append((raw_span, lbl))
    if _LEGAL_ASCII_RX is not None:
        for lbl, _s, _e, raw_tok in _LEGAL_ASCII_RX.scan(text_raw):
            key = (raw_tok.lower(), lbl)
            if key not in seen_pairs:
                seen_pairs.add(key)
                out.append((raw_tok, lbl))
    return out


def _extract_supplemental_skill_tags(
    job: dict[str, Any],
    detail: dict[str, Any],
    covered_legal_terms: set[str],
    domain_tags: list[str],
    forbidden_hits: list[str],
) -> list[str]:
    """Extract clean, non-redundant BOSS skill tags as lightweight context for hand-writing greetings."""
    raw_items: list[str] = []
    d_skills = detail.get("skill_tags")
    if isinstance(d_skills, list):
        raw_items.extend(str(x or "").strip() for x in d_skills)
    for src in (job.get("skills"), job.get("tags"), detail.get("tags_list")):
        if isinstance(src, list):
            raw_items.extend(str(x or "").strip() for x in src)
        elif isinstance(src, str) and src.strip():
            raw_items.extend(s.strip() for s in re.split(r"[,，、/|；;\n]+", src) if s.strip())

    domain_lower = {d.lower() for d in (domain_tags or [])}
    covered_lower = {c.lower() for c in (covered_legal_terms or set())}
    forbidden_lower = {f.lower() for f in (forbidden_hits or [])}
    out: list[str] = []
    seen_lower: set[str] = set()

    for raw in raw_items:
        tok = _clean_raw_kw_candidate(raw, allow_verb_trim=False)
        if not tok:
            continue
        low = tok.lower()
        if low in seen_lower or low in domain_lower or low in covered_lower:
            continue
        if _hits_forbidden_raw(tok, forbidden_lower):
            continue
        seen_lower.add(low)
        out.append(tok)
        if len(out) >= 6:
            break
    return out


def _extract_raw_jd_keywords(
    *,
    job: dict[str, Any],
    detail: dict[str, Any],
    sections: dict[str, str],
    forbidden_hits: list[str],
) -> list[dict[str, Any]]:
    """Extract high-value raw keywords directly from JD text (title/skills/duty/req/bonus) without LLM."""
    forbidden_lower = {f.lower() for f in (forbidden_hits or [])}
    section_specs = (
        ("title_and_tags", sections.get("title_and_tags") or "", 4.0),
        ("duty_text", sections.get("duty_text") or "", 2.5),
        ("req_main", sections.get("req_main") or "", 1.5),
        ("bonus_text", sections.get("bonus_text") or "", 0.8),
    )
    full_effective = "\n".join(txt for _k, txt, _w in section_specs if txt)
    full_lower = full_effective.lower()

    # Map lower -> {text, score, legal_label, sources, has_structure}
    cand: dict[str, dict[str, Any]] = {}

    def _add(raw_text: str, weight: float, source: str, *, legal_label: str = "", trim: bool = True, structural: bool = False):
        tok = _clean_raw_kw_candidate(raw_text, allow_verb_trim=trim)
        if not tok:
            return
        if _hits_forbidden_raw(tok, forbidden_lower):
            return
        low = re.sub(r"\s+", "", tok).lower()
        # Infer legal_label if not passed
        eff_label = legal_label
        if not eff_label:
            mapped = _extract_legal_terms(tok)
            if mapped:
                eff_label = mapped[0]
        rec = cand.get(low)
        if rec is None:
            cand[low] = {
                "text": tok,
                "score": weight,
                "legal_label": eff_label,
                "sources": {source},
                "structural": structural,
            }
        else:
            # Prefer mixed-case / uppercase original form over all-lowercase
            if any(c.isupper() for c in tok) and not any(c.isupper() for c in rec["text"]):
                rec["text"] = tok
            if source not in rec["sources"]:
                rec["score"] += weight
                rec["sources"].add(source)
            else:
                rec["score"] = max(rec["score"], weight)
            if eff_label and not rec["legal_label"]:
                rec["legal_label"] = eff_label
            if structural:
                rec["structural"] = True

    # Channel 4: BOSS raw skill tags (high signal)
    raw_skills: list[str] = []
    d_skills = detail.get("skill_tags")
    if isinstance(d_skills, list):
        raw_skills.extend(str(x or "").strip() for x in d_skills)
    for src in (job.get("skills"), job.get("tags"), detail.get("tags_list")):
        if isinstance(src, list):
            raw_skills.extend(str(x or "").strip() for x in src)
        elif isinstance(src, str) and src.strip():
            raw_skills.extend(s.strip() for s in re.split(r"[,，、/|；;\n]+", src) if s.strip())
    for sk in raw_skills:
        _add(sk, 3.4, "skill_tag", trim=False, structural=True)

    for sec_name, sec_text_raw, sec_w in section_specs:
        if not sec_text_raw:
            continue
        sec_text = unicodedata.normalize("NFKC", sec_text_raw)
        # Channel 1: Original spans of legal vocabulary terms
        for raw_span, lbl in _extract_legal_spans(sec_text):
            _add(raw_span, sec_w, sec_name, legal_label=lbl, trim=False)

        # Channel 3a: Mixed English+Chinese & specialized tech phrases
        for m in _RAW_KW_MIXED_TECH_RE.finditer(sec_text):
            _add(m.group(0), sec_w + 0.6, sec_name, trim=True, structural=True)

        # Channel 3b: Quoted / bracketed key entities
        for m in _RAW_KW_QUOTED_RE.finditer(sec_text):
            _add(m.group(1), sec_w + 0.8, sec_name, trim=True, structural=True)

        # Channel 3c: Enumeration items separated by '、' (clause-safe, never slice mid-word)
        for clause in _RAW_KW_CLAUSE_SPLIT_RE.split(sec_text):
            if "、" not in clause:
                continue
            parts = [p.strip() for p in clause.split("、") if p.strip()]
            if len(parts) < 2:
                continue
            for part in parts:
                if len(part) <= 10:
                    _add(part, sec_w + 0.4, sec_name, trim=True, structural=True)

        # Channel 2: Duty/req verb-object core business phrases (only keep crisp <=14 char phrases)
        if sec_name in ("duty_text", "req_main"):
            for m in _RAW_KW_VERB_OBJ_RE.finditer(sec_text):
                frag = m.group(1).strip()
                if len(frag) <= 14:
                    _add(frag, sec_w + 0.3, sec_name, trim=True, structural=False)

    # Frequency boost & structural bonus
    for low, rec in cand.items():
        if full_lower and len(low) >= 2:
            cnt = full_lower.count(low)
            if cnt >= 2:
                rec["score"] += min(2.0, 0.7 * (cnt - 1))
        if rec["structural"]:
            rec["score"] += 0.5
        # Slight bonus for informative 3-7 char compound phrases over bare 2-char generic words
        if 3 <= len(rec["text"]) <= 8:
            rec["score"] += 0.25

    ranked = sorted(
        cand.values(),
        key=lambda r: (-r["score"], -len(r["text"]), r["text"]),
    )

    # Substring deduplication: prefer more specific compound phrase or higher-scored term
    selected: list[dict[str, Any]] = []
    for item in ranked:
        low = re.sub(r"\s+", "", item["text"]).lower()
        skip = False
        replace_idx = -1
        for i, prev in enumerate(selected):
            p_low = re.sub(r"\s+", "", prev["text"]).lower()
            if low == p_low:
                skip = True
                break
            # New item is a shorter substring of an already selected more-specific phrase
            if low in p_low and len(p_low) - len(low) <= 6:
                skip = True
                break
            # New item is a slightly longer, more specific phrase wrapping an already selected short term
            if p_low in low and len(low) - len(p_low) <= 5 and item["score"] >= prev["score"] - 1.2:
                replace_idx = i
                break
        if skip:
            continue
        if replace_idx >= 0:
            selected[replace_idx] = item
        else:
            selected.append(item)
        if len(selected) >= 12:
            break

    return [
        {
            "text": s["text"],
            "legal_label": s["legal_label"],
            "sources": sorted(s["sources"]),
            "score": round(s["score"], 2),
        }
        for s in selected
    ]


def _build_greeting_keywords(
    *,
    job: dict[str, Any],
    detail: dict[str, Any],
    sections: dict[str, str],
    jd_legal_terms: list[str],
    domain_tags: list[str],
    forbidden_hits: list[str],
    overseas_hard: bool,
    persona_info: dict[str, Any],
    pool: dict[str, Any],
) -> dict[str, Any]:
    """Build direct raw JD high-value keywords + template safety coloring for custom greetings (V3.2.2)."""
    title_terms = set(_extract_legal_terms(sections.get("title_and_tags") or ""))
    duty_terms = set(_extract_legal_terms(sections.get("duty_text") or ""))
    req_terms = set(_extract_legal_terms(sections.get("req_main") or ""))
    bonus_terms = set(_extract_legal_terms(sections.get("bonus_text") or ""))

    vocab_order = {label: idx for idx, (label, _zh, _asc) in enumerate(_LEGAL_VOCAB)}
    candidate_terms: list[str] = list(jd_legal_terms)
    for kw in bonus_terms:
        if kw not in candidate_terms:
            candidate_terms.append(kw)

    base_weights: dict[str, float] = {}
    for kw in candidate_terms:
        w = 0.0
        if kw in title_terms:
            w += 3.0
        if kw in duty_terms:
            w += 2.0
        if kw in req_terms:
            w += 1.5
        if kw in bonus_terms:
            w += 0.8
        base_weights[kw] = w if w > 0.0 else 0.8

    all_ranked = sorted(
        candidate_terms,
        key=lambda kw: (-base_weights.get(kw, 0.0), vocab_order.get(kw, 999)),
    )

    fb_list = list(forbidden_hits[:6])
    if overseas_hard and not any("海外" in x or "出海" in x for x in fb_list):
        fb_list.append("海外/外语硬要求")

    raw_items = _extract_raw_jd_keywords(
        job=job,
        detail=detail,
        sections=sections,
        forbidden_hits=fb_list,
    )

    master_terms_map = pool.get("master_terms") or _COLD_START_TEMPLATE_TERMS
    master_prim_map = pool.get("master_primary_terms") or _COLD_START_PRIMARY_TERMS
    master_mod_map = pool.get("master_modules") or _COLD_START_TEMPLATE_MODULES
    req_mods = [m for m in (persona_info.get("module_needs") or []) if m != "overseas_hard"]

    by_template: dict[str, dict[str, Any]] = {}
    for tpl in TEMPLATE_IDS:
        t_vocab = master_terms_map.get(tpl, _COLD_START_TEMPLATE_TERMS[tpl])
        p_vocab = master_prim_map.get(tpl, _COLD_START_PRIMARY_TERMS[tpl]) & t_vocab
        t_mods = master_mod_map.get(tpl, _COLD_START_TEMPLATE_MODULES[tpl])

        matched = sorted(
            [kw for kw in all_ranked if kw in t_vocab],
            key=lambda kw: (-(base_weights.get(kw, 0.0) + (0.6 if kw in p_vocab else 0.0)), vocab_order.get(kw, 999)),
        )[:8]
        patchable = [
            kw for kw in all_ranked
            if kw not in t_vocab and kw in _PATCHABLE_LEGAL_SET
        ]
        for mod_id in req_mods:
            if mod_id not in t_mods:
                mod_lbl = _MODULE_DISPLAY_LABELS.get(mod_id, mod_id)
                if mod_lbl not in matched and mod_lbl not in patchable:
                    patchable.append(mod_lbl)

        # Color raw JD keywords by safety/coverage against this template
        colored_items: list[dict[str, str]] = []
        for r_item in raw_items:
            lbl = r_item["legal_label"]
            if lbl and lbl in t_vocab:
                kind = "matched"
                hint = f"JD 原文词（{tpl} 已覆盖 {lbl}，放心直写）"
            elif lbl and lbl in _PATCHABLE_LEGAL_SET:
                kind = "patchable"
                hint = f"JD 原文词（{tpl} 未重点写，事实库可补 {lbl}）"
            else:
                kind = "jd_raw"
                hint = "JD 原文业务/场景词（写话术时精准呼应对方场景）"
            colored_items.append({
                "text": r_item["text"],
                "kind": kind,
                "hint": hint,
            })

        by_template[tpl] = {
            "items": colored_items,
            "matched": matched,
            "patchable": patchable[:5],
        }

    skill_tags = _extract_supplemental_skill_tags(
        job,
        detail,
        set(all_ranked),
        domain_tags,
        fb_list,
    )

    return {
        "raw_items": raw_items,
        "domain_tags": list(domain_tags[:4]),
        "skill_tags": skill_tags,
        "by_template": by_template,
        "forbidden": fb_list,
        "all_ranked": all_ranked[:10],
    }


def evaluate_job_match(
    job: dict[str, Any],
    detail: dict[str, Any] | None = None,
    *,
    domain_info: dict[str, Any] | None = None,
    annotation: dict[str, Any] | None = None,
    base_pool: dict[str, Any] | None = None,
    weights_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate V3.2 two-stage persona classification, F1-F4 fit score, route tier, and locked base recommendation."""
    j = job if isinstance(job, dict) else {}
    d = detail if isinstance(detail, dict) else {}
    pool = base_pool if base_pool is not None else load_base_candidates()
    master_labels = pool.get("master_labels") or TEMPLATE_LABELS

    sections = slice_jd_sections(j, d)
    hard_fails, forbidden_hits = detect_hard_fails(sections, j, d)
    dom = domain_info if isinstance(domain_info, dict) else evaluate_job_domain(j, d)
    domain_tags = list(dom.get("tags") or [])

    persona_info = classify_job_persona(
        j,
        d,
        domain_info=dom,
        sections=sections,
        annotation=annotation,
        weights_cfg=weights_cfg,
    )

    priority_text = "\n".join(
        p for p in (sections["title_and_tags"], sections["duty_text"], sections["req_main"]) if p
    )
    jd_legal_terms = _extract_legal_terms(priority_text)
    if not jd_legal_terms and sections["bonus_text"]:
        jd_legal_terms = _extract_legal_terms(sections["bonus_text"])

    title_raw = str(j.get("title") or d.get("title") or "").strip()
    role_mismatch = bool(
        title_raw and _NON_PM_ROLE_RE.search(title_raw) and not _PM_ROLE_ALLOW_RE.search(title_raw)
    )
    # V3.3.2: 豁免「产品+增长/运营(PLG)」复合岗（如 AI 知识库产品用户增长运营）
    if role_mismatch and re.search(r"产品", title_raw) and re.search(r"增长|运营", title_raw):
        if not re.search(r"架构师|算法|开发|研发|测试|销售|客服|售前|实施|设计师", title_raw):
            plg_hits = sum(
                1
                for pat in (r"AI|大模型|知识库", r"SaaS|PLG|效率工具", r"增长|拉新|转化|数据看板|DAU")
                if re.search(pat, priority_text, re.I)
            )
            if plg_hits >= 2:
                role_mismatch = False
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

    has_any_signal = (
        persona_info["confidence_energy"] > 0.08
        or bool(jd_legal_terms)
        or bool(domain_tags)
        or bool(_PM_ROLE_ALLOW_RE.search(title_raw))
    )

    hf_count = len(hard_fails)
    hf_penalty = -35 if hf_count >= 2 else (-15 if hf_count == 1 else 0)
    overseas_hard = bool(persona_info["overseas_hard"])
    ov_penalty = -8 if overseas_hard else 0
    non_role_hf = hf_count - (1 if role_mismatch else 0)
    fb_penalty = -min(12, max(0, len(forbidden_hits) - non_role_hf) * 3) if forbidden_hits else 0
    total_penalty = max(-45, hf_penalty + ov_penalty + fb_penalty)

    win_persona = persona_info["primary"]
    raw_best_tpl = PERSONA_TO_TEMPLATE[win_persona]

    template_scores: dict[str, int] = {}
    tpl_details: dict[str, dict[str, Any]] = {}
    for tpl in TEMPLATE_IDS:
        det_fit = _score_template_fit(
            tpl=tpl,
            persona_info=persona_info,
            jd_legal_terms=jd_legal_terms,
            domain_tags=domain_tags,
            pool=pool,
            total_penalty=total_penalty,
            has_any_signal=has_any_signal,
            role_mismatch=role_mismatch,
            hf_count=hf_count,
            overseas_hard=overseas_hard,
        )
        template_scores[tpl] = det_fit["score"]
        tpl_details[tpl] = det_fit

    # Ensure winning Stage 1 persona's template never trails another template in display score
    best_score = template_scores[raw_best_tpl]
    for other_tpl in TEMPLATE_IDS:
        if other_tpl != raw_best_tpl and template_scores[other_tpl] >= best_score and best_score > 0:
            template_scores[other_tpl] = max(0, best_score - 2)

    best_sub = tpl_details[raw_best_tpl]
    missing_kws = best_sub["missing"]
    patchable_mods = best_sub["patchable_modules"]
    unpatchable_mods = ["overseas_hard"] if overseas_hard else []

    if role_mismatch or hf_count >= 2 or best_score < 50:
        grade = "C"
    elif hf_count == 0 and not overseas_hard and best_score >= 80:
        grade = "A"
    else:
        grade = "B"

    ann_prio = str((annotation or {}).get("priority") or "").strip()
    if grade == "C" or best_score < 50:
        route_tier = "SKIP"
    elif ann_prio == "1" or best_score < 65:
        route_tier = "FULL_TAILOR"
    elif (
        persona_info["mode"] == "single"
        and grade == "A"
        and best_score >= 80
        and len(missing_kws) <= 1
        and len(patchable_mods) == 0
    ):
        route_tier = "DIRECT_SEND"
    else:
        route_tier = "PATCH_REUSE"

    best_template = "NONE" if route_tier == "SKIP" else raw_best_tpl
    best_tpl_label = TEMPLATE_LABELS["NONE"] if best_template == "NONE" else master_labels.get(best_template, TEMPLATE_LABELS[best_template])

    jid = str(j.get("job_id") or d.get("job_id") or "").strip()
    rec_base, rec_source = (
        ("", "cold_start")
        if route_tier == "SKIP"
        else select_best_patch_base(
            jd_legal_terms,
            raw_best_tpl,
            domain_tags,
            pool,
            job_id=jid,
            persona_primary=win_persona,
        )
    )

    persona_payload = {
        "primary": win_persona,
        "primary_label": PERSONA_LABELS[win_persona],
        "secondary": persona_info["secondary"],
        "secondary_label": PERSONA_LABELS.get(persona_info["secondary"], ""),
        "mode": persona_info["mode"],
        "probs": persona_info["probs"],
        "confidence_energy": persona_info["confidence_energy"],
        "internal_gate": persona_info["internal_gate"],
        "override": persona_info["override"],
        "b_subtype": persona_info["b_subtype"] if "B" in (win_persona, persona_info["secondary"]) else "",
        "industry_subtag": persona_info["industry_subtag"],
        "module_needs": persona_info["module_needs"],
        "patchable_modules": patchable_mods,
        "unpatchable_modules": unpatchable_mods,
        "evidence": persona_info["evidence"],
    }

    fit_scores = {
        "F1_coverage": best_sub["F1_coverage"],
        "F2_modules": best_sub["F2_modules"],
        "F3_affinity": best_sub["F3_affinity"],
        "F4_penalty": best_sub["F4_penalty"],
    }

    greeting_keywords = _build_greeting_keywords(
        job=j,
        detail=d,
        sections=sections,
        jd_legal_terms=jd_legal_terms,
        domain_tags=domain_tags,
        forbidden_hits=forbidden_hits,
        overseas_hard=overseas_hard,
        persona_info=persona_info,
        pool=pool,
    )

    hard_fail_labels = [hf["summary"] for hf in hard_fails]
    reason_parts: list[str] = []
    if persona_info["mode"] == "hybrid" and persona_info["secondary"]:
        reason_parts.append(f"混合画像 {win_persona}+{persona_info['secondary']}（建议主母版微调补卡）")
    elif persona_info["mode"] == "generic":
        reason_parts.append(f"JD信号较泛→默认归{win_persona}")
    else:
        reason_parts.append(f"画像 {PERSONA_LABELS[win_persona]}({int(round(persona_info['probs'][win_persona] * 100))}%)")

    if hard_fail_labels:
        reason_parts.append(f"硬门槛: {'/'.join(hard_fail_labels[:2])}")
    if overseas_hard:
        reason_parts.append("不可补缺口: 海外本地化/工作语言硬要求")
    if jd_legal_terms:
        reason_parts.append(f"命中 {'/'.join(jd_legal_terms[:4])}")
    if patchable_mods:
        reason_parts.append(f"可插拔补齐: {'/'.join(patchable_mods)}")
    if missing_kws:
        reason_parts.append(f"缺口 {'/'.join(missing_kws[:3])}")
    elif route_tier == "DIRECT_SEND":
        reason_parts.append("纯画像核心词全覆盖可直投")
    if forbidden_hits:
        reason_parts.append(f"隔离 {'/'.join(forbidden_hits[:3])}")

    return {
        "best_template": best_template,
        "best_template_label": best_tpl_label,
        "score": best_score,
        "grade": grade,
        "route_tier": route_tier,
        "route_label": ROUTE_TIER_LABELS[route_tier],
        "persona": persona_payload,
        "fit_scores": fit_scores,
        "greeting_keywords": greeting_keywords,
        "template_scores": template_scores,
        # Backward-compatible sub_scores mapping for legacy callers
        "sub_scores": {
            "archetype": best_sub["F1_coverage"],
            "keywords": best_sub["F2_modules"],
            "domain": best_sub["F3_affinity"],
            "penalty": best_sub["F4_penalty"],
        },
        "hard_fails": hard_fail_labels,
        "forbidden_hits": forbidden_hits,
        "missing_keywords": missing_kws,
        "recommended_base": rec_base,
        "recommended_base_source": rec_source,
        "reason": (
            "；".join(reason_parts)
            if has_any_signal
            else "未检测到有效岗位或业务领域信号"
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
    weights_path: str | Path | None = None,
) -> dict[str, dict[str, Any]]:
    """Batch-score all jobs using a single cached scan of weights + master/historical resume bases."""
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
    weights_cfg = load_persona_weights(weights_path)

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
            weights_cfg=weights_cfg,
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
    annotation: dict[str, Any] | None = None,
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
    industry = str(payload.get("industry") or payload.get("company_industry") or "").strip()[:120]
    company_scale = str(payload.get("company_scale") or "").strip()[:60]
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
        "company_scale": company_scale,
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
        annotation=annotation,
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
