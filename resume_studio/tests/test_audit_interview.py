#!/usr/bin/env python3
"""Unit tests for V3.3 audit_interview.py deterministic oral-script & factual gate."""

from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import unittest

SCRIPT_DIR = pathlib.Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import audit_interview as ai  # noqa: E402


def _make_sample_facts_and_guardrails(root: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path]:
    facts = root / "work_facts.md"
    facts.write_text(
        "# 事实库\n"
        "- 9年产品经验，近4年AI产品。\n"
        "- 上线12+项AI应用，效率提升10倍，服务32家企业、18,000学员。\n"
        "- 统筹7人团队，年均20+版本，95%无延期。\n"
        "- 训练营Pro从5,500条反馈立项，课程DAU增长50%。\n",
        encoding="utf-8",
    )
    guard = root / "guardrails.md"
    guard.write_text(
        "# 红线\n"
        "- **简历禁写客户/合作方名称（脱敏名单）**：`某脱敏客户A`、`SecretCorp`\n",
        encoding="utf-8",
    )
    return facts, guard


def _valid_script(target_chars: int, suffix: str = "您对哪段经历更感兴趣，我可以重点展开。") -> str:
    base = (
        "面试官您好，我有9年产品经验，近4年专注企业场景的大模型应用落地。"
        "在电巢科技我从0到1规划上线了12项以上AI应用，围绕建课和出题场景设计参考课件约束加人工审校工作流，"
        "把内容生产效率提升了约10倍，同时服务了32家企业、约1.8万名学员，统筹7人团队实现95%无延期。"
        "再往前在小鹅通从5500条用户反馈里孵化训练营Pro，带动课程DAU增长50%。"
    )
    filler = "这套方法沉淀下来，核心是先对齐业务痛点再落地可控工作流，用真实交付结果验证方案价值。"
    text = base
    while len(text) + len(suffix) < target_chars:
        text += filler
    return text[: max(0, target_chars - len(suffix))] + suffix


class AuditInterviewTests(unittest.TestCase):
    def test_valid_interview_base_passes_strict_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            facts, guard = _make_sample_facts_and_guardrails(root)
            bdir = root / "interview_base"
            bdir.mkdir()

            for pid, tid in (("A", "M1"), ("B", "M2"), ("C", "M3")):
                payload = {
                    "schema_version": "v3.3-interview-intro",
                    "persona": pid,
                    "template_id": tid,
                    "versions": {
                        "1min": {
                            "script": _valid_script(250),
                            "outline_4": ["定位：9年产品", "钩子：12+AI应用提效10倍", "能力：工作流落地", "契合：交接话语权"],
                        },
                        "2min": {
                            "script": _valid_script(450),
                            "outline_4": ["定位：9年产品", "钩子1：12+AI应用", "钩子2：32家企业1.8万学员", "契合：交接话语权"],
                        },
                        "3min": {
                            "script": _valid_script(640),
                            "outline_4": ["定位：9年产品", "钩子1：12+AI应用", "钩子2：训练营Pro DAU+50%", "契合：交接话语权"],
                        },
                    },
                }
                (bdir / f"{pid}_intro.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

            hooks = {
                "hooks": [
                    {
                        "id": "H1",
                        "one_liner": "上线12+项AI应用，效率提升10倍",
                        "stari": {"result": "服务32家企业、约1.8万名学员"},
                        "followups": {"L1_why": [{"q": "为什么做？", "a": "解决建课慢痛点，提效10倍。"}]},
                    }
                ]
            }
            (bdir / "hooks_bank.json").write_text(json.dumps(hooks, ensure_ascii=False), encoding="utf-8")

            rep = ai.audit_interview_base(bdir, facts_path=facts, guardrails_path=guard, strict=True)
            self.assertTrue(rep["passed"], rep)
            self.assertEqual(rep["exit_code"], 0)
            self.assertEqual(rep["metrics"]["hooks_count"], 1)

    def test_detects_unverified_number_redacted_forbidden_duration_empty_adj_and_cliche(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            facts, guard = _make_sample_facts_and_guardrails(root)
            bdir = root / "interview_base"
            bdir.mkdir()

            bad_2min = (
                "面试官您好，我是一名综合型产品经理，沟通能力强，曾服务某脱敏客户A，"
                "熟练使用LangChain搭建大模型（LLM）系统，实现转化率提升88%，助力企业数字化升级。"
            )
            for pid in ("A", "B", "C"):
                payload = {
                    "persona": pid,
                    "versions": {
                        "1min": {"script": _valid_script(250), "outline_4": ["a", "b", "c", "d"]},
                        "2min": {"script": bad_2min, "outline_4": ["a", "b", "c", "d"]},
                        "3min": {"script": _valid_script(640), "outline_4": ["a", "b", "c", "d"]},
                    },
                }
                (bdir / f"{pid}_intro.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

            rep = ai.audit_interview_base(bdir, facts_path=facts, guardrails_path=guard, strict=True)
            self.assertFalse(rep["passed"])
            self.assertEqual(rep["exit_code"], 2)
            codes = {hf["code"] for hf in rep["hard_fails"]}
            self.assertIn("INTERVIEW_DURATION_OUT_OF_RANGE", codes)
            self.assertIn("INTERVIEW_EMPTY_ADJECTIVE", codes)
            self.assertIn("INTERVIEW_REDACTED_NAME_LEAK", codes)
            self.assertIn("INTERVIEW_FORBIDDEN_LEAK", codes)
            self.assertIn("INTERVIEW_UNVERIFIED_NUMBER", codes)
            self.assertIn("INTERVIEW_WRITTEN_CLICHE", codes)
            warn_codes = {w["code"] for w in rep["warnings"]}
            self.assertIn("INTERVIEW_MISSING_HANDOFF", warn_codes)

    def test_prep_file_audit_exempts_avoid_line_and_checks_scripts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            facts, guard = _make_sample_facts_and_guardrails(root)
            prep = root / "interview_prep.md"
            prep.write_text(
                "# 面试准备\n"
                "- **目标岗位**：示例公司 - AI产品经理\n"
                "- 避开未实操：SQL、LangChain\n\n"
                "## 1 分钟极速版\n"
                f"> {_valid_script(240)}\n\n"
                "## 2 分钟标准版\n"
                f"> {_valid_script(440)}\n",
                encoding="utf-8",
            )
            rep = ai.audit_interview_prep(prep, facts_path=facts, guardrails_path=guard, strict=True)
            self.assertTrue(rep["passed"], rep)
            self.assertEqual(rep["exit_code"], 0)
            self.assertIn("1min", rep["metrics"]["durations"])
            self.assertIn("2min", rep["metrics"]["durations"])


if __name__ == "__main__":
    unittest.main()
