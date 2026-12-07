# AI 求职自动化工作台（BOSS Job Studio）

面向个人求职场景的本地优先自动化系统：基于本机已登录 Chrome/Edge CDP 被动采集 BOSS 直聘公开岗位数据，提供模块化本地 Web 数据浏览器（多批次合并、字段级变更 Diff、四维岗位有效性研判、业务领域自动识别与人工标注管理），并结合物理隔离的简历定制工作台与双 Skill 规范流实现「JD 抓取 → 事实库匹配 → 代码级硬门禁质检 → Word/PDF 装配 → 浏览器回看话术与面试稿」全链路本地闭环。

> **隐私安全与数据隔离说明**：本公开仓库仅包含程序代码、Skill 规范、单元测试与脱敏示例；个人原始工作素材（`resume_studio/01_raw_materials/`）、个人经历事实库（`02_career_base/`）、个人简历 Word 模板（`03_prompts/resume_template.docx`）、定制简历产物（`04_outputs/`）以及抓取数据与个人标注（`~/.boss-zhipin-scraper/`）均已通过 [.gitignore](.gitignore) 彻底隔离在本地，不会上传至 GitHub。

---

## 核心模块与目录结构

```text
Boss_Project/
├── boss-zhipin-scraper/          # 岗位采集与本地只读 Web 数据浏览器（纯 Python 标准库 + 原生 ES Modules）
│   ├── scripts/
│   │   ├── boss_cdp_raw.py       # Chrome/Edge CDP 被动抓取（支持 --district 行政区、--merge、--prefer-new、--refresh-details）
│   │   ├── job_summary.py        # Markdown 求职分析摘要生成器
│   │   ├── job_viewer.py         # 本地数据浏览器兼容入口 Facade（默认 http://127.0.0.1:8765）
│   │   └── viewer/               # 模块化子包（constants/outputs/annotations/signals/domains/dataset/server + web/ 静态前端）
│   ├── data/city_codes.json      # 全国城市静态码表
│   └── tests/                    # 全 mock 单元测试（185 项）
├── resume_studio/                # 物理隔离的 AI 简历定制与装配工作台（独立 pyproject.toml / .venv）
│   ├── scripts/
│   │   ├── extract_materials.py  # 历史素材增量抽取（L3 纯文本镜像与索引）
│   │   ├── fetch_job.py          # 离线拉取本地岗位 JD、防注入清洗与猎头识别
│   │   ├── audit_resume.py       # 确定性代码级硬门禁（数字边界、Safe-to-Echo 命中率、招呼语校验）
│   │   └── assemble_resume.py    # Word 模板注入、Word COM 静默导 PDF 与 PyMuPDF ATS 文本层校验
│   ├── 03_prompts/tailor_prompt.md
│   └── tests/                    # 简历工作台单元测试（27 项）
├── .agents/skills/               # AI 工作区双 Skill 规范（build-career-facts / tailor-resume）
└── filter_jobs.py                # 命令行二次筛选与 CSV 导出工具
```

---

## 主要特性

1. **合规被动采集（`boss-zhipin-scraper`）**
   - 连接用户本人已登录的隔离 Chrome/Edge CDP 调试端口被动监听页面自身请求，不破解加密、不绕过验证码；
   - 支持跨轮 `is_new` 对比、`--company` 过滤、`--district` 多行政区解析、多批次合并以及选中岗位定点增量刷新。
2. **本地模块化 Web 数据浏览器（V2.6 / V2.7）**
   - 零外部重依赖（Python 标准库 `ThreadingHTTPServer` + 原生 CSS + 原生 ES Modules JS，全部使用 `textContent` 防 XSS）；
   - **多批次合并池与字段 Diff**：跨关键词/跨条件按 `job_id` 去重合并，识别 `ADDED / UPDATED / CLOSED`；
   - **四维岗位有效性研判**：活跃度、主体真实度、JD 信息密度/跨公司 12-gram 查重、薪酬透明度评分及红旗封顶；
   - **业务领域自动识别与筛选**：完整映射 BOSS 官方 14 大类行业并结合 `title / boss_name / skills / jd` 加权打标（支持多选筛选、悬停看命中依据与 CSV 导出）；
   - **标注与简历产物联动**：独立持久化标星、优先级（1/2/3 + 批量设置）、处理状态与备注；自动索引 `resume_studio/04_outputs/`，支持在弹窗查看打招呼话术、匹配分析与面试 STAR 逐字稿，并一键前台打开本地产物目录。
3. **硬门禁驱动的简历定制工作台（`resume_studio`）**
   - L1/L2/L3 分层个人知识库体系；
   - 前置确定性代码审计（`audit_resume.py`）+ 固定排版模板装配 + `pymupdf` PDF ATS 文本层回抽校验（`assemble_resume.py`）。

---

## 快速上手

### 1. 启动岗位抓取与本地数据浏览器

```powershell
cd boss-zhipin-scraper
uv sync --locked

# 启动本地数据浏览器（默认监听 http://127.0.0.1:8765）
.\.venv\Scripts\python.exe scripts\job_viewer.py

# 运行抓岗与浏览器单元测试
.\.venv\Scripts\python.exe -m unittest tests.test_chrome_setup tests.test_job_summary tests.test_job_viewer
```

### 2. 初始化个人简历定制工作台

1. 安装依赖（独立 `.venv`）：
   ```powershell
   cd resume_studio
   uv sync --locked
   .\.venv\Scripts\python.exe -m unittest discover -s tests
   ```
2. 按需准备你自己的本地私有文件（均已被 `.gitignore` 排除，仅保存在本机）：
   - 将个人历史工作文档（`.md` / `.docx` / `.pptx` / `.pdf`）放入 `resume_studio/01_raw_materials/`；
   - 运行 `extract_materials.py` 并通过 `.agents/skills/build-career-facts/` 生成你的个人 `02_career_base/work_facts.md` 与 `guardrails.md`；
   - 将你自己的个人简历 Word 模板放入 `resume_studio/03_prompts/resume_template.docx`。

### 3. 命令行二次筛岗（可选）

```powershell
.\boss-zhipin-scraper\.venv\Scripts\python.exe filter_jobs.py --jobs <boss_jobs.json> --details <boss_details.json> --min-salary 25 --districts 南山,宝安 --max-active 3日内活跃 --min-tier B --sort-by-signal
```

---

## 合规与开源致谢

- **合规声明**：本工具仅限个人求职信息整理与本地分析使用，禁止用于大规模商业爬虫、绕过平台安全校验或伪造虚假简历信息。
- **上游致谢**：抓岗底层与摘要脚手架基于 [eatmoreduck/boss-zhipin-scraper](https://github.com/eatmoreduck/boss-zhipin-scraper)（MIT License）进行二次开发与全链路扩展。
- **开源协议**：本项目遵循 [MIT License](LICENSE)。
