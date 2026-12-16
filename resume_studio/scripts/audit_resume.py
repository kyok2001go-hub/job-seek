#!/usr/bin/env python3
"""Deterministic pre-assembly audit gate for tailored_experience.json and boss_greeting.txt."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

STUDIO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FACTS = STUDIO_ROOT / "02_career_base" / "work_facts.md"
DEFAULT_GUARDRAILS = STUDIO_ROOT / "02_career_base" / "guardrails.md"
DEFAULT_FOCUS_HIGHLIGHTS = STUDIO_ROOT / "02_career_base" / "focus_highlights.md"

STATIC_BUZZWORDS = (
    "助力企业数字化升级",
    "深度赋能",
    "推动业务发展",
    "提升用户体验",
    "持续优化迭代",
    "有效解决痛点",
    "行业领先",
    "革命性突破",
)

WEAK_OPENING_VERB_RE = re.compile(r"^(参与|协助|配合|辅助|负责维护|帮忙)")
ABSTRACT_PREFIX_RE = re.compile(
    r"(跨线抽象|降级策略|能力复用|价值闭环|全链路(?:智能化)?赋能|工程化(?:闭环|治理)|"
    r"需求优先级与从\s*0\s*到\s*1|^(?:从\s*0\s*到\s*1(?:[（(]0-1[）)])?)$|"
    r"^(?:需求优先级|跨部门协作|系统化赋能|多端协同|敏捷迭代与协同)(?:与|/|、))"
)
DELIVERY_VERB_RE = re.compile(r"(主导|交付|上线|推出|建立|搭建|重构|落地|开发|完成|带教|负责|解决)")
OBSCURE_JARGON_PATTERNS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"参考源强约束"), "参考源强约束", "建议改用大白话，如“限定参考课件范围并结合人工审校”"),
    (re.compile(r"(?<!参考)来源强约束"), "来源强约束", "生造缩写词，建议改用大白话，如“限定参考课件范围并结合人工审校”"),
    (re.compile(r"多营期串扰"), "多营期串扰", "建议改用大白话，如“让不同期次培训数据相互独立、互不影响”"),
    (re.compile(r"贯穿[^，。；]{0,12}闭环"), "贯穿…闭环", "请核对是否为两个独立功能硬凑成的闭环，避免语义失真"),
    (re.compile(r"内容隔离复制架构"), "内容隔离复制架构", "建议补充业务大白话解释，如“各期内容独立复制、互不干扰”"),
    (
        re.compile(r"AIGC\s*智能文档(?:对话|问答)", re.IGNORECASE),
        "AIGC智能文档对话",
        "“文档对话/问答”属知识库检索问答能力，请勿为凑词生硬前置粘贴“AIGC”标签",
    ),
    (
        re.compile(r"多租户权限数据隔离"),
        "多租户权限数据隔离",
        "三个双字名词生硬粘连，建议改为“多租户数据隔离”或“多租户权限与数据隔离”",
    ),
)

_GLOSSARY_BRACKET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?:大模型|大语言模型)\s*[（(]\s*LLMs?\s*[)）]", re.IGNORECASE), "大模型(LLM)"),
    (re.compile(r"工作流\s*[（(]\s*Workflows?\s*[)）]", re.IGNORECASE), "工作流(Workflow)"),
    (re.compile(r"(?:智能体|多智能体)\s*[（(]\s*(?:AI\s*)?(?:Multi-)?Agents?\s*[)）]", re.IGNORECASE), "智能体(Agent)"),
    (re.compile(r"提示词(?:工程)?\s*[（(]\s*Prompts?(?:\s*Engineering)?\s*[)）]", re.IGNORECASE), "提示词(Prompt)"),
    (re.compile(r"检索增强(?:生成)?\s*[（(]\s*RAG\s*[)）]", re.IGNORECASE), "检索增强(RAG)"),
    (re.compile(r"从\s*0\s*到\s*1\s*[（(]\s*0\s*[-–—→]\s*1\s*[)）]"), "从0到1(0-1)"),
    (re.compile(r"(?:用户增长|日活跃?用户)\s*[（(]\s*DAU\s*[)）]", re.IGNORECASE), "用户增长(DAU)"),
)
_ASCII_GLOSS_BRACKET_RE = re.compile(r"(?<=[\u4e00-\u9fff])\s*[（(]([A-Za-z][A-Za-z0-9\-/ ]{1,15})[)）]")

_PROSE_TECH_FAMILY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("llm", re.compile(r"(?:大模型|大语言模型|(?<![A-Za-z0-9])LLMs?(?![A-Za-z0-9]))", re.IGNORECASE)),
    ("agent", re.compile(r"(?:多?智能体|(?<![A-Za-z0-9])(?:Multi-)?Agents?(?![A-Za-z0-9]))", re.IGNORECASE)),
    ("workflow", re.compile(r"(?:工作流|流程编排|(?<![A-Za-z0-9])Workflows?(?![A-Za-z0-9]))", re.IGNORECASE)),
    ("rag", re.compile(r"(?:检索增强|向量检索|(?<![A-Za-z0-9])(?:Graph)?RAG(?![A-Za-z0-9]))", re.IGNORECASE)),
    ("prompt", re.compile(r"(?:提示词|(?<![A-Za-z0-9])Prompts?(?![A-Za-z0-9]))", re.IGNORECASE)),
    ("multimodal", re.compile(r"多模态")),
    ("aigc", re.compile(r"(?<![A-Za-z0-9])AIGC(?![A-Za-z0-9])", re.IGNORECASE)),
    ("finetune", re.compile(r"(?:模型微调|(?<![A-Za-z0-9])(?:SFT|LoRA)(?![A-Za-z0-9]))", re.IGNORECASE)),
    ("eval", re.compile(r"(?:评测体系|消融实验|(?<![A-Za-z0-9])Eval(?![A-Za-z0-9]))", re.IGNORECASE)),
)

_STRICT_PROSE_CODES = frozenset({
    "BILINGUAL_BRACKET_STUFFING",
    "CLAUSE_TECH_STACKING",
    "FEATURE_LIST_OVERLOAD",
    "OBSCURE_JARGON_WARNING",
    "ABSTRACT_PREFIX_DETECTED",
    "DUAL_TOPIC_PACKING",
    "GREETING_CLOSING_CTA_MISSING",
})
DIRTY_CHAR_RE = re.compile(r"[\u200b-\u200f\ufeff\u202a-\u202e\u2060\x00-\x08\x0b\x0c\x0e-\x1f]")
DIRTY_MARKER_RE = re.compile(r"(\[X%\]|\[待补充\]|\bTODO\b|\bTBD\b|\bneeds_proof\b|<<<|>>>|\{\")", re.IGNORECASE)

GREETING_WEAK_OPENING_RE = re.compile(r"(您好|你好|打扰|冒昧|看到贵司|关注到|贵司在招)")
GREETING_ANTI_PATTERN_RE = re.compile(
    r"(一直关注贵司|慕名贵司|在.{1,10}方面具备|期待您的回复|期望薪资|期望月薪|年薪|月薪|\d+\s*[kK]起)"
)
GREETING_CLOSING_CTA_RE = re.compile(
    r"(?:可以|方便|有机会|能否|能|有空|方不方便)"
    r"(?:进一步|抽空|简单|先)?"
    r"(?:聊聊|聊一聊|聊一下|沟通|沟通一下|交流|交流一下|详聊|深入聊聊|深入沟通)"
    r"(?:吗|么|嘛)?[？?。！!]*$"
)


def _strip_thousands(text: str) -> str:
    """Remove thousands separators like 1,000 -> 1000 without breaking prose commas."""
    return re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)


def _mask_idiom_numbers(text: str) -> str:
    """Mask fixed idiomatic phrases like 0-1 / 0→1 / 从0到1 before extracting numeric claims."""
    masked = re.sub(r"从\s*0\s*到\s*1", "从X到Y", text)
    masked = re.sub(r"(?<![0-9.])0\s*[-–—→]+\s*1(?![0-9.])", "X-Y", masked)
    return masked


def _strip_bold_markers(text: str) -> str:
    return text.replace("**", "").strip()


def _split_keyword_variants(kw: str) -> list[str]:
    """Split '大模型（LLM）' or '工作流(Workflow)' into ['大模型', 'LLM'] plus full text."""
    clean = kw.strip().strip("`").strip()
    if not clean:
        return []
    variants = [clean]
    m = re.match(r"^(.+?)[（(]([^）)]+)[）)]$", clean)
    if m:
        main_part = m.group(1).strip()
        alias_part = m.group(2).strip()
        if main_part:
            variants.append(main_part)
        if alias_part:
            variants.append(alias_part)
    return list(dict.fromkeys(variants))


def keyword_in_text(kw: str, text: str) -> bool:
    """Match keyword against text using ASCII word boundaries or whitespace-insensitive Chinese match."""
    variants = _split_keyword_variants(kw)
    if not variants:
        return False

    compact_text = re.sub(r"\s+", "", text).lower()
    for term in variants:
        if re.fullmatch(r"[A-Za-z0-9_+.\-/ ]+", term):
            pattern = rf"(?i)(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])"
            if re.search(pattern, text):
                return True
        else:
            compact_term = re.sub(r"\s+", "", term).lower()
            if compact_term and compact_term in compact_text:
                return True
    return False


def _split_kw_cell(cell_text: str, *, is_forbidden: bool = False) -> list[str]:
    cleaned = re.sub(r"[`*_]", "", cell_text).strip()
    if not cleaned or cleaned in ("-", "—", "无", "暂无"):
        return []
    raw_items = [x.strip() for x in re.split(r"[、,，;；]", cleaned) if x.strip()]
    results: list[str] = []
    for item in raw_items:
        if is_forbidden:
            # Trim descriptive suffix like 'DAU/MAU/NPS/留存率未实证数值'
            trimmed = re.sub(r"(未实证数值|未统计数值|等.*)$", "", item).strip()
            if not trimmed:
                continue
            if "/" in trimmed and len(trimmed) <= 24:
                parts = [p.strip() for p in trimmed.split("/") if p.strip()]
                for p in parts:
                    if len(p) <= 12:
                        results.append(p)
            elif len(trimmed) <= 12:
                results.append(trimmed)
        else:
            results.append(item)
    return list(dict.fromkeys(results))


def parse_match_analysis_keyword_buckets(md_text: str) -> dict[str, list[str]]:
    """Extract keyword buckets from Section 2 table of match_analysis.md (supports V2.5 3-col and V2.8 4-col)."""
    core_anchors: list[str] = []
    natural_echo: list[str] = []
    safe_kws: list[str] = []
    forbidden_kws: list[str] = []
    in_bucket_table = False
    is_v28_four_col = False

    for line in md_text.splitlines():
        stripped = line.strip()
        if (
            "三桶关键词" in stripped
            or ("Safe-to-Echo" in stripped and "Forbidden" in stripped)
            or ("Core Anchor" in stripped and "Forbidden" in stripped)
            or ("核心锚点" in stripped and "Forbidden" in stripped)
        ):
            in_bucket_table = True
            is_v28_four_col = False
        elif in_bucket_table and stripped.startswith("## "):
            break

        if not in_bucket_table or not stripped.startswith("|"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if len(cells) < 3:
            continue
        first = cells[0].lower()
        if "关键词桶" in first or "维度" in first:
            header_joined = " ".join(cells[1:]).lower()
            if len(cells) >= 4 and ("core anchor" in header_joined or "核心锚点" in header_joined):
                is_v28_four_col = True
            continue
        if first.startswith(":---") or first.startswith("---"):
            continue
        if any(bucket in first for bucket in ("domain", "tech", "bonus", "领域", "技术", "亮点")):
            if is_v28_four_col and len(cells) >= 4:
                c_list = _split_kw_cell(cells[1], is_forbidden=False)
                n_list = _split_kw_cell(cells[2], is_forbidden=False)
                f_list = _split_kw_cell(cells[3], is_forbidden=True)
                core_anchors.extend(c_list)
                natural_echo.extend(n_list)
                safe_kws.extend(c_list + n_list)
                forbidden_kws.extend(f_list)
            else:
                safe_kws.extend(_split_kw_cell(cells[1], is_forbidden=False))
                forbidden_kws.extend(_split_kw_cell(cells[2], is_forbidden=True))

    return {
        "core_anchors": list(dict.fromkeys(core_anchors)),
        "natural_echo": list(dict.fromkeys(natural_echo)),
        "safe_keywords": list(dict.fromkeys(safe_kws)),
        "forbidden_keywords": list(dict.fromkeys(forbidden_kws)),
    }


def parse_match_analysis_keywords(md_text: str) -> tuple[list[str], list[str]]:
    """Extract Safe-to-Echo and Forbidden keyword lists from Section 2 table of match_analysis.md."""
    buckets = parse_match_analysis_keyword_buckets(md_text)
    return buckets["safe_keywords"], buckets["forbidden_keywords"]


def extract_drilldown_paths_from_match_analysis(md_text: str, career_base_dir: Path) -> list[Path]:
    """Find referenced deep_cases/*.md or _extracted/... files in Section 3 of match_analysis.md."""
    found: list[Path] = []
    for rel in re.findall(r"(deep_cases/[A-Za-z0-9_\-.\u4e00-\u9fff]+\.md)", md_text):
        cand = career_base_dir / rel
        if cand.is_file() and cand not in found:
            found.append(cand)
    for rel in re.findall(r"(_extracted/[^\s`'\")]+?\.md)", md_text):
        cand = career_base_dir / rel
        if cand.is_file() and cand not in found:
            found.append(cand)
    return found


def build_reference_text(
    facts_path: Path,
    guardrails_path: Path,
    drilldown_files: list[Path] | None = None,
    match_analysis_text: str = "",
    *,
    strict_drilldown_only: bool = False,
) -> str:
    """Build combined verified reference text from L1 facts, guardrails, and L2/L3 sources."""
    chunks: list[str] = []
    career_base = facts_path.parent

    for p in (facts_path, guardrails_path):
        if p.is_file():
            chunks.append(p.read_text(encoding="utf-8"))

    seen_paths: set[Path] = set()
    extra_paths: list[Path] = list(drilldown_files or [])
    if match_analysis_text:
        extra_paths.extend(extract_drilldown_paths_from_match_analysis(match_analysis_text, career_base))

    if not strict_drilldown_only:
        deep_dir = career_base / "deep_cases"
        if deep_dir.is_dir():
            for md_file in sorted(deep_dir.glob("*.md")):
                if md_file.name != "_template.md":
                    extra_paths.append(md_file)

    for p in extra_paths:
        resolved = p.resolve()
        if resolved in seen_paths or not p.is_file():
            continue
        seen_paths.add(resolved)
        lines = [
            ln
            for ln in p.read_text(encoding="utf-8").splitlines()
            if "needs_proof" not in ln
        ]
        chunks.append("\n".join(lines))

    return _strip_thousands("\n".join(chunks))


def _iter_experience_texts(data: dict[str, Any]) -> list[tuple[str, int, str, str]]:
    """Yield (kind, idx, field_location, text) for all work and project summaries/bullets."""
    items: list[tuple[str, int, str, str]] = []
    for section_key in ("work_experiences", "project_experiences"):
        entries = data.get(section_key) or []
        for idx, entry in enumerate(entries):
            if not isinstance(entry, dict):
                continue
            summary = str(entry.get("summary") or "").strip()
            if summary:
                items.append((section_key, idx, f"{section_key}[{idx}].summary", summary))
            bullets = entry.get("bullets") or []
            for b_idx, bullet in enumerate(bullets):
                b_str = str(bullet or "").strip()
                items.append((section_key, idx, f"{section_key}[{idx}].bullets[{b_idx}]", b_str))
    return items


def audit_numeric_claims(data: dict[str, Any], reference_text: str) -> tuple[list[dict[str, Any]], int]:
    """Verify every numeric token in resume prose exists as a full token in reference_text."""
    norm_ref = _strip_thousands(reference_text)
    hard_fails: list[dict[str, Any]] = []
    checked_count = 0

    for _sec, _idx, loc, text in _iter_experience_texts(data):
        masked = _mask_idiom_numbers(_strip_thousands(text))
        tokens = re.findall(r"\d+(?:\.\d+)?", masked)
        for token in tokens:
            checked_count += 1
            pattern = rf"(?<![0-9.]){re.escape(token)}(?![0-9.])"
            if not re.search(pattern, norm_ref):
                hard_fails.append(
                    {
                        "code": "UNVERIFIED_NUMBER",
                        "location": loc,
                        "token": token,
                        "message": f"数字 '{token}' 未在事实总库及回源原文中按完整数字边界核验到",
                        "snippet": text[:80],
                    }
                )
    return hard_fails, checked_count


def audit_keywords(
    data: dict[str, Any],
    safe_keywords: list[str],
    forbidden_keywords: list[str],
    core_anchors: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Check Core Anchor 100% / V2.5 Safe-to-Echo 80%, Forbidden zero-leak, and per-bullet density."""
    hard_fails: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    all_entries = _iter_experience_texts(data)
    full_text = "\n".join(text for _sec, _idx, _loc, text in all_entries)

    leaked: list[dict[str, str]] = []
    for fw in forbidden_keywords:
        for _sec, _idx, loc, text in all_entries:
            if keyword_in_text(fw, text):
                leaked.append({"keyword": fw, "location": loc})
                hard_fails.append(
                    {
                        "code": "FORBIDDEN_LEAK",
                        "location": loc,
                        "keyword": fw,
                        "message": f"检测到 Forbidden 禁写词泄露: '{fw}'",
                    }
                )

    effective_core = list(dict.fromkeys(core_anchors or []))
    core_hits: list[str] = []
    core_missed: list[str] = []
    for kw in effective_core:
        if keyword_in_text(kw, full_text):
            core_hits.append(kw)
        else:
            core_missed.append(kw)

    if effective_core and core_missed:
        hard_fails.append(
            {
                "code": "CORE_ANCHOR_MISSED",
                "location": "global",
                "missed_keywords": core_missed,
                "message": f"核心锚点 Core Anchor 缺失 {len(core_missed)} 项（须 100% 命中）: {core_missed}",
            }
        )

    effective_safe = list(dict.fromkeys(list(safe_keywords) + effective_core))
    hit_kws: list[str] = []
    missed_kws: list[str] = []
    for kw in effective_safe:
        if keyword_in_text(kw, full_text):
            hit_kws.append(kw)
        else:
            missed_kws.append(kw)

    total_safe = len(effective_safe)
    hit_rate = (len(hit_kws) / total_safe) if total_safe > 0 else 1.0
    if not effective_core and total_safe > 0 and hit_rate < 0.80:
        hard_fails.append(
            {
                "code": "LOW_KEYWORD_HIT_RATE",
                "location": "global",
                "hit_rate": round(hit_rate, 3),
                "missed_keywords": missed_kws,
                "message": f"Safe-to-Echo 关键词命中率 {len(hit_kws)}/{total_safe} ({hit_rate:.1%}) 低于 80% 红线",
            }
        )

    for sec, _idx, loc, text in all_entries:
        if ".bullets[" not in loc:
            continue
        matched_in_bullet = [kw for kw in effective_safe if keyword_in_text(kw, text)]
        if len(matched_in_bullet) > 4:
            warnings.append(
                {
                    "code": "HIGH_KEYWORD_DENSITY",
                    "location": loc,
                    "count": len(matched_in_bullet),
                    "keywords": matched_in_bullet,
                    "message": f"单条命中 {len(matched_in_bullet)} 个关键词，建议控制在 4 个以内避免堆砌感",
                }
            )

    metrics = {
        "safe_keyword_hits": len(hit_kws),
        "safe_keyword_total": total_safe,
        "safe_keyword_hit_rate": round(hit_rate, 3),
        "missed_safe_keywords": missed_kws,
        "core_anchor_hits": len(core_hits),
        "core_anchor_total": len(effective_core),
        "missed_core_anchors": core_missed,
        "forbidden_leak_count": len(leaked),
    }
    return hard_fails, warnings, metrics


def _detect_multi_topic_packing(body: str) -> str | None:
    """Detect whether a single bullet packs 3+ unrelated deliverables/clauses together."""
    if not body:
        return None
    if body.count("；") >= 2:
        return "单条含≥3个分号分句"

    body_no_parens = re.sub(r"[（(][^）)]*[）)]", "", body)
    clauses = [c.strip() for c in re.split(r"[，；。]", body_no_parens) if c.strip()]
    verb_clauses = sum(1 for c in clauses if DELIVERY_VERB_RE.search(c))
    if verb_clauses >= 3:
        return f"单条含{verb_clauses}个独立交付动词分句"

    for clause in re.split(r"[，；。]", body):
        c_clean = clause.strip()
        if len(c_clean) < 28:
            continue
        parts = [p.strip() for p in re.split(r"[、与及]", c_clean) if p.strip()]
        if len(parts) >= 3:
            non_pure_metric_tagged = [
                p
                for p in parts
                if not re.match(r"^(?:约|累计|共|新增|含|约有)?\s*\d", p)
                and re.search(r"(\d|[（(][^）)]+[）)])", p)
            ]
            if len(non_pure_metric_tagged) >= 2:
                return "单个并列短语打包≥3个带独立数据/说明的项目"
    return None


def _detect_dual_topic_packing(raw_prefix: str, body: str) -> str | None:
    """Detect dual-topic packing via semicolon-joined dual deliverables or 'A与B' prefix + semicolon."""
    if not body or "；" not in body:
        return None
    body_no_parens = re.sub(r"[（(][^）)]*[）)]", "", body)
    semi_parts = [p.strip() for p in body_no_parens.split("；") if p.strip()]
    verb_parts = sum(1 for p in semi_parts if DELIVERY_VERB_RE.search(p))
    if verb_parts >= 2:
        return "单条以分号拼接两项独立交付动作"
    if raw_prefix and re.search(r"^.{4,}[与及].{4,}$", raw_prefix):
        return "冒号前缀以“与/及”连接两项主题且正文含分号并列"
    return None


def _detect_bilingual_bracket_stuffing(clean_text: str, body_part: str) -> str | None:
    """Detect redundant glossary-style bilingual bracket annotations like '大模型（LLM）' or >=2 acronym glosses."""
    for rx, _label in _GLOSSARY_BRACKET_PATTERNS:
        m = rx.search(clean_text)
        if m:
            return m.group(0).strip()
    glosses = [m.group(0).strip() for m in _ASCII_GLOSS_BRACKET_RE.finditer(body_part)]
    if len(glosses) >= 2:
        return " / ".join(glosses[:3])
    return None


def _detect_clause_tech_stacking(body: str) -> str | None:
    """Detect >=3 distinct AI/tech concepts crammed into one short clause via hollow conjunction chains."""
    if not body:
        return None
    body_no_parens = re.sub(r"[（(][^）)]*[）)]", "", body)
    for raw_clause in re.split(r"[，,；;。]", body_no_parens):
        clause = raw_clause.strip()
        if not clause or len(clause) > 38:
            continue
        hit_fams = [fid for fid, rx in _PROSE_TECH_FAMILY_PATTERNS if rx.search(clause)]
        if len(hit_fams) >= 3:
            conjs = re.findall(r"(?:与|及|和|以及|、|/)", clause)
            has_hollow_wrapper = bool(
                re.search(r"(?:主导|负责|推进|完成|围绕)[^，。；]{0,30}(?:编排|调优|落地|建设|应用|开发|设计)", clause)
            )
            if conjs and (len(conjs) >= 2 or has_hollow_wrapper):
                return f"单短句堆叠{len(hit_fams)}类技术术语('{clause[:28]}')"
    return None


def _detect_feature_list_overload(body: str) -> str | None:
    """Detect laundry-list enumeration of >=6 feature nouns chained inside a single clause."""
    if not body:
        return None
    stripped = re.sub(r"[（(][^）)]*[）)]", "", body)
    stripped = re.sub(r"[“「『][^”」』]{1,18}[”」』]", "某模块", stripped)
    for raw_clause in re.split(r"[，,；;。]", stripped):
        clause = raw_clause.strip()
        if len(clause) < 18:
            continue
        dunhao_cnt = clause.count("、")
        conj_cnt = len(re.findall(r"(?:以及|与|及)", clause))
        if dunhao_cnt >= 3 and (dunhao_cnt + conj_cnt) >= 5:
            items = [p.strip() for p in re.split(r"(?:、|以及|与|及)", clause) if len(p.strip()) >= 2]
            if len(items) >= 6:
                return f"单分句连续罗列{len(items)}项功能名词('{clause[:26]}…')"
    return None


def audit_narrative_and_sanitation(
    data: dict[str, Any],
    core_index: int = 0,
    *,
    strict_prose: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Scan forbidden closing buzzwords, dirty markers/chars, abstract prefixes, packing, jargon, stuffing, and L1 weak verbs."""
    hard_fails: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    buzzword_count = 0
    abstract_prefix_count = 0
    multi_topic_packing_count = 0
    dual_topic_packing_count = 0
    obscure_jargon_count = 0
    bilingual_bracket_count = 0
    clause_tech_stacking_count = 0
    feature_list_overload_count = 0

    for sec, idx, loc, text in _iter_experience_texts(data):
        if text.count("**") % 2 != 0:
            hard_fails.append(
                {
                    "code": "DIRTY_FORMAT_OR_CHAR",
                    "location": loc,
                    "message": "存在未闭合的 Markdown 加粗符号 '**'",
                }
            )
        if DIRTY_CHAR_RE.search(text):
            hard_fails.append(
                {
                    "code": "DIRTY_FORMAT_OR_CHAR",
                    "location": loc,
                    "message": "存在零宽字符或不可见控制字符",
                }
            )
        marker_match = DIRTY_MARKER_RE.search(text)
        if marker_match:
            hard_fails.append(
                {
                    "code": "DIRTY_FORMAT_OR_CHAR",
                    "location": loc,
                    "token": marker_match.group(0),
                    "message": f"存在模板残留或系统脏标记: '{marker_match.group(0)}'",
                }
            )

        clean = _strip_bold_markers(text)
        for bw in STATIC_BUZZWORDS:
            if bw in clean:
                buzzword_count += 1
                hard_fails.append(
                    {
                        "code": "FORBIDDEN_BUZZWORD",
                        "location": loc,
                        "token": bw,
                        "message": f"命中禁用虚词黑名单: '{bw}'",
                    }
                )
        for m in re.finditer(r"全面提升效率", clean):
            ctx = clean[max(0, m.start() - 8) : min(len(clean), m.end() + 10)]
            if not re.search(r"(\d+\s*倍|\d+%)", ctx):
                buzzword_count += 1
                hard_fails.append(
                    {
                        "code": "FORBIDDEN_BUZZWORD",
                        "location": loc,
                        "token": "全面提升效率",
                        "message": "命中无具体倍数/百分比支撑的禁用虚词: '全面提升效率'",
                    }
                )

        if ".bullets[" in loc:
            raw_prefix = ""
            colon_match = re.match(r"^\s*([^：:]+)[：:]\s*(.*)$", clean)
            if colon_match:
                raw_prefix = re.sub(r"^\s*(?:[一二三四五六七八九十\d]+[、.)）]\s*)", "", colon_match.group(1)).strip()
                body_part = colon_match.group(2).strip()
                if raw_prefix and ABSTRACT_PREFIX_RE.search(raw_prefix):
                    abstract_prefix_count += 1
                    warnings.append(
                        {
                            "code": "ABSTRACT_PREFIX_DETECTED",
                            "location": loc,
                            "token": raw_prefix,
                            "message": f"前缀 '{raw_prefix}' 过于抽象概念化，建议改写为具体产品/专项动作名词",
                        }
                    )
            else:
                body_part = clean

            packing_reason = _detect_multi_topic_packing(body_part)
            if packing_reason:
                multi_topic_packing_count += 1
                warnings.append(
                    {
                        "code": "MULTI_TOPIC_PACKING",
                        "location": loc,
                        "token": packing_reason,
                        "message": f"疑似多事打包（{packing_reason}），建议拆分为“一 Bullet 一事”提升 5 秒可读性",
                    }
                )
            else:
                dual_reason = _detect_dual_topic_packing(raw_prefix, body_part)
                if dual_reason:
                    dual_topic_packing_count += 1
                    warnings.append(
                        {
                            "code": "DUAL_TOPIC_PACKING",
                            "location": loc,
                            "token": dual_reason,
                            "message": f"疑似两件独立工作硬拼（{dual_reason}），建议拆分为两条单事 Bullet",
                        }
                    )

            for rx, label, hint in OBSCURE_JARGON_PATTERNS:
                if rx.search(clean):
                    obscure_jargon_count += 1
                    warnings.append(
                        {
                            "code": "OBSCURE_JARGON_WARNING",
                            "location": loc,
                            "token": label,
                            "message": f"出现生造/晦涩表达 '{label}'，{hint}",
                        }
                    )

            bracket_tok = _detect_bilingual_bracket_stuffing(clean, body_part)
            if bracket_tok:
                bilingual_bracket_count += 1
                warnings.append(
                    {
                        "code": "BILINGUAL_BRACKET_STUFFING",
                        "location": loc,
                        "token": bracket_tok,
                        "message": f"出现词典式双语括号注音 '{bracket_tok}'，请改为单语种自然裸写并通过跨区分散覆盖关键词",
                    }
                )

            stack_reason = _detect_clause_tech_stacking(body_part)
            if stack_reason:
                clause_tech_stacking_count += 1
                warnings.append(
                    {
                        "code": "CLAUSE_TECH_STACKING",
                        "location": loc,
                        "token": stack_reason,
                        "message": f"疑似为凑匹配度在单分句内空心堆砌技术词（{stack_reason}），请将技术词下沉绑定到具体业务机制",
                    }
                )

            overload_reason = _detect_feature_list_overload(body_part)
            if overload_reason:
                feature_list_overload_count += 1
                warnings.append(
                    {
                        "code": "FEATURE_LIST_OVERLOAD",
                        "location": loc,
                        "token": overload_reason,
                        "message": f"功能罗列过多呈报菜名感（{overload_reason}），建议精简至 3–4 项代表模块并补充具体产品/工程设计细节",
                    }
                )

        if sec == "work_experiences" and idx == core_index and ".bullets[" in loc:
            b_num = int(loc.rsplit("[", 1)[1].rstrip("]"))
            if b_num < 3:
                body = re.sub(r"^[^：:]+[：:]\s*", "", clean)
                vm = WEAK_OPENING_VERB_RE.match(body)
                if vm:
                    warnings.append(
                        {
                            "code": "WEAK_OPENING_VERB",
                            "location": loc,
                            "token": vm.group(1),
                            "message": f"核心 L1 条目动作以弱动词 '{vm.group(1)}' 开头，建议升维为 PM 主导/推进/设计动词",
                        }
                    )

    if strict_prose and warnings:
        remaining_warnings: list[dict[str, Any]] = []
        for item in warnings:
            if item.get("code") in _STRICT_PROSE_CODES:
                hard_fails.append(item)
            else:
                remaining_warnings.append(item)
        warnings = remaining_warnings

    return hard_fails, warnings, {
        "buzzword_violation_count": buzzword_count,
        "abstract_prefix_count": abstract_prefix_count,
        "multi_topic_packing_count": multi_topic_packing_count,
        "dual_topic_packing_count": dual_topic_packing_count,
        "obscure_jargon_count": obscure_jargon_count,
        "bilingual_bracket_count": bilingual_bracket_count,
        "clause_tech_stacking_count": clause_tech_stacking_count,
        "feature_list_overload_count": feature_list_overload_count,
    }


def audit_lengths(
    data: dict[str, Any],
    core_index: int = 0,
    max_total_chars: int = 2100,
    max_l2_chars: int = 130,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Audit graded STAR bullet character budgets and overall resume word budget."""
    hard_fails: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    total_chars = 0
    core_l1_lengths: list[int] = []

    work_exps = data.get("work_experiences") or []
    for idx, entry in enumerate(work_exps):
        if not isinstance(entry, dict):
            continue
        summary = _strip_bold_markers(str(entry.get("summary") or ""))
        total_chars += len(summary)
        bullets = entry.get("bullets") or []

        if summary and len(summary) > 75:
            warnings.append(
                {
                    "code": "WORK_SUMMARY_LENGTH",
                    "location": f"work_experiences[{idx}].summary",
                    "length": len(summary),
                    "message": f"工作经历一句话概述建议控制在 25–65 字（上限 75 字，当前 {len(summary)} 字）",
                }
            )

        if idx == core_index:
            if len(bullets) < 4 or len(bullets) > 8:
                warnings.append(
                    {
                        "code": "CORE_BULLET_COUNT",
                        "location": f"work_experiences[{idx}]",
                        "count": len(bullets),
                        "message": f"核心段建议保留 4–7 条一卡一事 Bullet（允许 4–8 条，当前 {len(bullets)} 条）",
                    }
                )
        elif idx >= 2:
            if len(bullets) > 1:
                warnings.append(
                    {
                        "code": "EARLY_BULLET_COUNT",
                        "location": f"work_experiences[{idx}]",
                        "count": len(bullets),
                        "message": f"早期段建议压缩为 1 条 Google XYZ（当前 {len(bullets)} 条）",
                    }
                )

        for b_idx, bullet in enumerate(bullets):
            blen = len(_strip_bold_markers(str(bullet or "")))
            total_chars += blen
            loc = f"work_experiences[{idx}].bullets[{b_idx}]"

            if idx == core_index and b_idx < 3:
                core_l1_lengths.append(blen)
                if blen < 45 or blen > 150:
                    warnings.append(
                        {
                            "code": "L1_LENGTH_OUT_OF_WINDOW",
                            "location": loc,
                            "length": blen,
                            "message": f"L1 单事条建议 50–125 字（硬窗 45–150 字，当前 {blen} 字）",
                        }
                    )
            elif idx in (core_index, 1):
                if blen > max_l2_chars:
                    warnings.append(
                        {
                            "code": "L2_LENGTH_OVER_BUDGET",
                            "location": loc,
                            "length": blen,
                            "message": f"L2 精炼条建议 45–{max_l2_chars} 字（当前 {blen} 字，偏长）",
                        }
                    )
            elif idx >= 2 and blen > 70:
                warnings.append(
                    {
                        "code": "L3_LENGTH_OVER_BUDGET",
                        "location": loc,
                        "length": blen,
                        "message": f"早期 L3 条建议 ≤60 字（当前 {blen} 字）",
                    }
                )

    for p_idx, proj in enumerate(data.get("project_experiences") or []):
        if not isinstance(proj, dict):
            continue
        total_chars += len(_strip_bold_markers(str(proj.get("summary") or "")))
        for b_idx, bullet in enumerate(proj.get("bullets") or []):
            blen = len(_strip_bold_markers(str(bullet or "")))
            total_chars += blen
            if blen > 150:
                warnings.append(
                    {
                        "code": "PROJECT_LENGTH_OVER_BUDGET",
                        "location": f"project_experiences[{p_idx}].bullets[{b_idx}]",
                        "length": blen,
                        "message": f"项目条目过长（上限 150 字，当前 {blen} 字）",
                    }
                )

    if total_chars > max_total_chars:
        warnings.append(
            {
                "code": "OVER_CHAR_BUDGET",
                "location": "global",
                "total_chars": total_chars,
                "max_total_chars": max_total_chars,
                "message": f"经历总字数 {total_chars} 超出预算上限 {max_total_chars}，存在超页风险",
            }
        )

    return hard_fails, warnings, {"total_chars": total_chars, "core_l1_lengths": core_l1_lengths}


def _parse_greeting_sections(text: str) -> tuple[dict[str, str], str]:
    styles: dict[str, str] = {}
    tags_block_lines: list[str] = []
    current_key: str | None = None

    for line in text.splitlines():
        s = line.strip()
        if s.startswith("【风格 A"):
            current_key = "style_a"
            continue
        if s.startswith("【风格 B"):
            current_key = "style_b"
            continue
        if s.startswith("【风格 C"):
            current_key = "style_c"
            continue
        if s.startswith("【BOSS") or "微简历" in s and s.startswith("【"):
            current_key = "tags"
            continue
        if s.startswith("【") and s.endswith("】"):
            current_key = "other"
            continue

        if current_key in ("style_a", "style_b", "style_c") and s:
            styles[current_key] = (styles.get(current_key, "") + " " + s).strip()
        elif current_key == "tags" and s:
            tags_block_lines.append(s)

    return styles, "\n".join(tags_block_lines)


def audit_greeting(
    greeting_text: str,
    forbidden_keywords: list[str],
    *,
    is_headhunter: bool = False,
    strict_prose: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Audit boss_greeting.txt for first-18-char hook, closing CTA, anti-patterns, headhunter mode, and tag leaks."""
    hard_fails: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    styles, tags_block = _parse_greeting_sections(greeting_text)
    if not styles:
        hard_fails.append(
            {
                "code": "GREETING_SECTION_MISSING",
                "location": "boss_greeting.txt",
                "message": "未解析到【风格 A】或【风格 B】招呼语区块",
            }
        )
        return hard_fails, warnings, {"greeting_passed": False}

    for key, content in styles.items():
        compact = re.sub(r"\s+", "", content)
        first18 = compact[:18]
        wm = GREETING_WEAK_OPENING_RE.search(first18)
        if wm:
            hard_fails.append(
                {
                    "code": "GREETING_WEAK_OPENING_18",
                    "location": key,
                    "first18": first18,
                    "message": f"{key} 前 18 字包含寒暄/弱开头 '{wm.group(1)}'（当前前18字: '{first18}'）",
                }
            )

        char_len = len(compact)
        if char_len < 60 or char_len > 220:
            hard_fails.append(
                {
                    "code": "GREETING_LENGTH_OUT_OF_RANGE",
                    "location": key,
                    "length": char_len,
                    "message": f"{key} 长度 {char_len} 字超出硬限 [60, 220]",
                }
            )
        elif char_len < 85 or char_len > 180:
            warnings.append(
                {
                    "code": "GREETING_LENGTH_SUBOPTIMAL",
                    "location": key,
                    "length": char_len,
                    "message": f"{key} 建议控制在 90–160 字（当前 {char_len} 字）",
                }
            )

        am = GREETING_ANTI_PATTERN_RE.search(content)
        if am:
            hard_fails.append(
                {
                    "code": "GREETING_ANTI_PATTERN",
                    "location": key,
                    "token": am.group(1),
                    "message": f"{key} 命中招呼语反模式/AI 模板腔/敏感薪资词: '{am.group(1)}'",
                }
            )

        if is_headhunter and key == "style_a":
            if "硬指标清单" not in compact[:20]:
                hard_fails.append(
                    {
                        "code": "HEADHUNTER_FORMAT_MISSING",
                        "location": "style_a",
                        "message": "猎头岗位要求风格 A 前 20 字以 '硬指标清单：' 开篇",
                    }
                )

        if not GREETING_CLOSING_CTA_RE.search(compact):
            issue = {
                "code": "GREETING_CLOSING_CTA_MISSING",
                "location": key,
                "tail": compact[-20:],
                "message": f"{key} 结尾须以“可以聊聊吗？”、“可以沟通一下吗？”等轻量邀约问句收尾（当前结尾: '{compact[-20:]}'）",
            }
            if strict_prose:
                hard_fails.append(issue)
            else:
                warnings.append(issue)

    for line in tags_block.splitlines():
        if any(skip in line for skip in ("注意避开", "避开未实操", "不写入", "严禁写入")):
            continue
        for fw in forbidden_keywords:
            if keyword_in_text(fw, line):
                hard_fails.append(
                    {
                        "code": "GREETING_FORBIDDEN_LEAK",
                        "location": "tags_sync",
                        "keyword": fw,
                        "message": f"在线微简历推荐词包中误出现了 Forbidden 词: '{fw}'",
                    }
                )

    return hard_fails, warnings, {"greeting_passed": len(hard_fails) == 0}


def parse_redacted_names_from_guardrails(guardrails_text: str) -> list[str]:
    """Extract backtick-delimited client/partner redaction blacklist entries from guardrails.md."""
    names: list[str] = []
    for line in guardrails_text.splitlines():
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


def parse_required_employers_from_guardrails(guardrails_text: str) -> list[str]:
    """Extract backtick-delimited mandatory full-timeline employer names from guardrails.md."""
    employers: list[str] = []
    for line in guardrails_text.splitlines():
        stripped = line.strip()
        if not any(tag in stripped for tag in ("必留完整履历雇主", "必留雇主名单", "硬性必留公司")):
            continue
        cleaned_line = re.sub(r"（[^）]*）\s*。?\s*$", "", stripped)
        for token in re.findall(r"`([^`]+)`", cleaned_line):
            clean = token.strip()
            if clean and clean not in employers:
                employers.append(clean)
    return employers


def _normalize_employer_name(name: str) -> str:
    return re.sub(r"\s+", "", str(name or "").replace("（", "(").replace("）", ")")).lower()


def audit_required_employers(
    data: dict[str, Any],
    required_employers: list[str],
    min_recent_bullets: int = 4,
    recent_employer_count: int = 2,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Enforce mandatory employers and non-empty bullet floor (>= min_recent_bullets for recent employers)."""
    hard_fails: list[dict[str, Any]] = []
    clean_reqs = [e.strip() for e in required_employers if str(e).strip()]
    if not clean_reqs:
        return hard_fails, {
            "required_employer_total": 0,
            "missing_required_employers": [],
            "empty_employer_bullets_count": 0,
            "recent_employer_under_min_count": 0,
        }

    present_by_norm: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for idx, exp in enumerate(data.get("work_experiences") or []):
        if not isinstance(exp, dict):
            continue
        norm_comp = _normalize_employer_name(str(exp.get("company") or ""))
        if norm_comp:
            present_by_norm.setdefault(norm_comp, []).append((idx, exp))

    missing: list[str] = []
    empty_cnt = 0
    under_min_cnt = 0
    for req_idx, req in enumerate(clean_reqs):
        norm_req = _normalize_employer_name(req)
        matches = present_by_norm.get(norm_req) or []
        if not matches:
            missing.append(req)
            hard_fails.append(
                {
                    "code": "MISSING_REQUIRED_EMPLOYER",
                    "location": "work_experiences",
                    "company": req,
                    "message": f"缺少必留履历雇主 '{req}'（须完整保留全部 {len(clean_reqs)} 家雇主且每家至少 1 条工作经历，避免时间线断裂）",
                }
            )
            continue
        non_empty_count = sum(
            1
            for _idx, exp in matches
            for b in (exp.get("bullets") or [])
            if str(b or "").strip()
        )
        if non_empty_count == 0:
            empty_cnt += 1
            first_idx = matches[0][0]
            hard_fails.append(
                {
                    "code": "EMPTY_EMPLOYER_BULLETS",
                    "location": f"work_experiences[{first_idx}]",
                    "company": req,
                    "message": f"必留履历雇主 '{req}' 至少须保留 1 条非空工作经历（当前为 0 条）",
                }
            )
        elif req_idx < recent_employer_count and min_recent_bullets > 1 and non_empty_count < min_recent_bullets:
            under_min_cnt += 1
            first_idx = matches[0][0]
            hard_fails.append(
                {
                    "code": "RECENT_EMPLOYER_TOO_FEW_BULLETS",
                    "location": f"work_experiences[{first_idx}]",
                    "company": req,
                    "count": non_empty_count,
                    "min_required": min_recent_bullets,
                    "message": f"最近两份核心工作经历条数不足硬保底：{req} 当前仅 {non_empty_count} 条，须不少于 {min_recent_bullets} 条非空工作经历",
                }
            )

    return hard_fails, {
        "required_employer_total": len(clean_reqs),
        "missing_required_employers": missing,
        "empty_employer_bullets_count": empty_cnt,
        "recent_employer_under_min_count": under_min_cnt,
    }


_HIGHLIGHT_STOPWORDS = frozenset(
    {
        "从0到1",
        "0到1",
        "产品经理",
        "AI产品",
        "个人项目",
        "工作经历",
        "产品负责人",
        "全链路",
        "全链路落地",
        "闭环",
        "产品",
        "系统",
        "应用",
        "平台",
        "落地",
        "AI",
        "PM",
        "SaaS",
        "Pro",
        "Coding",
        "Web",
        "APP",
    }
)


def _is_focus_placeholder(text: str) -> bool:
    s = text.strip()
    if not s:
        return True
    if re.fullmatch(r"(?:-+|—+|N/?A|无|暂无)", s, re.IGNORECASE):
        return True
    if re.fullmatch(r"【[^】]*】?", s):
        return True
    return False


def _parse_focus_priority_table(md_text: str) -> dict[str, tuple[str, str, int]]:
    """Parse centralized global priority table mapping card IDs (e.g. 'A-1') to (bucket, rank, order)."""
    prio_map: dict[str, tuple[str, str, int]] = {}
    order_idx = 0
    for raw_line in md_text.splitlines():
        stripped = raw_line.strip()
        if not (stripped.startswith("|") and stripped.endswith("|")):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if len(cells) < 2:
            continue
        if all(re.fullmatch(r":?-+:?", c) for c in cells if c):
            continue
        m_prio = re.match(r"^`?(P[012])(?:-(\d+))?`?$", cells[0], re.IGNORECASE)
        if not m_prio:
            continue
        bucket = m_prio.group(1).upper()
        rank = cells[0].strip("`").upper()
        rest_cells = " ".join(cells[1:])
        m_cid = re.search(r"\[([A-Za-z]\d*-\d+[A-Za-z]?)\]", rest_cells)
        if not m_cid:
            m_cid = re.fullmatch(r"`?([A-Za-z]\d*-\d+[A-Za-z]?)`?", cells[1].strip())
        if not m_cid:
            continue
        cid = m_cid.group(1).upper()
        if cid not in prio_map:
            prio_map[cid] = (bucket, rank, order_idx)
            order_idx += 1
    return prio_map


_KNOWN_FOCUS_FIELDS = frozenset(
    {
        "来源归属",
        "适用方向",
        "适用岗位方向",
        "可复用锚点词",
        "标准底稿",
        "对应内容概述",
        "最想讲透的具体亮点与大白话说明",
        "微调说明",
        "事实源锚点",
    }
)


def parse_focus_highlights(md_text: str) -> dict[str, list[dict[str, Any]]]:
    """Parse highlight cards (supports both V2.9.1 A-F + centralized priority table and legacy [P0-x])."""
    prio_map = _parse_focus_priority_table(md_text)
    result: dict[str, list[dict[str, Any]]] = {"P0": [], "P1": [], "P2": [], "UNRANKED": []}
    cards: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    active_field: str | None = None

    def _clean_subline(raw_line: str) -> str:
        s = raw_line.strip()
        s = re.sub(r"^[-*+]\s+", "", s).strip()
        return s

    for raw_line in md_text.splitlines():
        stripped = raw_line.strip()
        if stripped == "---" or re.match(r"^#{1,2}(?!#)\s+", stripped):
            current = None
            active_field = None
            continue

        hdr = re.match(r"^###\s+`?\[([A-Za-z]\d*-\d+[A-Za-z]?|P[012]-\d+)\]`?\s*(.+?)\s*$", stripped)
        if hdr:
            hid = hdr.group(1).strip()
            title = hdr.group(2).strip()
            raw_tokens = [t.strip() for t in re.split(r"[：:、/+&（）()「」《》\s，,]+", title) if t.strip()]
            title_tokens = [
                t
                for t in raw_tokens
                if not t.isdigit()
                and t not in _HIGHLIGHT_STOPWORDS
                and (len(t) >= 3 or re.fullmatch(r"[A-Za-z][A-Za-z0-9_+.-]{2,}", t))
            ]
            current = {
                "id": hid,
                "priority": "",
                "priority_rank": "",
                "title": title,
                "source": "",
                "target_directions": [],
                "anchors": [],
                "title_tokens": list(dict.fromkeys(title_tokens)),
                "_canonical_draft_lines": [],
                "_overview_lines": [],
                "_tuning_notes_lines": [],
            }
            cards.append(current)
            active_field = None
            continue

        if current is None or not stripped:
            continue

        is_indented = bool(raw_line[:1].isspace())
        top_field: tuple[str, str] | None = None
        if not is_indented:
            cand = re.match(r"^[-*]\s+\*\*([^*]+?)\*\*\s*(.*)$", stripped)
            if cand:
                raw_key = cand.group(1).strip().rstrip("：:")
                cand_key = re.sub(
                    r"(?:\s*(?:[（(][^）)]*[）)]|【[^】]*】|\[[^\]]*\]))+$",
                    "",
                    raw_key,
                ).strip()
                if cand_key in _KNOWN_FOCUS_FIELDS:
                    top_field = (cand_key, cand.group(2).lstrip("：:").strip())

        if top_field is not None:
            field_key, val = top_field
            active_field = None

            if field_key == "来源归属":
                current["source"] = "" if _is_focus_placeholder(val) else val
            elif field_key in ("适用方向", "适用岗位方向"):
                dirs: list[str] = []
                for part in re.split(r"[、,，/]", val):
                    cleaned = part.strip().rstrip("。")
                    if cleaned and not _is_focus_placeholder(cleaned):
                        dirs.append(cleaned)
                current["target_directions"] = list(dict.fromkeys(dirs))
            elif field_key == "可复用锚点词":
                backtick_items = re.findall(r"`([^`]+)`", val)
                if backtick_items:
                    raw_items = backtick_items
                    tail_clean = re.sub(r"`[^`]+`", "", val)
                    for extra in re.split(r"[、,，;；]", tail_clean):
                        ex = extra.strip()
                        if ex and not _is_focus_placeholder(ex):
                            raw_items.append(ex)
                else:
                    raw_items = [x.strip() for x in re.split(r"[、,，;；]", val) if x.strip()]
                expanded: list[str] = []
                for item in raw_items:
                    cleaned = item.strip().rstrip("。")
                    if not cleaned or _is_focus_placeholder(cleaned):
                        continue
                    expanded.append(cleaned)
                    for sub in re.split(r"\s*/\s*", cleaned):
                        s = sub.strip()
                        if s and s not in expanded and (len(s) >= 2 or re.fullmatch(r"[A-Za-z0-9_+.-]+", s)):
                            expanded.append(s)
                current["anchors"] = list(dict.fromkeys(expanded))
            elif field_key == "标准底稿":
                active_field = "canonical_draft"
                if not _is_focus_placeholder(val):
                    current["_canonical_draft_lines"].append(val)
            elif field_key in ("对应内容概述", "最想讲透的具体亮点与大白话说明"):
                active_field = "overview"
                if not _is_focus_placeholder(val):
                    current["_overview_lines"].append(val)
            elif field_key == "微调说明":
                active_field = "tuning_notes"
                if not _is_focus_placeholder(val):
                    current["_tuning_notes_lines"].append(val)
            continue

        if active_field and (is_indented or re.match(r"^[-*+]\s+", stripped)):
            sub = _clean_subline(raw_line)
            if sub and not _is_focus_placeholder(sub):
                current[f"_{active_field}_lines"].append(sub)

    for idx, card in enumerate(cards):
        card["canonical_draft"] = "\n".join(card.pop("_canonical_draft_lines")).strip()
        card["overview"] = "\n".join(card.pop("_overview_lines")).strip()
        card["tuning_notes"] = "\n".join(card.pop("_tuning_notes_lines")).strip()

        hid_upper = card["id"].upper()
        legacy_m = re.match(r"^(P[012])-(\d+)$", hid_upper)
        if legacy_m:
            bucket = legacy_m.group(1)
            card["priority"] = bucket
            card["priority_rank"] = hid_upper
            card["_sort_key"] = (0, int(legacy_m.group(2)), idx)
            result[bucket].append(card)
        elif hid_upper in prio_map:
            bucket, rank, order_idx = prio_map[hid_upper]
            card["priority"] = bucket
            card["priority_rank"] = rank
            card["_sort_key"] = (1, order_idx, idx)
            result[bucket].append(card)
        else:
            card["priority"] = "UNRANKED"
            card["priority_rank"] = ""
            result["UNRANKED"].append(card)

    for bucket in ("P0", "P1", "P2"):
        result[bucket].sort(key=lambda c: c.pop("_sort_key", (2, 0, 0)))

    return result


def audit_focus_coverage(
    data: dict[str, Any],
    focus_items: dict[str, list[dict[str, Any]]],
    *,
    min_p0_hits: int = 2,
    strict_focus: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Verify whether the generated resume covers at least min_p0_hits P0 highlights unless overridden."""
    hard_fails: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    all_entries = _iter_experience_texts(data)
    full_text = "\n".join(text for _sec, _idx, _loc, text in all_entries)

    def _match_entry(entry: dict[str, Any]) -> list[str]:
        candidates = list(dict.fromkeys((entry.get("anchors") or []) + (entry.get("title_tokens") or [])))
        matched: list[str] = []
        for cand in candidates:
            if keyword_in_text(cand, full_text):
                matched.append(cand)
        return matched

    p0_items = focus_items.get("P0") or []
    p1_items = focus_items.get("P1") or []
    p0_hits: list[dict[str, Any]] = []
    p0_missed: list[dict[str, Any]] = []
    for item in p0_items:
        m_tokens = _match_entry(item)
        if m_tokens:
            p0_hits.append(
                {
                    "id": item["id"],
                    "priority_rank": item.get("priority_rank") or item["id"],
                    "title": item["title"],
                    "matched_tokens": m_tokens[:5],
                }
            )
        else:
            p0_missed.append(
                {
                    "id": item["id"],
                    "priority_rank": item.get("priority_rank") or item["id"],
                    "title": item["title"],
                }
            )

    p1_hits: list[dict[str, Any]] = []
    for item in p1_items:
        m_tokens = _match_entry(item)
        if m_tokens:
            p1_hits.append(
                {
                    "id": item["id"],
                    "priority_rank": item.get("priority_rank") or item["id"],
                    "title": item["title"],
                    "matched_tokens": m_tokens[:5],
                }
            )

    override_reason = str(data.get("highlight_override_reason") or "").strip()
    if len(p0_items) >= min_p0_hits and len(p0_hits) < min_p0_hits and not override_reason:
        issue = {
            "code": "P0_HIGHLIGHT_MISSED",
            "location": "global",
            "p0_hits": len(p0_hits),
            "min_p0_hits": min_p0_hits,
            "missed_ids": [x["id"] for x in p0_missed],
            "message": f"主要经历仅命中 {len(p0_hits)}/{len(p0_items)} 条 P0 重点项（要求至少 {min_p0_hits} 条），且未声明 highlight_override_reason",
        }
        if strict_focus:
            hard_fails.append(issue)
        else:
            warnings.append(issue)

    metrics = {
        "p0_total": len(p0_items),
        "p0_hits": p0_hits,
        "p0_missed": p0_missed,
        "p1_hits": p1_hits,
        "override_reason": override_reason,
    }
    return hard_fails, warnings, metrics


def _iter_all_resume_fields(data: dict[str, Any]) -> list[tuple[str, str]]:
    """Yield (location, text) across all work and project fields including company/name/role."""
    fields: list[tuple[str, str]] = []
    for sec in ("work_experiences", "project_experiences"):
        for idx, entry in enumerate(data.get(sec) or []):
            if not isinstance(entry, dict):
                continue
            for key in ("company", "name", "role", "summary"):
                val = str(entry.get(key) or "").strip()
                if val:
                    fields.append((f"{sec}[{idx}].{key}", val))
            for b_idx, b in enumerate(entry.get("bullets") or []):
                val = str(b or "").strip()
                if val:
                    fields.append((f"{sec}[{idx}].bullets[{b_idx}]", val))
    return fields


def audit_redacted_names(
    data: dict[str, Any],
    redacted_names: list[str],
    greeting_text: str = "",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Enforce zero leakage of redacted client/partner names in resume and greeting."""
    hard_fails: list[dict[str, Any]] = []
    clean_names = [n.strip() for n in redacted_names if str(n).strip()]
    if not clean_names:
        return hard_fails, {"redacted_name_leak_count": 0}

    fields = _iter_all_resume_fields(data)
    if greeting_text:
        for line_no, raw_line in enumerate(greeting_text.splitlines(), 1):
            s = raw_line.strip()
            if not s or any(skip in s for skip in ("注意避开", "避开未实操", "不写入", "严禁写入")):
                continue
            fields.append((f"boss_greeting.txt:L{line_no}", s))

    leak_count = 0
    for name in clean_names:
        for loc, text in fields:
            if keyword_in_text(name, text):
                leak_count += 1
                hard_fails.append(
                    {
                        "code": "REDACTED_NAME_LEAK",
                        "location": loc,
                        "keyword": name,
                        "message": f"检测到需脱敏客户/合作方名称泄露: '{name}'（请改为行业/规模通用表述）",
                    }
                )
    return hard_fails, {"redacted_name_leak_count": leak_count}


def _split_cli_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    return list(dict.fromkeys(x.strip() for x in re.split(r"[,，、;；]", raw) if x.strip()))


def run_audit(
    *,
    input_path: Path,
    facts_path: Path = DEFAULT_FACTS,
    guardrails_path: Path = DEFAULT_GUARDRAILS,
    drilldown_files: list[Path] | None = None,
    match_analysis_path: Path | None = None,
    gap_brief_path: Path | None = None,
    safe_keywords: list[str] | None = None,
    forbidden_keywords: list[str] | None = None,
    core_anchors: list[str] | None = None,
    redacted_names: list[str] | None = None,
    required_employers: list[str] | None = None,
    focus_highlights_path: Path | None = None,
    strict_focus: bool = False,
    strict_prose: bool = False,
    greeting_path: Path | None = None,
    is_headhunter: bool = False,
    core_company: str | None = None,
    max_total_chars: int = 2100,
    max_l2_chars: int = 130,
    min_recent_bullets: int = 4,
    strict_drilldown_only: bool = False,
) -> dict[str, Any]:
    """Run all deterministic audit engines and return structured report dict."""
    data = json.loads(input_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("tailored_experience.json 根节点必须为 JSON 对象")

    ma_text = ""
    parsed_core: list[str] = []
    parsed_safe: list[str] = []
    parsed_forbidden: list[str] = []
    if match_analysis_path and match_analysis_path.is_file():
        ma_text = match_analysis_path.read_text(encoding="utf-8")
        buckets = parse_match_analysis_keyword_buckets(ma_text)
        parsed_core = buckets["core_anchors"]
        parsed_safe = buckets["safe_keywords"]
        parsed_forbidden = buckets["forbidden_keywords"]
    elif gap_brief_path and gap_brief_path.is_file():
        gb = json.loads(gap_brief_path.read_text(encoding="utf-8"))
        if isinstance(gb, dict):
            parsed_core = [str(x).strip() for x in (gb.get("core_anchors_to_ensure") or []) if str(x).strip()]
            parsed_safe = list(parsed_core)
            parsed_forbidden = [str(x).strip() for x in (gb.get("forbidden_keywords") or []) if str(x).strip()]

    effective_core = core_anchors if core_anchors is not None else parsed_core
    effective_safe = safe_keywords if safe_keywords is not None else parsed_safe
    effective_forbidden = forbidden_keywords if forbidden_keywords is not None else parsed_forbidden

    guard_text = guardrails_path.read_text(encoding="utf-8") if (guardrails_path and guardrails_path.is_file()) else ""
    if redacted_names is not None:
        effective_redacted = list(redacted_names)
    elif guard_text:
        effective_redacted = parse_redacted_names_from_guardrails(guard_text)
    else:
        effective_redacted = []

    if required_employers is not None:
        effective_required_employers = list(required_employers)
    elif guard_text:
        effective_required_employers = parse_required_employers_from_guardrails(guard_text)
    else:
        effective_required_employers = []

    effective_focus_path = focus_highlights_path
    if effective_focus_path is None:
        sibling_focus = facts_path.parent / "focus_highlights.md"
        if sibling_focus.is_file():
            effective_focus_path = sibling_focus

    core_index = 0
    if core_company:
        for idx, exp in enumerate(data.get("work_experiences") or []):
            if isinstance(exp, dict) and core_company in str(exp.get("company") or ""):
                core_index = idx
                break

    ref_text = build_reference_text(
        facts_path,
        guardrails_path,
        drilldown_files=drilldown_files,
        match_analysis_text=ma_text,
        strict_drilldown_only=strict_drilldown_only,
    )

    hard_fails: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    num_fails, num_checked = audit_numeric_claims(data, ref_text)
    hard_fails.extend(num_fails)

    kw_fails, kw_warns, kw_metrics = audit_keywords(
        data, effective_safe, effective_forbidden, core_anchors=effective_core
    )
    hard_fails.extend(kw_fails)
    warnings.extend(kw_warns)

    nar_fails, nar_warns, nar_metrics = audit_narrative_and_sanitation(
        data, core_index=core_index, strict_prose=strict_prose
    )
    hard_fails.extend(nar_fails)
    warnings.extend(nar_warns)

    len_fails, len_warns, len_metrics = audit_lengths(
        data, core_index=core_index, max_total_chars=max_total_chars, max_l2_chars=max_l2_chars
    )
    hard_fails.extend(len_fails)
    warnings.extend(len_warns)

    focus_metrics: dict[str, Any] = {
        "p0_total": 0,
        "p0_hits": [],
        "p0_missed": [],
        "p1_hits": [],
        "override_reason": "",
    }
    if effective_focus_path and effective_focus_path.is_file():
        focus_items = parse_focus_highlights(effective_focus_path.read_text(encoding="utf-8"))
        f_fails, f_warns, focus_metrics = audit_focus_coverage(
            data, focus_items, strict_focus=strict_focus
        )
        hard_fails.extend(f_fails)
        warnings.extend(f_warns)

    g_text = ""
    greeting_metrics: dict[str, Any] = {"greeting_passed": None}
    if greeting_path:
        g_text = greeting_path.read_text(encoding="utf-8")
        g_fails, g_warns, greeting_metrics = audit_greeting(
            g_text,
            effective_forbidden,
            is_headhunter=is_headhunter,
            strict_prose=strict_prose,
        )
        hard_fails.extend(g_fails)
        warnings.extend(g_warns)

    redact_fails, redact_metrics = audit_redacted_names(data, effective_redacted, greeting_text=g_text)
    hard_fails.extend(redact_fails)

    emp_fails, emp_metrics = audit_required_employers(
        data,
        effective_required_employers,
        min_recent_bullets=min_recent_bullets,
    )
    hard_fails.extend(emp_fails)

    passed = len(hard_fails) == 0
    exit_code = 0 if passed else 2

    return {
        "passed": passed,
        "exit_code": exit_code,
        "hard_fails": hard_fails,
        "warnings": warnings,
        "metrics": {
            "total_chars": len_metrics["total_chars"],
            "core_l1_lengths": len_metrics["core_l1_lengths"],
            "safe_keyword_hits": kw_metrics["safe_keyword_hits"],
            "safe_keyword_total": kw_metrics["safe_keyword_total"],
            "safe_keyword_hit_rate": kw_metrics["safe_keyword_hit_rate"],
            "missed_safe_keywords": kw_metrics["missed_safe_keywords"],
            "core_anchor_hits": kw_metrics["core_anchor_hits"],
            "core_anchor_total": kw_metrics["core_anchor_total"],
            "missed_core_anchors": kw_metrics["missed_core_anchors"],
            "forbidden_leak_count": kw_metrics["forbidden_leak_count"],
            "redacted_name_leak_count": redact_metrics["redacted_name_leak_count"],
            "numeric_tokens_checked": num_checked,
            "unverified_number_count": len(num_fails),
            "buzzword_violation_count": nar_metrics["buzzword_violation_count"],
            "abstract_prefix_count": nar_metrics["abstract_prefix_count"],
            "multi_topic_packing_count": nar_metrics["multi_topic_packing_count"],
            "dual_topic_packing_count": nar_metrics["dual_topic_packing_count"],
            "obscure_jargon_count": nar_metrics["obscure_jargon_count"],
            "bilingual_bracket_count": nar_metrics["bilingual_bracket_count"],
            "clause_tech_stacking_count": nar_metrics["clause_tech_stacking_count"],
            "feature_list_overload_count": nar_metrics["feature_list_overload_count"],
            "focus_coverage": focus_metrics,
            "required_employer_total": emp_metrics["required_employer_total"],
            "missing_required_employers": emp_metrics["missing_required_employers"],
            "empty_employer_bullets_count": emp_metrics["empty_employer_bullets_count"],
            "recent_employer_under_min_count": emp_metrics["recent_employer_under_min_count"],
            "greeting_passed": greeting_metrics["greeting_passed"],
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="简历定制确定性前置硬门禁审计脚本（V3.2.1）。")
    parser.add_argument("--input", required=True, help="tailored_experience.json 路径")
    parser.add_argument("--facts", default=str(DEFAULT_FACTS), help="L1 事实总库 work_facts.md 路径")
    parser.add_argument("--guardrails", default=str(DEFAULT_GUARDRAILS), help="红线文件 guardrails.md 路径")
    parser.add_argument("--drilldown-files", nargs="*", default=[], help="本次按需回源的 L2/L3 原文文件路径")
    parser.add_argument("--match-analysis", default=None, help="match_analysis.md 路径")
    parser.add_argument("--gap-brief", default=None, help="Patch 模式 gap_brief.json 路径（无 match_analysis.md 时使用）")
    parser.add_argument("--core-anchors", default=None, help="覆盖 Core Anchor 核心锚点词表（逗号/顿号分隔）")
    parser.add_argument("--safe-keywords", default=None, help="覆盖 Safe-to-Echo 词表（逗号/顿号分隔）")
    parser.add_argument("--forbidden-keywords", default=None, help="覆盖 Forbidden 词表（逗号/顿号分隔）")
    parser.add_argument("--redacted-names", default=None, help="覆盖脱敏禁写客户/合作方名称表（逗号/顿号分隔）")
    parser.add_argument("--required-employers", default=None, help="覆盖必留完整履历雇主名单（逗号/顿号分隔）")
    parser.add_argument("--focus-highlights", default=None, help="个人划重点清单 focus_highlights.md 路径")
    parser.add_argument("--strict-focus", action="store_true", help="将 P0_HIGHLIGHT_MISSED 升级为阻断错误")
    parser.add_argument(
        "--strict-prose",
        action="store_true",
        help="严格语感门禁（将双语括号注音、单短句技术词堆砌、超长功能报菜名、生造晦涩词与双事拼盘升级为阻断错误 exit=2）",
    )
    parser.add_argument("--greeting", default=None, help="boss_greeting.txt 路径")
    parser.add_argument("--is-headhunter", action="store_true", help="按猎头岗位规则校验招呼语")
    parser.add_argument("--core-company", default=None, help="核心公司名（默认取第一段工作经历）")
    parser.add_argument("--max-total-chars", type=int, default=2100, help="全篇经历总字数预警上限（V2.9.4 默认 2100）")
    parser.add_argument("--max-l2-chars", type=int, default=130, help="L2 精炼条字数预警上限（V2.9.2 默认 130）")
    parser.add_argument("--min-recent-bullets", type=int, default=4, help="最近两份工作最少非空工作经历条数硬保底（默认 4）")
    parser.add_argument("--strict-drilldown-only", action="store_true", help="仅加载显式传入的回源文件")
    parser.add_argument("--json-result", action="store_true", help="输出结构化 JSON 报告")
    args = parser.parse_args(argv)

    input_path = Path(args.input)
    facts_path = Path(args.facts)
    guardrails_path = Path(args.guardrails)
    match_path = Path(args.match_analysis) if args.match_analysis else None
    gap_brief_path = Path(args.gap_brief) if args.gap_brief else None
    focus_path = Path(args.focus_highlights) if args.focus_highlights else None
    greeting_path = Path(args.greeting) if args.greeting else None
    drilldowns = [Path(p) for p in args.drilldown_files]

    for label, p, required in (
        ("input", input_path, True),
        ("facts", facts_path, True),
        ("guardrails", guardrails_path, False),
        ("match_analysis", match_path, bool(args.match_analysis)),
        ("gap_brief", gap_brief_path, bool(args.gap_brief)),
        ("focus_highlights", focus_path, bool(args.focus_highlights)),
        ("greeting", greeting_path, bool(args.greeting)),
    ):
        if required and (p is None or not p.is_file()):
            print(f"[ERROR] {label} 文件不存在: {p}", file=sys.stderr)
            return 1

    try:
        report = run_audit(
            input_path=input_path,
            facts_path=facts_path,
            guardrails_path=guardrails_path,
            drilldown_files=drilldowns,
            match_analysis_path=match_path,
            gap_brief_path=gap_brief_path,
            safe_keywords=_split_cli_list(args.safe_keywords) if args.safe_keywords is not None else None,
            forbidden_keywords=_split_cli_list(args.forbidden_keywords)
            if args.forbidden_keywords is not None
            else None,
            core_anchors=_split_cli_list(args.core_anchors) if args.core_anchors is not None else None,
            redacted_names=_split_cli_list(args.redacted_names)
            if args.redacted_names is not None
            else None,
            required_employers=_split_cli_list(args.required_employers)
            if args.required_employers is not None
            else None,
            focus_highlights_path=focus_path,
            strict_focus=args.strict_focus,
            strict_prose=args.strict_prose,
            greeting_path=greeting_path,
            is_headhunter=args.is_headhunter,
            core_company=args.core_company,
            max_total_chars=args.max_total_chars,
            max_l2_chars=args.max_l2_chars,
            min_recent_bullets=args.min_recent_bullets,
            strict_drilldown_only=args.strict_drilldown_only,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"[ERROR] 审计执行失败: {exc}", file=sys.stderr)
        return 1

    if args.json_result:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if report["passed"] else "FAIL"
        m = report["metrics"]
        fc = m["focus_coverage"]
        p0_str = f"{len(fc['p0_hits'])}/{fc['p0_total']}" if fc["p0_total"] else "-"
        core_str = f"{m['core_anchor_hits']}/{m['core_anchor_total']}" if m["core_anchor_total"] else "-"
        print(
            f"[{status}] 字数={m['total_chars']} | CoreAnchor={core_str} | "
            f"Safe命中={m['safe_keyword_hits']}/{m['safe_keyword_total']} ({m['safe_keyword_hit_rate']:.1%}) | "
            f"P0覆盖={p0_str} | 未核验数字={m['unverified_number_count']} | "
            f"Forbidden泄露={m['forbidden_leak_count']} | 脱敏泄露={m['redacted_name_leak_count']} | "
            f"缺雇主={len(m['missing_required_employers'])} | "
            f"近两段不足={m['recent_employer_under_min_count']} | "
            f"虚词={m['buzzword_violation_count']} | 抽象前缀={m['abstract_prefix_count']} | "
            f"多事打包={m['multi_topic_packing_count']}"
        )
        for hf in report["hard_fails"]:
            print(f"  [HARD_FAIL] {hf['code']} ({hf['location']}): {hf['message']}", file=sys.stderr)
        for wn in report["warnings"]:
            print(f"  [WARN] {wn['code']} ({wn['location']}): {wn['message']}", file=sys.stderr)

    return int(report["exit_code"])


if __name__ == "__main__":
    sys.exit(main())
