# 工作台界面走查证据（2026-12-17）

> 来源：`plugin/demo/index.html`（FakeBridge 假数据）经无头 Edge 渲染。
> **不是真实 Zotero 截图**；真实 UI 见上一级目录的 `m2-plugin-*.png`、`m2-queue-*.png`、`m2-add-to-reading-queue.png`。
> 用途：`docs/UI_IMPROVEMENT_PLAN.md` 的现状对照。台账 T0313。

## 环境

- Microsoft Edge 159.0.4402.55（`--headless=new`，独立临时 profile，调试端口 9300–9799 随机）
- Node v24.16.0
- 被测 bundle：`plugin/dist/staging/content/workbench.js`（2026-12-15 构建，与当时的 `plugin/src` 一致）

## 复现

```bash
node probe.mjs 1150 900 w1150      # 1150×900 首屏
node probe.mjs 1150 1300 full1150  # 1150×1300 全内容
node probe.mjs 760 1300 full760    # 760×1300 全内容（<900px 单列）
```

脚本里的 `EDGE`、`DEMO` 是本机绝对路径，换机器要改这两行。输出默认写到系统临时目录 `pl-review/`，不会覆盖本目录。脚本只读：打开页面、切场景、截图、量 DOM，不改项目文件。

## 文件

| 文件 | 内容 |
|---|---|
| `probe.mjs` | 走查脚本：启动无头 Edge，依次切换 5 个 fake 场景，整页截图并量 DOM，最后补一张暗色 |
| `w1150-<场景>.png` | 1150×900 首屏。现状：第四面板"历史与阅读队列"落在首屏外 |
| `full1150-<场景>.png` | 1150×1300 全内容，含 `ready-dark` 暗色 |
| `full760-<场景>.png` | 760×1300 全内容（`@media (max-width: 900px)` 单列堆叠） |
| `w1150-report.json`、`full1150-report.json`、`full760-report.json` | 探针度量：各面板位置与高度、根容器 scrollHeight、选中卡与未选中卡的计算样式、任务卡文本长度、提示条文本 |

场景：`ready`、`candidate`、`compile_failed`、`pending_write`、`empty_issue`，对应 `plugin/src/fixtures` 的 5 个 fake 场景。

## 关键度量（1150×900，ready 场景）

| 项 | 值 |
|---|---|
| 根容器 scrollHeight | 1125（视口高 900，整页滚动） |
| 今日候选面板 | x=16，w=304，h=396 |
| 候选详情面板 | x=332，w=425，h=839（超过可视高度） |
| 任务状态面板 | x=769，w=365，h=440 |
| 历史与阅读队列面板 | x=16，y=954，w=304，h=172（首屏外，右侧两列空白） |
| 选中卡计算样式 | border `rgb(213, 217, 224)`、box-shadow `none`、background `rgb(255, 255, 255)`，与未选中卡相同 |
| 任务卡文本 | 299 字符；最长单块 184 字符（质量证据行） |

真实数据下任务卡的质量证据是数十行原始 JSON（见上一级目录 `m2-plugin-activity-ui.png`），比 fake 场景严重得多。
