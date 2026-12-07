#!/usr/bin/env python3
"""Weighted rule-based business domain classification engine for BOSS job records."""

import re

GENERIC_INDUSTRIES = frozenset({
    "互联网",
    "人工智能",
    "计算机软件",
    "计算机服务",
    "其他行业",
    "咨询",
    "其他专业服务",
})

_NOISE_MASK_RE = re.compile(
    r"(?:机器|深度|强化|迁移|联邦|自主|快速|持续|终身|自我|主动)学习"
    r"|学习(?:能力|热情|成本|精神|心态|曲线|氛围)"
    r"|(?:内容|数据|安全|隐私|模型|算法|业务|法务)(?:合规|风控)"
    r"|合规(?:要求|性|审核|审查|检查)"
    r"|HRBP|人事|招聘(?:主管|经理|专员|者)",
    re.IGNORECASE,
)

_REQ_SPLIT_RE = re.compile(
    r"(?:任职要求|岗位要求|职位要求|任职资格|岗位资格|资格要求|你需要具备|加分项|优先条件)[:：]?"
)


def _ascii_rx(terms):
    """Build one case-insensitive regex for ASCII abbreviations safe adjacent to CJK."""
    cleaned = [re.escape(t) for t in terms if t]
    if not cleaned:
        return None
    joined = "|".join(cleaned)
    return re.compile(rf"(?<![A-Za-z0-9])(?:{joined})(?![A-Za-z0-9])", re.IGNORECASE)


# (name, tier, boss_industries, zh_terms, ascii_terms)
# Covers all 14 official BOSS company_industry categories (120+ sub-categories).
DOMAIN_TAXONOMY = (
    (
        "智能硬件/AIoT",
        "vertical",
        (
            "智能硬件/消费电子",
            "智能硬件",
            "消费电子",
            "计算机硬件",
            "电子/硬件开发",
            "物联网",
            "家用电器",
            "计算机/通信/其他电子设备",
            "家具/家电/家居",
        ),
        (
            "智能硬件", "物联网", "智能穿戴", "智能眼镜", "ai眼镜", "智能手表", "耳机",
            "智能家居", "家电", "机器人", "具身智能", "消费电子", "端侧", "嵌入式",
            "智能玩具", "ai玩具", "智能音箱", "扫地机", "安防硬件", "硬件产品", "软硬件",
            "无人机", "摄像头", "终端设备", "ai手机", "手机厂商", "智能终端",
        ),
        ("AIoT", "IoT", "3C"),
    ),
    (
        "电商/消费/零售",
        "vertical",
        (
            "电子商务",
            "新零售",
            "批发/零售",
            "食品/饮料/烟酒",
            "服装/纺织",
            "家具/家居",
            "日化",
            "珠宝/首饰",
            "其他消费品",
        ),
        (
            "电商", "直播带货", "零售", "店铺运营", "选品", "商品运营", "买手", "导购",
            "货架", "交易平台", "商家端", "买家端", "下单转化", "拼多多", "淘宝", "天猫",
            "抖音电商", "小红书电商", "新零售",
        ),
        (),
    ),
    (
        "跨境/出海",
        "vertical",
        (
            "进出口贸易",
            "跨境物流",
        ),
        (
            "跨境", "独立站", "亚马逊", "出海", "海外市场", "海外用户", "海外业务",
            "欧美市场", "北美市场", "东南亚", "全球化", "国际化", "外贸", "国际货代",
            "日语", "蚂蚁国际",
        ),
        ("Amazon", "Shopify", "TEMU", "TikTok", "SHEIN", "CapCut", "Overseas", "Global"),
    ),
    (
        "CRM/企服/SaaS",
        "vertical",
        (
            "企业服务",
            "云计算",
            "人力资源服务",
            "法律",
            "翻译",
        ),
        (
            "协同办公", "企业服务", "企业微信", "飞书", "钉钉", "智能客服", "客服系统",
            "在线客服", "工单系统", "外呼", "电销", "线索跟进", "销售赋能", "低代码",
            "审批流", "人事系统", "招聘系统", "企服", "中后台产品", "客户管理", "法律科技",
            "智能法务",
        ),
        ("CRM", "SCRM", "SaaS", "OA"),
    ),
    (
        "ERP/供应链/物流",
        "vertical",
        (
            "快递",
            "公路物流",
            "同城货运",
            "跨境物流",
            "即时配送",
            "装卸搬运和仓储业",
            "客运服务",
            "港口/铁路/公路/机场",
            "交通/运输",
            "物流/仓储",
        ),
        (
            "供应链", "仓储", "物流", "快递", "货代", "采购系统", "库存管理", "履约",
            "排产", "进销存", "货运",
        ),
        ("ERP", "WMS", "TMS", "OMS", "MES"),
    ),
    (
        "广告/营销/增长",
        "vertical",
        (
            "广告营销",
            "广告/公关/会展",
        ),
        (
            "广告投放", "信息流广告", "广告系统", "广告平台", "投放平台", "营销自动化",
            "营销agent", "ai营销", "智能营销", "广告素材", "素材生成", "私域运营",
            "私域", "获客", "商业化变现", "流量变现", "增长黑客", "用户增长", "精准营销",
            "社媒营销", "买量",
        ),
        ("DSP", "SSP", "RTB", "MarTech", "SEO", "SEM"),
    ),
    (
        "金融/风控/财税",
        "vertical",
        (
            "互联网金融",
            "银行",
            "投资/融资",
            "证券/期货",
            "基金",
            "保险",
            "租赁/拍卖/典当/担保",
            "信托",
            "财富管理",
            "其他金融业",
            "财务/审计/税务",
        ),
        (
            "金融", "银行", "证券", "券商", "保险", "基金", "信贷", "消费金融",
            "支付系统", "第三方支付", "清算", "财税", "财务软件", "投研", "量化",
            "催收", "反欺诈", "风控模型", "贷前", "贷后", "财富管理", "跨境支付",
        ),
        ("Fintech",),
    ),
    (
        "在线教育",
        "vertical",
        (
            "在线教育",
            "培训/辅导机构",
            "职业培训",
            "学前教育",
            "学校/学历教育",
            "学术/科研",
        ),
        (
            "在线教育", "教育", "教培", "幼教", "题库", "作业批改", "备课", "教研",
            "网课", "学习机", "口语陪练", "英语口语", "留学", "职业教育", "学员",
            "互动课堂", "校园", "高校", "课程体系",
        ),
        ("K12",),
    ),
    (
        "医疗/大健康",
        "vertical",
        (
            "医疗健康",
            "医疗服务",
            "医美服务",
            "医疗器械",
            "IVD",
            "生物/制药",
            "医药批发零售",
            "医疗研发外包",
            "保健/养生",
        ),
        (
            "医疗", "医药", "医院", "问诊", "导诊", "临床", "病历", "医学影像",
            "体检", "康养", "大健康", "医疗器械", "生物医药", "制药", "基因",
            "健康管理", "慢病", "药企",
        ),
        ("IVD",),
    ),
    (
        "社交/文娱/游戏",
        "vertical",
        (
            "游戏",
            "社交网络与媒体",
            "文化艺术/娱乐",
            "体育",
            "广播/影视",
            "新闻/出版",
            "休闲/娱乐",
        ),
        (
            "社交产品", "社交软件", "社交平台", "泛娱乐", "交友", "婚恋", "语音房",
            "陪聊", "游戏", "电竞", "直播平台", "短剧", "动漫", "二次元", "潮玩",
            "内容社区", "音频平台", "音乐平台", "网文", "情感陪伴", "虚拟陪伴",
            "虚拟人", "ai陪伴", "ai ugc",
        ),
        ("UGC",),
    ),
    (
        "汽车/智驾/出行",
        "vertical",
        (
            "新能源汽车",
            "汽车智能网联",
            "汽车经销商",
            "汽车后市场",
            "汽车研发/制造",
            "汽车零部件",
            "摩托车/自行车制造",
            "4S店/后市场",
        ),
        (
            "汽车", "智驾", "自动驾驶", "智能座舱", "车联网", "车机", "新能源汽车",
            "网约车", "出行平台", "主机厂", "车企", "智能网联",
        ),
        (),
    ),
    (
        "工业/制造/芯片",
        "vertical",
        (
            "半导体/芯片",
            "电子/半导体/集成电路",
            "通用设备",
            "专用设备",
            "电气机械/器材",
            "金属制品",
            "非金属矿物制品",
            "橡胶/塑料制品",
            "化学原料/化学制品",
            "仪器仪表",
            "自动化设备",
            "印刷/包装/造纸",
            "铁路/船舶/航空/航天制造",
            "新材料",
            "机械设备/机电/重工",
            "仪器仪表/工业自动化",
            "原材料及加工/模具",
            "其他制造业",
            "检测/认证/知识产权",
        ),
        (
            "工业质检", "智能制造", "工业互联网", "工厂", "半导体", "芯片", "电子研发",
            "三维", "机械", "机电", "重工", "制造业", "产线", "检测认证", "知识产权",
            "专利", "自动化设备", "仪器仪表",
        ),
        ("EDA", "CAD"),
    ),
    (
        "能源/化工/环保",
        "vertical",
        (
            "光伏",
            "储能",
            "动力电池",
            "风电",
            "其他新能源",
            "新能源",
            "环保",
            "化工",
            "电力/热力/燃气/水利",
            "石油/石化",
            "矿产/地质采掘/冶炼",
        ),
        (
            "光伏", "储能", "动力电池", "风电", "新能源", "电力", "电网", "碳中和",
            "碳足迹", "环保", "化工", "石油", "石化", "矿产",
        ),
        (),
    ),
    (
        "政务/安全/通信",
        "vertical",
        (
            "信息安全",
            "通信/网络设备",
            "运营商/增值服务",
            "政府/公共事业",
            "非营利组织",
            "农/林/牧/渔",
        ),
        (
            "政务", "g端", "智慧城市", "公安", "司法", "信息安全", "网络安全",
            "网安", "运营商", "通信", "智慧园区", "智慧农业",
        ),
        ("5G",),
    ),
    (
        "房产/建筑/物业",
        "vertical",
        (
            "装修装饰",
            "房屋建筑工程",
            "土木工程",
            "机电工程",
            "物业管理",
            "房地产中介/租赁",
            "建筑材料",
            "房地产开发经营",
            "建筑设计",
            "建筑工程咨询服务",
            "土地与公共设施管理",
            "工程施工",
        ),
        (
            "房地产", "房产", "物业", "楼宇", "建筑设计", "家装", "租房", "工程施工",
        ),
        ("BIM",),
    ),
    (
        "本地生活/文旅/服务",
        "vertical",
        (
            "生活服务(O2O)",
            "餐饮",
            "美容美发",
            "美容/美发",
            "美容",
            "酒店/民宿",
            "运动/健身",
            "家政服务",
            "旅游/景区",
            "婚庆/摄影",
            "宠物服务",
            "回收/维修",
            "其他生活服务",
        ),
        (
            "本地生活", "外卖", "酒旅", "旅游", "酒店", "民宿", "餐饮", "美容",
            "医美", "健身", "宠物", "门店",
        ),
        ("O2O",),
    ),
    # Layer 2: AI product forms (supplementary / fallback)
    (
        "AIGC/多模态",
        "ai_form",
        (),
        (
            "多模态", "文生图", "文生视频", "图生视频", "图像生成", "视频生成", "数字人",
            "音视频", "图像编辑", "视频剪辑", "剪映", "视觉类ai", "stable diffusion",
            "设计工具", "设计师", "生图", "生视频",
        ),
        ("AIGC", "ComfyUI", "Midjourney"),
    ),
    (
        "语音/对话AI",
        "ai_form",
        (),
        (
            "语音类ai", "语音助手", "语音交互", "语音合成", "语音识别", "实时语音",
            "声学", "对话机器人", "语义类ai", "智能语音",
        ),
        ("TTS", "ASR"),
    ),
    (
        "Agent/AI平台",
        "ai_form",
        (),
        (
            "智能体", "工作流", "ai中台", "ai平台", "模型平台", "大模型评测",
            "vibe-coding", "vibe coding", "coding agent", "agent harness",
            "知识库问答", "个人助理",
        ),
        ("Agent", "Workflow", "LLMOps", "MCP", "RAG"),
    ),
    (
        "搜索/推荐/数据",
        "ai_form",
        ("大数据",),
        (
            "搜索推荐", "推荐系统", "推荐算法", "搜索引擎", "数据中台", "数据产品",
            "商业智能", "大数据", "数据分析平台", "指标平台",
        ),
        ("BI",),
    ),
)


_COMPILED_DOMAINS = [
    (
        name,
        tier,
        industries,
        tuple(t.lower() for t in zh_terms),
        _ascii_rx(ascii_terms),
    )
    for name, tier, industries, zh_terms, ascii_terms in DOMAIN_TAXONOMY
]


def _match_terms(text_raw, text_lower, zh_terms, ascii_rx):
    """Find deduplicated matched terms across Chinese substring literals and ASCII regex."""
    hits = []
    seen = set()
    if text_lower:
        for term in zh_terms:
            if term in text_lower and term not in seen:
                seen.add(term)
                hits.append(term)
        if ascii_rx is not None:
            for match in ascii_rx.finditer(text_raw):
                val = match.group(0)
                key = val.lower()
                if key not in seen:
                    seen.add(key)
                    hits.append(val)
    return hits


def _strip_skills_prefix(jd_text, skills_text):
    """Strip duplicated list skills header prepended to detail JD text."""
    text = str(jd_text or "")
    if skills_text:
        tokens = [t.strip() for t in str(skills_text).replace("｜", "|").split("|") if t.strip()]
        prefix = " ".join(tokens)
        if prefix and text.startswith(prefix):
            text = text[len(prefix):].lstrip()
    return _NOISE_MASK_RE.sub(" ", text)


def _match_boss_industry(industry_val, targets):
    if not industry_val or not targets:
        return False
    for target in targets:
        if industry_val == target or target in industry_val:
            return True
    return False


def evaluate_job_domain(job, detail=None):
    """Classify a single (job, detail) pair into 1-3 business domain tags with evidence."""
    j = job if isinstance(job, dict) else {}
    d = detail if isinstance(detail, dict) else {}

    title = str(j.get("title") or "")
    boss_name = str(j.get("boss_name") or "")
    industry = str(j.get("company_industry") or "").strip()
    skills = str(j.get("skills") or "")
    jd_clean = _strip_skills_prefix(d.get("jd") or "", skills)

    jd_parts = _REQ_SPLIT_RE.split(jd_clean, maxsplit=1)
    jd_core = jd_parts[0]
    jd_req = jd_parts[1] if len(jd_parts) > 1 else ""

    title_lower = title.lower()
    boss_lower = boss_name.lower()
    skills_lower = skills.lower()
    jd_core_lower = jd_core.lower()
    jd_req_lower = jd_req.lower()

    is_concrete_industry = bool(industry and industry not in GENERIC_INDUSTRIES)
    scored = {}
    evidences = {}

    for name, tier, boss_inds, zh_terms, ascii_rx in _COMPILED_DOMAINS:
        score = 0.0
        ev = []

        if is_concrete_industry and _match_boss_industry(industry, boss_inds):
            score += 4.5
            ev.append(f"行业:{industry}")

        t_hits = _match_terms(title, title_lower, zh_terms, ascii_rx)
        if t_hits:
            score += 5.5 + min(len(t_hits) - 1, 2) * 1.5
            ev.append("标题:" + "/".join(t_hits[:2]))

        b_hits = _match_terms(boss_name, boss_lower, zh_terms, ascii_rx)
        if b_hits:
            score += 3.5
            ev.append("公司:" + b_hits[0])

        s_hits = _match_terms(skills, skills_lower, zh_terms, ascii_rx)
        if s_hits:
            score += 3.0 + min(len(s_hits) - 1, 2) * 0.8
            ev.append("标签:" + "/".join(s_hits[:2]))

        c_hits = _match_terms(jd_core, jd_core_lower, zh_terms, ascii_rx)
        if c_hits:
            score += min(len(c_hits), 4) * 2.0
            ev.append("JD职责:" + "/".join(c_hits[:3]))

        r_hits = _match_terms(jd_req, jd_req_lower, zh_terms, ascii_rx)
        if r_hits:
            score += min(len(r_hits), 3) * 0.7
            ev.append("JD要求:" + "/".join(r_hits[:2]))

        if score > 0:
            scored[(name, tier)] = score
            evidences[name] = ev

    verticals = sorted(
        ((name, sc) for (name, tier), sc in scored.items() if tier == "vertical" and sc >= 2.0),
        key=lambda item: (-item[1], item[0]),
    )
    ai_forms = sorted(
        ((name, sc) for (name, tier), sc in scored.items() if tier == "ai_form" and sc >= 2.0),
        key=lambda item: (-item[1], item[0]),
    )

    chosen = []
    if verticals:
        top_name, top_score = verticals[0]
        chosen.append((top_name, "vertical", top_score))
        if len(verticals) > 1:
            second_name, second_score = verticals[1]
            if second_score >= 4.0 or second_score >= top_score * 0.40:
                chosen.append((second_name, "vertical", second_score))
        if len(chosen) < 3 and ai_forms and ai_forms[0][1] >= 4.0:
            chosen.append((ai_forms[0][0], "ai_form", ai_forms[0][1]))
    elif ai_forms:
        for name, sc in ai_forms[:2]:
            chosen.append((name, "ai_form", sc))
    elif is_concrete_industry:
        chosen.append((industry, "industry_raw", 1.0))
        evidences[industry] = [f"行业:{industry}"]

    items = [
        {
            "name": name,
            "tier": tier,
            "score": round(sc, 1),
            "evidence": evidences.get(name, []),
        }
        for name, tier, sc in chosen
    ]
    tags = [item["name"] for item in items]
    return {
        "tags": tags,
        "primary": tags[0] if tags else "",
        "items": items,
    }


def evaluate_dataset_domains(jobs, details):
    """Compute business domain classifications keyed by job_id (or fallback __idx_{i})."""
    by_id = {}
    by_link = {}
    for det in details or []:
        if not isinstance(det, dict):
            continue
        jid = str(det.get("job_id") or "").strip()
        link = str(det.get("job_link") or det.get("link") or "").strip()
        if jid and jid not in by_id:
            by_id[jid] = det
        if link and link not in by_link:
            by_link[link] = det

    result = {}
    for idx, job in enumerate(jobs or []):
        if not isinstance(job, dict):
            continue
        jid = str(job.get("job_id") or "").strip()
        link = str(job.get("job_link") or "").strip()
        detail = (jid and by_id.get(jid)) or (link and by_link.get(link)) or None
        key = jid or f"__idx_{idx}"
        result[key] = evaluate_job_domain(job, detail)
    return result
