#!/usr/bin/env python3
"""Local read-only web viewer for scraped BOSS直聘 job lists and details (Facade)."""

import os
import sys

_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
try:
    from scripts.viewer import annotations, constants, dataset, domains, matcher, outputs, server, signals
except ImportError:
    if _SCRIPTS_DIR not in sys.path:
        sys.path.insert(0, _SCRIPTS_DIR)
    from viewer import annotations, constants, dataset, domains, matcher, outputs, server, signals

DEFAULT_RESULT_DIR = constants.DEFAULT_RESULT_DIR
DEFAULT_OUTPUT_DIR = constants.DEFAULT_OUTPUT_DIR
DEFAULT_BASE_RESUMES_DIR = constants.DEFAULT_BASE_RESUMES_DIR
DEFAULT_HOST = constants.DEFAULT_HOST
DEFAULT_PORT = constants.DEFAULT_PORT
WEB_DIR = constants.WEB_DIR
STATIC_MIME_TYPES = constants.STATIC_MIME_TYPES
FRONTEND_CSS_FILES = constants.FRONTEND_CSS_FILES
FRONTEND_JS_FILES = constants.FRONTEND_JS_FILES
NONE_DETAIL_SENTINEL = constants.NONE_DETAIL_SENTINEL
ANNOTATIONS_FILENAME = constants.ANNOTATIONS_FILENAME
REFRESH_TARGETS_FILENAME = constants.REFRESH_TARGETS_FILENAME
SIDECAR_FILENAMES = constants.SIDECAR_FILENAMES
PROCESS_STATUS_VALUES = constants.PROCESS_STATUS_VALUES
DEFAULT_PROCESS_STATUS = constants.DEFAULT_PROCESS_STATUS
PRIORITY_VALUES = constants.PRIORITY_VALUES
DEFAULT_PRIORITY = constants.DEFAULT_PRIORITY
MAX_NOTE_LENGTH = constants.MAX_NOTE_LENGTH
MAX_BATCH_ANNOTATION_KEYS = constants.MAX_BATCH_ANNOTATION_KEYS
MAX_ANNOTATION_BODY_BYTES = constants.MAX_ANNOTATION_BODY_BYTES
MAX_REFRESH_TARGETS = constants.MAX_REFRESH_TARGETS
MAX_REFRESH_BODY_BYTES = constants.MAX_REFRESH_BODY_BYTES
MAX_OPEN_FOLDER_BODY_BYTES = constants.MAX_OPEN_FOLDER_BODY_BYTES
MAX_ARTIFACT_FILE_BYTES = constants.MAX_ARTIFACT_FILE_BYTES
OUTPUT_DOC_EXTS = constants.OUTPUT_DOC_EXTS
ARTIFACT_WHITELIST = constants.ARTIFACT_WHITELIST
DIFF_TRACKED_FIELDS = constants.DIFF_TRACKED_FIELDS

resolve_safe_json_path = constants.resolve_safe_json_path
resolve_safe_output_subdir = constants.resolve_safe_output_subdir
resolve_safe_static_path = constants.resolve_safe_static_path

scan_output_directory = outputs.scan_output_directory
read_output_artifacts = outputs.read_output_artifacts
read_master_greetings = outputs.read_master_greetings
save_master_custom_greeting = outputs.save_master_custom_greeting
open_output_folder = outputs.open_output_folder
open_master_folder = outputs.open_master_folder
open_local_folder = outputs.open_local_folder
_match_explorer_window = outputs._match_explorer_window
_bring_hwnd_to_foreground_win = outputs._bring_hwnd_to_foreground_win
_promote_explorer_window_win = outputs._promote_explorer_window_win

annotations_file_path = annotations.annotations_file_path
load_annotations = annotations.load_annotations
update_annotation = annotations.update_annotation
batch_update_annotations = annotations.batch_update_annotations
refresh_targets_file_path = annotations.refresh_targets_file_path
save_refresh_targets = annotations.save_refresh_targets

scan_result_directory = dataset.scan_result_directory
suggest_detail_file = dataset.suggest_detail_file
load_dataset = dataset.load_dataset

SIGNAL_TIER_ORDER = signals.SIGNAL_TIER_ORDER
SIGNAL_TIER_LABELS = signals.SIGNAL_TIER_LABELS
SIGNAL_FLAG_LABELS = signals.SIGNAL_FLAG_LABELS
SIGNAL_FLAG_CAPS = signals.SIGNAL_FLAG_CAPS
parse_salary_details = signals.parse_salary_details
detect_agency_or_outsource = signals.detect_agency_or_outsource
detect_cross_company_duplicates = signals.detect_cross_company_duplicates
build_history_stats = signals.build_history_stats
evaluate_dataset_signals = signals.evaluate_dataset_signals

GENERIC_INDUSTRIES = domains.GENERIC_INDUSTRIES
DOMAIN_TAXONOMY = domains.DOMAIN_TAXONOMY
evaluate_job_domain = domains.evaluate_job_domain
evaluate_dataset_domains = domains.evaluate_dataset_domains

TEMPLATE_LABELS = matcher.TEMPLATE_LABELS
ROUTE_TIER_LABELS = matcher.ROUTE_TIER_LABELS
evaluate_job_match = matcher.evaluate_job_match
evaluate_dataset_matches = matcher.evaluate_dataset_matches
select_best_patch_base = matcher.select_best_patch_base

ViewerRequestHandler = server.ViewerRequestHandler
load_index_html = server.load_index_html
load_frontend_bundle = server.load_frontend_bundle
create_server = server.create_server
build_arg_parser = server.build_arg_parser
main = server.main

# 仅保留只读聚合视图用于历史单测与静态检查，HTTP 服务默认实时从 web/index.html 磁盘读取
HTML_PAGE = server.load_frontend_bundle()


if __name__ == "__main__":
    raise SystemExit(main())
