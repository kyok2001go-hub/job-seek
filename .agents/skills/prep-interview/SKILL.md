---
name: prep-interview
description: "V3.3 基于 A/B/C 岗位画像的面试自我介绍资产库、考前 10 分钟微调与面后复盘反哺 Skill：1:1 对齐 A·企业AI平台与提效(M1) / B·行业垂直AI与SaaS(M2) / C·C端AI与AIGC增长(M3)，维护 interview_base/ 三档时长口语母版（1/2/3分钟 + 4词提纲 + 3轮次视角）、共享核心钩子 STARI 追问树（hooks_bank.json）与独立防御卡（defense_cards.json），支持按 <job_id> 联动 JD 原文高价值词、company_intro 与实投简历生成考前 interview_prep.md，经 audit_interview.py 确定性口语/事实硬门禁闭环验收。触发词：生成面试母版、重刷面试母版、面试准备 <job_id>、面试复盘 <job_id>。"
---

# V3.3 面试准备与自我介绍工作流（prep-interview）

> **核心原则**：自我介绍不是按时间线复述简历，而是**主动设计接下来 30 分钟的面试议程**——用 `A/B/C` 画像通用母版沉淀 80% 静态资产，考前 10 分钟仅按 `<job_id>` 做 3 处精准微调，并通过 `audit_interview.py` 守住零造数、零脱敏泄露、零未实操词、不超时、像人话的底线。

---

## 一、三类画像母版与两层资产架构

- **L1 静态画像母版层（`resume_studio/02_career_base/interview_base/`）**：
  - `A_intro.json`（画像 `A` ↔ `M1`：企业 AI 平台与提效）
  - `B_intro.json`（画像 `B` ↔ `M2`：行业垂直 AI 与 SaaS）
  - `C_intro.json`（画像 `C` ↔ `M3`：C 端 AI 与 AIGC 增长）
  - 每套包含 `1min`（60–90 秒 / 180–360 字）、`2min`（1.5–2 分钟 / 380–540 字）、`3min`（2.5–3 分钟 / 560–740 字）三档口语稿、`outline_4`（4 组脱稿关键词提纲）及 `round_tips`（一面执行 / 二面总监 / 三面 HR 视角）。
  - `hooks_bank.json`：共享核心钩子库（每条含 `STARI` 深化卡、`metric_caliber` 数字统计口径与 `L1_why / L2_how / L3_reflect` 三层追问树）。
  - `defense_cards.json`：4 张独立高频防御卡（离职原因、选 AI 动机、职业规划、最大失败复盘）。
  - `custom_intros.json`：用户手改持久层，**任何重刷操作严禁覆盖**。
- **L2 单岗考前微调层（`resume_studio/04_outputs/<岗位目录>/interview_prep.md`）**：
  - 仅在约面或手动触发 `面试准备 <job_id>` 时按需生成，确保与该岗实际投递的简历版本口径 100% 一致。

---

## 二、模式 A：`生成面试母版 [A/B/C]` / `重刷面试母版`

1. 读取唯一真相源与对应简历母版：
   - `resume_studio/02_career_base/work_facts.md`
   - `resume_studio/02_career_base/guardrails.md`
   - `resume_studio/02_career_base/focus_highlights.md`
   - `resume_studio/02_career_base/base_resumes/manifest.json` 以及对应的 **`M1_ai_eval_application.json`（A）、`M2_b2b_saas_midplatform.json`（B）、`M3_ai_native_c_builder.json`（C）**
   - `ref_docs/research/面试方法/面试方法整合版.md`
2. 编写/更新 `interview_base/` 下的 `A_intro.json`、`B_intro.json`、`C_intro.json`、`hooks_bank.json`、`defense_cards.json` 与 `manifest.json`：
   - **简历母版 1:1 对齐铁律**：每类画像的自我介绍选材、讲述先后顺序与量化数字必须**直接以对应 `M1 / M2 / M3` 简历母版 JSON 的首屏主线为基准**（简历从上往下排第几、写了哪些数字，自我介绍就按对应顺序与口径讲，严禁讲简历里未写的孤立数字或与简历阅读动线相反），方便面试官拿着简历边看边听、顺势深挖；
   - **口语化铁律**：四段式骨架（定位 → 1–3 个钩子 → 能力与 `Insight` 沉淀 → 契合与话语权交接），每段钩子 ≤ 4 句大白话，严禁书面报告腔与中英括号注音，严禁空泛形容词（`综合型产品经理 / 沟通能力强 / 抗压能力强`），2 分钟与 3 分钟版结尾须自然交出话语权；
   - **事实与脱敏铁律**：所有数字 100% 源自 `work_facts.md` / `guardrails.md`（严禁把大盘 GMV/DAU 冒充个人增量，严禁触碰 `needs_proof`），严禁出现 22 项脱敏客户/高校实名与未实操 `Forbidden` 词；
   - **人工手改保护**：严禁覆盖 `custom_intros.json`；若用户说明「保留现有钩子库」，跳过覆盖 `hooks_bank.json`。
3. 运行确定性门禁校验（退出码必须为 `0`）：
   ```powershell
   .\resume_studio\.venv\Scripts\python.exe .\resume_studio\scripts\audit_interview.py `
     --base-dir .\resume_studio\02_career_base\interview_base `
     --strict --json-result
   ```

---

## 三、模式 B：`面试准备 <job_id> [--round 一面|二面|三面]`（考前 10 分钟微调）

1. **收集本岗上下文（省 Token，不扫描整个 `_extracted/`）**：
   - 确定或创建归档目录 `resume_studio/04_outputs/<YYYYMMDD>_<公司>_<岗位>_<job_id前8位>/`；
   - 若目录内尚无 `jd_snapshot.json`，运行：
     ```powershell
     .\resume_studio\.venv\Scripts\python.exe .\resume_studio\scripts\fetch_job.py <job_id> --out "<输出目录>\jd_snapshot.json"
     ```
   - 调用 `score_resume_match.py --gap-brief <job_id> --out "<输出目录>"`（若尚未生成），获取本岗主副画像（`A/B/C` + `hybrid`）、V3.2.2 `greeting_keywords`（JD 原文高价值词）与 `forbidden_hits`；
   - 读取对应画像的 `interview_base/<A|B|C>_intro.json`、`hooks_bank.json`、`guardrails.md`；若目录内存在 `tailored_experience.json`，一并读取确保口述项目与已投简历 100% 一致。
2. **锁定 80% 母版口语骨架，仅做 3 处考前微调**：
   - **钩子排序微调**：最契合本岗 JD 的钩子放第一位（若为 `hybrid` 混合画像或命中 `ai_coding`，按需补充对应钩子）；
   - **第③段能力词替换**：嵌入 2–3 个当前岗位 JD 原文高价值词（严禁写入 `Forbidden` 词）；
   - **第④段业务动机锚定**：结合 `company_intro` 与 JD 业务写具体切入点（禁止“贵司平台好”空话）。
3. **输出 `<输出目录>/interview_prep.md`（固定 5 节）**：
   1. **本岗考前速览卡**（目标公司/岗位、画像与轮次视角、已投简历对齐说明、本岗 JD 高价值词与避坑 `Forbidden` 词）；
   2. **定制口语稿（1 分钟极速版 + 2 分钟标准版）**（标注去空白纯字数与预计时长）；
   3. **4 组脱稿关键词提纲**（直接供考前 2 分钟扫一眼上场）；
   4. **本轮面试官视角提醒**（按一面执行 / 二面总监 / 三面 HR 输出 3 条聚焦点）；
   5. **本岗命中的 Top 2–3 核心钩子三层追问树**（从 `hooks_bank.json` 抽取 `STARI + L1/L2/L3 + 数字口径`）。
4. **运行单岗硬门禁验收（退出码必须为 `0`）**：
   ```powershell
   .\resume_studio\.venv\Scripts\python.exe .\resume_studio\scripts\audit_interview.py `
     --prep-file "<输出目录>\interview_prep.md" `
     --jd-snapshot "<输出目录>\jd_snapshot.json" `
     --strict --json-result
   ```

---

## 四、模式 C：`面试复盘 <job_id>`（面后反哺闭环）

1. 读取用户提供的本场面试追问、卡壳点或反馈；
2. 判定归属到 `hooks_bank.json` 的具体钩子与层级（`L1_why / L2_how / L3_reflect`）或 `defense_cards.json`；
3. 严守 `Master-First` 原则：若用户补充了新确认的真实数字或案例细节，先同步更新 `work_facts.md` / `deep_cases/`，再增量写入 `hooks_bank.json`；
4. 重跑 `audit_interview.py --base-dir .\resume_studio\02_career_base\interview_base --strict --json-result` 确认零污染。
