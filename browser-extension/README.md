# BOSS 岗位匹配助手（Edge / Chrome 本地 MV3 侧边栏插件）

零构建、零第三方依赖的本地浏览器扩展：在逛 BOSS 直聘网页时，自动只读提取当前岗位的标题、公司、行业、技能标签与完整 JD，调用本机 `http://127.0.0.1:8765/api/score-adhoc` 实时计算 `M1/M2/M3` 匹配度并在原生 Side Panel 展示诊断卡与母版招呼语。

## 特点与合规边界
- **Edge / Chrome 100% 通用**（基于 Chromium Manifest V3 + 原生 `sidePanel` API）。
- **零 DOM 污染 / 零额外请求**：不往 BOSS 网页插入任何浮窗节点，不发送任何额外抓包请求，只读当前肉眼可见的 DOM。
- **算法唯一真相源**：全部评分、领域识别与话术直接来自本机 `job_viewer.py` 服务，母版重刷后自动同步。

## 30 秒安装步骤

### 1. 启动本地评分服务（保持终端运行）
```powershell
cd D:\Antigravity_Project\Boss_Project
.\boss-zhipin-scraper\.venv\Scripts\python.exe .\boss-zhipin-scraper\scripts\job_viewer.py --no-open
```
> 若你本来就开着本地看岗页面（`http://127.0.0.1:8765`），无需重复启动。

### 2. 在 Edge 或 Chrome 中加载插件
- **Edge**：地址栏打开 `edge://extensions/` → 打开左下角 **「开发人员模式」** → 点击 **「加载解压缩的扩展」** → 选择本目录 `D:\Antigravity_Project\Boss_Project\browser-extension`。
- **Chrome**：地址栏打开 `chrome://extensions/` → 打开右上角 **「开发者模式」** → 点击 **「加载已解压的扩展程序」** → 选择本目录 `D:\Antigravity_Project\Boss_Project\browser-extension`。

## 使用方式
1. 点击浏览器右上角插件图标（建议固定到工具栏），打开右侧原生 **侧边栏**。
2. 正常浏览 BOSS 直聘（推荐页 / 搜索双栏页 / 职位详情页），鼠标点选不同岗位卡片后，侧边栏与插件图标分数徽章将在 1 秒内自动刷新。
3. 在猎聘、脉脉、微信网页版等**任意非 BOSS 页面**：选中一段 JD 文本 → 右键点击 **「评估选中 JD（BOSS 匹配引擎）」**，或在侧边栏底部展开「手动粘贴 JD 速评」。
