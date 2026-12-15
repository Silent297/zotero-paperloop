# PaperLoop · 接手交接（T0282 之后）

> 交接日期 2026-12-15 08:15（Asia/Shanghai）
> 项目根 `C:\Users\35150\Desktop\Agentic Coding\zotero-daily-paper`
> 基线 `b467681`（`main`，工作区干净，无 Git 远程）
> 历史结项 T0251；接手后 T0252–T0282 已完成。**每日调度已由用户授权并注册**（Windows 任务 `PaperLoopDaily`，每日 09:00）；自动选题已接入。

## 接手时点

M0、M1 门禁已通过，M2 总验收为 **Go（附条件）**。T0276–T0282 把日更闭环真正接上了：

- **T0276**：真实译文进入 Job → `serve --once --flush-pipeline` 两阶段写回 → 插件打开双 PDF；
- **T0277**：只给 arXiv id 就能抓源（`scaffold.ps1`）并整篇构建；tick 按被 tick 的日期取 feed；修 `QUALITY_DEGRADED` 契约、构建重试幂等、caption 内散文跳过、崩溃回收、插件 prefs 前缀五个缺陷；
- **T0278**：`serve` 每轮 reclaim → tick → **build queued Job** → flush；每日入口 `paperloop_daily.ps1`；
- **T0279**：**插件内直接写入**（`writes/<jobId>.json` + `write.complete`），不再需要 Zotero 本地 API 授权弹窗；
- **T0280**：arXiv 抓取 4 次退避 + `Retry-After` + 3.5s 间隔；tick 抓取失败记 `fetchFailed` 且当日不记账；
- **T0281**：注册 Windows 任务 `PaperLoopDaily`（每日 09:00）并跑首轮真实日更（补跑 3 个空 issue；当天 429 后重试建出 12-14 issue）；
- **T0282**：按画像评分自动选题（`--auto-select`），实跑选中 `arxiv:2612.16566`（63/C）建出 Job，重放不重复。

**离“成品”的距离**：主干全线已通且有证据；还差 ① 一次“自动选中→构建→写回→打开”的完整实跑（当前生产 ledger 没有待建 Job）、② 任意论文的鲁棒性（编译失败/多文件结构等）、③ 网关预算护栏、④ 契约与文档收尾。详见「剩余任务」。

接手顺序：

1. 读本页、[项目断点](../_progress.md)、[M2 总验收](../integration/M2_FINAL_ACCEPTANCE.md)；
2. 只读核对 Git、隔离实例、计划任务和证据（不要先启动 Zotero）；
3. 按「接手首轮」复测；
4. 新工作按用户的新指令登记，不要续写 T0251。台账里 T0278 仍为 `in_progress`（已由 T0279/T0281 覆盖，可在确认后结项）。

## 当前状态（2026-12-15 08:15 实测）

- **Worker**：**258/258** 单测通过；fixtures **9/9**。
- **插件**：**124/124** 通过（含 typecheck）。
- **XPI**：`plugin/dist/paperloop-0.0.0.xpi`，SHA-256 `259f816e…`；隔离 profile 中的同名 XPI 与它一致。
- **隔离 Zotero**：当前**已停止**（0 个 zotero 进程）；profile `integration/zotero-m1/profile`，data `integration/zotero-m1/data`，Server-ID `GQ8niRhtqV07`，Zotero 10.0.10。
  - prefs：`extensions.zotero.paperloop.gate.enabled=false`；`autoWrite=true`；`bridge.root` 指向 `integration/zotero-m1/data/paperloop/bridge`。另有一条裸 `paperloop.bridge.root` 旧键（插件不读，可忽略）。
- **每日调度**：Windows 任务 **`PaperLoopDaily`** 已注册，**Ready，尚未运行过**（LastRun 空，NextRun **2026-12-15 09:00**），动作是 `integration\paperloop_daily.ps1`；注册脚本 `integration/register_daily_task.ps1`。
- **生产 run 目录**：`integration/zotero-m1/data/paperloop/`：
  - `ledger.sqlite3`、`bridge/`（`snapshots/latest.json`、`commands/`、`writes/`、`plugin.log`、`scheduler-state.json`）、`build/`、`pipeline.json`、`feeds/`。
  - `scheduler-state.json`：`lastTickLocalDate=2026-12-14`，`lastIssueIds` 覆盖 12-10…12-14。
  - issues：12-11 种子（2 个已评分候选，均已建 Job）、12-10（200 条 **source-only**，无画像评分）、12-11/12/13/14 空 issue。
  - jobs：`arxiv:2612.17336` 一条 `cancelled` + 一条 `ready`（插件写入的条目 `4H68Q67R`，附件 14/15、note 16）。
- **演示用 scratch ledger**：`worker/validation/m2-auto-select/ledger.sqlite3`，含一条 `arxiv:2612.16566` **queued**（`--auto-select --build-max 0` 产生，不会被生产调度捡走）。
- **arXiv 镜像**：数据止于 **2026-12-10**；12-11…12-15 返回 0 条（空 issue 是正确结果）。会间歇 429（`Rate exceeded`），退避已处理。
- **默认库**：只用文件元数据核对，**未连接**。主库 `42,762,240` bytes 未变；mtime 现为 **2026-12-14T09:43:53+08:00**，WAL 为 **0**（12-13 21:32 时为 5,213,960）；12-14 上午之后被正常打开/归档过一次（推测为用户自己的 Zotero），项目最后一次确认（12-14 上午）时仍为 5,213,960。`integration/verify_default_db_unchanged.py` 只比大小，会报 `SIZE_UNCHANGED_REVIEW_TIMESTAMP`。
- **翻译网关**：项目根 `网关.txt`（`.gitignore` 排除）：URL `http://127.0.0.1:3425/v1`、文件里的模型 `group/paper-translation`；实际整篇构建用同网关的 **`ustc/qwen-flash` + `PAPERLOOP_TRANSLATOR_CHUNK=1`**。密钥只进进程环境变量。预算 **$30/3h**，无告警。

## 本轮完成（T0276–T0282）

| 任务 | 结果 | 主要证据 |
|---|---|---|
| T0276 真实日更全链路 | 真实译文进 Job（60 调用 / 30,519 tokens）→ `pending_write` → 两阶段 flush → `ready` → 插件打开附件 6/7；复用 `I66KY99J` 无重复条目 | `m2-daily-real-chain.json`、`worker/tools/m2_daily_real_chain.py` |
| T0277 新论文获取 | 只给 arXiv id：`scaffold.ps1` 抓 e-print → 26→34 页 → 两阶段 flush → 插件打开附件 11/12；新父条目 `4LAAWENN` | `m2-new-paper-chain.json`、`worker/tools/m2_daily_new_paper.py` |
| T0277 工作日 tick | `submittedDate` 窗口取当日 feed；2026-12-10 真实 200 篇、同日重放 `created=false` | `m2-weekday-tick.json`、`worker/tools/m2_weekday_tick.py` |
| T0277 崩溃恢复 | 无租约 `writing` 回收为 `pending_write`；`runtime.step` 每轮调用回收 | `m2-crash-recovery.json` |
| T0278 调度闭环 | `serve` 每轮 reclaim → tick → build → flush；`artifact_per_candidate`；`job.retry` 不重放 `writing`；caption 分块/消毒；`--gateway-file/--tick-date/--zotero-db/--build-max` | `m2-schedule-loop.json`、`worker/paperloop_worker/runtime_build.py` |
| T0279 插件内写入 | `writes/<jobId>.json` + `write.complete`；插件建 `preprint` 条目 `4H68Q67R`（附件 14/15、note 16）并置 Job `ready`，**无本地 API 授权弹窗**；`plugin.log` | `m2-in-plugin-write.json`、`plugin/src/content/writer.ts`、`plog.ts` |
| T0280 arXiv 退避 | 4 次退避（5/15/45s）+ `Retry-After` + 3.5s 间隔；tick 失败记 `fetch_failed` 不记账；真实 12-10 tick 建 200 候选 | `m2-arxiv-retry.json` |
| T0281 每日调度注册 | Windows 任务 `PaperLoopDaily`（每日 09:00，NextRun 2026-12-15 09:00）；首轮真实日更：3 个空 issue + 429 后重试建出 12-14 issue | `m2-daily-run.json`、`integration/register_daily_task.ps1` |
| T0282 画像自动选题 | `--auto-select`：gate/去重/上限；实跑 200 评分候选中选 `arxiv:2612.16566`（63/C）建 Job；重放不重复 | `m2-auto-select.json`、`worker/paperloop_worker/auto_select.py` |

## 已有证据

完整索引见 [integration/evidence/README.md](../integration/evidence/README.md)（76 个文件，索引引用 63 条，0 缺失）。关键文件：

- 日更链路：`m2-daily-real-chain.json`（T0276）、`m2-new-paper-chain.json` / `m2-weekday-tick.json` / `m2-crash-recovery.json`（T0277）
- 调度：`m2-schedule-loop.json`（T0278）、`m2-in-plugin-write.json`（T0279）、`m2-arxiv-retry.json`（T0280）、`m2-daily-run.json`（T0281）、`m2-auto-select.json`（T0282）
- 更早的 M2 证据在 README 表里（阅读队列、OpenAlex、translator、整篇构建等）。

证据快照只含脱敏结果和绝对路径，不含 key/cookie/uploadKey；`网关.txt` 本身不在 Git 中。

## 剩余任务（按优先级）

### P0：把“成品”补完

1. **一次完整的自动日更实跑**（自动选中 → 构建 → 写回 → 打开）。现状：生产 ledger 无 queued Job；`arxiv:2612.16566` 只在 scratch ledger 里 queued 且当时 `--build-max 0`。最快路径（在 `worker/validation/m2-auto-select` 或新 scratch ledger 上加构建）：
   ```powershell
   python -B -m worker.paperloop_worker serve --once --enable-schedule --tick-date 2026-12-10 `
     --root <scratch>/bridge --ledger <scratch>/ledger.sqlite3 `
     --profile worker/validation/m2-profile.json --profile-id live-demo `
     --auto-select --auto-select-max 1 --build-max 1 `
     --flush-pipeline <scratch>/pipeline.json --zotero-db integration/zotero-m1/data/zotero.sqlite `
     --gateway-file 网关.txt --gateway-model ustc/qwen-flash --gateway-chunk 1 `
     --server-id GQ8niRhtqV07
   ```
   约 30 分钟 + 25–40k tokens；注意下一条。
2. **既有 issue 会挡住同日的评分 issue**：issue id 按 (date, profileId) 确定，生产 ledger 的 12-10 已是 source-only（200 条、全未过 gate），同日同 profile 再 tick 只会 `replayed`，不会新建评分 issue，`--auto-select` 只处理本轮 `created`。演示/补跑请用**新 ledger** 或**新 profileId**；真实日期无此问题。
3. **任意论文鲁棒性**：已修 qwen 并段/折行、caption 分块/`\与` 反斜杠、`journalArticle` 字段等；仍可能在编译失败、缺包、多文件结构上落到 `QUALITY_DEGRADED` 让 Job 失败（`_prepare_build` 每次从 `src` 重建是硬要求）。需要“失败降级 / 换下一篇 / 通知”的策略。
4. **网关预算护栏**：无告警、无每轮 token 上限；$30/3h 超限直接 422；建议每轮 `max_tokens` 上限 + 超限跳过或降级，并评估 `group/paper-translation`（大分块 600s 超时）与 `qwen-flash + chunk=1` 的默认组合。

### P1：契约与文档

- 租约/预算错误码仍用 `INTERNAL_ERROR`（契约无专门枚举，需 fixture + 影响分析）。
- `stale` Job 用 `degraded` 承载，契约无 `stale` 状态。
- Zotero 10 local API 不返回 `itemId`；插件内写入已绕开，但 `serve --flush-pipeline` 路径仍靠 `--resolve-ids` 回读（读取库时 Zotero 会锁库，需停机或重试）。
- 多源：`serve` 不带 `--openalex` 仍单源；每日 launcher 未传 `--openalex`（当前日更纯 arXiv）。OpenAlex 读取已有 3 次重试、定向为 `--openalex` 默认。
- ctex 文本层中文乱码：验收看 CJK 字体 span 或渲染页，不看 pypdf 文本。
- [M2_FINAL_ACCEPTANCE.md](../integration/M2_FINAL_ACCEPTANCE.md) §3 测试数（190/117）、§5 多源描述已过时（应更新为 258/124 与插件内写入、自动选题、每日任务）。

### P2：可选 / 长期

- **-jsconsole 插件加载时序**是否上报 Zotero 上游（T0266 未做，需用户决定）。
- **空日报**：镜像无数据的日子会留空 issue；是否在 UI 里弱化展示或跳过入账是产品决定。
- **每日任务的前提**：只在用户登录时运行，需要 Zotero GUI 进程（launcher 会拉起）；如需无人登录/无头运行要另设计。
- **默认库 WAL**：三次误连记录见已知坑；12-14 后 WAL 已归零、主库大小未变；按用户选择保持现状。
- 可选用 `PAPERLOOP_TRANSLATOR_CHUNK=2` 重跑 `group/paper-translation` 对比质量/耗时。

## 本机现场与边界

- 默认库 `C:\Users\35150\Zotero\zotero.sqlite` **只用文件元数据核对，禁止连接**。
- 默认写入范围仍是 `integration/zotero-m1/data`；证据提升到 `integration/evidence` 需另行确认（T0276–T0282 已获授权并已提升）。改 `_progress.md` / 台账前按用户约定登记。
- 翻译网关信息在项目根 `网关.txt`（**已被 `.gitignore` 排除**）；密钥只允许通过进程环境变量传递，**不得**写入文件、证据、日志或台账。
- 通过显式路径只读使用 `C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex`；不要修改技能本体。
- 由一位主 Agent 串行负责；不使用子智能体。每日定时已获授权并已注册（`PaperLoopDaily`）；改动/删除任务前先问用户。
- `worker/validation/`、隔离 Zotero profile/data、`plugin/dist/` 被 Git 忽略；换电脑只能取得脱敏证据，运行数据需重建。

## 接手首轮（在项目根执行）

前三组不需要 Zotero；插件测试需要能 spawn 子进程（受限沙箱会 `spawn EPERM`）。

```powershell
git status --short
git log -10 --oneline
python -B -m unittest discover -s worker/tests            # 期望 258/258
python -B -m worker.paperloop_worker validate-fixtures     # 期望 9/9
Push-Location plugin
try { npm test } finally { Pop-Location }                  # 期望 124/124
$db = Get-Item -LiteralPath "$env:USERPROFILE/Zotero/zotero.sqlite"
$db | Select-Object Length, LastWriteTimeUtc               # 42,762,240（mtime 见下）
```

环境核对（只读）：

```powershell
Get-Process zotero -ErrorAction SilentlyContinue           # 应为空
Get-FileHash plugin/dist/paperloop-0.0.0.xpi -Algorithm SHA256   # 259f816e…
Select-String -Path integration/zotero-m1/profile/prefs.js -Pattern "paperloop.(gate.enabled|autoWrite|bridge.root)"
Get-ScheduledTask -TaskName PaperLoopDaily
Get-ScheduledTaskInfo -TaskName PaperLoopDaily             # 看 LastRun / NextRun
```

当前基线：Worker **258/258**、fixtures **9/9**、插件 **124/124**；默认库 `42,762,240` bytes（本地 mtime `2026-12-14T09:43:53+08:00` = UTC `2026-12-14T01:43:53Z`，WAL 0）。

若 Worker 在新建临时目录时出现 `WinError 5` 或 SQLite `unable to open database file`，先查 DSH/Windows 沙箱权限；不要改测试逻辑。

## 代码入口

| 入口 | 用途 |
|---|---|
| [Worker CLI](../worker/paperloop_worker/__main__.py) · [runtime.py](../worker/paperloop_worker/runtime.py) | `serve`、`--once`、`--enable-schedule`、`--tick-date`、`--build-max`、`--auto-select/--auto-select-max/--auto-select-min-score/--allow-ungated`、`--profile/--profile-id`、`--flush-pipeline`、`--gateway-file/--gateway-model/--gateway-chunk`、`--zotero-db`、`--openalex`（默认定向）、`--openalex-day-dump`、单实例锁、状态/日志 |
| [runtime_build.py](../worker/paperloop_worker/runtime_build.py) | 领取 queued Job → scaffold → 真实翻译 → 写回；发布 `bridge/writes/<jobId>.json` |
| [runtime_flush.py](../worker/paperloop_worker/runtime_flush.py) | `(jobId, scope)` flush；`artifact_per_candidate` 按 candidate 定位产物 |
| [auto_select.py](../worker/paperloop_worker/auto_select.py) | 画像选题策略（gate / 最低分 / 上限 / 已有 Job 去重）；只对本轮新建 issue 生效 |
| [source_arxiv.py](../worker/paperloop_worker/source_arxiv.py) | `fetch_entries_for_day`（`submittedDate` 窗口）、4 次退避 + `Retry-After` + 3.5s 间隔；`ArxivUnavailable` |
| [scheduler.py](../worker/paperloop_worker/scheduler.py) | tick、补跑、`fetchFailed` 不记账、版本检查 |
| [http_translator.py](../worker/paperloop_worker/http_translator.py) | OpenAI-compatible 网关；`read_gateway_file/load_gateway_env`；usage 累计；单段折行合并；caption 分块 |
| [paper_bilingual.py](../worker/paperloop_worker/paper_bilingual.py) | 构建器：caption 区段跳过、签名归一化、标题消毒、`_prepare_build` 从 `src` 重建 |
| [ledger.py](../worker/paperloop_worker/ledger.py) · [bridge.py](../worker/paperloop_worker/bridge.py) | `complete_write`（插件回执→ready）、`candidates_with_jobs`、崩溃回收、`write.complete` 命令 |
| [pipeline.py](../worker/paperloop_worker/pipeline.py) | `artifact_dir_name` / `intent_path_for` / 阶段处理器 / `make_writer` |
| [plugin writer.ts](../plugin/src/content/writer.ts) · [plog.ts](../plugin/src/content/plog.ts) | 插件内建条目/附件/note；写 `plugin.log` |
| [插件 controller](../plugin/src/ui/controller.ts) · [plugin.ts](../plugin/src/content/plugin.ts) | 工作台命令 + 每次 refresh 自动应用写请求；`autoWrite` 无 UI 启动 |
| [paperloop_daily.ps1](../integration/paperloop_daily.ps1) · [register_daily_task.ps1](../integration/register_daily_task.ps1) | 每日一次入口（起隔离 Zotero → `serve --enable-schedule`，默认 `--once`、带 `--profile` 与 `--auto-select`）；注册 Windows 任务 |
| [证据工具](../worker/tools) | `m2_daily_real_chain.py`（build/flush/ids/gate/verify/disarm）、`m2_daily_new_paper.py`、`m2_weekday_tick.py` 等 |

## 已知坑（本轮更新）

- **每日调度已注册**：`PaperLoopDaily` 每天 09:00，`StartWhenAvailable`；只是**尚未运行过**（12-15 09:00 首跑）。改任务前先确认用户意图。
- **画像文件会覆盖 `--profile-id`**：`m2-profile.json` 里的 `profileId`（`live-demo`）优先；scope 不一致时 `select_candidate` 返回 None，自动选题 ACK 全部 rejected。跑 `serve` 时 `--profile-id` 要与画像文件一致。
- **既有 issue 会挡住同日评分 issue**：issue id 按 (date, profileId) 固定；生产 12-10 那条是 source-only（无评分），同日同 profile 再 tick 只会 replayed，不会产生可选题的新 issue。
- **无人值守写入 = 插件内写入**：`paperloop.autoWrite=true` 时主窗口注册即起无 UI 的 WorkbenchController（每 15s refresh）；日志在 `<bridge>/plugin.log`。`LibraryWriter`/本地 HTTP API 仍需要授权弹窗，只在 `--flush-pipeline` 手工路径或旧工具里用到。
- **插件建条目要用 `preprint`**：`journalArticle` 不拥有 `archiveID`/`repository`/`publicationTitle`，`setField` 直接抛错；写入器按类型容错。
- **Zotero 文件 API 只吃原生分隔符**：路径混用 `\` 与 `/` 会静默失败（`plugin.log` 曾因此丢行）；`plog` 用 `IOUtils` append 模式 + 串行队列。
- **PS 5.1 按 ANSI 读无 BOM 的 .ps1**：`paperloop_daily.ps1` 必须存 UTF-8 **带 BOM**，否则 `网关.txt` 字面量失效。
- **`Invoke-WebRequest` 打不通 Zotero 本地 API**（连接被对端关闭，Python/curl 正常）：launcher 用 TCP 端口探测。
- **`-jsconsole` 会打乱插件加载时序**：Zotero 10 在该 flag 下 `Zotero.Plugins.init()` 可能早于 AddonManager 激活插件，PaperLoop 不启动。普通启动可稳定加载；日常启动不要加 `-jsconsole`。
- **网关**：`网关.txt` 在 Git Bash 里 `mapfile` 会带 `\r`（用 `tr -d '\r'` 或 Python 读）；$30/3h，超限 HTTP 422 `budget_exceeded`；`group/paper-translation` 在 27 段的 `4_proposed` 上 600s 超时重试 20 分钟仍未完成；整篇用 `ustc/qwen-flash` + `PAPERLOOP_TRANSLATOR_CHUNK=1`。
- **qwen 会并段/折行**：7 段请求并成 4 行、长段落折两行都会触发 `TRANSLATION_COUNT_MISMATCH`；翻译层只对**单段**折行合并（`usage().joinedBlocks`），多段错位仍失败。
- **标题翻译必须分块 + 消毒**：一次 9+ 条 caption 会被模型重复输出（9→11 行）；`\`+中文（`\与`）会让 TeX 编译失败，构建器删除非 ASCII 前的反斜杠。
- **长 caption 会被当正文**：用 `caption_line_ranges` 跳过 caption 覆盖的 run；caption 守卫按空白归一化比较。
- **重试不能复用已改写的 build/**：`_prepare_build` 一律从 `src/` 重建，否则重复插入 `\zh`。
- **`writing` 崩溃与 `job.retry`**：无租约 `writing` 回收为 `pending_write`；`retry` 碰到 `writing` 只回 `pending_write`（构建阶段没有 `writing` 处理器）。
- **`QUALITY_DEGRADED` 必须在契约枚举里**（canonical + plugin schema + `types.ts`）；否则降级构建 `_fail` 落盘时 `Job /error` 校验失败。
- **`serve --flush-pipeline`** 的 profile/server 必须与 `--profile-id/--server-id` 一致；真实写回还要 `--resolve-ids`。
- **arXiv**：`fetch_entries_for_day` 用 `submittedDate` 窗口；空日（周末/镜像无数据）生成空 issue 正确；429 由退避处理；镜像数据止于 2026-12-10。
- **默认库只应读元数据**：三次误连（09:25 与 T0279 21:32 未加引号的 `-profile`、12:16 新 profile 的 dataDir 未生效）使 WAL 曾涨到 5.2MB；主库大小始终 `42,762,240`；12-14 09:43 后 WAL 归零、主库 mtime 变动（推测用户自己的 Zotero）。**手工启动一律走 `launch_isolated_zotero.ps1`，不要自己拼 `Start-Process` 参数**（`-profile` 路径含空格，必须整体加引号）。
- **新建 Zotero profile 的 `user.js` 必须双反斜杠**：单反斜杠会解析失败并回落默认库；启动前核对 `prefs.js` 的 `extensions.zotero.dataDir`。
- **XPI 替换**：Zotero 完全退出后再覆盖 `profile/extensions/paperloop@local.xpi`；版本号仍是 `0.0.0`，靠 SHA-256 核对。
- **FTL 路径**：`locale/zh-CN/paperloop.ftl`（XPI 根），`insertFTLIfNeeded("paperloop.ftl")`。
- **FileBridge**：Windows 路径走原生反斜杠，统一用 FileBridge 规范化。
- **ctex**：中文在 PDF 文本层是乱码，验证看 CJK 字体 span 或渲染页。
- **add_captions**：只支持单行 `\caption{`/`\captionof{`；`\caption*`、跨行 caption 只能 `degraded`。
- **台账**：任务 ID 可能跳号；以 `_tasklog` 返回值为准；只追加，不改旧行。

## 可直接发给接手 Agent

> 接手 PaperLoop，工作目录为 `C:\Users\35150\Desktop\Agentic Coding\zotero-daily-paper`。先完整读 `docs/HANDOFF_M2.md`、`_progress.md` 和 `integration/M2_FINAL_ACCEPTANCE.md`，只读核对 Git、隔离环境、计划任务（`PaperLoopDaily`）和现有证据，按交接中的「接手首轮」复测（期望 Worker 258/258、fixtures 9/9、插件 124/124）。T0251 是历史结项，T0252–T0282 已完成（T0278 台账仍 in_progress，可确认后结项）；后续工作按我的新指令登记。仍由主 Agent 串行执行，默认只允许写 `integration/zotero-m1/data`（证据提升需另行确认），禁止连接默认库、修改外部 `paper-bilingual-tex` 或记录密钥。每日调度已由我授权并注册（每日 09:00，`paperloop_daily.ps1`），自动选题已接入；不要擅自删除计划任务。网关信息在项目根 `网关.txt`（已 gitignore），密钥只进环境变量；真实验收以可复核证据为准。
