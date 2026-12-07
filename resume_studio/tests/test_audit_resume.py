import contextlib
import io
import json
import pathlib
import sys
import tempfile
import unittest

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import audit_resume as ar  # noqa: E402


SAMPLE_FACTS = """# Facts
- 沉淀 100 门课程，服务 32 家租户，2024 年交付 25 版本、2025 年 15 版本共 40 版本零延期，线上重大 Bug 为 0，单迭代 Bug < 2%。
- 上线 3 天吸引 1,000+ 登录用户。
"""

SAMPLE_GUARDRAILS = """# Guardrails
- 严禁 SQL、FineBI。
"""


def _write_base_files(root: pathlib.Path, *, resume_data: dict, ma_text: str = "", greeting: str | None = None):
    facts_p = root / "work_facts.md"
    guard_p = root / "guardrails.md"
    input_p = root / "tailored_experience.json"
    facts_p.write_text(SAMPLE_FACTS, encoding="utf-8")
    guard_p.write_text(SAMPLE_GUARDRAILS, encoding="utf-8")
    input_p.write_text(json.dumps(resume_data, ensure_ascii=False), encoding="utf-8")

    ma_p = None
    if ma_text:
        ma_p = root / "match_analysis.md"
        ma_p.write_text(ma_text, encoding="utf-8")

    greet_p = None
    if greeting is not None:
        greet_p = root / "boss_greeting.txt"
        greet_p.write_text(greeting, encoding="utf-8")

    return input_p, facts_p, guard_p, ma_p, greet_p


def _make_resume(bullets_0=None, summary_0="", extra_works=None):
    return {
        "job_id": "test1234",
        "target_role": "AI产品经理",
        "work_experiences": [
            {
                "company": "示例智能科技",
                "role": "产品负责人",
                "period": "2022.10 - 2026.11",
                "summary": summary_0,
                "bullets": bullets_0
                or [
                    "**大模型（LLM）AI产品从0到1（0-1）**：针对企业知识库检索痛点，落地Workflow与RAG应用并覆盖100门课程，支撑32家租户交付40版本零延期（Bug<2%）。",
                ],
            }
        ]
        + (extra_works or []),
        "project_experiences": [],
    }


class AuditResumeTests(unittest.TestCase):
    def test_numeric_full_token_blocks_substring_false_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            # Facts has '100', resume claims '10' -> must NOT pass via substring '10' in '100'
            bad_resume = _make_resume(
                bullets_0=[
                    "**AI应用从0到1（0-1）**：针对建课痛点落地Workflow与RAG，实现效率提升10倍并服务32家租户。"
                ]
            )
            inp, facts, guard, _, _ = _write_base_files(root, resume_data=bad_resume)
            rep_bad = ar.run_audit(
                input_path=inp, facts_path=facts, guardrails_path=guard, strict_drilldown_only=True
            )
            self.assertFalse(rep_bad["passed"])
            self.assertEqual(rep_bad["exit_code"], 2)
            self.assertEqual(rep_bad["hard_fails"][0]["token"], "10")

            # Resume uses verified '100' and '0-1' -> must pass
            good_resume = _make_resume()
            inp2, facts2, guard2, _, _ = _write_base_files(root, resume_data=good_resume)
            rep_good = ar.run_audit(
                input_path=inp2, facts_path=facts2, guardrails_path=guard2, strict_drilldown_only=True
            )
            self.assertTrue(rep_good["passed"])
            self.assertEqual(rep_good["exit_code"], 0)

    def test_numeric_thousands_separator_and_drilldown_loading(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            deep_dir = root / "deep_cases"
            deep_dir.mkdir()
            case_file = deep_dir / "matrix.md"
            case_file.write_text(
                "V4.4 实现列表批量操作提效 10 倍。\n未验证数据 99% [needs_proof]\n",
                encoding="utf-8",
            )

            ma_text = "## 3. 选材\n- 回源 `deep_cases/matrix.md`\n"
            res = _make_resume(
                bullets_0=[
                    "**AI矩阵**：实现批量提效10倍，上线3天吸引1,000+登录用户。"
                ]
            )
            inp, facts, guard, ma_p, _ = _write_base_files(root, resume_data=res, ma_text=ma_text)
            rep = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                match_analysis_path=ma_p,
                strict_drilldown_only=True,
            )
            self.assertTrue(rep["passed"])

            # Verify line containing needs_proof in deep_cases is excluded from reference pool
            res_fake = _make_resume(bullets_0=["**AI矩阵**：实现准确率99%。"])
            inp2, _, _, _, _ = _write_base_files(root, resume_data=res_fake, ma_text=ma_text)
            rep2 = ar.run_audit(
                input_path=inp2,
                facts_path=facts,
                guardrails_path=guard,
                match_analysis_path=ma_p,
                strict_drilldown_only=True,
            )
            self.assertFalse(rep2["passed"])
            self.assertEqual(rep2["hard_fails"][0]["token"], "99")

    def test_keyword_word_boundary_prevents_false_hit(self):
        self.assertFalse(ar.keyword_in_text("AI", "Send email with full detail."))
        self.assertFalse(ar.keyword_in_text("Go", "Built on Google Cloud."))
        self.assertTrue(ar.keyword_in_text("AI", "落地 AI 助手与 RAG 检索。"))
        self.assertTrue(ar.keyword_in_text("大模型（LLM）", "负责大模型场景规划。"))
        self.assertTrue(ar.keyword_in_text("大模型（LLM）", "Built LLM workflow."))

    def test_forbidden_leak_and_low_hit_rate_hard_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            ma_text = """
### 三桶关键词双轨映射规划表
| 关键词桶 | ✅ Safe-to-Echo | ⛔ Forbidden |
| :--- | :--- | :--- |
| `domain` | `B端`、`知识库` | `芯片量产` |
| `tech` | `RAG`、`Workflow`、`Prompt` | `SQL`、`FineBI`、`DAU/MAU/NPS未实证数值` |
| `bonus` | `0-1` | `底层训练框架` |
"""
            bad_res = _make_resume(
                bullets_0=["**B端产品**：使用SQL搭建看板并追踪DAU。"]
            )
            inp, facts, guard, ma_p, _ = _write_base_files(root, resume_data=bad_res, ma_text=ma_text)
            rep = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                match_analysis_path=ma_p,
                strict_drilldown_only=True,
            )
            self.assertFalse(rep["passed"])
            codes = {hf["code"] for hf in rep["hard_fails"]}
            self.assertIn("FORBIDDEN_LEAK", codes)
            self.assertIn("LOW_KEYWORD_HIT_RATE", codes)
            leaked_kws = {hf["keyword"] for hf in rep["hard_fails"] if hf["code"] == "FORBIDDEN_LEAK"}
            self.assertIn("SQL", leaked_kws)
            self.assertIn("DAU", leaked_kws)

    def test_high_keyword_density_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res = _make_resume(
                bullets_0=[
                    "**B端AI知识库**：主导大模型、RAG、Workflow、Prompt与0-1应用落地，覆盖100门课程。"
                ]
            )
            inp, facts, guard, _, _ = _write_base_files(root, resume_data=res)
            rep = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                safe_keywords=["B端", "知识库", "RAG", "Workflow", "Prompt", "0-1"],
                forbidden_keywords=[],
                strict_drilldown_only=True,
            )
            self.assertTrue(rep["passed"])
            warn_codes = {w["code"] for w in rep["warnings"]}
            self.assertIn("HIGH_KEYWORD_DENSITY", warn_codes)

    def test_buzzword_and_dirty_format_hard_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            bad_res = _make_resume(
                bullets_0=[
                    "**AI探索：落地功能，助力企业数字化升级。",
                    "**数据看板**：提升[X%]效率\u200b，TODO待补。",
                ]
            )
            inp, facts, guard, _, _ = _write_base_files(root, resume_data=bad_res)
            rep = ar.run_audit(
                input_path=inp, facts_path=facts, guardrails_path=guard, strict_drilldown_only=True
            )
            self.assertFalse(rep["passed"])
            codes = {hf["code"] for hf in rep["hard_fails"]}
            self.assertIn("FORBIDDEN_BUZZWORD", codes)
            self.assertIn("DIRTY_FORMAT_OR_CHAR", codes)

    def test_weak_opening_verb_warning_on_l1(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res = _make_resume(
                bullets_0=["**AI矩阵**：协助研发完成100门课程体系上线，服务32家租户。"]
            )
            inp, facts, guard, _, _ = _write_base_files(root, resume_data=res)
            rep = ar.run_audit(
                input_path=inp, facts_path=facts, guardrails_path=guard, strict_drilldown_only=True
            )
            self.assertTrue(rep["passed"])
            self.assertIn("WEAK_OPENING_VERB", {w["code"] for w in rep["warnings"]})

    def test_length_budget_warnings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res = _make_resume(
                bullets_0=["**短条**：仅20字。"],
                extra_works=[
                    {
                        "company": "示例SaaS科技",
                        "role": "PM",
                        "period": "2020 - 2022",
                        "summary": "",
                        "bullets": ["**效率**：交付上线。"],
                    },
                    {
                        "company": "早期公司",
                        "role": "PM",
                        "period": "2018 - 2020",
                        "summary": "写了不该写的summary",
                        "bullets": ["**条1**：做了100门课程支持。", "**条2**：多余第二条。"],
                    },
                ],
            )
            inp, facts, guard, _, _ = _write_base_files(root, resume_data=res)
            rep = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                max_total_chars=50,
                strict_drilldown_only=True,
            )
            warn_codes = {w["code"] for w in rep["warnings"]}
            self.assertIn("CORE_BULLET_COUNT", warn_codes)
            self.assertIn("L1_LENGTH_OUT_OF_WINDOW", warn_codes)
            self.assertIn("EARLY_SUMMARY_PRESENT", warn_codes)
            self.assertIn("EARLY_BULLET_COUNT", warn_codes)
            self.assertIn("OVER_CHAR_BUDGET", warn_codes)

    def test_greeting_first_18_chars_and_anti_patterns_and_avoid_line_exemption(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res = _make_resume()
            bad_greeting = """【风格 A：直招版】
您好！看到贵司AI平台产品经理岗看重B端AI矩阵，我有9年产品经验，主导100门课程与32家租户落地，期待您的回复。
【风格 B：破冰版】
9年B端AI产品｜主导RAG与Workflow从0到1，服务32家租户并交付40版本零延期。可将这套AI赋能经验直接复用在贵司平台推广与标杆打造上，期望月薪35K。
【BOSS 在线微简历 / 技能标签同步建议】
- 推荐核心词：`大模型`、`RAG`、`SQL`
- 注意避开未实操词：`FineBI`
"""
            inp, facts, guard, _, gp = _write_base_files(root, resume_data=res, greeting=bad_greeting)
            rep = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                forbidden_keywords=["SQL", "FineBI"],
                greeting_path=gp,
                strict_drilldown_only=True,
            )
            self.assertFalse(rep["passed"])
            codes = {hf["code"] for hf in rep["hard_fails"]}
            self.assertIn("GREETING_WEAK_OPENING_18", codes)
            self.assertIn("GREETING_ANTI_PATTERN", codes)
            self.assertIn("GREETING_FORBIDDEN_LEAK", codes)
            leaked_tag_kws = [hf["keyword"] for hf in rep["hard_fails"] if hf["code"] == "GREETING_FORBIDDEN_LEAK"]
            self.assertEqual(leaked_tag_kws, ["SQL"])

            good_greeting = """【风格 A：业务成果直给版】
9年B端AI产品｜主导12+大模型应用0-1，服务OPPO等32家电子制造生态租户，搭9大看板与四步Onboarding并带7人团队两年40版本零延期。可将这套B端AI落地与跨部门赋能经验复用在贵司内部平台推广上，随时沟通。
【风格 B：专业简练破冰版】
4年AI矩阵0-1实战｜主导RAG问答与Workflow调优，服务32家企业租户并落地7天旗舰版试用漏斗。可将企业级AI知识库落地与培训赋能经验用于贵司内部AI标杆业务单元建设，方便进一步交流吗？
【BOSS 在线微简历 / 技能标签同步建议】
- 推荐核心词：`大模型`、`RAG`、`Workflow`
- 注意避开未实操词：`SQL`、`FineBI`
"""
            gp.write_text(good_greeting, encoding="utf-8")
            rep_ok = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                forbidden_keywords=["SQL", "FineBI"],
                greeting_path=gp,
                strict_drilldown_only=True,
            )
            self.assertTrue(rep_ok["passed"])
            self.assertTrue(rep_ok["metrics"]["greeting_passed"])

    def test_greeting_headhunter_mode_requires_hard_metrics_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res = _make_resume()
            non_hh_greeting = """【风格 A：业务成果直给版】
9年B端AI产品｜主导12+大模型应用0-1，服务32家租户并统筹7人团队两年40版本零延期，可将经验复用至贵司内部平台推广与标杆建设。
【风格 B：专业简练破冰版】
4年AI矩阵0-1｜落地RAG问答与Workflow，服务32家租户并推进7天试用转化，能快速协助贵司推进AI工具在业务部门的落地赋能。
"""
            inp, facts, guard, _, gp = _write_base_files(root, resume_data=res, greeting=non_hh_greeting)
            rep_fail = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                greeting_path=gp,
                is_headhunter=True,
                strict_drilldown_only=True,
            )
            self.assertFalse(rep_fail["passed"])
            self.assertIn("HEADHUNTER_FORMAT_MISSING", {hf["code"] for hf in rep_fail["hard_fails"]})

            hh_greeting = """【风格 A：猎头硬指标版】
硬指标清单：9年产品(4年AI+B端)｜本科｜12+大模型RAG/Workflow应用、32家企业租户、7人团队40版本零延期。匹配贵司AI平台岗，可快速推进内部赋能与运营，随时发简历详聊。
【风格 B：专业简练破冰版】
4年AI矩阵0-1｜落地RAG问答与Workflow，服务32家租户并推进7天试用转化，能快速协助贵司推进AI工具在业务部门的落地赋能。
"""
            gp.write_text(hh_greeting, encoding="utf-8")
            rep_pass = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                greeting_path=gp,
                is_headhunter=True,
                strict_drilldown_only=True,
            )
            self.assertTrue(rep_pass["passed"])

    def test_cli_json_result_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res = _make_resume()
            inp, facts, guard, _, _ = _write_base_files(root, resume_data=res)

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc0 = ar.main(
                    [
                        "--input",
                        str(inp),
                        "--facts",
                        str(facts),
                        "--guardrails",
                        str(guard),
                        "--strict-drilldown-only",
                        "--json-result",
                    ]
                )
            self.assertEqual(rc0, 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["passed"])

            res_bad = _make_resume(bullets_0=["**AI矩阵**：提效987%。"])
            inp.write_text(json.dumps(res_bad, ensure_ascii=False), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                rc2 = ar.main(
                    [
                        "--input",
                        str(inp),
                        "--facts",
                        str(facts),
                        "--guardrails",
                        str(guard),
                        "--strict-drilldown-only",
                        "--json-result",
                    ]
                )
            self.assertEqual(rc2, 2)

            with contextlib.redirect_stderr(io.StringIO()):
                rc1 = ar.main(["--input", str(root / "not_exists.json")])
            self.assertEqual(rc1, 1)


if __name__ == "__main__":
    unittest.main()
