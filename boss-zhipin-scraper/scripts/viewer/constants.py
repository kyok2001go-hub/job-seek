#!/usr/bin/env python3
"""Shared constants, thread locks, and safe path validators for the job viewer."""

import json
import os
import re
import threading
from datetime import datetime

try:
    from scripts import boss_cdp_raw as boss
except ImportError:
    import boss_cdp_raw as boss


DEFAULT_RESULT_DIR = boss.DEFAULT_RESULT_DIR
DEFAULT_OUTPUT_DIR = os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "resume_studio", "04_outputs")
)
DEFAULT_BASE_RESUMES_DIR = os.path.abspath(
    os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "..",
        "..",
        "..",
        "resume_studio",
        "02_career_base",
        "base_resumes",
    )
)
DEFAULT_INTERVIEW_BASE_DIR = os.path.abspath(
    os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "..",
        "..",
        "..",
        "resume_studio",
        "02_career_base",
        "interview_base",
    )
)
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
WEB_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "web"))
STATIC_MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
}
FRONTEND_CSS_FILES = (
    "styles/base.css",
    "styles/filters.css",
    "styles/table.css",
    "styles/modals.css",
)
FRONTEND_JS_FILES = (
    "js/constants.js",
    "js/state.js",
    "js/api.js",
    "js/filters.js",
    "js/table.js",
    "js/modal-detail.js",
    "js/modal-artifacts.js",
    "js/modals-action.js",
    "js/csv.js",
    "js/app.js",
)
NONE_DETAIL_SENTINEL = "__none__"
ANNOTATIONS_FILENAME = "job_annotations.json"
REFRESH_TARGETS_FILENAME = "refresh_targets.json"
CUSTOM_GREETINGS_FILENAME = "custom_greetings.json"
CUSTOM_INTROS_FILENAME = "custom_intros.json"
INTERVIEW_PERSONA_IDS = ("A", "B", "C")
INTERVIEW_DURATION_KEYS = ("1min", "2min", "3min")
EXTENSION_SAVED_JOBS_FILENAME = "boss_jobs_extension_saved.json"
EXTENSION_SAVED_DETAILS_FILENAME = "boss_details_extension_saved.json"
SIDECAR_FILENAMES = frozenset({ANNOTATIONS_FILENAME, REFRESH_TARGETS_FILENAME})
PROCESS_STATUS_VALUES = ("待评估", "已打招呼待回复", "待投递", "已投递", "已回复沟通中", "已约面", "不考虑", "岗位已关闭")
DEFAULT_PROCESS_STATUS = "待评估"
PRIORITY_VALUES = ("", "1", "2", "3")
DEFAULT_PRIORITY = ""
PERSONA_OVERRIDE_VALUES = ("", "A", "B", "C")
APPLIED_TEMPLATE_VALUES = ("", "M1", "M2", "M3", "PATCH", "FULL")
MAX_NOTE_LENGTH = 2000
MAX_CUSTOM_GREETING_LENGTH = 2000
MAX_CUSTOM_INTRO_LENGTH = 2000
MAX_BATCH_ANNOTATION_KEYS = 500
MAX_ANNOTATION_BODY_BYTES = 262144
MAX_REFRESH_TARGETS = 100
MAX_REFRESH_BODY_BYTES = 524288
MAX_OPEN_FOLDER_BODY_BYTES = 16384
MAX_ADHOC_SCORE_BODY_BYTES = 131072
MAX_SAVE_JOB_BODY_BYTES = 131072
MAX_ARTIFACT_FILE_BYTES = 262144
MAX_COMPANY_INTRO_LENGTH = 4000
VIEWER_API_VERSION = "V3.3"
OUTPUT_DOC_EXTS = (".pdf", ".docx")
ARTIFACT_WHITELIST = ("boss_greeting.txt", "match_analysis.md", "patch_note.md", "interview_prep.md")
_ANNOTATIONS_LOCK = threading.Lock()
_REFRESH_TARGETS_LOCK = threading.Lock()
_CUSTOM_GREETINGS_LOCK = threading.Lock()
_CUSTOM_INTROS_LOCK = threading.Lock()
_SAVED_JOBS_LOCK = threading.Lock()

DIFF_TRACKED_FIELDS = (
    ("salary", "薪资"),
    ("boss_active_status", "活跃度"),
    ("title", "岗位名称"),
    ("location", "工作地点"),
    ("tags", "经验学历"),
    ("boss_title", "招聘者职位"),
    ("company_scale", "公司规模"),
    ("company_stage", "融资阶段"),
    ("welfare", "福利待遇"),
    ("job_status", "招聘状态"),
)


def _is_safe_json_filename(filename):
    if not filename or not isinstance(filename, str):
        return False
    if "/" in filename or "\\" in filename or "\x00" in filename:
        return False
    if filename in (".", "..") or os.path.basename(filename) != filename:
        return False
    return filename.lower().endswith(".json")


def resolve_safe_json_path(result_dir, filename):
    """Validate and resolve a JSON filename directly inside result_dir."""
    if not _is_safe_json_filename(filename):
        raise ValueError(f"非法文件名: {filename!r}")
    root = os.path.realpath(os.path.expanduser(result_dir))
    candidate = os.path.realpath(os.path.join(root, filename))
    if os.path.dirname(candidate) != root:
        raise ValueError(f"路径越界: {filename!r}")
    if not os.path.isfile(candidate):
        raise FileNotFoundError(f"文件不存在: {filename}")
    return candidate


def _is_safe_subdir_name(name):
    if not name or not isinstance(name, str):
        return False
    if "/" in name or "\\" in name or "\x00" in name:
        return False
    if name in (".", "..") or os.path.basename(name) != name:
        return False
    return True


def resolve_safe_output_subdir(outputs_dir, dir_name):
    """Validate and resolve a direct child folder inside outputs_dir."""
    if not _is_safe_subdir_name(dir_name):
        raise ValueError(f"非法目录名: {dir_name!r}")
    root = os.path.realpath(os.path.expanduser(outputs_dir))
    candidate = os.path.realpath(os.path.join(root, dir_name))
    if os.path.dirname(candidate) != root:
        raise ValueError(f"目录路径越界: {dir_name!r}")
    if not os.path.isdir(candidate):
        raise FileNotFoundError(f"目录不存在: {dir_name}")
    return candidate


def resolve_safe_static_path(web_dir, relpath):
    """Validate and resolve a static web asset inside web_dir with explicit MIME mapping."""
    if not relpath or not isinstance(relpath, str):
        raise ValueError(f"非法静态资源路径: {relpath!r}")
    if relpath.startswith("/") or "\\" in relpath or "\x00" in relpath:
        raise ValueError(f"非法静态资源路径: {relpath!r}")
    segments = relpath.split("/")
    if any(not seg or seg in (".", "..") for seg in segments):
        raise ValueError(f"非法静态资源路径段: {relpath!r}")
    ext = os.path.splitext(relpath)[1].lower()
    content_type = STATIC_MIME_TYPES.get(ext)
    if not content_type:
        raise ValueError(f"不支持的静态资源类型: {relpath!r}")
    root = os.path.realpath(os.path.expanduser(web_dir))
    candidate = os.path.realpath(os.path.join(root, *segments))
    try:
        inside = os.path.commonpath([root, candidate]) == root
    except ValueError as exc:
        raise ValueError(f"静态资源路径越界: {relpath!r}") from exc
    if not inside or candidate == root:
        raise ValueError(f"静态资源路径越界: {relpath!r}")
    if not os.path.isfile(candidate):
        raise FileNotFoundError(f"静态资源不存在: {relpath}")
    return candidate, content_type


def _read_json_safe(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _format_mtime(ts):
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def _parse_snapshot_dt(filename, scraped_at=""):
    if hasattr(boss, "parse_result_file_time"):
        dt = boss.parse_result_file_time(filename)
        if dt is not None:
            return dt
    match = re.search(r"(\d{8})_(\d{4})", os.path.basename(str(filename or "")))
    if match:
        try:
            return datetime.strptime(f"{match.group(1)}_{match.group(2)}", "%Y%m%d_%H%M")
        except ValueError:
            pass
    if scraped_at:
        try:
            return datetime.fromisoformat(str(scraped_at).replace("Z", "+00:00")).replace(tzinfo=None)
        except ValueError:
            pass
    return None

