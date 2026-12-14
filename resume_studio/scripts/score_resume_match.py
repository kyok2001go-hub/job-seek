#!/usr/bin/env python3
"""Offline job-to-master-resume match scorer, ranking reporter, and Patch gap_brief exporter."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

_SCRIPT_DIR = Path(__file__).resolve().parent
_STUDIO_ROOT = _SCRIPT_DIR.parents[0]
_REPO_ROOT = _STUDIO_ROOT.parents[0]
_VIEWER_SCRIPTS = _REPO_ROOT / "boss-zhipin-scraper" / "scripts"

for _p in (str(_SCRIPT_DIR), str(_VIEWER_SCRIPTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import audit_resume  # noqa: E402
import fetch_job  # noqa: E402
from viewer import domains as viewer_domains  # noqa: E402
from viewer import matcher as viewer_matcher  # noqa: E402

DEFAULT_RESULT_DIR = fetch_job.DEFAULT_RESULT_DIR
DEFAULT_BASE_DIR = _STUDIO_ROOT / "02_career_base" / "base_resumes"
DEFAULT_OUTPUTS_DIR = _STUDIO_ROOT / "04_outputs"
DEFAULT_FOCUS_HIGHLIGHTS = _STUDIO_ROOT / "02_career_base" / "focus_highlights.md"


def _record_to_job_and_detail(rec: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    job = {
        "job_id": rec.get("job_id", ""),
        "title": rec.get("title", ""),
        "boss_name": rec.get("company", ""),
        "salary": rec.get("salary", ""),
        "salary_source": rec.get("salary_source", ""),
        "location": rec.get("location", ""),
        "tags": rec.get("tags", ""),
        "boss_active_status": rec.get("boss_active_status", ""),
        "company_scale": rec.get("company_scale", ""),
        "company_stage": rec.get("company_stage", ""),
        "company_industry": rec.get("company_industry", ""),
        "boss_title": rec.get("boss_title", ""),
        "welfare": rec.get("welfare", ""),
        "job_status": rec.get("job_status", "open"),
        "job_link": rec.get("job_link", ""),
        "skills": " | ".join(str(s) for s in (rec.get("skill_tags") or []) if s),
    }
    detail = {
        "job_id": rec.get("job_id", ""),
        "company": rec.get("company", ""),
        "salary": rec.get("salary", ""),
        "location": rec.get("location", ""),
        "tags_list": rec.get("tags", ""),
        "skill_tags": rec.get("skill_tags") or [],
        "jd": rec.get("jd_clean") or rec.get("jd") or "",
        "job_status": rec.get("job_status", "open"),
        "job_link": rec.get("job_link", ""),
    }
    return job, detail


def _load_focus_card_hints(
    focus_path: Path,
    missing_keywords: list[str],
    jd_text: str,
    persona_info: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Extract highlight card hints (with canonical_draft, L1.5 overview & cross-persona/module boost)."""
    if not focus_path.is_file():
        return []
    parsed = audit_resume.parse_focus_highlights(focus_path.read_text(encoding="utf-8"))
    ordered_cards: list[dict[str, Any]] = []
    for bucket in ("P0", "P1", "UNRANKED", "P2"):
        ordered_cards.extend(parsed.get(bucket) or [])
    if not ordered_cards:
        return []

    prio_bonus_map = {"P0": 2, "P1": 1, "UNRANKED": 0, "P2": 0}
    targets = [k.lower() for k in missing_keywords if k]
    jd_low = jd_text.lower() if jd_text else ""
    jd_tokens = ("agent", "workflow", "rag", "prompt", "saas", "dau", "评测", "消融", "带教", "商业化", "知识库")

    p_info = persona_info if isinstance(persona_info, dict) else {}
    sec_persona = str(p_info.get("secondary") or "").strip().upper()
    sec_card_ids = set(viewer_matcher.PERSONA_CARD_HINTS.get(sec_persona, ())) if sec_persona else set()
    mod_card_reasons: dict[str, str] = {}
    for mod in (p_info.get("patchable_modules") or []):
        for cid in viewer_matcher.MODULE_CARD_HINTS.get(mod, ()):
            mod_card_reasons.setdefault(cid, f"横切模块({mod})插拔补齐")

    scored: list[tuple[int, int, dict[str, Any]]] = []
    for idx, card in enumerate(ordered_cards):
        cid = str(card.get("id") or "")
        anchors = card.get("anchors") or []
        dirs = card.get("target_directions") or []
        draft = str(card.get("canonical_draft") or "")
        overview = str(card.get("overview") or "")
        blob = " ".join([str(card.get("title") or ""), " ".join(anchors), " ".join(dirs), draft, overview]).lower()

        rel_score = sum(3 for t in targets if t in blob)
        if jd_low:
            rel_score += sum(1 for tok in jd_tokens if tok in blob and tok in jd_low)

        rec_reasons: list[str] = []
        if cid in mod_card_reasons:
            rel_score += 5
            rec_reasons.append(mod_card_reasons[cid])
        if cid in sec_card_ids:
            rel_score += 4
            rec_reasons.append(f"混合副画像({sec_persona})跨界补位")

        total_score = rel_score + (prio_bonus_map.get(card.get("priority", ""), 0) if rel_score > 0 else 0)

        overview_excerpt = (overview[:220] + "…") if len(overview) > 220 else overview
        item = {
            "id": cid,
            "priority": card.get("priority", "UNRANKED"),
            "priority_rank": card.get("priority_rank", ""),
            "title": card["title"],
            "source": card.get("source", ""),
            "target_directions": dirs,
            "anchors": anchors,
            "canonical_draft": draft,
            "overview_excerpt": overview_excerpt,
            "tuning_notes": str(card.get("tuning_notes") or ""),
            "recommend_reason": "；".join(rec_reasons) if rec_reasons else "缺口关键词对齐",
        }
        scored.append((total_score, -idx, item))

    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    relevant = [item for sc, _neg_idx, item in scored[:5] if sc > 0]
    return relevant if relevant else [item for _sc, _neg_idx, item in scored[:3]]


def _resolve_base_path(raw_path: str) -> Path | None:
    if not raw_path:
        return None
    cand = Path(raw_path)
    if cand.is_file():
        return cand
    rel = _REPO_ROOT / raw_path
    if rel.is_file():
        return rel
    return None


def _build_base_bullet_index(
    base_data: dict[str, Any],
    jd_text: str,
    missing_keywords: list[str],
    forbidden_hits: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Score existing bullets in base resume to recommend KEEP (>=70-80%) vs PATCH_CANDIDATE (2-3)."""
    jd_legal = set(viewer_matcher._extract_legal_terms(jd_text))
    entries: list[dict[str, Any]] = []

    for sec in ("work_experiences", "project_experiences"):
        for e_idx, exp in enumerate(base_data.get(sec) or []):
            if not isinstance(exp, dict):
                continue
            label = str(exp.get("company") or exp.get("name") or "")
            summary = str(exp.get("summary") or "").strip()
            if summary:
                s_terms = set(viewer_matcher._extract_legal_terms(summary))
                entries.append({
                    "section": sec,
                    "entry_index": e_idx,
                    "bullet_index": None,
                    "field": "summary",
                    "owner": label,
                    "char_len": len(summary),
                    "jd_overlap": len(jd_legal & s_terms),
                    "has_forbidden": any(fb.lower() in summary.lower() for fb in forbidden_hits),
                    "text": summary,
                    "suggestion": "KEEP_OR_LIGHT_TUNE",
                })
            for b_idx, b in enumerate(exp.get("bullets") or []):
                b_str = str(b or "").strip()
                b_terms = set(viewer_matcher._extract_legal_terms(b_str))
                overlap = len(jd_legal & b_terms)
                has_fb = any(fb.lower() in b_str.lower() for fb in forbidden_hits)
                entries.append({
                    "section": sec,
                    "entry_index": e_idx,
                    "bullet_index": b_idx,
                    "field": "bullet",
                    "owner": label,
                    "char_len": len(b_str),
                    "jd_overlap": overlap,
                    "has_forbidden": has_fb,
                    "text": b_str,
                    "suggestion": "KEEP",
                })

    bullets_only = [e for e in entries if e["field"] == "bullet"]
    # Pick at most 2-3 lowest-overlap (or forbidden-hitting) bullets as PATCH_CANDIDATE
    patch_cap = min(3, max(1, len(bullets_only) // 4)) if bullets_only else 0
    ranked_for_patch = sorted(
        bullets_only,
        key=lambda e: (0 if e["has_forbidden"] else 1, e["jd_overlap"], -e["entry_index"], -int(e["bullet_index"] or 0)),
    )
    for item in ranked_for_patch[:patch_cap]:
        if missing_keywords or item["has_forbidden"] or item["jd_overlap"] == 0:
            item["suggestion"] = "PATCH_CANDIDATE"

    return entries, bullets_only


def build_gap_brief(
    record: dict[str, Any],
    *,
    base_dir: Path = DEFAULT_BASE_DIR,
    outputs_dir: Path = DEFAULT_OUTPUTS_DIR,
    explicit_base: str | None = None,
    focus_path: Path = DEFAULT_FOCUS_HIGHLIGHTS,
) -> dict[str, Any]:
    """Build lightweight (<1.5KB-oriented) gap_brief.json for Patch-mode LLM execution."""
    job, detail = _record_to_job_and_detail(record)
    dom_info = viewer_domains.evaluate_job_domain(job, detail)
    pool = viewer_matcher.load_base_candidates(base_resumes_dir=base_dir, outputs_dir=outputs_dir)
    match = viewer_matcher.evaluate_job_match(
        job,
        detail,
        domain_info=dom_info,
        annotation=record.get("annotation"),
        base_pool=pool,
    )

    chosen_base_str = explicit_base.strip() if explicit_base else match.get("recommended_base", "")
    resolved_base = _resolve_base_path(chosen_base_str) if chosen_base_str else None
    if explicit_base and resolved_base is None:
        raise FileNotFoundError(f"指定的底稿文件不存在: {explicit_base}")

    base_data: dict[str, Any] = {}
    if resolved_base is not None:
        base_data = json.loads(resolved_base.read_text(encoding="utf-8"))

    jd_text = str(record.get("jd_clean") or record.get("jd") or "")
    sections = viewer_matcher.slice_jd_sections(job, detail)
    core_anchors = viewer_matcher._extract_legal_terms(
        "\n".join(p for p in (sections["title_and_tags"], sections["duty_opening"], sections["req_main"]) if p)
    )[:5]

    entries, bullets_only = _build_base_bullet_index(
        base_data,
        jd_text,
        match.get("missing_keywords") or [],
        match.get("forbidden_hits") or [],
    )
    patch_candidates = [e for e in bullets_only if e["suggestion"] == "PATCH_CANDIDATE"]

    p_info = match.get("persona") or {}
    has_base_projects = bool(base_data.get("project_experiences"))
    suggested_project_op = ""
    if not has_base_projects and any(m in (p_info.get("patchable_modules") or []) for m in ("ai_coding", "eval_metric")):
        suggested_project_op = "底稿当前无项目经历段，可使用 upsert_project 按需挂载个人开源项目（如 SunsetScore）补齐横切模块"

    return {
        "schema_version": "v3.2-gap-brief",
        "job_id": record.get("job_id", ""),
        "company": record.get("company", ""),
        "title": record.get("title", ""),
        "salary": record.get("salary", ""),
        "is_headhunter_hint": bool(record.get("is_headhunter_hint")),
        "domain_tags": dom_info.get("tags") or [],
        "persona": p_info,
        "match_summary": {
            "best_template": match["best_template"],
            "score": match["score"],
            "grade": match["grade"],
            "route_tier": match["route_tier"],
            "fit_scores": match.get("fit_scores") or {},
            "template_scores": match["template_scores"],
            "hard_fails": match["hard_fails"],
            "reason": match["reason"],
        },
        "base_resume_path": str(resolved_base) if resolved_base else chosen_base_str,
        "base_resume_source": "manual" if explicit_base else match.get("recommended_base_source", "cold_start"),
        "core_anchors_to_ensure": core_anchors,
        "missing_keywords": match.get("missing_keywords") or [],
        "patchable_modules": p_info.get("patchable_modules") or [],
        "unpatchable_modules": p_info.get("unpatchable_modules") or [],
        "suggested_project_op": suggested_project_op,
        "forbidden_keywords": match.get("forbidden_hits") or [],
        "lock_policy": {
            "total_bullets": len(bullets_only),
            "suggested_patch_count": len(patch_candidates),
            "min_locked_ratio": 0.70,
        },
        "base_bullet_index": entries,
        "work_facts_hints": _load_focus_card_hints(
            focus_path,
            match.get("missing_keywords") or [],
            jd_text,
            persona_info=p_info,
        ),
        "jd_digest": {
            "duty_excerpt": sections["duty_text"][:500],
            "req_excerpt": sections["req_main"][:400],
            "note": str((record.get("annotation") or {}).get("note") or ""),
        },
    }


def score_all_jobs(
    *,
    result_dir: Path = DEFAULT_RESULT_DIR,
    base_dir: Path = DEFAULT_BASE_DIR,
    outputs_dir: Path = DEFAULT_OUTPUTS_DIR,
    starred: bool = False,
    status: str | None = None,
    min_score: int | None = None,
    tier: str | None = None,
) -> tuple[list[dict[str, Any]], float, float]:
    """Score aggregated jobs from result_dir and return (sorted_rows, match_elapsed_ms, total_elapsed_ms)."""
    aggregated = fetch_job.load_aggregated_jobs(result_dir)
    filtered_records: list[dict[str, Any]] = []
    for rec in aggregated.values():
        ann = rec.get("annotation") or {}
        if starred and not ann.get("starred"):
            continue
        if status and ann.get("status") != status:
            continue
        filtered_records.append(rec)

    t0 = time.perf_counter()
    jobs_list: list[dict[str, Any]] = []
    details_list: list[dict[str, Any]] = []
    annotations_map: dict[str, Any] = {}
    rec_by_id: dict[str, dict[str, Any]] = {}
    for rec in filtered_records:
        j, d = _record_to_job_and_detail(rec)
        jid = str(rec.get("job_id") or "").strip()
        jobs_list.append(j)
        details_list.append(d)
        if jid:
            annotations_map[jid] = rec.get("annotation") or {}
            rec_by_id[jid] = rec

    domains_map = viewer_domains.evaluate_dataset_domains(jobs_list, details_list)
    t_match0 = time.perf_counter()
    matches_map = viewer_matcher.evaluate_dataset_matches(
        jobs_list,
        details_list,
        domains=domains_map,
        annotations=annotations_map,
        base_resumes_dir=base_dir,
        outputs_dir=outputs_dir,
    )
    match_elapsed_ms = round((time.perf_counter() - t_match0) * 1000.0, 2)
    total_elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    rows: list[dict[str, Any]] = []
    for jid, m in matches_map.items():
        if min_score is not None and m["score"] < min_score:
            continue
        if tier and m["route_tier"] != tier:
            continue
        rec = rec_by_id.get(jid, {})
        rows.append({
            "job_id": jid,
            "company": rec.get("company", ""),
            "title": rec.get("title", ""),
            "salary": rec.get("salary", ""),
            "starred": bool((rec.get("annotation") or {}).get("starred")),
            "status": (rec.get("annotation") or {}).get("status", ""),
            **m,
        })

    rows.sort(key=lambda r: (r["score"], 1 if r["starred"] else 0, r["company"]), reverse=True)
    return rows, match_elapsed_ms, total_elapsed_ms


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="离线零 Token 简历母版匹配评分与 Patch 差异导出工具（V2.9）。")
    parser.add_argument("--result-dir", default=str(DEFAULT_RESULT_DIR), help="BOSS job-result 目录")
    parser.add_argument("--base-dir", default=str(DEFAULT_BASE_DIR), help="母版目录 base_resumes/")
    parser.add_argument("--outputs-dir", default=str(DEFAULT_OUTPUTS_DIR), help="历史简历输出目录 04_outputs/")
    parser.add_argument("--starred", action="store_true", help="仅评估已标星岗位")
    parser.add_argument("--status", default=None, help="按标注状态筛选，如 已打招呼待回复 / 待投递")
    parser.add_argument("--min-score", type=int, default=None, help="最低匹配分过滤")
    parser.add_argument("--tier", default=None, choices=("DIRECT_SEND", "PATCH_REUSE", "FULL_TAILOR", "SKIP"), help="按路由档位过滤")
    parser.add_argument("--top", type=int, default=30, help="排行榜展示条数上限")
    parser.add_argument("--gap-brief", default=None, metavar="JOB_ID", help="针对指定 job_id 生成极简 gap_brief.json")
    parser.add_argument("--base", default=None, help="强制指定底稿 JSON 路径（覆盖自动推荐）")
    parser.add_argument("--focus-highlights", default=str(DEFAULT_FOCUS_HIGHLIGHTS), help="个人划重点清单 focus_highlights.md 路径")
    parser.add_argument("--out", default=None, help="输出目录或 gap_brief.json 文件路径")
    parser.add_argument("--json-result", action="store_true", help="以 JSON 格式输出结果")
    args = parser.parse_args(argv)

    result_dir = Path(args.result_dir)
    base_dir = Path(args.base_dir)
    outputs_dir = Path(args.outputs_dir)

    try:
        if args.gap_brief:
            aggregated = fetch_job.load_aggregated_jobs(result_dir)
            jid = args.gap_brief.strip()
            if jid not in aggregated:
                print(f"[ERROR] 未在岗位库找到 job_id: {jid}", file=sys.stderr)
                return 1
            rec = aggregated[jid]
            brief = build_gap_brief(
                rec,
                base_dir=base_dir,
                outputs_dir=outputs_dir,
                explicit_base=args.base,
                focus_path=Path(args.focus_highlights),
            )
            if args.out:
                out_p = Path(args.out)
                if out_p.suffix.lower() == ".json":
                    brief_path = out_p
                    out_p.parent.mkdir(parents=True, exist_ok=True)
                else:
                    out_p.mkdir(parents=True, exist_ok=True)
                    brief_path = out_p / "gap_brief.json"
                    (out_p / "jd_snapshot.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
                brief_path.write_text(json.dumps(brief, ensure_ascii=False, indent=2), encoding="utf-8")
                if not args.json_result:
                    print(f"[OK] 已生成 gap_brief: {brief_path}")
                    print(f"     底稿来源={brief['base_resume_source']} | {brief['base_resume_path'] or '(cold_start)'}")
                    print(f"     推荐={brief['match_summary']['best_template']} ({brief['match_summary']['score']}分 / {brief['match_summary']['route_tier']}) | 缺口词={brief['missing_keywords']}")
            if args.json_result or not args.out:
                print(json.dumps(brief, ensure_ascii=False, indent=2))
            return 0

        rows, match_elapsed_ms, elapsed_ms = score_all_jobs(
            result_dir=result_dir,
            base_dir=base_dir,
            outputs_dir=outputs_dir,
            starred=args.starred,
            status=args.status,
            min_score=args.min_score,
            tier=args.tier,
        )
    except (FileNotFoundError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"[ERROR] 执行失败: {exc}", file=sys.stderr)
        return 1

    tier_counts: dict[str, int] = {}
    for r in rows:
        tier_counts[r["route_tier"]] = tier_counts.get(r["route_tier"], 0) + 1

    shown = rows[: max(1, args.top)] if args.top else rows
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps({"match_elapsed_ms": match_elapsed_ms, "elapsed_ms": elapsed_ms, "total": len(rows), "tier_counts": tier_counts, "jobs": rows}, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.json_result:
        print(json.dumps({"match_elapsed_ms": match_elapsed_ms, "elapsed_ms": elapsed_ms, "total": len(rows), "tier_counts": tier_counts, "jobs": shown}, ensure_ascii=False, indent=2))
        return 0

    print(f"[V2.9 离线评分] 总计 {len(rows)} 岗 | 匹配引擎 {match_elapsed_ms:.2f} ms (含域 {elapsed_ms:.2f} ms) | 分布 {tier_counts}")
    for idx, r in enumerate(shown, 1):
        star = "★" if r["starred"] else " "
        miss = ",".join(r["missing_keywords"][:3]) or "-"
        print(
            f"{idx:2d}. {star} [{r['grade']}·{r['score']:3d}分] {r['best_template']:4s} | "
            f"{r['route_label']:4s} | {r['company'][:10]:10s} - {r['title'][:18]:18s} | "
            f"缺口: {miss} ({r['job_id']})"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
