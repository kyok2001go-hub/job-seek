---
name: build-career-facts
description: "阶段一建库专用 Skill：从 resume_studio/01_raw_materials 提取历史 AI 产品经理工作记录，通过证据→动作→能力→岗位信号四阶映射与集中追问，沉淀唯一真相源 work_facts.md 与 guardrails.md。触发词：构建经历事实总库、更新经历事实总库、提炼历史简历素材。"
---

# 阶段一：建库期 SOP（build-career-facts）

本 Skill 仅用于 **Phase 2 一次性建库** 或 **后续增量补充新项目**，核心目标是把杂乱的历史工作文档提炼成干净、可追溯、零幻觉的唯一真相源 `resume_studio/02_career_base/work_facts.md` 与 `guardrails.md`。

## 严格边界与枚举约束
- **建库期状态枚举仅 2 态**：
  - `已证实`：具有清晰数据来源、分母/评测集/时间窗及明确的个人 Owner 边界；
  - `needs_proof`：出现“显著提升/大幅优化/核心主导”等强表述，但原始材料缺分母、缺上线口径或个人/团队边界模糊。
- **AI 产品经理语境铁律**：只提炼 **PM 决策层动作**（场景定义、指标体系、评测集建设、Prompt/RAG/Agent 策略选型权衡、Badcase 归因、跨团队协同、业务/体验结果），严禁暗示本人亲自编写模型训练或底层推理代码。

## 执行步骤（5 步闭环）

1. **运行 1:1 增量镜像抽取脚本**
   在工作区根目录执行：
   ```powershell
   .\resume_studio\.venv\Scripts\python.exe .\resume_studio\scripts\extract_materials.py
   ```
   - 脚本会将 `resume_studio/01_raw_materials/` 按原有目录层级 1:1 镜像转换为纯文本 Markdown 至 `resume_studio/02_career_base/_extracted/`（非 `.md` 文件保留原后缀追加 `.md`，防止同目录 `.md` 与 `.pdf` 重名冲突），基于 `.manifest.json` 自动执行增（`ADDED`）/改（`UPDATED`）/未变跳过（`UNCHANGED`）/删（`REMOVED`）同步，并生成极轻量导航索引 `resume_studio/02_career_base/_extracted_index.md`（需要忽略缓存全量重抽时可加 `--force`）。
   - 检查输出统计：若存在待转换的旧二进制 `.doc` / `.ppt`，先提示用户在 Word/WPS 中另存为 `.docx` / `.pptx` 后重跑。
   - **按需看图原则（省 Token）**：默认不提取图片；仅当存在纯图扫描 PDF 页或用户确认某份 PPT/Word 中有关键数据截图、架构图需要补充进事实时，才加 `--dump-images` 参数导出大图清单，且只挑选关键图表页做视觉读取，禁止无差别全量读图。

2. **基于索引定向读取变更素材（禁止盲读全库）**
   - 首先读取 `resume_studio/02_career_base/_extracted_index.md`；
   - **仅针对索引中标记为 `ADDED` 或 `UPDATED` 的文件**，定向读取 `resume_studio/02_career_base/_extracted/` 下的对应镜像文件（以及用户新增放进 `resume_studio/02_career_base/deep_cases/*.md` 的专题案例）；未变更的大体积 PDF 帮助手册无需重复通读；
   - 若已存在旧版 `work_facts.md` / `guardrails.md`，同步读取以做增量合并，避免覆盖用户已核实定稿的卡片。

3. **四阶映射提炼标准化卡片（含深挖索引维护）**
   按 **`原始证据 (Evidence) → 个人具体动作 (Action) → 核心能力 (Competency) → AI PM 岗位信号 (Job Signal)`** 拆解每段公司经历与核心项目：
   - 填写：公司、角色、时间、业务背景、个人 Owner 边界；
   - 提炼：`AI PM 岗位信号标签`（如 `大模型评测体系`、`Agent工作流`、`RAG检索调优`、`端侧多模态`、`B端效率工具`、`商业化ROI`、`跨团队联调`）；
   - 记录：`已核实量化成果（含口径）`、事实状态（`已证实` / `needs_proof`）与溯源文件名/页码；
   - 维护 **`深挖索引（Drill-Down Map）`**：在项目卡片底部显式标注高价值专题对应的 `_extracted/` 精准路径、Page/行号范围，或 `deep_cases/` 专题案例文件名；若 `_extracted_index.md` 显示存在 `REMOVED` 源文件，同步清理过期索引引用；
   - **高证据密度专题自动起草 / 更新 `deep_cases/`**：当 `_extracted/` 中出现跨版本演进的清晰证据链（如“具体痛点 → 多轮改进/方案策略 → 可核实结果”）时，自动按 `deep_cases/_template.md` 规范起草或增量更新对应 `deep_cases/*.md`；**仅填充原文已证实事实与策略取舍，对于原文未记录的 A/B 技术选型或未统计指标，必须显式保留 `[needs_proof / 待后续口述补充]` 占位，严禁擅自脑补。**

4. **必要弹出门禁 #1（集中式 Intake 追问）**
   - **禁止逐字碎问**。将所有标记为 `needs_proof` 的模糊口径、缺失的硬性基本信息（累计产品年限、AI 产品年限、学历/专业）以及需要脱敏的客户/项目名称，汇总成**一份结构化清单**一次性向用户提问澄清。
   - 若全部条目均已具备明确口径且无边界疑问，跳过追问直接定稿。

5. **写入唯一真相源并汇报**
   - 结合用户回复更新并定稿：
     - `resume_studio/02_career_base/work_facts.md`
     - `resume_studio/02_career_base/guardrails.md`（明确不可变层 Hard Facts、可优化层 Framing、脱敏名单与红线禁令）
     - `resume_studio/02_career_base/deep_cases/*.md`（如有自动起草或更新的高证据密度专题案例）
   - 汇报已沉淀的公司段数、项目卡片数、`deep_cases/` 案例数、仍保留 `needs_proof` 的条目数，并提示用户可随时使用 `定制简历 <job_id>` 进入日常定制。

## `focus_highlights.md` 划重点单卡维护规范（V2.9.2）
当用户基于事实总库新增、拆分或修订 `resume_studio/02_career_base/focus_highlights.md` 的 `[A-1]..[G-n]` 单事卡片时：
1. **柔性参考表达方法**：编写或优化 **`标准底稿（输出基准）`** 字段时，可柔性参考 `resume_studio/03_prompts/简历表达方法.md`（7 大 STAR 句式模板、PM 高辨识度动词与标点省词、5 维量化不造数与去黑话对照）；若某项经历用平实大白话表达更自然准确，以自然语义为先，禁止为硬套模板导致表达走形。
2. **其余字段务实优先**：`对应内容概述`（L1.5 详细功能与证据清单）与 `微调说明` 以事实完整和方便溯源为准，不强求套用表达方法。
3. **人工审阅与手改直接生效**：`focus_highlights.md` 定稿或调整后，用户可随时审阅并手动修改保存，下游脚本与写稿 Skill 实时读取最新版本；若手工修改中引入了**全新量化数字或事实边界**，须先确认同步写入 `work_facts.md`，确保通过 `audit_resume.py` 数字核验。
