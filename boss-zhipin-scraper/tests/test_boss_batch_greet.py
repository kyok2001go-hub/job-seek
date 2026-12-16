#!/usr/bin/env python3
"""Offline Mock unit tests for V3.3.1 boss_batch_greet engine and viewer API endpoints.

Strictly uses synthetic mock data only — zero real BOSS pages, zero real network calls.
"""

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import boss_batch_greet as bg
from viewer.server import create_server


class FakeCDPSession:
    """In-memory programmable CDP tab session for deterministic offline state machine tests."""

    def __init__(self, scenario: dict):
        self.scenario = scenario
        self.activated = False
        self.clicks = []
        self.inserted_texts = []
        self.enter_pressed = False
        self._stage = "detail"  # detail -> after_start -> chat -> sent

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        pass

    def activate(self):
        self.activated = True

    def click_point(self, x, y, rand_fn=None):
        self.clicks.append((round(float(x), 1), round(float(y), 1)))
        if self._stage == "detail":
            self._stage = "after_start"
        elif self._stage == "after_start":
            self._stage = "chat"
        elif self._stage == "chat_focused":
            self._stage = "sent"
        elif self._stage == "chat":
            self._stage = "chat_focused"

    def insert_text(self, text):
        self.inserted_texts.append(text)

    def press_enter(self):
        self.enter_pressed = True
        self._stage = "sent"

    def eval_js(self, expr, **_kwargs):
        if "boss_chat_status" in expr:
            return dict(self.scenario["detail"])
        if "立即沟通" in expr and "scrollIntoView" in expr:
            return self.scenario.get("start_btn", {"found": True, "x": 200, "y": 120, "text": "立即沟通"})
        if "on_chat_page" in expr:
            if self._stage in ("chat", "chat_focused", "sent"):
                return {
                    "href": "https://www.zhipin.com/web/geek/chat",
                    "on_chat_page": True,
                    "continue_btn": {"found": False},
                    "body_text": "",
                }
            if self.scenario.get("risk_after_click"):
                return {
                    "href": "https://www.zhipin.com/web/user/safe/verify-slider",
                    "on_chat_page": False,
                    "continue_btn": {"found": False},
                    "body_text": "请完成安全验证",
                }
            return {
                "href": self.scenario["detail"]["job_link"],
                "on_chat_page": False,
                "continue_btn": {"found": True, "x": 320, "y": 240, "text": "继续沟通"},
                "body_text": "已向BOSS发送消息",
            }
        if "input_rect" in expr:
            outgoing = list(self.scenario.get("initial_outgoing", []))
            if self._stage == "sent" and self.inserted_texts:
                outgoing.append(self.inserted_texts[-1])
            return {
                "ready": True,
                "href": "https://www.zhipin.com/web/geek/chat",
                "input_rect": {"x": 500, "y": 600},
                "chat_header": self.scenario.get("chat_header", ""),
                "outgoing_messages": outgoing,
                "body_text": "",
            }
        if 't === "发送"' in expr:
            return {"found": True, "x": 780, "y": 660}
        return True


class FakeCDPOps:
    """In-memory mock CDP transport tracking opened/closed tabs."""

    def __init__(self, pages: list[dict], scenarios_by_ws: dict[str, dict], online: bool = True):
        self.pages = list(pages)
        self.scenarios_by_ws = dict(scenarios_by_ws)
        self.online = online
        self.created_urls = []
        self.closed_ids = []
        self.sessions_by_ws = {}

    def check_health(self, cdp_port):
        if not self.online:
            return {"online": False, "error": f"未检测到 {cdp_port} 调试端口"}
        return {"online": True, "browser": "Edge/Mock", "ws_url": "ws://mock/browser", "error": ""}

    def list_pages(self, _cdp_port):
        return list(self.pages)

    def create_tab(self, _cdp_port, url):
        self.created_urls.append(url)
        enc = bg.extract_encrypt_job_id(url)
        tid = f"opened_{enc}"
        ws = f"ws://mock/{enc}"
        page = {"id": tid, "type": "page", "url": url, "webSocketDebuggerUrl": ws, "title": f"Mock {enc}"}
        self.pages.append(page)
        return page

    def close_tab(self, _cdp_port, target_id):
        if len(self.pages) <= 1:
            return False
        self.closed_ids.append(target_id)
        self.pages = [p for p in self.pages if p.get("id") != target_id]
        return True

    def open_session(self, ws_url):
        sess = FakeCDPSession(self.scenarios_by_ws[ws_url])
        self.sessions_by_ws[ws_url] = sess
        return sess


class BatchGreetEngineTests(unittest.TestCase):
    def test_plan_target_tabs_mode_a_and_mode_b(self):
        cdp_pages = [
            {"id": "t1", "type": "page", "url": "https://www.zhipin.com/job_detail/encAAA111.html?lid=1", "webSocketDebuggerUrl": "ws://1", "title": "岗位1"},
            {"id": "t2", "type": "page", "url": "https://www.zhipin.com/job_detail/encAAA111.html?lid=2", "webSocketDebuggerUrl": "ws://2", "title": "重复岗位1"},
            {"id": "t3", "type": "page", "url": "https://www.zhipin.com/web/geek/chat", "webSocketDebuggerUrl": "ws://3", "title": "消息"},
            {"id": "t4", "type": "background_page", "url": "https://www.zhipin.com/job_detail/encBG999.html", "webSocketDebuggerUrl": "ws://4"},
        ]

        # Mode B: no target_urls -> discover deduplicated /job_detail/ pages only
        mode_b = bg.plan_target_tabs(cdp_pages)
        self.assertEqual(len(mode_b), 1)
        self.assertEqual(mode_b[0]["mode"], "attach")
        self.assertEqual(mode_b[0]["encrypt_job_id"], "encAAA111")

        # Mode A: ordinary Edge window passes target_urls (1 already open in 9222, 1 unopened)
        mode_a = bg.plan_target_tabs(
            cdp_pages,
            target_urls=[
                "https://www.zhipin.com/job_detail/encAAA111.html?lid=9",
                "https://www.zhipin.com/job_detail/encBBB222.html?lid=3",
                "https://www.zhipin.com/web/geek/jobs",
            ],
        )
        self.assertEqual(len(mode_a), 2)
        self.assertEqual(mode_a[0]["mode"], "attach")
        self.assertFalse(mode_a[0]["opened_by_engine"])
        self.assertEqual(mode_a[1]["mode"], "open")
        self.assertTrue(mode_a[1]["opened_by_engine"])
        self.assertEqual(mode_a[1]["encrypt_job_id"], "encBBB222")

        # Strict window isolation: empty list [] from current window must NOT fall back to other windows
        self.assertEqual(bg.plan_target_tabs(cdp_pages, target_urls=[]), [])

    def test_evaluate_greet_decision_all_user_rules(self):
        base_detail = {"boss_chat_status": "not_contacted", "job_status": "open", "job_link": "https://www.zhipin.com/job_detail/x1.html"}

        # 1. Risk -> abort
        r_risk = bg.evaluate_greet_decision({**base_detail, "risk_text": "今日沟通次数已达上限"}, None)
        self.assertEqual(r_risk["action"], "abort")
        self.assertEqual(r_risk["status"], "ABORTED_RISK")

        # 2. Closed -> skip
        r_closed = bg.evaluate_greet_decision({**base_detail, "job_status": "closed"}, None)
        self.assertEqual(r_closed["status"], "SKIPPED_CLOSED")

        # 3. Contacted -> skip
        r_cont = bg.evaluate_greet_decision({**base_detail, "boss_chat_status": "contacted"}, None)
        self.assertEqual(r_cont["status"], "SKIPPED_CONTACTED")

        # 4. NONE template -> skip
        r_none = bg.evaluate_greet_decision(base_detail, {"match": {"best_template": "NONE", "score": 32, "route_tier": "SKIP"}})
        self.assertEqual(r_none["status"], "SKIPPED_NO_TEMPLATE")

        # 5. Low match SKIP -> skip
        r_skip = bg.evaluate_greet_decision(base_detail, {"match": {"best_template": "M2", "score": 45, "route_tier": "SKIP"}})
        self.assertEqual(r_skip["status"], "SKIPPED_LOW_MATCH")

        # 6. Missing custom_greeting -> skip (never fall back to generic)
        r_nocust = bg.evaluate_greet_decision(
            base_detail,
            {
                "match": {"best_template": "M2", "score": 88, "route_tier": "DIRECT_SEND"},
                "greetings": {"by_id": {"M2": {"content": "【风格 A】通用话术", "custom_greeting": ""}}},
            },
        )
        self.assertEqual(r_nocust["status"], "SKIPPED_NO_CUSTOM_GREETING")

        # 7. Valid M2 + custom_greeting -> send
        r_ok = bg.evaluate_greet_decision(
            base_detail,
            {
                "match": {"best_template": "M2", "score": 88, "route_tier": "DIRECT_SEND"},
                "greetings": {"by_id": {"M2": {"custom_greeting": "您好，9年B端SaaS与AI产品经验，可以聊聊吗？"}}},
            },
        )
        self.assertEqual(r_ok["action"], "send")
        self.assertEqual(r_ok["template"], "M2")
        self.assertIn("可以聊聊吗", r_ok["greeting_text"])

    def test_anti_mismatch_and_duplicate_message_guards(self):
        self.assertTrue(bg.is_chat_target_matched("示例智能科技有限公司", "高级AI产品经理", "示例智能 · AI产品经理 30-45K"))
        self.assertTrue(bg.is_chat_target_matched("自然选择", "AI产品经理", "查看职位 | 罗女士 HRBP", expected_boss="罗女士 刚刚活跃"))
        self.assertFalse(bg.is_chat_target_matched("示例智能科技有限公司", "AI产品经理", "完全无关物流集团 · 财务总监", expected_boss="张先生"))
        self.assertTrue(
            bg.is_greeting_already_in_messages(
                "您好，9年B端SaaS与AI交付经验，主导多租户平台0-1，可以聊聊吗？",
                ["Boss您好", "您好，9年B端SaaS与AI交付经验，主导多租户平台0-1，可以聊聊吗？"],
            )
        )
        self.assertFalse(bg.is_greeting_already_in_messages("您好，9年AI平台经验，可以聊聊吗？", ["Boss您好"]))

    def test_end_to_end_mock_flow_with_passthrough_open_and_auto_close(self):
        pages = [
            {"id": "home", "type": "page", "url": "https://www.zhipin.com/web/geek/jobs", "webSocketDebuggerUrl": "ws://home"},
            {"id": "tab_m2", "type": "page", "url": "https://www.zhipin.com/job_detail/encM2.html", "webSocketDebuggerUrl": "ws://mock/encM2", "title": "示例公司A"},
            {"id": "tab_none", "type": "page", "url": "https://www.zhipin.com/job_detail/encNONE.html", "webSocketDebuggerUrl": "ws://mock/encNONE", "title": "示例公司B"},
        ]
        scenarios = {
            "ws://mock/encM2": {
                "detail": {
                    "ready": True,
                    "job_link": "https://www.zhipin.com/job_detail/encM2.html",
                    "title": "AI SaaS产品经理",
                    "company": "示例云科技有限公司",
                    "salary": "30-45K",
                    "location": "深圳",
                    "jd": "负责行业垂直AI与B端SaaS平台产品规划与商业化落地。",
                    "skills": ["SaaS", "Agent"],
                    "boss_chat_status": "not_contacted",
                    "job_status": "open",
                    "risk_text": "",
                },
                "chat_header": "示例云科技 · AI SaaS产品经理 30-45K",
            },
            "ws://mock/encNONE": {
                "detail": {
                    "ready": True,
                    "job_link": "https://www.zhipin.com/job_detail/encNONE.html",
                    "title": "嵌入式驱动工程师",
                    "company": "示例硬件厂",
                    "salary": "25-35K",
                    "location": "深圳",
                    "jd": "负责RTOS底层驱动开发。",
                    "skills": ["C++"],
                    "boss_chat_status": "not_contacted",
                    "job_status": "open",
                    "risk_text": "",
                },
            },
            "ws://mock/encM1Open": {
                "detail": {
                    "ready": True,
                    "job_link": "https://www.zhipin.com/job_detail/encM1Open.html",
                    "title": "AI平台产品经理",
                    "company": "示例数科有限公司",
                    "salary": "35-50K",
                    "location": "深圳",
                    "jd": "负责企业级AI Agent工作流平台与知识库中台搭建。",
                    "skills": ["Agent", "RAG"],
                    "boss_chat_status": "not_contacted",
                    "job_status": "open",
                    "risk_text": "",
                },
                "chat_header": "示例数科 · AI平台产品经理",
            },
            "ws://mock/encNoCust": {
                "detail": {
                    "ready": True,
                    "job_link": "https://www.zhipin.com/job_detail/encNoCust.html",
                    "title": "C端AI增长产品经理",
                    "company": "示例互动科技",
                    "salary": "30-40K",
                    "location": "深圳",
                    "jd": "负责多模态AIGC应用增长与体验优化。",
                    "skills": ["AIGC"],
                    "boss_chat_status": "not_contacted",
                    "job_status": "open",
                    "risk_text": "",
                },
            },
        }

        def fake_scorer(payload):
            t = payload.get("title", "")
            if "SaaS" in t:
                return {
                    "match": {"best_template": "M2", "score": 90, "route_tier": "DIRECT_SEND"},
                    "greetings": {"by_id": {"M2": {"custom_greeting": "M2定制招呼语：9年B端SaaS与AI落地经验，可以聊聊吗？"}}},
                }
            if "平台" in t:
                return {
                    "match": {"best_template": "M1", "score": 87, "route_tier": "PATCH_REUSE"},
                    "greetings": {"by_id": {"M1": {"custom_greeting": "M1定制招呼语：9年AI平台与中台交付经验，可以沟通一下吗？"}}},
                }
            if "C端" in t:
                return {
                    "match": {"best_template": "M3", "score": 85, "route_tier": "DIRECT_SEND"},
                    "greetings": {"by_id": {"M3": {"custom_greeting": ""}}},
                }
            return {"match": {"best_template": "NONE", "score": 25, "route_tier": "SKIP"}, "greetings": {"by_id": {}}}

        saved_records = []
        cdp_ops = FakeCDPOps(pages, scenarios)

        with tempfile.TemporaryDirectory() as tmpdir:
            mgr = bg.BatchGreetManager(
                cdp_ops=cdp_ops,
                scorer_fn=fake_scorer,
                saver_fn=lambda p: saved_records.append(p) or {"ok": True},
                sleep_fn=lambda _s: None,
                rand_fn=lambda a, _b: a,
                logs_dir=tmpdir,
            )

            target_urls = [
                "https://www.zhipin.com/job_detail/encM2.html",
                "https://www.zhipin.com/job_detail/encNONE.html",
                "https://www.zhipin.com/job_detail/encM1Open.html",
                "https://www.zhipin.com/job_detail/encNoCust.html",
            ]
            prev = mgr.preview(target_urls=target_urls)
            self.assertTrue(prev["ok"])
            self.assertEqual(prev["total_tabs"], 4)
            self.assertEqual(prev["sendable_count"], 1)
            self.assertEqual(prev["pending_open_count"], 2)
            self.assertEqual(prev["skipped_count"], 1)

            res = mgr.start(target_urls=target_urls, close_after_send=True, blocking=True)
            self.assertEqual(res["state"], "completed")
            self.assertEqual(res["progress"]["sent"], 2)
            self.assertEqual(res["progress"]["skipped"], 2)
            self.assertEqual(res["progress"]["failed"], 0)

            # Sent tabs (tab_m2 & opened_encM1Open) + temp skipped tab (opened_encNoCust) are closed;
            # user's originally open skipped tab (tab_none) stays open!
            self.assertIn("tab_m2", cdp_ops.closed_ids)
            self.assertIn("opened_encM1Open", cdp_ops.closed_ids)
            self.assertIn("opened_encNoCust", cdp_ops.closed_ids)
            self.assertNotIn("tab_none", cdp_ops.closed_ids)

            # Both sent jobs synced locally as 已打招呼待回复
            self.assertEqual(len(saved_records), 2)
            self.assertTrue(all(r["status"] == "已打招呼待回复" for r in saved_records))
            self.assertTrue(os.path.isfile(res["log_file"]))

    def test_risk_circuit_breaker_and_chat_mismatch_protection(self):
        pages = [
            {"id": "home", "type": "page", "url": "https://www.zhipin.com/web/geek/jobs", "webSocketDebuggerUrl": "ws://home"},
            {"id": "tab_mismatch", "type": "page", "url": "https://www.zhipin.com/job_detail/encMIS.html", "webSocketDebuggerUrl": "ws://mock/encMIS"},
            {"id": "tab_risk", "type": "page", "url": "https://www.zhipin.com/job_detail/encRISK.html", "webSocketDebuggerUrl": "ws://mock/encRISK"},
            {"id": "tab_after", "type": "page", "url": "https://www.zhipin.com/job_detail/encAFTER.html", "webSocketDebuggerUrl": "ws://mock/encAFTER"},
        ]
        detail_base = {
            "ready": True,
            "salary": "30-45K",
            "location": "深圳",
            "jd": "AI产品经理岗位描述超过十五个字用于测试。",
            "skills": ["Agent"],
            "boss_chat_status": "not_contacted",
            "job_status": "open",
            "risk_text": "",
        }
        scenarios = {
            "ws://mock/encMIS": {
                "detail": {**detail_base, "job_link": "https://www.zhipin.com/job_detail/encMIS.html", "title": "AI产品经理", "company": "甲科技"},
                "chat_header": "乙餐饮集团 · 门店店长",
            },
            "ws://mock/encRISK": {
                "detail": {**detail_base, "job_link": "https://www.zhipin.com/job_detail/encRISK.html", "title": "AI产品经理", "company": "丙科技"},
                "risk_after_click": True,
            },
            "ws://mock/encAFTER": {
                "detail": {**detail_base, "job_link": "https://www.zhipin.com/job_detail/encAFTER.html", "title": "AI产品经理", "company": "丁科技"},
                "chat_header": "丁科技 · AI产品经理",
            },
        }
        cdp_ops = FakeCDPOps(pages, scenarios)
        scorer = lambda _p: {
            "match": {"best_template": "M1", "score": 90, "route_tier": "DIRECT_SEND"},
            "greetings": {"by_id": {"M1": {"custom_greeting": "M1自定义招呼语，可以聊聊吗？"}}},
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            mgr = bg.BatchGreetManager(
                cdp_ops=cdp_ops,
                scorer_fn=scorer,
                saver_fn=lambda _p: {"ok": True},
                sleep_fn=lambda _s: None,
                rand_fn=lambda a, _b: a,
                logs_dir=tmpdir,
            )
            res = mgr.start(blocking=True)
            self.assertEqual(res["state"], "aborted_risk")
            self.assertEqual(len(res["items"]), 2)
            self.assertEqual(res["items"][0]["status"], "FAILED_CHAT_MISMATCH")
            self.assertEqual(res["items"][1]["status"], "ABORTED_RISK")
            # Mismatched tab was never sent text and never closed; tab_after was never opened!
            self.assertEqual(cdp_ops.sessions_by_ws["ws://mock/encMIS"].inserted_texts, [])
            self.assertNotIn("ws://mock/encAFTER", cdp_ops.sessions_by_ws)
            self.assertEqual(cdp_ops.closed_ids, [])

    def test_viewer_server_batch_greet_api_endpoints(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cdp_ops = FakeCDPOps(
                pages=[{"id": "home", "type": "page", "url": "https://www.zhipin.com/web/geek/jobs", "webSocketDebuggerUrl": "ws://home"}],
                scenarios_by_ws={},
                online=True,
            )
            mgr = bg.BatchGreetManager(
                cdp_ops=cdp_ops,
                scorer_fn=lambda _p: {},
                saver_fn=lambda _p: {"ok": True},
                sleep_fn=lambda _s: None,
                logs_dir=tmpdir,
            )
            srv = create_server(
                host="127.0.0.1",
                port=0,
                result_dir=tmpdir,
                output_dir=tmpdir,
                base_resumes_dir=tmpdir,
                interview_base_dir=tmpdir,
                batch_greet_manager=mgr,
            )
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                # GET /api/batch-greet/status
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/batch-greet/status", timeout=5) as resp:
                    st = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(st["ok"])
                    self.assertEqual(st["state"], "idle")

                # POST /api/batch-greet/preview
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/batch-greet/preview",
                    data=json.dumps({"target_urls": ["https://www.zhipin.com/job_detail/encNEW1.html"]}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    prev = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(prev["ok"])
                    self.assertEqual(prev["pending_open_count"], 1)

                # POST /api/batch-greet/stop
                req_stop = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/batch-greet/stop",
                    data=b"{}",
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_stop, timeout=5) as resp:
                    stop_res = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(stop_res["ok"])
                    self.assertTrue(stop_res["stopping"])
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
