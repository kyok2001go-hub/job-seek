#!/usr/bin/env python3
"""Deterministic oral-script & factual audit gate for V3.3 interview_base/ and interview_prep.md."""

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

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import audit_resume as ar  # noqa: E402

STUDIO_ROOT = _SCRIPT_DIR.parents[0]
DEFAULT_INTERVIEW_BASE = STUDIO_ROOT / "02_career_base" / "interview_base"

PERSONA_IDS = ("A", "B", "C")
DURATION_KEYS = ("1min", "2min", "3min")
SPEECH_CHARS_PER_MIN = 230

DURATION_CHAR_WINDOWS: dict[str, tuple[int, int]] = {
    "1min": (180, 360),
    "2min": (380, 540),
    "3min": (560, 740),
}

DEFAULT_FORBIDDEN_TERMS: tuple[str, ...] = (
    "Python",
    "SQL",
    "SFT",
    "RLHF",
    "PyTorch",
    "LangChain",
    "Coze",
    "Dify",
    "AI Gateway",
    "NPU",
    "嵌入式",
    "固件",
    "vLLM",
    "Hive",
    "Spark",
)

EMPTY_ADJECTIVE_RE = re.compile(
    r"(综合型产品经理|沟通能力强|抗压能力强|学习能力强|责任心强|团队合作能力强|执行力强)"
)
WRITTEN_CLICHE_RE = re.compile(
    r"(综上所述|总而言之|综上所叙|不胜感激|敬请指正|恳请贵司|承蒙贵司)"
)
HANDOFF_RE = re.compile(
    r"(重点展开|详细展开|展开聊聊|哪块|哪段|哪部分|您想先听|您对.{0,12}感兴趣|可以聊聊|交流一下|谢谢|以上就是)"
)
_ORAL_STRUCTURAL_NUM_RE = re.compile(
    r"(?:第\s*\d+\s*[点条段个件轮层步项]?|"
    r"(?:钩子|方案|步骤|阶段|维度|卡片|问题)\s*\d+|"
    r"\d+\s*[-–—~至到]\s*\d+\s*(?:分钟|秒|年|个|项|点|条|层|词)|"
    r"(?:1|2|3|10|15|20|30|60|90)\s*(?:分钟|秒)|"
    r"[LlHhPp]\d+|"
    r"M[123]|"
    r"V\d+(?:\.\d+)*|"
    r"4\s*(?:词|组)|"
    r"(?:一|二|三)面|"
    r"^\s*\d+[.、)）]\s*)",
    re.MULTILINE,
)
_AVOID_LINE_MARKERS = ("避开未实操", "避开：", "避开:", "严禁写入", "注意避开", "不要提", "Forbidden")


def _compact_char_len(text: str) -> int:
    return len(re.sub(r"\s+", "", str(text or "")))


def _estimate_seconds(char_len: int) -> int:
    if char_len <= 0:
        return 0
    return max(1, int(round(char_len / SPEECH_CHARS_PER_MIN * 60.0)))


def _mask_oral_structural_numbers(text: str) -> str:
    masked = ar._mask_idiom_numbers(ar._strip_thousands(text))
    masked = _ORAL_STRUCTURAL_NUM_RE.sub(" ", masked)
    return masked


def _number_verified_in_ref(token: str, norm_ref: str, *, followed_by_wan: bool = False) -> bool:
    pattern = rf"(?<![0-9.]){re.escape(token)}(?![0-9.])"
    if re.search(pattern, norm_ref):
        return True
    if followed_by_wan:
        try:
            expanded = int(round(float(token) * 10000))
            exp_pat = rf"(?<![0-9.]){expanded}(?![0-9.])"
            if re.search(exp_pat, norm_ref):
                return True
        except ValueError:
            pass
    return False


def _audit_text_block(
    *,
    location: str,
    text: str,
    norm_ref: str,
    redacted_names: list[str],
    forbidden_terms: list[str],
    strict: bool,
    check_numbers: bool = True,
    check_empty_adj: bool = True,
    check_cliche: bool = True,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    hard_fails: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    checked_nums = 0

    raw = str(text or "")
    if not raw.strip():
        return hard_fails, warnings, 0

    # Dirty chars / template placeholders
    if ar.DIRTY_CHAR_RE.search(raw):
        hard_fails.append(
            {
                "code": "INTERVIEW_DIRTY_CHAR",
                "location": location,
                "message": "包含隐藏零宽字符或控制字符",
            }
        )
    dm = ar.DIRTY_MARKER_RE.search(raw)
    if dm:
        hard_fails.append(
            {
                "code": "INTERVIEW_DIRTY_MARKER",
                "location": location,
                "token": dm.group(1),
                "message": f"包含未替换占位符或脏标记: '{dm.group(1)}'",
            }
        )

    # Redacted client / university names
    for name in redacted_names:
        if ar.keyword_in_text(name, raw):
            hard_fails.append(
                {
                    "code": "INTERVIEW_REDACTED_NAME_LEAK",
                    "location": location,
                    "keyword": name,
                    "message": f"泄露脱敏客户/合作方名称: '{name}'",
                }
            )

    # Forbidden terms (line-aware so explicit "避开未实操：" warning lines are exempted)
    for line in raw.splitlines():
        if any(mk in line for mk in _AVOID_LINE_MARKERS):
            continue
        for fw in forbidden_terms:
            if ar.keyword_in_text(fw, line):
                hard_fails.append(
                    {
                        "code": "INTERVIEW_FORBIDDEN_LEAK",
                        "location": location,
                        "keyword": fw,
                        "message": f"口语稿/应答中出现未实操 Forbidden 词: '{fw}'",
                    }
                )

    # Empty self-praise adjectives
    if check_empty_adj:
        em = EMPTY_ADJECTIVE_RE.search(raw)
        if em:
            hard_fails.append(
                {
                    "code": "INTERVIEW_EMPTY_ADJECTIVE",
                    "location": location,
                    "token": em.group(1),
                    "message": f"包含空泛自夸标签 '{em.group(1)}'，请替换为具体业务动作与事实证据",
                }
            )

    # Written cliches & bilingual glossary brackets
    if check_cliche:
        cliche_hits: list[str] = []
        wm = WRITTEN_CLICHE_RE.search(raw)
        if wm:
            cliche_hits.append(wm.group(1))
        for bw in ar.STATIC_BUZZWORDS:
            if bw in raw:
                cliche_hits.append(bw)
        for rx, label in ar._GLOSSARY_BRACKET_PATTERNS:
            if rx.search(raw):
                cliche_hits.append(label)
        for tok in cliche_hits:
            issue = {
                "code": "INTERVIEW_WRITTEN_CLICHE",
                "location": location,
                "token": tok,
                "message": f"包含书面报告腔/双语括号注音 '{tok}'，请改为自然口语表达",
            }
            if strict:
                hard_fails.append(issue)
            else:
                warnings.append(issue)

    # Numeric claims verification against work_facts + guardrails + deep_cases
    if check_numbers:
        masked = _mask_oral_structural_numbers(raw)
        for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(万)?", masked):
            tok = m.group(1)
            is_wan = bool(m.group(2))
            checked_nums += 1
            if not _number_verified_in_ref(tok, norm_ref, followed_by_wan=is_wan):
                hard_fails.append(
                    {
                        "code": "INTERVIEW_UNVERIFIED_NUMBER",
                        "location": location,
                        "token": f"{tok}{'万' if is_wan else ''}",
                        "message": f"数字 '{tok}{'万' if is_wan else ''}' 未在事实总库中核验到",
                        "snippet": raw[:80],
                    }
                )

    return hard_fails, warnings, checked_nums


def audit_interview_base(
    base_dir: Path,
    *,
    facts_path: Path = ar.DEFAULT_FACTS,
    guardrails_path: Path = ar.DEFAULT_GUARDRAILS,
    forbidden_keywords: list[str] | None = None,
    strict: bool = False,
) -> dict[str, Any]:
    """Audit L1 interview_base/ assets (A/B/C_intro.json, hooks_bank.json, defense_cards.json)."""
    hard_fails: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    checked_numbers = 0
    duration_metrics: dict[str, dict[str, Any]] = {}

    norm_ref = ar.build_reference_text(facts_path, guardrails_path, strict_drilldown_only=False)
    guard_text = guardrails_path.read_text(encoding="utf-8") if guardrails_path.is_file() else ""
    redacted_names = ar.parse_redacted_names_from_guardrails(guard_text)
    effective_forbidden = list(DEFAULT_FORBIDDEN_TERMS)
    if forbidden_keywords:
        for kw in forbidden_keywords:
            if kw and kw not in effective_forbidden:
                effective_forbidden.append(kw)

    # 1. Audit A/B/C intro files
    for pid in PERSONA_IDS:
        pfile = base_dir / f"{pid}_intro.json"
        if not pfile.is_file():
            hard_fails.append(
                {
                    "code": "INTERVIEW_MASTER_MISSING",
                    "location": pfile.name,
                    "message": f"缺少画像 {pid} 的自我介绍母版文件: {pfile.name}",
                }
            )
            continue
        try:
            data = json.loads(pfile.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            hard_fails.append(
                {
                    "code": "INTERVIEW_JSON_INVALID",
                    "location": pfile.name,
                    "message": f"JSON 解析失败: {exc}",
                }
            )
            continue

        versions = data.get("versions") if isinstance(data, dict) else None
        if not isinstance(versions, dict):
            hard_fails.append(
                {
                    "code": "INTERVIEW_VERSIONS_MISSING",
                    "location": pfile.name,
                    "message": f"{pfile.name} 缺少 versions 字段",
                }
            )
            continue

        for dkey in DURATION_KEYS:
            ver = versions.get(dkey)
            loc = f"{pid}_intro.{dkey}"
            if not isinstance(ver, dict) or not str(ver.get("script") or "").strip():
                hard_fails.append(
                    {
                        "code": "INTERVIEW_VERSION_EMPTY",
                        "location": loc,
                        "message": f"{loc} 缺少口语稿 script 内容",
                    }
                )
                continue

            script = str(ver.get("script") or "").strip()
            char_len = _compact_char_len(script)
            est_sec = _estimate_seconds(char_len)
            lo, hi = DURATION_CHAR_WINDOWS[dkey]
            duration_metrics[loc] = {
                "char_count": char_len,
                "estimated_seconds": est_sec,
                "window": [lo, hi],
            }
            if char_len < lo or char_len > hi:
                hard_fails.append(
                    {
                        "code": "INTERVIEW_DURATION_OUT_OF_RANGE",
                        "location": loc,
                        "char_count": char_len,
                        "window": [lo, hi],
                        "message": f"{loc} 纯字数 {char_len} 字（约 {est_sec} 秒），超出允许窗口 [{lo}, {hi}]",
                    }
                )

            if dkey in ("2min", "3min") and not HANDOFF_RE.search(script[-40:]):
                warnings.append(
                    {
                        "code": "INTERVIEW_MISSING_HANDOFF",
                        "location": loc,
                        "message": f"{loc} 结尾建议增加自然的话语权交接（如“您对哪段经历更感兴趣，我可以重点展开”）",
                    }
                )

            hf, wn, cnum = _audit_text_block(
                location=loc,
                text=script,
                norm_ref=norm_ref,
                redacted_names=redacted_names,
                forbidden_terms=effective_forbidden,
                strict=strict,
            )
            hard_fails.extend(hf)
            warnings.extend(wn)
            checked_numbers += cnum

            outline = ver.get("outline_4")
            if not isinstance(outline, list) or len(outline) < 3:
                warnings.append(
                    {
                        "code": "INTERVIEW_OUTLINE_INCOMPLETE",
                        "location": f"{loc}.outline_4",
                        "message": f"{loc} 建议配备 4 组脱稿关键词提纲",
                    }
                )
            else:
                hf_o, wn_o, cnum_o = _audit_text_block(
                    location=f"{loc}.outline_4",
                    text="\n".join(str(x) for x in outline),
                    norm_ref=norm_ref,
                    redacted_names=redacted_names,
                    forbidden_terms=effective_forbidden,
                    strict=strict,
                )
                hard_fails.extend(hf_o)
                warnings.extend(wn_o)
                checked_numbers += cnum_o

    # 2. Audit hooks_bank.json
    hooks_file = base_dir / "hooks_bank.json"
    hooks_count = 0
    if hooks_file.is_file():
        try:
            hdata = json.loads(hooks_file.read_text(encoding="utf-8"))
            hooks = hdata.get("hooks") if isinstance(hdata, dict) else []
            if isinstance(hooks, list):
                hooks_count = len(hooks)
                for h in hooks:
                    if not isinstance(h, dict):
                        continue
                    hid = str(h.get("id") or "unknown")
                    parts = [str(h.get("one_liner") or "")]
                    stari = h.get("stari") or {}
                    if isinstance(stari, dict):
                        parts.extend(str(v or "") for v in stari.values())
                    fups = h.get("followups") or {}
                    if isinstance(fups, dict):
                        for layer_items in fups.values():
                            if isinstance(layer_items, list):
                                for qa in layer_items:
                                    if isinstance(qa, dict):
                                        parts.append(str(qa.get("a") or ""))
                    hf, wn, cnum = _audit_text_block(
                        location=f"hooks_bank.{hid}",
                        text="\n".join(parts),
                        norm_ref=norm_ref,
                        redacted_names=redacted_names,
                        forbidden_terms=effective_forbidden,
                        strict=strict,
                    )
                    hard_fails.extend(hf)
                    warnings.extend(wn)
                    checked_numbers += cnum
        except (OSError, json.JSONDecodeError) as exc:
            hard_fails.append(
                {
                    "code": "INTERVIEW_JSON_INVALID",
                    "location": hooks_file.name,
                    "message": f"hooks_bank.json 解析失败: {exc}",
                }
            )

    # 3. Audit defense_cards.json
    def_file = base_dir / "defense_cards.json"
    defense_count = 0
    if def_file.is_file():
        try:
            ddata = json.loads(def_file.read_text(encoding="utf-8"))
            cards = ddata.get("cards") if isinstance(ddata, dict) else []
            if isinstance(cards, list):
                defense_count = len(cards)
                for c in cards:
                    if not isinstance(c, dict):
                        continue
                    cid = str(c.get("id") or "unknown")
                    hf, wn, cnum = _audit_text_block(
                        location=f"defense_cards.{cid}",
                        text=str(c.get("answer_30s") or ""),
                        norm_ref=norm_ref,
                        redacted_names=redacted_names,
                        forbidden_terms=effective_forbidden,
                        strict=strict,
                    )
                    hard_fails.extend(hf)
                    warnings.extend(wn)
                    checked_numbers += cnum
        except (OSError, json.JSONDecodeError) as exc:
            hard_fails.append(
                {
                    "code": "INTERVIEW_JSON_INVALID",
                    "location": def_file.name,
                    "message": f"defense_cards.json 解析失败: {exc}",
                }
            )

    passed = len(hard_fails) == 0
    return {
        "passed": passed,
        "exit_code": 0 if passed else 2,
        "mode": "base_dir",
        "hard_fails": hard_fails,
        "warnings": warnings,
        "metrics": {
            "checked_numbers": checked_numbers,
            "hooks_count": hooks_count,
            "defense_count": defense_count,
            "durations": duration_metrics,
            "hard_fail_count": len(hard_fails),
            "warning_count": len(warnings),
        },
    }


def _extract_prep_script_blocks(md_text: str) -> dict[str, str]:
    """Extract 1min / 2min / 3min blockquote or section script text from interview_prep.md."""
    blocks: dict[str, str] = {}
    current_key: str | None = None
    buf: list[str] = []

    def _flush():
        nonlocal buf
        if current_key and buf:
            cleaned = "\n".join(line.lstrip("> ").strip() for line in buf if line.strip())
            if cleaned:
                blocks[current_key] = cleaned
        buf = []

    for line in md_text.splitlines():
        s = line.strip()
        if s.startswith("#"):
            _flush()
            if "1 分钟" in s or "1分钟" in s or "极速版" in s:
                current_key = "1min"
            elif "2 分钟" in s or "2分钟" in s or "标准版" in s:
                current_key = "2min"
            elif "3 分钟" in s or "3分钟" in s or "深度版" in s:
                current_key = "3min"
            else:
                current_key = None
            continue
        if current_key:
            # Skip metadata lines like "> 预计时长：..."
            if re.match(r"^>?\s*\*\*(?:字数|预计时长|时长)", s):
                continue
            buf.append(line)
    _flush()
    return blocks


def audit_interview_prep(
    prep_path: Path,
    *,
    jd_snapshot_path: Path | None = None,
    facts_path: Path = ar.DEFAULT_FACTS,
    guardrails_path: Path = ar.DEFAULT_GUARDRAILS,
    forbidden_keywords: list[str] | None = None,
    strict: bool = False,
) -> dict[str, Any]:
    """Audit a single-job interview_prep.md file."""
    hard_fails: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    checked_numbers = 0
    duration_metrics: dict[str, dict[str, Any]] = {}

    if not prep_path.is_file():
        return {
            "passed": False,
            "exit_code": 2,
            "mode": "prep_file",
            "hard_fails": [{"code": "INTERVIEW_PREP_MISSING", "location": str(prep_path), "message": "文件不存在"}],
            "warnings": [],
            "metrics": {},
        }

    md_text = prep_path.read_text(encoding="utf-8")
    norm_ref = ar.build_reference_text(facts_path, guardrails_path, strict_drilldown_only=False)
    if jd_snapshot_path and jd_snapshot_path.is_file():
        # Allow target company/JD metadata numbers if referenced in prep card header
        norm_ref = norm_ref + "\n" + ar._strip_thousands(jd_snapshot_path.read_text(encoding="utf-8"))

    guard_text = guardrails_path.read_text(encoding="utf-8") if guardrails_path.is_file() else ""
    redacted_names = ar.parse_redacted_names_from_guardrails(guard_text)
    effective_forbidden = list(DEFAULT_FORBIDDEN_TERMS)
    if forbidden_keywords:
        for kw in forbidden_keywords:
            if kw and kw not in effective_forbidden:
                effective_forbidden.append(kw)

    # Audit extracted script blocks for duration & handoff
    scripts = _extract_prep_script_blocks(md_text)
    for dkey, script in scripts.items():
        char_len = _compact_char_len(script)
        est_sec = _estimate_seconds(char_len)
        lo, hi = DURATION_CHAR_WINDOWS[dkey]
        duration_metrics[dkey] = {"char_count": char_len, "estimated_seconds": est_sec, "window": [lo, hi]}
        if char_len < lo or char_len > hi:
            hard_fails.append(
                {
                    "code": "INTERVIEW_DURATION_OUT_OF_RANGE",
                    "location": f"prep.{dkey}",
                    "char_count": char_len,
                    "window": [lo, hi],
                    "message": f"prep.{dkey} 纯字数 {char_len} 字（约 {est_sec} 秒），超出允许窗口 [{lo}, {hi}]",
                }
            )
        if dkey in ("2min", "3min") and not HANDOFF_RE.search(script[-40:]):
            warnings.append(
                {
                    "code": "INTERVIEW_MISSING_HANDOFF",
                    "location": f"prep.{dkey}",
                    "message": f"prep.{dkey} 结尾建议增加自然的话语权交接",
                }
            )

    # Full-file redaction, forbidden, cliche, empty-adj & numeric checks (skip metadata header lines)
    body_lines = [
        ln for ln in md_text.splitlines()
        if not re.match(r"^\s*[-*]?\s*\*\*(?:目标岗位|岗位ID|job_id|实投简历|字数|预计时长|画像与轮次|本岗 JD 高价值词|避坑)\*\*", ln)
    ]
    hf, wn, cnum = _audit_text_block(
        location=prep_path.name,
        text="\n".join(body_lines),
        norm_ref=norm_ref,
        redacted_names=redacted_names,
        forbidden_terms=effective_forbidden,
        strict=strict,
    )
    hard_fails.extend(hf)
    warnings.extend(wn)
    checked_numbers += cnum

    passed = len(hard_fails) == 0
    return {
        "passed": passed,
        "exit_code": 0 if passed else 2,
        "mode": "prep_file",
        "hard_fails": hard_fails,
        "warnings": warnings,
        "metrics": {
            "checked_numbers": checked_numbers,
            "durations": duration_metrics,
            "hard_fail_count": len(hard_fails),
            "warning_count": len(warnings),
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="V3.3 deterministic interview script & factual audit gate.")
    parser.add_argument("--base-dir", type=str, default=None, help="Path to interview_base/ directory")
    parser.add_argument("--prep-file", type=str, default=None, help="Path to single-job interview_prep.md")
    parser.add_argument("--jd-snapshot", type=str, default=None, help="Optional jd_snapshot.json for prep-file audit")
    parser.add_argument("--facts", type=str, default=str(ar.DEFAULT_FACTS), help="Path to work_facts.md")
    parser.add_argument("--guardrails", type=str, default=str(ar.DEFAULT_GUARDRAILS), help="Path to guardrails.md")
    parser.add_argument("--forbidden", type=str, default=None, help="Comma-separated extra forbidden terms")
    parser.add_argument("--strict", action="store_true", help="Promote written-cliche warnings to hard fails")
    parser.add_argument("--json-result", action="store_true", help="Print JSON audit report")
    args = parser.parse_args(argv)

    extra_fb = [s.strip() for s in re.split(r"[,，、]+", args.forbidden or "") if s.strip()]
    facts_p = Path(args.facts)
    guard_p = Path(args.guardrails)

    if args.prep_file:
        report = audit_interview_prep(
            Path(args.prep_file),
            jd_snapshot_path=Path(args.jd_snapshot) if args.jd_snapshot else None,
            facts_path=facts_p,
            guardrails_path=guard_p,
            forbidden_keywords=extra_fb,
            strict=args.strict,
        )
    else:
        bdir = Path(args.base_dir) if args.base_dir else DEFAULT_INTERVIEW_BASE
        report = audit_interview_base(
            bdir,
            facts_path=facts_p,
            guardrails_path=guard_p,
            forbidden_keywords=extra_fb,
            strict=args.strict,
        )

    if args.json_result:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        status = "PASSED" if report["passed"] else "FAILED"
        print(f"[audit_interview] {status} (hard_fails={len(report['hard_fails'])}, warnings={len(report['warnings'])})")
        for hf in report["hard_fails"]:
            print(f"  [HARD_FAIL] {hf['code']} @ {hf['location']}: {hf['message']}")
        for wn in report["warnings"]:
            print(f"  [WARNING]   {wn['code']} @ {wn['location']}: {wn['message']}")

    return int(report["exit_code"])


if __name__ == "__main__":
    sys.exit(main())
