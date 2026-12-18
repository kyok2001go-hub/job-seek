#!/usr/bin/env python3
"""HTTP server, request routing, and CLI entrypoint for the local BOSS job viewer."""

import argparse
import functools
import json
import os
import threading
import uuid
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from .annotations import batch_update_annotations, load_annotations, save_refresh_targets, update_annotation
from .constants import (
    DEFAULT_BASE_RESUMES_DIR,
    DEFAULT_HOST,
    DEFAULT_INTERVIEW_BASE_DIR,
    DEFAULT_OUTPUT_DIR,
    DEFAULT_PORT,
    DEFAULT_RESULT_DIR,
    FRONTEND_CSS_FILES,
    FRONTEND_JS_FILES,
    MAX_ADHOC_SCORE_BODY_BYTES,
    MAX_ANNOTATION_BODY_BYTES,
    MAX_OPEN_FOLDER_BODY_BYTES,
    MAX_REFRESH_BODY_BYTES,
    MAX_SAVE_JOB_BODY_BYTES,
    NONE_DETAIL_SENTINEL,
    VIEWER_API_VERSION,
    WEB_DIR,
    boss,
    resolve_safe_static_path,
)
from .dataset import load_dataset, scan_result_directory
from .matcher import evaluate_adhoc_jd
from .outputs import (
    open_master_folder,
    open_output_folder,
    read_interview_masters,
    read_master_greetings,
    read_output_artifacts,
    save_custom_intro,
    save_master_custom_greeting,
    scan_output_directory,
)
from .saved_jobs import lookup_local_job_status, save_extension_job
from .signals import evaluate_adhoc_signal

try:
    import boss_batch_greet as _batch_greet_mod
except ImportError:
    from .. import boss_batch_greet as _batch_greet_mod

_html_provider = None


def set_html_provider(provider):
    """Register a callable or string returning HTML content for GET /."""
    global _html_provider
    _html_provider = provider


def load_index_html(web_dir=WEB_DIR):
    """Read index.html live from web_dir so browser F5 reflects edits without restart."""
    index_path = os.path.join(os.path.realpath(os.path.expanduser(web_dir)), "index.html")
    with open(index_path, "r", encoding="utf-8") as f:
        return f.read()


def load_frontend_bundle(web_dir=WEB_DIR):
    """Concatenate split HTML, CSS, and JS files for backward-compatible inspection/tests."""
    root = os.path.realpath(os.path.expanduser(web_dir))
    parts = [load_index_html(root)]
    for rel in (*FRONTEND_CSS_FILES, *FRONTEND_JS_FILES):
        asset_path, _ = resolve_safe_static_path(root, rel)
        with open(asset_path, "r", encoding="utf-8") as f:
            parts.append(f.read())
    return "\n".join(parts)


def _resolve_html_text(explicit_provider=None, web_dir=WEB_DIR):
    provider = explicit_provider if explicit_provider is not None else _html_provider
    if callable(provider):
        return provider()
    if isinstance(provider, str):
        return provider
    return load_index_html(web_dir)


class ViewerRequestHandler(BaseHTTPRequestHandler):
    """Read-only HTTP request handler for the local BOSS job viewer."""

    def __init__(
        self,
        *args,
        result_dir=DEFAULT_RESULT_DIR,
        output_dir=DEFAULT_OUTPUT_DIR,
        base_resumes_dir=DEFAULT_BASE_RESUMES_DIR,
        interview_base_dir=DEFAULT_INTERVIEW_BASE_DIR,
        html_provider=None,
        web_dir=WEB_DIR,
        **kwargs,
    ):
        self.result_dir = result_dir
        self.output_dir = output_dir
        self.base_resumes_dir = base_resumes_dir
        self.interview_base_dir = interview_base_dir
        self.html_provider = html_provider
        self.web_dir = web_dir
        super().__init__(*args, **kwargs)

    def log_message(self, format, *args):
        # 静默常规访问日志，仅保留错误输出，避免终端刷屏
        return

    def _send_bytes(self, status, content_type, data):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, "application/json; charset=utf-8", body)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            try:
                html_bytes = _resolve_html_text(self.html_provider, self.web_dir).encode("utf-8")
            except (FileNotFoundError, OSError) as e:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"读取前端页面失败: {e}"})
                return
            self._send_bytes(
                HTTPStatus.OK,
                "text/html; charset=utf-8",
                html_bytes,
            )
            return

        if parsed.path.startswith("/static/"):
            relpath = unquote(parsed.path[len("/static/"):])
            try:
                asset_path, content_type = resolve_safe_static_path(self.web_dir, relpath)
                with open(asset_path, "rb") as f:
                    asset_bytes = f.read()
            except ValueError as e:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(e)})
                return
            except FileNotFoundError as e:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": str(e)})
                return
            except OSError as e:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"读取静态资源失败: {e}"})
                return
            self._send_bytes(HTTPStatus.OK, content_type, asset_bytes)
            return

        if parsed.path == "/api/health":
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "service": "boss-job-viewer",
                    "version": VIEWER_API_VERSION,
                    "boot_id": getattr(self.server, "boot_id", ""),
                },
            )
            return

        if parsed.path == "/api/files":
            catalog = scan_result_directory(self.result_dir)
            catalog["output_folders"] = scan_output_directory(self.output_dir)
            catalog["server_boot_id"] = getattr(self.server, "boot_id", "")
            self._send_json(HTTPStatus.OK, catalog)
            return

        if parsed.path == "/api/output-folders":
            self._send_json(HTTPStatus.OK, scan_output_directory(self.output_dir))
            return

        if parsed.path == "/api/master-greetings":
            try:
                payload = read_master_greetings(self.base_resumes_dir)
            except OSError as e:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"读取母版话术失败: {e}"})
                return
            self._send_json(HTTPStatus.OK, payload)
            return

        if parsed.path == "/api/interview-masters":
            try:
                payload = read_interview_masters(self.interview_base_dir, base_resumes_dir=self.base_resumes_dir)
            except OSError as e:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"读取面试母版失败: {e}"})
                return
            self._send_json(HTTPStatus.OK, payload)
            return

        if parsed.path == "/api/batch-greet/status":
            mgr = getattr(self.server, "batch_greet_manager", None)
            if mgr is None:
                self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"ok": False, "error": "批量打招呼引擎未初始化"})
                return
            self._send_json(HTTPStatus.OK, {"ok": True, **mgr.get_status()})
            return

        if parsed.path == "/api/output-artifacts":
            qs = parse_qs(parsed.query, keep_blank_values=True)
            job_id = qs.get("job_id", [""])[0]
            dir_name = qs.get("dir_name", [""])[0]
            try:
                payload = read_output_artifacts(self.output_dir, job_id=job_id, dir_name=dir_name)
            except ValueError as e:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(e)})
                return
            except FileNotFoundError as e:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": str(e)})
                return
            except OSError as e:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"读取产物失败: {e}"})
                return
            self._send_json(HTTPStatus.OK, payload)
            return

        if parsed.path == "/api/annotations":
            store = load_annotations(self.result_dir)
            self._send_json(HTTPStatus.OK, store)
            return

        if parsed.path == "/api/data":
            qs = parse_qs(parsed.query, keep_blank_values=True)
            jobs_file = qs.get("jobs", [None])[0]
            details_file = qs.get("details", [None])[0]
            compare_file = qs.get("compare", [None])[0]
            mode_override = qs.get("mode", [None])[0]
            try:
                payload = load_dataset(
                    self.result_dir,
                    jobs_filename=jobs_file,
                    details_filename=details_file,
                    compare_filename=compare_file,
                    mode_override=mode_override,
                )
            except ValueError as e:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(e)})
                return
            except FileNotFoundError as e:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": str(e)})
                return
            except (OSError, json.JSONDecodeError) as e:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"读取数据失败: {e}"})
                return
            self._send_json(HTTPStatus.OK, payload)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Not found: {parsed.path}"})

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path not in (
            "/api/annotations",
            "/api/refresh-targets",
            "/api/open-output-folder",
            "/api/open-master-folder",
            "/api/master-custom-greeting",
            "/api/interview-custom-intro",
            "/api/score-adhoc",
            "/api/save-extension-job",
            "/api/batch-greet/preview",
            "/api/batch-greet/start",
            "/api/batch-greet/stop",
        ):
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Not found: {parsed.path}"})
            return

        if parsed.path == "/api/refresh-targets":
            max_bytes = MAX_REFRESH_BODY_BYTES
        elif parsed.path == "/api/score-adhoc":
            max_bytes = MAX_ADHOC_SCORE_BODY_BYTES
        elif parsed.path == "/api/save-extension-job":
            max_bytes = MAX_SAVE_JOB_BODY_BYTES
        elif parsed.path in ("/api/open-output-folder", "/api/open-master-folder"):
            max_bytes = MAX_OPEN_FOLDER_BODY_BYTES
        else:
            max_bytes = MAX_ANNOTATION_BODY_BYTES
        raw_len = self.headers.get("Content-Length", "")
        try:
            length = int(raw_len)
        except (TypeError, ValueError):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "无效的 Content-Length"})
            return
        if length <= 0 or length > max_bytes:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "请求体大小超出允许范围"})
            return

        raw_body = self.rfile.read(length)
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as e:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"JSON 解析失败: {e}"})
            return

        try:
            if parsed.path == "/api/refresh-targets":
                result = save_refresh_targets(self.result_dir, payload)
            elif parsed.path == "/api/open-output-folder":
                result = open_output_folder(self.output_dir, payload)
            elif parsed.path == "/api/open-master-folder":
                result = open_master_folder(self.base_resumes_dir, payload)
            elif parsed.path == "/api/master-custom-greeting":
                result = save_master_custom_greeting(self.base_resumes_dir, payload)
            elif parsed.path == "/api/interview-custom-intro":
                result = save_custom_intro(
                    self.interview_base_dir,
                    payload,
                    base_resumes_dir=self.base_resumes_dir,
                )
            elif parsed.path == "/api/score-adhoc":
                local_status = lookup_local_job_status(self.result_dir, payload)
                result = evaluate_adhoc_jd(
                    payload,
                    base_resumes_dir=self.base_resumes_dir,
                    outputs_dir=self.output_dir,
                    annotation=local_status.get("annotation") if isinstance(local_status, dict) else None,
                )
                if payload.get("include_greetings", True):
                    result["greetings"] = read_master_greetings(self.base_resumes_dir)
                if isinstance(local_status, dict) and local_status.get("job_id"):
                    out_cat = scan_output_directory(self.output_dir)
                    jid = str(local_status["job_id"]).strip()
                    out_rec = out_cat["by_job_id"].get(jid) or out_cat["by_prefix8"].get(jid[:8].lower())
                    if out_rec:
                        local_status["has_tailored_resume"] = True
                        local_status["output_count"] = int(out_rec.get("count") or 1)
                        local_status["has_interview_prep"] = bool(out_rec.get("has_interview_prep"))
                        local_status["latest_output_dir"] = out_rec.get("latest_dir_name", "")
                result["local_status"] = local_status
                if payload.get("include_signal", True):
                    result["signal"] = evaluate_adhoc_signal(
                        payload,
                        result_dir=self.result_dir,
                        derived_job_id=local_status.get("job_id", ""),
                    )
            elif parsed.path == "/api/save-extension-job":
                result = save_extension_job(self.result_dir, payload)
            elif parsed.path in ("/api/batch-greet/preview", "/api/batch-greet/start", "/api/batch-greet/stop"):
                mgr = getattr(self.server, "batch_greet_manager", None)
                if mgr is None:
                    self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"ok": False, "error": "批量打招呼引擎未初始化"})
                    return
                if not isinstance(payload, dict):
                    payload = {}
                cdp_port = int(payload.get("cdp_port") or _batch_greet_mod.DEFAULT_CDP_PORT)
                target_urls = payload.get("target_urls") if isinstance(payload.get("target_urls"), list) else None
                if parsed.path == "/api/batch-greet/preview":
                    result = mgr.preview(cdp_port=cdp_port, target_urls=target_urls)
                elif parsed.path == "/api/batch-greet/stop":
                    st = mgr.stop()
                    result = {"ok": True, "stopping": True, **st}
                else:
                    try:
                        st = mgr.start(
                            cdp_port=cdp_port,
                            target_urls=target_urls,
                            max_count=int(payload.get("max_count") or _batch_greet_mod.DEFAULT_MAX_COUNT),
                            min_delay=float(payload.get("min_delay") if payload.get("min_delay") is not None else _batch_greet_mod.DEFAULT_MIN_DELAY),
                            max_delay=float(payload.get("max_delay") if payload.get("max_delay") is not None else _batch_greet_mod.DEFAULT_MAX_DELAY),
                            close_after_send=bool(payload.get("close_after_send", True)),
                            sync_local=bool(payload.get("sync_local", True)),
                        )
                    except RuntimeError as rt_err:
                        msg = str(rt_err)
                        code = HTTPStatus.CONFLICT if "正在运行" in msg else HTTPStatus.SERVICE_UNAVAILABLE
                        self._send_json(code, {"ok": False, "error": msg})
                        return
                    result = {"ok": True, **st}
            elif isinstance(payload, dict) and "keys" in payload:
                result = batch_update_annotations(self.result_dir, payload)
            else:
                result = update_annotation(self.result_dir, payload)
        except ValueError as e:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(e)})
            return
        except FileNotFoundError as e:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(e)})
            return
        except OSError as e:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"本地操作失败: {e}"})
            return

        self._send_json(HTTPStatus.OK, result)



def _build_default_batch_greet_manager(result_dir, output_dir, base_resumes_dir):
    """Build in-process BatchGreetManager wired directly to local scorer and extension saver."""
    def _score_in_process(payload):
        local_status = lookup_local_job_status(result_dir, payload)
        res = evaluate_adhoc_jd(
            payload,
            base_resumes_dir=base_resumes_dir,
            outputs_dir=output_dir,
            annotation=local_status.get("annotation") if isinstance(local_status, dict) else None,
        )
        res["greetings"] = read_master_greetings(base_resumes_dir)
        res["local_status"] = local_status
        return res

    def _save_in_process(payload):
        return save_extension_job(result_dir, payload)

    return _batch_greet_mod.BatchGreetManager(
        scorer_fn=_score_in_process,
        saver_fn=_save_in_process,
    )


def create_server(
    host=DEFAULT_HOST,
    port=DEFAULT_PORT,
    result_dir=DEFAULT_RESULT_DIR,
    output_dir=DEFAULT_OUTPUT_DIR,
    base_resumes_dir=DEFAULT_BASE_RESUMES_DIR,
    interview_base_dir=DEFAULT_INTERVIEW_BASE_DIR,
    html_provider=None,
    web_dir=WEB_DIR,
    batch_greet_manager=None,
):
    """Create a ThreadingHTTPServer bound to host:port serving result_dir and output_dir."""
    handler = functools.partial(
        ViewerRequestHandler,
        result_dir=result_dir,
        output_dir=output_dir,
        base_resumes_dir=base_resumes_dir,
        interview_base_dir=interview_base_dir,
        html_provider=html_provider,
        web_dir=web_dir,
    )
    server = ThreadingHTTPServer((host, port), handler)
    server.boot_id = uuid.uuid4().hex[:12]
    server.batch_greet_manager = (
        batch_greet_manager
        if batch_greet_manager is not None
        else _build_default_batch_greet_manager(result_dir, output_dir, base_resumes_dir)
    )
    return server


def build_arg_parser():
    parser = argparse.ArgumentParser(
        description="启动本地只读浏览器前端页面，查看已抓取的 BOSS 岗位列表与详情。"
    )
    parser.add_argument(
        "--result-dir",
        default=DEFAULT_RESULT_DIR,
        help=f"抓取结果目录 (默认 {DEFAULT_RESULT_DIR})",
    )
    parser.add_argument(
        "--output-dir",
        default=DEFAULT_OUTPUT_DIR,
        help=f"简历输出产物目录 (默认 {DEFAULT_OUTPUT_DIR})",
    )
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help=f"监听地址 (默认 {DEFAULT_HOST}，建议仅本机回环)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"监听端口 (默认 {DEFAULT_PORT}，传 0 自动分配)",
    )
    parser.add_argument(
        "--no-open",
        action="store_true",
        help="启动后不自动打开系统浏览器",
    )
    return parser


def main(argv=None):
    boss.configure_console_encoding()
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    result_dir = os.path.abspath(os.path.expanduser(args.result_dir))
    output_dir = os.path.abspath(os.path.expanduser(args.output_dir))
    try:
        server = create_server(
            host=args.host,
            port=args.port,
            result_dir=result_dir,
            output_dir=output_dir,
        )
    except OSError as e:
        print(f"❌ 无法在 {args.host}:{args.port} 启动本地服务: {e}")
        print(f"   可尝试更换端口：python3 scripts/job_viewer.py --port {args.port + 1}")
        return 1

    actual_host, actual_port = server.server_address[:2]
    url = f"http://{actual_host}:{actual_port}"
    print(f"BOSS 求职数据浏览器已启动: {url}")
    print(f"数据目录: {result_dir}")
    print(f"产物目录: {output_dir}")
    print("按 Ctrl+C 停止服务")

    if not args.no_open:
        threading.Timer(0.2, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止 BOSS 求职数据浏览器")
    finally:
        server.server_close()

    return 0

