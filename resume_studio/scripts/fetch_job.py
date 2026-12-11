#!/usr/bin/env python3
"""Fetch aggregated job snapshots and annotations by job_id or starred status."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

DEFAULT_RESULT_DIR = Path(os.path.expanduser("~/.boss-zhipin-scraper/job-result"))

INVISIBLE_CHAR_RE = re.compile(r"[\u200b-\u200f\ufeff\u202a-\u202e\u2060\x00-\x08\x0b\x0c\x0e-\x1f]")
INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(?:all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"system\s+prompt", re.IGNORECASE),
    re.compile(r"you\s+are\s+now\b", re.IGNORECASE),
    re.compile(r"忽略(?:以上|之前|所有)(?:规则|指令|要求)"),
    re.compile(r"无视(?:以上|之前)(?:规则|指令|要求)"),
    re.compile(r"直接(?:评为|给出)\s*[AS]\s*级"),
)
HEADHUNTER_ENTITY_RE = re.compile(
    r"(猎头|人才顾问|招聘顾问|寻访|Headhunter|猎聘顾问|科锐|瀚纳仕|任仕达)",
    re.IGNORECASE,
)
HEADHUNTER_JD_RE = re.compile(r"(代招|某知名|某大型|某上市|委托招聘)")


def sanitize_jd_text(raw_jd: str) -> tuple[str, dict[str, object]]:
    """Strip hidden zero-width/control characters and flag prompt-injection signals."""
    if not raw_jd:
        return "", {"stripped_invisible_chars": 0, "injection_signals": []}

    stripped_count = len(INVISIBLE_CHAR_RE.findall(raw_jd))
    cleaned = INVISIBLE_CHAR_RE.sub("", raw_jd)
    signals: list[str] = []
    for pat in INJECTION_PATTERNS:
        for m in pat.finditer(cleaned):
            snippet = cleaned[max(0, m.start() - 10) : min(len(cleaned), m.end() + 20)].replace("\n", " ").strip()
            if snippet and snippet not in signals:
                signals.append(snippet)

    return cleaned, {
        "stripped_invisible_chars": stripped_count,
        "injection_signals": signals,
    }


def detect_headhunter_hint(company: str, boss_title: str, jd_clean: str) -> bool:
    """Detect whether the job is likely posted by a headhunter/agency."""
    if HEADHUNTER_ENTITY_RE.search(company or "") or HEADHUNTER_ENTITY_RE.search(boss_title or ""):
        return True
    if HEADHUNTER_JD_RE.search(jd_clean or ""):
        return True
    return False


def _extract_ts_score(filename: str, mtime: float) -> tuple[int, str, float]:
    match = re.search(r"(\d{8}_\d{4})", filename)
    ts_str = match.group(1) if match else ""
    is_refresh = 1 if filename.startswith("boss_details_refresh_") else 0
    return (is_refresh, ts_str, mtime)


def _read_json(path: Path) -> object | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError):
        return None


def _normalize_annotation(raw: object) -> dict[str, object]:
    if not isinstance(raw, dict):
        return {"starred": False, "status": "待评估", "note": "", "updated_at": ""}
    return {
        "starred": bool(raw.get("starred", False)),
        "status": str(raw.get("status") or "待评估"),
        "note": str(raw.get("note") or ""),
        "updated_at": str(raw.get("updated_at") or ""),
    }


def load_aggregated_jobs(result_dir: Path = DEFAULT_RESULT_DIR) -> dict[str, dict[str, object]]:
    """Aggregate boss_jobs_*, boss_details_*, and job_annotations.json from oldest to newest."""
    result_dir = Path(result_dir)
    if not result_dir.is_dir():
        raise FileNotFoundError(f"岗位数据目录不存在: {result_dir}")

    jobs_files: list[tuple[tuple[int, str, float], Path]] = []
    details_files: list[tuple[tuple[int, str, float], Path]] = []

    for entry in result_dir.iterdir():
        if not entry.is_file() or entry.suffix.lower() != ".json":
            continue
        name = entry.name
        if name in ("job_annotations.json", "refresh_targets.json"):
            continue
        try:
            mtime = entry.stat().st_mtime
        except OSError:
            mtime = 0.0
        key = _extract_ts_score(name, mtime)
        if name.startswith("boss_jobs_"):
            jobs_files.append((key, entry))
        elif name.startswith("boss_details_"):
            details_files.append((key, entry))

    jobs_files.sort(key=lambda item: item[0])
    details_files.sort(key=lambda item: item[0])

    jobs_by_id: dict[str, dict[str, object]] = {}
    link_to_id: dict[str, str] = {}

    for _sort_key, path in jobs_files:
        payload = _read_json(path)
        if isinstance(payload, dict) and isinstance(payload.get("jobs"), list):
            items = payload["jobs"]
            file_scraped_at = str(payload.get("scraped_at") or "")
        elif isinstance(payload, list):
            items = payload
            file_scraped_at = ""
        else:
            continue

        for item in items:
            if not isinstance(item, dict):
                continue
            jid = str(item.get("job_id") or "").strip()
            if not jid:
                continue
            existing = jobs_by_id.get(jid, {})
            merged = dict(existing)
            for k, v in item.items():
                if v is not None and v != "":
                    merged[k] = v
                elif k not in merged:
                    merged[k] = v
            if not merged.get("scraped_at") and file_scraped_at:
                merged["scraped_at"] = file_scraped_at
            merged["source_jobs_file"] = path.name
            jobs_by_id[jid] = merged
            link = str(merged.get("job_link") or "").strip()
            if link:
                link_to_id[link] = jid

    details_by_id: dict[str, dict[str, object]] = {}
    for _sort_key, path in details_files:
        payload = _read_json(path)
        if not isinstance(payload, list):
            continue
        for item in payload:
            if not isinstance(item, dict):
                continue
            jid = str(item.get("job_id") or "").strip()
            link = str(item.get("job_link") or item.get("link") or "").strip()
            if not jid and link:
                jid = link_to_id.get(link, "")
            if not jid:
                continue
            existing = details_by_id.get(jid, {})
            merged = dict(existing)
            for k, v in item.items():
                if v is not None and v != "" and v != []:
                    merged[k] = v
                elif k not in merged:
                    merged[k] = v
            merged["source_details_file"] = path.name
            details_by_id[jid] = merged

    annotations_raw = _read_json(result_dir / "job_annotations.json")
    ann_items = annotations_raw.get("items", {}) if isinstance(annotations_raw, dict) else {}
    if not isinstance(ann_items, dict):
        ann_items = {}

    all_ids = set(jobs_by_id.keys()) | set(details_by_id.keys())
    aggregated: dict[str, dict[str, object]] = {}

    for jid in sorted(all_ids):
        j = jobs_by_id.get(jid, {})
        d = details_by_id.get(jid, {})
        link = str(j.get("job_link") or d.get("job_link") or d.get("link") or "").strip()
        raw_ann = ann_items.get(jid) or (ann_items.get(link) if link else None)
        welfare = j.get("welfare")
        if isinstance(welfare, list):
            welfare_str = "、".join(str(x) for x in welfare if x)
        else:
            welfare_str = str(welfare or "")

        raw_jd = str(d.get("jd") or "")
        jd_clean, jd_security = sanitize_jd_text(raw_jd)
        company_str = str(j.get("boss_name") or d.get("company") or "")
        boss_title_str = str(j.get("boss_title") or "")
        is_headhunter = detect_headhunter_hint(company_str, boss_title_str, jd_clean)

        aggregated[jid] = {
            "job_id": jid,
            "title": str(j.get("title") or d.get("title") or ""),
            "company": company_str,
            "salary": str(j.get("salary") or d.get("salary") or ""),
            "salary_source": str(j.get("salary_source") or d.get("salary_source") or ""),
            "location": str(j.get("location") or d.get("location") or ""),
            "tags": str(d.get("tags_list") or j.get("tags") or ""),
            "boss_active_status": str(d.get("boss_active_status") or j.get("boss_active_status") or ""),
            "company_scale": str(j.get("company_scale") or ""),
            "company_stage": str(j.get("company_stage") or ""),
            "company_industry": str(j.get("company_industry") or ""),
            "boss_title": boss_title_str,
            "welfare": welfare_str,
            "skill_tags": d.get("skill_tags") if isinstance(d.get("skill_tags"), list) else [],
            "jd": raw_jd,
            "jd_clean": jd_clean,
            "jd_security": jd_security,
            "is_headhunter_hint": is_headhunter,
            "job_status": str(d.get("job_status") or j.get("job_status") or "open"),
            "job_link": link,
            "scraped_at": str(j.get("scraped_at") or ""),
            "refreshed_at": str(d.get("refreshed_at") or ""),
            "source_jobs_file": str(j.get("source_jobs_file") or ""),
            "source_details_file": str(d.get("source_details_file") or ""),
            "annotation": _normalize_annotation(raw_ann),
        }

    return aggregated


def query_jobs(
    aggregated: dict[str, dict[str, object]],
    *,
    job_ids: list[str] | None = None,
    starred: bool = False,
    status: str | None = None,
) -> tuple[list[dict[str, object]], list[str]]:
    """Filter aggregated jobs by job_ids or starred/status flags."""
    missing: list[str] = []
    results: list[dict[str, object]] = []

    if job_ids:
        for jid in job_ids:
            clean_id = jid.strip()
            if clean_id in aggregated:
                results.append(aggregated[clean_id])
            else:
                missing.append(clean_id)
    else:
        for record in aggregated.values():
            ann = record.get("annotation") or {}
            if starred and not ann.get("starred"):
                continue
            if status and ann.get("status") != status:
                continue
            results.append(record)

    results.sort(
        key=lambda r: (
            str(r.get("refreshed_at") or r.get("scraped_at") or ""),
            str(r.get("company") or ""),
        ),
        reverse=True,
    )
    return results, missing


def format_job_markdown(record: dict[str, object]) -> str:
    """Format a single job record as concise Markdown."""
    ann = record.get("annotation") or {}
    star_flag = "★ 已标星" if ann.get("starred") else "☆ 未标星"
    lines = [
        f"## {record.get('company')} — {record.get('title')} (`{record.get('job_id')}`)",
        "",
        f"- **薪资**：{record.get('salary') or '-'} | **地点**：{record.get('location') or '-'} | **活跃度**：{record.get('boss_active_status') or '-'}",
        f"- **要求**：{record.get('tags') or '-'} | **规模/阶段/行业**：{record.get('company_scale') or '-'} / {record.get('company_stage') or '-'} / {record.get('company_industry') or '-'}",
        f"- **技能标签**：{', '.join(record.get('skill_tags') or []) or '-'}",
        f"- **标注状态**：{star_flag} | {ann.get('status')} | **招聘状态**：{record.get('job_status')} | **猎头提示**：{'是' if record.get('is_headhunter_hint') else '否'}",
        f"- **原链接**：{record.get('job_link') or '-'}",
    ]
    sec = record.get("jd_security") or {}
    if isinstance(sec, dict) and (sec.get("stripped_invisible_chars") or sec.get("injection_signals")):
        lines.append(
            f"- **安全预警**：已清洗隐藏字符 {sec.get('stripped_invisible_chars', 0)} 个；"
            f"注入特征 {sec.get('injection_signals') or '无'}"
        )
    note = str(ann.get("note") or "").strip()
    if note:
        lines.extend(["", "### 人工备注", note])
    jd = str(record.get("jd_clean") or record.get("jd") or "").strip()
    lines.extend(["", "### 完整 JD", jd if jd else "_（暂无详情 JD，请先在 job_viewer 定点刷新详情）_"])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="离线提取 BOSS 直聘完整 JD 与人工备注。")
    parser.add_argument("job_ids", nargs="*", help="目标岗位 job_id（支持多个）")
    parser.add_argument("--starred", action="store_true", help="提取全部已标星岗位")
    parser.add_argument("--status", default=None, help="按标注处理状态过滤，如 已打招呼待回复 / 待投递 / 待评估 / 已投递 / 不考虑 / 岗位已关闭")
    parser.add_argument("--result-dir", default=str(DEFAULT_RESULT_DIR), help="job-result 目录路径")
    parser.add_argument("--format", choices=("json", "md", "both"), default="both", help="终端输出格式")
    parser.add_argument("--out", default=None, help="可选：将 JSON 快照写入指定文件（如 jd_snapshot.json）")
    args = parser.parse_args(argv)

    if not args.job_ids and not args.starred and not args.status:
        parser.error("请至少传入一个 job_id，或使用 --starred / --status 进行筛选。")

    try:
        aggregated = load_aggregated_jobs(Path(args.result_dir))
    except FileNotFoundError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    results, missing = query_jobs(
        aggregated,
        job_ids=args.job_ids,
        starred=args.starred,
        status=args.status,
    )

    for mid in missing:
        print(f"[WARN] 未在本地岗位库中找到 job_id: {mid}", file=sys.stderr)

    if not results:
        print("[ERROR] 未匹配到任何岗位记录。", file=sys.stderr)
        return 1

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_payload = results[0] if (args.job_ids and len(args.job_ids) == 1 and len(results) == 1) else {
            "count": len(results),
            "jobs": results,
        }
        out_path.write_text(json.dumps(out_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.format in ("md", "both"):
        for idx, rec in enumerate(results):
            if idx > 0:
                print("\n" + "=" * 60 + "\n")
            print(format_job_markdown(rec))

    if args.format == "json":
        payload = results[0] if (args.job_ids and len(args.job_ids) == 1 and len(results) == 1) else results
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif args.format == "both":
        print("\n--- JSON_SUMMARY ---")
        print(
            json.dumps(
                [
                    {
                        "job_id": r["job_id"],
                        "company": r["company"],
                        "title": r["title"],
                        "salary": r["salary"],
                        "starred": r["annotation"]["starred"],
                        "status": r["annotation"]["status"],
                        "has_jd": bool(r["jd"]),
                    }
                    for r in results
                ],
                ensure_ascii=False,
                indent=2,
            )
        )

    return 0


if __name__ == "__main__":
    sys.exit(main())
