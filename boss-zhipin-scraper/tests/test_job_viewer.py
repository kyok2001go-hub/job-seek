import csv
import importlib.util
import json
import os
import pathlib
import re
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen


for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


ROOT_PATH = pathlib.Path(__file__).resolve().parents[1]
VIEWER_SCRIPT_PATH = ROOT_PATH / "scripts" / "job_viewer.py"
FILTER_SCRIPT_PATH = ROOT_PATH.parent / "filter_jobs.py"


def load_viewer_module():
    sys.modules.setdefault("websocket", mock.Mock())
    sys.modules.setdefault("requests", mock.Mock())
    spec = importlib.util.spec_from_file_location("job_viewer", VIEWER_SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class JobViewerTests(unittest.TestCase):
    def test_module_respects_project_scope_boundaries(self):
        targets = [VIEWER_SCRIPT_PATH] + sorted((ROOT_PATH / "scripts" / "viewer").glob("*.py"))
        for target in targets:
            text = target.read_text(encoding="utf-8")
            for forbidden in ("pdfplumber", "parse_resume", "score_resume", "openai", "0.0.0.0"):
                self.assertNotIn(forbidden, text, f"{target.name} violated scope boundary: {forbidden}")

    def test_scan_result_directory_missing_dir_returns_empty(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            missing = pathlib.Path(tmp) / "does_not_exist"
            catalog = module.scan_result_directory(str(missing))

        self.assertFalse(catalog["exists"])
        self.assertEqual(catalog["jobs_files"], [])
        self.assertEqual(catalog["details_files"], [])

    def test_scan_and_load_dataset_prefers_full_detail_match_and_preserves_raw_fields(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            jobs_payload = {
                "keyword": "AI 产品经理",
                "city": "深圳",
                "filter_desc": ["薪资=20-50K", "学历=本科"],
                "scraped_at": "2026-11-29T12:34:05",
                "total": 2,
                "jobs": [
                    {
                        "job_id": "id1",
                        "title": "AI产品经理",
                        "salary": "30-60K·16薪",
                        "salary_source": "api",
                        "location": "深圳·南山区·科技园",
                        "tags": "5-10年 | 本科",
                        "boss_name": "大疆创新",
                        "boss_active_status": "在线",
                        "company_scale": "10000人以上",
                        "is_new": True,
                    },
                    {
                        "job_id": "id2",
                        "title": "高级AI产品经理",
                        "salary": "30-50K",
                        "salary_source": "api",
                        "location": "深圳·宝安区·西乡",
                        "tags": "5-10年 | 本科",
                        "boss_name": "明途知产",
                        "company_scale": "100-499人",
                        "is_new": False,
                    },
                ],
            }
            partial_details = [{"job_id": "id1", "jd": "部分详情"}]
            all_details = [
                {"job_id": "id1", "title": "AI产品经理", "jd": "完整JD-1", "skill_tags": ["LLM"]},
                {"job_id": "id2", "title": "高级AI产品经理", "jd": "完整JD-2", "skill_tags": ["Agent"]},
            ]
            (root / "boss_jobs_20261129_1232.json").write_text(
                json.dumps(jobs_payload, ensure_ascii=False), encoding="utf-8"
            )
            (root / "boss_details_20261129_1234.json").write_text(
                json.dumps(partial_details, ensure_ascii=False), encoding="utf-8"
            )
            (root / "boss_details_20261129_1232_all.json").write_text(
                json.dumps(all_details, ensure_ascii=False), encoding="utf-8"
            )
            # 损坏 JSON 不应弄崩目录扫描
            (root / "boss_jobs_broken.json").write_text("{broken", encoding="utf-8")

            catalog = module.scan_result_directory(str(root))
            self.assertEqual(len(catalog["jobs_files"]), 1)
            self.assertEqual(
                catalog["jobs_files"][0]["suggested_details"],
                "boss_details_20261129_1232_all.json",
            )

            dataset = module.load_dataset(str(root))
            self.assertEqual(dataset["jobs_file"], "boss_jobs_20261129_1232.json")
            self.assertEqual(dataset["details_file"], "boss_details_20261129_1232_all.json")
            self.assertEqual(len(dataset["jobs"]), 2)
            self.assertEqual(len(dataset["details"]), 2)
            self.assertEqual(dataset["jobs"][0]["boss_name"], "大疆创新")
            self.assertEqual(dataset["details"][1]["jd"], "完整JD-2")

            no_detail = module.load_dataset(
                str(root),
                jobs_filename="boss_jobs_20261129_1232.json",
                details_filename=module.NONE_DETAIL_SENTINEL,
            )
            self.assertEqual(no_detail["details_file"], "")
            self.assertEqual(no_detail["details"], [])

    def test_suggest_detail_file_falls_back_to_job_id_overlap(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "boss_jobs_20261129_1232.json").write_text(
                json.dumps({"jobs": [{"job_id": "a"}, {"job_id": "b"}]}),
                encoding="utf-8",
            )
            (root / "boss_details_20261129_1234.json").write_text(
                json.dumps([{"job_id": "a", "jd": "jd-a"}, {"job_id": "b", "jd": "jd-b"}]),
                encoding="utf-8",
            )
            (root / "boss_details_other.json").write_text(
                json.dumps([{"job_id": "x", "jd": "jd-x"}]),
                encoding="utf-8",
            )

            catalog = module.scan_result_directory(str(root))
            self.assertEqual(
                catalog["jobs_files"][0]["suggested_details"],
                "boss_details_20261129_1234.json",
            )

    def test_resolve_safe_json_path_rejects_traversal_and_non_json(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "ok.json").write_text("[]", encoding="utf-8")
            (root / "note.txt").write_text("hi", encoding="utf-8")

            self.assertTrue(module.resolve_safe_json_path(str(root), "ok.json").endswith("ok.json"))
            for bad in ("../secret.json", r"..\secret.json", "sub/a.json", "note.txt", "..", ""):
                with self.assertRaises(ValueError):
                    module.resolve_safe_json_path(str(root), bad)

    def test_http_server_serves_html_catalog_and_data_and_blocks_traversal(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "boss_jobs_20261129_1232.json").write_text(
                json.dumps({"keyword": "AI", "city": "深圳", "jobs": [{"job_id": "j1", "title": "AI PM"}]}, ensure_ascii=False),
                encoding="utf-8",
            )
            (root / "boss_details_20261129_1232.json").write_text(
                json.dumps([{"job_id": "j1", "jd": "岗位正文"}], ensure_ascii=False),
                encoding="utf-8",
            )

            server = module.create_server(host="127.0.0.1", port=0, result_dir=str(root))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            port = server.server_address[1]
            try:
                with urlopen(f"http://127.0.0.1:{port}/", timeout=5) as resp:
                    html = resp.read().decode("utf-8")
                    self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                    self.assertIn("text/html", resp.headers.get("Content-Type", ""))
                self.assertIn("BOSS 求职数据浏览器", html)
                self.assertIn("detailModal", html)
                self.assertIn('id="activeFilter"', html)
                self.assertIn('id="signalFilter"', html)
                self.assertIn('id="starFilter"', html)
                self.assertIn('id="statusFilter"', html)
                self.assertIn('id="diffFilter"', html)
                self.assertIn('id="modePoolBtn"', html)
                self.assertIn('id="generateRefreshBtn"', html)
                self.assertIn('id="refreshCmdBanner"', html)
                self.assertIn('id="exportCsvBtn"', html)
                self.assertIn('id="noteModal"', html)
                self.assertIn('id="modalStarBtn"', html)
                self.assertIn('id="modalStatusSelect"', html)
                self.assertIn("modalCompanyRow", html)
                self.assertIn('id="activeFilterBtn"', html)
                self.assertIn('id="activeFilterMenu"', html)
                self.assertIn("活跃度：全部", html)
                self.assertIn("signal_desc", html)
                self.assertNotIn("onlyActiveCheck", html)
                self.assertIn('<link rel="stylesheet" href="/static/styles/base.css"', html)
                self.assertIn('<script type="module" src="/static/js/app.js"', html)

                # 验证拆分后的静态 CSS / JS 资源均可正常经由 /static/ 读取
                static_checks = [
                    ("/static/styles/filters.css", "text/css", "filter-active"),
                    ("/static/styles/modals.css", "text/css", "modal-company-name"),
                    ("/static/js/csv.js", "application/javascript", "showSaveFilePicker"),
                    ("/static/js/modal-detail.js", "application/javascript", "岗位有效性诊断"),
                    ("/static/js/constants.js", "application/javascript", "3日内活跃"),
                    ("/static/js/state.js", "application/javascript", "LOCAL_ANN_STORAGE_KEY"),
                ]
                for rel_url, expected_mime, marker in static_checks:
                    with urlopen(f"http://127.0.0.1:{port}{rel_url}", timeout=5) as resp:
                        body = resp.read().decode("utf-8")
                        self.assertIn(expected_mime, resp.headers.get("Content-Type", ""))
                        self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                        self.assertIn(marker, body)

                with urlopen(f"http://127.0.0.1:{port}/api/files", timeout=5) as resp:
                    catalog = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(catalog["jobs_files"][0]["filename"], "boss_jobs_20261129_1232.json")

                with urlopen(
                    f"http://127.0.0.1:{port}/api/data?jobs=boss_jobs_20261129_1232.json",
                    timeout=5,
                ) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(data["details_file"], "boss_details_20261129_1232.json")
                self.assertEqual(data["details"][0]["jd"], "岗位正文")
                self.assertIn("j1", data["signals"])
                self.assertEqual(data["jobs"][0]["title"], "AI PM")

                with self.assertRaises(HTTPError) as ctx:
                    urlopen(f"http://127.0.0.1:{port}/api/data?jobs=../evil.json", timeout=5)
                self.assertEqual(ctx.exception.code, 400)

                with self.assertRaises(HTTPError) as ctx404:
                    urlopen(f"http://127.0.0.1:{port}/api/data?jobs=missing.json", timeout=5)
                self.assertEqual(ctx404.exception.code, 404)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_viewer_is_documented_and_packaged(self):
        pyproject = (ROOT_PATH / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('boss-viewer = "scripts.job_viewer:main"', pyproject)


class JobValiditySignalTests(unittest.TestCase):
    @staticmethod
    def _rich_jd(extra=""):
        return (
            "岗位职责：\n"
            "1. 负责企业级 AI Agent 与 RAG 知识库产品规划及 PRD 设计。\n"
            "2. 深入客户场景拆解工作流与 Prompt 评测指标，推动 LLM 能力落地。\n"
            "3. 跟进 DAU、转化率与 ROI 指标，协同研发与算法持续迭代。\n"
            "任职要求：\n"
            "1. 本科及以上学历，具备 B端 SaaS 或大模型产品交付经验。\n"
            "2. 熟悉 Python、API 与 SQL 数据分析，能独立完成 MVP 验证。\n"
            + ("3. 有良好跨团队沟通能力与商业化落地意识，持续推进产品演进，确保关键里程碑按时交付。\n" * 4)
            + extra
        )

    def test_high_active_business_leader_and_balanced_startup_score_tier_a(self):
        module = load_viewer_module()
        rich_jd = self._rich_jd()
        jobs = [
            {
                "job_id": "bigtech_1",
                "title": "AI产品经理(J19661)",
                "salary": "30-45K·15薪",
                "salary_source": "api",
                "location": "深圳·南山区·科技园",
                "boss_name": "大厂科技",
                "boss_title": "AI负责人",
                "company_scale": "10000人以上",
                "company_stage": "已上市",
                "company_industry": "互联网",
                "skills": "AI产品 | RAG",
                "welfare": "五险一金 | 年终奖",
                "is_new": True,
            },
            {
                "job_id": "startup_1",
                "title": "高级AI产品经理",
                "salary": "28-42K·14薪",
                "salary_source": "api",
                "location": "深圳·南山区·后海",
                "boss_name": "新锐智创",
                "boss_title": "AIGC产品&工程部长",
                "company_scale": "100-499人",
                "company_stage": "B轮",
                "company_industry": "人工智能",
                "skills": "LLM | Agent",
                "welfare": "五险一金 | 股票期权",
                "is_new": True,
            },
        ]
        details = [
            {"job_id": "bigtech_1", "boss_active_status": "刚刚活跃", "jd": rich_jd},
            {"job_id": "startup_1", "boss_active_status": "刚刚活跃", "jd": rich_jd + "4. 深入工业质检场景。"},
        ]
        # 同公司不计重复；这里让两家公司 JD 保持差异以测均衡评分
        details[1]["jd"] = (
            "岗位职责：\n"
            "1. 主导新锐智创多模态 Agent 平台从 0 到 1 建设与商业化。\n"
            "2. 对接海外客户工作流需求，定义评测体系与知识库架构。\n"
            "3. 管理中台研发节奏，优化端到端转化与留存指标。\n"
            "任职要求：\n"
            "1. 熟悉大模型 SFT、RAG 与 MCP 工具调用协议。\n"
            "2. 具备创业团队自驱力与独立 PRD 交付能力，熟悉 API 与 SQL。\n"
            + ("3. 有软硬件结合或跨境电商 AIoT 落地经验者优先，能够快速完成原型与客户验证。\n" * 4)
        )

        signals = module.evaluate_dataset_signals(jobs, details)
        self.assertEqual(signals["bigtech_1"]["tier"], "优")
        self.assertEqual(signals["startup_1"]["tier"], "优")
        self.assertGreaterEqual(signals["bigtech_1"]["score"], 78)
        self.assertGreaterEqual(signals["startup_1"]["score"], 78)
        # 大厂与初创高活跃业务直招均衡，差距不超过 5 分
        self.assertLessEqual(abs(signals["bigtech_1"]["score"] - signals["startup_1"]["score"]), 5)

    def test_executive_title_with_zombie_activity_is_capped_and_halved(self):
        module = load_viewer_module()
        jobs = [
            {
                "job_id": "zombie_vp",
                "title": "AI产品总监(A52418)",
                "salary": "30-45K·15薪",
                "salary_source": "api",
                "location": "深圳·南山区·粤海",
                "boss_name": "某智能科技",
                "boss_title": "技术VP",
                "company_scale": "500-999人",
                "company_stage": "C轮",
                "company_industry": "智能硬件",
                "skills": "AI产品",
                "welfare": "五险一金",
            }
        ]
        details = [{"job_id": "zombie_vp", "boss_active_status": "2月内活跃", "jd": self._rich_jd()}]

        signals = module.evaluate_dataset_signals(jobs, details)
        sig = signals["zombie_vp"]
        self.assertIn("ZOMBIE_ACTIVE", sig["flags"])
        self.assertLessEqual(sig["score"], 45)
        self.assertIn(sig["tier"], ("中", "差"))
        # 招聘负责人 title 加分折半后不可能拿满 25
        self.assertLessEqual(sig["subscores"]["authority"], 20)

    def test_agency_outsource_detection_caps_at_55_and_avoids_false_positives(self):
        module = load_viewer_module()
        jobs = [
            {
                "job_id": "out_1",
                "title": "高级AI产品经理",
                "salary": "25-35K",
                "salary_source": "api",
                "location": "深圳·福田区·车公庙",
                "boss_name": "某科技",
                "boss_title": "HR",
                "company_scale": "100-499人",
                "company_stage": "未融资",
                "company_industry": "互联网",
            },
            {
                "job_id": "l2_hunter",
                "title": "大模型产品经理",
                "salary": "30-40K",
                "salary_source": "api",
                "location": "深圳·南山区·科技园",
                "boss_name": "某猎企",
                "boss_title": "招聘顾问",
                "company_scale": "100-499人",
                "company_stage": "不需要融资",
                "company_industry": "互联网",
                "goldHunter": 1,
            },
            {
                "job_id": "safe_1",
                "title": "AI产品经理（model与product方向）",
                "salary": "25-35K·14薪",
                "salary_source": "api",
                "location": "深圳·南山区·科技园",
                "boss_name": "正规直招公司",
                "boss_title": "HRBP",
                "company_scale": "1000-9999人",
                "company_stage": "已上市",
                "company_industry": "互联网",
                "skills": "LLM | Agent",
                "welfare": "五险一金",
            },
        ]
        details = [
            {
                "job_id": "out_1",
                "boss_active_status": "刚刚活跃",
                "jd": self._rich_jd("该项目为银行甲方驻场外包岗位。\n"),
            },
            {
                "job_id": "l2_hunter",
                "boss_active_status": "刚刚活跃",
                "jd": self._rich_jd("工作地点以甲方沟通为准。\n"),
            },
            {
                "job_id": "safe_1",
                "boss_active_status": "刚刚活跃",
                "jd": self._rich_jd("职责补充：负责技术储备规划，非外包岗位，仅需偶尔管理外包团队交付验收。\n"),
            },
        ]
        # 构造不同公司的 JD 内容避免互相触发跨公司查重
        details[1]["jd"] = details[1]["jd"].replace("企业级 AI Agent 与 RAG 知识库", "金融领域风控大模型与工作台")
        details[2]["jd"] = (
            "岗位职责：\n"
            "1. 主导正规直招公司自研 model 与 product 平台设计。\n"
            "2. 完善核心业务技术储备与多模态能力，非外包自研编制。\n"
            "3. 偶尔协调并管理外包团队的 UI 外采验收交付，跟踪 ROI 与 DAU。\n"
            "任职要求：\n"
            "1. 本科及以上学历，熟悉 LLM、RAG、Agent 与 Prompt 工程。\n"
            "2. 具备 Python 与 SQL 能力，能推进 SaaS 商业化落地。\n"
            + ("3. 追求极致用户体验，持续优化产品指标与系统稳定性。\n" * 4)
        )

        signals = module.evaluate_dataset_signals(jobs, details)
        self.assertIn("AGENCY_OUTSOURCE", signals["out_1"]["flags"])
        self.assertLessEqual(signals["out_1"]["score"], 55)
        self.assertIn("AGENCY_OUTSOURCE", signals["l2_hunter"]["flags"])
        self.assertLessEqual(signals["l2_hunter"]["score"], 55)

        self.assertNotIn("AGENCY_OUTSOURCE", signals["safe_1"]["flags"])
        self.assertEqual(signals["safe_1"]["tier"], "优")

    def test_cross_company_duplicate_jd_flagged_while_same_company_ignored(self):
        module = load_viewer_module()
        shared_jd = self._rich_jd("补充：负责中后台履约系统与智能客服模块迭代。\n")
        jobs = [
            {
                "job_id": "c1",
                "title": "中后台履约产品",
                "salary": "25-35K",
                "salary_source": "api",
                "location": "深圳·南山区·科技园",
                "boss_name": "公司甲",
                "encrypt_brand_id": "brandA",
                "boss_title": "HRBP",
                "company_scale": "100-499人",
                "company_stage": "A轮",
                "company_industry": "电子商务",
            },
            {
                "job_id": "c2",
                "title": "中后台履约产品",
                "salary": "25-35K",
                "salary_source": "api",
                "location": "深圳·南山区·科技园",
                "boss_name": "公司乙",
                "encrypt_brand_id": "brandB",
                "boss_title": "HRBP",
                "company_scale": "100-499人",
                "company_stage": "A轮",
                "company_industry": "电子商务",
            },
            {
                "job_id": "c3_same",
                "title": "中后台履约产品（二部）",
                "salary": "25-35K",
                "salary_source": "api",
                "location": "深圳·南山区·科技园",
                "boss_name": "公司甲",
                "encrypt_brand_id": "brandA",
                "boss_title": "HRBP",
                "company_scale": "100-499人",
                "company_stage": "A轮",
                "company_industry": "电子商务",
            },
        ]
        details = [
            {"job_id": "c1", "boss_active_status": "刚刚活跃", "jd": shared_jd},
            {"job_id": "c2", "boss_active_status": "刚刚活跃", "jd": shared_jd},
            {"job_id": "c3_same", "boss_active_status": "刚刚活跃", "jd": shared_jd},
        ]

        signals = module.evaluate_dataset_signals(jobs, details)
        self.assertIn("CROSS_COMPANY_DUP", signals["c1"]["flags"])
        self.assertLessEqual(signals["c1"]["score"], 55)
        self.assertEqual(signals["c1"]["meta"]["duplicate_with"][0]["company"], "公司乙")
        self.assertIn("CROSS_COMPANY_DUP", signals["c2"]["flags"])
        # c3 与 c1 同公司不额外算与 c1 重复，仅会检出与 c2（不同公司）重复
        dup_companies_c3 = {d["company"] for d in signals["c3_same"]["meta"]["duplicate_with"]}
        self.assertNotIn("公司甲", dup_companies_c3)

    def test_salary_span_and_months_layered_by_company_scale(self):
        module = load_viewer_module()
        jobs = [
            {
                "job_id": "big_wide",
                "title": "AI产品",
                "salary": "30-60K·16薪",
                "salary_source": "api",
                "company_scale": "10000人以上",
                "company_stage": "已上市",
            },
            {
                "job_id": "small_wide_24",
                "title": "AI产品",
                "salary": "25-50K·24薪",
                "salary_source": "api",
                "company_scale": "100-499人",
                "company_stage": "B轮",
            },
        ]
        signals = module.evaluate_dataset_signals(jobs, [])
        self.assertGreater(signals["big_wide"]["subscores"]["salary"], signals["small_wide_24"]["subscores"]["salary"])
        self.assertTrue(any("24 薪" in r for r in signals["small_wide_24"]["risks"]))

    def test_history_span_30_days_triggers_long_hanging_flag(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            old_payload = {
                "keyword": "AI",
                "city": "深圳",
                "jobs": [{"job_id": "h1", "title": "AI PM", "salary": "25-35K"}],
            }
            cur_payload = {
                "keyword": "AI",
                "city": "深圳",
                "jobs": [{"job_id": "h1", "title": "AI PM", "salary": "25-35K"}],
            }
            (root / "boss_jobs_20261025_1000.json").write_text(json.dumps(old_payload), encoding="utf-8")
            (root / "boss_jobs_20261129_1000.json").write_text(json.dumps(cur_payload), encoding="utf-8")

            dataset = module.load_dataset(str(root), jobs_filename="boss_jobs_20261129_1000.json")
            sig = dataset["signals"]["h1"]
            self.assertIn("LONG_HANGING", sig["flags"])
            self.assertLessEqual(sig["score"], 60)
            self.assertEqual(sig["meta"]["history_runs"], 2)
            self.assertGreaterEqual(sig["meta"]["history_span_days"], 30)

    @unittest.skipUnless(FILTER_SCRIPT_PATH.is_file(), "workspace filter_jobs.py not present")
    def test_filter_jobs_cli_shares_signal_engine_and_outputs_signal_columns(self):
        spec = importlib.util.spec_from_file_location("filter_jobs", FILTER_SCRIPT_PATH)
        filter_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(filter_mod)
        viewer_mod = load_viewer_module()

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            jobs = [
                {
                    "job_id": "good1",
                    "title": "AI产品经理(J1001)",
                    "boss_name": "好公司",
                    "boss_title": "AI负责人",
                    "salary": "30-45K·15薪",
                    "salary_source": "api",
                    "location": "深圳·南山区·科技园",
                    "company_scale": "1000-9999人",
                    "company_stage": "已上市",
                    "company_industry": "互联网",
                    "skills": "LLM | Agent",
                    "welfare": "五险一金",
                    "is_new": True,
                },
                {
                    "job_id": "bad1",
                    "title": "AI产品经理",
                    "boss_name": "僵尸公司",
                    "boss_title": "HR",
                    "salary": "25-35K",
                    "salary_source": "api",
                    "location": "深圳·南山区·科技园",
                    "company_scale": "100-499人",
                    "company_stage": "A轮",
                    "company_industry": "互联网",
                },
            ]
            details = [
                {"job_id": "good1", "boss_active_status": "刚刚活跃", "jd": self._rich_jd()},
                {
                    "job_id": "bad1",
                    "boss_active_status": "2月内活跃",
                    "jd": "岗位职责：1. 负责常规产品优化。\n任职要求：1. 本科以上。",
                },
            ]
            jobs_path = root / "boss_jobs_20261129_1200.json"
            details_path = root / "boss_details_20261129_1200_all.json"
            out_csv = root / "out.csv"
            jobs_path.write_text(
                json.dumps({"keyword": "AI", "city": "深圳", "jobs": jobs}, ensure_ascii=False),
                encoding="utf-8",
            )
            details_path.write_text(json.dumps(details, ensure_ascii=False), encoding="utf-8")

            rc = filter_mod.main([
                "--jobs", str(jobs_path),
                "--details", str(details_path),
                "--min-tier", "良",
                "--exclude-flags", "ZOMBIE_ACTIVE",
                "--sort-by-signal",
                "--out", str(out_csv),
            ])
            self.assertEqual(rc, 0)

            with open(out_csv, encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["company"], "好公司")
            expected = viewer_mod.evaluate_dataset_signals(jobs, details)["good1"]
            self.assertIn(expected["tier"], ("优", "良", "中", "差"))
            self.assertEqual(rows[0]["signal_tier"], expected["tier"])
            self.assertEqual(int(rows[0]["signal_score"]), expected["score"])


class JobAnnotationsTests(unittest.TestCase):
    @staticmethod
    def _post_json(url, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = Request(
            url,
            data=body,
            method="POST",
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        with urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_annotations_crud_merge_cleanup_isolation_and_cross_batch_inheritance(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            batch1 = root / "boss_jobs_20261129_1200.json"
            batch2 = root / "boss_jobs_20261202_1200.json"
            raw1 = json.dumps(
                {"keyword": "AI", "city": "深圳", "jobs": [{"job_id": "job123", "title": "AI PM"}]},
                ensure_ascii=False,
            )
            raw2 = json.dumps(
                {"keyword": "AI", "city": "深圳", "jobs": [{"job_id": "job123", "title": "AI PM v2"}]},
                ensure_ascii=False,
            )
            batch1.write_text(raw1, encoding="utf-8")
            batch2.write_text(raw2, encoding="utf-8")

            server = module.create_server(host="127.0.0.1", port=0, result_dir=str(root))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            port = server.server_address[1]
            base_url = f"http://127.0.0.1:{port}"
            try:
                # 1. 局部更新 star -> status -> note，合并保留字段
                code, res1 = self._post_json(f"{base_url}/api/annotations", {"key": "job123", "starred": True})
                self.assertEqual(code, 200)
                self.assertTrue(res1["item"]["starred"])
                self.assertEqual(res1["item"]["status"], "待评估")

                code, res2 = self._post_json(
                    f"{base_url}/api/annotations",
                    {"key": "job123", "status": "待投递", "note": "已约内推\n周三面"},
                )
                self.assertEqual(code, 200)
                self.assertTrue(res2["item"]["starred"])
                self.assertEqual(res2["item"]["status"], "待投递")
                self.assertEqual(res2["item"]["note"], "已约内推\n周三面")

                # 2. scan_result_directory 必须忽略 job_annotations.json
                self.assertTrue((root / module.ANNOTATIONS_FILENAME).is_file())
                with urlopen(f"{base_url}/api/files", timeout=5) as resp:
                    catalog = json.loads(resp.read().decode("utf-8"))
                listed_names = {f["filename"] for f in catalog["jobs_files"] + catalog["details_files"]}
                self.assertNotIn(module.ANNOTATIONS_FILENAME, listed_names)

                # 3. 跨批次加载自动继承 annotations，且原始 JSON 文件不被污染
                with urlopen(f"{base_url}/api/data?jobs=boss_jobs_20261202_1200.json", timeout=5) as resp:
                    data2 = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(data2["annotations"]["job123"]["status"], "待投递")
                self.assertTrue(data2["annotations"]["job123"]["starred"])
                self.assertEqual(batch1.read_text(encoding="utf-8"), raw1)
                self.assertEqual(batch2.read_text(encoding="utf-8"), raw2)

                # 4. 非法输入返回 400
                for bad_payload in (
                    {"key": "", "starred": True},
                    {"key": "job123", "starred": "yes"},
                    {"key": "job123", "status": "已录用"},
                    {"key": "job123", "note": "x" * 2001},
                    {"key": "job123"},
                ):
                    with self.assertRaises(HTTPError) as ctx:
                        self._post_json(f"{base_url}/api/annotations", bad_payload)
                    self.assertEqual(ctx.exception.code, 400)

                # 5. 恢复默认值自动从存储清理
                code, cleared = self._post_json(
                    f"{base_url}/api/annotations",
                    {"key": "job123", "starred": False, "status": "待评估", "note": ""},
                )
                self.assertEqual(code, 200)
                self.assertTrue(cleared["removed"])

                with urlopen(f"{base_url}/api/annotations", timeout=5) as resp:
                    store = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(store["items"], {})
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)


class JobPoolMergeAndDiffTests(unittest.TestCase):
    @staticmethod
    def _post_json(url, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = Request(
            url,
            data=body,
            method="POST",
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        with urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_cross_keyword_pool_merge_diff_closed_refresh_and_no_false_missing(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            b1 = {
                "keyword": "AI 产品经理",
                "city": "深圳",
                "jobs": [
                    {
                        "job_id": "j1",
                        "title": "AI产品经理",
                        "boss_name": "大厂A",
                        "salary": "25-40K",
                        "salary_source": "api",
                        "location": "深圳·南山区·科技园",
                        "lid": "old_lid",
                        "security_id": "old_sec",
                    },
                    {
                        "job_id": "j2",
                        "title": "大模型产品",
                        "boss_name": "初创B",
                        "salary": "30-45K",
                        "salary_source": "api",
                        "location": "深圳·南山区·后海",
                    },
                ],
            }
            b2 = {
                "keyword": "Agent 产品经理",
                "city": "深圳",
                "jobs": [
                    {
                        "job_id": "j1",
                        "title": "AI产品经理",
                        "boss_name": "大厂A",
                        "salary": "30-50K",
                        "salary_source": "api",
                        "location": "深圳·南山区·科技园",
                        "lid": "new_lid_noise",
                        "security_id": "new_sec_noise",
                    },
                    {
                        "job_id": "j3",
                        "title": "Agent产品专家",
                        "boss_name": "新公司C",
                        "salary": "35-50K",
                        "salary_source": "api",
                        "location": "深圳·福田区·车公庙",
                    },
                ],
            }
            d_old = [
                {"job_id": "j1", "boss_active_status": "3日内活跃", "jd": "旧版岗位描述正文，持续招聘中。"},
                {"job_id": "j2", "boss_active_status": "刚刚活跃", "jd": "初创大模型产品正文。"},
            ]
            d_refresh = [
                {
                    "job_id": "j1",
                    "boss_active_status": "刚刚活跃",
                    "jd": "新版岗位描述正文，新增 Agent 方向要求。",
                    "job_status": "open",
                    "refreshed_at": "2026-12-02T17:00:00",
                },
                {
                    "job_id": "j2",
                    "boss_active_status": "3日内活跃",
                    "jd": "",
                    "job_status": "closed",
                    "close_reason": "该职位已停止招聘",
                    "refreshed_at": "2026-12-02T17:01:00",
                },
            ]
            (root / "boss_jobs_20261129_1200.json").write_text(json.dumps(b1, ensure_ascii=False), encoding="utf-8")
            (root / "boss_jobs_20261202_1200.json").write_text(json.dumps(b2, ensure_ascii=False), encoding="utf-8")
            (root / "boss_details_20261129_1200.json").write_text(json.dumps(d_old, ensure_ascii=False), encoding="utf-8")
            (root / "boss_details_refresh_20261202_1700.json").write_text(json.dumps(d_refresh, ensure_ascii=False), encoding="utf-8")

            module.update_annotation(str(root), {"key": "j1", "starred": True, "note": "重点跟进"})

            dataset = module.load_dataset(
                str(root),
                jobs_filename="boss_jobs_20261129_1200.json,boss_jobs_20261202_1200.json",
            )
            self.assertEqual(dataset["mode"], "pool")
            self.assertEqual(len(dataset["jobs"]), 3)
            self.assertEqual(dataset["missing_jobs"], [])
            self.assertTrue(dataset["annotations"]["j1"]["starred"])

            j1_job = next(j for j in dataset["jobs"] if j["job_id"] == "j1")
            self.assertEqual(j1_job["salary"], "30-50K")

            d1 = dataset["diff"]["j1"]
            self.assertEqual(d1["change_type"], "UPDATED")
            self.assertEqual(d1["latest_scraped_at"], "2026-12-02 17:00")
            self.assertEqual(d1["latest_scraped_source"], "定点刷新")
            changed_fields = {c["field"] for c in d1["changes"]}
            self.assertIn("salary", changed_fields)
            self.assertIn("boss_active_status", changed_fields)
            self.assertIn("jd", changed_fields)
            self.assertNotIn("lid", changed_fields)
            self.assertNotIn("security_id", changed_fields)
            self.assertEqual(d1["merge_meta"]["seen_count"], 2)
            self.assertEqual(d1["merge_meta"]["source_keywords"], ["AI 产品经理", "Agent 产品经理"])

            d2 = dataset["diff"]["j2"]
            self.assertEqual(d2["change_type"], "CLOSED")
            self.assertEqual(d2["close_reason"], "该职位已停止招聘")
            self.assertEqual(d2["latest_scraped_at"], "2026-12-02 17:01")
            self.assertEqual(d2["latest_scraped_source"], "定点刷新")

            d3 = dataset["diff"]["j3"]
            self.assertEqual(d3["change_type"], "ADDED")
            self.assertEqual(d3["latest_scraped_at"], "2026-12-02 12:00")
            self.assertEqual(d3["latest_scraped_source"], "列表批次")

    def test_single_batch_same_condition_compare_detects_added_and_missing(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            old_b = {
                "keyword": "AI",
                "city": "深圳",
                "filters": {"salary": "406"},
                "jobs": [
                    {"job_id": "keep1", "title": "保留岗", "boss_name": "A", "salary": "25-35K"},
                    {"job_id": "gone1", "title": "下线岗", "boss_name": "B", "salary": "30-40K"},
                ],
            }
            new_b = {
                "keyword": "AI",
                "city": "深圳",
                "filters": {"salary": "406"},
                "jobs": [
                    {"job_id": "keep1", "title": "保留岗", "boss_name": "A", "salary": "30-45K"},
                    {"job_id": "add1", "title": "新增岗", "boss_name": "C", "salary": "28-40K"},
                ],
            }
            (root / "boss_jobs_20261129_1000.json").write_text(json.dumps(old_b, ensure_ascii=False), encoding="utf-8")
            (root / "boss_jobs_20261202_1000.json").write_text(json.dumps(new_b, ensure_ascii=False), encoding="utf-8")
            module.update_annotation(str(root), {"key": "gone1", "starred": True, "status": "待投递"})

            dataset = module.load_dataset(str(root), jobs_filename="boss_jobs_20261202_1000.json")
            self.assertEqual(dataset["mode"], "single")
            self.assertEqual(dataset["compare_file"], "boss_jobs_20261129_1000.json")
            self.assertEqual(dataset["diff"]["keep1"]["change_type"], "UPDATED")
            self.assertEqual(dataset["diff"]["add1"]["change_type"], "ADDED")
            self.assertEqual(len(dataset["missing_jobs"]), 1)
            self.assertEqual(dataset["missing_jobs"][0]["job_id"], "gone1")
            self.assertTrue(dataset["missing_jobs"][0]["starred"])

    def test_http_pool_traversal_blocked_and_refresh_targets_api(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "boss_jobs_20261202_1000.json").write_text(
                json.dumps({"keyword": "AI", "city": "深圳", "jobs": [{"job_id": "j1", "title": "PM", "job_link": "https://www.zhipin.com/job_detail/abc.html"}]}),
                encoding="utf-8",
            )
            server = module.create_server(host="127.0.0.1", port=0, result_dir=str(root))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            port = server.server_address[1]
            base_url = f"http://127.0.0.1:{port}"
            try:
                with self.assertRaises(HTTPError) as ctx:
                    urlopen(f"{base_url}/api/data?jobs=boss_jobs_20261202_1000.json,../evil.json", timeout=5)
                self.assertEqual(ctx.exception.code, 400)

                code, resp = self._post_json(
                    f"{base_url}/api/refresh-targets",
                    {
                        "source_files": ["boss_jobs_20261202_1000.json"],
                        "jobs": [{"job_id": "j1", "title": "PM", "salary": "30-45K", "job_link": "https://www.zhipin.com/job_detail/abc.html"}],
                    },
                )
                self.assertEqual(code, 200)
                self.assertEqual(resp["count"], 1)
                self.assertIn("--refresh-details", resp["command"])
                self.assertTrue((root / module.REFRESH_TARGETS_FILENAME).is_file())

                with urlopen(f"{base_url}/api/files", timeout=5) as cat_resp:
                    catalog = json.loads(cat_resp.read().decode("utf-8"))
                names = {f["filename"] for f in catalog["jobs_files"] + catalog["details_files"]}
                self.assertNotIn(module.REFRESH_TARGETS_FILENAME, names)

                with self.assertRaises(HTTPError) as bad_empty:
                    self._post_json(f"{base_url}/api/refresh-targets", {"jobs": []})
                self.assertEqual(bad_empty.exception.code, 400)

                with urlopen(f"{base_url}/api/data?jobs=boss_jobs_20261202_1000.json&mode=pool", timeout=5) as pool_resp:
                    pool_payload = json.loads(pool_resp.read().decode("utf-8"))
                self.assertEqual(pool_payload["mode"], "pool")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_pool_single_batch_override_and_v131_html_structure(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            batch = {
                "keyword": "AI",
                "city": "深圳",
                "scraped_at": "2026-12-02T10:15:00",
                "jobs": [
                    {"job_id": "a1", "title": "普通岗", "boss_name": "公司A", "salary": "20-30K"},
                    {"job_id": "a2", "title": "刷新岗", "boss_name": "公司B", "salary": "25-35K"},
                ],
            }
            refresh = [
                {
                    "job_id": "a2",
                    "boss_active_status": "刚刚活跃",
                    "jd": "更新后的职责正文",
                    "job_status": "open",
                    "refreshed_at": "2026-12-02T17:35:47",
                }
            ]
            (root / "boss_jobs_20261202_1015.json").write_text(json.dumps(batch, ensure_ascii=False), encoding="utf-8")
            (root / "boss_details_refresh_20261202_1735.json").write_text(json.dumps(refresh, ensure_ascii=False), encoding="utf-8")

            pool_one = module.load_dataset(str(root), jobs_filename="boss_jobs_20261202_1015.json", mode_override="pool")
            self.assertEqual(pool_one["mode"], "pool")
            self.assertEqual(pool_one["diff"]["a1"]["change_type"], "UNCHANGED")
            self.assertEqual(pool_one["diff"]["a1"]["latest_scraped_at"], "2026-12-02 10:15")
            self.assertEqual(pool_one["diff"]["a1"]["latest_scraped_source"], "列表批次")
            self.assertEqual(pool_one["diff"]["a2"]["latest_scraped_at"], "2026-12-02 17:35")
            self.assertEqual(pool_one["diff"]["a2"]["latest_scraped_source"], "定点刷新")

            single = module.load_dataset(str(root), jobs_filename="boss_jobs_20261202_1015.json")
            self.assertEqual(single["mode"], "single")
            self.assertEqual(single["diff"]["a2"]["latest_scraped_at"], "2026-12-02 17:35")
            self.assertEqual(single["diff"]["a2"]["latest_scraped_source"], "定点刷新")

        html = module.HTML_PAGE
        for marker in (
            'id="poolEditBtn"',
            'id="poolCancelBtn"',
            'id="poolApplyBtn"',
            'id="districtFilterBox"',
            'id="districtFilterBtn"',
            'id="districtFilterMenu"',
            'value="scraped_desc"',
            "抓取时间",
            "变更状态",
            "变更状态 / 抓取时间",
            "col-sticky-star",
            "col-sticky-status",
            "col-sticky-note",
            "diff-scraped-cell",
        ):
            self.assertIn(marker, html)
        self.assertNotIn('id="onlyNewCheck"', html)
        self.assertNotIn("badge-new", html)

    def test_modal_job_id_display_and_copy_button(self):
        module = load_viewer_module()
        html = module.HTML_PAGE
        for marker in (
            'id="copyJobIdBtn"',
            "job-id-pill",
            "复制 job_id",
            "已复制 job_id：",
        ):
            self.assertIn(marker, html)

    def test_ignored_process_status_persistence_and_ui_markers(self):
        module = load_viewer_module()
        self.assertIn("不考虑", module.PROCESS_STATUS_VALUES)

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            batch = root / "boss_jobs_20261203_1000.json"
            batch.write_text(
                json.dumps({"keyword": "AI", "city": "深圳", "jobs": [{"job_id": "ign1", "title": "AI PM"}]}, ensure_ascii=False),
                encoding="utf-8",
            )
            server = module.create_server(host="127.0.0.1", port=0, result_dir=str(root))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base_url = f"http://127.0.0.1:{server.server_address[1]}"
            try:
                code, res = self._post_json(
                    f"{base_url}/api/annotations",
                    {"key": "ign1", "status": "不考虑"},
                )
                self.assertEqual(code, 200)
                self.assertEqual(res["item"]["status"], "不考虑")

                with urlopen(f"{base_url}/api/annotations", timeout=5) as resp:
                    stored = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(stored["items"]["ign1"]["status"], "不考虑")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

        html = module.HTML_PAGE
        for marker in (
            'value="不考虑"',
            'id="statusFilterBtn"',
            "selectedStatuses",
            "status-ignored",
        ):
            self.assertIn(marker, html)

    def test_jd_box_full_width_and_collapsible_filter_panel_markers(self):
        module = load_viewer_module()
        html = module.HTML_PAGE
        self.assertIn("width: 100%;", html)
        self.assertNotIn("max-width: 74ch", html)
        for marker in (
            'id="filterPanel"',
            'id="toggleFilterPanelBtn"',
            "filter-panel.collapsed",
            "filter-is-modified",
            "收起筛选 ▴",
            "展开筛选 ▾",
            "#detailModal",
            "height: 100vh;",
            "max-height: 100vh;",
            "padding: 0 20px;",
        ):
            self.assertIn(marker, html)

    def test_scan_output_directory_selects_latest_version_and_skips_empty_dirs(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            out_root = pathlib.Path(tmp) / "04_outputs"
            out_root.mkdir()

            # 1. Empty folder (no pdf/docx) should be ignored
            empty_dir = out_root / "20261204_NoDoc_aaaa1111"
            empty_dir.mkdir()
            (empty_dir / "boss_greeting.txt").write_text("hi", encoding="utf-8")

            # 2. Older version with pdf
            old_dir = out_root / "20261203_TCL数字_AI平台产品经理_d04ccb5a"
            old_dir.mkdir()
            (old_dir / "jd_snapshot.json").write_text(
                json.dumps({"job_id": "d04ccb5a6b20e4c8"}, ensure_ascii=False),
                encoding="utf-8",
            )
            (old_dir / "resume_v1.pdf").write_bytes(b"%PDF-1.4 old")

            # 3. Newer version with pdf + greeting + analysis
            new_dir = out_root / "20261204_TCL数字_AI平台产品经理_d04ccb5a"
            new_dir.mkdir()
            (new_dir / "jd_snapshot.json").write_text(
                json.dumps({"job_id": "d04ccb5a6b20e4c8"}, ensure_ascii=False),
                encoding="utf-8",
            )
            (new_dir / "resume_v2.pdf").write_bytes(b"%PDF-1.4 new")
            (new_dir / "boss_greeting.txt").write_text("【风格 A】\n你好", encoding="utf-8")
            (new_dir / "match_analysis.md").write_text("# 匹配报告", encoding="utf-8")

            scanned = module.scan_output_directory(str(out_root))
            self.assertTrue(scanned["exists"])
            self.assertEqual(scanned["total_folders"], 2)
            self.assertNotIn("aaaa1111", scanned["by_prefix8"])

            rec = scanned["by_job_id"]["d04ccb5a6b20e4c8"]
            self.assertEqual(rec["latest_dir_name"], "20261204_TCL数字_AI平台产品经理_d04ccb5a")
            self.assertEqual(rec["count"], 2)
            self.assertTrue(rec["has_greeting"])
            self.assertTrue(rec["has_match_analysis"])
            self.assertIs(scanned["by_prefix8"]["d04ccb5a"], rec)

    def test_output_endpoints_open_folder_artifacts_and_path_traversal_guard(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res_dir = root / "job-result"
            res_dir.mkdir()
            (res_dir / "boss_jobs_20261204_1200.json").write_text(
                json.dumps({"keyword": "AI", "city": "深圳", "jobs": [{"job_id": "d04ccb5a6b20e4c8", "title": "AI PM"}]}, ensure_ascii=False),
                encoding="utf-8",
            )
            out_dir = root / "04_outputs"
            job_out = out_dir / "20261204_TCL数字_AIPM_d04ccb5a"
            job_out.mkdir(parents=True)
            (job_out / "jd_snapshot.json").write_text(json.dumps({"job_id": "d04ccb5a6b20e4c8"}), encoding="utf-8")
            (job_out / "简历.pdf").write_bytes(b"%PDF-1.4")
            (job_out / "boss_greeting.txt").write_text("【风格 A】\n开场白正文", encoding="utf-8")
            (job_out / "match_analysis.md").write_text("# 分析报告\n内容", encoding="utf-8")

            server = module.create_server(host="127.0.0.1", port=0, result_dir=str(res_dir), output_dir=str(out_dir))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base_url = f"http://127.0.0.1:{server.server_address[1]}"
            try:
                with urlopen(f"{base_url}/api/files", timeout=5) as resp:
                    catalog = json.loads(resp.read().decode("utf-8"))
                self.assertIn("output_folders", catalog)
                self.assertIn("d04ccb5a6b20e4c8", catalog["output_folders"]["by_job_id"])

                with urlopen(f"{base_url}/api/output-artifacts?job_id=d04ccb5a6b20e4c8", timeout=5) as resp:
                    art = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(art["found"])
                self.assertEqual(art["dir_name"], "20261204_TCL数字_AIPM_d04ccb5a")
                self.assertIn("开场白正文", art["boss_greeting"])
                self.assertIn("# 分析报告", art["match_analysis"])

                with mock.patch.object(module.outputs, "open_local_folder") as mock_open:
                    code, open_res = self._post_json(
                        f"{base_url}/api/open-output-folder",
                        {"job_id": "d04ccb5a6b20e4c8"},
                    )
                    self.assertEqual(code, 200)
                    self.assertTrue(open_res["ok"])
                    self.assertEqual(open_res["dir_name"], "20261204_TCL数字_AIPM_d04ccb5a")
                    mock_open.assert_called_once()

                # Path traversal must be blocked with 400
                with self.assertRaises(HTTPError) as ctx:
                    self._post_json(
                        f"{base_url}/api/open-output-folder",
                        {"dir_name": "../job-result"},
                    )
                self.assertEqual(ctx.exception.code, 400)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_closed_process_status_persistence_filter_and_ui_markers(self):
        module = load_viewer_module()
        self.assertIn("岗位已关闭", module.PROCESS_STATUS_VALUES)

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            batch = root / "boss_jobs_20261210_1000.json"
            batch.write_text(
                json.dumps(
                    {
                        "keyword": "AI",
                        "city": "深圳",
                        "jobs": [{"job_id": "cls1", "title": "AI PM"}, {"job_id": "cls2", "title": "SaaS PM"}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            server = module.create_server(host="127.0.0.1", port=0, result_dir=str(root))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base_url = f"http://127.0.0.1:{server.server_address[1]}"
            try:
                code, res = self._post_json(
                    f"{base_url}/api/annotations",
                    {"key": "cls1", "status": "岗位已关闭"},
                )
                self.assertEqual(code, 200)
                self.assertEqual(res["item"]["status"], "岗位已关闭")

                bcode, bres = self._post_json(
                    f"{base_url}/api/annotations",
                    {"keys": ["cls1", "cls2"], "status": "岗位已关闭"},
                )
                self.assertEqual(bcode, 200)
                self.assertEqual(bres["items"]["cls2"]["status"], "岗位已关闭")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

        html = module.HTML_PAGE
        self.assertNotIn("innerHTML", html)
        for marker in (
            'value="岗位已关闭"',
            'id="statusSelectActiveBtn"',
            "status-closed",
            "row-status-closed",
            "同步标为「岗位已关闭」",
        ):
            self.assertIn(marker, html)

    def test_open_master_folder_endpoint_validation_and_mock_launch(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res_dir = root / "job-result"
            res_dir.mkdir()
            master_dir = root / "base_resumes"
            master_dir.mkdir()
            missing_dir = root / "missing_base_resumes"

            server = module.create_server(
                host="127.0.0.1",
                port=0,
                result_dir=str(res_dir),
                base_resumes_dir=str(master_dir),
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base_url = f"http://127.0.0.1:{server.server_address[1]}"
            try:
                with mock.patch.object(module.outputs, "open_local_folder") as mock_open:
                    for tid in ("M1", "M2", "M3"):
                        code, res = self._post_json(
                            f"{base_url}/api/open-master-folder",
                            {"template": tid},
                        )
                        self.assertEqual(code, 200)
                        self.assertTrue(res["ok"])
                        self.assertEqual(res["template"], tid)
                        self.assertEqual(res["dir_name"], "base_resumes")
                    self.assertEqual(mock_open.call_count, 3)
                    mock_open.assert_called_with(str(master_dir.resolve()))

                for bad_tpl in ("../etc", "M9"):
                    with self.assertRaises(HTTPError) as ctx:
                        self._post_json(
                            f"{base_url}/api/open-master-folder",
                            {"template": bad_tpl},
                        )
                    self.assertEqual(ctx.exception.code, 400)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

            srv_missing = module.create_server(
                host="127.0.0.1",
                port=0,
                result_dir=str(res_dir),
                base_resumes_dir=str(missing_dir),
            )
            t2 = threading.Thread(target=srv_missing.serve_forever, daemon=True)
            t2.start()
            base_url2 = f"http://127.0.0.1:{srv_missing.server_address[1]}"
            try:
                with self.assertRaises(HTTPError) as ctx2:
                    self._post_json(f"{base_url2}/api/open-master-folder", {"template": "M1"})
                self.assertEqual(ctx2.exception.code, 404)
            finally:
                srv_missing.shutdown()
                srv_missing.server_close()
                t2.join(timeout=2)

        html = module.HTML_PAGE
        for marker in ("/api/open-master-folder", "openMasterFolder", "match-tpl-btn"):
            self.assertIn(marker, html)

    def test_master_greetings_endpoint_live_read_stale_detection_and_security(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res_dir = root / "job-result"
            res_dir.mkdir()
            master_dir = root / "base_resumes"
            master_dir.mkdir()
            missing_dir = root / "missing_base_resumes"

            outside_file = root / "outside.txt"
            outside_file.write_text("SECRET_OUTSIDE_DATA", encoding="utf-8")

            m1_json = master_dir / "M1_ai_eval_application.json"
            m1_json.write_text("{}", encoding="utf-8")
            m1_greet = master_dir / "M1_greeting.txt"
            m1_greet.write_text("【风格 A：业务成果直给版】\nM1初始话术内容测试。\n", encoding="utf-8")

            m2_json = master_dir / "M2_b2b_saas_midplatform.json"
            m2_json.write_text("{}", encoding="utf-8")
            m2_greet = master_dir / "M2_greeting.txt"
            m2_greet.write_text("【风格 A：业务成果直给版】\nM2话术内容测试。\n", encoding="utf-8")

            now = time.time()
            os.utime(m1_json, (now, now))
            os.utime(m1_greet, (now, now))
            os.utime(m2_greet, (now - 1800, now - 1800))
            os.utime(m2_json, (now, now))

            (master_dir / "manifest.json").write_text(
                json.dumps(
                    {
                        "masters": {
                            "M1": {
                                "label": "M1·AI应用评测（全能版）",
                                "json_path": "M1_ai_eval_application.json",
                                "greeting_path": "M1_greeting.txt",
                            },
                            "M2": {
                                "label": "M2·B端SaaS架构与中台管理版",
                                "json_path": "M2_b2b_saas_midplatform.json",
                                "greeting_path": "M2_greeting.txt",
                            },
                            "M3": {
                                "label": "M3·越界测试",
                                "greeting_path": "../outside.txt",
                            },
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            server = module.create_server(
                host="127.0.0.1",
                port=0,
                result_dir=str(res_dir),
                base_resumes_dir=str(master_dir),
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base_url = f"http://127.0.0.1:{server.server_address[1]}"
            try:
                with urlopen(f"{base_url}/api/master-greetings", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                    payload = json.loads(resp.read().decode("utf-8"))

                self.assertTrue(payload["ok"])
                self.assertTrue(payload["base_dir_exists"])
                by_id = payload["by_id"]
                self.assertTrue(by_id["M1"]["exists"])
                self.assertFalse(by_id["M1"]["stale"])
                self.assertIn("M1初始话术内容测试", by_id["M1"]["content"])

                self.assertTrue(by_id["M2"]["exists"])
                self.assertTrue(by_id["M2"]["stale"])
                self.assertTrue(bool(by_id["M2"]["resume_updated_at"]))

                self.assertFalse(by_id["M3"]["exists"])
                self.assertEqual(by_id["M3"]["content"], "")
                self.assertNotIn("SECRET_OUTSIDE_DATA", json.dumps(payload, ensure_ascii=False))

                # Hot reload verification without restarting server
                m1_greet.write_text("【风格 A：业务成果直给版】\nM1热更新后的最新话术。\n", encoding="utf-8")
                with urlopen(f"{base_url}/api/master-greetings", timeout=5) as resp2:
                    payload2 = json.loads(resp2.read().decode("utf-8"))
                self.assertIn("M1热更新后的最新话术", payload2["by_id"]["M1"]["content"])
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

            srv_missing = module.create_server(
                host="127.0.0.1",
                port=0,
                result_dir=str(res_dir),
                base_resumes_dir=str(missing_dir),
            )
            t2 = threading.Thread(target=srv_missing.serve_forever, daemon=True)
            t2.start()
            base_url2 = f"http://127.0.0.1:{srv_missing.server_address[1]}"
            try:
                with urlopen(f"{base_url2}/api/master-greetings", timeout=5) as resp_m:
                    self.assertEqual(resp_m.status, 200)
                    pm = json.loads(resp_m.read().decode("utf-8"))
                self.assertFalse(pm["base_dir_exists"])
                for tid in ("M1", "M2", "M3"):
                    self.assertFalse(pm["by_id"][tid]["exists"])
            finally:
                srv_missing.shutdown()
                srv_missing.server_close()
                t2.join(timeout=2)

        html = module.HTML_PAGE
        self.assertNotIn("innerHTML", html)
        for marker in (
            'id="masterGreetingModal"',
            "match-greeting-bar",
            "/api/master-greetings",
            "fetchMasterGreetings",
            "openMasterGreetingModal",
        ):
            self.assertIn(marker, html)

    def test_master_custom_greeting_save_read_clear_and_validation(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res_dir = root / "job-result"
            res_dir.mkdir()
            master_dir = root / "base_resumes"
            master_dir.mkdir()

            server = module.create_server(
                host="127.0.0.1",
                port=0,
                result_dir=str(res_dir),
                base_resumes_dir=str(master_dir),
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base_url = f"http://127.0.0.1:{server.server_address[1]}"
            try:
                # 1. Save custom greeting for M1 and verify persistence + GET /api/master-greetings
                code, res = self._post_json(
                    f"{base_url}/api/master-custom-greeting",
                    {"template": "M1", "text": "9年AI产品，主导12+大模型应用0-1落地，期待交流！"},
                )
                self.assertEqual(code, 200)
                self.assertTrue(res["ok"])
                self.assertEqual(res["template"], "M1")
                self.assertEqual(res["custom_greeting"], "9年AI产品，主导12+大模型应用0-1落地，期待交流！")
                self.assertTrue((master_dir / "custom_greetings.json").is_file())

                with urlopen(f"{base_url}/api/master-greetings", timeout=5) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(
                    payload["by_id"]["M1"]["custom_greeting"],
                    "9年AI产品，主导12+大模型应用0-1落地，期待交流！",
                )
                self.assertEqual(
                    payload["custom_greetings"]["M1"],
                    "9年AI产品，主导12+大模型应用0-1落地，期待交流！",
                )
                self.assertEqual(payload["by_id"]["M2"]["custom_greeting"], "")

                # 2. Clear M1 custom greeting via empty text
                code_clr, res_clr = self._post_json(
                    f"{base_url}/api/master-custom-greeting",
                    {"template": "M1", "text": "   "},
                )
                self.assertEqual(code_clr, 200)
                self.assertEqual(res_clr["custom_greeting"], "")
                self.assertEqual(res_clr["greetings"]["by_id"]["M1"]["custom_greeting"], "")

                # 3. Validation guards: invalid template & oversized text
                for bad_body in (
                    {"template": "M9", "text": "hi"},
                    {"template": "../etc", "text": "hi"},
                    {"template": "M2", "text": "字" * 2001},
                ):
                    with self.assertRaises(HTTPError) as ctx:
                        self._post_json(f"{base_url}/api/master-custom-greeting", bad_body)
                    self.assertEqual(ctx.exception.code, 400)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

        html = module.HTML_PAGE
        self.assertNotIn("innerHTML", html)
        for marker in (
            "自定义打招呼用语",
            "自定义招呼",
            "请先设置自定义招呼",
            "/api/master-custom-greeting",
            "saveMasterCustomGreeting",
            "match-custom-greeting-btn",
        ):
            self.assertIn(marker, html)

    def test_greeted_status_order_persistence_and_multi_select_filter(self):
        module = load_viewer_module()
        self.assertIn("已打招呼待回复", module.PROCESS_STATUS_VALUES)
        self.assertEqual(
            module.PROCESS_STATUS_VALUES.index("已打招呼待回复"),
            module.PROCESS_STATUS_VALUES.index("待投递") - 1,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            batch = root / "boss_jobs_20261211_1100.json"
            batch.write_text(
                json.dumps(
                    {
                        "keyword": "AI",
                        "city": "深圳",
                        "jobs": [{"job_id": "grt1", "title": "AI PM"}, {"job_id": "grt2", "title": "SaaS PM"}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            server = module.create_server(host="127.0.0.1", port=0, result_dir=str(root))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base_url = f"http://127.0.0.1:{server.server_address[1]}"
            try:
                code, res = self._post_json(
                    f"{base_url}/api/annotations",
                    {"key": "grt1", "status": "已打招呼待回复"},
                )
                self.assertEqual(code, 200)
                self.assertEqual(res["item"]["status"], "已打招呼待回复")

                bcode, bres = self._post_json(
                    f"{base_url}/api/annotations",
                    {"keys": ["grt1", "grt2"], "status": "已打招呼待回复"},
                )
                self.assertEqual(bcode, 200)
                self.assertEqual(bres["items"]["grt2"]["status"], "已打招呼待回复")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

        html = module.HTML_PAGE
        self.assertNotIn("innerHTML", html)
        for marker in (
            "status-greeted",
            'id="statusFilterBtn"',
            'id="statusFilterMenu"',
            'id="statusFilterList"',
            'id="statusSelectActiveBtn"',
            "selectedStatuses",
            "availableStatuses",
            'value="已打招呼待回复"',
        ):
            self.assertIn(marker, html)
        idx_greeted = html.index('value="已打招呼待回复"')
        idx_todo = html.index('value="待投递"')
        self.assertLess(idx_greeted, idx_todo)

    def test_server_boot_id_and_ui_state_persistence_markers(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            srv1 = module.create_server(host="127.0.0.1", port=0, result_dir=str(root))
            t1 = threading.Thread(target=srv1.serve_forever, daemon=True)
            t1.start()
            url1 = f"http://127.0.0.1:{srv1.server_address[1]}"
            try:
                with urlopen(f"{url1}/api/files", timeout=5) as r1a:
                    c1a = json.loads(r1a.read().decode("utf-8"))
                with urlopen(f"{url1}/api/files", timeout=5) as r1b:
                    c1b = json.loads(r1b.read().decode("utf-8"))
                boot1 = c1a.get("server_boot_id", "")
                self.assertTrue(bool(boot1))
                self.assertEqual(boot1, c1b.get("server_boot_id"))
            finally:
                srv1.shutdown()
                srv1.server_close()
                t1.join(timeout=2)

            srv2 = module.create_server(host="127.0.0.1", port=0, result_dir=str(root))
            t2 = threading.Thread(target=srv2.serve_forever, daemon=True)
            t2.start()
            url2 = f"http://127.0.0.1:{srv2.server_address[1]}"
            try:
                with urlopen(f"{url2}/api/files", timeout=5) as r2:
                    c2 = json.loads(r2.read().decode("utf-8"))
                boot2 = c2.get("server_boot_id", "")
                self.assertTrue(bool(boot2))
                self.assertNotEqual(boot1, boot2)
            finally:
                srv2.shutdown()
                srv2.server_close()
                t2.join(timeout=2)

        html = module.HTML_PAGE
        self.assertNotIn("innerHTML", html)
        for marker in (
            "VIEWER_UI_STATE_STORAGE_KEY",
            "saveViewerUiState",
            "loadViewerUiState",
            "bootstrapFromServer",
            "hasAnyActiveFilter",
            "beforeunload",
            "server_boot_id",
        ):
            self.assertIn(marker, html)

    def test_v24_ui_markers_resume_column_filter_modal_layout_and_tabs(self):
        module = load_viewer_module()
        html = module.HTML_PAGE
        self.assertNotIn("innerHTML", html)
        for marker in (
            'id="resumeFilter"',
            'value="generated"',
            'id="modalOutputFolderBtn"',
            'id="modalTabs"',
            'id="modalTabJd"',
            'id="modalTabGreeting"',
            'id="modalTabAnalysis"',
            "modal-summary-row",
            "width: calc(10em + 20px);",
            "已生成简历",
            "简历文件",
            "打开简历文件夹",
        ):
            self.assertIn(marker, html)

        # Verify modal button order: copyJobIdBtn & copyJdBtn before modalCloseBtn,
        # and summary row (modalCompanyRow) placed below title row
        idx_copy_id = html.index('id="copyJobIdBtn"')
        idx_copy_jd = html.index('id="copyJdBtn"')
        idx_close = html.index('id="modalCloseBtn"')
        self.assertLess(idx_copy_id, idx_copy_jd)
        self.assertLess(idx_copy_jd, idx_close)
        self.assertLess(idx_close, html.index('id="modalCompanyRow"'))

        # Verify openBossLink before modalOutputFolderBtn before modalStarBtn
        idx_boss_link = html.index('id="openBossLink"')
        idx_out_btn = html.index('id="modalOutputFolderBtn"')
        idx_star_btn = html.index('id="modalStarBtn"')
        self.assertLess(idx_boss_link, idx_out_btn)
        self.assertLess(idx_out_btn, idx_star_btn)

        # Verify darker grey filter-panel, multi-select scale/exp/degree/active,
        # quick-jump tabs order, and JD tab section order
        self.assertIn("rgba(226, 232, 240, 0.95)", html)
        for mf_marker in (
            'id="scaleFilterBox"',
            'id="scaleFilterBtn"',
            'id="expFilterBox"',
            'id="expFilterBtn"',
            'id="degreeFilterBox"',
            'id="degreeFilterBtn"',
            'id="activeFilterBtn"',
            'id="activeFilterList"',
            "筛选活跃度（按原始值多选）",
        ):
            self.assertIn(mf_marker, html)
        idx_tab_jd = html.index('id="modalTabJd"')
        idx_jump_sig = html.index('id="modalJumpSignal"')
        idx_jump_note = html.index('id="modalJumpNote"')
        idx_tab_greet = html.index('id="modalTabGreeting"')
        idx_tab_analysis = html.index('id="modalTabAnalysis"')
        self.assertLess(idx_tab_jd, idx_jump_sig)
        self.assertLess(idx_jump_sig, idx_jump_note)
        self.assertLess(idx_jump_note, idx_tab_greet)
        self.assertLess(idx_tab_greet, idx_tab_analysis)

        fn_start = html.index("function renderModalJdBody(row)")
        fn_body = html[fn_start : html.index("function renderModalNoteCardContent(container, row)", fn_start)]
        idx_jd_sec = fn_body.index('"modalJdSection"')
        idx_welfare = fn_body.index("福利待遇（welfare）")
        idx_sig_sec = fn_body.index('"modalSignalCard"')
        idx_diff_sec = fn_body.index('"modalDiffCard"')
        idx_note_sec = fn_body.index('"modalNoteCard"')
        idx_raw_sec = fn_body.index("查看全部原始字段")
        self.assertLess(idx_jd_sec, idx_welfare)
        self.assertLess(idx_welfare, idx_sig_sec)
        self.assertLess(idx_sig_sec, idx_diff_sec)
        self.assertLess(idx_diff_sec, idx_note_sec)
        self.assertLess(idx_note_sec, idx_raw_sec)

    def test_match_explorer_window_priorities(self):
        module = load_viewer_module()
        folder = r"D:\resume_studio\04_outputs\20261204_TCL数字_AI平台产品经理_d04ccb5a"

        # 1. New Explorer window matching folder name wins over existing same-title window
        before = [(101, "20261204_TCL数字_AI平台产品经理_d04ccb5a - 文件资源管理器")]
        current = [
            (101, "20261204_TCL数字_AI平台产品经理_d04ccb5a - 文件资源管理器"),
            (202, "20261204_TCL数字_AI平台产品经理_d04ccb5a"),
        ]
        self.assertEqual(module._match_explorer_window(folder, before, current), 202)

        # 2. Existing window whose title changed to target folder (Win11 tab reuse)
        before_tab = [(101, "下载")]
        current_tab = [(101, "20261204_TCL数字_AI平台产品经理_d04ccb5a")]
        self.assertEqual(module._match_explorer_window(folder, before_tab, current_tab), 101)

        # 3. Existing same-title window only matches when allow_existing_same_title=True
        self.assertIsNone(module._match_explorer_window(folder, before, before))
        self.assertEqual(
            module._match_explorer_window(folder, before, before, allow_existing_same_title=True),
            101,
        )

        # 4. Unmatched new window fallback only matches when allow_any_new=True
        other_current = before + [(303, "文件资源管理器")]
        self.assertIsNone(module._match_explorer_window(folder, before, other_current))
        self.assertEqual(
            module._match_explorer_window(folder, before, other_current, allow_any_new=True),
            303,
        )

    def test_bring_hwnd_to_foreground_win_restores_and_detaches(self):
        module = load_viewer_module()
        user32 = mock.MagicMock()
        kernel32 = mock.MagicMock()
        user32.IsIconic.return_value = True
        user32.GetForegroundWindow.return_value = 999
        user32.GetWindowThreadProcessId.side_effect = [111, 222]
        user32.AttachThreadInput.return_value = True
        kernel32.GetCurrentThreadId.return_value = 333

        ok = module._bring_hwnd_to_foreground_win(555, user32=user32, kernel32=kernel32)
        self.assertTrue(ok)
        user32.AllowSetForegroundWindow.assert_called_once_with(0xFFFFFFFF)
        user32.ShowWindow.assert_called_once_with(555, 9)  # SW_RESTORE
        self.assertEqual(user32.SetWindowPos.call_count, 2)
        user32.BringWindowToTop.assert_called_once_with(555)
        user32.SetForegroundWindow.assert_called_once_with(555)
        user32.SwitchToThisWindow.assert_called_once_with(555, True)
        # Attached (333, 111) & (333, 222) and detached both in finally
        self.assertEqual(
            user32.AttachThreadInput.call_args_list,
            [
                mock.call(333, 111, True),
                mock.call(333, 222, True),
                mock.call(333, 111, False),
                mock.call(333, 222, False),
            ],
        )

    def test_open_local_folder_windows_spawns_promoter_thread(self):
        module = load_viewer_module()
        fake_thread = mock.MagicMock()
        fake_user32 = mock.MagicMock()
        fake_kernel32 = mock.MagicMock()
        fake_cb = mock.MagicMock()

        with (
            mock.patch.object(module.outputs.sys, "platform", "win32"),
            mock.patch.object(module.outputs.os, "startfile", create=True) as mock_startfile,
            mock.patch.object(
                module.outputs,
                "_load_win32_foreground_apis",
                return_value=(fake_user32, fake_kernel32, fake_cb),
            ),
            mock.patch.object(
                module.outputs,
                "_list_explorer_windows_win",
                return_value=[(10, "旧窗口")],
            ),
            mock.patch.object(module.outputs.threading, "Thread", return_value=fake_thread) as mock_thread,
        ):
            module.open_local_folder(r"D:\tmp\out_dir")

        mock_startfile.assert_called_once_with(r"D:\tmp\out_dir")
        mock_thread.assert_called_once_with(
            target=module._promote_explorer_window_win,
            args=(r"D:\tmp\out_dir", [(10, "旧窗口")]),
            daemon=True,
        )
        fake_thread.start.assert_called_once_with()


class JobV25UxEnhancementsTests(unittest.TestCase):
    @staticmethod
    def _post_json(url, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = Request(
            url,
            data=body,
            method="POST",
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        with urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_priority_persistence_and_batch_status_update_api(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            batch = root / "boss_jobs_20261207_1200.json"
            batch.write_text(
                json.dumps(
                    {
                        "keyword": "AI",
                        "city": "深圳",
                        "jobs": [
                            {"job_id": "j1", "title": "AI PM 1"},
                            {"job_id": "j2", "title": "AI PM 2"},
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            server = module.create_server(host="127.0.0.1", port=0, result_dir=str(root))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            port = server.server_address[1]
            base_url = f"http://127.0.0.1:{port}"
            try:
                # 1. 设置 j1 标星+优先级 1、j2 优先级 2（int 归一化为 "2"）
                code1, r1 = self._post_json(
                    f"{base_url}/api/annotations",
                    {"key": "j1", "starred": True, "priority": "1", "note": "重点"},
                )
                self.assertEqual(code1, 200)
                self.assertEqual(r1["item"]["priority"], "1")
                self.assertFalse(r1["removed"])

                code2, r2 = self._post_json(
                    f"{base_url}/api/annotations",
                    {"key": "j2", "priority": 2},
                )
                self.assertEqual(code2, 200)
                self.assertEqual(r2["item"]["priority"], "2")

                # 2. 仅设 priority="3" 不会触发自动清理；全部恢复默认值才会清理
                code3, r3 = self._post_json(
                    f"{base_url}/api/annotations",
                    {"key": "j2", "priority": "3"},
                )
                self.assertEqual(code3, 200)
                self.assertFalse(r3["removed"])

                # 3. 批量修改处理状态保留原有 starred / priority / note
                code_b, rb = self._post_json(
                    f"{base_url}/api/annotations",
                    {"keys": ["j1", "j2", "j1"], "status": "已投递"},
                )
                self.assertEqual(code_b, 200)
                self.assertEqual(rb["updated_count"], 2)
                self.assertEqual(rb["items"]["j1"]["status"], "已投递")
                self.assertTrue(rb["items"]["j1"]["starred"])
                self.assertEqual(rb["items"]["j1"]["priority"], "1")
                self.assertEqual(rb["items"]["j1"]["note"], "重点")
                self.assertEqual(rb["items"]["j2"]["status"], "已投递")
                self.assertEqual(rb["items"]["j2"]["priority"], "3")

                # 3b. 批量设置优先级（设值为 "1" 及清空 ""）且保留原有 starred / status / note
                code_bp, rbp = self._post_json(
                    f"{base_url}/api/annotations",
                    {"keys": ["j1", "j2"], "priority": "1"},
                )
                self.assertEqual(code_bp, 200)
                self.assertEqual(rbp["items"]["j1"]["priority"], "1")
                self.assertEqual(rbp["items"]["j2"]["priority"], "1")
                self.assertEqual(rbp["items"]["j1"]["status"], "已投递")
                code_bp_clr, rbp_clr = self._post_json(
                    f"{base_url}/api/annotations",
                    {"keys": ["j2"], "priority": ""},
                )
                self.assertEqual(code_bp_clr, 200)
                self.assertEqual(rbp_clr["items"]["j2"]["priority"], "")

                # 4. 恢复默认态（含清空 priority）自动清理
                code_reset, r_reset = self._post_json(
                    f"{base_url}/api/annotations",
                    {"key": "j2", "priority": "", "status": "待评估"},
                )
                self.assertEqual(code_reset, 200)
                self.assertTrue(r_reset["removed"])

                # 5. 非法 priority 与非法 keys 返回 400
                for bad in (
                    {"key": "j1", "priority": "4"},
                    {"key": "j1", "priority": "0"},
                    {"key": "j1", "priority": True},
                    {"keys": [], "status": "已投递"},
                    {"keys": [""], "status": "已投递"},
                    {"keys": ["j1"], "status": "不存在状态"},
                ):
                    with self.assertRaises(HTTPError) as ctx:
                        self._post_json(f"{base_url}/api/annotations", bad)
                    self.assertEqual(ctx.exception.code, 400)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_v25_ui_markers_batch_status_priority_header_swap_and_inline_skills(self):
        module = load_viewer_module()
        html = module.HTML_PAGE
        self.assertNotIn("innerHTML", html)

        # 1. 批量操作按钮顺序：设置优先级 -> 批量修改状态 -> 生成更新指令，且配套独立模态弹窗
        idx_batch_prio_btn = html.index('id="batchPriorityBtn"')
        idx_batch_btn = html.index('id="batchStatusBtn"')
        idx_refresh_btn = html.index('id="generateRefreshBtn"')
        self.assertLess(idx_batch_prio_btn, idx_batch_btn)
        self.assertLess(idx_batch_btn, idx_refresh_btn)
        self.assertIn(">设置优先级<", html)
        self.assertNotIn('id="batchStatusSelect"', html)
        for modal_marker in (
            'id="batchPriorityModal"',
            'id="batchPriorityCountText"',
            'id="batchPriorityModalSelect"',
            'id="batchPriorityConfirmBtn"',
            '<option value="__unset__">请选择优先级</option>',
            'id="batchStatusModal"',
            'id="batchStatusCountText"',
            'id="batchStatusModalSelect"',
            'id="batchStatusConfirmBtn"',
            '<option value="">请选择状态</option>',
        ):
            self.assertIn(modal_marker, html)

        # 2. 筛选栏：有效性改为 优良中差 多选框，优先级筛选位于标星之后、状态之前
        for sig_marker in (
            'id="signalFilterBtn"',
            'id="signalFilterMenu"',
            'id="signalFilterList"',
            'availableSignals: ["优", "良", "中", "差"]',
            "selectedSignals",
        ):
            self.assertIn(sig_marker, html)
        idx_star_f = html.index('id="starFilter"')
        idx_prio_f = html.index('id="priorityFilter"')
        idx_status_f = html.index('id="statusFilter"')
        self.assertLess(idx_star_f, idx_prio_f)
        self.assertLess(idx_prio_f, idx_status_f)

        # 3. 表格右侧固定列顺序与偏移：star(348) -> priority(276) -> status(164) -> note(0)
        self.assertIn("right: 348px;", html)
        self.assertIn("right: 276px;", html)
        idx_col_star = html.index('{ key: "star"')
        idx_col_prio = html.index('{ key: "priority"')
        idx_col_status = html.index('{ key: "process_status"')
        idx_col_note = html.index('{ key: "note"')
        self.assertLess(idx_col_star, idx_col_prio)
        self.assertLess(idx_col_prio, idx_col_status)
        self.assertLess(idx_col_status, idx_col_note)

        # 详情弹窗工具栏顺序：标星 -> 优先级（文字内置于选项中，默认 优先级：--） -> 处理状态
        idx_m_star = html.index('id="modalStarBtn"')
        idx_m_prio = html.index('id="modalPrioritySelect"')
        idx_m_status = html.index('id="modalStatusSelect"')
        self.assertLess(idx_m_star, idx_m_prio)
        self.assertLess(idx_m_prio, idx_m_status)
        self.assertNotIn("modal-priority-wrap", html)
        for prio_opt in (
            '<option value="">优先级：--</option>',
            '<option value="1">优先级：1</option>',
            '<option value="2">优先级：2</option>',
            '<option value="3">优先级：3</option>',
        ):
            self.assertIn(prio_opt, html)

        # 4. 详情弹窗头部交换位置：modalCompanyRow -> modalMetaChips -> modalSalaryLine
        idx_m_comp = html.index('id="modalCompanyRow"')
        idx_m_chips = html.index('id="modalMetaChips"')
        idx_m_sal = html.index('id="modalSalaryLine"')
        self.assertLess(idx_m_comp, idx_m_chips)
        self.assertLess(idx_m_chips, idx_m_sal)

        # 5. JD 标题行后内联技能标签+悬停气泡，移除独立技能标签区块
        fn_start = html.index("function renderModalJdBody(row)")
        fn_body = html[fn_start : html.index("function renderModalNoteCardContent(container, row)", fn_start)]
        self.assertIn("jd-heading-row", fn_body)
        self.assertIn("jd-inline-skills-wrap", fn_body)
        self.assertIn("jd-inline-skills-tooltip", fn_body)
        self.assertNotIn("技能标签（skills / skill_tags）", fn_body)

    def test_phase1_viewer_subpackage_facade_and_paths(self):
        module = load_viewer_module()
        expected_output_dir = str((ROOT_PATH.parent / "resume_studio" / "04_outputs").resolve())
        self.assertEqual(pathlib.Path(module.DEFAULT_OUTPUT_DIR).resolve(), pathlib.Path(expected_output_dir))
        for subname in ("constants", "outputs", "annotations", "signals", "domains", "matcher", "dataset", "server"):
            self.assertTrue(hasattr(module, subname), f"Facade missing subpackage module: {subname}")
        self.assertIn("<!DOCTYPE html>", module.HTML_PAGE)

    def test_phase2_static_serving_mime_types_and_traversal_blocking(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            server = module.create_server(host="127.0.0.1", port=0, result_dir=str(root))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            port = server.server_address[1]
            try:
                for page_path in ("/", "/index.html"):
                    with urlopen(f"http://127.0.0.1:{port}{page_path}", timeout=5) as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertIn("text/html; charset=utf-8", resp.headers.get("Content-Type", ""))
                        self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                        html_text = resp.read().decode("utf-8")
                        self.assertTrue(html_text.startswith("<!DOCTYPE html>"))
                        self.assertNotIn("HTML_PAGE", html_text)

                for rel in module.FRONTEND_CSS_FILES:
                    with urlopen(f"http://127.0.0.1:{port}/static/{rel}", timeout=5) as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertIn("text/css; charset=utf-8", resp.headers.get("Content-Type", ""))
                        self.assertEqual(resp.headers.get("Cache-Control"), "no-store")

                for rel in module.FRONTEND_JS_FILES:
                    with urlopen(f"http://127.0.0.1:{port}/static/{rel}", timeout=5) as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertIn("application/javascript; charset=utf-8", resp.headers.get("Content-Type", ""))
                        self.assertEqual(resp.headers.get("Cache-Control"), "no-store")

                for bad_path in (
                    "/static/../server.py",
                    "/static/%2e%2e/server.py",
                    "/static/styles/../../constants.py",
                    "/static/js/app.py",
                    "/static/js/..",
                    "/static/",
                ):
                    with self.assertRaises(HTTPError, msg=f"Should block {bad_path}") as ctx:
                        urlopen(f"http://127.0.0.1:{port}{bad_path}", timeout=5)
                    self.assertEqual(ctx.exception.code, 400)

                with self.assertRaises(HTTPError) as ctx404:
                    urlopen(f"http://127.0.0.1:{port}/static/js/does_not_exist.js", timeout=5)
                self.assertEqual(ctx404.exception.code, 404)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_phase2_frontend_xss_guard_module_imports_and_thin_facade(self):
        facade_path = ROOT_PATH / "scripts" / "job_viewer.py"
        facade_text = facade_path.read_text(encoding="utf-8")
        self.assertLessEqual(len(facade_text.splitlines()), 150)
        self.assertNotIn("<style>", facade_text)
        self.assertNotIn("<!DOCTYPE html>", facade_text)

        web_dir = ROOT_PATH / "scripts" / "viewer" / "web"
        js_dir = web_dir / "js"
        exports_map = {}
        imports_map = {}

        for asset in web_dir.rglob("*"):
            if asset.is_file() and asset.suffix in {".html", ".css", ".js"}:
                content = asset.read_text(encoding="utf-8")
                self.assertNotIn("innerHTML", content, f"innerHTML is strictly forbidden: {asset}")

        for js_file in sorted(js_dir.glob("*.js")):
            txt = js_file.read_text(encoding="utf-8")
            exports_map[js_file.name] = set(
                re.findall(r"^export\s+(?:const|let|async\s+function|function)\s+([A-Za-z0-9_]+)", txt, flags=re.M)
            )
            file_imports = []
            for m in re.finditer(r'import\s*\{([^}]+)\}\s*from\s*"\.\/([^"]+)";', txt, flags=re.S):
                names = [n.strip() for n in m.group(1).split(",") if n.strip()]
                file_imports.append((m.group(2), names))
            imports_map[js_file.name] = file_imports

        for mod, deps in imports_map.items():
            for target, names in deps:
                self.assertIn(target, exports_map, f"{mod} imports missing file {target}")
                for sym in names:
                    self.assertIn(sym, exports_map[target], f"{mod} imports missing export {sym} from {target}")

        pyproject = (ROOT_PATH / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn("scripts/viewer/web/**/*", pyproject)
        pkg_sh = (ROOT_PATH / "scripts" / "package-skill.sh").read_text(encoding="utf-8")
        self.assertIn("scripts/viewer", pkg_sh)
        self.assertIn("scripts/viewer/web/index.html", pkg_sh)


class JobDomainClassificationTests(unittest.TestCase):
    def test_boss_14_categories_and_generic_industry_sink(self):
        module = load_viewer_module()
        samples = [
            ({"job_id": "c1", "title": "AI产品经理", "company_industry": "智能硬件/消费电子"}, "智能硬件/AIoT"),
            ({"job_id": "c2", "title": "AI产品经理", "company_industry": "新零售"}, "电商/消费/零售"),
            ({"job_id": "c3", "title": "AI产品经理", "company_industry": "进出口贸易"}, "跨境/出海"),
            ({"job_id": "c4", "title": "AI产品经理", "company_industry": "人力资源服务"}, "CRM/企服/SaaS"),
            ({"job_id": "c5", "title": "AI产品经理", "company_industry": "即时配送"}, "ERP/供应链/物流"),
            ({"job_id": "c6", "title": "AI产品经理", "company_industry": "广告营销"}, "广告/营销/增长"),
            ({"job_id": "c7", "title": "AI产品经理", "company_industry": "证券/期货"}, "金融/风控/财税"),
            ({"job_id": "c8", "title": "AI产品经理", "company_industry": "学前教育"}, "在线教育"),
            ({"job_id": "c9", "title": "AI产品经理", "company_industry": "医疗器械"}, "医疗/大健康"),
            ({"job_id": "c10", "title": "AI产品经理", "company_industry": "广播/影视"}, "社交/文娱/游戏"),
            ({"job_id": "c11", "title": "AI产品经理", "company_industry": "新能源汽车"}, "汽车/智驾/出行"),
            ({"job_id": "c12", "title": "AI产品经理", "company_industry": "电子/半导体/集成电路"}, "工业/制造/芯片"),
            ({"job_id": "c13", "title": "AI产品经理", "company_industry": "光伏"}, "能源/化工/环保"),
            ({"job_id": "c14", "title": "AI产品经理", "company_industry": "信息安全"}, "政务/安全/通信"),
            ({"job_id": "c15", "title": "AI产品经理", "company_industry": "物业管理"}, "房产/建筑/物业"),
            ({"job_id": "c16", "title": "AI产品经理", "company_industry": "美容美发"}, "本地生活/文旅/服务"),
        ]
        for job, expected in samples:
            res = module.evaluate_job_domain(job)
            self.assertIn(expected, res["tags"], f"Expected {expected} for {job['company_industry']}, got {res}")

        # 泛类行业不给行业分：若无标题/JD 线索应返回空
        for gen in ("互联网", "人工智能", "计算机软件", "计算机服务", "其他行业", "咨询", "其他专业服务"):
            res = module.evaluate_job_domain({"job_id": "g", "title": "产品经理", "company_industry": gen})
            self.assertEqual(res["tags"], [], f"Generic industry {gen} leaked tag: {res}")

    def test_ascii_boundary_cjk_noise_mask_dual_vertical_and_raw_fallback(self):
        module = load_viewer_module()

        # 1. ASCII 边界邻接中文词准确识别
        aigc = module.evaluate_job_domain(
            {"job_id": "d1", "title": "ai产品经理", "company_industry": "其他行业"},
            {"job_id": "d1", "jd": "岗位职责：负责集团AIGC中台产品规划与落地。"},
        )
        self.assertEqual(aigc["tags"], ["AIGC/多模态"])

        # 2. 负向噪音掩码：机器学习/内容合规/HRBP 不误标为 在线教育/金融/企服
        no_false = module.evaluate_job_domain(
            {"job_id": "d2", "title": "AI产品经理", "boss_title": "HRBP", "company_industry": "互联网"},
            {
                "job_id": "d2",
                "jd": "岗位职责：负责大模型内容合规审核，具备快速学习与机器学习知识，学习能力强。\n任职要求：有金融或医疗背景优先。",
            },
        )
        self.assertNotIn("在线教育", no_false["tags"])
        self.assertNotIn("金融/风控/财税", no_false["tags"])
        self.assertNotIn("医疗/大健康", no_false["tags"])
        self.assertNotIn("CRM/企服/SaaS", no_false["tags"])

        # 3. 双垂类同时保留（SCRM + 在线教育）且最多 3 个标签
        dual = module.evaluate_job_domain(
            {"job_id": "d3", "title": "AI产品专家（SCRM方向）", "company_industry": "互联网"},
            {"job_id": "d3", "jd": "岗位职责：负责在线教育SCRM系统的学员跟进与课程规划，搭建智能Agent工作流。"},
        )
        self.assertIn("CRM/企服/SaaS", dual["tags"])
        self.assertIn("在线教育", dual["tags"])
        self.assertLessEqual(len(dual["tags"]), 3)

        # 4. 未收录的非泛类具象行业原样兜底
        raw_fb = module.evaluate_job_domain(
            {"job_id": "d4", "title": "通用产品经理", "company_industry": "航天测控测试新赛道"}
        )
        self.assertEqual(raw_fb["tags"], ["航天测控测试新赛道"])
        self.assertEqual(raw_fb["items"][0]["tier"], "industry_raw")

    def test_api_data_returns_domains_and_frontend_v27_markers(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            jobs = [
                {
                    "job_id": "dom1",
                    "title": "高级产品经理（AI幼教）",
                    "boss_name": "数联天下",
                    "company_industry": "互联网",
                    "skills": "C端产品 | AI产品",
                }
            ]
            details = [{"job_id": "dom1", "jd": "岗位职责：负责面向幼儿的AI互动课堂与教研工具设计。"}]
            (root / "boss_jobs_20261207_1000.json").write_text(
                json.dumps({"keyword": "AI", "city": "深圳", "jobs": jobs}, ensure_ascii=False),
                encoding="utf-8",
            )
            (root / "boss_details_20261207_1000.json").write_text(
                json.dumps(details, ensure_ascii=False),
                encoding="utf-8",
            )

            server = module.create_server(host="127.0.0.1", port=0, result_dir=str(root))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            port = server.server_address[1]
            try:
                with urlopen(f"http://127.0.0.1:{port}/api/data?jobs=boss_jobs_20261207_1000.json", timeout=5) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                self.assertIn("domains", data)
                self.assertIn("dom1", data["domains"])
                self.assertEqual(data["domains"]["dom1"]["primary"], "在线教育")
                self.assertIn("在线教育", data["domains"]["dom1"]["tags"])
                self.assertEqual(data["jobs"][0]["company_industry"], "互联网")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

        web_dir = ROOT_PATH / "scripts" / "viewer" / "web"
        index_html = (web_dir / "index.html").read_text(encoding="utf-8")
        # domainFilterBox 位于 scaleFilterBox 后、expFilterBox 前
        idx_scale = index_html.index('id="scaleFilterBox"')
        idx_domain = index_html.index('id="domainFilterBox"')
        idx_exp = index_html.index('id="expFilterBox"')
        self.assertLess(idx_scale, idx_domain)
        self.assertLess(idx_domain, idx_exp)
        # modalDomainTags 位于 modalTitle 后、modal-header-actions 前
        idx_mtitle = index_html.index('id="modalTitle"')
        idx_mdom = index_html.index('id="modalDomainTags"')
        idx_mact = index_html.index('class="modal-header-actions"')
        self.assertLess(idx_mtitle, idx_mdom)
        self.assertLess(idx_mdom, idx_mact)

        table_js = (web_dir / "js" / "table.js").read_text(encoding="utf-8")
        self.assertIn("domain-tags-row", table_js)
        self.assertIn("createDomainTagElement", table_js)
        csv_js = (web_dir / "js" / "csv.js").read_text(encoding="utf-8")
        self.assertIn('"业务领域"', csv_js)


class JobMatchScoringTests(unittest.TestCase):
    def test_full_position_hard_fails_and_six_char_softening(self):
        module = load_viewer_module()
        # 1. Title + duty_opening hardware & AI Gateway trigger Hard Fails (>=2 -> C/SKIP, score<=45, NONE)
        hw_job = {
            "job_id": "hf1",
            "title": "AI+硬件产品经理",
            "boss_name": "某硬件厂",
            "company_industry": "智能硬件/消费电子",
        }
        hw_det = {
            "job_id": "hf1",
            "jd": "岗位职责：负责端侧软硬件融合产品规划与 AI Gateway 算力路由网关设计。\n任职要求：熟悉 NPU 芯片量产与 模型训练。",
        }
        res_hw = module.evaluate_job_match(
            hw_job,
            hw_det,
            base_pool={"master_terms": module.matcher._COLD_START_TEMPLATE_TERMS, "candidates": [], "has_masters": False},
        )
        self.assertEqual(res_hw["grade"], "C")
        self.assertEqual(res_hw["route_tier"], "SKIP")
        self.assertEqual(res_hw["best_template"], "NONE")
        self.assertLessEqual(res_hw["score"], 45)
        self.assertGreaterEqual(len(res_hw["hard_fails"]), 2)

        # 2. 6-char softening in req_main exempts optional items (优先/加分/更佳)
        soft_job = {
            "job_id": "soft1",
            "title": "AI应用产品经理",
            "boss_name": "某软件公司",
            "company_industry": "计算机软件",
        }
        soft_det = {
            "job_id": "soft1",
            "jd": "岗位职责：负责企业级智能体 Agent Workflow、RAG 知识库问答与大模型评测集建设。\n任职要求：具备从0到1 SaaS落地经验；熟悉 PyTorch 模型微调优先，有 SQL 经验加分。",
        }
        res_soft = module.evaluate_job_match(
            soft_job,
            soft_det,
            base_pool={"master_terms": module.matcher._COLD_START_TEMPLATE_TERMS, "candidates": [], "has_masters": False},
        )
        self.assertEqual(res_soft["hard_fails"], [])
        self.assertEqual(res_soft["best_template"], "M1")
        self.assertGreaterEqual(res_soft["score"], 75)

    def test_c_end_marketing_agent_routes_to_m3_not_m2(self):
        module = load_viewer_module()
        job = {
            "job_id": "c_mkt_1",
            "title": "C端海外营销Agent产品经理",
            "boss_name": "出海文娱科技",
            "company_industry": "社交网络与媒体",
            "skills": "C端产品 | AI产品 | AIGC",
        }
        det = {
            "job_id": "c_mkt_1",
            "jd": "岗位职责：负责海外短视频剪辑与内容创作营销Agent工具体验，提升C端用户增长 DAU 与留存转化，需跨团队协作推动音视频多模态生图落地。\n任职要求：1-3年以上消费级AIGC产品经验，产品感强。",
        }
        res = module.evaluate_job_match(
            job,
            det,
            base_pool={"master_terms": module.matcher._COLD_START_TEMPLATE_TERMS, "candidates": [], "has_masters": False},
        )
        self.assertEqual(res["best_template"], "M3", f"Expected M3 for C-end AIGC agent, got {res}")
        self.assertGreater(res["template_scores"]["M3"], res["template_scores"]["M2"])
        self.assertEqual(res["recommended_base_source"], "cold_start")

    def test_select_best_patch_base_prefers_overlap_and_skips_redacted_history(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            base_dir = root / "base_resumes"
            out_dir = root / "04_outputs"
            base_dir.mkdir()
            out_dir.mkdir()

            m1_json = {
                "target_role": "AI应用产品经理",
                "work_experiences": [{"company": "甲公司", "role": "AI产品经理", "period": "2022-2026", "summary": "负责大模型Agent", "bullets": ["搭建RAG与Workflow评测集"]}],
                "project_experiences": [],
            }
            (base_dir / "M1.json").write_text(json.dumps(m1_json, ensure_ascii=False), encoding="utf-8")
            (base_dir / "manifest.json").write_text(
                json.dumps({"masters": {"M1": {"json_path": "M1.json", "domains": ["Agent/AI平台"]}}}, ensure_ascii=False),
                encoding="utf-8",
            )

            # High-overlap clean history output
            clean_dir = out_dir / "20261208_好公司_AI产品_aaaa1111"
            clean_dir.mkdir()
            clean_json = {
                "job_id": "target_hist_1",
                "target_role": "在线教育AI产品经理",
                "work_experiences": [
                    {
                        "company": "小鹅通",
                        "role": "产品经理",
                        "period": "2020-2022",
                        "summary": "在线教育Agent与Workflow",
                        "bullets": ["负责大模型RAG知识库问答与Badcase评测，提升DAU与商业化"],
                    }
                ],
                "project_experiences": [],
            }
            (clean_dir / "tailored_experience.json").write_text(json.dumps(clean_json, ensure_ascii=False), encoding="utf-8")
            (clean_dir / "jd_snapshot.json").write_text(
                json.dumps({"job_id": "target_hist_1", "title": "在线教育AI产品", "company_industry": "在线教育"}, ensure_ascii=False),
                encoding="utf-8",
            )

            # Leaked history output (contains dummy redacted client name) must be filtered out
            leaked_dir = out_dir / "20261209_泄密目录_bbbb2222"
            leaked_dir.mkdir()
            leaked_json = {
                "job_id": "leaked_1",
                "target_role": "AI产品经理",
                "work_experiences": [{"company": "甲公司", "role": "PM", "period": "2022", "summary": "服务SecretClientName", "bullets": ["Agent Workflow RAG 评测"]}],
                "project_experiences": [],
            }
            (leaked_dir / "tailored_experience.json").write_text(json.dumps(leaked_json, ensure_ascii=False), encoding="utf-8")

            pool = module.matcher.load_base_candidates(
                base_resumes_dir=base_dir,
                outputs_dir=out_dir,
                redacted_names=["SecretClientName"],
            )
            paths = [c["display_path"] for c in pool["candidates"]]
            self.assertFalse(any("泄密目录" in p for p in paths))
            self.assertTrue(any("好公司" in p for p in paths))

            chosen, src = module.select_best_patch_base(
                ["Agent", "Workflow", "RAG", "在线教育", "商业化"],
                "M1",
                ["在线教育"],
                pool,
                job_id="target_hist_1",
            )
            self.assertEqual(src, "history")
            self.assertIn("好公司", chosen)

    def test_api_data_returns_matches_artifacts_returns_patch_note_and_ui_markers(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res_dir = root / "job-result"
            out_dir = root / "04_outputs"
            res_dir.mkdir()
            out_dir.mkdir()

            jobs = [
                {
                    "job_id": "m_job_1",
                    "title": "AI智能体产品经理",
                    "boss_name": "好未来教育",
                    "company_industry": "在线教育",
                    "skills": "Agent | RAG | 在线教育",
                }
            ]
            details = [
                {
                    "job_id": "m_job_1",
                    "jd": "岗位职责：负责在线教育领域大模型智能体 Agent Workflow、RAG 知识库及 Badcase 评测指标体系建设，推进 0-1 落地。",
                }
            ]
            (res_dir / "boss_jobs_20261209_1000.json").write_text(
                json.dumps({"keyword": "AI", "city": "深圳", "jobs": jobs}, ensure_ascii=False),
                encoding="utf-8",
            )
            (res_dir / "boss_details_20261209_1000.json").write_text(
                json.dumps(details, ensure_ascii=False),
                encoding="utf-8",
            )

            patch_dir = out_dir / "20261209_好未来_AIPM_m_job_1"
            patch_dir.mkdir()
            (patch_dir / "jd_snapshot.json").write_text(json.dumps({"job_id": "m_job_1"}), encoding="utf-8")
            (patch_dir / "resume.pdf").write_bytes(b"%PDF-1.4")
            (patch_dir / "boss_greeting.txt").write_text("【风格 A】\n开场白", encoding="utf-8")
            (patch_dir / "patch_note.md").write_text("# 增量微调记录\n- 修改2条", encoding="utf-8")

            server = module.create_server(host="127.0.0.1", port=0, result_dir=str(res_dir), output_dir=str(out_dir))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            port = server.server_address[1]
            try:
                with urlopen(f"http://127.0.0.1:{port}/api/data?jobs=boss_jobs_20261209_1000.json", timeout=5) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                self.assertIn("matches", data)
                m = data["matches"]["m_job_1"]
                self.assertIn(m["best_template"], ("M1", "M2", "M3"))
                self.assertIn(m["route_tier"], ("DIRECT_SEND", "PATCH_REUSE", "FULL_TAILOR"))
                self.assertIn("template_scores", m)
                self.assertIn("sub_scores", m)

                with urlopen(f"http://127.0.0.1:{port}/api/data?jobs=boss_jobs_20261209_1000.json&mode=pool", timeout=5) as resp_p:
                    pool_data = json.loads(resp_p.read().decode("utf-8"))
                self.assertIn("matches", pool_data)
                self.assertIn("m_job_1", pool_data["matches"])

                with urlopen(f"http://127.0.0.1:{port}/api/output-artifacts?job_id=m_job_1", timeout=5) as resp_a:
                    art = json.loads(resp_a.read().decode("utf-8"))
                self.assertEqual(art["match_analysis"], "")
                self.assertIn("增量微调记录", art["patch_note"])
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

        web_dir = ROOT_PATH / "scripts" / "viewer" / "web"
        index_html = (web_dir / "index.html").read_text(encoding="utf-8")
        for marker in (
            'id="matchTemplateFilterBox"',
            'id="matchTierFilterBox"',
            'value="match_desc"',
            'id="modalJumpMatch"',
        ):
            self.assertIn(marker, index_html)
        modal_js = (web_dir / "js" / "modal-detail.js").read_text(encoding="utf-8")
        for marker in ("modalMatchCard", "renderModalMatchCardContent", "复制微调指令", "复制全定制指令", "仅生成招呼语"):
            self.assertIn(marker, modal_js)
        table_js = (web_dir / "js" / "table.js").read_text(encoding="utf-8")
        for marker in ("match-badge-direct", "match-badge-patch", "match-badge-full", "match-badge-skip"):
            self.assertIn(marker, table_js)
        csv_js = (web_dir / "js" / "csv.js").read_text(encoding="utf-8")
        for col in ('"match_score"', '"best_template"', '"route_tier"', '"missing_keywords"'):
            self.assertIn(col, csv_js)


class AdhocScoreApiAndUiTests(unittest.TestCase):
    def test_health_and_score_adhoc_endpoints(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res_dir = root / "job-result"
            out_dir = root / "04_outputs"
            base_dir = root / "base_resumes"
            res_dir.mkdir()
            out_dir.mkdir()
            base_dir.mkdir()

            (base_dir / "M1_ai_eval_application.json").write_text(
                json.dumps(
                    {
                        "work_experiences": [
                            {
                                "company": "示例科技",
                                "bullets": ["负责 Agent Workflow、RAG 知识库与 Badcase 评测体系落地"],
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (base_dir / "M1_greeting.txt").write_text("【风格 A】\n6年AI产品经理，负责Agent与评测体系落地。", encoding="utf-8")

            server = module.create_server(
                host="127.0.0.1",
                port=0,
                result_dir=str(res_dir),
                output_dir=str(out_dir),
                base_resumes_dir=str(base_dir),
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            port = server.server_address[1]
            try:
                # 1. GET /api/health
                with urlopen(f"http://127.0.0.1:{port}/api/health", timeout=5) as resp:
                    health = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(health["ok"])
                self.assertEqual(health["service"], "boss-job-viewer")
                self.assertEqual(health["version"], "V3.3")
                self.assertTrue(health["boot_id"])

                # 2. POST /api/score-adhoc full payload
                body = json.dumps(
                    {
                        "title": "AI智能体产品经理",
                        "company": "星辰教育",
                        "industry": "在线教育",
                        "skills": "Agent, RAG, 评测",
                        "jd": "岗位职责：负责在线教育大模型 Agent Workflow、RAG 知识库与 Badcase 评测指标体系建设，推进 0-1 落地。",
                        "source": "viewer_modal",
                    },
                    ensure_ascii=False,
                ).encode("utf-8")
                req = Request(
                    f"http://127.0.0.1:{port}/api/score-adhoc",
                    data=body,
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    method="POST",
                )
                with urlopen(req, timeout=5) as resp:
                    scored = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(scored["ok"])
                self.assertEqual(scored["source"], "viewer_modal")
                self.assertIn("elapsed_ms", scored)
                self.assertIn("domain", scored)
                self.assertIn("match", scored)
                self.assertIn(scored["match"]["best_template"], ("M1", "M2", "M3"))
                self.assertIn("greetings", scored)
                self.assertIn("M1", scored["greetings"]["by_id"])

                # 3. Single-box JD-only paste + include_greetings=False
                jd_only = json.dumps(
                    {
                        "jd": "高级AI产品经理 负责B端SaaS中台架构、权限审批流与多端迭代交付。",
                        "include_greetings": False,
                    },
                    ensure_ascii=False,
                ).encode("utf-8")
                req2 = Request(
                    f"http://127.0.0.1:{port}/api/score-adhoc",
                    data=jd_only,
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    method="POST",
                )
                with urlopen(req2, timeout=5) as resp2:
                    scored2 = json.loads(resp2.read().decode("utf-8"))
                self.assertTrue(scored2["ok"])
                self.assertNotIn("greetings", scored2)
                self.assertGreater(scored2["input_summary"]["jd_chars"], 10)

                # 4. Hard-fail JD should cap/skip
                hf_body = json.dumps(
                    {
                        "title": "端侧AI硬件产品经理",
                        "jd": "岗位职责：负责智能穿戴硬件量产、NPU 芯片架构、大模型预训练与 SFT/RLHF 参数微调。",
                    },
                    ensure_ascii=False,
                ).encode("utf-8")
                req_hf = Request(
                    f"http://127.0.0.1:{port}/api/score-adhoc",
                    data=hf_body,
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    method="POST",
                )
                with urlopen(req_hf, timeout=5) as resp_hf:
                    scored_hf = json.loads(resp_hf.read().decode("utf-8"))
                self.assertEqual(scored_hf["match"]["route_tier"], "SKIP")
                self.assertGreaterEqual(len(scored_hf["match"]["hard_fails"]), 2)

                # 5. Empty JD -> 400
                empty_req = Request(
                    f"http://127.0.0.1:{port}/api/score-adhoc",
                    data=json.dumps({"jd": "   "}).encode("utf-8"),
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    method="POST",
                )
                with self.assertRaises(HTTPError) as ctx:
                    urlopen(empty_req, timeout=5)
                self.assertEqual(ctx.exception.code, 400)

                # 6. Oversized body -> 400 (send Content-Length header directly to avoid WinError 10053 RST race)
                import http.client as _http_client
                conn = _http_client.HTTPConnection("127.0.0.1", port, timeout=5)
                try:
                    conn.putrequest("POST", "/api/score-adhoc")
                    conn.putheader("Content-Type", "application/json; charset=utf-8")
                    conn.putheader("Content-Length", "140000")
                    conn.endheaders()
                    resp_big = conn.getresponse()
                    self.assertEqual(resp_big.status, 400)
                finally:
                    conn.close()

                # 7. Gibberish zero-signal text -> 0 score & SKIP
                gib_req = Request(
                    f"http://127.0.0.1:{port}/api/score-adhoc",
                    data=json.dumps({"jd": "sadfs", "include_greetings": False}).encode("utf-8"),
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    method="POST",
                )
                with urlopen(gib_req, timeout=5) as resp_gib:
                    scored_gib = json.loads(resp_gib.read().decode("utf-8"))
                self.assertEqual(scored_gib["match"]["score"], 0)
                self.assertEqual(scored_gib["match"]["route_tier"], "SKIP")
                self.assertEqual(scored_gib["match"]["best_template"], "NONE")

                # 8. Non-PM role mismatch -> capped <= 45 & SKIP
                role_req = Request(
                    f"http://127.0.0.1:{port}/api/score-adhoc",
                    data=json.dumps(
                        {
                            "title": "AI架构师",
                            "jd": "负责企业级大模型 Agent、RAG 知识库与系统架构设计，0-1落地。",
                            "include_greetings": False,
                        },
                        ensure_ascii=False,
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    method="POST",
                )
                with urlopen(role_req, timeout=5) as resp_role:
                    scored_role = json.loads(resp_role.read().decode("utf-8"))
                self.assertEqual(scored_role["match"]["route_tier"], "SKIP")
                self.assertLessEqual(scored_role["match"]["score"], 45)
                self.assertTrue(any("非目标职能" in h for h in scored_role["match"]["hard_fails"]))
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_adhoc_scorer_ui_markers_present(self):
        web_dir = ROOT_PATH / "scripts" / "viewer" / "web"
        index_html = (web_dir / "index.html").read_text(encoding="utf-8")
        for marker in (
            'id="adhocScoreBtn"',
            'id="adhocScoreModal"',
            'id="adhocJdTextarea"',
            'id="adhocSubmitBtn"',
            'id="adhocMatchCardMount"',
        ):
            self.assertIn(marker, index_html)
        api_js = (web_dir / "js" / "api.js").read_text(encoding="utf-8")
        self.assertIn('"/api/score-adhoc"', api_js)
        actions_js = (web_dir / "js" / "modals-action.js").read_text(encoding="utf-8")
        for marker in ("openAdhocScoreModal", "submitAdhocScore", "renderAdhocResultView"):
            self.assertIn(marker, actions_js)


class ExtensionSaveJobTests(unittest.TestCase):
    def test_save_extension_job_upsert_non_empty_merge_and_viewer_pairing(self):
        import hashlib

        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res_dir = root / "job-result"
            out_dir = root / "04_outputs"
            base_dir = root / "base_resumes"
            res_dir.mkdir()
            out_dir.mkdir()
            base_dir.mkdir()

            enc_id = "3e96736e086034dc0nJ80ty6GFNZ"
            canonical_link = f"https://www.zhipin.com/job_detail/{enc_id}.html"
            expected_job_id = hashlib.md5(canonical_link.encode("utf-8")).hexdigest()[:16]

            server = module.create_server(
                host="127.0.0.1",
                port=0,
                result_dir=str(res_dir),
                output_dir=str(out_dir),
                base_resumes_dir=str(base_dir),
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            port = server.server_address[1]
            try:
                # 1. Before save: score-adhoc reports not saved yet
                score_req = Request(
                    f"http://127.0.0.1:{port}/api/score-adhoc",
                    data=json.dumps(
                        {
                            "encrypt_job_id": enc_id,
                            "job_url": canonical_link + "?lid=abc&securityId=xyz",
                            "title": "AI负责人",
                            "company": "雷特科技",
                            "jd": "负责大模型 Agent 与 RAG 知识库产品规划与 0-1 落地。",
                            "include_greetings": False,
                        },
                        ensure_ascii=False,
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    method="POST",
                )
                with urlopen(score_req, timeout=5) as r0:
                    s0 = json.loads(r0.read().decode("utf-8"))
                self.assertEqual(s0["local_status"]["job_id"], expected_job_id)
                self.assertFalse(s0["local_status"]["in_extension_batch"])

                # 2. Save full detail-page record with auto_star=True
                save_req1 = Request(
                    f"http://127.0.0.1:{port}/api/save-extension-job",
                    data=json.dumps(
                        {
                            "encrypt_job_id": enc_id,
                            "job_url": canonical_link + "?lid=abc",
                            "title": "AI负责人（跨境电商）",
                            "company": "雷特科技",
                            "salary": "30-60K·13薪",
                            "location": "深圳·龙华区",
                            "tags": "10年以上 | 本科",
                            "boss_title": "招聘经理",
                            "boss_active_status": "今日活跃",
                            "company_industry": "电子商务",
                            "company_scale": "1000-9999人",
                            "company_stage": "不需要融资",
                            "welfare": "五险一金 | 年终奖",
                            "company_intro": "雷特科技成立于2018年，服务全国高校、中小学与幼儿园及企业级客户。",
                            "established_date": "2018-05-12",
                            "registered_capital": "1000万人民币",
                            "work_address": "深圳南山区侨城坊11栋",
                            "company_full_name": "深圳市雷特科技有限公司",
                            "skills": ["RAG/知识库", "大模型/Agent"],
                            "jd": "岗位职责：负责企业级大模型 Agent 与 RAG 知识库落地。",
                            "auto_star": True,
                            "status": "已打招呼待回复",
                        },
                        ensure_ascii=False,
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    method="POST",
                )
                with urlopen(save_req1, timeout=5) as r1:
                    saved1 = json.loads(r1.read().decode("utf-8"))
                self.assertTrue(saved1["ok"])
                self.assertEqual(saved1["action"], "created")
                self.assertEqual(saved1["job_id"], expected_job_id)
                self.assertEqual(saved1["total_saved"], 1)
                self.assertTrue(saved1["annotation"]["starred"])
                self.assertEqual(saved1["annotation"]["status"], "已打招呼待回复")

                # 3. Re-save same job from dual-pane list with PUA-garbled salary & empty scale -> must preserve plain salary & non-empty fields
                save_req2 = Request(
                    f"http://127.0.0.1:{port}/api/save-extension-job",
                    data=json.dumps(
                        {
                            "encrypt_job_id": enc_id,
                            "title": "AI负责人（跨境电商）",
                            "company": "雷特科技",
                            "salary": "\ue034\ue031-\ue037\ue031K·\ue032\ue034薪",
                            "company_scale": "",
                            "company_stage": "",
                            "welfare": "",
                            "jd": "岗位职责：负责企业级大模型 Agent 与 RAG 知识库落地（更新）。",
                        },
                        ensure_ascii=False,
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    method="POST",
                )
                with urlopen(save_req2, timeout=5) as r2:
                    saved2 = json.loads(r2.read().decode("utf-8"))
                self.assertEqual(saved2["action"], "updated")
                self.assertEqual(saved2["total_saved"], 1)

                jobs_doc = json.loads((res_dir / "boss_jobs_extension_saved.json").read_text(encoding="utf-8"))
                self.assertEqual(jobs_doc["total"], 1)
                self.assertEqual(jobs_doc["jobs"][0]["salary"], "30-60K·13薪")
                self.assertEqual(jobs_doc["jobs"][0]["company_scale"], "1000-9999人")
                self.assertEqual(jobs_doc["jobs"][0]["welfare"], "五险一金 | 年终奖")

                details_doc = json.loads((res_dir / "boss_details_extension_saved.json").read_text(encoding="utf-8"))
                self.assertEqual(details_doc[0]["established_date"], "2018-05-12")
                self.assertEqual(details_doc[0]["registered_capital"], "1000万人民币")
                self.assertEqual(details_doc[0]["work_address"], "深圳南山区侨城坊11栋")
                self.assertIn("雷特科技成立于2018年", details_doc[0]["company_intro"])

                # 4. Save a second distinct job -> same single batch, total_saved == 2
                save_req3 = Request(
                    f"http://127.0.0.1:{port}/api/save-extension-job",
                    data=json.dumps(
                        {
                            "title": "高级AI产品经理",
                            "company": "星辰科技",
                            "jd": "负责 AI SaaS 平台建设与 Prompt 评测。",
                        },
                        ensure_ascii=False,
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    method="POST",
                )
                with urlopen(save_req3, timeout=5) as r3:
                    saved3 = json.loads(r3.read().decode("utf-8"))
                self.assertEqual(saved3["action"], "created")
                self.assertEqual(saved3["total_saved"], 2)

                # 5. Viewer auto-discovers & pairs extension_saved batch + score-adhoc sees in_extension_batch=True
                catalog = module.scan_result_directory(str(res_dir))
                self.assertEqual([f["filename"] for f in catalog["jobs_files"]], ["boss_jobs_extension_saved.json"])
                self.assertEqual([f["filename"] for f in catalog["details_files"]], ["boss_details_extension_saved.json"])
                ds = module.load_dataset(str(res_dir), jobs_filename="boss_jobs_extension_saved.json")
                self.assertEqual(len(ds["jobs"]), 2)
                self.assertEqual(len(ds["details"]), 2)
                # Ensure company_intro containing '幼儿园' does NOT pollute JD hard-fail detection
                self.assertFalse(
                    any("幼儿园" in hf for hf in ds["matches"][expected_job_id]["hard_fails"])
                )

                with urlopen(score_req, timeout=5) as r_after:
                    s_after = json.loads(r_after.read().decode("utf-8"))
                self.assertTrue(s_after["local_status"]["in_extension_batch"])
                self.assertTrue(s_after["local_status"]["in_any_local_batch"])
                self.assertEqual(s_after["local_status"]["saved_company_meta"]["established_date"], "2018-05-12")
                self.assertEqual(s_after["local_status"]["saved_company_meta"]["registered_capital"], "1000万人民币")
                self.assertEqual(s_after["local_status"]["saved_company_meta"]["work_address"], "深圳南山区侨城坊11栋")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

        web_dir = ROOT_PATH / "scripts" / "viewer" / "web"
        self.assertIn('id="modalTabCompany"', (web_dir / "index.html").read_text(encoding="utf-8"))
        self.assertIn("renderModalCompanyBody", (web_dir / "js" / "modal-detail.js").read_text(encoding="utf-8"))


class AdhocSignalAndEnhancedValidityTests(unittest.TestCase):
    def test_v31_signal_rules_and_cross_history_checks(self):
        import hashlib

        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res_dir = root / "job-result"
            out_dir = root / "04_outputs"
            base_dir = root / "base_resumes"
            res_dir.mkdir()
            out_dir.mkdir()
            base_dir.mkdir()

            # Prepare historical batch (40 days ago) for LONG_HANGING & CROSS_COMPANY_DUP
            enc_hang = "hangJobEncId0001"
            hang_link = f"https://www.zhipin.com/job_detail/{enc_hang}.html"
            hang_jid = hashlib.md5(hang_link.encode("utf-8")).hexdigest()[:16]
            shared_jd = (
                "岗位职责：\n"
                "1. 负责企业级AI大模型智能体 Agent Workflow 与 RAG 知识库产品规划与0-1落地。\n"
                "2. 建立完整的评测指标体系与 Badcase 归因机制，持续优化模型输出质量。\n"
                "3. 协同算法、工程与业务团队推进多端产品迭代交付与商业化变现。\n"
                "任职要求：\n"
                "1. 本科及以上学历，5年以上B端SaaS或AI产品经理经验，具备强业务抽象能力。\n"
                "2. 熟悉 Prompt 工程、向量检索、工作流编排与大模型应用落地全流程。\n"
                "3. 良好的跨部门沟通与项目管理能力，有成功商业化项目案例优先。"
            )
            (res_dir / "boss_jobs_20261001_1000.json").write_text(
                json.dumps(
                    {
                        "keyword": "AI产品经理",
                        "city": "深圳",
                        "scraped_at": "2026-10-01T10:00:00",
                        "jobs": [
                            {
                                "job_id": hang_jid,
                                "title": "高级AI产品经理",
                                "boss_name": "老牌外包公司A",
                                "salary": "30-45K",
                                "job_link": hang_link,
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (res_dir / "boss_details_20261001_1000.json").write_text(
                json.dumps(
                    [
                        {
                            "job_id": hang_jid,
                            "company": "老牌外包公司A",
                            "title": "高级AI产品经理",
                            "jd": shared_jd,
                        }
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            server = module.create_server(
                host="127.0.0.1",
                port=0,
                result_dir=str(res_dir),
                output_dir=str(out_dir),
                base_resumes_dir=str(base_dir),
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            port = server.server_address[1]
            try:
                def post_score(payload):
                    req = Request(
                        f"http://127.0.0.1:{port}/api/score-adhoc",
                        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                        headers={"Content-Type": "application/json; charset=utf-8"},
                        method="POST",
                    )
                    with urlopen(req, timeout=5) as resp:
                        return json.loads(resp.read().decode("utf-8"))

                # 1. dom_plain / api_passive salary gets full +5 source score + established>=3y boost
                r_good = post_score({
                    "title": "高级AI产品经理",
                    "company": "稳健科技",
                    "boss_title": "招聘经理",
                    "boss_active_status": "刚刚活跃",
                    "salary": "30-45K·14薪",
                    "salary_source": "api_passive",
                    "location": "深圳·南山区·科技园",
                    "company_scale": "100-499人",
                    "company_stage": "不需要融资",
                    "company_industry": "人工智能",
                    "established_date": "2018-05-01",
                    "registered_capital": "2000万人民币",
                    "work_address": "深圳南山区科技园A座",
                    "company_intro": "稳健科技专注企业级AI应用与智能体研发，服务数百家大中型企业客户，拥有完整自研产品矩阵与成熟商业化体系。" * 2,
                    "skills": ["Agent", "RAG"],
                    "welfare": "五险一金 | 年终奖",
                    "jd": "岗位职责：\n1. 负责SaaS与AI智能体产品规划。\n2. 搭建Prompt评测与知识库体系。\n3. 推动商业化增长。\n任职要求：\n1. 5年以上B端AI产品经验，懂大模型与工作流。",
                    "include_greetings": False,
                })
                sig_good = r_good["signal"]
                self.assertEqual(sig_good["tier"], "优")
                self.assertEqual(sig_good["subscores"]["salary"], 15)
                self.assertTrue(any("实体工商资历" in p for p in sig_good["positives"]))

                # 2. Young startup (< 1 year) -> soft -3 penalty only, NOT hard cap
                r_young = post_score({
                    "title": "AI产品经理",
                    "company": "极新初创",
                    "boss_title": "创始人",
                    "boss_active_status": "在线",
                    "salary": "30-45K",
                    "salary_source": "dom_plain",
                    "location": "深圳·南山区",
                    "company_scale": "20-99人",
                    "company_stage": "天使轮",
                    "established_date": "2026-09-01",
                    "jd": "岗位职责：\n1. 负责AI产品0-1规划。\n2. 推进Agent落地。\n3. 优化用户体验。\n任职要求：\n1. 熟悉LLM与RAG。",
                    "include_greetings": False,
                })
                sig_young = r_young["signal"]
                self.assertEqual(sig_young["flags"], [])
                self.assertTrue(any("成立不足 1 年" in r for r in sig_young["risks"]))

                # 3. Official goldHunter + JOB_CLOSED hard caps
                r_closed = post_score({
                    "title": "AI产品经理",
                    "company": "某公司",
                    "job_status": "closed",
                    "goldHunter": True,
                    "jd": shared_jd,
                    "include_greetings": False,
                })
                sig_closed = r_closed["signal"]
                self.assertIn("JOB_CLOSED", sig_closed["flags"])
                self.assertIn("AGENCY_OUTSOURCE", sig_closed["flags"])
                self.assertLessEqual(sig_closed["score"], 20)
                self.assertEqual(sig_closed["tier"], "差")

                # 4. Historical LONG_HANGING (>= 30 days) on same job_id
                r_hang = post_score({
                    "encrypt_job_id": enc_hang,
                    "job_url": hang_link,
                    "title": "高级AI产品经理",
                    "company": "老牌外包公司A",
                    "boss_active_status": "今日活跃",
                    "salary": "30-45K",
                    "salary_source": "api_passive",
                    "jd": shared_jd,
                    "include_greetings": False,
                })
                sig_hang = r_hang["signal"]
                self.assertIn("LONG_HANGING", sig_hang["flags"])
                self.assertLessEqual(sig_hang["score"], 60)

                # 5. Cross-company 12-gram duplicate against local history
                r_dup = post_score({
                    "title": "高级AI产品经理",
                    "company": "换皮公司B",
                    "boss_active_status": "在线",
                    "salary": "30-45K",
                    "salary_source": "api_passive",
                    "jd": shared_jd,
                    "include_greetings": False,
                })
                sig_dup = r_dup["signal"]
                self.assertIn("CROSS_COMPANY_DUP", sig_dup["flags"])
                self.assertLessEqual(sig_dup["score"], 55)
                self.assertIn(
                    "老牌外包公司A",
                    " ".join(sig_dup["risks"]),
                )
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)


class PersonaTwoStageMatcherV32Tests(unittest.TestCase):
    def test_internal_boundary_gate_prevents_industry_misrouting(self):
        module = load_viewer_module()
        # 1. Telecom hardware manufacturer hiring internal PLM/ALM R&D efficiency AI PM -> must route to A (M1), NOT hardware skip
        hw_internal_job = {
            "job_id": "v32_int_1",
            "title": "ai产品经理",
            "boss_name": "某大型通信终端企业",
            "company_industry": "通信/网络设备",
            "company_scale": "10000人以上",
        }
        hw_internal_det = {
            "job_id": "v32_int_1",
            "jd": (
                "岗位职责：围绕公司内部数字化与研发效能建设需求，推动大模型与 Agent 在企业内部场景应用落地，"
                "重点面向 PLM、ALM、研发管理与知识中台方向，提升多条业务线协同效率与交付质量。\n"
                "任职要求：3年以上AI或企业平台产品经验，具备良好的流程梳理与推进能力。"
            ),
        }
        res_int = module.evaluate_job_match(hw_internal_job, hw_internal_det)
        self.assertEqual(res_int["persona"]["primary"], "A")
        self.assertTrue(res_int["persona"]["internal_gate"])
        self.assertEqual(res_int["best_template"], "M1")
        self.assertNotEqual(res_int["route_tier"], "SKIP")

        # 2. Casual game studio hiring company-level internal AI mid-platform PM -> must route to A (M1), NOT C
        game_mid_job = {
            "job_id": "v32_int_2",
            "title": "AI应用产品经理（中台）",
            "boss_name": "某休闲游戏发行公司",
            "company_industry": "游戏",
        }
        game_mid_det = {
            "job_id": "v32_int_2",
            "jd": (
                "我们是休闲游戏公司，全球买量发行。现需搭建公司级 AI 中台能力，以内部提效为核心，"
                "将 Agent 与工作流能力沉淀为可复用中台产品，赋能公司内部各业务线规模化落地，提升自动化覆盖率。"
            ),
        }
        res_game = module.evaluate_job_match(game_mid_job, game_mid_det)
        self.assertEqual(res_game["persona"]["primary"], "A")
        self.assertEqual(res_game["best_template"], "M1")

    def test_hybrid_persona_blocks_direct_send_and_locks_same_persona_base(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            base_dir = root / "base_resumes"
            out_dir = root / "04_outputs"
            base_dir.mkdir()
            out_dir.mkdir()

            for tid, persona_code, doms in (
                ("M1", "A", ["Agent/AI平台"]),
                ("M2", "B", ["CRM/企服/SaaS", "ERP/供应链/物流"]),
                ("M3", "C", ["AIGC/多模态", "社交/文娱/游戏"]),
            ):
                payload = {
                    "target_role": f"{tid}_role",
                    "work_experiences": [
                        {
                            "company": "示例科技",
                            "role": "AI产品经理",
                            "period": "2022-2026",
                            "bullets": [
                                "主导大模型 Agent Workflow、RAG 知识库、多模态 AIGC 与 SaaS 商业化 0-1落地，提升 DAU增长 与批量提效"
                            ],
                        }
                    ],
                    "project_experiences": [],
                }
                (base_dir / f"{tid}.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

            manifest = {
                "masters": {
                    "M1": {"json_path": "M1.json", "persona": "A", "short_label": "M1·平台提效", "domains": ["Agent/AI平台"]},
                    "M2": {"json_path": "M2.json", "persona": "B", "short_label": "M2·垂直行业", "domains": ["ERP/供应链/物流"]},
                    "M3": {"json_path": "M3.json", "persona": "C", "short_label": "M3·C端增长", "domains": ["AIGC/多模态"]},
                }
            }
            (base_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            pool = module.matcher.load_base_candidates(base_resumes_dir=base_dir, outputs_dir=out_dir)

            # 1. C-end marketing role at a logistics company: even though M2 owns 'ERP/供应链/物流', patch base MUST lock to M3!
            c_in_logistics = module.evaluate_job_match(
                {"job_id": "log_c_1", "title": "C端AI营销与短视频AIGC产品经理", "company_industry": "快递"},
                {
                    "job_id": "log_c_1",
                    "jd": "岗位职责：面向个人消费者与内容创作者打造消费级多模态视频生成与社交裂变 App，提升 DAU、次留与会员订阅转化。",
                },
                base_pool=pool,
            )
            self.assertEqual(c_in_logistics["persona"]["primary"], "C")
            self.assertEqual(c_in_logistics["best_template"], "M3")
            self.assertTrue(c_in_logistics["recommended_base"].endswith("M3.json"))

            # 2. Hybrid B+C role (merchant SaaS + AIGC landing page creative) -> must NOT be DIRECT_SEND even with high score
            hyb_job = {"job_id": "hyb_bc_1", "title": "AI产品经理（商家落地页生成Agent）", "company_industry": "互联网"}
            hyb_det = {
                "job_id": "hyb_bc_1",
                "jd": (
                    "岗位职责：面向跨境独立站商家与企业客户打造标准化 SaaS 营销工具，"
                    "利用多模态 AIGC 图像生成与短视频混剪产出高审美落地页，优化投放 ROI、CTR 与付费转化率。"
                ),
            }
            res_hyb = module.evaluate_job_match(hyb_job, hyb_det, base_pool=pool)
            if res_hyb["persona"]["mode"] == "hybrid":
                self.assertNotEqual(res_hyb["route_tier"], "DIRECT_SEND")
            self.assertGreaterEqual(res_hyb["score"], 65)
            self.assertTrue(res_hyb["recommended_base"].endswith(f"{res_hyb['best_template']}.json"))

    def test_industry_years_barrier_and_overseas_hard_gate(self):
        module = load_viewer_module()
        # 1. Strict >=3 years foreign vertical experience -> triggers INDUSTRY_YEARS_BARRIER & caps <= 79
        strict_fin = module.evaluate_job_match(
            {"job_id": "fin_strict", "title": "金融AI产品经理", "company_industry": "互联网金融"},
            {
                "job_id": "fin_strict",
                "jd": "岗位职责：负责银行信贷 Agent Workflow 与知识库建设。\n任职要求：5年以上金融行业经验，熟悉信贷业务流程。",
            },
        )
        self.assertTrue(any("异质行业年限门槛" in h for h in strict_fin["hard_fails"]))
        self.assertLessEqual(strict_fin["score"], 79)
        self.assertNotEqual(strict_fin["route_tier"], "DIRECT_SEND")

        # 2. OR-clause fallback to B2B/SaaS exempts INDUSTRY_YEARS_BARRIER
        or_exempt = module.evaluate_job_match(
            {"job_id": "fin_or", "title": "企业AI产品经理", "company_industry": "计算机软件"},
            {
                "job_id": "fin_or",
                "jd": "岗位职责：负责企业客户智能客服 Agent Workflow 与 RAG 知识库。\n任职要求：3年以上供应链或B端SaaS产品经验。",
            },
        )
        self.assertFalse(any("异质行业年限门槛" in h for h in or_exempt["hard_fails"]))

        # 3. Hard overseas operations / English working language -> unpatchable overseas_hard & caps <= 79
        ov_hard = module.evaluate_job_match(
            {"job_id": "ov_1", "title": "海外C端AI产品经理", "company_industry": "互联网"},
            {
                "job_id": "ov_1",
                "jd": "岗位职责：负责消费级多模态 AIGC 产品规划与 DAU 增长。\n任职要求：具备海外市场增长经验，英语可作为工作语言流利沟通。",
            },
        )
        self.assertIn("overseas_hard", ov_hard["persona"]["unpatchable_modules"])
        self.assertLessEqual(ov_hard["score"], 79)
        self.assertNotEqual(ov_hard["route_tier"], "DIRECT_SEND")

    def test_persona_override_annotation_api_and_extension_zero_innerhtml(self):
        module = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res_dir = root / "job-result"
            out_dir = root / "04_outputs"
            base_dir = root / "base_resumes"
            res_dir.mkdir()
            out_dir.mkdir()
            base_dir.mkdir()

            jobs = [{"job_id": "ov_job_1", "title": "AI产品经理", "boss_name": "测试企服", "company_industry": "企业服务"}]
            details = [{"job_id": "ov_job_1", "jd": "岗位职责：负责 B端 SaaS 客户 CRM 智能体规划与商业化落地。"}]
            (res_dir / "boss_jobs_20261214_1000.json").write_text(
                json.dumps({"keyword": "AI", "city": "深圳", "jobs": jobs}, ensure_ascii=False),
                encoding="utf-8",
            )
            (res_dir / "boss_details_20261214_1000.json").write_text(
                json.dumps(details, ensure_ascii=False),
                encoding="utf-8",
            )

            server = module.create_server(
                host="127.0.0.1",
                port=0,
                result_dir=str(res_dir),
                output_dir=str(out_dir),
                base_resumes_dir=str(base_dir),
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            port = server.server_address[1]
            try:
                # Default routes to B (M2)
                with urlopen(f"http://127.0.0.1:{port}/api/data?jobs=boss_jobs_20261214_1000.json", timeout=5) as r0:
                    d0 = json.loads(r0.read().decode("utf-8"))
                self.assertEqual(d0["matches"]["ov_job_1"]["persona"]["primary"], "B")
                self.assertEqual(d0["matches"]["ov_job_1"]["best_template"], "M2")

                # Persist persona_override="A", applied_template="M1", status="已约面"
                ann_req = Request(
                    f"http://127.0.0.1:{port}/api/annotations",
                    data=json.dumps(
                        {
                            "key": "ov_job_1",
                            "persona_override": "A",
                            "applied_template": "M1",
                            "status": "已约面",
                        },
                        ensure_ascii=False,
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    method="POST",
                )
                with urlopen(ann_req, timeout=5) as ra:
                    ann_res = json.loads(ra.read().decode("utf-8"))
                self.assertEqual(ann_res["item"]["persona_override"], "A")
                self.assertEqual(ann_res["item"]["applied_template"], "M1")
                self.assertEqual(ann_res["item"]["status"], "已约面")

                # Reload /api/data -> override locks persona to A and template to M1
                with urlopen(f"http://127.0.0.1:{port}/api/data?jobs=boss_jobs_20261214_1000.json", timeout=5) as r1:
                    d1 = json.loads(r1.read().decode("utf-8"))
                self.assertEqual(d1["matches"]["ov_job_1"]["persona"]["primary"], "A")
                self.assertEqual(d1["matches"]["ov_job_1"]["persona"]["override"], "A")
                self.assertEqual(d1["matches"]["ov_job_1"]["best_template"], "M1")

                # /api/master-greetings exposes single-source-of-truth template_labels & persona_labels
                with urlopen(f"http://127.0.0.1:{port}/api/master-greetings", timeout=5) as rg:
                    g_data = json.loads(rg.read().decode("utf-8"))
                self.assertIn("template_labels", g_data)
                self.assertIn("persona_labels", g_data)
                self.assertEqual(g_data["by_id"]["M1"]["persona"], "A")
                self.assertEqual(g_data["by_id"]["M2"]["persona"], "B")
                self.assertEqual(g_data["by_id"]["M3"]["persona"], "C")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

        ext_dir = ROOT_PATH.parent / "browser-extension"
        if ext_dir.is_dir():
            for js_file in ext_dir.glob("*.js"):
                src = js_file.read_text(encoding="utf-8")
                self.assertNotIn("innerHTML", src, f"Forbidden innerHTML found in {js_file.name}")

    def test_v322_greeting_keywords_position_ranking_and_skill_filtering(self):
        from scripts.viewer import matcher as mmod

        adhoc = mmod.evaluate_adhoc_jd(
            {
                "title": "高级RAG与工作流AI产品经理",
                "company": "某跨境供应链科技",
                "industry": "电子商务",
                "skills": ["产品经理", "3-5年", "RAG", "跨境履约", "智能补货", "LangChain"],
                "jd": (
                    "岗位职责：\n"
                    "1. 负责跨境电商供应链与ERP系统的多租户SaaS商业化产品规划，落地RAG知识库与Agent工作流。\n"
                    "2. 推动从0到1上线与数据分析闭环。\n"
                    "任职要求：\n"
                    "1. 5年以上B端产品经验，熟悉LangChain编排与跨境履约链路。\n"
                    "加分项：\n"
                    "有AI Coding原型验证经验优先。"
                ),
                "source": "extension",
            },
            base_resumes_dir=pathlib.Path("__nonexistent_master_dir__"),
        )
        gk = adhoc["match"]["greeting_keywords"]
        self.assertIsInstance(gk, dict)
        # Direct raw JD keyword extraction preserves original phrasing & safety coloring
        raw_texts = [x["text"] for x in gk["raw_items"]]
        self.assertTrue(any("RAG" in t for t in raw_texts))
        self.assertIn("跨境履约", raw_texts)
        self.assertIn("智能补货", raw_texts)
        for noise in ("产品经理", "3-5年", "LangChain"):
            self.assertNotIn(noise, raw_texts)

        # Per-template items carry matched / patchable / jd_raw coloring
        for tid in ("M1", "M2", "M3"):
            self.assertIn(tid, gk["by_template"])
            self.assertIn("items", gk["by_template"][tid])
            self.assertIn("RAG", gk["by_template"][tid]["matched"])
            item_map = {it["text"]: it["kind"] for it in gk["by_template"][tid]["items"]}
            self.assertEqual(item_map.get("跨境履约"), "jd_raw")
        # M3 covers AI Coding, while M2 marks AI Coding as patchable
        self.assertIn("AI Coding", gk["by_template"]["M3"]["matched"])
        self.assertIn("AI Coding", gk["by_template"]["M2"]["patchable"])
        self.assertIn("LangChain", gk["forbidden"])
        self.assertTrue(len(gk["domain_tags"]) >= 1)

    def test_extension_saved_batch_preserves_per_job_scraped_time(self):
        viewer_mod = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            # Cumulative extension batch: file-level scraped_at reflects the newest job (12-15 11:30),
            # while job_old was saved earlier on 12-11 09:15.
            ext_jobs_payload = {
                "keyword": "插件收藏",
                "city": "不限",
                "scraped_at": "2026-12-15T11:30:00",
                "total": 2,
                "jobs": [
                    {
                        "job_id": "ext_old_1",
                        "title": "AI产品经理A",
                        "boss_name": "旧收藏公司",
                        "salary": "30-45K",
                        "location": "深圳·南山区",
                        "job_link": "https://www.zhipin.com/job_detail/extold1.html",
                        "saved_at": "2026-12-11T09:15:00",
                    },
                    {
                        "job_id": "ext_new_2",
                        "title": "AI产品经理B",
                        "boss_name": "新收藏公司",
                        "salary": "35-50K",
                        "location": "深圳·南山区",
                        "job_link": "https://www.zhipin.com/job_detail/extnew2.html",
                        "saved_at": "2026-12-15T11:30:00",
                    },
                ],
            }
            ext_details_payload = [
                {
                    "job_id": "ext_old_1",
                    "title": "AI产品经理A",
                    "company": "旧收藏公司",
                    "jd": "负责企业级AI智能体与RAG知识库产品落地。",
                    "refreshed_at": "2026-12-11T09:15:00",
                },
                {
                    "job_id": "ext_new_2",
                    "title": "AI产品经理B",
                    "company": "新收藏公司",
                    "jd": "负责B端SaaS与工作流产品规划。",
                    "refreshed_at": "2026-12-15T11:30:00",
                },
            ]
            (root / "boss_jobs_extension_saved.json").write_text(
                json.dumps(ext_jobs_payload, ensure_ascii=False), encoding="utf-8"
            )
            (root / "boss_details_extension_saved.json").write_text(
                json.dumps(ext_details_payload, ensure_ascii=False), encoding="utf-8"
            )

            # 1. Single-batch mode: ext_old_1 must keep 2026-12-11 09:15 (NOT overwritten by 2026-12-15 11:30)
            single = viewer_mod.load_dataset(str(root), jobs_filename="boss_jobs_extension_saved.json")
            self.assertEqual(single["diff"]["ext_old_1"]["latest_scraped_at"], "2026-12-11 09:15")
            self.assertEqual(single["diff"]["ext_old_1"]["merge_meta"]["last_seen_at"], "2026-12-11 09:15")
            self.assertEqual(single["diff"]["ext_new_2"]["latest_scraped_at"], "2026-12-15 11:30")

            # 2. Pool mode merged with a regular batch (2026-12-13 10:00):
            # ext_old_1 appears in regular batch on 12-13 -> should show 12-13 10:00, never polluted by 12-15 11:30
            reg_jobs_payload = {
                "keyword": "AI产品",
                "city": "深圳",
                "scraped_at": "2026-12-13T10:00:00",
                "total": 1,
                "jobs": [
                    {
                        "job_id": "ext_old_1",
                        "title": "AI产品经理A",
                        "boss_name": "旧收藏公司",
                        "salary": "30-45K",
                        "location": "深圳·南山区",
                        "job_link": "https://www.zhipin.com/job_detail/extold1.html",
                    }
                ],
            }
            (root / "boss_jobs_20261213_1000.json").write_text(
                json.dumps(reg_jobs_payload, ensure_ascii=False), encoding="utf-8"
            )
            pool_res = viewer_mod.load_dataset(
                str(root),
                jobs_filename="boss_jobs_20261213_1000.json,boss_jobs_extension_saved.json",
                mode_override="pool",
            )
            self.assertEqual(pool_res["diff"]["ext_old_1"]["latest_scraped_at"], "2026-12-13 10:00")
            self.assertEqual(pool_res["diff"]["ext_new_2"]["latest_scraped_at"], "2026-12-15 11:30")

    def test_v33_interview_masters_custom_intro_and_prep_artifacts(self):
        viewer_mod = load_viewer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            ib_dir = root / "interview_base"
            ib_dir.mkdir()
            out_dir = root / "04_outputs"
            job_dir = out_dir / "20261215_示例_AI产品_abcdef12"
            job_dir.mkdir(parents=True)
            (job_dir / "jd_snapshot.json").write_text(
                json.dumps({"job_id": "abcdef1234567890"}, ensure_ascii=False), encoding="utf-8"
            )
            (job_dir / "interview_prep.md").write_text(
                "# 考前准备\n\n## 2 分钟标准版\n> 面试官您好，我是示例候选人。\n", encoding="utf-8"
            )

            for pid, tid in (("A", "M1"), ("B", "M2"), ("C", "M3")):
                (ib_dir / f"{pid}_intro.json").write_text(
                    json.dumps(
                        {
                            "persona": pid,
                            "template_id": tid,
                            "label": f"{pid}·测试画像",
                            "hook_ids": ["H1"],
                            "versions": {
                                "1min": {"label": "1 分钟", "script": f"{pid} 1min script", "outline_4": ["a", "b", "c", "d"]},
                                "2min": {"label": "2 分钟", "script": f"{pid} 2min script", "outline_4": ["a", "b", "c", "d"]},
                                "3min": {"label": "3 分钟", "script": f"{pid} 3min script", "outline_4": ["a", "b", "c", "d"]},
                            },
                            "round_tips": {"round_1": "一面聚焦执行"},
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
            (ib_dir / "hooks_bank.json").write_text(
                json.dumps({"hooks": [{"id": "H1", "title": "测试钩子", "one_liner": "一句话"}]}, ensure_ascii=False),
                encoding="utf-8",
            )
            (ib_dir / "defense_cards.json").write_text(
                json.dumps({"cards": [{"id": "leaving_reason", "title": "离职原因", "answer_30s": "追求更大舞台"}]}, ensure_ascii=False),
                encoding="utf-8",
            )

            server = viewer_mod.create_server(
                host="127.0.0.1",
                port=0,
                result_dir=str(root),
                output_dir=str(out_dir),
                interview_base_dir=str(ib_dir),
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                # 1. GET /api/interview-masters
                with urlopen(f"http://127.0.0.1:{port}/api/interview-masters", timeout=5) as resp:
                    im = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(im["ok"])
                self.assertTrue(im["base_dir_exists"])
                self.assertEqual(im["by_persona"]["A"]["versions"]["2min"]["script"], "A 2min script")
                self.assertEqual(len(im["hooks"]), 1)
                self.assertEqual(len(im["defense_cards"]), 1)

                # 2. POST /api/interview-custom-intro save & read back
                req_save = Request(
                    f"http://127.0.0.1:{port}/api/interview-custom-intro",
                    data=json.dumps({"persona": "A", "duration": "2min", "text": "自定义2分钟口语稿"}, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(req_save, timeout=5) as rs:
                    saved = json.loads(rs.read().decode("utf-8"))
                self.assertTrue(saved["ok"])
                self.assertEqual(saved["interview_masters"]["by_persona"]["A"]["custom"]["2min"]["text"], "自定义2分钟口语稿")

                # 2b. POST /api/interview-custom-intro with field=outline save & preserve script
                req_outline = Request(
                    f"http://127.0.0.1:{port}/api/interview-custom-intro",
                    data=json.dumps(
                        {"persona": "A", "duration": "2min", "field": "outline", "text": "定位：自定义\n钩子1：提效10倍"},
                        ensure_ascii=False,
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(req_outline, timeout=5) as ro_out:
                    saved_out = json.loads(ro_out.read().decode("utf-8"))
                self.assertTrue(saved_out["ok"])
                c_entry = saved_out["interview_masters"]["by_persona"]["A"]["custom"]["2min"]
                self.assertEqual(c_entry["outline"], ["定位：自定义", "钩子1：提效10倍"])
                self.assertEqual(c_entry["text"], "自定义2分钟口语稿")

                # 3. Invalid persona returns 400
                req_bad = Request(
                    f"http://127.0.0.1:{port}/api/interview-custom-intro",
                    data=json.dumps({"persona": "Z", "duration": "2min", "text": "x"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(HTTPError) as ctx:
                    urlopen(req_bad, timeout=5)
                self.assertEqual(ctx.exception.code, 400)

                # 4. Output scan & /api/output-artifacts exposes interview_prep.md
                with urlopen(f"http://127.0.0.1:{port}/api/output-folders", timeout=5) as ro:
                    folders = json.loads(ro.read().decode("utf-8"))
                self.assertTrue(folders["by_job_id"]["abcdef1234567890"]["has_interview_prep"])

                with urlopen(f"http://127.0.0.1:{port}/api/output-artifacts?job_id=abcdef1234567890", timeout=5) as ra:
                    art = json.loads(ra.read().decode("utf-8"))
                self.assertIn("我是示例候选人", art["interview_prep"])
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

        # 5. Frontend markers & zero innerHTML guard
        web_dir = ROOT_PATH / "scripts" / "viewer" / "web"
        parts = [(web_dir / "index.html").read_text(encoding="utf-8")]
        for js_file in sorted((web_dir / "js").glob("*.js")):
            parts.append(js_file.read_text(encoding="utf-8"))
        html = "\n".join(parts)
        for marker in ('id="interviewIntroBtn"', 'id="interviewIntroModal"', 'id="modalTabInterview"', "/api/interview-masters"):
            self.assertIn(marker, html)
        self.assertNotIn("innerHTML", html)


class V332MatcherCalibrationTests(unittest.TestCase):
    def test_v332_synonyms_and_plg_and_soft_hw_exemptions(self):
        from viewer import matcher

        # 1. Synonyms: 统筹 7 人 -> 项目管理, 消融实验 -> Badcase分析, 业务数据 -> 数据分析, 电巢学堂 -> C端产品
        terms = set(matcher._extract_legal_terms("担任电巢学堂产品负责人，统筹 7 人团队，穿透业务数据并做消融实验。"))
        self.assertIn("项目管理", terms)
        self.assertIn("Badcase分析", terms)
        self.assertIn("数据分析", terms)
        self.assertIn("C端产品", terms)

        # 2. PLG product growth role exempt from ROLE_MISMATCH, pure architect still blocked
        plg_res = matcher.evaluate_adhoc_jd(
            {
                "title": "腾讯乐享AI知识库产品用户增长运营",
                "company": "示例互联网",
                "jd": "负责AI知识库SaaS用户增长，熟悉PLG模型，通过数据看板监控核心转化指标并拉新。",
            }
        )
        self.assertFalse(any("非目标职能" in hf for hf in plg_res["match"]["hard_fails"]))
        self.assertNotEqual(plg_res["match"]["best_template"], "NONE")

        arch_res = matcher.evaluate_adhoc_jd(
            {
                "title": "AI系统架构师",
                "company": "示例科技",
                "jd": "负责分布式系统架构设计与高并发治理。",
            }
        )
        self.assertTrue(any("非目标职能" in hf for hf in arch_res["match"]["hard_fails"]))

        # 3. Software/AI-app direction with "智能硬件" mention exempt; pure hardware PM still flagged
        soft_hw_res = matcher.evaluate_adhoc_jd(
            {
                "title": "NAS软件产品经理（智能硬件与AI应用方向）",
                "company": "示例存储",
                "jd": "负责NAS软件端AI相册与个人知识库应用体验设计，协同智能硬件团队落地。",
            }
        )
        self.assertFalse(any("端侧/智能硬件量产" in hf for hf in soft_hw_res["match"]["hard_fails"]))

        pure_hw_res = matcher.evaluate_adhoc_jd(
            {
                "title": "教育硬件产品经理(AI教学笔PDT-leader)",
                "company": "示例硬件",
                "jd": "负责智能硬件产品定义、供应链与量产交付。",
            }
        )
        self.assertTrue(any("端侧/智能硬件量产" in hf for hf in pure_hw_res["match"]["hard_fails"]))


if __name__ == "__main__":
    unittest.main()
