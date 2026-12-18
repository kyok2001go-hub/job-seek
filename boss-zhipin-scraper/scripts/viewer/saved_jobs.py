#!/usr/bin/env python3
"""Fixed-batch persistence for jobs saved from the browser extension."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime
from typing import Any

from .annotations import load_annotations, update_annotation
from .constants import (
    DEFAULT_RESULT_DIR,
    EXTENSION_SAVED_DETAILS_FILENAME,
    EXTENSION_SAVED_JOBS_FILENAME,
    MAX_COMPANY_INTRO_LENGTH,
    PROCESS_STATUS_VALUES,
    SIDECAR_FILENAMES,
    _SAVED_JOBS_LOCK,
    _is_safe_json_filename,
    _read_json_safe,
)

_ENCRYPT_JOB_ID_RE = re.compile(r"/job_detail/([A-Za-z0-9~_-]+)\.html", re.I)
_PUA_CHAR_RE = re.compile(r"[\uE000-\uF8FF]")


def _clean_str(val: Any, max_len: int = 300) -> str:
    s = str(val or "").strip()
    return s[:max_len] if len(s) > max_len else s


def sanitize_plain_salary(val: Any) -> str:
    """Reject BOSS PUA font-encrypted salaries (e.g. '-K·薪') so garbled strings never persist."""
    s = _clean_str(val, 60)
    if not s or _PUA_CHAR_RE.search(s) or not any(ch.isdigit() for ch in s):
        return ""
    return s


def _normalize_skills(raw_skills: Any) -> list[str]:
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
            out.append(item[:40])
    return out[:30]


def _normalize_tags_list(raw_tags: Any) -> tuple[str, list[str]]:
    if isinstance(raw_tags, list):
        parts = [str(t or "").strip() for t in raw_tags if str(t or "").strip()]
    else:
        raw_s = str(raw_tags or "").strip()
        parts = [p.strip() for p in re.split(r"[|｜,，、]+", raw_s) if p.strip()]
    seen: set[str] = set()
    uniq: list[str] = []
    for p in parts:
        if p not in seen:
            seen.add(p)
            uniq.append(p[:40])
    return " | ".join(uniq), uniq


def derive_canonical_job_id(payload: dict[str, Any]) -> tuple[str, str, str]:
    """Derive (job_id, encrypt_job_id, canonical_job_link) matching boss_cdp_raw.py."""
    enc_id = _clean_str(payload.get("encrypt_job_id"), 128)
    raw_url = _clean_str(payload.get("job_url") or payload.get("job_link"), 500)

    if not enc_id and raw_url:
        m = _ENCRYPT_JOB_ID_RE.search(raw_url)
        if m:
            enc_id = m.group(1)

    if enc_id:
        canonical_link = f"https://www.zhipin.com/job_detail/{enc_id}.html"
        job_id = hashlib.md5(canonical_link.encode("utf-8")).hexdigest()[:16]
        return job_id, enc_id, canonical_link

    # Fallback for non-BOSS pages or manual paste
    explicit_id = _clean_str(payload.get("job_id"), 64)
    if explicit_id and re.fullmatch(r"[0-9a-fA-F]{16}", explicit_id):
        return explicit_id.lower(), "", raw_url

    title = _clean_str(payload.get("title"), 120)
    company = _clean_str(payload.get("company") or payload.get("boss_name"), 120)
    jd = str(payload.get("jd") or "").strip()
    key_material = raw_url or f"{company}|{title}|{jd[:80]}" or title or "adhoc_job"
    job_id = hashlib.md5(key_material.encode("utf-8")).hexdigest()[:16]
    return job_id, "", raw_url


def _write_json_atomic(path: str, payload: Any) -> None:
    parent = os.path.dirname(path)
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".ext_saved_", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    except OSError:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def _merge_non_empty(old_rec: dict[str, Any], new_rec: dict[str, Any]) -> dict[str, Any]:
    """Merge new_rec into old_rec without overwriting existing non-empty fields with empty values."""
    merged = dict(old_rec)
    for k, v in new_rec.items():
        if isinstance(v, str):
            if v.strip():
                merged[k] = v
            elif k not in merged:
                merged[k] = v
        elif isinstance(v, list):
            if v:
                merged[k] = v
            elif k not in merged:
                merged[k] = v
        elif v is not None:
            merged[k] = v
        elif k not in merged:
            merged[k] = v
    return merged


def lookup_local_job_status(result_dir: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Check whether a job already exists in the extension saved batch or any local batch."""
    job_id, enc_id, canonical_link = derive_canonical_job_id(payload)
    expanded = os.path.abspath(os.path.expanduser(result_dir or DEFAULT_RESULT_DIR))
    in_extension_batch = False
    matched_files: list[str] = []
    saved_salary = ""

    if os.path.isdir(expanded):
        try:
            names = sorted(os.listdir(expanded))
        except OSError:
            names = []
        for name in names:
            if name in SIDECAR_FILENAMES or not _is_safe_json_filename(name):
                continue
            if not name.startswith("boss_jobs_"):
                continue
            full_path = os.path.join(expanded, name)
            if not os.path.isfile(full_path):
                continue
            try:
                data = _read_json_safe(full_path)
            except (OSError, json.JSONDecodeError, ValueError):
                continue
            jobs_list = data.get("jobs") if isinstance(data, dict) else None
            if not isinstance(jobs_list, list):
                continue
            for item in jobs_list:
                if not isinstance(item, dict):
                    continue
                item_id = str(item.get("job_id") or "").strip()
                item_link = str(item.get("job_link") or "").strip()
                if item_id == job_id or (canonical_link and item_link == canonical_link):
                    matched_files.append(name)
                    if name == EXTENSION_SAVED_JOBS_FILENAME:
                        in_extension_batch = True
                    cand_sal = sanitize_plain_salary(item.get("salary"))
                    if cand_sal and (not saved_salary or name == EXTENSION_SAVED_JOBS_FILENAME):
                        saved_salary = cand_sal
                    break

    ann_store = load_annotations(expanded)
    ann_items = ann_store.get("items") if isinstance(ann_store, dict) else {}
    ann = (ann_items or {}).get(job_id) or (canonical_link and (ann_items or {}).get(canonical_link)) or None

    # Look up saved company meta from extension details file so list pages can backfill
    saved_company_meta: dict[str, str] = {}
    ext_details_path = os.path.join(expanded, EXTENSION_SAVED_DETAILS_FILENAME)
    if os.path.isfile(ext_details_path):
        try:
            det_list = _read_json_safe(ext_details_path)
            if isinstance(det_list, list):
                for det in det_list:
                    if not isinstance(det, dict):
                        continue
                    det_id = str(det.get("job_id") or "").strip()
                    det_link = str(det.get("job_link") or det.get("link") or "").strip()
                    if det_id == job_id or (canonical_link and det_link == canonical_link):
                        saved_company_meta = {
                            "established_date": _clean_str(det.get("established_date"), 60),
                            "registered_capital": _clean_str(det.get("registered_capital"), 80),
                            "work_address": _clean_str(det.get("work_address"), 200),
                            "company_full_name": _clean_str(det.get("company_full_name"), 150),
                            "has_company_intro": bool(str(det.get("company_intro") or "").strip()),
                        }
                        break
        except (OSError, json.JSONDecodeError, ValueError):
            saved_company_meta = {}

    return {
        "job_id": job_id,
        "encrypt_job_id": enc_id,
        "job_link": canonical_link,
        "in_extension_batch": in_extension_batch,
        "in_any_local_batch": bool(matched_files),
        "matched_files": matched_files,
        "saved_salary": saved_salary,
        "saved_company_meta": saved_company_meta,
        "annotation": ann,
    }


def save_extension_job(result_dir: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Upsert a single job from the browser extension into the fixed local batch files."""
    if not isinstance(payload, dict):
        raise ValueError("请求体必须为 JSON 对象")

    jd_text = str(payload.get("jd") or "").strip()
    if not jd_text:
        raise ValueError("缺少岗位 JD 正文，无法保存")

    title = _clean_str(payload.get("title"), 120) or "未命名岗位"
    company = _clean_str(payload.get("company") or payload.get("boss_name"), 120)
    salary = sanitize_plain_salary(payload.get("salary"))
    location = _clean_str(payload.get("location"), 80)
    tags_str, job_labels = _normalize_tags_list(payload.get("tags"))
    boss_title = _clean_str(payload.get("boss_title"), 80)
    boss_active = _clean_str(payload.get("boss_active_status"), 40)
    company_scale = _clean_str(payload.get("company_scale"), 60)
    company_stage = _clean_str(payload.get("company_stage"), 60)
    company_industry = _clean_str(payload.get("company_industry") or payload.get("industry"), 80)
    company_link = _clean_str(payload.get("company_link"), 300)
    welfare = _clean_str(payload.get("welfare"), 300)
    company_intro = _clean_str(payload.get("company_intro"), MAX_COMPANY_INTRO_LENGTH)
    established_date = _clean_str(payload.get("established_date"), 60)
    registered_capital = _clean_str(payload.get("registered_capital"), 80)
    work_address = _clean_str(payload.get("work_address"), 200)
    company_full_name = _clean_str(payload.get("company_full_name"), 150)
    skills_list = _normalize_skills(payload.get("skills"))
    skills_str = " | ".join(skills_list)

    job_id, enc_id, canonical_link = derive_canonical_job_id(payload)
    now_iso = datetime.now().isoformat(timespec="seconds")

    new_job = {
        "job_id": job_id,
        "title": title,
        "salary": salary,
        "salary_source": "dom_plain" if salary else "",
        "location": location,
        "tags": tags_str,
        "boss_name": company,
        "boss_title": boss_title,
        "boss_active_status": boss_active,
        "company_scale": company_scale,
        "company_stage": company_stage,
        "company_industry": company_industry,
        "job_labels": job_labels,
        "skills": skills_str,
        "security_id": "",
        "lid": "",
        "encrypt_job_id": enc_id,
        "encrypt_boss_id": "",
        "encrypt_brand_id": "",
        "job_link": canonical_link,
        "company_link": company_link,
        "welfare": welfare,
        "is_new": False,
        "saved_at": now_iso,
    }

    new_detail = {
        "job_id": job_id,
        "title": title,
        "company": company,
        "salary": salary,
        "salary_source": "dom_plain" if salary else "",
        "location": location,
        "boss_active_status": boss_active,
        "tags_list": tags_str,
        "job_link": canonical_link,
        "link": canonical_link,
        "skill_tags": skills_list,
        "jd": jd_text,
        "company_intro": company_intro,
        "established_date": established_date,
        "registered_capital": registered_capital,
        "work_address": work_address,
        "company_full_name": company_full_name,
        "job_status": "open",
        "refreshed_at": now_iso,
    }

    expanded = os.path.abspath(os.path.expanduser(result_dir or DEFAULT_RESULT_DIR))
    jobs_path = os.path.join(expanded, EXTENSION_SAVED_JOBS_FILENAME)
    details_path = os.path.join(expanded, EXTENSION_SAVED_DETAILS_FILENAME)

    with _SAVED_JOBS_LOCK:
        # 1. Load & upsert jobs file
        existing_jobs_payload: dict[str, Any] = {}
        if os.path.isfile(jobs_path):
            try:
                loaded = _read_json_safe(jobs_path)
                if isinstance(loaded, dict):
                    existing_jobs_payload = loaded
            except (OSError, json.JSONDecodeError, ValueError):
                existing_jobs_payload = {}

        old_jobs = existing_jobs_payload.get("jobs")
        if not isinstance(old_jobs, list):
            old_jobs = []

        action = "created"
        next_jobs: list[dict[str, Any]] = []
        merged_job = new_job
        for item in old_jobs:
            if isinstance(item, dict) and str(item.get("job_id") or "").strip() == job_id:
                action = "updated"
                merged_job = _merge_non_empty(item, new_job)
                merged_job["saved_at"] = now_iso
            elif isinstance(item, dict):
                next_jobs.append(item)
        next_jobs.insert(0, merged_job)

        jobs_doc = {
            "keyword": "插件收藏",
            "city": "手动收录",
            "filters": {},
            "filter_desc": ["来源=浏览器插件单点收录"],
            "scraped_at": now_iso,
            "total": len(next_jobs),
            "jobs": next_jobs,
        }
        _write_json_atomic(jobs_path, jobs_doc)

        # 2. Load & upsert details file
        old_details: list[Any] = []
        if os.path.isfile(details_path):
            try:
                loaded_det = _read_json_safe(details_path)
                if isinstance(loaded_det, list):
                    old_details = loaded_det
            except (OSError, json.JSONDecodeError, ValueError):
                old_details = []

        next_details: list[dict[str, Any]] = []
        merged_detail = new_detail
        for det in old_details:
            if isinstance(det, dict) and str(det.get("job_id") or "").strip() == job_id:
                merged_detail = _merge_non_empty(det, new_detail)
                merged_detail["refreshed_at"] = now_iso
            elif isinstance(det, dict):
                next_details.append(det)
        next_details.insert(0, merged_detail)
        _write_json_atomic(details_path, next_details)

    # 3. Optional annotation update (starred / auto_star / status) without clobbering existing note/priority
    ann_patch: dict[str, Any] = {"key": job_id}
    should_update_ann = False
    if isinstance(payload.get("starred"), bool):
        ann_patch["starred"] = payload["starred"]
        should_update_ann = True
    elif payload.get("auto_star") is True:
        ann_patch["starred"] = True
        should_update_ann = True
    req_status = _clean_str(payload.get("status"), 20)
    if req_status and req_status in PROCESS_STATUS_VALUES:
        ann_patch["status"] = req_status
        should_update_ann = True

    ann_item = None
    if should_update_ann:
        ann_res = update_annotation(expanded, ann_patch)
        ann_item = ann_res.get("item")
    else:
        ann_store = load_annotations(expanded)
        ann_item = (ann_store.get("items") or {}).get(job_id)

    return {
        "ok": True,
        "action": action,
        "job_id": job_id,
        "encrypt_job_id": enc_id,
        "job_link": canonical_link,
        "jobs_file": EXTENSION_SAVED_JOBS_FILENAME,
        "details_file": EXTENSION_SAVED_DETAILS_FILENAME,
        "total_saved": len(next_jobs),
        "annotation": ann_item,
    }
