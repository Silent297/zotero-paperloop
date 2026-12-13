# PaperLoop M2 · 接手交接

> 交接日期 2026-12-12（Asia/Shanghai）  
> 项目根 `C:\Users\35150\Desktop\Agentic Coding\zotero-daily-paper`  
> 实现基线 `056779d`（`main`，交接前工作区干净，无 Git 远程）
>
> 2026-12-12 22:00 更新：T0252 已完成 Reader 实机复核并关闭 gate 探针；T0253 已接通 `serve` 入口并完成真实隔离 daemon flush；T0254 补齐租约 fencing、预算硬上限与中途取消；T0255 把版本 stale 与 OpenAlex 接入常规 tick。

## 接手时点

T0251 已结项（原结项事件 `E0656`），DSH 的 M2 目标已完成。历史验收结论为 **M2 Go（附条件）**，每日调度仍关闭。接手时先读本页、[项目断点](../_progress.md)和[总验收](../integration/M2_FINAL_ACCEPTANCE.md)，再按收到的新指令认领工作。预翻译阶段的上一版交接保留在 `git show 82544b5:docs/HANDOFF_M2.md`。

| 已有证据 | 核对结果 |
|---|---|
| [真实单节翻译](../integration/evidence/m2-arxiv-section-result.json) | arXiv `2612.17347` 引言 7/7 段，7,081 token，翻译 63.04 秒，双 checker 通过。产物状态 `degraded`。 |
| [真实整篇翻译](../integration/evidence/m2-arxiv-full-result.json) · [渲染页](../integration/evidence/m2-arxiv-full-page3.png) | 21→30 页，83 段 `\zh`，13/13 个 `\zhcap`，双 checker 通过。正文 70,909 token，标题 12,317 token，构建约 856 秒。 |
| [隔离写回](../integration/evidence/m2-pipeline-result.json) · [重放](../integration/evidence/m2-replay-check.json) | Job `job-01c584d7cefc44f091875fe53551a278` 到达 `ready`。父条目 `I66KY99J`（ID `5`），原文 `QI3K8R9B`（ID `6`），双语 `QQ9CVS8I`（ID `7`），导航 note `8VRN3PPT`。重放两次，子项保持 3 个，两份 PDF 均为 `reused/exists`。 |
| [插件读取](../integration/evidence/plugin-gate-report.json) · [0.G 验收](../integration/M2_ACCEPTANCE.md) | 真实 FileBridge 读到 `ready` Job，两个阅读器调用均返回成功并记录 `openedKeys`。`readerTabs` 为空是内部探测限制，已由下一行的实机截图解释。 |
| [Reader 实机复核](../integration/evidence/m2-reader-verification.json) · [双语页](../integration/evidence/m2-reader-bilingual-page9.png) · [原版页](../integration/evidence/m2-reader-original-page1.png) | 双语 `QQ9CVS8I`（30 页，9/30，中文对照）真实渲染；用户确认只需单个双语对照标签，不要求双标签；原版 `QI3K8R9B`（21 页，1/21）也已单独验证。Zotero 10 复用单个 Reader 标签，符合要求；gate 探针已关闭并重启验证无自动打开。 |
| [调度与 flush](../integration/evidence/m2-scheduler-result.json) · [恢复](../integration/evidence/m2-recovery-result.json) | 同日 tick 和停机补跑使用合成来源。隔离库中的 `pending_write` 复用测试 Job 通过真实 `LibraryWriter` 到达 `ready`。checkpoint、重试上限和阶段边界超时用离线注入阶段验证。 |
| [常规 Worker 入口](../integration/evidence/m2-runtime-result.json) · [真实 flush](../integration/evidence/m2-runtime-real-flush.json) | 新增 `serve` 守护循环（Bridge 轮询 + tick + flush）、单实例锁、状态 JSON/JSONL；离线验证同日重启重放、停机补跑、锁冲突退出码 3、ACK 崩溃重放（外部写仍为 1 次）与 profile/server 作用域拒绝；并已在隔离实例完成真实 daemon flush：`job-schedule-flush-1` → `ready`，复用 `I66KY99J` 与附件 6/7，回读 3 个子项，默认库未变。 |
| [租约与预算](../integration/evidence/m2-budget-result.json) | 租约 fencing：过期/易主 owner 的 `update_job` 与 checkpoint 被拒，写入完成后也不能标记 ready；token 12>10、cost 1.1>1、turn 超限均 failed；handler 中途取消与 builder 提前取消。均用合成 handler，未触真实网关。 |
| [版本与多源常规入口](../integration/evidence/m2-version-result.json) | 新日 tick 用本次多源记录做版本检查；ready 双语 v1 遇 v2 → Job `degraded`、artifact `stale`；`serve --openalex-json` 读回 arXiv+OpenAlex 两源。 |
| [多源](../integration/evidence/m2-multi-source-result.json) · [历史与反馈](../integration/evidence/m2-history-result.json) | OpenAlex 实际抓取 5 条。跨源合并和 v1→v2 失效为合成场景。历史从已有 Worker ledger 回读，反馈应用在画像副本上演练，只变更版本和归因记录。 |

其余证据见[证据索引](../integration/evidence/README.md)。[M2 计划](M2_PLAN.md)和[就绪审计](../integration/M2_READINESS.md)保留过程记录，其中较早的未完成项以本页的交接核对为准。

## 本机现场与边界

- 默认库 `C:\Users\35150\Zotero\zotero.sqlite` 只用文件元数据核对，禁止连接。交接核对为 `42,762,240` bytes，mtime `2026-12-09T23:31:16.682264+08:00`，与基线一致。
- 写入范围默认限 `integration/zotero-m1/data`；T0252 经用户单独授权关闭了隔离 profile 的 gate 探针并回写证据/文档。隔离 profile 位于 `integration/zotero-m1/profile`，验收记录的 Server-ID 为 `GQ8niRhtqV07`。交接时观察到 Zotero 主进程带 M1 profile 和 `-no-remote`；2026-12-12 复核后 `extensions.zotero.paperloop.gate.enabled=false`，重启确认不再自动打开附件。每次续作先重新核对进程和实例身份，Zotero 对话框由用户处理。
- `worker/validation/m2-pipeline/` 中的 Worker ledger、结果和 FileBridge 快照仍在本机。`worker/validation/m2-arxiv-scaffold/arxiv2612/src/` 是原始 TeX，`worker/validation/m2-arxiv-full/arxiv2612-full/build/main.pdf` 是本机双语 PDF。交接时确认这些目录下的关键文件、隔离数据库和 `plugin/dist/paperloop-0.0.0.xpi` 存在。这些本地产物被 Git 忽略，换电脑时只靠仓库可取得脱敏证据，需另行准备运行数据。
- 通过显式路径使用只读 skill `C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex`。真实翻译只使用环境提供的 `PAPERLOOP_TRANSLATOR_URL`、`PAPERLOOP_TRANSLATOR_MODEL` 和按需配置的 `PAPERLOOP_TRANSLATOR_KEY`。交接 shell 中三个变量均未配置。Codex CLI 曾实测超时或 MCP 启动失败，历史诊断见[失败记录](../integration/evidence/m2-codex-translator-attempt.json)。密钥不进文件、证据、日志或台账。
- 续作仍由一位 Agent 串行负责。每日定时须获得用户单独授权。用当前文件、进程和测试结果更新结论，保留失败证据并注明替身覆盖范围。

## 代码入口

| 入口 | 用于 |
|---|---|
| [Worker CLI](../worker/paperloop_worker/__main__.py) · [日刊生成](../worker/paperloop_worker/daily_issue.py) | `daily-issue`、`poll`、fixtures 校验和隔离 smoke。 |
| [Bridge](../worker/paperloop_worker/bridge.py) · [Scheduler](../worker/paperloop_worker/scheduler.py) | 命令、ACK、事件和快照。`Scheduler.tick` 为单次调用，真实写回需要注入 `flush`。 |
| [JobRunner](../worker/paperloop_worker/job_runner.py) · [Ledger](../worker/paperloop_worker/ledger.py) | Job 状态、阶段、租约、checkpoint 和 SQLite 迁移。 |
| [构建适配器](../worker/paperloop_worker/paper_bilingual.py) · [网关翻译](../worker/paperloop_worker/http_translator.py) · [写库链路](../worker/paperloop_worker/pipeline.py) | TeX、双 checker、PDF 产物、`ResultPackage` 和隔离库写回。Zotero local API 回传键，验收另外回读本机数字 ID。 |
| [插件 FileBridge](../plugin/src/bridge/fileBridge.ts) · [隔离探针](../plugin/src/spike/gate.ts) | Zotero Windows 文件 API 需要原生反斜杠。统一使用 FileBridge 的路径拼接；隔离实验使用 `extensions.zotero.paperloop.*` 预置。 |
| [多源与 stale](../worker/paperloop_worker/multi_source.py) · [历史和反馈](../worker/paperloop_worker/history.py) | OpenAlex、来源合并、版本比较及失效。历史读取原快照，阅读队列使用独立表，画像更新由显式调用触发。 |

## 接手首轮

在项目根执行下列步骤。前三组检查使用本地 fixture 或测试数据，无需启动 Zotero 或调用网关。

```powershell
git status --short
git log -5 --oneline
python -B -m unittest discover -s worker/tests
python -B -m worker.paperloop_worker validate-fixtures
Push-Location plugin
try { npm test } finally { Pop-Location }
$db = Get-Item -LiteralPath "$env:USERPROFILE/Zotero/zotero.sqlite"
$db | Select-Object Length, LastWriteTimeUtc
```

基线为 Worker **190/190**、fixtures **9/9**、插件 **117/117**。若 Worker 出现新建临时目录后 `WinError 5` 或 SQLite `unable to open database file`，先定位 Windows 沙箱权限；初次交接曾遇到这种环境问题。之后按需查阅[总验收](../integration/M2_FINAL_ACCEPTANCE.md)的隔离复现入口。部分 `worker/tools/m2_*` 脚本会更改验证 ledger、隔离库、插件配置或证据输出，复跑前先读脚本并保全已有产物。尤其是 [gate 采集脚本](../worker/tools/m2_gate_capture.py)，退出码为 0 只代表读到并归档报告，检查其中的 `jobFound`、两条角色及对应附件 ID 后再判断结果。

## 下一阶段优先复核

1. ~~隔离实机可用性~~ **已完成（2026-12-12，T0252）**：用户确认只需打开一个双语对照标签，不要求两个标签页；双语 9/30 截图确认，原版 1/21 也已单独验证。附件 ID 6/`QI3K8R9B` 与 7/`QQ9CVS8I`。Zotero 10 复用单个 Reader 标签，符合要求；gate 探针已关闭，重启无自动打开。证据见 [m2-reader-verification.json](../integration/evidence/m2-reader-verification.json)。
2. **常规运行入口（2026-12-12 已接通 `serve`）**：守护循环、单实例锁、状态/JSONL 日志、同日重启重放、停机补跑、ACK 未落盘重放与作用域拒绝均已验证（`m2-runtime-result.json`）。`--enable-schedule` 才抓取，默认关闭。已在隔离实例用 `--flush-pipeline` 完成真实 daemon flush：`job-schedule-flush-1` → `ready`，复用 `I66KY99J` 与附件 6/7，回读子项 3 个，默认库未变（`m2-runtime-real-flush.json`）；插件端仍走 FileBridge 命令队列。
3. **并发恢复及预算（2026-12-12 已补离线）**：租约 fencing 覆盖 Job 状态与 checkpoint，过期/易主 owner 无法提交，写入完成后也不能标记 ready；`max_tokens`/`max_cost`/`max_turns` 累计在 `job.cost` 并在阶段边界硬截断；handler 可轮询 `StageContext`，builder 在 section 边界检查取消。证据见 `m2-budget-result.json`。真实 translator 的 token/成本数据与单次阻塞 HTTP 调用内取消仍未实测。
4. **来源版本与用户入口（2026-12-13 部分完成）**：Scheduler 在新日 tick 用本次多源记录做版本检查；`serve` 支持 `--openalex` / `--openalex-json`，默认仍单源；构建构件记录 `sourceVersion`/`sourceUpdated`，v1→v2 使 Job `degraded`、双语 artifact `stale`（`m2-version-result.json`）。插件新增历史/阅读队列只读面板与 Job 评分按钮（`feedback.submit`，`appliedToProfile=false`），Snapshot 可选 `queues`；Worker 213/213、插件 119/119。真实 Zotero 截图仍被阻塞：Browser Console 报 `chrome://paperloop/content/locale/zh-CN/paperloop.ftl` 缺失，改为根 `locale/` 重建后 Tools 菜单仍无入口；spike 用原生路径可写并报告 tab/window，但 cleanup 后不可见。旧 XPI 已恢复（`m2-plugin-activity.json`）。

### 可直接发给接手 Agent

> 接手 PaperLoop，工作目录为 `C:\Users\35150\Desktop\Agentic Coding\zotero-daily-paper`。先完整读 `docs/HANDOFF_M2.md`、`_progress.md` 和 `integration/M2_FINAL_ACCEPTANCE.md`，只读核对 Git、隔离环境和现有证据，按交接中的首轮命令复测。T0251 是历史结项，T0252（Reader 实机复核与 gate 探针关闭）已结项，后续工作按我的新指令登记。仍由主 Agent 串行执行，只允许写 `integration/zotero-m1/data`，禁止连接默认库、修改外部 `paper-bilingual-tex` 或记录密钥。每日调度保持关闭，真实验收以可复核证据为准。
