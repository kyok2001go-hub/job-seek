#!/usr/bin/env python3
"""Sidecar persistence for user annotations (star/priority/status/note) and refresh targets."""

import json
import os
import re
import sys
import tempfile
from datetime import datetime

from .constants import (
    ANNOTATIONS_FILENAME,
    APPLIED_TEMPLATE_VALUES,
    DEFAULT_PRIORITY,
    DEFAULT_PROCESS_STATUS,
    DEFAULT_RESULT_DIR,
    MAX_BATCH_ANNOTATION_KEYS,
    MAX_NOTE_LENGTH,
    MAX_REFRESH_TARGETS,
    PERSONA_OVERRIDE_VALUES,
    PRIORITY_VALUES,
    PROCESS_STATUS_VALUES,
    REFRESH_TARGETS_FILENAME,
    _ANNOTATIONS_LOCK,
    _REFRESH_TARGETS_LOCK,
    _read_json_safe,
)


def annotations_file_path(result_dir=DEFAULT_RESULT_DIR):
    """Return the sidecar annotation file path inside result_dir."""
    expanded = os.path.abspath(os.path.expanduser(result_dir))
    return os.path.join(expanded, ANNOTATIONS_FILENAME)


def _normalize_priority_value(raw_val):
    if raw_val is None:
        return DEFAULT_PRIORITY
    if isinstance(raw_val, bool):
        return DEFAULT_PRIORITY
    if isinstance(raw_val, int):
        s = str(raw_val)
        return s if s in ("1", "2", "3") else DEFAULT_PRIORITY
    if isinstance(raw_val, str):
        s = raw_val.strip()
        return s if s in PRIORITY_VALUES else DEFAULT_PRIORITY
    return DEFAULT_PRIORITY


def _normalize_annotation_item(raw):
    if not isinstance(raw, dict):
        return {
            "starred": False,
            "priority": DEFAULT_PRIORITY,
            "status": DEFAULT_PROCESS_STATUS,
            "note": "",
            "persona_override": "",
            "applied_template": "",
            "updated_at": "",
        }
    starred = bool(raw.get("starred", False))
    priority = _normalize_priority_value(raw.get("priority", DEFAULT_PRIORITY))
    status = raw.get("status", DEFAULT_PROCESS_STATUS)
    if status not in PROCESS_STATUS_VALUES:
        status = DEFAULT_PROCESS_STATUS
    note = raw.get("note", "")
    if not isinstance(note, str):
        note = ""
    if len(note) > MAX_NOTE_LENGTH:
        note = note[:MAX_NOTE_LENGTH]
    raw_po = str(raw.get("persona_override") or "").strip().upper()
    persona_override = raw_po if raw_po in PERSONA_OVERRIDE_VALUES else ""
    raw_at = str(raw.get("applied_template") or "").strip().upper()
    applied_template = raw_at if raw_at in APPLIED_TEMPLATE_VALUES else ""
    updated_at = str(raw.get("updated_at") or "")
    return {
        "starred": starred,
        "priority": priority,
        "status": status,
        "note": note,
        "persona_override": persona_override,
        "applied_template": applied_template,
        "updated_at": updated_at,
    }


def _is_default_annotation(item):
    return (
        not item.get("starred")
        and not item.get("priority")
        and item.get("status", DEFAULT_PROCESS_STATUS) == DEFAULT_PROCESS_STATUS
        and not item.get("note")
        and not item.get("persona_override")
        and not item.get("applied_template")
    )


def load_annotations(result_dir=DEFAULT_RESULT_DIR):
    """Load persisted user annotations (star/status/note) from sidecar JSON."""
    path = annotations_file_path(result_dir)
    empty_store = {"version": 1, "updated_at": "", "items": {}}
    if not os.path.isfile(path):
        return empty_store
    try:
        payload = _read_json_safe(path)
    except (OSError, json.JSONDecodeError, ValueError):
        return empty_store
    if not isinstance(payload, dict):
        return empty_store
    raw_items = payload.get("items")
    if not isinstance(raw_items, dict):
        raw_items = {}
    items = {}
    for k, v in raw_items.items():
        key = str(k or "").strip()
        if not key:
            continue
        norm = _normalize_annotation_item(v)
        if not _is_default_annotation(norm):
            items[key] = norm
    return {
        "version": 1,
        "updated_at": str(payload.get("updated_at") or ""),
        "items": items,
    }


def _atomic_write_json_file(path, payload):
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=parent,
            prefix=".tmp_ann_",
            suffix=".json",
            delete=False,
        ) as tf:
            tmp_path = tf.name
            json.dump(payload, tf, ensure_ascii=False, indent=2)
            tf.flush()
        os.replace(tmp_path, path)
    except BaseException:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def _extract_annotation_patch(payload):
    has_patch = False
    patch = {}
    if "starred" in payload:
        if not isinstance(payload["starred"], bool):
            raise ValueError("starred 必须是布尔值")
        patch["starred"] = payload["starred"]
        has_patch = True

    if "priority" in payload:
        raw_prio = payload["priority"]
        if isinstance(raw_prio, bool):
            raise ValueError("priority 必须是空或 1/2/3 之一")
        if raw_prio is None:
            prio_val = DEFAULT_PRIORITY
        elif isinstance(raw_prio, int):
            if raw_prio not in (1, 2, 3):
                raise ValueError("priority 必须是空或 1/2/3 之一")
            prio_val = str(raw_prio)
        elif isinstance(raw_prio, str):
            prio_val = raw_prio.strip()
            if prio_val not in PRIORITY_VALUES:
                raise ValueError("priority 必须是空或 1/2/3 之一")
        else:
            raise ValueError("priority 必须是空或 1/2/3 之一")
        patch["priority"] = prio_val
        has_patch = True

    if "status" in payload:
        status_val = payload["status"]
        if not isinstance(status_val, str) or status_val not in PROCESS_STATUS_VALUES:
            raise ValueError(f"status 必须是 {'/'.join(PROCESS_STATUS_VALUES)} 之一")
        patch["status"] = status_val
        has_patch = True

    if "note" in payload:
        note_val = payload["note"]
        if not isinstance(note_val, str):
            raise ValueError("note 必须是字符串")
        if len(note_val) > MAX_NOTE_LENGTH:
            raise ValueError(f"note 长度不能超过 {MAX_NOTE_LENGTH} 字符")
        patch["note"] = note_val.strip()
        has_patch = True

    if "persona_override" in payload:
        raw_po = payload["persona_override"]
        if raw_po is None:
            po_val = ""
        elif isinstance(raw_po, str):
            po_val = raw_po.strip().upper()
            if po_val not in PERSONA_OVERRIDE_VALUES:
                raise ValueError("persona_override 必须是空或 A/B/C 之一")
        else:
            raise ValueError("persona_override 必须是空或 A/B/C 之一")
        patch["persona_override"] = po_val
        has_patch = True

    if "applied_template" in payload:
        raw_at = payload["applied_template"]
        if raw_at is None:
            at_val = ""
        elif isinstance(raw_at, str):
            at_val = raw_at.strip().upper()
            if at_val not in APPLIED_TEMPLATE_VALUES:
                raise ValueError(f"applied_template 必须是空或 {'/'.join(x for x in APPLIED_TEMPLATE_VALUES if x)} 之一")
        else:
            raise ValueError("applied_template 必须是字符串")
        patch["applied_template"] = at_val
        has_patch = True

    if not has_patch:
        raise ValueError("至少需要提供 starred、priority、status、note、persona_override 或 applied_template 字段之一")
    return patch


def update_annotation(result_dir, payload):
    """Validate and atomically merge-save a single job annotation update."""
    if not isinstance(payload, dict):
        raise ValueError("请求体必须是 JSON 对象")

    raw_key = payload.get("key")
    if not isinstance(raw_key, str) or not raw_key.strip() or len(raw_key.strip()) > 512:
        raise ValueError("缺少有效岗位标识 key")
    key = raw_key.strip()

    patch = _extract_annotation_patch(payload)
    now_iso = datetime.now().isoformat(timespec="seconds")
    path = annotations_file_path(result_dir)

    with _ANNOTATIONS_LOCK:
        store = load_annotations(result_dir)
        items = dict(store.get("items") or {})
        current = _normalize_annotation_item(items.get(key))
        current.update(patch)
        current["updated_at"] = now_iso

        removed = _is_default_annotation(current)
        if removed:
            items.pop(key, None)
        else:
            items[key] = current

        out_store = {
            "version": 1,
            "updated_at": now_iso,
            "items": items,
        }
        _atomic_write_json_file(path, out_store)

    return {
        "key": key,
        "item": current,
        "removed": removed,
        "updated_at": now_iso,
    }


def batch_update_annotations(result_dir, payload):
    """Validate and atomically merge-save annotation patches for multiple job keys."""
    if not isinstance(payload, dict):
        raise ValueError("请求体必须是 JSON 对象")

    raw_keys = payload.get("keys")
    if not isinstance(raw_keys, list) or not raw_keys:
        raise ValueError("keys 必须是非空数组")
    if len(raw_keys) > MAX_BATCH_ANNOTATION_KEYS:
        raise ValueError(f"单次批量修改最多支持 {MAX_BATCH_ANNOTATION_KEYS} 个岗位")

    clean_keys = []
    seen = set()
    for raw_key in raw_keys:
        if not isinstance(raw_key, str) or not raw_key.strip() or len(raw_key.strip()) > 512:
            raise ValueError("keys 中存在无效岗位标识")
        k = raw_key.strip()
        if k not in seen:
            seen.add(k)
            clean_keys.append(k)

    patch = _extract_annotation_patch(payload)
    now_iso = datetime.now().isoformat(timespec="seconds")
    path = annotations_file_path(result_dir)
    updated_items = {}
    removed_keys = []

    with _ANNOTATIONS_LOCK:
        store = load_annotations(result_dir)
        items = dict(store.get("items") or {})
        for key in clean_keys:
            current = _normalize_annotation_item(items.get(key))
            current.update(patch)
            current["updated_at"] = now_iso
            if _is_default_annotation(current):
                items.pop(key, None)
                removed_keys.append(key)
            else:
                items[key] = current
                updated_items[key] = current

        out_store = {
            "version": 1,
            "updated_at": now_iso,
            "items": items,
        }
        _atomic_write_json_file(path, out_store)

    return {
        "updated_count": len(clean_keys),
        "items": updated_items,
        "removed_keys": removed_keys,
        "updated_at": now_iso,
    }


def refresh_targets_file_path(result_dir=DEFAULT_RESULT_DIR):
    """Return the refresh manifest file path inside result_dir."""
    expanded = os.path.abspath(os.path.expanduser(result_dir))
    return os.path.join(expanded, REFRESH_TARGETS_FILENAME)


def save_refresh_targets(result_dir, payload):
    """Validate selected jobs, atomically write refresh_targets.json, and build CLI commands."""
    if not isinstance(payload, dict):
        raise ValueError("请求体必须是 JSON 对象")
    raw_jobs = payload.get("jobs")
    if not isinstance(raw_jobs, list) or not raw_jobs:
        raise ValueError("请至少勾选 1 个岗位")
    if len(raw_jobs) > MAX_REFRESH_TARGETS:
        raise ValueError(f"单次最多选择 {MAX_REFRESH_TARGETS} 个岗位进行定点更新")

    normalized_jobs = []
    seen_keys = set()
    for item in raw_jobs:
        if not isinstance(item, dict):
            continue
        link = str(item.get("job_link") or item.get("link") or "").strip()
        enc_id = str(item.get("encrypt_job_id") or "").strip()
        if not link and enc_id:
            link = f"https://www.zhipin.com/job_detail/{enc_id}.html"
        if not link or not re.match(r"^https?://", link, flags=re.IGNORECASE):
            raise ValueError(f"岗位缺少有效的 job_link: {item.get('title') or item.get('job_id') or ''}")
        jid = str(item.get("job_id") or "").strip()
        dedup_key = jid or link
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)
        normalized_jobs.append({
            "job_id": jid,
            "title": str(item.get("title") or ""),
            "boss_name": str(item.get("boss_name") or item.get("company") or ""),
            "salary": str(item.get("salary") or ""),
            "salary_source": str(item.get("salary_source") or ""),
            "location": str(item.get("location") or ""),
            "tags": str(item.get("tags") or ""),
            "boss_active_status": str(item.get("boss_active_status") or ""),
            "job_link": link,
            "encrypt_job_id": enc_id,
            "security_id": str(item.get("security_id") or ""),
            "lid": str(item.get("lid") or ""),
        })

    if not normalized_jobs:
        raise ValueError("未找到可刷新的有效岗位")

    now_iso = datetime.now().isoformat(timespec="seconds")
    manifest_path = refresh_targets_file_path(result_dir)
    manifest = {
        "version": 1,
        "generated_at": now_iso,
        "source_files": payload.get("source_files") if isinstance(payload.get("source_files"), list) else [],
        "total": len(normalized_jobs),
        "jobs": normalized_jobs,
    }
    with _REFRESH_TARGETS_LOCK:
        _atomic_write_json_file(manifest_path, manifest)

    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    py_exe = sys.executable
    command_ps = (
        f'Set-Location "{repo_root}"; '
        f'& "{py_exe}" "scripts\\boss_cdp_raw.py" --refresh-details "{manifest_path}"'
    )
    command_sh = (
        f'cd "{repo_root}" && '
        f'"{py_exe}" "scripts/boss_cdp_raw.py" --refresh-details "{manifest_path}"'
    )
    return {
        "manifest_path": manifest_path,
        "count": len(normalized_jobs),
        "generated_at": now_iso,
        "command_ps": command_ps,
        "command_sh": command_sh,
        "command": command_ps if os.name == "nt" else command_sh,
    }

