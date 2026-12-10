#!/usr/bin/env python3
"""Resume output folder indexing, whitelisted artifact reading, and Win32 Explorer foreground promotion."""

import json
import os
import re
import subprocess
import sys
import threading
import time

from .constants import (
    ARTIFACT_WHITELIST,
    DEFAULT_OUTPUT_DIR,
    MAX_ARTIFACT_FILE_BYTES,
    OUTPUT_DOC_EXTS,
    _format_mtime,
    _is_safe_subdir_name,
    _read_json_safe,
    resolve_safe_output_subdir,
)


def _extract_dir_date_int(dir_name):
    m = re.match(r"^(\d{8})(?:_|$)", str(dir_name or ""))
    return int(m.group(1)) if m else 0


def _extract_dir_suffix_hex(dir_name):
    m = re.search(r"_([0-9a-fA-F]{6,16})$", str(dir_name or ""))
    return m.group(1).lower() if m else ""


def scan_output_directory(outputs_dir=DEFAULT_OUTPUT_DIR):
    """Scan generated output folders and index latest artifacts per job_id/prefix8."""
    expanded = os.path.abspath(os.path.expanduser(outputs_dir)) if outputs_dir else ""
    empty_result = {
        "outputs_dir": expanded,
        "exists": False,
        "by_job_id": {},
        "by_prefix8": {},
        "total_folders": 0,
    }
    if not expanded or not os.path.isdir(expanded):
        return empty_result

    entries = []
    try:
        names = sorted(os.listdir(expanded))
    except OSError:
        return empty_result

    for dir_name in names:
        if dir_name.startswith("."):
            continue
        folder_path = os.path.join(expanded, dir_name)
        if not os.path.isdir(folder_path):
            continue
        try:
            children = os.listdir(folder_path)
        except OSError:
            continue

        doc_mtimes = []
        for child in children:
            if child.startswith("~$") or child.startswith("."):
                continue
            low = child.lower()
            if any(low.endswith(ext) for ext in OUTPUT_DOC_EXTS):
                child_path = os.path.join(folder_path, child)
                if os.path.isfile(child_path):
                    try:
                        doc_mtimes.append(os.path.getmtime(child_path))
                    except OSError:
                        pass
        if not doc_mtimes:
            continue

        latest_mtime = max(doc_mtimes)
        full_job_id = ""
        snap_path = os.path.join(folder_path, "jd_snapshot.json")
        if os.path.isfile(snap_path):
            try:
                snap = _read_json_safe(snap_path)
                if isinstance(snap, dict):
                    full_job_id = str(snap.get("job_id") or "").strip()
            except (OSError, json.JSONDecodeError, ValueError):
                pass

        suffix_hex = _extract_dir_suffix_hex(dir_name)
        prefix8 = (full_job_id[:8] if full_job_id else suffix_hex[:8]).lower()
        group_key = full_job_id or (f"prefix:{prefix8}" if prefix8 else "")
        if not group_key:
            continue

        date_int = _extract_dir_date_int(dir_name)
        entries.append({
            "group_key": group_key,
            "job_id": full_job_id,
            "prefix8": prefix8,
            "dir_name": dir_name,
            "date_int": date_int,
            "latest_mtime": latest_mtime,
            "updated_at": _format_mtime(latest_mtime),
            "has_greeting": os.path.isfile(os.path.join(folder_path, "boss_greeting.txt")),
            "has_match_analysis": os.path.isfile(os.path.join(folder_path, "match_analysis.md")),
            "has_patch_note": os.path.isfile(os.path.join(folder_path, "patch_note.md")),
        })

    # 将仅有 prefix8 与已有完整 job_id 的同一岗位归并（例如旧目录缺 jd_snapshot.json 时）
    full_by_prefix = {}
    for item in entries:
        if item["job_id"] and item["prefix8"]:
            full_by_prefix[item["prefix8"]] = item["job_id"]

    grouped = {}
    for item in entries:
        canonical = item["job_id"] or full_by_prefix.get(item["prefix8"], item["group_key"])
        grouped.setdefault(canonical, []).append(item)

    by_job_id = {}
    by_prefix8 = {}
    total_folders = len(entries)
    root_label = os.path.basename(expanded) or "04_outputs"

    for group_items in grouped.values():
        group_items.sort(
            key=lambda x: (x["date_int"], x["latest_mtime"], x["dir_name"]),
            reverse=True,
        )
        newest = group_items[0]
        resolved_job_id = next((x["job_id"] for x in group_items if x["job_id"]), "")
        resolved_prefix8 = newest["prefix8"] or (resolved_job_id[:8].lower() if resolved_job_id else "")
        record = {
            "job_id": resolved_job_id,
            "prefix8": resolved_prefix8,
            "latest_dir_name": newest["dir_name"],
            "latest_dir_rel": f"{root_label}/{newest['dir_name']}",
            "count": len(group_items),
            "folders": [x["dir_name"] for x in group_items],
            "has_greeting": newest["has_greeting"],
            "has_match_analysis": newest["has_match_analysis"],
            "has_patch_note": newest["has_patch_note"],
            "updated_at": newest["updated_at"],
        }
        if resolved_job_id:
            by_job_id[resolved_job_id] = record
        if resolved_prefix8 and resolved_prefix8 not in by_prefix8:
            by_prefix8[resolved_prefix8] = record

    return {
        "outputs_dir": expanded,
        "exists": True,
        "by_job_id": by_job_id,
        "by_prefix8": by_prefix8,
        "total_folders": total_folders,
    }


def _find_output_record(outputs_dir, job_id="", dir_name=""):
    """Resolve an indexed output record by dir_name or job_id/prefix8."""
    clean_dir = str(dir_name or "").strip()
    clean_id = str(job_id or "").strip()
    if clean_dir and not _is_safe_subdir_name(clean_dir):
        raise ValueError(f"非法目录名: {clean_dir!r}")

    catalog = scan_output_directory(outputs_dir)
    if clean_dir:
        for rec in list(catalog["by_job_id"].values()) + list(catalog["by_prefix8"].values()):
            if clean_dir in rec.get("folders", []):
                return catalog, rec, clean_dir
        # 即使目录内暂无成品文件，也按安全校验直查一次目录存在性
        resolve_safe_output_subdir(outputs_dir, clean_dir)
        return catalog, None, clean_dir

    if not clean_id:
        raise ValueError("缺少 job_id 或 dir_name 参数")

    rec = catalog["by_job_id"].get(clean_id)
    if rec is None and len(clean_id) >= 6:
        rec = catalog["by_prefix8"].get(clean_id[:8].lower())
    if rec is None:
        raise FileNotFoundError(f"未找到岗位 {clean_id} 对应的已生成简历目录")
    return catalog, rec, rec["latest_dir_name"]


def _load_win32_foreground_apis():
    """Load user32/kernel32 Win32 APIs with 64-bit-safe argtypes and restypes."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    wndenumproc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    user32.EnumWindows.argtypes = [wndenumproc, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.AttachThreadInput.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
    user32.AllowSetForegroundWindow.restype = wintypes.BOOL
    user32.SwitchToThisWindow.argtypes = [wintypes.HWND, wintypes.BOOL]
    user32.SwitchToThisWindow.restype = None

    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    return user32, kernel32, wndenumproc


def _list_explorer_windows_win(user32, wndenumproc):
    """Return [(hwnd, title), ...] for visible File Explorer (CabinetWClass) windows."""
    import ctypes

    windows = []

    def _callback(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd):
            cls_buf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, cls_buf, 256)
            if cls_buf.value == "CabinetWClass":
                title_buf = ctypes.create_unicode_buffer(512)
                user32.GetWindowTextW(hwnd, title_buf, 512)
                windows.append((int(hwnd), title_buf.value))
        return True

    user32.EnumWindows(wndenumproc(_callback), 0)
    return windows


def _match_explorer_window(
    folder_path,
    before_windows,
    current_windows,
    allow_existing_same_title=False,
    allow_any_new=False,
):
    """Pick the File Explorer window handle corresponding to folder_path."""
    norm_path = os.path.normpath(folder_path).lower()
    folder_name = os.path.basename(norm_path).lower()
    before_map = {hwnd: title for hwnd, title in before_windows}

    def _title_matches(title):
        low = (title or "").lower()
        return bool((folder_name and folder_name in low) or (norm_path and norm_path in low))

    # 1. Newly opened Explorer window matching target folder name/path
    for hwnd, title in current_windows:
        if hwnd not in before_map and _title_matches(title):
            return hwnd

    # 2. Existing Explorer window whose title changed to match target (Win11 tab reuse)
    for hwnd, title in current_windows:
        if hwnd in before_map and title != before_map[hwnd] and _title_matches(title):
            return hwnd

    # 3. Existing Explorer window already showing the same folder (minimized/background)
    if allow_existing_same_title:
        for hwnd, title in current_windows:
            if _title_matches(title):
                return hwnd

    # 4. Fallback: any newly created Explorer window
    if allow_any_new:
        for hwnd, _title in current_windows:
            if hwnd not in before_map:
                return hwnd

    return None


def _bring_hwnd_to_foreground_win(hwnd, user32=None, kernel32=None):
    """Restore (if iconic) and momentarily lift an Explorer hwnd above the browser."""
    from ctypes import wintypes

    SW_SHOW = 5
    SW_RESTORE = 9
    ASFW_ANY = 0xFFFFFFFF
    SWP_NOSIZE = 0x0001
    SWP_NOMOVE = 0x0002
    SWP_SHOWWINDOW = 0x0040
    HWND_TOPMOST = wintypes.HWND(-1)
    HWND_NOTOPMOST = wintypes.HWND(-2)

    try:
        if user32 is None or kernel32 is None:
            loaded_u32, loaded_k32, _ = _load_win32_foreground_apis()
            if user32 is None:
                user32 = loaded_u32
            if kernel32 is None:
                kernel32 = loaded_k32

        user32.AllowSetForegroundWindow(ASFW_ANY)
        user32.ShowWindow(hwnd, SW_RESTORE if user32.IsIconic(hwnd) else SW_SHOW)

        fg_hwnd = user32.GetForegroundWindow()
        fg_tid = int(user32.GetWindowThreadProcessId(fg_hwnd, None)) if fg_hwnd else 0
        target_tid = int(user32.GetWindowThreadProcessId(hwnd, None)) or 0
        cur_tid = int(kernel32.GetCurrentThreadId()) or 0

        attached = []
        try:
            if fg_tid and fg_tid != cur_tid:
                if user32.AttachThreadInput(cur_tid, fg_tid, True):
                    attached.append(fg_tid)
            if target_tid and target_tid != cur_tid and target_tid != fg_tid:
                if user32.AttachThreadInput(cur_tid, target_tid, True):
                    attached.append(target_tid)

            flags = SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW
            user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
            user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, flags)
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            user32.SwitchToThisWindow(hwnd, True)
        finally:
            for tid in attached:
                user32.AttachThreadInput(cur_tid, tid, False)
        return True
    except (OSError, AttributeError, ValueError, TypeError):
        return False


def _promote_explorer_window_win(folder_path, before_windows, timeout=3.0, poll_interval=0.08):
    """Poll briefly for the opened Explorer window and activate it in the foreground."""
    try:
        user32, kernel32, wndenumproc = _load_win32_foreground_apis()
        started = time.monotonic()
        deadline = started + timeout
        while time.monotonic() < deadline:
            time.sleep(poll_interval)
            current_windows = _list_explorer_windows_win(user32, wndenumproc)
            elapsed = time.monotonic() - started
            hwnd = _match_explorer_window(
                folder_path,
                before_windows,
                current_windows,
                allow_existing_same_title=(elapsed >= 0.24),
                allow_any_new=(elapsed >= 1.2),
            )
            if hwnd is not None:
                return _bring_hwnd_to_foreground_win(hwnd, user32=user32, kernel32=kernel32)
    except (OSError, AttributeError, ValueError, TypeError):
        return False
    return False


def open_local_folder(folder_path):
    """Open a verified local folder in the host OS file manager."""
    if sys.platform.startswith("win"):
        before_windows = []
        try:
            user32, _, wndenumproc = _load_win32_foreground_apis()
            before_windows = _list_explorer_windows_win(user32, wndenumproc)
        except (OSError, AttributeError, ValueError, TypeError):
            before_windows = []
        os.startfile(folder_path)
        threading.Thread(
            target=_promote_explorer_window_win,
            args=(folder_path, before_windows),
            daemon=True,
        ).start()
    elif sys.platform == "darwin":
        subprocess.Popen(["open", folder_path])
    else:
        subprocess.Popen(["xdg-open", folder_path])


def open_output_folder(outputs_dir, payload):
    """Validate target folder under outputs_dir and launch the OS file manager."""
    if not isinstance(payload, dict):
        raise ValueError("请求体必须是 JSON 对象")
    job_id = str(payload.get("job_id") or "").strip()
    dir_name = str(payload.get("dir_name") or "").strip()
    _, rec, target_dir_name = _find_output_record(outputs_dir, job_id=job_id, dir_name=dir_name)
    resolved_path = resolve_safe_output_subdir(outputs_dir, target_dir_name)
    open_local_folder(resolved_path)
    return {
        "ok": True,
        "job_id": (rec.get("job_id") if rec else job_id) or job_id,
        "dir_name": target_dir_name,
        "path": resolved_path,
        "count": rec.get("count", 1) if rec else 1,
    }


def _read_whitelisted_text(folder_path, filename):
    if filename not in ARTIFACT_WHITELIST:
        raise ValueError(f"不允许读取该文件: {filename!r}")
    root = os.path.realpath(folder_path)
    candidate = os.path.realpath(os.path.join(root, filename))
    if os.path.dirname(candidate) != root or not os.path.isfile(candidate):
        return ""
    size = os.path.getsize(candidate)
    if size > MAX_ARTIFACT_FILE_BYTES:
        with open(candidate, "r", encoding="utf-8", errors="replace") as f:
            return f.read(MAX_ARTIFACT_FILE_BYTES) + "\n\n...（文件超过 256 KB 显示上限，请点击「打开简历文件夹」查看全文）"
    with open(candidate, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def read_output_artifacts(outputs_dir, job_id="", dir_name=""):
    """Read whitelisted boss_greeting.txt and match_analysis.md from a job's latest output folder."""
    _, rec, target_dir_name = _find_output_record(outputs_dir, job_id=job_id, dir_name=dir_name)
    resolved_path = resolve_safe_output_subdir(outputs_dir, target_dir_name)
    return {
        "found": True,
        "job_id": (rec.get("job_id") if rec else str(job_id or "")) or "",
        "dir_name": target_dir_name,
        "latest_dir_rel": rec.get("latest_dir_rel", target_dir_name) if rec else target_dir_name,
        "count": rec.get("count", 1) if rec else 1,
        "updated_at": rec.get("updated_at", "") if rec else "",
        "boss_greeting": _read_whitelisted_text(resolved_path, "boss_greeting.txt"),
        "match_analysis": _read_whitelisted_text(resolved_path, "match_analysis.md"),
        "patch_note": _read_whitelisted_text(resolved_path, "patch_note.md"),
    }

