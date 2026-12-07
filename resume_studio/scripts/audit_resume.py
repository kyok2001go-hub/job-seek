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
DIRTY_CHAR_RE = re.compile(r"[\u200b-\u200f\ufeff\u202a-\u202e\u2060\x00-\x08\x0b\x0c\x0e-\x1f]")
DIRTY_MARKER_RE = re.compile(r"(\[X%\]|\[待补充\]|\bTODO\b|\bTBD\b|\bneeds_proof\b|<<<|>>>|\{\")", re.IGNORECASE)

GREETING_WEAK_OPENING_RE = re.compile(r"(您好|你好|打扰|冒昧|看到贵司|关注到|贵司在招)")
GREETING_ANTI_PATTERN_RE = re.compile(
    r"(一直关注贵司|慕名贵司|在.{1,10}方面具备|期待您的回复|期望薪资|期望月薪|年薪|月薪|\d+\s*[kK]起)"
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


def parse_match_analysis_keywords(md_text: str) -> tuple[list[str], list[str]]:
    """Extract Safe-to-Echo and Forbidden keyword lists from Section 2 table of match_analysis.md."""
    safe_kws: list[str] = []
    forbidden_kws: list[str] = []
    in_bucket_table = False

    for line in md_text.splitlines():
        stripped = line.strip()
        if "三桶关键词" in stripped or ("Safe-to-Echo" in stripped and "Forbidden" in stripped):
            in_bucket_table = True
        elif in_bucket_table and stripped.startswith("## "):
            break

        if not in_bucket_table or not stripped.startswith("|"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if len(cells) < 3:
            continue
        first = cells[0].lower()
        if first.startswith(":---") or "关键词桶" in first or "维度" in first:
            continue
        if any(bucket in first for bucket in ("domain", "tech", "bonus", "领域", "技术", "亮点")):
            safe_kws.extend(_split_kw_cell(cells[1], is_forbidden=False))
            forbidden_kws.extend(_split_kw_cell(cells[2], is_forbidden=True))

    return list(dict.fromkeys(safe_kws)), list(dict.fromkeys(forbidden_kws))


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
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Check Safe-to-Echo word-boundary hit rate, Forbidden zero-leak, and per-bullet density."""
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

    hit_kws: list[str] = []
    missed_kws: list[str] = []
    for kw in safe_keywords:
        if keyword_in_text(kw, full_text):
            hit_kws.append(kw)
        else:
            missed_kws.append(kw)

    total_safe = len(safe_keywords)
    hit_rate = (len(hit_kws) / total_safe) if total_safe > 0 else 1.0
    if total_safe > 0 and hit_rate < 0.80:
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
        matched_in_bullet = [kw for kw in safe_keywords if keyword_in_text(kw, text)]
        if len(matched_in_bullet) > 4:
            warnings.append(
                {
                    "code": "HIGH_KEYWORD_DENSITY",
                    "location": loc,
                    "count": len(matched_in_bullet),
                    "keywords": matched_in_bullet,
                    "message": f"单条命中 {len(matched_in_bullet)} 个 Safe-to-Echo 词，建议控制在 4 个以内避免堆砌感",
                }
            )

    metrics = {
        "safe_keyword_hits": len(hit_kws),
        "safe_keyword_total": total_safe,
        "safe_keyword_hit_rate": round(hit_rate, 3),
        "missed_safe_keywords": missed_kws,
        "forbidden_leak_count": len(leaked),
    }
    return hard_fails, warnings, metrics


def audit_narrative_and_sanitation(
    data: dict[str, Any],
    core_index: int = 0,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Scan forbidden closing buzzwords, dirty markers/chars, and L1 weak opening verbs."""
    hard_fails: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    buzzword_count = 0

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

    return hard_fails, warnings, {"buzzword_violation_count": buzzword_count}


def audit_lengths(
    data: dict[str, Any],
    core_index: int = 0,
    max_total_chars: int = 1650,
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

        if idx == core_index:
            if len(bullets) < 3 or len(bullets) > 6:
                warnings.append(
                    {
                        "code": "CORE_BULLET_COUNT",
                        "location": f"work_experiences[{idx}]",
                        "count": len(bullets),
                        "message": f"核心段建议保留 4–5 条 Bullet（当前 {len(bullets)} 条）",
                    }
                )
        elif idx >= 2:
            if summary:
                warnings.append(
                    {
                        "code": "EARLY_SUMMARY_PRESENT",
                        "location": f"work_experiences[{idx}].summary",
                        "message": "弱相关早期段建议不写 summary，留出行高给首屏核心段",
                    }
                )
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
                if blen < 70 or blen > 125:
                    warnings.append(
                        {
                            "code": "L1_LENGTH_OUT_OF_WINDOW",
                            "location": loc,
                            "length": blen,
                            "message": f"L1 王牌条建议 75–110 字（硬窗 70–125 字，当前 {blen} 字）",
                        }
                    )
            elif idx in (core_index, 1):
                if blen > 85:
                    warnings.append(
                        {
                            "code": "L2_LENGTH_OVER_BUDGET",
                            "location": loc,
                            "length": blen,
                            "message": f"L2 精炼条建议 50–70 字（当前 {blen} 字，偏长）",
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
            if blen > 125:
                warnings.append(
                    {
                        "code": "PROJECT_LENGTH_OVER_BUDGET",
                        "location": f"project_experiences[{p_idx}].bullets[{b_idx}]",
                        "length": blen,
                        "message": f"项目条目过长（当前 {blen} 字）",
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
        if s.startswith("【BOSS") or "微简历" in s and s.startswith("【"):
            current_key = "tags"
            continue
        if s.startswith("【") and s.endswith("】"):
            current_key = "other"
            continue

        if current_key in ("style_a", "style_b") and s:
            styles[current_key] = (styles.get(current_key, "") + " " + s).strip()
        elif current_key == "tags" and s:
            tags_block_lines.append(s)

    return styles, "\n".join(tags_block_lines)


def audit_greeting(
    greeting_text: str,
    forbidden_keywords: list[str],
    *,
    is_headhunter: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Audit boss_greeting.txt for first-18-char hook, anti-patterns, headhunter mode, and tag leaks."""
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
    safe_keywords: list[str] | None = None,
    forbidden_keywords: list[str] | None = None,
    greeting_path: Path | None = None,
    is_headhunter: bool = False,
    core_company: str | None = None,
    max_total_chars: int = 1650,
    strict_drilldown_only: bool = False,
) -> dict[str, Any]:
    """Run all deterministic audit engines and return structured report dict."""
    data = json.loads(input_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("tailored_experience.json 根节点必须为 JSON 对象")

    ma_text = ""
    parsed_safe: list[str] = []
    parsed_forbidden: list[str] = []
    if match_analysis_path and match_analysis_path.is_file():
        ma_text = match_analysis_path.read_text(encoding="utf-8")
        parsed_safe, parsed_forbidden = parse_match_analysis_keywords(ma_text)

    effective_safe = safe_keywords if safe_keywords is not None else parsed_safe
    effective_forbidden = forbidden_keywords if forbidden_keywords is not None else parsed_forbidden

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

    kw_fails, kw_warns, kw_metrics = audit_keywords(data, effective_safe, effective_forbidden)
    hard_fails.extend(kw_fails)
    warnings.extend(kw_warns)

    nar_fails, nar_warns, nar_metrics = audit_narrative_and_sanitation(data, core_index=core_index)
    hard_fails.extend(nar_fails)
    warnings.extend(nar_warns)

    len_fails, len_warns, len_metrics = audit_lengths(
        data, core_index=core_index, max_total_chars=max_total_chars
    )
    hard_fails.extend(len_fails)
    warnings.extend(len_warns)

    greeting_metrics: dict[str, Any] = {"greeting_passed": None}
    if greeting_path:
        g_text = greeting_path.read_text(encoding="utf-8")
        g_fails, g_warns, greeting_metrics = audit_greeting(
            g_text, effective_forbidden, is_headhunter=is_headhunter
        )
        hard_fails.extend(g_fails)
        warnings.extend(g_warns)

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
            "forbidden_leak_count": kw_metrics["forbidden_leak_count"],
            "numeric_tokens_checked": num_checked,
            "unverified_number_count": len(num_fails),
            "buzzword_violation_count": nar_metrics["buzzword_violation_count"],
            "greeting_passed": greeting_metrics["greeting_passed"],
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="简历定制确定性前置硬门禁审计脚本（V2.5）。")
    parser.add_argument("--input", required=True, help="tailored_experience.json 路径")
    parser.add_argument("--facts", default=str(DEFAULT_FACTS), help="L1 事实总库 work_facts.md 路径")
    parser.add_argument("--guardrails", default=str(DEFAULT_GUARDRAILS), help="红线文件 guardrails.md 路径")
    parser.add_argument("--drilldown-files", nargs="*", default=[], help="本次按需回源的 L2/L3 原文文件路径")
    parser.add_argument("--match-analysis", default=None, help="match_analysis.md 路径")
    parser.add_argument("--safe-keywords", default=None, help="覆盖 Safe-to-Echo 词表（逗号/顿号分隔）")
    parser.add_argument("--forbidden-keywords", default=None, help="覆盖 Forbidden 词表（逗号/顿号分隔）")
    parser.add_argument("--greeting", default=None, help="boss_greeting.txt 路径")
    parser.add_argument("--is-headhunter", action="store_true", help="按猎头岗位规则校验招呼语")
    parser.add_argument("--core-company", default=None, help="核心公司名（默认取第一段工作经历）")
    parser.add_argument("--max-total-chars", type=int, default=1650, help="全篇经历总字数预警上限")
    parser.add_argument("--strict-drilldown-only", action="store_true", help="仅加载显式传入的回源文件")
    parser.add_argument("--json-result", action="store_true", help="输出结构化 JSON 报告")
    args = parser.parse_args(argv)

    input_path = Path(args.input)
    facts_path = Path(args.facts)
    guardrails_path = Path(args.guardrails)
    match_path = Path(args.match_analysis) if args.match_analysis else None
    greeting_path = Path(args.greeting) if args.greeting else None
    drilldowns = [Path(p) for p in args.drilldown_files]

    for label, p, required in (
        ("input", input_path, True),
        ("facts", facts_path, True),
        ("guardrails", guardrails_path, False),
        ("match_analysis", match_path, bool(args.match_analysis)),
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
            safe_keywords=_split_cli_list(args.safe_keywords) if args.safe_keywords is not None else None,
            forbidden_keywords=_split_cli_list(args.forbidden_keywords)
            if args.forbidden_keywords is not None
            else None,
            greeting_path=greeting_path,
            is_headhunter=args.is_headhunter,
            core_company=args.core_company,
            max_total_chars=args.max_total_chars,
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
        print(
            f"[{status}] 字数={m['total_chars']} | Safe命中={m['safe_keyword_hits']}/{m['safe_keyword_total']} "
            f"({m['safe_keyword_hit_rate']:.1%}) | 未核验数字={m['unverified_number_count']} | "
            f"Forbidden泄露={m['forbidden_leak_count']} | 虚词={m['buzzword_violation_count']}"
        )
        for hf in report["hard_fails"]:
            print(f"  [HARD_FAIL] {hf['code']} ({hf['location']}): {hf['message']}", file=sys.stderr)
        for wn in report["warnings"]:
            print(f"  [WARN] {wn['code']} ({wn['location']}): {wn['message']}", file=sys.stderr)

    return int(report["exit_code"])


if __name__ == "__main__":
    sys.exit(main())
