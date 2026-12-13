# PaperLoop · 接手交接（M2 之后）

> 交接日期 2026-12-13 09:10（Asia/Shanghai）
> 项目根 `C:\Users\35150\Desktop\Agentic Coding\zotero-daily-paper`
> 实现基线 `e3a524f`（`main`，工作区干净，无 Git 远程）
> 历史结项 T0251；本轮 T0252–T0262 已完成

## 接手时点

T0251 是历史结项（原结项事件 `E0656`），M2 总验收仍为 **Go（附条件）**。此后 T0252–T0262 在旧交接基础上补齐了 Reader 实机、常驻 Worker 入口、租约/预算、版本 stale、插件活动面板和阅读队列操作。

接手顺序：

1. 读本页、[项目断点](../_progress.md)、[M2 总验收](../integration/M2_FINAL_ACCEPTANCE.md)；
2. 只读核对 Git、隔离实例和证据；
3. 按「接手首轮」复测；
4. 新工作按用户的新指令登记，不要续写 T0251。

## 当前状态

- **Worker**：214/214 单测通过；fixtures 9/9。
- **插件**：120/120 通过（含 typecheck）。
- **XPI**：`plugin/dist/paperloop-0.0.0.xpi`，SHA-256 `4d9b8376…`；隔离 profile 中的同名 XPI 与它一致。
- **隔离 Zotero**：运行中，主窗口 PID `35764`，profile 为 `integration/zotero-m1/profile`，Server-ID `GQ8niRhtqV07`；`extensions.zotero.paperloop.gate.enabled=false`，无 spike prefs。
- **默认库**：只用文件元数据核对，未连接；`42,762,240` bytes，mtime `2026-12-09T23:31:16.682264+08:00`，与基线一致。
- **每日调度**：默认关闭；没有启用系统定时任务。`serve --enable-schedule` 才抓取。
- **翻译网关**：`PAPERLOOP_TRANSLATOR_URL/MODEL/KEY` 当前均未配置；真实翻译证据来自历史运行，不表示新会话可直接复跑。

## 本轮完成（T0252–T0263）

| 任务 | 结果 | 主要证据 |
|---|---|---|
| T0252 Reader/gate | 单双语标签 9/30 真机渲染；原版 1/21 也验证；gate 探针关闭并重启确认无自动打开 | `m2-reader-verification.json`、`m2-reader-bilingual-page9.png`、`m2-reader-original-page1.png` |
| T0253 `serve` 入口 | 守护循环、单实例锁（冲突退出码 3）、状态 JSON/JSONL、同日重放、停机补跑、ACK 崩溃重放、作用域 flush；真实隔离 daemon flush 复用 `I66KY99J` 与附件 6/7 | `m2-runtime-result.json`、`m2-runtime-real-flush.json` |
| T0254 租约/预算/取消 | 过期/易主 owner 不能写 Job/checkpoint（含写入后不能置 ready）；`max_tokens/max_cost/max_turns` 硬截断；handler 轮询取消、builder section 边界取消 | `m2-budget-result.json` |
| T0255 版本/多源 | 新日 tick 做版本检查；ready 双语 v1 遇 v2 → `degraded`/`stale`；`serve --openalex/--openalex-json`；默认仍单源 | `m2-version-result.json` |
| T0260 插件活动面板 | Snapshot 可选 `queues`；历史/阅读队列面板；Job 评分按钮（`feedback.submit`，`appliedToProfile=false`） | `m2-plugin-activity.json` |
| T0261 真实插件 UI | FTL 改为 XPI 根 `locale/` + `insertFTLIfNeeded("paperloop.ftl")`；Tools 菜单、工作台、评分按钮、历史/队列面板真机可见 | `m2-plugin-menu.png`、`m2-plugin-activity-ui.png` |
| T0262 阅读队列操作 | 契约/Bridge 新增 `reading.enqueue/dequeue`；候选入队、队列行移出按钮 | `m2-reading-queue.json` |
| T0263 交接文档 | 按当前 HEAD、测试、XPI、现场和剩余断点重写本页 | `docs/HANDOFF_M2.md`、`_progress.md` |

## 已有证据（按主题）

| 主题 | 文件 |
|---|---|
| Reader 实机 | [m2-reader-verification.json](../integration/evidence/m2-reader-verification.json) · [双语页](../integration/evidence/m2-reader-bilingual-page9.png) · [原版页](../integration/evidence/m2-reader-original-page1.png) |
| gate 探针关闭 | [m2-gate-probe-disabled.png](../integration/evidence/m2-gate-probe-disabled.png) |
| 常驻入口/真实 flush | [m2-runtime-result.json](../integration/evidence/m2-runtime-result.json) · [m2-runtime-real-flush.json](../integration/evidence/m2-runtime-real-flush.json) |
| 租约/预算/取消 | [m2-budget-result.json](../integration/evidence/m2-budget-result.json) |
| 版本 stale/多源 | [m2-version-result.json](../integration/evidence/m2-version-result.json) |
| 插件活动面板/真实 UI | [m2-plugin-activity.json](../integration/evidence/m2-plugin-activity.json) · [菜单](../integration/evidence/m2-plugin-menu.png) · [活动面板](../integration/evidence/m2-plugin-activity-ui.png) |
| 阅读队列操作 | [m2-reading-queue.json](../integration/evidence/m2-reading-queue.json) |
| M2 核心历史证据 | [整篇翻译](../integration/evidence/m2-arxiv-full-result.json) · [写回](../integration/evidence/m2-pipeline-result.json) · [重放](../integration/evidence/m2-replay-check.json) · [调度](../integration/evidence/m2-scheduler-result.json) · [恢复](../integration/evidence/m2-recovery-result.json) · [多源](../integration/evidence/m2-multi-source-result.json) · [历史/反馈](../integration/evidence/m2-history-result.json) |

完整索引见[证据 README](../integration/evidence/README.md)。证据快照只含脱敏结果和绝对路径，不含 key/cookie/uploadKey。

## 本机现场与边界

- 默认库 `C:\Users\35150\Zotero\zotero.sqlite` 只用文件元数据核对，**禁止连接**。
- 默认写入范围仍是 `integration/zotero-m1/data`。T0252/T0261 经用户授权修改过隔离 profile 的 gate/spike prefs 和插件 XPI；profile 位于 `integration/zotero-m1/profile`。每次续作先核对进程、窗口和实例身份，Zotero 对话框由用户处理。
- 当前隔离 profile 装的是 `4d9b8376…` XPI（含阅读队列入队/移出）；旧 XPI 备份在 `integration/zotero-m1/data/plugin-backup/`，不要误装回旧版。
- 通过显式路径只读使用 `C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex`。真实翻译只用环境提供的 `PAPERLOOP_TRANSLATOR_*`；密钥不进文件、证据、日志或台账。
- 由一位主 Agent 串行负责；不使用子智能体。每日定时必须另行授权。
- `worker/validation/`、隔离 Zotero profile/data、`plugin/dist/` 被 Git 忽略；换电脑只能取得脱敏证据，运行数据需重建。

## 代码入口

| 入口 | 用途 |
|---|---|
| [Worker CLI](../worker/paperloop_worker/__main__.py) · [runtime.py](../worker/paperloop_worker/runtime.py) | `serve`、`--once`、`--enable-schedule`、`--openalex[-json]`、`--flush-pipeline`、单实例锁、状态/日志 |
| [runtime_flush.py](../worker/paperloop_worker/runtime_flush.py) | 从 pipeline JSON 构造 `(jobId, scope)` flush；profile/server 不匹配即 `scope_mismatch` |
| [scheduler.py](../worker/paperloop_worker/scheduler.py) · [multi_source.py](../worker/paperloop_worker/multi_source.py) | tick、补跑、版本检查、`apply_version_checks`、stale |
| [bridge.py](../worker/paperloop_worker/bridge.py) | 命令/ACK/事件/快照；`reading.enqueue/dequeue` 与 scope-aware flush |
| [job_runner.py](../worker/paperloop_worker/job_runner.py) · [ledger.py](../worker/paperloop_worker/ledger.py) | 租约 fencing、预算、取消、checkpoint、`queues` 快照、迁移 |
| [pipeline.py](../worker/paperloop_worker/pipeline.py) · [paper_bilingual.py](../worker/paperloop_worker/paper_bilingual.py) | 构建阶段、artifact quality/sourceVersion、`BuildCancelled`、writer |
| [插件 controller](../plugin/src/ui/controller.ts) · [workbench](../plugin/src/ui/workbench.ts) | 选择/打开/评分/阅读队列命令、历史/队列面板 |
| [插件 build](../plugin/scripts/build.mjs) · [plugin.ts](../plugin/src/content/plugin.ts) | XPI 打包、FTL 根 `locale/`、菜单注册 |

## 接手首轮

在项目根执行；前三组不需要 Zotero 或网关。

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

当前基线：Worker **214/214**、fixtures **9/9**、插件 **120/120**；默认库 `42,762,240` bytes / `2026-12-09T23:31:16.6822641+08:00`。

若 Worker 在新建临时目录时出现 `WinError 5` 或 SQLite `unable to open database file`，先查 DSH/Windows 沙箱权限；不要改测试逻辑。插件测试需要能 spawn 子进程；受限沙箱下会 `spawn EPERM`。

## 下一阶段优先

1. **阅读队列实机联验**：当前 `reading.enqueue/dequeue` 只在临时 ledger 上验证。需要跑一次「插件提交 → 常驻 Worker poll → Snapshot 刷新」，并补新按钮的真实截图；现有活动面板截图早于 `4d9b8376…` XPI。
2. **真实 translator 预算与取消**：配置 `PAPERLOOP_TRANSLATOR_*` 后验证 token/成本累计与超限；单次阻塞 HTTP 调用内取消仍不可达，当前只能在 handler/section 边界取消。
3. **真实联网 OpenAlex tick**：`--openalex-json` 只证明离线注入；用 `--openalex` 在隔离/临时 ledger 跑一次，核验 issue sources 和状态。
4. **M2 遗留附条件**：租约/预算错误码仍用 `INTERNAL_ERROR`，契约无专门枚举；stale 用 `degraded` 承载；Zotero 数字 ID 仍需写后回读；多源默认仍单源；ctex 文本层仍乱码。详见[总验收 §5](../integration/M2_FINAL_ACCEPTANCE.md)。

## 已知坑

- **FTL 路径**：必须放在 XPI 根 `locale/zh-CN/paperloop.ftl`，用 `insertFTLIfNeeded("paperloop.ftl")` 相对名；旧的 `chrome://paperloop/content/locale/...` 会报 “Missing resource”，菜单入口不出现。
- **XPI 替换**：Zotero 必须完全退出再覆盖 profile 的 `extensions/paperloop@local.xpi`；版本号仍是 `0.0.0`，靠 SHA-256 核对是否新包。装完检查 Tools 菜单与窗口标题。
- **spike 报告**：Windows 路径要用原生反斜杠；否则报告写不进去。spike 的 host 会在 cleanup 后关闭，不能依赖它保留工作台。
- **FileBridge**：Windows 文件 API 需要原生反斜杠，统一走 FileBridge 路径拼接。
- **ctex**：中文在 PDF 文本层是乱码，验证中文要看 CJK 字体 span 或渲染页，不要只看 pypdf 文本。
- **add_captions**：只支持单行 `\caption{`/`\captionof{`；`\caption*`、跨行 caption 会 `unsupported`，产物只能 `degraded`。
- **gate/spike prefs**：复跑探针后必须把 `extensions.zotero.paperloop.gate.enabled` 恢复为 false，否则启动会自动打开历史附件。当前已关闭。
- **`serve --flush-pipeline`**：配置里的 `profile_id`/`server_id` 必须与 `--profile-id/--server-id` 一致，否则返回 `scope_mismatch`；真实写回还要 `--resolve-ids`。
- **调度**：默认关闭；不要在没有用户授权时启用 `--enable-schedule` 或系统定时任务。
- **台账**：任务 ID 可能跳号（如 T0260），以 `_tasklog` 返回值为准；只追加，不改旧行。

## 可直接发给接手 Agent

> 接手 PaperLoop，工作目录为 `C:\Users\35150\Desktop\Agentic Coding\zotero-daily-paper`。先完整读 `docs/HANDOFF_M2.md`、`_progress.md` 和 `integration/M2_FINAL_ACCEPTANCE.md`，只读核对 Git、隔离环境和现有证据，按交接中的首轮命令复测。T0251 是历史结项，T0252–T0262 已结项；后续工作按我的新指令登记。仍由主 Agent 串行执行，默认只允许写 `integration/zotero-m1/data`，禁止连接默认库、修改外部 `paper-bilingual-tex` 或记录密钥。每日调度保持关闭，真实验收以可复核证据为准。
