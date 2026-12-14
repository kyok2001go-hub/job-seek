import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import apply_resume_patch  # noqa: E402
import audit_resume  # noqa: E402
import calibrate_persona  # noqa: E402
import score_resume_match  # noqa: E402


class ScoreMatcherAndPatchTests(unittest.TestCase):
    def _create_sample_workspace(self, root: Path):
        res_dir = root / "job-result"
        base_dir = root / "base_resumes"
        out_dir = root / "04_outputs"
        res_dir.mkdir(parents=True)
        base_dir.mkdir(parents=True)
        out_dir.mkdir(parents=True)

        jobs_payload = {
            "keyword": "AI产品经理",
            "city": "深圳",
            "jobs": [
                {
                    "job_id": "job_ai_1",
                    "title": "AI应用产品经理",
                    "boss_name": "示例科技",
                    "salary": "30-45K",
                    "company_industry": "人工智能",
                    "skills": "Agent | Workflow | RAG",
                },
                {
                    "job_id": "job_hw_2",
                    "title": "AI+硬件产品经理",
                    "boss_name": "某芯片硬件厂",
                    "salary": "35-50K",
                    "company_industry": "智能硬件/消费电子",
                    "skills": "智能硬件 | NPU",
                },
            ],
        }
        details_payload = [
            {
                "job_id": "job_ai_1",
                "jd": "岗位职责：负责大模型智能体 Agent、Workflow 与 RAG 知识库产品规划，建立评测集与知识图谱问答。\n任职要求：3年以上 B端 SaaS 经验。",
            },
            {
                "job_id": "job_hw_2",
                "jd": "岗位职责：负责端侧智能硬件与 NPU 固件量产，及 AI Gateway 底层算力路由网关。",
            },
        ]
        (res_dir / "boss_jobs_20261209_1000.json").write_text(json.dumps(jobs_payload, ensure_ascii=False), encoding="utf-8")
        (res_dir / "boss_details_20261209_1000.json").write_text(json.dumps(details_payload, ensure_ascii=False), encoding="utf-8")
        (res_dir / "job_annotations.json").write_text(
            json.dumps({"items": {"job_ai_1": {"starred": True, "status": "待投递", "note": "重点"}}}, ensure_ascii=False),
            encoding="utf-8",
        )

        m1_base = {
            "target_role": "AI应用产品经理",
            "work_experiences": [
                {
                    "company": "甲科技有限公司",
                    "role": "AI 产品经理",
                    "period": "2022.10 - 2026.11",
                    "summary": "负责企业级 AI 应用矩阵与四端 SaaS 从 0 到 1 落地。",
                    "bullets": [
                        "**智能体工作流与 RAG 知识库**：主导落地 Workflow 与 RAG 问答 12+ 项应用，实现录题提效 10 倍。",
                        "**SaaS 多租户与商业化**：上线四端 SaaS 与三阶定价体系，服务 32 家活跃租户。",
                        "**跨团队交付治理**：建立敏捷规范实现 25 个版本零延期交付。",
                    ],
                }
            ],
            "project_experiences": [
                {
                    "name": "个人开源项目A",
                    "role": "独立发起人",
                    "period": "2026.08 - 2026.11",
                    "summary": "开源预测与评测系统。",
                    "bullets": ["**离线评测集与 Replay**：建立防泄露切分与消融实验流程，否决 7+ 项无效实验。"],
                }
            ],
        }
        (base_dir / "M1_base.json").write_text(json.dumps(m1_base, ensure_ascii=False, indent=2), encoding="utf-8")
        (base_dir / "manifest.json").write_text(
            json.dumps({"masters": {"M1": {"json_path": "M1_base.json", "domains": ["Agent/AI平台"]}}}, ensure_ascii=False),
            encoding="utf-8",
        )

        facts_md = root / "work_facts.md"
        facts_md.write_text(
            "## 甲科技有限公司\n- 12+ 项 AI 应用\n- 提效 10 倍\n- 32 家租户\n- 25 个版本\n- 7+ 项无效实验\n- 85% 准确\n",
            encoding="utf-8",
        )
        guardrails_md = root / "guardrails.md"
        guardrails_md.write_text("- 简历禁写客户/合作方名称：`禁写示例客户`\n", encoding="utf-8")
        focus_md = root / "focus_highlights.md"
        focus_md.write_text("### `[P0-1]` AI 套件与 RAG 问答\n- **可复用锚点词**：`RAG`、`Workflow`、`知识图谱`\n", encoding="utf-8")

        return res_dir, base_dir, out_dir, facts_md, guardrails_md, focus_md

    def test_score_cli_ranking_and_gap_brief_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            res_dir, base_dir, out_dir, _facts, _guard, _focus = self._create_sample_workspace(root)

            out_report = root / "rank.json"
            rc = score_resume_match.main([
                "--result-dir", str(res_dir),
                "--base-dir", str(base_dir),
                "--outputs-dir", str(out_dir),
                "--starred",
                "--json-result",
                "--out", str(out_report),
            ])
            self.assertEqual(rc, 0)
            rep = json.loads(out_report.read_text(encoding="utf-8"))
            self.assertEqual(rep["total"], 1)
            self.assertEqual(rep["jobs"][0]["job_id"], "job_ai_1")
            self.assertIn("知识图谱", rep["jobs"][0]["missing_keywords"])

            patch_job_dir = out_dir / "20261209_示例_job_ai_1"
            rc2 = score_resume_match.main([
                "--result-dir", str(res_dir),
                "--base-dir", str(base_dir),
                "--outputs-dir", str(out_dir),
                "--gap-brief", "job_ai_1",
                "--out", str(patch_job_dir),
            ])
            self.assertEqual(rc2, 0)
            brief = json.loads((patch_job_dir / "gap_brief.json").read_text(encoding="utf-8"))
            self.assertEqual(brief["job_id"], "job_ai_1")
            self.assertTrue((patch_job_dir / "jd_snapshot.json").is_file())
            self.assertEqual(brief["lock_policy"]["total_bullets"], 4)
            self.assertGreaterEqual(brief["lock_policy"]["suggested_patch_count"], 1)

    def test_apply_patch_locks_untouched_entries_and_audits_via_gap_brief(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            res_dir, base_dir, out_dir, facts_md, guardrails_md, focus_md = self._create_sample_workspace(root)
            job_dir = out_dir / "20261209_示例_job_ai_1"

            rc_brief = score_resume_match.main([
                "--result-dir", str(res_dir),
                "--base-dir", str(base_dir),
                "--outputs-dir", str(out_dir),
                "--gap-brief", "job_ai_1",
                "--base", str(base_dir / "M1_base.json"),
                "--out", str(job_dir),
            ])
            self.assertEqual(rc_brief, 0)

            ops_payload = {
                "job_id": "job_ai_1",
                "target_role": "AI应用产品经理",
                "ops": [
                    {
                        "op": "replace_bullet",
                        "section": "work_experiences",
                        "entry_index": 0,
                        "bullet_index": 0,
                        "new_text": "**智能体大模型与 RAG 知识库图谱**：针对百页规格书检索慢，主导落地大模型 Workflow、RAG 知识库与知识图谱 12+ 项应用，录题提效 10 倍。",
                    },
                    {
                        "op": "append_bullet",
                        "section": "project_experiences",
                        "entry_index": 0,
                        "new_text": "**Agent 原型评测扩展**：完善评测集指标，验证 85% 核心场景可用性。",
                    },
                ],
            }
            ops_path = job_dir / "patch_ops.json"
            ops_path.write_text(json.dumps(ops_payload, ensure_ascii=False, indent=2), encoding="utf-8")

            rc_apply = apply_resume_patch.main([
                "--base", str(base_dir / "M1_base.json"),
                "--ops", str(ops_path),
                "--out-dir", str(job_dir),
            ])
            self.assertEqual(rc_apply, 0)
            patched = json.loads((job_dir / "tailored_experience.json").read_text(encoding="utf-8"))
            self.assertEqual(patched["work_experiences"][0]["company"], "甲科技有限公司")
            self.assertEqual(patched["work_experiences"][0]["bullets"][1], "**SaaS 多租户与商业化**：上线四端 SaaS 与三阶定价体系，服务 32 家活跃租户。")
            self.assertTrue((job_dir / "tailored_experience.md").is_file())

            greeting_path = job_dir / "boss_greeting.txt"
            greeting_path.write_text(
                "【风格 A：精准业务对口】\n做过 12+ 项 Workflow 与 RAG 知识图谱应用（提效 10 倍），还独立搭建过离线评测集与 Replay。我在电子企服行业 SaaS 场景覆盖 32 家活跃租户，看到贵司在招 AI 应用产品经理非常对口，希望能进一步沟通。\n\n【同步 BOSS 在线微简历推荐词包】\nWorkflow、RAG、知识图谱、Agent、SaaS\n",
                encoding="utf-8",
            )

            rc_audit = audit_resume.main([
                "--input", str(job_dir / "tailored_experience.json"),
                "--facts", str(facts_md),
                "--guardrails", str(guardrails_md),
                "--focus-highlights", str(focus_md),
                "--gap-brief", str(job_dir / "gap_brief.json"),
                "--greeting", str(greeting_path),
                "--json-result",
            ])
            self.assertEqual(rc_audit, 0)

    def test_apply_patch_rejects_disallowed_section_and_bad_index(self):
        base = {"work_experiences": [{"company": "A", "role": "PM", "period": "2022", "summary": "S", "bullets": ["B1", "B2"]}]}
        with self.assertRaises(ValueError):
            apply_resume_patch.apply_patch_ops(base, {"ops": [{"op": "replace_bullet", "section": "education", "entry_index": 0, "bullet_index": 0, "new_text": "X"}]})
        with self.assertRaises(ValueError):
            apply_resume_patch.apply_patch_ops(base, {"ops": [{"op": "delete_bullet", "section": "work_experiences", "entry_index": 0, "bullet_index": 9}]})

        patched, summary = apply_resume_patch.apply_patch_ops(
            base,
            {"ops": [{"op": "delete_bullet", "section": "work_experiences", "entry_index": 0, "bullet_index": 0}]},
        )
        self.assertEqual(patched["work_experiences"][0]["bullets"], ["B2"])
        self.assertEqual(summary["untouched_bullets"], 1)
        with self.assertRaises(ValueError):
            apply_resume_patch.apply_patch_ops(
                patched,
                {"ops": [{"op": "delete_bullet", "section": "work_experiences", "entry_index": 0, "bullet_index": 0}]},
            )

    def test_apply_patch_blocks_recent_two_employers_below_four_bullets(self):
        base = {
            "work_experiences": [
                {"company": "公司一", "role": "PM", "period": "2022", "summary": "", "bullets": ["A1", "A2", "A3", "A4", "A5"]},
                {"company": "公司二", "role": "PM", "period": "2020", "summary": "", "bullets": ["B1", "B2", "B3", "B4"]},
                {"company": "公司三", "role": "PM", "period": "2019", "summary": "", "bullets": ["C1", "C2"]},
            ]
        }
        # Deleting 1 from 5 -> 4 succeeds
        patched_5to4, _ = apply_resume_patch.apply_patch_ops(
            base,
            {"ops": [{"op": "delete_bullet", "section": "work_experiences", "entry_index": 0, "bullet_index": 4}]},
        )
        self.assertEqual(len(patched_5to4["work_experiences"][0]["bullets"]), 4)

        # Deleting 2 from 5 -> 3 raises ValueError
        with self.assertRaises(ValueError) as ctx_0:
            apply_resume_patch.apply_patch_ops(
                base,
                {
                    "ops": [
                        {"op": "delete_bullet", "section": "work_experiences", "entry_index": 0, "bullet_index": 3},
                        {"op": "delete_bullet", "section": "work_experiences", "entry_index": 0, "bullet_index": 4},
                    ]
                },
            )
        self.assertIn("4", str(ctx_0.exception))

        # Deleting 1 from 4 on work_experiences[1] raises ValueError
        with self.assertRaises(ValueError) as ctx_1:
            apply_resume_patch.apply_patch_ops(
                base,
                {"ops": [{"op": "delete_bullet", "section": "work_experiences", "entry_index": 1, "bullet_index": 0}]},
            )
        self.assertIn("4", str(ctx_1.exception))

        # Earlier employer (entry_index=2) can be trimmed from 2 -> 1
        patched_early, _ = apply_resume_patch.apply_patch_ops(
            base,
            {"ops": [{"op": "delete_bullet", "section": "work_experiences", "entry_index": 2, "bullet_index": 1}]},
        )
        self.assertEqual(patched_early["work_experiences"][2]["bullets"], ["C1"])

    def test_v291_gap_brief_carries_canonical_draft_and_priority_rank(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            res_dir, base_dir, out_dir, _facts, _guard, focus_md = self._create_sample_workspace(root)
            focus_md.write_text(
                """# 划重点
## A、甲科技有限公司 | AI 产品经理 | `2022.10 - 2026.11`

### `[A-1]` 企业 AI 知识库与出题套件
- **来源归属**：甲科技有限公司 | AI 产品经理 | `2022.10 - 2026.11`
- **适用方向**：AI应用、RAG、知识图谱
- **可复用锚点词**：`RAG`、`Workflow`、`知识图谱`
- **标准底稿（输出基准）**：
  - 针对工程师读文档检索慢，主导工作流（Workflow）与 RAG 知识图谱问答套件，批量录题提效 10 倍。
- **对应内容概述：**
  - 包含 AI 文档对话、知识图谱关联问答与 AI 自动出题 3 个核心模块。
- **微调说明（可选）**：保留“提效 10 倍”与标准底稿大白话主句式。

## 最终全局优先级

| 全局优先级 | 工作经历项 |
| :--- | :--- |
| P0-1 | `[A-1]` 企业 AI 知识库与出题套件 |
""",
                encoding="utf-8",
            )
            job_dir = out_dir / "20261209_v291_job_ai_1"
            rc = score_resume_match.main([
                "--result-dir", str(res_dir),
                "--base-dir", str(base_dir),
                "--outputs-dir", str(out_dir),
                "--gap-brief", "job_ai_1",
                "--focus-highlights", str(focus_md),
                "--out", str(job_dir),
            ])
            self.assertEqual(rc, 0)
            brief = json.loads((job_dir / "gap_brief.json").read_text(encoding="utf-8"))
            hints = brief["work_facts_hints"]
            self.assertGreaterEqual(len(hints), 1)
            self.assertEqual(hints[0]["id"], "A-1")
            self.assertEqual(hints[0]["priority"], "P0")
            self.assertEqual(hints[0]["priority_rank"], "P0-1")
            self.assertIn("批量录题提效 10 倍", hints[0]["canonical_draft"])
            self.assertIn("知识图谱关联问答", hints[0]["overview_excerpt"])
            self.assertEqual(hints[0]["tuning_notes"], "保留“提效 10 倍”与标准底稿大白话主句式。")

    def test_legal_vocab_synonym_aliases_and_anti_hallucination(self):
        vm = score_resume_match.viewer_matcher
        self.assertIn("AI Coding", vm._extract_legal_terms("产品解决方案经理-需会vibecoding和AICoding"))
        self.assertIn("Agent", vm._extract_legal_terms("负责多智能体协同、Function Calling 与工具调用"))
        self.assertIn("Workflow", vm._extract_legal_terms("负责业务流程编排"))
        self.assertIn("DAU增长", vm._extract_legal_terms("负责社交裂变与用户分层运营"))
        self.assertIn("数据分析", vm._extract_legal_terms("主导数据埋点与漏斗分析"))
        self.assertIn("商业化", vm._extract_legal_terms("负责付费会员体系设计"))
        self.assertEqual(vm._extract_legal_terms("负责跨境电商独立站 Shopify 运营"), ["出海/海外"])
        self.assertIn("防幻觉安全", vm._extract_legal_terms("设计大模型防幻觉机制、内容安全与护栏策略"))
        # V3.2.1 natural-language synonym unbinding
        self.assertIn("AI交互体验", vm._extract_legal_terms("主导落地知识库文档问答，打通自主学习体验"))
        self.assertIn("AIGC", vm._extract_legal_terms("落地视频字幕总结与上下文 AI 帮写"))
        self.assertIn("多租户权限", vm._extract_legal_terms("支持企业多租户数据隔离"))
        self.assertIn("评测体系", vm._extract_legal_terms("融入岗位能力模型与培养测评体系，搭建离线评测管线"))

    def test_v32_project_upsert_delete_and_work_experience_protection(self):
        base = {
            "target_role": "B端产品经理",
            "work_experiences": [
                {"company": "公司一", "role": "PM", "period": "2022-2026", "summary": "", "bullets": ["W1", "W2", "W3", "W4"]},
                {"company": "公司二", "role": "PM", "period": "2020-2022", "summary": "", "bullets": ["X1", "X2", "X3", "X4"]},
            ],
            "project_experiences": [],
        }
        # 1. Disallow upsert_project / delete_project on work_experiences
        with self.assertRaises(ValueError):
            apply_resume_patch.apply_patch_ops(
                base,
                {"ops": [{"op": "delete_project", "section": "work_experiences", "entry_index": 0}]},
            )
        with self.assertRaises(ValueError):
            apply_resume_patch.apply_patch_ops(
                base,
                {
                    "ops": [
                        {
                            "op": "upsert_project",
                            "section": "work_experiences",
                            "entry": {"name": "非法段", "bullets": ["B1"]},
                        }
                    ]
                },
            )

        # 2. Upsert two projects + set header_tagline on an empty-project base
        patched1, _ = apply_resume_patch.apply_patch_ops(
            base,
            {
                "header_tagline": "9年AI与SaaS产品经验，深耕垂直业务流重构",
                "ops": [
                    {
                        "op": "upsert_project",
                        "entry": {
                            "name": "开源评测项目Alpha",
                            "role": "独立发起人",
                            "period": "2026.08 - 2026.11",
                            "summary": "离线评测闭环",
                            "bullets": ["**科学评测管线**：搭建 55/30/15 防泄露切分与消融实验闭环。"],
                        },
                    },
                    {
                        "op": "upsert_project",
                        "entry": {
                            "name": "互动Web项目Beta",
                            "role": "独立发起人",
                            "period": "2026.07 - 2026.09",
                            "bullets": ["**沉浸交互体验**：落地动态主题取色与短链分享。"],
                        },
                    },
                ],
            },
        )
        self.assertEqual(patched1["header_tagline"], "9年AI与SaaS产品经验，深耕垂直业务流重构")
        self.assertEqual(len(patched1["project_experiences"]), 2)
        self.assertEqual(patched1["project_experiences"][0]["name"], "开源评测项目Alpha")

        # 3. Update existing project in-place by name & delete the second project by name
        patched2, summary2 = apply_resume_patch.apply_patch_ops(
            patched1,
            {
                "ops": [
                    {
                        "op": "upsert_project",
                        "entry": {
                            "name": "开源评测项目Alpha",
                            "role": "产品负责人",
                            "period": "2026.08 - 2026.11",
                            "bullets": ["**升级版评测管线**：完成 91 个自动化测试与前向留出校准。"],
                        },
                    },
                    {"op": "delete_project", "name": "互动Web项目Beta"},
                ]
            },
        )
        self.assertEqual(len(patched2["project_experiences"]), 1)
        self.assertEqual(patched2["project_experiences"][0]["role"], "产品负责人")
        self.assertIn("91 个自动化测试", patched2["project_experiences"][0]["bullets"][0])
        self.assertEqual(summary2["changed_ops"], 2)

    def test_v32_pure_stdlib_logreg_calibration_loocv_and_drift(self):
        cfg = calibrate_persona.viewer_matcher.load_persona_weights()
        synthetic_jds = []
        # 6 clear Persona A samples, 6 Persona B samples, 6 Persona C samples (18 total -> LOOCV >= 85%)
        for i in range(6):
            synthetic_jds.append({
                "job_id": f"a_{i}",
                "title": "AI平台产品经理（内部研发效能中台）",
                "company": f"大型集团A{i}",
                "company_industry": "互联网",
                "jd": "岗位职责：面向公司内部各业务线搭建公司级 AI 中台与智能体编排平台，推进 PLM 与内部流程自动化降本增效，提升采纳率与复用率。",
                "label": "A",
            })
            synthetic_jds.append({
                "job_id": f"b_{i}",
                "title": "B端跨境电商SaaS AI产品经理",
                "company": f"企服软件B{i}",
                "company_industry": "企业服务",
                "jd": "岗位职责：面向外部企业客户与跨境电商卖家设计多租户 ERP 与智能客服 SaaS 标准产品，优化客户续费率与商业化落地。\n任职要求：3年以上跨境电商行业经验。",
                "label": "B",
            })
            synthetic_jds.append({
                "job_id": f"c_{i}",
                "title": "C端AI原生多模态产品经理",
                "company": f"消费创意C{i}",
                "company_industry": "社交网络与媒体",
                "jd": "岗位职责：面向个人消费者与创作者打造消费级多模态 AIGC 视频生成与情感陪伴 App，提升 DAU、次留存率与会员订阅变现。",
                "label": "C",
            })

        samples = [
            calibrate_persona.build_feature_sample_from_record(rec, weights_cfg=cfg, explicit_label=rec["label"])
            for rec in synthetic_jds
        ]
        loocv_res = calibrate_persona.evaluate_loocv(samples, cfg, l2_lambda=1.0)
        self.assertEqual(loocv_res["total"], 18)
        self.assertGreaterEqual(loocv_res["accuracy"], 0.90)
        self.assertTrue(loocv_res["passed_dod"])
        self.assertEqual(loocv_res["confusion_matrix"]["A"]["A"], 6)
        self.assertEqual(loocv_res["confusion_matrix"]["B"]["B"], 6)
        self.assertEqual(loocv_res["confusion_matrix"]["C"]["C"], 6)

        drift_ok = calibrate_persona.check_distribution_drift(
            {"A": 0.28, "B": 0.42, "C": 0.30},
            {"A": 0.25, "B": 0.45, "C": 0.30},
            threshold=0.15,
        )
        self.assertFalse(drift_ok["drifted"])
        drift_bad = calibrate_persona.check_distribution_drift(
            {"A": 0.28, "B": 0.42, "C": 0.30},
            {"A": 0.05, "B": 0.75, "C": 0.20},
            threshold=0.15,
        )
        self.assertTrue(drift_bad["drifted"])


if __name__ == "__main__":
    unittest.main()
