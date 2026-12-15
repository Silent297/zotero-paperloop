# PaperLoop for Zotero

Zotero 10 内的论文闭环工作台：每日候选 → 用户选择 → `paper-bilingual-tex` 中英对照 PDF → local API 自动写回 → 原文/双语阅读与反馈。

## 当前状态

**M0、M1 门禁已完成，M2 自动化与故障恢复总验收为 Go（附条件）。每日调度已由用户授权并注册（`PaperLoopDaily`，每日 09:00，`integration/paperloop_daily.ps1`）；自动选题与插件内写入已接入，不写默认文库。**

已验证：契约 10/10、Worker 270/270、插件 125/125；真实 arXiv 日报与 `keyword-profile-v1`；自动选题 Job 真实构建并通过插件内写回（`preprint` `HMRHP4LF`、附件 18/19、note 20）与 gate 打开双 PDF；每日任务 `PaperLoopDaily` 实际触发成功（2026-12-15，LastTaskResult 0）并建出当日空 issue；构建失败可按画像换下一篇并通知、网关预算护栏返回 `BUDGET_EXCEEDED`；真实 `paper-bilingual-tex` 整篇 21→30 页双语与双 checker；隔离写回 `I66KY99J` + 双 PDF + 导航 note，重放零新增；Reader 实机确认双语 9/30 正常渲染；插件 FileBridge 真实打开；调度 tick/补跑/flush、恢复、多源、历史均有隔离证据。常规入口 `python -m worker.paperloop_worker serve` 已接通守护循环、单实例锁、重启补跑与 ACK 重放；每日调度需显式 `--enable-schedule`；真实隔离 daemon flush 已在 `job-schedule-flush-1` 上完成（复用 `I66KY99J` 与附件 6/7，回读 3 个子项）。租约 fencing、token/成本/turn 硬上限、`--max-build-tokens`（默认 200000）与中途取消已补；常规 tick 已支持 OpenAlex 定向注入与版本 stale（v1→v2 → degraded/stale）；插件新增历史/阅读队列面板、阅读队列入队/移出与评分反馈，真实 Zotero 菜单/面板已截图验证。详见 [M2 总验收](integration/M2_FINAL_ACCEPTANCE.md) 与 [交接](docs/HANDOFF_M2.md)。

## Worker 运行入口

```powershell
# 默认只轮询 Bridge 命令并 flush pending_write，不开每日调度
python -B -m worker.paperloop_worker serve --root <bridge-root>

# 单次循环（调试/验收）
python -B -m worker.paperloop_worker serve --root <bridge-root> --once

# 显式开启每日调度（需用户授权；联网抓取 arXiv）
python -B -m worker.paperloop_worker serve --root <bridge-root> --enable-schedule --interval 300

# 带真实隔离写回配置时（JSON 形状见 worker/tools/m2_runtime_evidence.py）
python -B -m worker.paperloop_worker serve --root <bridge-root> --flush-pipeline <pipeline.json> --resolve-ids <ids.json>
```

- [调研报告](调研-Zotero每日论文推送插件.md)
- [产品与技术构思](设计构思-Zotero一体化论文工作流.md)
- [三 Agent 分工计划](分工计划-Zotero一体化论文工作流.md)
- [共享契约](contracts/README.md)
- [M0 验收记录](integration/M0_ACCEPTANCE.md)
- [M1 门禁验收](integration/M1_ACCEPTANCE.md)
- [M2 执行规划](docs/M2_PLAN.md)
- [M2 就绪审计](integration/M2_READINESS.md)
- [M2 交接文档](docs/HANDOFF_M2.md)
- [项目断点](_progress.md)

## 目录

- `contracts/`：主 Agent 独占的共享规范；
- `fixtures/`：跨端版本化测试样本；
- `plugin/`：Zotero 插件（主 Agent 串行维护，不使用子智能体）；
- `worker/`：Python Worker（主 Agent 串行维护；历史交付署名保留在证据文件）；
- `integration/`：主 Agent 负责的隔离联调与验收。

## 当前硬边界

Windows + Zotero `10.0.*` + arXiv e-print；真实 `paper-bilingual-tex` 串行执行；不写 `zotero.sqlite`；不把任务队列放 Zotero prefs；不自动翻译全部推荐；不承诺双 PDF 批注自动同步。

## 版本管理

本项目在 `zotero-daily-paper/` 内独立使用 Git，父目录 `Agentic Coding` 仍不是 Git 仓库，也没有改变其它项目。

- 首个基线提交保存源码、契约、fixtures、文档和小型证据快照；
- `.gitignore` 排除 `plugin/node_modules`、构建产物、`worker/validation`、隔离 Zotero profile/data、runtime probe 和桥接运行目录；
- 小型证据复制到 `integration/evidence/` 与 `worker/evidence/`，避免提交敏感或庞大的运行环境；
- `.gitattributes` 统一文本 LF，PowerShell 保持 CRLF；
- 不提交 `.env`、key、cookie、local API 写 key 或 uploadKey。

常用命令：

```powershell
git status
git diff
git log --oneline --decorate
git add -A
git commit -m "docs: ..."
```
