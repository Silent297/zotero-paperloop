# PaperLoop · 接手交接（T0273 之后）

> 交接日期 2026-12-13 17:52（Asia/Shanghai）
> 项目根 `C:\Users\35150\Desktop\Agentic Coding\zotero-daily-paper`
> 基线 `1266efe`（`main`，工作区干净，无 Git 远程）
> 历史结项 T0251；接手后 T0252–T0273 已完成，T0276–T0277 打通真实日更链路与新论文获取；每日调度仍关闭

## 接手时点

M0、M1 门禁已通过，M2 总验收为 **Go（附条件）**。T0264–T0273 补齐了阅读队列实机、真实 translator、真实 OpenAlex 与整篇真实构建；T0276 打通了真实译文 → Job → runtime flush → 插件打开；T0277 让**只给 arXiv id 的新论文**能抓源码并整篇构建，且 tick 改为按被 tick 的日期取当日 feed。剩余工作集中在**启用调度（需授权）、网关模型/预算策略、M2 契约遗留与文档刷新**。

接手顺序：

1. 读本页、[项目断点](../_progress.md)、[M2 总验收](../integration/M2_FINAL_ACCEPTANCE.md)；
2. 只读核对 Git、隔离实例和证据（不要先启动 Zotero）；
3. 按「接手首轮」复测；
4. 新工作按用户的新指令登记，不要续写 T0251。

## 当前状态

- **Worker**：258/258 单测通过；fixtures 9/9。
- **插件**：124/124 通过（含 typecheck；T0279 加入 writer/auto-writer）。
- **XPI**：`plugin/dist/paperloop-0.0.0.xpi`，T0279 最终重建为 `259f816e…`；隔离 profile 中的同名 XPI 与它一致。
- **隔离 Zotero**：当前**已停止**；profile `integration/zotero-m1/profile`，data `integration/zotero-m1/data`，Server-ID `GQ8niRhtqV07`，Zotero 10.0.10；`extensions.zotero.paperloop.gate.enabled=false`；无 spike prefs。
- **插件启动**：**普通启动可加载**（两次干净重启确认 `bootstrap startup` 与 `register main window`）；带 `-jsconsole` 启动会因 `Zotero.Plugins.init()` 与 AddonManager 激活的时序竞争而**不加载**。日常启动不要加 `-jsconsole`。
- **默认库**：只用文件元数据核对，**未连接**；`42,762,240` bytes，mtime `2026-12-09T23:31:16.6822641+08:00`。
  默认库 `zotero.sqlite-wal` 因本轮两次误连从 393,536 涨到 **4,820,456** bytes（mtime `2026-12-13T04:16:04Z`）；主库文件未变，按用户选择**保持现状**。不要再启动 dataDir 未验证的实例。
- **每日调度**：默认关闭；没有启用系统定时任务。`serve --enable-schedule` 才抓取。
- **翻译网关**：本地 `网关.txt`（已 `.gitignore`）：URL `http://127.0.0.1:3425/v1`、模型 `group/paper-translation`；密钥只放进程环境变量。网关有 **$30/3h** 预算；`group/paper-translation` 在大分块上会 600s 超时，整篇构建实际用了同网关的 `ustc/qwen-flash`。

## 本轮完成（T0264–T0273）

| 任务 | 结果 | 主要证据 |
|---|---|---|
| T0264 阅读队列实机 | 真实插件按钮入队/出队，常驻 Worker 2s 内 ACK，快照与 UI 队列 1→2→1；补「加入阅读队列」「移出」截图 | `integration/evidence/m2-reading-queue-live.json`、`m2-queue-two-items.png`、`m2-queue-after-dequeue.png`、`m2-add-to-reading-queue.png` |
| T0265 真实 OpenAlex tick | 双源 issue 创建、同日重放幂等；发现 OpenAlex 只按日期取全库，候选全是天文记录 | `m2-openalex-topic-filter.json` |
| T0266 插件重启不加载 | 根因是 `-jsconsole` 启动时序；普通启动两次验证可加载；补载脚本保留为 console 会话兜底 | `m2-plugin-load-rootcause.json` |
| T0267 OpenAlex 主题过滤 | arXiv 分类映射 subfield、无过滤抓取拒绝、profile 多分类 OR；真实 tick 候选回到 CS/AI | `m2-openalex-topic-filter.json`（`worker/paperloop_worker/multi_source.py`） |
| T0268 真实 translator 预算/取消 | 真实翻译 413 tokens；`max_tokens=50` 触发 `failed`（391>50，retryable=false）；20 段请求 0.43s 内取消 | `m2-translator-real.json`、`m2-translator-cancel.json` |
| T0269 工作日双源去重 | 2026-12-10 真实 arXiv 200 + OpenAlex 1,574（AI+CV，8 页）；118 次按 arXiv ID 精确合并（3 篇目标全部命中）；默认 25 条深度 0 命中 | `m2-weekday-dedupe.json`、`worker/tools/m2_weekday_dedupe.py` |
| T0270 定向抓取 | `serve --openalex-targeted` 按 `ids.arxiv` 批量查询；真实 200 篇 **200/200** 补齐 OpenAlex ID（10 批） | `m2-targeted-openalex.json` |
| T0271 整篇真实构建 | 真实网关 21→30 页、`\zh` 83、`\zhcap` 13/13、双 checker；**40,487 tokens / 30 调用 / 690.8s**；模型 `ustc/qwen-flash` | `m2-arxiv-full-real-gateway.json` |
| T0272 定向设为默认 | `serve --openalex` 现默认定向；`--openalex-day-dump` 保留旧日抓取；同 feed 日抓取仅 2/200 | `m2-targeted-openalex.json` |
| T0273 OpenAlex 重试 | `IncompleteRead`/`URLError` 最多重试 3 次；旧 day dump tick 由失败变为成功 | `worker/paperloop_worker/multi_source.py` |
| T0276 真实日更全链路 | 真实译文进 Job（60 次调用 / 30,519 tokens，13 节中 10 节新译、`\zhcap` 13/13）→ `pending_write` → `serve --once --flush-pipeline` 两阶段 → `ready` → 插件打开附件 6/7；复用 `I66KY99J` 无重复条目 | `integration/evidence/m2-daily-real-chain.json`、`worker/tools/m2_daily_real_chain.py` |
| T0277 新论文获取 | 只给 arXiv id：`scaffold.ps1` 抓 e-print → 基线编译 → 真实翻译 26→34 页 → 两阶段 flush → `ready` → 插件打开附件 11/12；新父条目 `4LAAWENN` | `integration/evidence/m2-new-paper-chain.json`、`worker/tools/m2_daily_new_paper.py` |
| T0277 工作日 tick | `submittedDate:[YYYYMMDD0000 TO YYYYMMDD2359]` 取当日 feed；2026-12-10 真实 200 篇、`localDate=2026-12-10`、同日重放 `created=false` | `integration/evidence/m2-weekday-tick.json`、`worker/tools/m2_weekday_tick.py` |
| T0277 崩溃恢复 | 无租约的 `writing` 回收为 `pending_write`；`runtime.step` 每轮调用回收（此前从不调用） | `integration/evidence/m2-crash-recovery.json` |
| T0278 调度闭环 | `serve` 每轮 reclaim → tick → **build queued Job** → flush；真实构建到 `pending_write`，写回停在 Zotero 授权弹窗 | `integration/evidence/m2-schedule-loop.json`、`worker/paperloop_worker/runtime_build.py` |
| T0278 每日入口 | `integration/paperloop_daily.ps1`：起隔离 Zotero → 一次 Worker 周期（`--enable-schedule`）→ 可选停止；网关密钥只进进程环境 | `integration/paperloop_daily.ps1` |
| T0279 插件内写入 | `writes/<jobId>.json` 写需求 + `write.complete` 回执；插件在 Zotero 内建 `preprint` 条目 + 双 PDF + note 并置 Job `ready`，**无本地 API 授权弹窗**；实机条目 `4H68Q67R`（附件 14/15、note 16） | `integration/evidence/m2-in-plugin-write.json`、`plugin/src/content/writer.ts` |
| T0280 arXiv 退避 | 抓取 4 次退避（5/15/45s）+ `Retry-After` + 3.5s 间隔；tick 抓取失败记 `fetch_failed` 且当日不记账；真实 12-10 tick 建 200 候选 | `integration/evidence/m2-arxiv-retry.json`、`worker/paperloop_worker/source_arxiv.py` |
| T0282 画像自动选题 | `--auto-select`：按 profile 评分选题（每轮 1 篇、要求 gate、已建过的跳过）；实跑 200 个评分候选选中 `arxiv:2612.16566`（63/C）并建 Job；重放不重复选 | `integration/evidence/m2-auto-select.json`、`worker/paperloop_worker/auto_select.py` |
| T0281 每日调度注册 | Windows 任务 `PaperLoopDaily`（每天 09:00，NextRun 2026-12-15 09:00）；首轮真实日更：3 个补跑空 issue + 当天 429 后重试建出 `issue-2026-12-14-…49a1a5ed` | `integration/evidence/m2-daily-run.json`、`integration/register_daily_task.ps1` |

## 已有证据

完整索引见 [integration/evidence/README.md](../integration/evidence/README.md)。本轮新增：

- 真实日更链路：`m2-daily-real-chain.json`（T0276：真实译文 → Job → 两阶段 flush → 插件打开双 PDF）
- 新论文与 tick：`m2-new-paper-chain.json`、`m2-weekday-tick.json`、`m2-crash-recovery.json`（T0277）
- 调度闭环：`m2-schedule-loop.json`（T0278）
- 阅读队列：`m2-reading-queue-live.json`、`m2-queue-two-items.png`、`m2-queue-after-dequeue.png`、`m2-add-to-reading-queue.png`
- 插件加载：`m2-plugin-load-rootcause.json`
- OpenAlex：`m2-openalex-topic-filter.json`、`m2-weekday-dedupe.json`、`m2-targeted-openalex.json`
- 翻译器：`m2-translator-cancel.json`、`m2-translator-real.json`、`m2-arxiv-full-real-gateway.json`

证据快照只含脱敏结果和绝对路径，不含 key/cookie/uploadKey；`网关.txt` 本身不在 Git 中。

## 剩余任务（按优先级）

### P0：日常可用闭环（启用调度前必须）

1. **真实日更全链路（已完成，T0276）**：真实译文进入 Job（60 次调用 / 30,519 tokens）→ `pending_write` → `serve --once --flush-pipeline` 两阶段 → `ready` → 插件打开附件 6/7；默认库与 WAL 未变，证据 `integration/evidence/m2-daily-real-chain.json`。
2. **论文源获取（已完成，T0277）**：`source_dir=None` + `arxiv_id` 时由 `scaffold.ps1` 抓 e-print 并基线编译；新论文实跑 26→34 页，见 `integration/evidence/m2-new-paper-chain.json`。
3. **按真实日期的工作日 tick（已完成，T0277）**：`fetch_entries_for_day` 用 `submittedDate` 窗口取当日 feed，`serve` 与 `daily-issue` 都按被 tick 的日期取数；2026-12-10 实跑 200 篇，见 `integration/evidence/m2-weekday-tick.json`。
4. **每日调度已注册（T0281）+ 自动选题（T0282）**：Windows 任务 `PaperLoopDaily`，每天 09:00，`StartWhenAvailable`，动作 `integration/paperloop_daily.ps1`（起隔离 Zotero → `serve --enable-schedule` 一次周期）。首轮实跑：补跑 3 个空 issue，当天 429 记为 `fetchFailed` 后重试成功。**日常无需人工点击**：tick 后按画像自动选 1 篇并构建，插件写回。
5. **模型/预算策略**：`group/paper-translation` 在 `4_proposed` 上 600s 超时重试、20 分钟未完成；`ustc/qwen-flash` 需 `PAPERLOOP_TRANSLATOR_CHUNK=1`（默认 8 会并段/折行）。网关 $30/3h 会耗尽，仍无预算告警。
6. **Zotero 写入授权是人工步骤**：实例每次重启后首次写入会弹本地授权框，`--authorization-timeout` 内无人点击即 `not_authorized`；真日更需先确认 Always Allow 的持久性。

### P1：M2 契约遗留（§5）

- 租约/预算错误码仍用 `INTERNAL_ERROR`，契约无专门枚举（需 fixture + 影响分析）。
- `stale` Job 用 `degraded` 承载，契约无 `stale` 状态。
- Zotero 10 local API 不返回 `itemId`，写后必须只读回读。
- 多源：`serve` 不带 `--openalex` 仍单源；带上后现在默认定向。若日更要多源，启用调度时必须显式加 `--openalex`。
- ctex 文本层中文乱码，验收看 CJK 字体 span / 渲染页，不看 pypdf 文本。

### P1：文档刷新

- [M2_FINAL_ACCEPTANCE.md](../integration/M2_FINAL_ACCEPTANCE.md) §3 的测试数（190/117）已过时；§5 第 5 条与多源现状需改写。
- `_progress.md` 的「下一步」段落已在本轮更新，后续按实际推进继续维护。

### P2：健壮性与可选

- 网关预算/配额、429/限流、arXiv 超时；OpenAlex 已有 3 次重试。
- `-jsconsole` 加载时序是否上报 Zotero 上游（可选）。
- 默认库审计：WAL 两次误连，按用户选择保持现状；后续避免 dataDir 未验证的启动。
- 可选用 `PAPERLOOP_TRANSLATOR_CHUNK=2` 重跑 `group/paper-translation`，与 qwen-flash 版本对比质量/耗时。

## 本机现场与边界

- 默认库 `C:\Users\35150\Zotero\zotero.sqlite` **只用文件元数据核对，禁止连接**。
- 默认写入范围仍是 `integration/zotero-m1/data`；本轮经用户授权提升了证据到 `integration/evidence`。下一轮如需再提升或改 `_progress.md`/台账，先确认授权。
- 翻译网关信息在项目根 `网关.txt`（**已被 `.gitignore` 排除**）；密钥只允许通过进程环境变量传递，**不得**写入文件、证据、日志或台账。
- 通过显式路径只读使用 `C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex`；不要修改技能本体。
- 由一位主 Agent 串行负责；不使用子智能体。每日定时必须另行授权。
- `worker/validation/`、隔离 Zotero profile/data、`plugin/dist/` 被 Git 忽略；换电脑只能取得脱敏证据，运行数据需重建。

## 接手首轮（在项目根执行）

前三组不需要 Zotero；插件测试需要能 spawn 子进程（受限沙箱会 `spawn EPERM`）。

```powershell
git status --short
git log -10 --oneline
python -B -m unittest discover -s worker/tests            # 期望 258/258
python -B -m worker.paperloop_worker validate-fixtures     # 期望 9/9
Push-Location plugin
try { npm test } finally { Pop-Location }                  # 期望 120/120
$db = Get-Item -LiteralPath "$env:USERPROFILE/Zotero/zotero.sqlite"
$db | Select-Object Length, LastWriteTimeUtc               # 期望 42,762,240 / 2026-12-09T23:31:16Z
```

环境核对（只读）：

```powershell
Get-Process zotero -ErrorAction SilentlyContinue           # 应为空
Get-FileHash plugin/dist/paperloop-0.0.0.xpi -Algorithm SHA256
Select-String -Path integration/zotero-m1/profile/prefs.js -Pattern "paperloop.gate.enabled"
```

当前基线：Worker **242/242**、fixtures **9/9**、插件 **120/120**；默认库 `42,762,240` bytes / `2026-12-09T23:31:16.6822641+08:00`。

若 Worker 在新建临时目录时出现 `WinError 5` 或 SQLite `unable to open database file`，先查 DSH/Windows 沙箱权限；不要改测试逻辑。

## 代码入口

| 入口 | 用途 |
|---|---|
| [Worker CLI](../worker/paperloop_worker/__main__.py) · [runtime.py](../worker/paperloop_worker/runtime.py) | `serve`、`--once`、`--enable-schedule`、`--openalex`（默认定向）、`--openalex-day-dump`、`--flush-pipeline`、`--gateway-file`、`--tick-date`、`--zotero-db`、`--build-max`、单实例锁、状态/日志 |
| [runtime_flush.py](../worker/paperloop_worker/runtime_flush.py) | 从 pipeline JSON 构造 `(jobId, scope)` flush；profile/server 不匹配即 `scope_mismatch`；`artifact_per_candidate` 时按 Job 的 candidate 定位产物目录 |
| [runtime_build.py](../worker/paperloop_worker/runtime_build.py) | 从 pipeline JSON 构造 `(jobId, scope)` 构建：领取 queued Job → scaffold → 真实翻译 → 写入；Zotero 锁住时保留 `pending_write` |
| [paperloop_daily.ps1](../integration/paperloop_daily.ps1) | 每日一次入口：起隔离 Zotero → `serve --enable-schedule`（默认 `--once`）→ 可选停止；网关密钥只进进程环境 |
| [scheduler.py](../worker/paperloop_worker/scheduler.py) · [multi_source.py](../worker/paperloop_worker/multi_source.py) | tick、补跑、版本检查、`fetch_openalex`/`fetch_openalex_for_arxiv`、`_read_url` 重试、`merge_records` |
| [bridge.py](../worker/paperloop_worker/bridge.py) | 命令/ACK/事件/快照；`reading.enqueue/dequeue` 与 scope-aware flush |
| [job_runner.py](../worker/paperloop_worker/job_runner.py) · [ledger.py](../worker/paperloop_worker/ledger.py) | 租约 fencing、预算、取消、checkpoint、`queues` 快照、迁移 |
| [pipeline.py](../worker/paperloop_worker/pipeline.py) · [paper_bilingual.py](../worker/paperloop_worker/paper_bilingual.py) | 构建阶段、artifact quality/sourceVersion、`BuildCancelled`、writer |
| [http_translator.py](../worker/paperloop_worker/http_translator.py) | OpenAI-compatible 网关；usage 累计；线程化调用内取消 |
| [插件 controller](../plugin/src/ui/controller.ts) · [workbench](../plugin/src/ui/workbench.ts) | 选择/打开/评分/阅读队列命令、历史/队列面板 |
| [插件 build](../plugin/scripts/build.mjs) · [plugin.ts](../plugin/src/content/plugin.ts) | XPI 打包、FTL 根 `locale/`、菜单注册 |
| [证据工具](../worker/tools) | `m2_full_paper_evidence.py`、`m2_weekday_dedupe.py`、`m2_translator_real_evidence.py` 等 |

## 已知坑（本轮更新）

- **`-jsconsole` 会打乱插件加载时序**：Zotero 10 在该 flag 下 `Zotero.Plugins.init()` 可能在 AddonManager 激活插件之前执行，PaperLoop 不启动。普通启动可稳定加载；诊断时用 `-ZoteroDebugText` + stdout 重定向看 `Calling bootstrap method 'startup'`。兜底脚本：`integration/zotero-m1/data/reading-queue-live/plugin-ensure.js`。
- **网关环境变量 CRLF**：在 Git Bash 里用 `mapfile` 从 `网关.txt` 取 URL/模型/密钥会带 `\r`，URL 变成 `/v1\r/chat/completions`。用 `tr -d '\r'` 清洗；推荐直接在 Python 里读 `网关.txt` 并 `os.environ` 赋值。
- **网关预算**：$30/3h；超限返回 HTTP 422 `budget_exceeded`。`group/paper-translation` 在 8 段大请求上会 600s 超时；可降 `PAPERLOOP_TRANSLATOR_CHUNK` 或改用 `ustc/qwen-flash`（本轮整篇即后者）。
- **qwen 会并段/折行**：`ustc/qwen-flash` 把 7 段请求并成 4 行（`TRANSLATION_COUNT_MISMATCH`），也会把长段落折成两行；`http_translator` 现对**单段请求**的多行结果合并为一行并计入 `usage().joinedBlocks`，多段错位仍按原契约失败，不要放宽。
- **`group/paper-translation` 会挂**：在 27 段的 `4_proposed.tex` 上按 2 段一请求仍触发 600s 超时重试，20 分钟未完成；整篇构建用 `ustc/qwen-flash` + `PAPERLOOP_TRANSLATOR_CHUNK=1`（8 分钟）。
- **插件 prefs 前缀**：插件读 `Zotero.Prefs.get("paperloop.x")`，实际落在 `extensions.zotero.paperloop.x`；`worker/tools/m2_set_plugin_prefs.py` 写的是裸 `paperloop.x`，对插件不可见（T0277 已改为直写带前缀键）。
- **长 caption 会被当正文**：技能的行段检测把长 caption 当散文段，`apply_zh2` 于是把 `\zh{}` 插进 `\caption{}`，既破坏标题又让 caption 守卫失败。构建器现在用 `caption_line_ranges` 跳过 caption 覆盖的 run，并按空白归一化比较 caption 签名；别把这两层去掉。
- **重试不能复用已改写的 build/**：`_prepare_build` 现一律从 `src/` 重建，否则重试会在已插入 `\zh` 的文件上重复插入。
- **`writing` 崩溃**：Worker 在写回阶段被杀会留下无租约的 `writing`（`flush_pending` 只捞 `pending_write`）；`reclaim_expired` 已扩展回收为 `pending_write`，且 `runtime.step` 每轮调用回收。改这块时保持“不重放已付费的构建”。
- **`QUALITY_DEGRADED` 必须在契约枚举里**：否则降级构建 `_fail` 落盘时 `Job /error` 校验失败，runner 直接抛异常（T0277 已加入 canonical + plugin schema + `types.ts`）。
- **Zotero 授权是人工步骤**：隔离实例每次重启后的首次写入会弹本地授权框；无人点击就等到 `--authorization-timeout` 后 `not_authorized`。数据库里只存 `serverID`，没有可预置的 key，所以无人值守写回必须先点一次 Always Allow（或改成插件内直接写入）。
- **T0278 起 runtime 会构建 queued Job**：`serve` 的 `--build-max` 控制每轮构建数（默认 1，0 关闭）；构建与 flush 必须共用 `artifact_per_candidate` 命名（`build/<base>-<candidateId>`），否则 flush 找不到 note/PDF。
- **`job.retry` 不能重放 `writing`**：构建产物已在，重试只应回到 `pending_write`，否则会进到没有 `writing` 处理器的构建循环。
- **标题翻译必须分块**：一次请求塞 9+ 条 caption 会让模型重复输出（9→11 行）；`OpenAIChatCaptionTranslator` 现按 `chunk_size` 分块，并在单条时容忍折行。
- **标题译文要消毒**：模型会输出 `\` + 中文（`\与`），TeX 视为未定义控制序列直接编译失败；构建器删除“非 ASCII 字符前的反斜杠”。
- **按日期取 feed**：`fetch_entries_for_day` 用 `submittedDate` 窗口；空日（周末/镜像无数据）会生成空 issue，这是正确行为，不要用“最新 feed”顶替。
- **OpenAlex OR 过滤**：`doi:` 前缀不能每个值重复（会 400 “OR between filters”）；用 `ids.arxiv:<id>|<id>|…`。`serve --openalex` 现默认定向；`--openalex-day-dump` 是旧日抓取。`_read_url` 对 `IncompleteRead`/`URLError` 重试 3 次。
- **新建 Zotero profile 的 `user.js` 必须双反斜杠**：单反斜杠会解析失败并回落默认库。启动前核对生成的 `prefs.js` 中 `extensions.zotero.dataDir`。
- **默认库只应读元数据**：本项目三次误连（09:25 未加引号的 `-profile`、12:16 新 profile 的 dataDir 未生效、T0279 21:32 用 `Start-Process` 传 `-profile` 未加引号）使 WAL 从 393KB 涨到 5.2MB（主库始终未变：42,762,240 bytes / 2026-12-09 23:31:16）；用户选择保持现状。**手工启动一律走 `launch_isolated_zotero.ps1`，不要自己拼 `Start-Process` 参数**。
- **无人值守写入 = 插件内写入**：WorkbenchController 只在打开工作台标签时启动；`paperloop.autoWrite=true` 会在主窗口注册时另起一个无 UI 实例（每 15s refresh）。日志在 `<bridge>/plugin.log`（`IOUtils` append + 串行队列），排查先看它。
- **插件建条目要用 `preprint`**：`journalArticle` 不拥有 `archiveID`/`repository`/`publicationTitle`，`setField` 直接抛错；写入器按类型容错，未知字段只记一行 trace。
- **Zotero 文件 API 只吃原生分隔符**：日志路径若混用 `\` 与 `/` 会静默失败（本项目的插件日志就因此丢过好几轮）。
- **画像文件会覆盖 `--profile-id`**：`m2-profile.json` 里的 `profileId` 优先，scope 不一致时 `select_candidate` 返回 None，自动选题的 ACK 全部 rejected。
- **PS 5.1 按 ANSI 读无 BOM 的 .ps1**：`paperloop_daily.ps1` 里的 `网关.txt` 字面量因此失效，脚本要存 UTF-8 **带 BOM**。
- **`Invoke-WebRequest` 打不通 Zotero 本地 API**（连接被对端关闭，Python/curl 正常）：启动器改用 TCP 端口探测再跑 `serve`。
- **FTL 路径**：必须放在 XPI 根 `locale/zh-CN/paperloop.ftl`，用 `insertFTLIfNeeded("paperloop.ftl")` 相对名。
- **XPI 替换**：Zotero 必须完全退出再覆盖 profile 的 `extensions/paperloop@local.xpi`；版本号仍是 `0.0.0`，靠 SHA-256 核对。
- **spike 报告**：Windows 路径要用原生反斜杠；spike host 会在 cleanup 后关闭。
- **FileBridge**：Windows 文件 API 需要原生反斜杠，统一走 FileBridge 路径拼接。
- **ctex**：中文在 PDF 文本层是乱码，验证中文要看 CJK 字体 span 或渲染页。
- **add_captions**：只支持单行 `\caption{`/`\captionof{`；`\caption*`、跨行 caption 会 `unsupported`，产物只能 `degraded`。
- **`serve --flush-pipeline`**：配置里的 `profile_id`/`server_id` 必须与 `--profile-id/--server-id` 一致，否则 `scope_mismatch`；真实写回还要 `--resolve-ids`。
- **调度**：默认关闭；不要在没有用户授权时启用 `--enable-schedule` 或系统定时任务。
- **台账**：任务 ID 可能跳号；以 `_tasklog` 返回值为准；只追加，不改旧行。

## 可直接发给接手 Agent

> 接手 PaperLoop，工作目录为 `C:\Users\35150\Desktop\Agentic Coding\zotero-daily-paper`。先完整读 `docs/HANDOFF_M2.md`、`_progress.md` 和 `integration/M2_FINAL_ACCEPTANCE.md`，只读核对 Git、隔离环境和现有证据，按交接中的首轮命令复测（期望 Worker 224/224、fixtures 9/9、插件 120/120）。T0251 是历史结项，T0252–T0263 已结项，T0264–T0273 已完成；后续工作按我的新指令登记。仍由主 Agent 串行执行，默认只允许写 `integration/zotero-m1/data`（证据提升需另行确认），禁止连接默认库、修改外部 `paper-bilingual-tex` 或记录密钥。每日调度保持关闭；网关信息在项目根 `网关.txt`（已 gitignore），密钥只进环境变量；真实验收以可复核证据为准。
