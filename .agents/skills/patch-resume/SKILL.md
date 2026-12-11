---
name: patch-resume
description: "V2.9.4 增量复用微调、母版五件套同步与离线匹配路由 Skill：面向母版直投（DIRECT_SEND）与增量微调（PATCH_REUSE），通过 score_resume_match.py 导出轻量 gap_brief.json，仅修改 2-3 条低匹配 Bullet（锁定 ≥70% 原文并在微调时柔性参考简历表达方法）并产出极简 10-15 行 patch_note.md + 破冰招呼语，经 apply_resume_patch.py（硬守近两段 ≥4 条）与 audit_resume.py --gap-brief 底稿友好门禁后自动装配 2–3 页短名 PDF（--max-pages 3，预期节省 65%-90% Token）；同时固化重刷 M1-M3 母版时同步更新 M*_greeting.txt 五件套交付闭环。触发词：微调简历 <job_id>、复用微调 <job_id>、评估岗位匹配、仅生成招呼语 <job_id>、更新母版、重刷母版。"
---

# V2.9.4 增量微调与母版直投工作流（patch-resume）

## 一、四档路由与母版同步总览（先离线算分，再选档位）
| 用户指令 / 场景 | 适用档位 | Token 策略 | 核心产出 |
| :--- | :--- | :--- | :--- |
| **`评估岗位匹配`** | 离线评分看板 | **0 LLM Token** | 运行 `score_resume_match.py`，列出 `DIRECT_SEND / PATCH_REUSE / FULL_TAILOR / SKIP` 排行榜 |
| **`仅生成招呼语 <job_id>`** | 档位 1：`DIRECT_SEND`（高分且缺口 ≤ 1 词） | **省 ~90% Token** | 不改写简历（提示用户直接上传 `M1/M2/M3` 母版 PDF；通用快投亦可在看岗弹窗诊断卡下部直接弹窗复制 `M1–M3` 通用招呼语），仅读 `jd_snapshot.json` 生成定制 `boss_greeting.txt` |
| **`微调简历 <job_id>` / `复用微调 <job_id> [--base <path>]`** | 档位 2：`PATCH_REUSE`（≥65 分且缺口 2-3 词） | **省 ~70% Token** | 仅读 `gap_brief.json` + 选中底稿 JSON + `guardrails.md`，不读长篇 `deep_cases/`，只改 2-3 条，产出 10-15 行 `patch_note.md` |
| **`定制简历 <job_id>`** | 档位 3：`FULL_TAILOR`（50-64 分 / 梦岗 `priority=1`） | 完整 V2.8.1 | 移交 `tailor-resume` Skill 全套定制 + 4 节 `match_analysis.md` |
| **`更新母版 [M1/M2/M3]` / `重刷母版`** | 母版资产全套同步 | 按需重刷 | 同步更新每套母版的 **5 件套**（`.json` + `.md` + `.docx` + `.pdf` + `M*_greeting.txt`）+ `manifest.json` |

---

## 二、模式 A：`评估岗位匹配`（离线零 Token 评估）
```powershell
.\resume_studio\.venv\Scripts\python.exe .\resume_studio\scripts\score_resume_match.py --starred --top 30
```
按结果向用户汇报推荐母版（`M1` / `M2` / `M3` / `NONE`）、路由档位及高优可直投/微调岗位。

---

## 三、模式 B：`仅生成招呼语 <job_id>`（配合母版直投）
1. 确定归档目录 `resume_studio/04_outputs/<YYYYMMDD>_<公司>_<岗位>_<job_id前8位>/`。
2. 运行 `score_resume_match.py --gap-brief <job_id> --out "<输出目录>"`。
3. 读取 `<输出目录>/gap_brief.json` 与 `resume_studio/02_career_base/guardrails.md`：
   - 若命中 **≥ 2 项 Hard Fail**（`C` 级），提示原因并询问是否继续；
   - 否则结合 `best_template` 与 `jd_digest`，按 `tailor-resume` 前 18 字/猎头分流规范生成 `<输出目录>/boss_greeting.txt`。
4. 向用户提示可直接上传推荐的 `M1/M2/M3` 母版 PDF，并附上 `boss_greeting.txt` 话术。

---

## 四、模式 C：`微调简历 <job_id>`（增量 Diff-Patch 4 步闭环）

### Step 1：导出极简差异简报 `gap_brief.json`
```powershell
.\resume_studio\.venv\Scripts\python.exe .\resume_studio\scripts\score_resume_match.py `
  --gap-brief <job_id> `
  [--base "<用户指定底稿JSON路径>"] `
  --out "<输出目录>"
```
- 脚本将自动在 `base_resumes/`（M1/M2/M3）与 `04_outputs/` 已过审历史简历中匹配重合度最高的底稿并导出 `gap_brief.json` 与 `jd_snapshot.json`。
- **上下文读取约束（省 Token 铁律）**：仅读取 `<输出目录>/gap_brief.json`、其指向的 `base_resume_path` 底稿 JSON 与 `resume_studio/02_career_base/guardrails.md`；仅当存在难以填补的 `missing_keywords` 时才读取 `work_facts.md` 对应卡片，**严禁通读全部 `deep_cases/` 或 `_extracted/`**。
- **冷启动兜底**：若 `base_resume_path` 为空（母版库与历史输出均无可用底稿时），提示用户先生成母版或切换 `定制简历 <job_id>`。

### Step 2：仅生成局部 `patch_ops.json`、`boss_greeting.txt` 与 10–15 行 `patch_note.md`
1. **锁定原条红线、底稿骨架优先与柔性表达参考（V2.9.2）**：
   - 默认保留底稿 ≥ 70%–80% 的 Bullet 逐字不动，仅对 `summary`（可选微调，**不强加 1 行全局定位总述**）及 `2–3` 条标注 `PATCH_CANDIDATE` 的低匹配 Bullet 产出替换/增删指令；
   - 若 `gap_brief.json` 的 `work_facts_hints[]` 提供了命中卡片的 **`canonical_draft`（标准底稿）**、**`overview_excerpt`（L1.5 概述）** 与 **`tuning_notes`（微调说明）**，新增/改写条目须以 `canonical_draft` 为骨架（锁定 `≥ 70%–85%` 原文与大白话语义）做局部锚点嵌入；
   - **柔性表达参考边界（V2.9.2）**：仅对上述 `2–3` 条 `PATCH_CANDIDATE` 微调时，可柔性参考 `resume_studio/03_prompts/简历表达方法.md`（同段句式防撞车、PM 高辨识度动词与标点省词法、5 维量化与去黑话对照）；必须**单次隐式润色直出** `patch_ops.json`（不输出多轮草稿），所有数字 100% 源自已核验事实（严禁套用例句补造基线或泄露 `needs_proof`），严禁借润色之名触碰锁定的其余 `70%–80%` 原条；
   - **底稿友好门禁裁决（V2.9.4）**：`audit_resume.py` 默认窗口已放宽至 L1 `45–150 字` / L2 `≤130 字` / Project `≤150 字` / 总字数 `2100`；Hard Fail（含 `MISSING_REQUIRED_EMPLOYER` / `EMPTY_EMPLOYER_BULLETS` / `RECENT_EMPLOYER_TOO_FEW_BULLETS` 时间线与近两段硬拦截）必清零，若新增/复用条目源自定稿 `canonical_draft` 的轻微长度或动词数 Warning，不强迫破坏性改写，仅在 `assemble_resume.py --max-pages 3` 实测超过 3 页时温和压缩；
   - **严禁篡改公司全称、头衔、起止时间与客户脱敏红线**，**必须完整保留全部 5 家雇主（电巢、小鹅通、蜜蜂TV、天宇网络、创科集团），其中最近两份工作（电巢、小鹅通）各自不少于 `4` 条非空工作经历，其余早期 3 家每家至少 `1` 条工作经历（`apply_resume_patch.py` 已硬阻止删除任一公司最后 1 条或将近两段由 ≥ 4 条删破至 < 4 条 Bullet）**，**严禁将未实操 `Forbidden` 词写入正文**，**遵守反抽象冒号前缀、一卡一事（禁 `A 与 B` 双事拼盘）与反生造晦涩词原则**。
2. **`patch_ops.json` 规范 Schema**：
   ```json
   {
     "job_id": "<job_id>",
     "target_role": "<目标岗位名称>",
     "base_resume_path": "<底稿路径>",
     "added_keywords": ["补齐的合法词1", "补齐的合法词2"],
     "ops": [
       {
         "op": "replace_summary",
         "section": "work_experiences",
         "entry_index": 0,
         "new_text": "..."
       },
       {
         "op": "replace_bullet",
         "section": "work_experiences",
         "entry_index": 0,
         "bullet_index": 2,
         "new_text": "**具体产品/动作名**：..."
       }
     ]
   }
   ```
   *(支持 `op`：`replace_summary`、`replace_bullet`、`append_bullet`、`delete_bullet`)*
3. **`patch_note.md` 极简格式（严格 10–15 行，不生成 4 节长篇 `match_analysis.md`）**：
   ```markdown
   # 增量微调记录（V2.9 Patch）
   - **目标岗位**：<公司> - <岗位> (`<job_id>`) | **评分**：<score>分 (<grade>级 / <best_template>)
   - **复用底稿**：`<base_resume_path>`（原条锁定率：<locked_ratio>）
   - **补齐核心词**：<missing_keywords 中本次补齐项>
   - **隔离 Forbidden 词**：<forbidden_keywords 或 无>
   - **本次修改条目**：
     1. `<location>`：<一句话说明改动原因与替换锚点>
     2. `<location>`：...
   - **门禁与导出**：`audit_resume.py` exit=<0> | PDF <2> 页 | ATS=<ok>
   ```

### Step 3：确定性合并与 `--gap-brief` 硬门禁审计
```powershell
.\resume_studio\.venv\Scripts\python.exe .\resume_studio\scripts\apply_resume_patch.py `
  --base "<base_resume_path>" `
  --ops "<输出目录>\patch_ops.json" `
  --out-dir "<输出目录>" `
  --json-result

.\resume_studio\.venv\Scripts\python.exe .\resume_studio\scripts\audit_resume.py `
  --input "<输出目录>\tailored_experience.json" `
  --gap-brief "<输出目录>\gap_brief.json" `
  --focus-highlights ".\resume_studio\02_career_base\focus_highlights.md" `
  --greeting "<输出目录>\boss_greeting.txt" `
  --json-result
```
*(若 `is_headhunter_hint` 为 `true`，追加 `--is-headhunter`；若退出码为 `2`，仅重修报错的 `ops` 条目后重跑，锁定其余条款不变。)*

### Step 4：静默导出 2–3 页短名 PDF 与收尾汇报
```powershell
.\resume_studio\.venv\Scripts\python.exe .\resume_studio\scripts\assemble_resume.py `
  --input "<输出目录>\tailored_experience.json" `
  --template ".\resume_studio\03_prompts\resume_template.docx" `
  --output-dir "<输出目录>" `
  --company "<公司>" `
  --role "<岗位>" `
  --verify-keywords "<Core Anchor 逗号列表>" `
  --max-pages 3 --strict-ats --json-result
```
*(2 页优先、3 页合法交付：实测 `page_count <= 2` 直接交付；实测 `page_count == 3` 合法放行并提示可手动微调 `.docx` 缩为 2 页；仅 `> 3` 页启动不破前两段 ≥ 4 条底线的温和压缩。)* 更新 `patch_note.md` 最后一行的门禁与 PDF 实测结果，向用户汇报复用底稿来源、锁定率、改动摘要、PDF 链接与 `boss_greeting.txt`。

---

## 五、模式 D：`更新母版` / `重刷母版 [M1/M2/M3]`（母版 5 件套同步闭环）

每套通用母版（`M1` / `M2` / `M3`）落盘于 `resume_studio/02_career_base/base_resumes/`，标准交付物统一为 **5 件套**：`.json` + `.md` + `.docx` + `.pdf` + **`M*_greeting.txt`**。

1. **生成/更新母版简历与同步通用打招呼话术**：
   - 基于最新版 `focus_highlights.md`、`work_facts.md`、`guardrails.md`（必须保留全部 5 家雇主，且最近两份工作电巢、小鹅通各 **≥ 4 条**、早期 3 家各 **≥ 1 条**非空 Bullet）与 `简历表达方法.md` 更新目标母版的 `.json` 与 `.md`；
   - **默认同步刷新对应的 `M*_greeting.txt`**：提炼刚生成的新版母版 Top 2 硬成果与赛道锚点，按 4 区块（`【风格 A：业务成果直给版】`、`【风格 B：专业简练破冰版】`、`【风格 C：猎头硬指标快筛版】`、`【BOSS 关键词标签参考】`）重写 `M*_greeting.txt`（零占位符、前 18 字禁寒暄、0 脱敏客户名/未实操词泄露）；
   - **人工手改保护**：若用户在指令中明确说明**「保留现有招呼语」**，则跳过覆盖对应的 `M*_greeting.txt`。
2. **联合硬门禁校验（必须同时传入 `--greeting`）**：
   ```powershell
   .\resume_studio\.venv\Scripts\python.exe .\resume_studio\scripts\audit_resume.py `
     --input ".\resume_studio\02_career_base\base_resumes\<M*_*.json>" `
     --greeting ".\resume_studio\02_career_base\base_resumes\<M*_greeting.txt>" `
     --focus-highlights ".\resume_studio\02_career_base\focus_highlights.md" `
     --json-result
   ```
3. **串行装配 2–3 页母版 PDF、更新 `manifest.json` 并跑离线回测**：
   - 串行调用 `assemble_resume.py --max-pages 3 --strict-ats --json-result`（严禁并发 Word COM）生成 `.docx` / `.pdf`（2 页优先，3 页合法放行）；
   - 同步更新 `base_resumes/manifest.json`（含 `char_count`、`page_count`、`core_anchors` 与 `greeting_path`），并运行 `score_resume_match.py --starred` 核对新母版路由与匹配分布。
