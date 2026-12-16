#!/usr/bin/env python3
"""Batch scanning, detail auto-pairing, multi-batch pool merging, and field-level diffing."""

import json
import os
import re
from datetime import datetime

from .annotations import _normalize_annotation_item, load_annotations
from .constants import (
    DEFAULT_RESULT_DIR,
    DIFF_TRACKED_FIELDS,
    NONE_DETAIL_SENTINEL,
    SIDECAR_FILENAMES,
    _format_mtime,
    _is_safe_json_filename,
    _parse_snapshot_dt,
    _read_json_safe,
    resolve_safe_json_path,
)
from .domains import evaluate_dataset_domains
from .matcher import evaluate_dataset_matches
from .signals import build_history_stats, evaluate_dataset_signals


def _extract_job_ids(records):
    ids = set()
    for item in records:
        if not isinstance(item, dict):
            continue
        jid = str(item.get("job_id") or "").strip()
        if jid:
            ids.add(jid)
    return ids


def _extract_ts_from_jobs_name(filename):
    match = re.match(r"^boss_jobs_(\d{8}_\d{4})\.json$", filename)
    return match.group(1) if match else None


def suggest_detail_file(jobs_filename, jobs_ids, details_entries):
    """Pick the best matching details file for a jobs file."""
    if not details_entries:
        return ""
    by_name = {entry["filename"]: entry for entry in details_entries}
    ts = _extract_ts_from_jobs_name(jobs_filename)
    if ts:
        for candidate in (f"boss_details_{ts}_all.json", f"boss_details_{ts}.json"):
            if candidate in by_name:
                return candidate

    if jobs_ids:
        best_name = ""
        best_score = (0, 0, 0.0)
        for entry in details_entries:
            overlap = len(jobs_ids & entry["_job_ids"])
            if overlap <= 0:
                continue
            score = (overlap, entry["count"], entry["mtime"])
            if score > best_score:
                best_score = score
                best_name = entry["filename"]
        if best_name:
            return best_name

    return ""


def scan_result_directory(result_dir=DEFAULT_RESULT_DIR):
    """Scan result_dir for boss job list and detail JSON files."""
    expanded = os.path.abspath(os.path.expanduser(result_dir))
    jobs_files = []
    details_files = []

    if not os.path.isdir(expanded):
        return {
            "result_dir": expanded,
            "exists": False,
            "jobs_files": [],
            "details_files": [],
        }

    try:
        names = sorted(os.listdir(expanded))
    except OSError:
        names = []

    jobs_id_map = {}

    for name in names:
        if name in SIDECAR_FILENAMES or not _is_safe_json_filename(name):
            continue
        path = os.path.join(expanded, name)
        if not os.path.isfile(path):
            continue
        try:
            stat = os.stat(path)
            payload = _read_json_safe(path)
        except (OSError, json.JSONDecodeError, ValueError):
            continue

        if isinstance(payload, dict) and isinstance(payload.get("jobs"), list):
            jobs_list = payload["jobs"]
            job_ids = _extract_job_ids(jobs_list)
            jobs_id_map[name] = job_ids
            jobs_files.append({
                "filename": name,
                "keyword": str(payload.get("keyword") or ""),
                "city": str(payload.get("city") or ""),
                "scraped_at": str(payload.get("scraped_at") or ""),
                "filters": payload.get("filters") if isinstance(payload.get("filters"), dict) else {},
                "filter_desc": payload.get("filter_desc") if isinstance(payload.get("filter_desc"), list) else [],
                "company_filter": str(payload.get("company_filter") or ""),
                "count": len(jobs_list),
                "size_bytes": stat.st_size,
                "mtime": stat.st_mtime,
                "mtime_text": _format_mtime(stat.st_mtime),
            })
        elif isinstance(payload, list):
            detail_ids = _extract_job_ids(payload)
            details_files.append({
                "filename": name,
                "count": len(payload),
                "is_refresh": name.startswith("boss_details_refresh_"),
                "size_bytes": stat.st_size,
                "mtime": stat.st_mtime,
                "mtime_text": _format_mtime(stat.st_mtime),
                "_job_ids": detail_ids,
            })

    jobs_files.sort(key=lambda item: (item["mtime"], item["filename"]), reverse=True)
    details_files.sort(key=lambda item: (item["mtime"], item["filename"]), reverse=True)

    for idx, entry in enumerate(jobs_files):
        entry["suggested_details"] = suggest_detail_file(
            entry["filename"],
            jobs_id_map.get(entry["filename"], set()),
            details_files,
        )
        entry["suggested_compare"] = _suggest_compare_file(entry, jobs_files, idx)

    public_details = [
        {k: v for k, v in entry.items() if not k.startswith("_")}
        for entry in details_files
    ]

    return {
        "result_dir": expanded,
        "exists": True,
        "jobs_files": jobs_files,
        "details_files": public_details,
    }


def _suggest_compare_file(current_entry, jobs_files, current_idx):
    """Find the most recent earlier batch with matching keyword+city for single-batch diff."""
    cur_kw = str(current_entry.get("keyword") or "").strip().lower()
    cur_city = str(current_entry.get("city") or "").strip().lower()
    if not cur_kw and not cur_city:
        return ""
    cur_dt = _parse_snapshot_dt(current_entry["filename"], current_entry.get("scraped_at", ""))
    best_name = ""
    best_sort = None
    for idx, other in enumerate(jobs_files):
        if idx == current_idx:
            continue
        if str(other.get("keyword") or "").strip().lower() != cur_kw:
            continue
        if str(other.get("city") or "").strip().lower() != cur_city:
            continue
        other_dt = _parse_snapshot_dt(other["filename"], other.get("scraped_at", ""))
        if cur_dt is not None and other_dt is not None:
            if other_dt >= cur_dt:
                continue
            cand_sort = (other_dt, other["filename"])
        elif other["mtime"] < current_entry["mtime"]:
            cand_sort = (datetime.fromtimestamp(other["mtime"]), other["filename"])
        else:
            continue
        if best_sort is None or cand_sort > best_sort:
            best_sort = cand_sort
            best_name = other["filename"]
    return best_name


def _extract_jobs_and_meta(payload, filename):
    if isinstance(payload, dict) and isinstance(payload.get("jobs"), list):
        jobs_list = payload["jobs"]
        meta = {
            "keyword": payload.get("keyword", ""),
            "city": payload.get("city", ""),
            "filters": payload.get("filters", {}),
            "filter_desc": payload.get("filter_desc", []),
            "company_filter": payload.get("company_filter", ""),
            "merged_from": payload.get("merged_from", ""),
            "scraped_at": payload.get("scraped_at", ""),
            "total": payload.get("total", len(jobs_list)),
        }
        return jobs_list, meta
    if isinstance(payload, list):
        return payload, {"keyword": "", "city": "", "filters": {}, "filter_desc": [], "total": len(payload)}
    raise ValueError(f"列表文件格式无效: {filename}")


def _job_identity_key(record, fallback_idx=None):
    if not isinstance(record, dict):
        return f"__idx_{fallback_idx}" if fallback_idx is not None else ""
    jid = str(record.get("job_id") or "").strip()
    if jid:
        return jid
    link = str(record.get("job_link") or record.get("link") or "").strip()
    if link:
        return link
    return f"__idx_{fallback_idx}" if fallback_idx is not None else ""


def _snapshot_sort_key(filename, scraped_at="", path=None):
    dt = _parse_snapshot_dt(filename, scraped_at)
    if dt is not None:
        return (dt, filename)
    if path and os.path.isfile(path):
        try:
            return (datetime.fromtimestamp(os.path.getmtime(path)), filename)
        except OSError:
            pass
    return (datetime.min, filename)


def _parse_exact_dt(filename="", scraped_at="", path=None):
    """解析精确抓取时间，优先保留秒级 ISO scraped_at，依次回退文件名时间戳与文件 mtime。"""
    if scraped_at:
        try:
            return datetime.fromisoformat(str(scraped_at).strip().replace("Z", "+00:00")).replace(tzinfo=None)
        except ValueError:
            pass
    if filename:
        dt = _parse_snapshot_dt(filename, "")
        if dt is not None:
            return dt
    if path and os.path.isfile(path):
        try:
            return datetime.fromtimestamp(os.path.getmtime(path))
        except OSError:
            pass
    return None


def _resolve_job_record_dt(job_rec, fallback_dt):
    """Resolve per-job capture timestamp, preferring item-level saved_at for cumulative batches (e.g. extension)."""
    if isinstance(job_rec, dict):
        saved_raw = str(job_rec.get("saved_at") or "").strip()
        if saved_raw:
            saved_dt = _parse_exact_dt("", saved_raw)
            if saved_dt is not None:
                return saved_dt
    return fallback_dt


def _resolve_latest_scraped_info(batch_dt, batch_fname, detail_rec, detail_fname, resolved_dir, job_rec=None):
    """聚合单条岗位在列表批次、详情文件与定点刷新中的最新抓取时间与来源说明。"""
    candidates = []
    has_item_saved_at = isinstance(job_rec, dict) and bool(str(job_rec.get("saved_at") or "").strip())
    effective_batch_dt = _resolve_job_record_dt(job_rec, batch_dt)
    if effective_batch_dt is not None:
        batch_src_label = "插件收藏" if has_item_saved_at else "列表批次"
        candidates.append((effective_batch_dt, 0, batch_src_label, batch_fname or ""))

    detail_rec = detail_rec if isinstance(detail_rec, dict) else {}
    refreshed_raw = str(detail_rec.get("refreshed_at") or "").strip()
    if refreshed_raw:
        ref_dt = _parse_exact_dt("", refreshed_raw)
        if ref_dt is not None:
            ref_label = "插件收藏" if detail_fname == "boss_details_extension_saved.json" else "定点刷新"
            candidates.append((ref_dt, 2, ref_label, detail_fname or ref_label))
    elif detail_fname and detail_fname != "boss_details_extension_saved.json":
        detail_path = os.path.join(resolved_dir, detail_fname) if resolved_dir else None
        det_dt = _parse_exact_dt(detail_fname, detail_rec.get("scraped_at", ""), path=detail_path)
        if det_dt is not None:
            if str(detail_fname).startswith("boss_details_refresh_"):
                candidates.append((det_dt, 2, "定点刷新", detail_fname))
            else:
                candidates.append((det_dt, 1, "详情文件", detail_fname))

    if not candidates:
        return {
            "latest_scraped_at": "",
            "latest_scraped_ts": "",
            "latest_scraped_source": "",
            "latest_scraped_file": "",
        }
    best_dt, _prio, src_label, src_file = max(candidates, key=lambda item: (item[0], item[1]))
    return {
        "latest_scraped_at": best_dt.strftime("%Y-%m-%d %H:%M"),
        "latest_scraped_ts": best_dt.strftime("%Y-%m-%dT%H:%M:%S"),
        "latest_scraped_source": src_label,
        "latest_scraped_file": src_file,
    }


def _overlay_detail_lists(ordered_detail_sources):
    """Overlay detail lists oldest -> newest, returning (merged_list, latest_by_key, prev_by_key, latest_source_by_key)."""
    latest_by_key = {}
    prev_by_key = {}
    latest_source_by_key = {}
    for fname, records in ordered_detail_sources:
        for d in records:
            if not isinstance(d, dict):
                continue
            key = _job_identity_key(d)
            if not key:
                continue
            if key in latest_by_key:
                prev_rec = latest_by_key[key]
                # 仅在关键字段变化时保留上一个不同详情快照，避免同内容覆盖丢失变化轨迹
                if (
                    str(prev_rec.get("jd") or "").strip() != str(d.get("jd") or "").strip()
                    or str(prev_rec.get("boss_active_status") or "").strip() != str(d.get("boss_active_status") or "").strip()
                    or str(prev_rec.get("job_status") or "open").strip() != str(d.get("job_status") or "open").strip()
                ):
                    prev_by_key[key] = prev_rec
            latest_by_key[key] = d
            latest_source_by_key[key] = fname
    return list(latest_by_key.values()), latest_by_key, prev_by_key, latest_source_by_key


def _normalize_jd_for_diff(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _compute_record_changes(old_job, old_detail, new_job, new_detail):
    changes = []
    old_job = old_job or {}
    old_detail = old_detail or {}
    new_job = new_job or {}
    new_detail = new_detail or {}

    for field, label in DIFF_TRACKED_FIELDS:
        if field == "boss_active_status":
            old_val = str(old_detail.get(field) or old_job.get(field) or "").strip()
            new_val = str(new_detail.get(field) or new_job.get(field) or "").strip()
        elif field == "job_status":
            old_val = str(old_detail.get("job_status") or "open").strip()
            new_val = str(new_detail.get("job_status") or "open").strip()
        else:
            old_val = str(old_job.get(field) or old_detail.get(field) or "").strip()
            new_val = str(new_job.get(field) or new_detail.get(field) or "").strip()
        if old_val != new_val and (old_val or new_val):
            changes.append({"field": field, "label": label, "old": old_val or "-", "new": new_val or "-"})

    old_jd = str(old_detail.get("jd") or "").strip()
    new_jd = str(new_detail.get("jd") or "").strip()
    if old_jd and new_jd and _normalize_jd_for_diff(old_jd) != _normalize_jd_for_diff(new_jd):
        changes.append({
            "field": "jd",
            "label": "职位描述",
            "old": f"{len(old_jd)} 字",
            "new": f"{len(new_jd)} 字（内容已更新）",
        })
    return changes


def _load_details_for_mode(
    resolved_dir,
    catalog,
    jobs_files,
    target_keys,
    details_filename=None,
    mode="single",
):
    """Load detail records (supporting refresh overlay and pool merge)."""
    if mode == "single" and details_filename == NONE_DETAIL_SENTINEL:
        return "", [], {}, {}, {}

    refresh_entries = [
        entry for entry in catalog.get("details_files", [])
        if entry["filename"].startswith("boss_details_refresh_")
    ]

    def _read_detail_file(fname):
        dpath = resolve_safe_json_path(resolved_dir, fname)
        loaded = _read_json_safe(dpath)
        if not isinstance(loaded, list):
            raise ValueError(f"详情文件必须是 JSON 数组: {fname}")
        return loaded

    def _filter_to_targets(records):
        if not target_keys:
            return records
        return [d for d in records if isinstance(d, dict) and _job_identity_key(d) in target_keys]

    if mode == "single":
        primary_name = ""
        if details_filename:
            primary_name = details_filename
        else:
            primary_name = next(
                (item.get("suggested_details", "") for item in catalog["jobs_files"] if item["filename"] == jobs_files[0]),
                "",
            )
        sources = []
        primary_mtime = 0.0
        if primary_name:
            primary_records = _read_detail_file(primary_name)
            sources.append((primary_name, primary_records))
            primary_mtime = next(
                (e["mtime"] for e in catalog.get("details_files", []) if e["filename"] == primary_name),
                0.0,
            )

        # 叠加比主详情更新的定点刷新文件（仅保留命中当前批次岗位的记录）
        newer_refreshes = [
            e for e in refresh_entries
            if e["filename"] != primary_name and (not primary_name or e["mtime"] >= primary_mtime)
        ]
        newer_refreshes.sort(key=lambda e: _snapshot_sort_key(e["filename"], path=os.path.join(resolved_dir, e["filename"])))
        for ref_entry in newer_refreshes:
            try:
                ref_records = _filter_to_targets(_read_detail_file(ref_entry["filename"]))
            except (OSError, json.JSONDecodeError, ValueError):
                continue
            if ref_records:
                sources.append((ref_entry["filename"], ref_records))

        if not sources:
            return "", [], {}, {}, {}
        merged_list, latest_by_key, prev_by_key, latest_source_by_key = _overlay_detail_lists(sources)
        return primary_name or sources[-1][0], merged_list, latest_by_key, prev_by_key, latest_source_by_key

    # 多批次合并池模式：收集全部与目标岗位有交集的详情文件并按时间由旧到新叠加
    detail_entries = list(catalog.get("details_files", []))
    detail_entries.sort(key=lambda e: _snapshot_sort_key(e["filename"], path=os.path.join(resolved_dir, e["filename"])))
    sources = []
    for entry in detail_entries:
        try:
            records = _read_detail_file(entry["filename"])
        except (OSError, json.JSONDecodeError, ValueError):
            continue
        matched = _filter_to_targets(records)
        if matched:
            sources.append((entry["filename"], matched))

    if not sources:
        return "", [], {}, {}, {}
    merged_list, latest_by_key, prev_by_key, latest_source_by_key = _overlay_detail_lists(sources)
    label = f"自动合并 {len(sources)} 份详情" if len(sources) > 1 else sources[0][0]
    return label, merged_list, latest_by_key, prev_by_key, latest_source_by_key


def load_dataset(result_dir, jobs_filename=None, details_filename=None, compare_filename=None, mode_override=None):
    """Load single or multi-batch job lists, merged details, signals, annotations, and diff."""
    catalog = scan_result_directory(result_dir)
    resolved_dir = catalog["result_dir"]
    annotations = load_annotations(resolved_dir)["items"]

    if not jobs_filename:
        if not catalog["jobs_files"]:
            return {
                "result_dir": resolved_dir,
                "mode": "pool" if mode_override == "pool" else "single",
                "jobs_file": "",
                "jobs_files": [],
                "details_file": "",
                "compare_file": "",
                "meta": {},
                "jobs": [],
                "details": [],
                "signals": {},
                "annotations": annotations,
                "diff": {},
                "missing_jobs": [],
            }
        selected_jobs_files = [catalog["jobs_files"][0]["filename"]]
    else:
        selected_jobs_files = [part.strip() for part in str(jobs_filename).split(",") if part.strip()]
        if not selected_jobs_files:
            raise ValueError("未指定有效的列表文件名")

    # 对每个文件名做安全路径校验，同时保序去重
    dedup_files = []
    seen_fnames = set()
    loaded_batches = []
    for fname in selected_jobs_files:
        if fname in seen_fnames:
            continue
        seen_fnames.add(fname)
        jpath = resolve_safe_json_path(resolved_dir, fname)
        jpayload = _read_json_safe(jpath)
        jlist, jmeta = _extract_jobs_and_meta(jpayload, fname)
        dt_key = _snapshot_sort_key(fname, jmeta.get("scraped_at", ""), path=jpath)
        exact_dt = _parse_exact_dt(fname, jmeta.get("scraped_at", ""), path=jpath)
        loaded_batches.append({
            "filename": fname,
            "path": jpath,
            "jobs": jlist,
            "meta": jmeta,
            "sort_key": dt_key,
            "exact_dt": exact_dt,
            "dt_text": dt_key[0].strftime("%Y-%m-%d %H:%M") if dt_key[0] != datetime.min else "",
        })
        dedup_files.append(fname)

    mode = "pool" if (mode_override == "pool" or len(loaded_batches) > 1) else "single"

    if mode == "single":
        batch = loaded_batches[0]
        jobs_list = batch["jobs"]
        meta = batch["meta"]
        target_keys = {_job_identity_key(j, idx) for idx, j in enumerate(jobs_list) if isinstance(j, dict)}
        selected_details_file, details_list, latest_detail_map, prev_detail_map, latest_detail_src_map = _load_details_for_mode(
            resolved_dir,
            catalog,
            [batch["filename"]],
            target_keys,
            details_filename=details_filename,
            mode="single",
        )

        resolved_compare = ""
        if compare_filename == NONE_DETAIL_SENTINEL:
            resolved_compare = ""
        elif compare_filename:
            if compare_filename != batch["filename"]:
                resolved_compare = compare_filename
        else:
            resolved_compare = next(
                (item.get("suggested_compare", "") for item in catalog["jobs_files"] if item["filename"] == batch["filename"]),
                "",
            )

        compare_job_map = {}
        compare_detail_map = {}
        compare_meta = {}
        if resolved_compare:
            cpath = resolve_safe_json_path(resolved_dir, resolved_compare)
            cpayload = _read_json_safe(cpath)
            cjobs, compare_meta = _extract_jobs_and_meta(cpayload, resolved_compare)
            for idx, cj in enumerate(cjobs):
                if isinstance(cj, dict):
                    compare_job_map[_job_identity_key(cj, idx)] = cj
            cmp_det_name = next(
                (item.get("suggested_details", "") for item in catalog["jobs_files"] if item["filename"] == resolved_compare),
                "",
            )
            if cmp_det_name:
                try:
                    cd_records = _read_json_safe(resolve_safe_json_path(resolved_dir, cmp_det_name))
                    if isinstance(cd_records, list):
                        for cd in cd_records:
                            if isinstance(cd, dict):
                                ck = _job_identity_key(cd)
                                if ck:
                                    compare_detail_map[ck] = cd
                except (OSError, json.JSONDecodeError, ValueError):
                    pass

        diff_map = {}
        for idx, job in enumerate(jobs_list):
            if not isinstance(job, dict):
                continue
            key = _job_identity_key(job, idx)
            cur_det = latest_detail_map.get(key) or {}
            prev_det = prev_detail_map.get(key) or compare_detail_map.get(key) or {}
            old_job = compare_job_map.get(key)
            changes = []
            if old_job is not None or key in prev_detail_map:
                changes = _compute_record_changes(old_job or job, prev_det, job, cur_det)

            if str(cur_det.get("job_status") or "").strip() == "closed":
                change_type = "CLOSED"
            elif resolved_compare and old_job is None:
                change_type = "ADDED"
            elif changes:
                change_type = "UPDATED"
            else:
                change_type = "UNCHANGED"

            item_dt = _resolve_job_record_dt(job, batch["exact_dt"])
            item_dt_text = item_dt.strftime("%Y-%m-%d %H:%M") if item_dt is not None else batch["dt_text"]

            scraped_info = _resolve_latest_scraped_info(
                item_dt,
                batch["filename"],
                cur_det,
                latest_detail_src_map.get(key, ""),
                resolved_dir,
                job_rec=job,
            )

            diff_map[key] = {
                "change_type": change_type,
                "changes": changes,
                "close_reason": str(cur_det.get("close_reason") or ""),
                "refreshed_at": str(cur_det.get("refreshed_at") or ""),
                **scraped_info,
                "merge_meta": {
                    "source_files": [batch["filename"]],
                    "source_keywords": [meta["keyword"]] if meta.get("keyword") else [],
                    "first_seen_at": item_dt_text,
                    "last_seen_at": item_dt_text,
                    "seen_count": 1,
                    "latest_file": batch["filename"],
                },
            }

        missing_jobs = []
        same_condition = (
            bool(resolved_compare)
            and str(meta.get("keyword") or "").strip().lower() == str(compare_meta.get("keyword") or "").strip().lower()
            and str(meta.get("city") or "").strip().lower() == str(compare_meta.get("city") or "").strip().lower()
            and str(meta.get("company_filter") or "").strip().lower() == str(compare_meta.get("company_filter") or "").strip().lower()
            and (meta.get("filters") or {}) == (compare_meta.get("filters") or {})
        )
        if same_condition:
            for ckey, cjob in compare_job_map.items():
                if ckey in target_keys:
                    continue
                ann = _normalize_annotation_item(annotations.get(ckey))
                missing_jobs.append({
                    "job_id": str(cjob.get("job_id") or ""),
                    "title": str(cjob.get("title") or ""),
                    "boss_name": str(cjob.get("boss_name") or ""),
                    "salary": str(cjob.get("salary") or ""),
                    "location": str(cjob.get("location") or ""),
                    "job_link": str(cjob.get("job_link") or ""),
                    "starred": ann["starred"],
                    "status": ann["status"],
                    "note": ann["note"],
                })

        history_stats = build_history_stats(
            resolved_dir,
            current_jobs_file=batch["filename"],
            keyword=meta.get("keyword", ""),
            city=meta.get("city", ""),
            current_jobs=jobs_list,
            current_scraped_at=meta.get("scraped_at", ""),
        )
        signals = evaluate_dataset_signals(jobs_list, details_list, history_stats=history_stats)
        domains = evaluate_dataset_domains(jobs_list, details_list)
        matches = evaluate_dataset_matches(
            jobs_list,
            details_list,
            domains=domains,
            annotations=annotations,
        )

        return {
            "result_dir": resolved_dir,
            "mode": "single",
            "jobs_file": batch["filename"],
            "jobs_files": [batch["filename"]],
            "details_file": selected_details_file,
            "compare_file": resolved_compare,
            "meta": meta,
            "jobs": jobs_list,
            "details": details_list,
            "signals": signals,
            "domains": domains,
            "matches": matches,
            "annotations": annotations,
            "diff": diff_map,
            "missing_jobs": missing_jobs,
        }

    # 多批次合并池模式：按时间由旧到新叠加，最新批次字段覆盖旧批次
    loaded_batches.sort(key=lambda b: b["sort_key"])
    merged_by_key = {}
    history_per_key = {}
    all_keywords = []
    seen_kw = set()
    all_cities = []
    seen_city = set()

    for b in loaded_batches:
        kw = str(b["meta"].get("keyword") or "").strip()
        city = str(b["meta"].get("city") or "").strip()
        if kw and kw not in seen_kw:
            seen_kw.add(kw)
            all_keywords.append(kw)
        if city and city not in seen_city:
            seen_city.add(city)
            all_cities.append(city)
        for idx, job in enumerate(b["jobs"]):
            if not isinstance(job, dict):
                continue
            key = _job_identity_key(job, idx)
            merged_by_key[key] = job
            item_dt = _resolve_job_record_dt(job, b["exact_dt"])
            item_dt_text = item_dt.strftime("%Y-%m-%d %H:%M") if item_dt is not None else b["dt_text"]
            history_per_key.setdefault(key, []).append({
                "filename": b["filename"],
                "keyword": kw,
                "dt_text": item_dt_text,
                "exact_dt": item_dt,
                "job": job,
            })

    jobs_list = list(merged_by_key.values())
    target_keys = set(merged_by_key.keys())
    selected_details_file, details_list, latest_detail_map, prev_detail_map, latest_detail_src_map = _load_details_for_mode(
        resolved_dir,
        catalog,
        [b["filename"] for b in loaded_batches],
        target_keys,
        details_filename=details_filename,
        mode="pool",
    )

    # V1.3.1: 合并池选中 >= 2 批时，仅在最新批次首次出现的岗位判定为 ADDED
    latest_batch_filename = loaded_batches[-1]["filename"] if len(loaded_batches) >= 2 else ""
    earlier_keys = set()
    if len(loaded_batches) >= 2:
        for b in loaded_batches[:-1]:
            for idx, job in enumerate(b["jobs"]):
                if isinstance(job, dict):
                    earlier_keys.add(_job_identity_key(job, idx))

    diff_map = {}
    for key, cur_job in merged_by_key.items():
        hist = history_per_key.get(key, [])
        src_files = []
        src_kws = []
        seen_sf = set()
        seen_sk = set()
        for h in hist:
            if h["filename"] not in seen_sf:
                seen_sf.add(h["filename"])
                src_files.append(h["filename"])
            if h["keyword"] and h["keyword"] not in seen_sk:
                seen_sk.add(h["keyword"])
                src_kws.append(h["keyword"])

        cur_det = latest_detail_map.get(key) or {}
        prev_det = prev_detail_map.get(key) or {}
        old_job = hist[-2]["job"] if len(hist) >= 2 else None
        changes = []
        if old_job is not None or key in prev_detail_map:
            changes = _compute_record_changes(old_job or cur_job, prev_det, cur_job, cur_det)

        is_newly_added_in_pool = (
            bool(latest_batch_filename)
            and bool(hist)
            and hist[-1]["filename"] == latest_batch_filename
            and key not in earlier_keys
        )

        if str(cur_det.get("job_status") or "").strip() == "closed":
            change_type = "CLOSED"
        elif changes:
            change_type = "UPDATED"
        elif is_newly_added_in_pool:
            change_type = "ADDED"
        else:
            change_type = "UNCHANGED"

        latest_hist = max(
            hist,
            key=lambda h: (h["exact_dt"] is not None, h["exact_dt"] or datetime.min),
        ) if hist else None
        scraped_info = _resolve_latest_scraped_info(
            latest_hist["exact_dt"] if latest_hist else None,
            latest_hist["filename"] if latest_hist else "",
            cur_det,
            latest_detail_src_map.get(key, ""),
            resolved_dir,
            job_rec=latest_hist["job"] if latest_hist else cur_job,
        )

        diff_map[key] = {
            "change_type": change_type,
            "changes": changes,
            "close_reason": str(cur_det.get("close_reason") or ""),
            "refreshed_at": str(cur_det.get("refreshed_at") or ""),
            **scraped_info,
            "merge_meta": {
                "source_files": src_files,
                "source_keywords": src_kws,
                "first_seen_at": hist[0]["dt_text"] if hist else "",
                "last_seen_at": hist[-1]["dt_text"] if hist else "",
                "seen_count": len(src_files),
                "latest_file": hist[-1]["filename"] if hist else "",
            },
        }

    meta = {
        "keyword": " / ".join(all_keywords) if all_keywords else "多批次合并池",
        "city": " / ".join(all_cities),
        "filters": {},
        "filter_desc": [f"合并 {len(loaded_batches)} 批"],
        "company_filter": "",
        "scraped_at": loaded_batches[-1]["meta"].get("scraped_at", ""),
        "total": len(jobs_list),
    }

    # 池模式下聚合历史统计（避免跨关键词丢失历史span）
    history_stats = {}
    for key, hist in history_per_key.items():
        if len(hist) < 2:
            continue
        dts = [h["dt_text"] for h in hist if h["dt_text"]]
        span_days = 0
        if len(dts) >= 2:
            try:
                d0 = datetime.strptime(dts[0][:10], "%Y-%m-%d").date()
                d1 = datetime.strptime(dts[-1][:10], "%Y-%m-%d").date()
                span_days = max(0, (d1 - d0).days)
            except ValueError:
                span_days = 0
        salaries = {str(h["job"].get("salary") or "").strip() for h in hist if str(h["job"].get("salary") or "").strip()}
        jid = str(merged_by_key[key].get("job_id") or "").strip()
        if jid:
            history_stats[jid] = {
                "history_runs": len(hist),
                "history_span_days": span_days,
                "first_seen_at": dts[0][:10] if dts else "",
                "salary_changed_in_history": len(salaries) > 1,
            }

    signals = evaluate_dataset_signals(jobs_list, details_list, history_stats=history_stats)
    domains = evaluate_dataset_domains(jobs_list, details_list)
    matches = evaluate_dataset_matches(
        jobs_list,
        details_list,
        domains=domains,
        annotations=annotations,
    )

    return {
        "result_dir": resolved_dir,
        "mode": "pool",
        "jobs_file": ",".join(b["filename"] for b in loaded_batches),
        "jobs_files": [b["filename"] for b in loaded_batches],
        "details_file": selected_details_file,
        "compare_file": "",
        "meta": meta,
        "jobs": jobs_list,
        "details": details_list,
        "signals": signals,
        "domains": domains,
        "matches": matches,
        "annotations": annotations,
        "diff": diff_map,
        "missing_jobs": [],
    }

