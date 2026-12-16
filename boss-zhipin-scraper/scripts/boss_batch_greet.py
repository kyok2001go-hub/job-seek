#!/usr/bin/env python3
"""BOSS 直聘批量自动打招呼引擎（V3.3.1 — 纯 CDP + 本地 M1-M3 评分与自定义招呼语）。

支持双模式无缝兼容：
  - 模式 A（普通 Edge/Chrome 窗口挑岗）：接收插件传来的 target_urls，自动在 9222 调试窗口逐个打开、匹配、打招呼、记账并关闭；
  - 模式 B（调试窗口原地挑岗 / CLI）：直接接管 9222 调试窗口中已打开的所有 /job_detail/*.html 标签页，发送成功后自动关闭。

安全护栏：
  - 仅使用 CDP 真实鼠标事件（isTrusted: true）与 Input.insertText；
  - 严格跳过：已沟通（继续沟通）、已关闭、无合适母版（NONE）、低分（SKIP）、未设自定义招呼语；
  - 实时检测风控/验证码/每日上限，一旦触发立即熔断中止全部后续任务（绝不尝试绕过验证码）；
  - 零新增重依赖（仅依赖 Python 标准库 + requests + websocket-client）。
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import threading
import time
from datetime import datetime
from typing import Any, Callable
from urllib.parse import quote

try:
    import requests as _requests
except ImportError:  # pragma: no cover
    _requests = None

try:
    import websocket as _websocket
except ImportError:  # pragma: no cover
    _websocket = None


DEFAULT_CDP_PORT = 9222
DEFAULT_VIEWER_ORIGIN = "http://127.0.0.1:8765"
DEFAULT_MAX_COUNT = 15
DEFAULT_MIN_DELAY = 10.0
DEFAULT_MAX_DELAY = 20.0
DEFAULT_GREET_LOGS_DIR = os.path.expanduser("~/.boss-zhipin-scraper/greet_logs")

JOB_DETAIL_URL_RE = re.compile(
    r"https?://(?:www\.)?zhipin\.com/job_detail/([A-Za-z0-9~_-]+)\.html",
    re.IGNORECASE,
)

RISK_URL_MARKERS = (
    "/web/user/safe/verify-slider",
    "/web/user/safe/verify",
    "/web/user/login",
    "verify-slider",
)

RISK_TEXT_MARKERS = (
    "安全验证",
    "请完成安全验证",
    "滑块验证",
    "今日沟通次数已达上限",
    "沟通次数已达上限",
    "操作过于频繁",
    "您的账号存在异常",
    "账号异常",
    "请先登录",
)

_COMPANY_SUFFIX_RE = re.compile(
    r"(?:股份)?有限(?:责任)?公司|集团|科技|信息|网络|技术|深圳|北京|上海|广州|杭州|成都|（[^）]*）|\([^)]*\)|[\s·\-_.,，。]+"
)


def extract_encrypt_job_id(url: str) -> str:
    """Extract encrypt_job_id from a BOSS /job_detail/<id>.html URL."""
    m = JOB_DETAIL_URL_RE.search(str(url or "").strip())
    return m.group(1) if m else ""


def canonical_job_detail_url(url: str) -> str:
    """Return canonical https://www.zhipin.com/job_detail/<enc_id>.html or empty string."""
    enc_id = extract_encrypt_job_id(url)
    return f"https://www.zhipin.com/job_detail/{enc_id}.html" if enc_id else ""


def detect_risk_signal(url: str = "", page_text: str = "") -> str:
    """Return matched risk/CAPTCHA/limit marker string if detected, else empty string."""
    low_url = str(url or "").lower()
    for mk in RISK_URL_MARKERS:
        if mk in low_url:
            return f"URL触发风控/登录校验({mk})"
    text = str(page_text or "")
    for mk in RISK_TEXT_MARKERS:
        if mk in text:
            return f"页面提示风控/上限({mk})"
    return ""


def normalize_match_token(text: str) -> str:
    """Normalize company or job title for fuzzy anti-mismatch comparison."""
    cleaned = _COMPANY_SUFFIX_RE.sub("", str(text or "").strip().lower())
    return re.sub(r"[\s/\\|()（）\[\]【】·\-_,，。]+", "", cleaned)


def is_chat_target_matched(
    expected_company: str,
    expected_title: str,
    chat_header_text: str,
    expected_boss: str = "",
) -> bool:
    """Verify the active chat pane matches expected company, job title, or recruiter name (anti-mismatch)."""
    header_raw = str(chat_header_text or "").strip()
    if not header_raw:
        # Header not rendered / selector changed -> do not false-block if URL is /web/geek/chat
        return True
    header_norm = normalize_match_token(header_raw)
    if not header_norm:
        return True

    comp_norm = normalize_match_token(expected_company)
    title_norm = normalize_match_token(expected_title)
    # Extract clean recruiter name (e.g. "罗女士" from "罗女士 刚刚活跃" or "向晓宇 · 资深招聘")
    boss_first = re.split(r"[\s·|｜/]+", str(expected_boss or "").strip())[0]
    boss_norm = normalize_match_token(boss_first)

    if not comp_norm and not title_norm and not boss_norm:
        return True

    if comp_norm and len(comp_norm) >= 2 and (comp_norm in header_norm or header_norm in comp_norm):
        return True
    if title_norm and len(title_norm) >= 2 and (title_norm in header_norm or header_norm in title_norm):
        return True
    if boss_norm and len(boss_norm) >= 2 and boss_norm in header_norm:
        return True
    # Check partial 4-char core overlap on title (e.g. "AI产品经理" vs "高级AI产品经理")
    if title_norm and len(title_norm) >= 4:
        for i in range(0, len(title_norm) - 3):
            if title_norm[i : i + 4] in header_norm:
                return True
    return False


def is_greeting_already_in_messages(greeting_text: str, outgoing_messages: list[str]) -> bool:
    """Check if the first 20 non-whitespace chars of greeting_text already appear in sent bubbles."""
    compact_greet = re.sub(r"\s+", "", str(greeting_text or ""))
    if not compact_greet:
        return False
    probe = compact_greet[:20]
    for msg in outgoing_messages or []:
        compact_msg = re.sub(r"\s+", "", str(msg or ""))
        if probe and probe in compact_msg:
            return True
    return False


def evaluate_greet_decision(
    detail: dict[str, Any],
    score_result: dict[str, Any] | None,
) -> dict[str, Any]:
    """Pure decision engine implementing V3.3.1 user-confirmed skip/send/abort rules.

    Rules:
      1. Risk/CAPTCHA/Login -> ABORTED_RISK
      2. Closed job -> SKIPPED_CLOSED
      3. Already contacted ("继续沟通") -> SKIPPED_CONTACTED
      4. Missing "立即沟通" button -> SKIPPED_NO_BUTTON
      5. best_template == NONE or route_tier == SKIP -> SKIPPED_NO_TEMPLATE / SKIPPED_LOW_MATCH
      6. Missing custom_greeting for recommended template -> SKIPPED_NO_CUSTOM_GREETING
      7. Otherwise -> READY (send custom_greeting)
    """
    risk_reason = str(detail.get("risk_reason") or "").strip() or detect_risk_signal(
        detail.get("job_link", ""), detail.get("risk_text", "")
    )
    if risk_reason:
        return {
            "action": "abort",
            "status": "ABORTED_RISK",
            "template": "",
            "score": 0,
            "route_tier": "",
            "greeting_text": "",
            "reason": risk_reason,
        }

    chat_status = str(detail.get("boss_chat_status") or "unknown").strip().lower()
    job_status = str(detail.get("job_status") or "open").strip().lower()
    if job_status == "closed" or chat_status == "closed":
        return {
            "action": "skip",
            "status": "SKIPPED_CLOSED",
            "template": "",
            "score": 0,
            "route_tier": "",
            "greeting_text": "",
            "reason": "岗位已关闭/停招",
        }
    if chat_status == "contacted":
        return {
            "action": "skip",
            "status": "SKIPPED_CONTACTED",
            "template": "",
            "score": 0,
            "route_tier": "",
            "greeting_text": "",
            "reason": "BOSS已沟通过（继续沟通）",
        }
    if chat_status != "not_contacted":
        return {
            "action": "skip",
            "status": "SKIPPED_NO_BUTTON",
            "template": "",
            "score": 0,
            "route_tier": "",
            "greeting_text": "",
            "reason": "未检测到可见的「立即沟通」按钮",
        }

    match = (score_result or {}).get("match") or {}
    best_tpl = str(match.get("best_template") or "NONE").strip().upper()
    score = int(match.get("score") or 0)
    route_tier = str(match.get("route_tier") or "SKIP").strip().upper()

    if best_tpl not in ("M1", "M2", "M3"):
        return {
            "action": "skip",
            "status": "SKIPPED_NO_TEMPLATE",
            "template": best_tpl,
            "score": score,
            "route_tier": route_tier,
            "greeting_text": "",
            "reason": f"无合适母版（{best_tpl} · {score}分），按规则跳过",
        }

    if route_tier == "SKIP":
        return {
            "action": "skip",
            "status": "SKIPPED_LOW_MATCH",
            "template": best_tpl,
            "score": score,
            "route_tier": route_tier,
            "greeting_text": "",
            "reason": f"匹配度过低（{best_tpl} · {score}分 / SKIP），按规则跳过",
        }

    greetings = (score_result or {}).get("greetings") or {}
    by_id = greetings.get("by_id") or {}
    tpl_rec = by_id.get(best_tpl) or {}
    custom_greeting = str(tpl_rec.get("custom_greeting") or "").strip()
    if not custom_greeting:
        return {
            "action": "skip",
            "status": "SKIPPED_NO_CUSTOM_GREETING",
            "template": best_tpl,
            "score": score,
            "route_tier": route_tier,
            "greeting_text": "",
            "reason": f"母版 {best_tpl} 尚未设置自定义招呼语，按规则跳过",
        }

    return {
        "action": "send",
        "status": "READY",
        "template": best_tpl,
        "score": score,
        "route_tier": route_tier,
        "greeting_text": custom_greeting,
        "reason": f"匹配 {best_tpl}（{score}分），使用 {best_tpl} 自定义招呼语",
    }


def plan_target_tabs(
    cdp_pages: list[dict[str, Any]],
    target_urls: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Build ordered, deduplicated list of job detail targets.

    - When target_urls is provided (Mode A: ordinary Edge window pass-through):
      matches existing CDP pages by encrypt_job_id, or marks unopened URLs as mode='open'
      to be opened automatically in the 9222 debug window.
    - When target_urls is omitted (Mode B / CLI):
      selects all currently open /job_detail/*.html pages in the 9222 debug window.
    """
    by_enc_id: dict[str, dict[str, Any]] = {}
    ordered_cdp_jobs: list[dict[str, Any]] = []
    for p in cdp_pages or []:
        if not isinstance(p, dict):
            continue
        if p.get("type") not in (None, "", "page"):
            continue
        url = str(p.get("url") or "").strip()
        enc_id = extract_encrypt_job_id(url)
        if not enc_id or enc_id in by_enc_id:
            continue
        entry = {
            "mode": "attach",
            "target_id": str(p.get("id") or ""),
            "ws_url": str(p.get("webSocketDebuggerUrl") or ""),
            "url": url,
            "encrypt_job_id": enc_id,
            "page_title": str(p.get("title") or "").strip(),
            "opened_by_engine": False,
        }
        by_enc_id[enc_id] = entry
        ordered_cdp_jobs.append(entry)

    if target_urls is None:
        return ordered_cdp_jobs

    planned: list[dict[str, Any]] = []
    seen_enc: set[str] = set()
    for raw_url in target_urls:
        u = str(raw_url or "").strip()
        enc_id = extract_encrypt_job_id(u)
        if not enc_id or enc_id in seen_enc:
            continue
        seen_enc.add(enc_id)
        if enc_id in by_enc_id:
            planned.append(dict(by_enc_id[enc_id]))
        else:
            planned.append(
                {
                    "mode": "open",
                    "target_id": "",
                    "ws_url": "",
                    "url": u,
                    "encrypt_job_id": enc_id,
                    "page_title": "",
                    "opened_by_engine": True,
                }
            )
    return planned


# ============================================================
# CDP HTTP & WebSocket 传输层
# ============================================================


_CDP_HOST_CACHE: dict[int, str] = {}


def _cdp_candidate_hosts(cdp_port: int) -> list[str]:
    cached = _CDP_HOST_CACHE.get(int(cdp_port))
    candidates = ["127.0.0.1", "[::1]"]
    if cached and cached in candidates:
        candidates.remove(cached)
        candidates.insert(0, cached)
    return candidates


def _cdp_http_base(cdp_port: int) -> str:
    host = _CDP_HOST_CACHE.get(int(cdp_port), "127.0.0.1")
    return f"http://{host}:{int(cdp_port)}"


def check_cdp_health(cdp_port: int = DEFAULT_CDP_PORT, timeout: float = 2.5) -> dict[str, Any]:
    if _requests is None:
        return {"online": False, "error": "缺少 requests 依赖"}
    last_exc: Exception | None = None
    for host in _cdp_candidate_hosts(cdp_port):
        url = f"http://{host}:{int(cdp_port)}/json/version"
        try:
            resp = _requests.get(url, timeout=timeout)
            if resp.status_code != 200:
                last_exc = RuntimeError(f"CDP 返回状态码 {resp.status_code}")
                continue
            data = resp.json()
            _CDP_HOST_CACHE[int(cdp_port)] = host
            return {
                "online": True,
                "host": host,
                "browser": data.get("Browser", ""),
                "ws_url": data.get("webSocketDebuggerUrl", ""),
                "error": "",
            }
        except Exception as exc:
            last_exc = exc
            continue
    return {
        "online": False,
        "error": f"未检测到 Edge/Chrome {cdp_port} 调试端口（请先启动带 --remote-debugging-port={cdp_port} 的浏览器窗口）: {last_exc}",
    }


def list_cdp_pages(cdp_port: int = DEFAULT_CDP_PORT, timeout: float = 3.0) -> list[dict[str, Any]]:
    if _requests is None:
        raise RuntimeError("缺少 requests 依赖")
    last_exc: Exception | None = None
    for host in _cdp_candidate_hosts(cdp_port):
        try:
            resp = _requests.get(f"http://{host}:{int(cdp_port)}/json/list", timeout=timeout)
            resp.raise_for_status()
            _CDP_HOST_CACHE[int(cdp_port)] = host
            items = resp.json()
            if not isinstance(items, list):
                return []
            return [x for x in items if isinstance(x, dict) and x.get("type") == "page"]
        except Exception as exc:
            last_exc = exc
            continue
    raise last_exc or RuntimeError(f"无法读取 CDP 页面列表（端口 {cdp_port}）")


def create_cdp_tab(cdp_port: int, url: str, timeout: float = 6.0) -> dict[str, Any]:
    """Open a new tab in the 9222 debug browser (PUT /json/new with GET fallback)."""
    if _requests is None:
        raise RuntimeError("缺少 requests 依赖")
    encoded = quote(str(url), safe=":/?&=~_-%")
    endpoint = f"{_cdp_http_base(cdp_port)}/json/new?{encoded}"
    resp = _requests.put(endpoint, timeout=timeout)
    if resp.status_code == 405:
        resp = _requests.get(endpoint, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, dict) or not data.get("webSocketDebuggerUrl"):
        raise RuntimeError(f"打开新标签页失败，返回异常: {data}")
    return data


def close_cdp_tab(cdp_port: int, target_id: str, timeout: float = 3.0) -> bool:
    """Close a CDP tab safely (never closes the last remaining browser page)."""
    if not target_id or _requests is None:
        return False
    try:
        pages = list_cdp_pages(cdp_port, timeout=timeout)
        if len(pages) <= 1:
            return False
        endpoint = f"{_cdp_http_base(cdp_port)}/json/close/{target_id}"
        resp = _requests.put(endpoint, timeout=timeout)
        if resp.status_code == 405:
            resp = _requests.get(endpoint, timeout=timeout)
        return resp.status_code == 200
    except Exception:
        return False


class CDPTabSession:
    """Lightweight CDP WebSocket session for a single browser tab with auto-reconnect on navigation."""

    def __init__(self, ws_url: str, timeout: float = 15.0, cdp_port: int = DEFAULT_CDP_PORT, target_id: str = "") -> None:
        if _websocket is None:
            raise RuntimeError("缺少 websocket-client 依赖")
        self.ws_url = ws_url
        self.timeout = timeout
        self.cdp_port = cdp_port
        self.target_id = target_id
        self._msg_id = 0
        self.ws = self._connect(ws_url, timeout)

    @staticmethod
    def _connect(ws_url: str, timeout: float) -> Any:
        try:
            return _websocket.create_connection(ws_url, timeout=timeout)
        except OSError:
            if "://127.0.0.1:" in ws_url:
                alt = ws_url.replace("://127.0.0.1:", "://[::1]:", 1)
                return _websocket.create_connection(alt, timeout=timeout)
            if "://[::1]:" in ws_url:
                alt = ws_url.replace("://[::1]:", "://127.0.0.1:", 1)
                return _websocket.create_connection(alt, timeout=timeout)
            raise

    def reconnect(self) -> bool:
        """Reconnect WebSocket after Edge/Chrome navigation or renderer swap (WinError 10054)."""
        self.close()
        time.sleep(0.6)
        new_ws = self.ws_url
        if self.target_id and self.cdp_port:
            try:
                pages = list_cdp_pages(self.cdp_port, timeout=3.0)
                for p in pages:
                    if str(p.get("id") or "") == self.target_id and p.get("webSocketDebuggerUrl"):
                        new_ws = str(p["webSocketDebuggerUrl"])
                        break
            except Exception:
                pass
        if not new_ws:
            return False
        self.ws_url = new_ws
        self.ws = self._connect(new_ws, self.timeout)
        return True

    def close(self) -> None:
        try:
            self.ws.close()
        except Exception:
            pass

    def __enter__(self) -> "CDPTabSession":
        return self

    def __exit__(self, *_args: Any) -> None:
        self.close()

    def send(self, method: str, params: dict[str, Any] | None = None, timeout: float = 12.0) -> dict[str, Any]:
        last_err: Exception | None = None
        for attempt in range(2):
            self._msg_id += 1
            req_id = self._msg_id
            payload: dict[str, Any] = {"id": req_id, "method": method}
            if params:
                payload["params"] = params
            try:
                self.ws.settimeout(timeout)
                self.ws.send(json.dumps(payload))
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    raw = self.ws.recv()
                    if not raw:
                        continue
                    msg = json.loads(raw)
                    if msg.get("id") == req_id:
                        if "error" in msg:
                            raise RuntimeError(f"CDP {method} 失败: {msg['error']}")
                        return msg.get("result") or {}
                raise TimeoutError(f"CDP {method} 响应超时")
            except (ConnectionResetError, BrokenPipeError, OSError) as exc:
                last_err = exc
                if attempt == 0 and self.reconnect():
                    continue
                raise
            except Exception as exc:
                # websocket-client WebSocketConnectionClosedException / WebSocketTimeoutException
                cls_name = type(exc).__name__
                if attempt == 0 and ("Closed" in cls_name or "10054" in str(exc)):
                    last_err = exc
                    if self.reconnect():
                        continue
                raise
        raise last_err or RuntimeError(f"CDP {method} 失败")

    def eval_js(self, expression: str, *, await_promise: bool = False, timeout: float = 10.0) -> Any:
        res = self.send(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": await_promise,
            },
            timeout=timeout,
        )
        if res.get("exceptionDetails"):
            raise RuntimeError(f"JS 执行异常: {res['exceptionDetails']}")
        return (res.get("result") or {}).get("value")

    def activate(self) -> None:
        self.send("Page.bringToFront")

    def click_point(self, x: float, y: float, rand_fn: Callable[[float, float], float] = random.uniform) -> None:
        jx = float(x) + float(rand_fn(-3.0, 3.0))
        jy = float(y) + float(rand_fn(-2.0, 2.0))
        self.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": jx, "y": jy})
        time.sleep(0.05)
        self.send(
            "Input.dispatchMouseEvent",
            {"type": "mousePressed", "x": jx, "y": jy, "button": "left", "clickCount": 1},
        )
        time.sleep(0.06)
        self.send(
            "Input.dispatchMouseEvent",
            {"type": "mouseReleased", "x": jx, "y": jy, "button": "left", "clickCount": 1},
        )

    def insert_text(self, text: str) -> None:
        self.send("Input.insertText", {"text": str(text or "")})

    def press_enter(self) -> None:
        self.send(
            "Input.dispatchKeyEvent",
            {"type": "rawKeyDown", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, "nativeVirtualKeyCode": 13},
        )
        time.sleep(0.04)
        self.send(
            "Input.dispatchKeyEvent",
            {"type": "keyUp", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, "nativeVirtualKeyCode": 13},
        )


# ============================================================
# BOSS 页面 DOM 探测脚本（零注入副作用）
# ============================================================

_JS_EXTRACT_JOB_DETAIL = r"""
(() => {
  const clean = (s) => String(s || "").replace(/\r\n/g, "\n").replace(/[ \t]+/g, " ").replace(/\n{3,}/g, "\n\n").trim();
  const isVis = (el) => {
    if (!el) return false;
    const st = window.getComputedStyle(el);
    if (st.display === "none" || st.visibility === "hidden" || st.opacity === "0") return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const pickText = (sels) => {
    for (const sel of sels) {
      for (const n of document.querySelectorAll(sel)) {
        if (!isVis(n)) continue;
        const t = clean(n.innerText || n.textContent || "");
        if (t) return t;
      }
    }
    return "";
  };

  let title = pickText([".job-banner .name h1", ".info-primary .name h1", ".job-banner h1", "h1"]);
  let company = pickText([".sider-company .company-info a[title]", ".sider-company .company-info a", ".company-info a[title]", ".company-name"]);
  const docTitle = clean(document.title || "");
  const m1 = docTitle.match(/「(.+?)招聘」[_＿-](.+?)招聘/) || docTitle.match(/^(.+?)招聘[_＿-](.+?)招聘/);
  if (m1) {
    if (!title) title = clean(m1[1]);
    if (!company) company = clean(m1[2]);
  }
  const salary = pickText([".job-banner .salary", ".info-primary .salary", ".salary"]);
  const location = pickText([".job-banner .text-city", ".info-primary p a.text-city", ".location-address"]);
  const boss_name = pickText([".job-boss-info .name", ".boss-info-attr .name", ".detail-box .name"]);

  let jd = "";
  for (const sec of document.querySelectorAll(".job-detail-section, .job-sec")) {
    if (!isVis(sec)) continue;
    const h = sec.querySelector("h3, h2, .title");
    const ht = h ? clean(h.innerText || h.textContent || "") : "";
    if (ht.includes("职位描述")) {
      const inner = sec.querySelector(".job-sec-text, .desc, .text");
      if (inner && isVis(inner)) {
        const t = clean(inner.innerText || inner.textContent || "");
        if (t.length >= 15) { jd = t; break; }
      }
    }
  }
  if (!jd) jd = pickText([".job-sec-text", ".job-detail-section .desc"]);

  const skills = [];
  for (const n of document.querySelectorAll(".job-keyword-list li, .tag-list li")) {
    if (!isVis(n)) continue;
    const t = clean(n.innerText || n.textContent || "");
    if (t && !skills.includes(t) && t.length <= 24) skills.push(t);
  }

  let boss_chat_status = "unknown";
  let job_status = "open";
  const statusText = pickText([".job-status", ".job-banner .job-status", ".btn-startchat", ".op-btn-chat"]);
  if (/已关闭|停止招聘|已停招|已下线/.test(statusText)) {
    job_status = "closed";
    boss_chat_status = "closed";
  } else {
    for (const sel of [".btn-startchat", ".op-btn-chat", ".job-detail-op a", ".job-detail-op button", ".job-op a.btn", ".job-op button"]) {
      for (const n of document.querySelectorAll(sel)) {
        if (!isVis(n)) continue;
        const t = clean(n.innerText || n.textContent || "");
        if (t.includes("继续沟通")) { boss_chat_status = "contacted"; break; }
        if (t.includes("立即沟通")) { boss_chat_status = "not_contacted"; break; }
      }
      if (boss_chat_status !== "unknown") break;
    }
  }

  const bodyText = clean((document.body && document.body.innerText) || "").slice(0, 1200);
  return {
    ready: Boolean(document.readyState === "complete" && (jd.length >= 15 || boss_chat_status !== "unknown" || /verify|login/i.test(location.href))),
    job_link: location.href,
    title,
    company,
    salary,
    location,
    boss_name,
    jd,
    skills,
    boss_chat_status,
    job_status,
    risk_text: bodyText,
  };
})()
"""

_JS_FIND_START_CHAT_BTN = r"""
(() => {
  const isVis = (el) => {
    if (!el) return false;
    const st = window.getComputedStyle(el);
    if (st.display === "none" || st.visibility === "hidden" || st.opacity === "0") return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const sels = [".btn-startchat", ".op-btn-chat", ".job-detail-op a", ".job-detail-op button", ".job-op a.btn", ".job-op button"];
  for (const sel of sels) {
    for (const n of document.querySelectorAll(sel)) {
      if (!isVis(n)) continue;
      const t = (n.innerText || n.textContent || "").trim();
      if (t.includes("立即沟通")) {
        n.scrollIntoView({ block: "center", inline: "center" });
        const r = n.getBoundingClientRect();
        return { found: true, x: r.left + r.width / 2, y: r.top + r.height / 2, text: t };
      }
    }
  }
  return { found: false };
})()
"""

_JS_POLL_AFTER_START_CHAT = r"""
(() => {
  const isVis = (el) => {
    if (!el) return false;
    const st = window.getComputedStyle(el);
    if (st.display === "none" || st.visibility === "hidden" || parseFloat(st.opacity || "1") < 0.1) return false;
    const r = el.getBoundingClientRect();
    return r.width > 10 && r.height > 10;
  };
  const href = location.href || "";
  const bodyText = ((document.body && document.body.innerText) || "").slice(0, 1500);
  if (href.includes("/web/geek/chat")) {
    return { href, on_chat_page: true, continue_btn: { found: false }, body_text: bodyText };
  }

  const pickBtnInRoot = (root) => {
    // Prefer exact leaf clickable elements with text === "继续沟通"
    const candidates = Array.from(root.querySelectorAll("a, button, [role='button'], span, div"));
    const matches = [];
    for (const el of candidates) {
      if (!isVis(el)) continue;
      const t = (el.innerText || el.textContent || "").trim();
      if (t !== "继续沟通") continue;
      // Ensure it is a leaf (no child also has exact text "继续沟通")
      const hasChildMatch = Array.from(el.children || []).some(
        (c) => (c.innerText || c.textContent || "").trim() === "继续沟通"
      );
      if (hasChildMatch) continue;
      const r = el.getBoundingClientRect();
      if (r.width > 300 || r.height > 100) continue;
      const aEl = el.tagName === "A" ? el : el.closest("a");
      const cx = r.left + r.width / 2;
      const cy = r.top + r.height / 2;
      const topEl = document.elementFromPoint(cx, cy);
      matches.push({
        el,
        isAnchorOrBtn: el.tagName === "A" || el.tagName === "BUTTON" || Boolean(aEl),
        x: cx,
        y: cy,
        href: aEl && aEl.href ? String(aEl.href) : "",
        target: aEl && aEl.target ? String(aEl.target) : "",
        tag: el.tagName || "",
        cls: String(el.className || "").slice(0, 60),
        hitTag: topEl ? `${topEl.tagName}.${String(topEl.className || "").slice(0, 40)}` : "none",
        text: t,
      });
    }
    if (!matches.length) return null;
    matches.sort((a, b) => Number(b.isAnchorOrBtn) - Number(a.isAnchorOrBtn));
    const best = matches[0];
    return {
      found: true,
      x: best.x,
      y: best.y,
      href: best.href,
      target: best.target,
      tag: best.tag,
      cls: best.cls,
      hitTag: best.hitTag,
      text: best.text,
    };
  };

  // 1. Anchor strictly to the "已向BOSS发送消息" / "留在此页" dialog first (exact match to BOSS greet popup)
  const dialogRoots = document.querySelectorAll(
    ".greet-boss-dialog, .dialog-wrap, .dialog-con, .boss-popup__wrapper, .boss-dialog, [class*='dialog'], [class*='popup'], [class*='modal']"
  );
  for (const root of dialogRoots) {
    if (!isVis(root)) continue;
    const rt = (root.innerText || "").trim();
    if (!rt.includes("已向BOSS发送消息") && !rt.includes("留在此页") && !rt.includes("设置打招呼语")) continue;
    const picked = pickBtnInRoot(root);
    if (picked) {
      return { href, on_chat_page: false, continue_btn: picked, dialog_matched: true, body_text: bodyText };
    }
  }

  return { href, on_chat_page: false, continue_btn: { found: false }, dialog_matched: false, body_text: bodyText };
})()
"""

_JS_CLICK_CONTINUE_FALLBACK = r"""
(() => {
  const isVis = (el) => {
    if (!el) return false;
    const st = window.getComputedStyle(el);
    if (st.display === "none" || st.visibility === "hidden" || parseFloat(st.opacity || "1") < 0.1) return false;
    const r = el.getBoundingClientRect();
    return r.width > 10 && r.height > 10;
  };
  const roots = document.querySelectorAll(
    ".greet-boss-dialog, .dialog-wrap, .dialog-con, .boss-popup__wrapper, .boss-dialog, [class*='dialog'], [class*='popup'], [class*='modal']"
  );
  for (const root of roots) {
    if (!isVis(root)) continue;
    const rt = (root.innerText || "").trim();
    if (!rt.includes("已向BOSS发送消息") && !rt.includes("留在此页") && !rt.includes("设置打招呼语")) continue;
    for (const el of root.querySelectorAll("a, button, [role='button'], span, div")) {
      if (!isVis(el)) continue;
      if ((el.innerText || el.textContent || "").trim() !== "继续沟通") continue;
      const hasChildMatch = Array.from(el.children || []).some(
        (c) => (c.innerText || c.textContent || "").trim() === "继续沟通"
      );
      if (hasChildMatch) continue;
      const targetEl = el.closest("a, button") || el;
      if (targetEl.tagName === "A" && targetEl.target === "_blank") {
        targetEl.removeAttribute("target");
      }
      for (const evtType of ["pointerdown", "mousedown", "pointerup", "mouseup", "click"]) {
        targetEl.dispatchEvent(new MouseEvent(evtType, { bubbles: true, cancelable: true, view: window }));
      }
      if (typeof targetEl.click === "function") targetEl.click();
      return {
        clicked: true,
        tag: targetEl.tagName || "",
        cls: String(targetEl.className || "").slice(0, 60),
        href: (targetEl.tagName === "A" && targetEl.href) ? String(targetEl.href) : "",
      };
    }
  }
  return { clicked: false, href: "" };
})()
"""

_JS_CHECK_CHAT_READY = r"""
(() => {
  const isVis = (el) => {
    if (!el) return false;
    const st = window.getComputedStyle(el);
    if (st.display === "none" || st.visibility === "hidden" || st.opacity === "0") return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const href = location.href || "";
  const bodyText = ((document.body && document.body.innerText) || "").slice(0, 1500);
  if (!href.includes("/web/geek/chat")) {
    return { ready: false, href, body_text: bodyText };
  }
  const inputSels = ["#chat-input", ".chat-input", ".chat-editor [contenteditable='true']", ".message-controls [contenteditable='true']", "[contenteditable='true']"];
  let inputRect = null;
  for (const sel of inputSels) {
    for (const n of document.querySelectorAll(sel)) {
      if (!isVis(n)) continue;
      const r = n.getBoundingClientRect();
      if (r.width >= 120 && r.height >= 24) {
        inputRect = { x: r.left + Math.min(80, r.width / 2), y: r.top + Math.min(24, r.height / 2) };
        break;
      }
    }
    if (inputRect) break;
  }
  const headerSels = [
    ".chat-conversation .top-info",
    ".chat-conversation .chat-user",
    ".chat-conversation .position-content",
    ".chat-conversation .chat-position-content",
    ".chat-conversation .base-info",
    ".chat-position-content",
    ".position-content",
    ".conversation-box .top-info",
    ".conversation-main .top-info",
    ".user-list li.active",
    ".friend-content.active",
    "[class*='friend'][class*='active']",
  ];
  const headerParts = [];
  for (const sel of headerSels) {
    for (const n of document.querySelectorAll(sel)) {
      if (!isVis(n)) continue;
      const t = (n.innerText || n.textContent || "").replace(/\s+/g, " ").trim();
      if (t && t.length <= 240 && !headerParts.includes(t)) headerParts.push(t);
    }
  }
  // Anchor to the "查看职位" bar so we always capture both the job title row and company/HR row above it
  for (const n of document.querySelectorAll("a, span, div")) {
    if (!isVis(n)) continue;
    const nt = (n.innerText || "").trim();
    if (nt === "查看职位" || nt === "查看职位 >" || (nt.startsWith("查看职位") && nt.length <= 8)) {
      const bar = n.closest(".chat-position-content, .position-content, .top-info, .chat-user") || n.parentElement;
      if (bar) {
        const bt = (bar.innerText || "").replace(/\s+/g, " ").trim();
        if (bt && bt.length <= 240 && !headerParts.includes(bt)) headerParts.push(bt);
        if (bar.previousElementSibling) {
          const pt = (bar.previousElementSibling.innerText || "").replace(/\s+/g, " ").trim();
          if (pt && pt.length <= 240 && !headerParts.includes(pt)) headerParts.push(pt);
        }
        if (bar.parentElement) {
          const parentT = (bar.parentElement.innerText || "").replace(/\s+/g, " ").trim();
          if (parentT && parentT.length <= 260 && !headerParts.includes(parentT)) headerParts.push(parentT);
        }
      }
      break;
    }
  }
  const outgoing = [];
  for (const n of document.querySelectorAll(".item-myself .text, .item-myself .message-text, .message-item.item-myself, .chat-message .item-myself")) {
    const t = (n.innerText || n.textContent || "").trim();
    if (t) outgoing.push(t);
  }
  return {
    ready: Boolean(inputRect),
    href,
    input_rect: inputRect,
    chat_header: headerParts.join(" | "),
    outgoing_messages: outgoing,
    body_text: bodyText,
  };
})()
"""

_JS_FIND_SEND_BTN = r"""
(() => {
  const isVis = (el) => {
    if (!el) return false;
    const st = window.getComputedStyle(el);
    if (st.display === "none" || st.visibility === "hidden" || st.opacity === "0") return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  for (const sel of [".btn-send", ".send-btn", ".chat-op button", ".message-controls button", "button"]) {
    for (const n of document.querySelectorAll(sel)) {
      if (!isVis(n) || n.disabled) continue;
      const t = (n.innerText || n.textContent || "").trim();
      if (t === "发送") {
        const r = n.getBoundingClientRect();
        return { found: true, x: r.left + r.width / 2, y: r.top + r.height / 2 };
      }
    }
  }
  return { found: false };
})()
"""

_JS_DISPATCH_INPUT_EVENT = r"""
(() => {
  const el = document.activeElement;
  if (el) {
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }
  return true;
})()
"""


# ============================================================
# 默认 CDP 适配器与本地 HTTP 评分/记账适配器
# ============================================================


class DefaultCDPOps:
    """Real CDP operations wrapper (replaceable by Mock in offline unit tests)."""

    def check_health(self, cdp_port: int) -> dict[str, Any]:
        return check_cdp_health(cdp_port)

    def list_pages(self, cdp_port: int) -> list[dict[str, Any]]:
        return list_cdp_pages(cdp_port)

    def create_tab(self, cdp_port: int, url: str) -> dict[str, Any]:
        return create_cdp_tab(cdp_port, url)

    def close_tab(self, cdp_port: int, target_id: str) -> bool:
        return close_cdp_tab(cdp_port, target_id)

    def open_session(self, ws_url: str, cdp_port: int = DEFAULT_CDP_PORT, target_id: str = "") -> CDPTabSession:
        return CDPTabSession(ws_url, cdp_port=cdp_port, target_id=target_id)


def make_http_scorer(viewer_origin: str = DEFAULT_VIEWER_ORIGIN) -> Callable[[dict[str, Any]], dict[str, Any]]:
    origin = str(viewer_origin or DEFAULT_VIEWER_ORIGIN).rstrip("/")

    def _score(payload: dict[str, Any]) -> dict[str, Any]:
        if _requests is None:
            raise RuntimeError("缺少 requests 依赖")
        resp = _requests.post(
            f"{origin}/api/score-adhoc",
            json={**payload, "include_greetings": True, "include_signal": False},
            timeout=10.0,
        )
        resp.raise_for_status()
        return resp.json()

    return _score


def make_http_saver(viewer_origin: str = DEFAULT_VIEWER_ORIGIN) -> Callable[[dict[str, Any]], dict[str, Any]]:
    origin = str(viewer_origin or DEFAULT_VIEWER_ORIGIN).rstrip("/")

    def _save(payload: dict[str, Any]) -> dict[str, Any]:
        if _requests is None:
            raise RuntimeError("缺少 requests 依赖")
        resp = _requests.post(
            f"{origin}/api/save-extension-job",
            json=payload,
            timeout=10.0,
        )
        resp.raise_for_status()
        return resp.json()

    return _save


# ============================================================
# 批量自动打招呼管理器（供 server.py & CLI 共用）
# ============================================================


class BatchGreetManager:
    """Thread-safe batch greeting controller with preview, start, stop, status, and risk circuit breaker."""

    def __init__(
        self,
        *,
        cdp_ops: Any = None,
        scorer_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        saver_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        rand_fn: Callable[[float, float], float] = random.uniform,
        logs_dir: str = DEFAULT_GREET_LOGS_DIR,
    ) -> None:
        self.cdp_ops = cdp_ops or DefaultCDPOps()
        self.scorer_fn = scorer_fn or make_http_scorer()
        self.saver_fn = saver_fn or make_http_saver()
        self.sleep_fn = sleep_fn
        self.rand_fn = rand_fn
        self.logs_dir = logs_dir

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._worker: threading.Thread | None = None
        self._state: dict[str, Any] = {
            "state": "idle",  # idle | running | stopping | completed | stopped | aborted_risk
            "run_id": "",
            "cdp_port": DEFAULT_CDP_PORT,
            "started_at": "",
            "finished_at": "",
            "current_item": "",
            "error": "",
            "log_file": "",
            "progress": {"done": 0, "total": 0, "sent": 0, "skipped": 0, "failed": 0},
            "items": [],
        }

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._state, ensure_ascii=False))

    def _is_running_locked(self) -> bool:
        return self._state["state"] in ("running", "stopping")

    def _sleep_interruptible(self, seconds: float) -> bool:
        """Sleep up to `seconds`, returning True immediately if stop_event is triggered."""
        remaining = max(0.0, float(seconds))
        step = 0.25
        while remaining > 0:
            if self._stop_event.is_set():
                return True
            chunk = min(step, remaining)
            self.sleep_fn(chunk)
            remaining -= chunk
        return self._stop_event.is_set()

    def _extract_detail_from_session(self, session: Any, wait_ready_sec: float = 8.0) -> dict[str, Any]:
        deadline = time.monotonic() + wait_ready_sec
        last_detail: dict[str, Any] = {}
        while True:
            raw = session.eval_js(_JS_EXTRACT_JOB_DETAIL)
            if isinstance(raw, dict):
                last_detail = raw
                risk = detect_risk_signal(raw.get("job_link", ""), raw.get("risk_text", ""))
                if risk:
                    last_detail["risk_reason"] = risk
                    return last_detail
                if raw.get("ready"):
                    return last_detail
            if time.monotonic() >= deadline or self._stop_event.is_set():
                return last_detail
            self.sleep_fn(0.4)

    def preview(
        self,
        *,
        cdp_port: int = DEFAULT_CDP_PORT,
        target_urls: list[str] | None = None,
    ) -> dict[str, Any]:
        """Read-only preview of target job detail tabs (zero clicks, zero messages sent)."""
        health = self.cdp_ops.check_health(cdp_port)
        if not health.get("online"):
            return {
                "ok": False,
                "cdp_online": False,
                "error": health.get("error") or f"未检测到 {cdp_port} 调试端口",
                "total_tabs": 0,
                "sendable_count": 0,
                "pending_open_count": 0,
                "skipped_count": 0,
                "items": [],
            }

        pages = self.cdp_ops.list_pages(cdp_port)
        planned = plan_target_tabs(pages, target_urls=target_urls)

        items: list[dict[str, Any]] = []
        sendable = 0
        pending_open = 0
        skipped = 0

        for target in planned:
            if target["mode"] == "open":
                pending_open += 1
                items.append(
                    {
                        "url": target["url"],
                        "encrypt_job_id": target["encrypt_job_id"],
                        "mode": "open",
                        "title": target.get("page_title") or f"待打开岗位 ({target['encrypt_job_id'][:8]})",
                        "company": "",
                        "action": "pending_open",
                        "status": "PENDING_OPEN",
                        "template": "",
                        "score": 0,
                        "greeting_preview": "",
                        "reason": "将在调试窗口自动打开并按 M1–M3 匹配后决定发送或跳过",
                    }
                )
                continue

            try:
                with self.cdp_ops.open_session(target["ws_url"]) as sess:
                    detail = self._extract_detail_from_session(sess, wait_ready_sec=3.0)
                score_res = None
                if detail.get("boss_chat_status") == "not_contacted" and detail.get("jd"):
                    score_res = self.scorer_fn(
                        {
                            "title": detail.get("title", ""),
                            "company": detail.get("company", ""),
                            "salary": detail.get("salary", ""),
                            "location": detail.get("location", ""),
                            "jd": detail.get("jd", ""),
                            "skills": detail.get("skills", []),
                            "job_url": detail.get("job_link", target["url"]),
                            "source": "batch_greet_preview",
                        }
                    )
                dec = evaluate_greet_decision(detail, score_res)
                if dec["action"] == "send":
                    sendable += 1
                else:
                    skipped += 1
                items.append(
                    {
                        "url": target["url"],
                        "encrypt_job_id": target["encrypt_job_id"],
                        "mode": "attach",
                        "title": detail.get("title") or target.get("page_title") or "未识别岗位",
                        "company": detail.get("company") or "",
                        "action": dec["action"],
                        "status": dec["status"],
                        "template": dec["template"],
                        "score": dec["score"],
                        "greeting_preview": dec["greeting_text"][:36],
                        "reason": dec["reason"],
                    }
                )
            except Exception as exc:
                skipped += 1
                items.append(
                    {
                        "url": target["url"],
                        "encrypt_job_id": target["encrypt_job_id"],
                        "mode": "attach",
                        "title": target.get("page_title") or "读取失败",
                        "company": "",
                        "action": "skip",
                        "status": "PREVIEW_ERROR",
                        "template": "",
                        "score": 0,
                        "greeting_preview": "",
                        "reason": f"预检读取异常: {exc}",
                    }
                )

        return {
            "ok": True,
            "cdp_online": True,
            "browser": health.get("browser", ""),
            "total_tabs": len(planned),
            "sendable_count": sendable,
            "pending_open_count": pending_open,
            "skipped_count": skipped,
            "items": items,
        }

    def start(
        self,
        *,
        cdp_port: int = DEFAULT_CDP_PORT,
        target_urls: list[str] | None = None,
        max_count: int = DEFAULT_MAX_COUNT,
        min_delay: float = DEFAULT_MIN_DELAY,
        max_delay: float = DEFAULT_MAX_DELAY,
        close_after_send: bool = True,
        sync_local: bool = True,
        blocking: bool = False,
    ) -> dict[str, Any]:
        health = self.cdp_ops.check_health(cdp_port)
        if not health.get("online"):
            raise RuntimeError(health.get("error") or f"未检测到 {cdp_port} 调试端口")

        pages = self.cdp_ops.list_pages(cdp_port)
        planned = plan_target_tabs(pages, target_urls=target_urls)
        if not planned:
            raise ValueError("当前未检测到可处理的 BOSS 岗位详情页（/job_detail/*.html）")

        safe_max = max(1, min(50, int(max_count or DEFAULT_MAX_COUNT)))
        safe_min_delay = max(1.0, float(min_delay if min_delay is not None else DEFAULT_MIN_DELAY))
        safe_max_delay = max(safe_min_delay, float(max_delay if max_delay is not None else DEFAULT_MAX_DELAY))

        with self._lock:
            if self._is_running_locked():
                raise RuntimeError("已有批量自动打招呼任务正在运行，请先停止或等待完成")
            self._stop_event.clear()
            run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
            self._state = {
                "state": "running",
                "run_id": run_id,
                "cdp_port": int(cdp_port),
                "started_at": datetime.now().isoformat(timespec="seconds"),
                "finished_at": "",
                "current_item": "正在初始化任务...",
                "error": "",
                "log_file": "",
                "progress": {"done": 0, "total": len(planned), "sent": 0, "skipped": 0, "failed": 0},
                "items": [],
            }

        args = (
            run_id,
            int(cdp_port),
            planned,
            safe_max,
            safe_min_delay,
            safe_max_delay,
            bool(close_after_send),
            bool(sync_local),
        )
        if blocking:
            self._run_worker(*args)
            return self.get_status()

        worker = threading.Thread(target=self._run_worker, args=args, daemon=True, name=f"batch-greet-{run_id}")
        self._worker = worker
        worker.start()
        return self.get_status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            if self._state["state"] == "running":
                self._stop_event.set()
                self._state["state"] = "stopping"
                self._state["current_item"] = "已收到停止指令，正在安全收尾..."
            elif self._state["state"] == "stopping":
                self._stop_event.set()
            return json.loads(json.dumps(self._state, ensure_ascii=False))

    def _execute_single_target(
        self,
        cdp_port: int,
        target: dict[str, Any],
        *,
        close_after_send: bool,
        sync_local: bool,
    ) -> dict[str, Any]:
        target_id = target.get("target_id", "")
        ws_url = target.get("ws_url", "")
        opened_by_engine = bool(target.get("opened_by_engine"))

        if target["mode"] == "open":
            created = self.cdp_ops.create_tab(cdp_port, target["url"])
            target_id = str(created.get("id") or "")
            ws_url = str(created.get("webSocketDebuggerUrl") or "")
            opened_by_engine = True
            self._sleep_interruptible(1.5)

        rec: dict[str, Any] = {
            "url": target["url"],
            "encrypt_job_id": target["encrypt_job_id"],
            "mode": target["mode"],
            "title": target.get("page_title") or "",
            "company": "",
            "template": "",
            "score": 0,
            "status": "",
            "reason": "",
            "closed_tab": False,
            "local_synced": False,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
        }

        should_close_tab = False
        step = "init"
        try:
            step = "open_session"
            try:
                session_ctx = self.cdp_ops.open_session(ws_url, cdp_port=cdp_port, target_id=target_id)
            except TypeError:
                session_ctx = self.cdp_ops.open_session(ws_url)
            with session_ctx as sess:
                step = "activate"
                sess.activate()
                if self._sleep_interruptible(float(self.rand_fn(0.6, 1.1))):
                    rec["status"] = "STOPPED"
                    rec["reason"] = "用户手动停止"
                    return rec

                step = "extract_detail"
                detail = self._extract_detail_from_session(sess, wait_ready_sec=8.0)
                rec["title"] = detail.get("title") or rec["title"] or "未识别岗位"
                rec["company"] = detail.get("company") or ""

                step = "score_jd"
                score_res = None
                if not detail.get("risk_reason") and detail.get("boss_chat_status") == "not_contacted" and detail.get("jd"):
                    score_res = self.scorer_fn(
                        {
                            "title": detail.get("title", ""),
                            "company": detail.get("company", ""),
                            "salary": detail.get("salary", ""),
                            "location": detail.get("location", ""),
                            "jd": detail.get("jd", ""),
                            "skills": detail.get("skills", []),
                            "job_url": detail.get("job_link", target["url"]),
                            "source": "extension_boss",
                        }
                    )

                dec = evaluate_greet_decision(detail, score_res)
                rec["template"] = dec["template"]
                rec["score"] = dec["score"]
                if dec["action"] == "abort":
                    rec["status"] = dec["status"]
                    rec["reason"] = dec["reason"]
                    return rec
                if dec["action"] != "send":
                    rec["status"] = dec["status"]
                    rec["reason"] = dec["reason"]
                    # If we temporarily opened this tab in the debug window for a skipped job, close it cleanly
                    if opened_by_engine:
                        should_close_tab = True
                    return rec

                greeting_text = dec["greeting_text"]

                # Step 1: Click 「立即沟通」
                step = "click_start_chat"
                btn_info = sess.eval_js(_JS_FIND_START_CHAT_BTN) or {}
                if not btn_info.get("found"):
                    rec["status"] = "FAILED_NO_START_BTN"
                    rec["reason"] = "未定位到「立即沟通」按钮坐标"
                    return rec

                sess.click_point(btn_info["x"], btn_info["y"], rand_fn=self.rand_fn)

                # Step 2: Poll for dialog 「继续沟通」 or direct navigation to /web/geek/chat
                step = "poll_continue_dialog"
                poll_deadline = time.monotonic() + 8.0
                clicked_continue = False
                on_chat = False
                continue_href = ""
                debug_info: dict[str, Any] = {}
                pages_before_continue = {str(p.get("id") or "") for p in self.cdp_ops.list_pages(cdp_port)}

                while time.monotonic() < poll_deadline:
                    if self._stop_event.is_set():
                        rec["status"] = "STOPPED"
                        rec["reason"] = "用户手动停止"
                        return rec
                    st = sess.eval_js(_JS_POLL_AFTER_START_CHAT) or {}
                    risk = detect_risk_signal(st.get("href", ""), st.get("body_text", ""))
                    if risk:
                        rec["status"] = "ABORTED_RISK"
                        rec["reason"] = risk
                        return rec
                    if st.get("on_chat_page"):
                        on_chat = True
                        break
                    cbtn = st.get("continue_btn") or {}
                    if cbtn.get("found"):
                        if self._sleep_interruptible(float(self.rand_fn(0.8, 1.4))):
                            rec["status"] = "STOPPED"
                            rec["reason"] = "用户手动停止"
                            return rec
                        # Re-read fresh coordinates AFTER sleep (avoid stale coords during dialog animation)
                        st_fresh = sess.eval_js(_JS_POLL_AFTER_START_CHAT) or {}
                        cbtn_fresh = (st_fresh.get("continue_btn") or {}) if st_fresh.get("continue_btn") else cbtn
                        if not cbtn_fresh.get("found"):
                            cbtn_fresh = cbtn
                        step = "click_continue_chat"
                        continue_href = str(cbtn_fresh.get("href") or "")
                        debug_info["continue_btn"] = {
                            "tag": cbtn_fresh.get("tag", ""),
                            "cls": cbtn_fresh.get("cls", ""),
                            "hitTag": cbtn_fresh.get("hitTag", ""),
                            "href": continue_href,
                            "target": cbtn_fresh.get("target", ""),
                            "x": round(float(cbtn_fresh.get("x") or 0), 1),
                            "y": round(float(cbtn_fresh.get("y") or 0), 1),
                        }
                        if cbtn_fresh.get("target") == "_blank":
                            fb = sess.eval_js(_JS_CLICK_CONTINUE_FALLBACK)
                            if isinstance(fb, dict):
                                debug_info["fallback"] = fb
                                if not continue_href and fb.get("href"):
                                    continue_href = str(fb["href"])
                        else:
                            sess.click_point(cbtn_fresh["x"], cbtn_fresh["y"], rand_fn=self.rand_fn)
                            self.sleep_fn(1.2)
                            st_after = sess.eval_js(_JS_POLL_AFTER_START_CHAT) or {}
                            if not st_after.get("on_chat_page") and (st_after.get("continue_btn") or {}).get("found"):
                                fb = sess.eval_js(_JS_CLICK_CONTINUE_FALLBACK)
                                if isinstance(fb, dict):
                                    debug_info["fallback"] = fb
                                    if not continue_href and fb.get("href"):
                                        continue_href = str(fb["href"])
                        clicked_continue = True
                        break
                    self.sleep_fn(0.4)

                if not on_chat and not clicked_continue:
                    rec["status"] = "FAILED_DIALOG_TIMEOUT"
                    rec["reason"] = "点击「立即沟通」后未出现「继续沟通」弹窗且未跳转聊天页"
                    return rec

                # Step 3: Wait for /web/geek/chat (either in current tab OR newly opened chat tab)
                step = "wait_chat_ready"
                chat_deadline = time.monotonic() + 12.0
                chat_state: dict[str, Any] = {}
                navigated_direct = False
                chat_sess = sess
                extra_chat_sess = None
                old_detail_target_id = ""
                try:
                    while time.monotonic() < chat_deadline:
                        if self._stop_event.is_set():
                            rec["status"] = "STOPPED"
                            rec["reason"] = "用户手动停止"
                            return rec
                        st = chat_sess.eval_js(_JS_CHECK_CHAT_READY) or {}
                        risk = detect_risk_signal(st.get("href", ""), st.get("body_text", ""))
                        if risk:
                            rec["status"] = "ABORTED_RISK"
                            rec["reason"] = risk
                            return rec
                        if st.get("ready"):
                            chat_state = st
                            break

                        # Check if BOSS opened /web/geek/chat in a brand-new tab via window.open()
                        if extra_chat_sess is None and "/web/geek/chat" not in str(st.get("href") or ""):
                            for p in self.cdp_ops.list_pages(cdp_port):
                                pid = str(p.get("id") or "")
                                purl = str(p.get("url") or "")
                                if pid and pid not in pages_before_continue and "/web/geek/chat" in purl and p.get("webSocketDebuggerUrl"):
                                    debug_info["switched_to_new_chat_tab"] = purl
                                    try:
                                        extra_chat_sess = self.cdp_ops.open_session(p["webSocketDebuggerUrl"], cdp_port=cdp_port, target_id=pid)
                                    except TypeError:
                                        extra_chat_sess = self.cdp_ops.open_session(p["webSocketDebuggerUrl"])
                                    extra_chat_sess.activate()
                                    chat_sess = extra_chat_sess
                                    old_detail_target_id = target_id
                                    target_id = pid
                                    break

                        if (
                            extra_chat_sess is None
                            and not navigated_direct
                            and continue_href
                            and "/web/geek/chat" in continue_href
                            and "/web/geek/chat" not in str(st.get("href") or "")
                            and (chat_deadline - time.monotonic()) < 9.0
                        ):
                            navigated_direct = True
                            chat_sess.eval_js(f"location.href = {json.dumps(continue_href)}")
                        self.sleep_fn(0.5)

                    if not chat_state.get("ready"):
                        debug_info["final_url"] = str((chat_sess.eval_js("location.href") or ""))
                        rec["debug"] = debug_info
                        rec["status"] = "FAILED_CHAT_TIMEOUT"
                        c_dbg = debug_info.get("continue_btn") or {}
                        rec["reason"] = (
                            f"消息页输入框加载超时（匹配按钮={c_dbg.get('tag','')}.{c_dbg.get('cls','')} "
                            f"命中={c_dbg.get('hitTag','')} 当前页={debug_info['final_url'][:45]}）"
                        )
                        return rec

                    # Step 4: Anti-mismatch & duplicate message guard (allow up to 3s for async chat header hydration)
                    step = "verify_chat_target"
                    expected_boss = str(detail.get("boss_name") or "").strip()
                    hydrate_deadline = time.monotonic() + 3.0
                    while not is_chat_target_matched(
                        rec["company"], rec["title"], chat_state.get("chat_header", ""), expected_boss=expected_boss
                    ):
                        if time.monotonic() >= hydrate_deadline or self._stop_event.is_set():
                            break
                        self.sleep_fn(0.5)
                        st_re = chat_sess.eval_js(_JS_CHECK_CHAT_READY) or {}
                        if st_re.get("ready"):
                            chat_state = st_re

                    if not is_chat_target_matched(
                        rec["company"], rec["title"], chat_state.get("chat_header", ""), expected_boss=expected_boss
                    ):
                        rec["status"] = "FAILED_CHAT_MISMATCH"
                        rec["reason"] = f"聊天对象核对不一致（页头：{chat_state.get('chat_header', '')[:40]}），已放弃发送防串人"
                        return rec

                    if is_greeting_already_in_messages(greeting_text, chat_state.get("outgoing_messages") or []):
                        rec["status"] = "SKIPPED_ALREADY_SENT"
                        rec["reason"] = "聊天记录中已包含该自定义招呼语，跳过重复发送"
                        if close_after_send:
                            should_close_tab = True
                        return rec

                    # Step 5: Focus input, insert custom greeting, click send
                    step = "send_custom_greeting"
                    in_rect = chat_state["input_rect"]
                    chat_sess.click_point(in_rect["x"], in_rect["y"], rand_fn=self.rand_fn)
                    self.sleep_fn(0.25)
                    chat_sess.insert_text(greeting_text)
                    chat_sess.eval_js(_JS_DISPATCH_INPUT_EVENT)
                    if self._sleep_interruptible(float(self.rand_fn(0.8, 1.5))):
                        rec["status"] = "STOPPED"
                        rec["reason"] = "用户手动停止（已填入但未发送）"
                        return rec

                    send_btn = chat_sess.eval_js(_JS_FIND_SEND_BTN) or {}
                    if send_btn.get("found"):
                        chat_sess.click_point(send_btn["x"], send_btn["y"], rand_fn=self.rand_fn)
                    else:
                        chat_sess.press_enter()

                    # Confirm message appeared in outgoing bubbles
                    step = "confirm_sent"
                    confirm_deadline = time.monotonic() + 4.0
                    confirmed = False
                    while time.monotonic() < confirm_deadline:
                        st2 = chat_sess.eval_js(_JS_CHECK_CHAT_READY) or {}
                        risk = detect_risk_signal(st2.get("href", ""), st2.get("body_text", ""))
                        if risk:
                            rec["status"] = "ABORTED_RISK"
                            rec["reason"] = risk
                            return rec
                        if is_greeting_already_in_messages(greeting_text, st2.get("outgoing_messages") or []):
                            confirmed = True
                            break
                        self.sleep_fn(0.4)

                    rec["status"] = "SENT"
                    rec["reason"] = (
                        f"已发送 {dec['template']} 自定义招呼语"
                        if confirmed
                        else f"已触发发送 {dec['template']} 自定义招呼语（请按需复核）"
                    )

                    # Step 6: Sync local annotation to "已打招呼待回复"
                    if sync_local:
                        try:
                            self.saver_fn(
                                {
                                    "title": detail.get("title", ""),
                                    "company": detail.get("company", ""),
                                    "salary": detail.get("salary", ""),
                                    "location": detail.get("location", ""),
                                    "jd": detail.get("jd", ""),
                                    "skills": detail.get("skills", []),
                                    "job_url": detail.get("job_link", target["url"]),
                                    "boss_chat_status": "contacted",
                                    "auto_star": True,
                                    "status": "已打招呼待回复",
                                }
                            )
                            rec["local_synced"] = True
                        except Exception:
                            rec["local_synced"] = False

                    if close_after_send:
                        should_close_tab = True
                        if old_detail_target_id:
                            self.cdp_ops.close_tab(cdp_port, old_detail_target_id)
                        self.sleep_fn(0.8)

                    return rec
                finally:
                    if extra_chat_sess is not None:
                        try:
                            extra_chat_sess.close()
                        except Exception:
                            pass
        except Exception as exc:
            rec["status"] = "FAILED_ERROR"
            rec["reason"] = f"执行异常({step}): {exc}"
            return rec
        finally:
            if should_close_tab and target_id:
                rec["closed_tab"] = bool(self.cdp_ops.close_tab(cdp_port, target_id))

    def _write_log(self, state_snapshot: dict[str, Any]) -> str:
        try:
            os.makedirs(self.logs_dir, exist_ok=True)
            fname = f"batch_greet_{state_snapshot.get('run_id') or datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
            fpath = os.path.join(self.logs_dir, fname)
            with open(fpath, "w", encoding="utf-8") as f:
                json.dump(state_snapshot, f, ensure_ascii=False, indent=2)
            return fpath
        except OSError:
            return ""

    def _run_worker(
        self,
        run_id: str,
        cdp_port: int,
        planned: list[dict[str, Any]],
        max_count: int,
        min_delay: float,
        max_delay: float,
        close_after_send: bool,
        sync_local: bool,
    ) -> None:
        final_state = "completed"
        final_error = ""
        sent_count = 0

        try:
            for idx, target in enumerate(planned):
                if self._stop_event.is_set():
                    final_state = "stopped"
                    break
                if sent_count >= max_count:
                    final_error = f"已达到单次发送上限（{max_count} 个），自动停止保护账号安全"
                    break

                with self._lock:
                    self._state["current_item"] = f"正在处理 ({idx + 1}/{len(planned)})：{target.get('page_title') or target['encrypt_job_id'][:8]}"

                rec = self._execute_single_target(
                    cdp_port,
                    target,
                    close_after_send=close_after_send,
                    sync_local=sync_local,
                )

                with self._lock:
                    self._state["items"].append(rec)
                    self._state["progress"]["done"] += 1
                    st = rec["status"]
                    if st == "SENT":
                        sent_count += 1
                        self._state["progress"]["sent"] += 1
                    elif st.startswith("SKIPPED_"):
                        self._state["progress"]["skipped"] += 1
                    elif st == "ABORTED_RISK":
                        self._state["progress"]["failed"] += 1
                    elif st != "STOPPED":
                        self._state["progress"]["failed"] += 1

                if rec["status"] == "ABORTED_RISK":
                    final_state = "aborted_risk"
                    final_error = rec["reason"]
                    break
                if rec["status"] == "STOPPED" or self._stop_event.is_set():
                    final_state = "stopped"
                    break

                # Cooldown only after an actual send and when more items remain
                if rec["status"] == "SENT" and idx < len(planned) - 1 and sent_count < max_count:
                    wait_sec = float(self.rand_fn(min_delay, max_delay))
                    with self._lock:
                        self._state["current_item"] = f"防风控冷却 {wait_sec:.0f}s 后继续下一岗位..."
                    if self._sleep_interruptible(wait_sec):
                        final_state = "stopped"
                        break
        except Exception as exc:
            final_state = "stopped"
            final_error = f"批量任务异常中止: {exc}"
        finally:
            with self._lock:
                self._state["state"] = final_state
                self._state["finished_at"] = datetime.now().isoformat(timespec="seconds")
                self._state["current_item"] = ""
                if final_error:
                    self._state["error"] = final_error
                snapshot = json.loads(json.dumps(self._state, ensure_ascii=False))
            log_path = self._write_log(snapshot)
            with self._lock:
                self._state["log_file"] = log_path


# ============================================================
# CLI 入口（支持 --dry-run 只读预览与正式运行）
# ============================================================


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BOSS 直聘已打开岗位标签页批量自动打招呼脚本（V3.3.1）")
    parser.add_argument("--cdp-port", type=int, default=DEFAULT_CDP_PORT, help="Edge/Chrome CDP 调试端口（默认 9222）")
    parser.add_argument("--viewer-origin", default=DEFAULT_VIEWER_ORIGIN, help="本地评分引擎地址（默认 http://127.0.0.1:8765）")
    parser.add_argument("--dry-run", action="store_true", help="仅扫描并输出预览清单，不执行任何点击或发送")
    parser.add_argument("--max-count", type=int, default=DEFAULT_MAX_COUNT, help="单次最多发送岗位数（默认 15）")
    parser.add_argument("--min-delay", type=float, default=DEFAULT_MIN_DELAY, help="岗位间最小冷却秒数（默认 10）")
    parser.add_argument("--max-delay", type=float, default=DEFAULT_MAX_DELAY, help="岗位间最大冷却秒数（默认 20）")
    parser.add_argument("--keep-tabs", action="store_true", help="发送成功后保留标签页不自动关闭")
    parser.add_argument("--no-sync-local", action="store_true", help="发送后不同步写入本地岗位库")
    parser.add_argument("--yes", action="store_true", help="跳过终端 y/N 二次确认直接启动")
    args = parser.parse_args(argv)

    mgr = BatchGreetManager(
        scorer_fn=make_http_scorer(args.viewer_origin),
        saver_fn=make_http_saver(args.viewer_origin),
    )

    prev = mgr.preview(cdp_port=args.cdp_port)
    if not prev.get("ok"):
        print(f"[ERROR] {prev.get('error')}", file=sys.stderr)
        return 1

    print(f"扫描完成：共发现 {prev['total_tabs']} 个 BOSS 岗位详情页 | 预计发送 {prev['sendable_count']} | 跳过 {prev['skipped_count']}")
    for idx, it in enumerate(prev["items"], 1):
        tag = "✅ 可发" if it["action"] == "send" else "⏭ 跳过"
        print(f"  {idx:02d}. [{tag}] {it['company']} - {it['title']} | {it['template'] or '-'}({it['score']}分) | {it['reason']}")

    if args.dry_run:
        return 0
    if prev["sendable_count"] == 0:
        print("没有符合发送条件的岗位，退出。")
        return 0

    if not args.yes:
        ans = input(f"\n确认对上述 {min(prev['sendable_count'], args.max_count)} 个岗位依次自动打招呼？(y/N): ").strip().lower()
        if ans != "y":
            print("已取消执行。")
            return 0

    res = mgr.start(
        cdp_port=args.cdp_port,
        max_count=args.max_count,
        min_delay=args.min_delay,
        max_delay=args.max_delay,
        close_after_send=not args.keep_tabs,
        sync_local=not args.no_sync_local,
        blocking=True,
    )
    prog = res["progress"]
    print(f"\n执行结束（{res['state']}）：已发 {prog['sent']} | 跳过 {prog['skipped']} | 失败 {prog['failed']}")
    if res.get("error"):
        print(f"[WARN] {res['error']}")
    if res.get("log_file"):
        print(f"执行日志：{res['log_file']}")
    return 0 if res["state"] == "completed" else 2


if __name__ == "__main__":
    sys.exit(main())
