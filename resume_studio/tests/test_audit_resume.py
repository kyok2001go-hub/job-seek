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
                        "summary": "这是一段故意写得超过七十五个字的早期工作经历概述用于测试单段一句话概述超长告警门禁是否准确触发并且覆盖全部工作经历条目不会漏判任何一段经历内容确保门禁有效生效。",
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
            self.assertIn("WORK_SUMMARY_LENGTH", warn_codes)
            self.assertIn("EARLY_BULLET_COUNT", warn_codes)
            self.assertIn("OVER_CHAR_BUDGET", warn_codes)

    def test_greeting_first_18_chars_and_anti_patterns_and_avoid_line_exemption(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res = _make_resume(
                bullets_0=[
                    "**AI 建课与防幻觉出题工作流**：针对建课耗时痛点，设计参考课件限定范围的大模型生成工作流，服务 32 家租户。"
                ]
            )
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
9年B端AI产品｜主导12+大模型应用0-1，服务32家电子制造生态租户，搭9大看板与四步Onboarding并带7人团队两年40版本零延期。可将这套B端AI落地与跨部门赋能经验复用在贵司内部平台推广上，随时沟通。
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
            res = _make_resume(
                bullets_0=[
                    "**AI 建课与防幻觉出题工作流**：针对建课耗时痛点，设计参考课件限定范围的大模型生成工作流，服务 32 家租户。"
                ]
            )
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
            res = _make_resume(
                bullets_0=[
                    "**AI 建课与防幻觉出题工作流**：针对建课耗时痛点，设计参考课件限定范围的大模型生成工作流，服务 32 家租户。"
                ]
            )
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

    def test_redacted_client_names_trigger_hard_fail_in_resume_and_greeting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            guard_text = """# Redlines
## 三、脱敏与实名展示规则
- **简历禁写客户/合作方名称（脱敏名单）**：`某客户A`、`AlphaCorp`
"""
            res_leak = _make_resume(bullets_0=["**AI应用矩阵**：落地RAG问答，服务某客户A等32家企业租户。"])
            bad_greeting = """【风格 A：业务成果直给版】
9年B端AI产品｜主导12+大模型应用0-1，服务AlphaCorp等32家企业租户并带7人团队两年40版本零延期，可快速复制至贵司平台推进落地。
"""
            inp, facts, guard, _, gp = _write_base_files(
                root,
                resume_data=res_leak,
                greeting=bad_greeting,
            )
            guard.write_text(guard_text, encoding="utf-8")
            parsed = ar.parse_redacted_names_from_guardrails(guard_text)
            self.assertEqual(parsed, ["某客户A", "AlphaCorp"])

            rep_fail = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                greeting_path=gp,
                strict_drilldown_only=True,
            )
            self.assertFalse(rep_fail["passed"])
            self.assertEqual(rep_fail["exit_code"], 2)
            self.assertEqual(rep_fail["metrics"]["redacted_name_leak_count"], 2)
            leak_kws = {hf["keyword"] for hf in rep_fail["hard_fails"] if hf["code"] == "REDACTED_NAME_LEAK"}
            self.assertEqual(leak_kws, {"某客户A", "AlphaCorp"})

            res_clean = _make_resume(bullets_0=["**AI应用矩阵**：落地RAG问答，服务头部制造企业等32家企业租户。"])
            clean_greeting = """【风格 A：业务成果直给版】
9年B端AI产品｜主导12+大模型应用0-1，服务头部制造企业等32家企业租户并带7人团队两年40版本零延期，可快速复制至贵司平台推进落地。
"""
            inp.write_text(json.dumps(res_clean, ensure_ascii=False), encoding="utf-8")
            gp.write_text(clean_greeting, encoding="utf-8")
            rep_ok = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                greeting_path=gp,
                strict_drilldown_only=True,
            )
            self.assertTrue(rep_ok["passed"])
            self.assertEqual(rep_ok["exit_code"], 0)
            self.assertEqual(rep_ok["metrics"]["redacted_name_leak_count"], 0)

    def test_v28_core_anchor_100_percent_without_natural_echo_80_quota(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            ma_text = """
### 三桶关键词双轨映射规划表（V2.8）
| 关键词桶 | ✅ Core Anchor（必命中） | 💬 Natural Echo（自然附着） | ⛔ Forbidden（严禁写入） |
| :--- | :--- | :--- | :--- |
| `domain` | `企业知识库` | `数字化培训`、`产教融合` | `芯片量产` |
| `tech` | `Workflow`、`RAG` | `Prompt`、`多模态`、`敏捷迭代` | `SQL` |
| `bonus` | `0-1` | `跨团队协同` | `底层训练框架` |
"""
            res_ok = _make_resume(
                bullets_0=[
                    "**企业知识库 AI 应用从0到1（0-1）**：围绕技术文档检索需求，搭建 Workflow 与 RAG 问答助手，交付 100 门课程并服务 32 家租户。"
                ]
            )
            inp, facts, guard, ma_p, _ = _write_base_files(root, resume_data=res_ok, ma_text=ma_text)
            rep_ok = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                match_analysis_path=ma_p,
                strict_drilldown_only=True,
            )
            self.assertTrue(rep_ok["passed"])
            self.assertEqual(rep_ok["metrics"]["core_anchor_hits"], 4)
            self.assertEqual(rep_ok["metrics"]["core_anchor_total"], 4)
            self.assertLess(rep_ok["metrics"]["safe_keyword_hit_rate"], 0.80)

            res_miss = _make_resume(
                bullets_0=[
                    "**企业知识库应用从0到1（0-1）**：搭建 Workflow 流程并上线 100 门课程，服务 32 家租户。"
                ]
            )
            inp.write_text(json.dumps(res_miss, ensure_ascii=False), encoding="utf-8")
            rep_fail = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                match_analysis_path=ma_p,
                strict_drilldown_only=True,
            )
            self.assertFalse(rep_fail["passed"])
            self.assertIn("CORE_ANCHOR_MISSED", {hf["code"] for hf in rep_fail["hard_fails"]})
            self.assertEqual(rep_fail["metrics"]["missed_core_anchors"], ["RAG"])

    def test_v28_abstract_prefix_detected_warning_without_false_positive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res = _make_resume(
                bullets_0=[
                    "**跨线抽象与降级策略**：针对课程体系调整，完成 100 门课程权限重构。",
                    "**需求优先级与从0到1（0-1）**：梳理 32 家租户工单并完成系统重构。",
                    "**大模型（LLM）AI产品从0到1（0-1）**：针对企业知识库检索痛点，上线文档问答并服务 32 家租户。",
                    "**内容平台四层解耦与独立有效期**：针对多处引用权益紊乱，落地解耦模型与 100 门课程体系。",
                ]
            )
            inp, facts, guard, _, _ = _write_base_files(root, resume_data=res)
            rep = ar.run_audit(
                input_path=inp, facts_path=facts, guardrails_path=guard, strict_drilldown_only=True
            )
            abs_warns = [w for w in rep["warnings"] if w["code"] == "ABSTRACT_PREFIX_DETECTED"]
            self.assertEqual(rep["metrics"]["abstract_prefix_count"], 2)
            self.assertEqual(
                {w["location"] for w in abs_warns},
                {"work_experiences[0].bullets[0]", "work_experiences[0].bullets[1]"},
            )

    def test_v28_multi_topic_packing_warning_without_false_positive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res = _make_resume(
                bullets_0=[
                    "**课程后台升级**：协同多部门交付一分钟建 100 课、每周小迭代 40 期与音频升级（服务 32 家租户）。",
                    "**芯片资料 AI 问答从0到1（0-1）**：针对工程手册参数检索耗时痛点，搭建文档对话与即测闭环，累计服务 32 家租户、100 门课程，实现 40 版本零延期。",
                ]
            )
            inp, facts, guard, _, _ = _write_base_files(root, resume_data=res)
            rep = ar.run_audit(
                input_path=inp, facts_path=facts, guardrails_path=guard, strict_drilldown_only=True
            )
            pack_warns = [w for w in rep["warnings"] if w["code"] == "MULTI_TOPIC_PACKING"]
            self.assertEqual(rep["metrics"]["multi_topic_packing_count"], 1)
            self.assertEqual(pack_warns[0]["location"], "work_experiences[0].bullets[0]")

    def test_v28_l2_length_budget_relaxed_to_105(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            b_95 = "**示例交付**：" + "一" * 90  # stripped len = 5 + 90 = 95 chars
            b_112 = "**示例超长**：" + "二" * 107  # stripped len = 5 + 107 = 112 chars
            self.assertEqual(len(ar._strip_bold_markers(b_95)), 95)
            self.assertEqual(len(ar._strip_bold_markers(b_112)), 112)
            res = _make_resume(
                bullets_0=[
                    "**示例L1首条**：针对文档检索痛点，构建知识库闭环并覆盖 100 门课程，服务 32 家租户完成 40 版本零延期。",
                    "**示例L1二条**：针对培训开班耗时痛点，构建自动派课闭环并覆盖 100 门课程，服务 32 家租户完成 40 版本零延期。",
                    "**示例L1三条**：针对权限混乱痛点，构建四层解耦方案并覆盖 100 门课程，服务 32 家租户完成 40 版本零延期。",
                    b_95,
                    b_112,
                ]
            )
            inp, facts, guard, _, _ = _write_base_files(root, resume_data=res)
            rep = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                max_l2_chars=105,
                strict_drilldown_only=True,
            )
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            focus_text = """# Focus
## 一、P0 核心
### `[P0-1]` 从 0 到 1 打造企业 AI 知识库与出题套件
- **来源归属**：示例智能科技 | 2022 - 2026
- **可复用锚点词**：`企业知识库`、`AI 出题`
### `[P0-2]` 从 0 到 1 搭建离线模型评测闭环（Replay）
- **来源归属**：示例开源项目 | 2026
- **可复用锚点词**：`离线 Replay`、`防泄露切分`
## 二、P1 补强
### `[P1-1]` 团队流程治理实现 40 版本零延期
- **来源归属**：示例智能科技 | 2022 - 2026
"""
            focus_p = root / "focus_highlights.md"
            focus_p.write_text(focus_text, encoding="utf-8")

            parsed = ar.parse_focus_highlights(focus_text)
            self.assertEqual(len(parsed["P0"]), 2)
            self.assertEqual(parsed["P0"][0]["id"], "P0-1")
            self.assertIn("企业知识库", parsed["P0"][0]["anchors"])
            self.assertEqual(len(parsed["P1"]), 1)

            # Hit only 1 P0 (<2) -> warning by default, hard_fail with strict_focus=True
            res_one = _make_resume(
                bullets_0=["**企业知识库落地**：完成 100 门课程上线并带教团队实现 40 版本零延期。"]
            )
            inp, facts, guard, _, _ = _write_base_files(root, resume_data=res_one)
            rep_warn = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                focus_highlights_path=focus_p,
                strict_drilldown_only=True,
            )
            self.assertTrue(rep_warn["passed"])
            self.assertIn("P0_HIGHLIGHT_MISSED", {w["code"] for w in rep_warn["warnings"]})
            self.assertEqual(len(rep_warn["metrics"]["focus_coverage"]["p1_hits"]), 1)

            rep_strict = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                focus_highlights_path=focus_p,
                strict_focus=True,
                strict_drilldown_only=True,
            )
            self.assertFalse(rep_strict["passed"])
            self.assertIn("P0_HIGHLIGHT_MISSED", {hf["code"] for hf in rep_strict["hard_fails"]})

            # Exempted when highlight_override_reason is declared
            res_override = _make_resume(
                bullets_0=["**企业知识库落地**：完成 100 门课程上线并服务 32 家租户。"]
            )
            res_override["highlight_override_reason"] = "目标岗位纯聚焦B端SaaS，主动略过离线Replay项目。"
            inp.write_text(json.dumps(res_override, ensure_ascii=False), encoding="utf-8")
            rep_override = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                focus_highlights_path=focus_p,
                strict_focus=True,
                strict_drilldown_only=True,
            )
            self.assertTrue(rep_override["passed"])
            self.assertNotIn("P0_HIGHLIGHT_MISSED", {w["code"] for w in rep_override["warnings"]})

            # Hit both P0 items -> clean pass & p0_hits == 2
            res_two = _make_resume(
                bullets_0=[
                    "**企业知识库落地**：搭建 RAG 与 AI 出题闭环覆盖 100 门课程。",
                    "**离线 Replay 与防泄露切分**：构建 32 家租户实验样本校验闭环。",
                ]
            )
            inp.write_text(json.dumps(res_two, ensure_ascii=False), encoding="utf-8")
            rep_two = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                focus_highlights_path=focus_p,
                strict_focus=True,
                strict_drilldown_only=True,
            )
            self.assertTrue(rep_two["passed"])
            self.assertEqual(len(rep_two["metrics"]["focus_coverage"]["p0_hits"]), 2)

    def test_parse_redacted_names_ignores_trailing_file_notes(self):
        guard_text = (
            "- **简历禁写客户/合作方名称（脱敏名单）**：`客户甲`、`PartnerX`"
            "（上述名单仅留存于本地 `work_facts.md` / `deep_cases/` 供面试口述备查，`audit_resume.py` 将在导出前对其进行硬拦截）。\n"
        )
        self.assertEqual(ar.parse_redacted_names_from_guardrails(guard_text), ["客户甲", "PartnerX"])

    def test_v291_focus_highlights_company_grouped_and_priority_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            focus_text = """# 划重点
## A、示例智能科技有限公司 | AI 产品经理 | `2022.10 – 2026.11`

### `[A-1]` 从 0 到 1 打造企业 AI 知识库与出题套件
- **来源归属**：示例智能科技有限公司 | AI 产品经理 | `2022.10 – 2026.11`
- **适用方向**： AI应用、RAG知识库、工作流
- **可复用锚点词**：`企业知识库 `、`AI 出题`、【待完善】
- **标准底稿（输出基准）**：【讲清“S/T解决什么具体问题 → A怎么做的决策 → R真实结果】
\t- 针对企业培训出题慢与资料检索难，搭建 AI 建课、AI 出题与文档对话等 12+ 项应用并服务 32 家租户。
- **对应内容概述：**
\t- **AI 出题**：上传文档一键提取考点生成题目。
\t- **AI 文档对话**：针对技术规范实时检索问答。
- **微调说明（可选）**：可补充 Workflow 英文缩写。

### `[A-2]` 面向产业的人才培训平台从 0 到 1 搭建
- **来源归属**：示例智能科技有限公司 | AI 产品经理 | `2022.10 – 2026.11`
- **适用方向**： ToB SaaS
- **可复用锚点词**：`四端 SaaS`、`测训一体`
- **标准底稿（输出基准）**：【待完善】
- **对应内容概述：**：完成四端能力建设，累计上线 100 门课程，实现 40 版本零延期。
- **微调说明（可选）**：--

### `[A-5]`技能勋章测评活动
- **来源归属**：示例智能科技有限公司 | AI 产品经理 | `2022.10 – 2026.11`
- **适用方向**：增长运营
- **可复用锚点词**：`勋章测评`
- **标准底稿（输出基准）**：上线 3 天吸引超千人参与挑战。
- **微调说明（可选）**：--

---

## 最终全局优先级

| 全局优先级 | 工作经历项 |
| :--- | :--- |
| P0-1 | `[A-1]` 从 0 到 1 打造企业 AI 知识库与出题套件 |
| P0-2 | `[A-2]` 面向产业的人才培训平台从 0 到 1 搭建 |
| P1-1 | `[A-5]`技能勋章测评活动 |
"""
            focus_p = root / "focus_highlights.md"
            focus_p.write_text(focus_text, encoding="utf-8")

            parsed = ar.parse_focus_highlights(focus_text)
            self.assertEqual([c["id"] for c in parsed["P0"]], ["A-1", "A-2"])
            self.assertEqual(parsed["P0"][0]["priority_rank"], "P0-1")
            self.assertEqual(parsed["P0"][0]["target_directions"], ["AI应用", "RAG知识库", "工作流"])
            self.assertIn("企业知识库", parsed["P0"][0]["anchors"])
            self.assertNotIn("【待完善】", parsed["P0"][0]["anchors"])
            self.assertTrue(parsed["P0"][0]["canonical_draft"].startswith("针对企业培训出题慢"))
            self.assertIn("AI 出题", parsed["P0"][0]["overview"])
            self.assertEqual(parsed["P0"][0]["tuning_notes"], "可补充 Workflow 英文缩写。")
            self.assertEqual(parsed["P0"][1]["canonical_draft"], "")
            self.assertIn("40 版本零延期", parsed["P0"][1]["overview"])
            self.assertEqual(parsed["P0"][1]["tuning_notes"], "")
            self.assertEqual([c["id"] for c in parsed["P1"]], ["A-5"])
            self.assertEqual(parsed["UNRANKED"], [])

            # Also verify UNRANKED bucket when card is absent from table
            parsed_unranked = ar.parse_focus_highlights(
                focus_text.replace("| P1-1 | `[A-5]`技能勋章测评活动 |", "| P1-1 | `[A-9]` 其他 |", 1)
            )
            self.assertEqual([c["id"] for c in parsed_unranked["UNRANKED"]], ["A-5"])

            res_two = _make_resume(
                bullets_0=[
                    "**企业 AI 知识库与出题套件**：针对企业培训出题慢，搭建 AI 出题与文档对话等 100 门课程体系。",
                    "**四端 SaaS 与测训一体平台**：完成四端体系搭建，服务 32 家租户并实现 40 版本零延期。",
                ]
            )
            inp, facts, guard, _, _ = _write_base_files(root, resume_data=res_two)
            rep = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                focus_highlights_path=focus_p,
                strict_focus=True,
                strict_drilldown_only=True,
            )
            self.assertTrue(rep["passed"])
            p0_hits = rep["metrics"]["focus_coverage"]["p0_hits"]
            self.assertEqual(len(p0_hits), 2)
            self.assertEqual(p0_hits[0]["priority_rank"], "P0-1")

    def test_v291_relaxed_length_window_and_core_bullet_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            b50 = "**单事简练**：" + "一" * 45  # stripped len = 50
            b_ok_list = [b50] * 7
            res_ok = _make_resume(bullets_0=b_ok_list)
            inp, facts, guard, _, _ = _write_base_files(root, resume_data=res_ok)
            rep_ok = ar.run_audit(
                input_path=inp, facts_path=facts, guardrails_path=guard, strict_drilldown_only=True
            )
            warn_codes_ok = {w["code"] for w in rep_ok["warnings"]}
            self.assertNotIn("L1_LENGTH_OUT_OF_WINDOW", warn_codes_ok)
            self.assertNotIn("CORE_BULLET_COUNT", warn_codes_ok)

            b30 = "**过短**：" + "二" * 27  # stripped len = 30 (<45)
            res_bad = _make_resume(bullets_0=[b30] + [b50] * 8)  # 9 bullets (>8)
            inp.write_text(json.dumps(res_bad, ensure_ascii=False), encoding="utf-8")
            rep_bad = ar.run_audit(
                input_path=inp, facts_path=facts, guardrails_path=guard, strict_drilldown_only=True
            )
            warn_codes_bad = {w["code"] for w in rep_bad["warnings"]}
            self.assertIn("L1_LENGTH_OUT_OF_WINDOW", warn_codes_bad)
            self.assertIn("CORE_BULLET_COUNT", warn_codes_bad)

    def test_v291_dual_topic_packing_and_obscure_jargon_warnings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res = _make_resume(
                bullets_0=[
                    "**内容平台解耦**：主导四层架构解耦完成 100 门课程梳理；独立交付有效期服务 32 家租户。",
                    "**需求优先级管理与多端协同**：完成需求池排序与跨部门评审；推进版本上线并实现 40 版本零延期。",
                    "**芯片资料问答与笔记**：针对文档检索慢痛点，落地参考源强约束与贯穿Markdown笔记闭环及内容隔离复制架构，消除多营期串扰（服务 32 家租户）。",
                    "**离线 Replay 与防泄露切分**：构建事件级双表与离线评测闭环，累计完成 40 版本零延期验证。",
                ]
            )
            inp, facts, guard, _, _ = _write_base_files(root, resume_data=res)
            rep = ar.run_audit(
                input_path=inp, facts_path=facts, guardrails_path=guard, strict_drilldown_only=True
            )
            self.assertTrue(rep["passed"])
            dual_locs = {w["location"] for w in rep["warnings"] if w["code"] == "DUAL_TOPIC_PACKING"}
            self.assertEqual(
                dual_locs,
                {"work_experiences[0].bullets[0]", "work_experiences[0].bullets[1]"},
            )
            jargon_tokens = {w["token"] for w in rep["warnings"] if w["code"] == "OBSCURE_JARGON_WARNING"}
            self.assertEqual(
                jargon_tokens,
                {"参考源强约束", "贯穿…闭环", "内容隔离复制架构", "多营期串扰"},
            )
            self.assertEqual(rep["metrics"]["dual_topic_packing_count"], 2)
            self.assertEqual(rep["metrics"]["obscure_jargon_count"], 4)

    def test_v291_focus_parser_tolerates_ok_tag_and_unindented_draft_bullet(self):
        focus_text = """# 划重点
## A、示例公司 | AI 产品经理 | `2022.10 – 2026.11`

### `[A-3]` 研发交付治理
- **来源归属**：示例公司 | AI 产品经理 | `2022.10 – 2026.11`
- **适用方向**：项目管理
- **可复用锚点词**：`敏捷交付`
- **标准底稿（输出基准）【OK】**：
- **7 人团队研发交付治理**：推行 1 小时任务拆解，实现 95% 无延期且线上 bug 率 < 2%。
- **对应内容概述**：
  - 详细治理背景。

## 最终全局优先级

| 全局优先级 | 工作经历项 |
| :--- | :--- |
| P0-1 | `[A-3]` 研发交付治理 |
"""
        parsed = ar.parse_focus_highlights(focus_text)
        self.assertEqual(len(parsed["P0"]), 1)
        self.assertEqual(
            parsed["P0"][0]["canonical_draft"],
            "**7 人团队研发交付治理**：推行 1 小时任务拆解，实现 95% 无延期且线上 bug 率 < 2%。",
        )
        self.assertEqual(parsed["P0"][0]["overview"], "详细治理背景。")

    def test_v292_draft_friendly_length_windows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            l1_144 = "**示例超百四**：" + "一" * 138  # 6 + 138 = 144 chars (<= 150)
            l1_156 = "**示例超百五**：" + "二" * 150  # 6 + 150 = 156 chars (> 150)
            l1_70 = "**示例正常长**：" + "三" * 64    # 6 + 64 = 70 chars
            l2_123 = "**示例百廿三**：" + "四" * 117  # 6 + 117 = 123 chars (<= 130)
            l2_136 = "**示例百卅六**：" + "五" * 130  # 6 + 130 = 136 chars (> 130)
            p_145 = "**项目百四五**：" + "六" * 139   # 6 + 139 = 145 chars (<= 150)
            p_155 = "**项目百五五**：" + "七" * 149   # 6 + 149 = 155 chars (> 150)

            self.assertEqual(len(ar._strip_bold_markers(l1_144)), 144)
            self.assertEqual(len(ar._strip_bold_markers(l1_156)), 156)
            self.assertEqual(len(ar._strip_bold_markers(l2_123)), 123)
            self.assertEqual(len(ar._strip_bold_markers(l2_136)), 136)
            self.assertEqual(len(ar._strip_bold_markers(p_145)), 145)
            self.assertEqual(len(ar._strip_bold_markers(p_155)), 155)

            res = _make_resume(bullets_0=[l1_144, l1_156, l1_70, l2_123, l2_136])
            res["project_experiences"] = [
                {
                    "name": "示例开源项目",
                    "role": "产品经理",
                    "period": "2026.08 - 2026.11",
                    "summary": "",
                    "bullets": [p_145, p_155],
                }
            ]
            inp, facts, guard, _, _ = _write_base_files(root, resume_data=res)
            rep = ar.run_audit(
                input_path=inp, facts_path=facts, guardrails_path=guard, strict_drilldown_only=True
            )
            self.assertTrue(rep["passed"])
            l1_warns = [w["location"] for w in rep["warnings"] if w["code"] == "L1_LENGTH_OUT_OF_WINDOW"]
            l2_warns = [w["location"] for w in rep["warnings"] if w["code"] == "L2_LENGTH_OVER_BUDGET"]
            proj_warns = [w["location"] for w in rep["warnings"] if w["code"] == "PROJECT_LENGTH_OVER_BUDGET"]
            self.assertEqual(l1_warns, ["work_experiences[0].bullets[1]"])
            self.assertEqual(l2_warns, ["work_experiences[0].bullets[4]"])
            self.assertEqual(proj_warns, ["project_experiences[0].bullets[1]"])

    def test_required_employers_timeline_hard_fail_and_pass(self):
        guard_with_5 = """# Guardrails
- **必留完整履历雇主（时间线硬红线）**：`深圳市电巢科技有限公司`、`小鹅通网络技术有限责任公司`、`蜜蜂TV（深圳）科技有限责任公司`、`天宇网络技术股份有限公司`、`创科集团 TTi Group`（必须保留全部 5 家雇主，最近两份工作各自不少于 4 条、其余每家至少 1 条非空工作经历）。
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            guard_p = root / "guardrails.md"
            facts_p = root / "work_facts.md"
            guard_p.write_text(guard_with_5, encoding="utf-8")
            facts_p.write_text(SAMPLE_FACTS, encoding="utf-8")

            dianchao_4 = [
                "**AI知识库从0到1（0-1）**：落地知识库闭环并覆盖100门课程，服务32家租户完成40版本零延期。",
                "**AI应用Workflow编排**：围绕企业培训场景搭建AI问答工作流，实现单迭代Bug低于2%的稳定交付。",
                "**技能测评拉新运营**：策划企业技能挑战赛，上线3天吸引1,000+登录用户参与认证。",
                "**SaaS多版本敏捷交付**：推进2024年25版本与2025年15版本迭代上线，线上重大Bug为0。",
            ]
            xiaoetong_4 = [
                "**课程中台解耦**：梳理100门课程架构解耦，支撑多课程形态权限查询与学习归因。",
                "**训练营产品从0到1（0-1）**：聚焦企业与商家运营痛点，推动新课程形态与学习闭环上线。",
                "**商家后台批量提效**：优化课程批量构建与管理流程，保障服务32家活跃租户稳定交付。",
                "**高频体验专项迭代**：建立每周专项优化机制，保持单迭代线上问题低于2%。",
            ]

            def _base_works(include_tti=True, empty_b=False, first_n=4, second_n=4):
                items = [
                    {
                        "company": "深圳市电巢科技有限公司",
                        "role": "AI 产品经理",
                        "period": "2022.10 - 2026.11",
                        "summary": "",
                        "bullets": list(dianchao_4[:first_n]),
                    },
                    {
                        "company": "小鹅通网络技术有限责任公司",
                        "role": "产品经理",
                        "period": "2020.07 - 2022.05",
                        "summary": "",
                        "bullets": [] if empty_b else list(xiaoetong_4[:second_n]),
                    },
                    {
                        "company": "蜜蜂 TV（深圳）科技有限责任公司",
                        "role": "产品负责人",
                        "period": "2019.08 - 2020.07",
                        "summary": "",
                        "bullets": ["**私域直播0-1**：服务32家租户。"],
                    },
                    {
                        "company": "天宇网络技术股份有限公司",
                        "role": "产品经理",
                        "period": "2017.07 - 2019.08",
                        "summary": "",
                        "bullets": ["**交易匹配优化**：优化平台匹配机制。"],
                    },
                ]
                if include_tti:
                    items.append(
                        {
                            "company": "创科集团 TTi Group",
                            "role": "管理培训生",
                            "period": "2015.07 - 2017.07",
                            "summary": "",
                            "bullets": ["**生产自动化需求分析**：推进自动化流程需求调研与落地。"],
                        }
                    )
                return items

            # 1) Missing 5th employer -> Hard Fail
            p_miss = root / "miss.json"
            p_miss.write_text(json.dumps({"work_experiences": _base_works(include_tti=False), "project_experiences": []}, ensure_ascii=False), encoding="utf-8")
            rep_miss = ar.run_audit(input_path=p_miss, facts_path=facts_p, guardrails_path=guard_p, strict_drilldown_only=True)
            self.assertFalse(rep_miss["passed"])
            self.assertEqual(rep_miss["exit_code"], 2)
            self.assertEqual([hf["code"] for hf in rep_miss["hard_fails"]], ["MISSING_REQUIRED_EMPLOYER"])
            self.assertEqual(rep_miss["metrics"]["missing_required_employers"], ["创科集团 TTi Group"])

            # 2) Empty bullets for one required employer -> Hard Fail
            p_empty = root / "empty.json"
            p_empty.write_text(json.dumps({"work_experiences": _base_works(include_tti=True, empty_b=True), "project_experiences": []}, ensure_ascii=False), encoding="utf-8")
            rep_empty = ar.run_audit(input_path=p_empty, facts_path=facts_p, guardrails_path=guard_p, strict_drilldown_only=True)
            self.assertFalse(rep_empty["passed"])
            self.assertEqual([hf["code"] for hf in rep_empty["hard_fails"]], ["EMPTY_EMPLOYER_BULLETS"])
            self.assertEqual(rep_empty["metrics"]["empty_employer_bullets_count"], 1)

            # 3) Recent employers (< 4 bullets) -> Hard Fail RECENT_EMPLOYER_TOO_FEW_BULLETS
            p_under_first = root / "under_first.json"
            p_under_first.write_text(json.dumps({"work_experiences": _base_works(first_n=3, second_n=4), "project_experiences": []}, ensure_ascii=False), encoding="utf-8")
            rep_uf = ar.run_audit(input_path=p_under_first, facts_path=facts_p, guardrails_path=guard_p, strict_drilldown_only=True)
            self.assertFalse(rep_uf["passed"])
            self.assertEqual(rep_uf["exit_code"], 2)
            self.assertEqual([hf["code"] for hf in rep_uf["hard_fails"]], ["RECENT_EMPLOYER_TOO_FEW_BULLETS"])
            self.assertEqual(rep_uf["metrics"]["recent_employer_under_min_count"], 1)

            p_under_second = root / "under_second.json"
            p_under_second.write_text(json.dumps({"work_experiences": _base_works(first_n=4, second_n=2), "project_experiences": []}, ensure_ascii=False), encoding="utf-8")
            rep_us = ar.run_audit(input_path=p_under_second, facts_path=facts_p, guardrails_path=guard_p, strict_drilldown_only=True)
            self.assertFalse(rep_us["passed"])
            self.assertEqual(rep_us["exit_code"], 2)
            self.assertEqual([hf["code"] for hf in rep_us["hard_fails"]], ["RECENT_EMPLOYER_TOO_FEW_BULLETS"])
            self.assertEqual(rep_us["metrics"]["recent_employer_under_min_count"], 1)

            # 4) Explicit min_recent_bullets=1 override allows 2 / 2 / 1 / 1 / 1
            p_override = root / "override.json"
            p_override.write_text(json.dumps({"work_experiences": _base_works(first_n=2, second_n=2), "project_experiences": []}, ensure_ascii=False), encoding="utf-8")
            rep_ov = ar.run_audit(
                input_path=p_override,
                facts_path=facts_p,
                guardrails_path=guard_p,
                min_recent_bullets=1,
                strict_drilldown_only=True,
            )
            self.assertTrue(rep_ov["passed"])
            self.assertEqual(rep_ov["metrics"]["recent_employer_under_min_count"], 0)

            # 5) All 5 employers present (including spacing variant on 蜜蜂 TV) & 4/4/1/1/1 bullets -> Pass
            p_ok = root / "ok.json"
            p_ok.write_text(json.dumps({"work_experiences": _base_works(include_tti=True, empty_b=False), "project_experiences": []}, ensure_ascii=False), encoding="utf-8")
            rep_ok = ar.run_audit(input_path=p_ok, facts_path=facts_p, guardrails_path=guard_p, strict_drilldown_only=True)
            self.assertTrue(rep_ok["passed"])
            self.assertEqual(rep_ok["exit_code"], 0)
            self.assertEqual(rep_ok["metrics"]["required_employer_total"], 5)
            self.assertEqual(rep_ok["metrics"]["missing_required_employers"], [])
            self.assertEqual(rep_ok["metrics"]["empty_employer_bullets_count"], 0)
            self.assertEqual(rep_ok["metrics"]["recent_employer_under_min_count"], 0)

    def test_v294_default_max_total_chars_budget_2100(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            # Build 1,850 chars (over old 1650 cap, under new 2100 cap) -> no OVER_CHAR_BUDGET
            chunk = "支持100门课程体系上线与32家租户稳定运行" + "的迭代机制建设说明内容" * 10
            bullets_1850 = [f"**专项{i}**：{chunk}" for i in range(4)]
            res = _make_resume(bullets_0=bullets_1850)
            total_len = sum(len(ar._strip_bold_markers(b)) for b in bullets_1850)
            self.assertGreater(total_len, 500)
            # Explicitly scale to ~1850 chars cleanly
            long_b = "**企业级知识库**：服务32家租户并覆盖100门课程，" + "完善工作流验证" * 60
            res_1850 = _make_resume(bullets_0=[long_b, long_b, long_b, long_b])
            res_2150 = _make_resume(bullets_0=[long_b + "完善工作流验证" * 15 for _ in range(4)])
            inp_1850, facts, guard, _, _ = _write_base_files(root, resume_data=res_1850)
            rep_1850 = ar.run_audit(input_path=inp_1850, facts_path=facts, guardrails_path=guard, strict_drilldown_only=True)
            self.assertGreater(rep_1850["metrics"]["total_chars"], 1650)
            self.assertLessEqual(rep_1850["metrics"]["total_chars"], 2100)
            self.assertNotIn("OVER_CHAR_BUDGET", {w["code"] for w in rep_1850["warnings"]})

            inp_2150 = root / "over2100.json"
            inp_2150.write_text(json.dumps(res_2150, ensure_ascii=False), encoding="utf-8")
            rep_2150 = ar.run_audit(input_path=inp_2150, facts_path=facts, guardrails_path=guard, strict_drilldown_only=True)
            self.assertGreater(rep_2150["metrics"]["total_chars"], 2100)
            self.assertIn("OVER_CHAR_BUDGET", {w["code"] for w in rep_2150["warnings"]})

    def test_v321_anti_stuffing_prose_detectors_and_strict_prose_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res_stuffed = _make_resume(
                bullets_0=[
                    "**AI 建课工作流**：针对建课耗时痛点，主导大模型（LLM）工作流（Workflow）与 Agent 编排及 Prompt 调优，交付 25 版本。",
                    "**多模态学习套件**：面向资料查阅场景，规划落地 AIGC 智能文档对话、异步导图、AI 测验与知识闪卡、视频总结及 Markdown 笔记与多维搜索，服务 32 家租户。",
                    "**培训平台搭建**：作为负责人搭建培训平台，支持多租户权限数据隔离并沉淀 100 门课程。",
                    "**交付与质量治理**：推行敏捷拆解机制（100 门课程），上线 32 家租户（不含游客）且（40/25/15 防泄露切分）达标。",
                ]
            )
            inp, facts, guard, _, _ = _write_base_files(root, resume_data=res_stuffed)

            # 1) Default mode: reported as warnings (backward compatible exit_code == 0)
            rep_default = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                strict_drilldown_only=True,
            )
            self.assertTrue(rep_default["passed"])
            self.assertEqual(rep_default["exit_code"], 0)
            warn_codes = {w["code"] for w in rep_default["warnings"]}
            self.assertIn("BILINGUAL_BRACKET_STUFFING", warn_codes)
            self.assertIn("CLAUSE_TECH_STACKING", warn_codes)
            self.assertIn("FEATURE_LIST_OVERLOAD", warn_codes)
            self.assertIn("OBSCURE_JARGON_WARNING", warn_codes)
            self.assertEqual(rep_default["metrics"]["bilingual_bracket_count"], 1)
            self.assertEqual(rep_default["metrics"]["clause_tech_stacking_count"], 1)
            self.assertEqual(rep_default["metrics"]["feature_list_overload_count"], 1)
            # Bullet[3] has legitimate business/metric brackets and MUST NOT trigger any prose warning
            b3_locs = {w["location"] for w in rep_default["warnings"] if w["location"].endswith("bullets[3]")}
            self.assertEqual(b3_locs, set())

            # 2) --strict-prose mode: promotes stuffing warnings to hard_fails (exit_code == 2)
            rep_strict = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                strict_prose=True,
                strict_drilldown_only=True,
            )
            self.assertFalse(rep_strict["passed"])
            self.assertEqual(rep_strict["exit_code"], 2)
            hf_codes = {hf["code"] for hf in rep_strict["hard_fails"]}
            self.assertTrue(
                {"BILINGUAL_BRACKET_STUFFING", "CLAUSE_TECH_STACKING", "FEATURE_LIST_OVERLOAD", "OBSCURE_JARGON_WARNING"}.issubset(hf_codes)
            )

            # 3) Natural rewritten prose passes --strict-prose with 0 hard_fails & 0 prose warnings
            res_natural = _make_resume(
                bullets_0=[
                    "**AI 建课与防幻觉出题工作流**：针对建课耗时与考题容错率低痛点，设计“参考课件限定范围 + 考点权重 Prompt 配置 + 人工审校”的大模型生成工作流，交付 25 版本。",
                    "**知识库 RAG 问答与多模态学习**：面向资料查阅场景，主导落地知识库文档问答、长文档异步思维导图、视频字幕总结及测验闪卡等能力，打通“学、问、测、记”自主学习体验并服务 32 家租户。",
                    "**企业培训平台搭建**：从 0 到 1 搭建培训 SaaS 平台，覆盖多租户权限与数据隔离并沉淀 100 门课程。",
                    "**产研敏捷交付治理**：推行用户故事拆解机制，交付 40 版本零延期（不含游客，Bug<2%）。",
                ]
            )
            inp_clean = root / "natural.json"
            inp_clean.write_text(json.dumps(res_natural, ensure_ascii=False), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                rc_clean = ar.main(
                    [
                        "--input", str(inp_clean),
                        "--facts", str(facts),
                        "--guardrails", str(guard),
                        "--strict-prose",
                        "--strict-drilldown-only",
                        "--json-result",
                    ]
                )
            self.assertEqual(rc_clean, 0)

    def test_greeting_closing_cta_enforcement(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            res = _make_resume(
                bullets_0=[
                    "**AI 建课与防幻觉出题工作流**：针对建课耗时痛点，设计参考课件限定范围的大模型生成工作流，服务 32 家租户。"
                ]
            )
            bad_closing = """【风格 A：业务成果直给版】
9年B端AI产品｜主导12+大模型应用0-1，服务32家活跃租户并带7人团队两年40版本零延期，可快速复制至贵司平台推进业务落地。

【风格 B：专业简练破冰版】
9年B端AI产品经理，深耕多场景Agent工作流编排与中台架构解耦，过往落地防幻觉AI工作流与四层中台重构并实现效率提升。

【风格 C：猎头硬指标快筛版】
硬指标清单：1）9年B端与AI产品经验；2）主导企业级RAG知识库与防幻觉工作流落地；3）统筹7人产研团队实现40版本交付零延期。
"""
            inp, facts, guard, _, gp = _write_base_files(root, resume_data=res, greeting=bad_closing)

            rep_warn = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                greeting_path=gp,
                strict_drilldown_only=True,
            )
            self.assertTrue(rep_warn["passed"])
            cta_warns = [w for w in rep_warn["warnings"] if w["code"] == "GREETING_CLOSING_CTA_MISSING"]
            self.assertEqual({w["location"] for w in cta_warns}, {"style_a", "style_b", "style_c"})

            rep_strict = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                greeting_path=gp,
                strict_prose=True,
                strict_drilldown_only=True,
            )
            self.assertFalse(rep_strict["passed"])
            self.assertEqual(rep_strict["exit_code"], 2)
            cta_fails = [hf for hf in rep_strict["hard_fails"] if hf["code"] == "GREETING_CLOSING_CTA_MISSING"]
            self.assertEqual({hf["location"] for hf in cta_fails}, {"style_a", "style_b", "style_c"})

            good_closing = """【风格 A：业务成果直给版】
9年B端AI产品｜主导12+大模型应用0-1，服务32家活跃租户并带7人团队两年40版本零延期，对贵司方向很感兴趣，可以聊聊吗？

【风格 B：专业简练破冰版】
9年B端AI产品经理，深耕多场景Agent工作流编排与中台架构解耦，过往落地防幻觉AI工作流与四层中台重构，可以沟通一下吗？

【风格 C：猎头硬指标快筛版】
硬指标清单：1）9年B端与AI产品经验；2）主导企业级RAG知识库与防幻觉工作流落地；3）统筹7人产研交付零延期，方便沟通一下吗？
"""
            gp.write_text(good_closing, encoding="utf-8")
            rep_ok = ar.run_audit(
                input_path=inp,
                facts_path=facts,
                guardrails_path=guard,
                greeting_path=gp,
                strict_prose=True,
                strict_drilldown_only=True,
            )
            self.assertTrue(rep_ok["passed"])
            self.assertEqual(rep_ok["exit_code"], 0)
            self.assertEqual(
                [w for w in rep_ok["warnings"] if w["code"] == "GREETING_CLOSING_CTA_MISSING"],
                [],
            )


if __name__ == "__main__":
    unittest.main()
