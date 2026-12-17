# 证据快照

这里存放从隔离环境复制出来的小型 JSON 证据，便于 Git 基线自包含。原始运行目录（Zotero profile/data、runtime probes、validation）被 `.gitignore` 排除。

| 文件 | 来源 | 内容 |
|---|---|---|
| `zotero-m0-spike-report.json` | `integration/zotero-m0/spike-report.json` | Zotero 10.0.10 真实 tab/window、双 PDF attachment ID、负向用例、清理 |
| `default-db-after.json` | `integration/zotero-m0/default-db-after.json` | 默认文库大小/修改时间未变化 |
| `runtime-probe-report.json` | 最新 `integration/runtime-probes/*/report.json` | Codex exec 触发、resume、写入、禁子代理、取消与取消后恢复 |
| `runtime-concurrency-report.json` | `integration/runtime-probes/20261211T101808Z-concurrency/report.json` | 活动 thread 的并发 resume 被 `active writer` 拒绝；取消后可恢复 |
| `m1-write-execute.json` | `worker/validation/zotero/m1-smoke-execute.json` | 隔离实例真实授权、父条目/导航、双 PDF 上传与回读 |
| `m1-write-replay.json` | `worker/validation/zotero/m1-smoke-replay.json` | 同一结果包重放，附件 `reused`/`exists`，未新增对象 |
| `m1-items-before-replay.json` / `m1-items-after-replay.json` | 隔离 local API `items?limit=100` | 重放前后均为 4 个条目，key/version 不变 |
| `lifecycle-self-shutdown.json` | `integration/zotero-m0/lifecycle-self-shutdown.json` | self_shutdown 后 context/menu/hosts/tab 清理，主窗口存活 |
| `lifecycle-disable.json` | `integration/zotero-m0/lifecycle-disable.json` | disable 后 userDisabled=true、isActive=false，XPI 保留 |
| `lifecycle-reenabled.json` | `integration/zotero-m0/lifecycle-reenabled.json` | 重装后 active=true，插件重新运行 |
| `lifecycle-uninstall.json` | `integration/zotero-m0/lifecycle-uninstall.json` | uninstall 后 XPI 与 registry 条目移除，addon 不再存在 |
| `lifecycle-multiwindow.json` | `integration/zotero-m0/lifecycle-multiwindow.json` | 第二主窗口 1→2→1，注册 1→2→1，无重复注册 |
| `m2-daily-issue.json` | `worker/validation/m2-daily/snapshots/latest.json` | 离线 arXiv Atom 生成 1 个 DailyIssue、2 个 candidate；重放不新增 issue |
| `m2-live-daily-issue.json` | `worker/validation/m2-live/snapshots/latest.json` | 真实 arXiv `cs.AI` 抓取 2 条并生成 source-only issue；重放 `created=false` |
| `m2-live-profile-issue.json` | `worker/validation/m2-live-profile/snapshots/latest.json` | 真实 arXiv + `keyword-profile-v1` 生成 2 个可选 candidate（56/A）；重放不新增 |
| `m2-profile-live.json` | `worker/validation/m2-profile.json` | 本次真实评分使用的 profile（无个人信息） |
| `m2-live-selected-job.json` | `worker/validation/m2-live-profile/snapshots/latest.json` | 真实可选候选提交 `select.submit` 后生成 1 个 `queued` Job（未执行） |
| `m2-tex-mini-result.json` | `worker/validation/m2-tex-mini/result.json` | 真实 pdflatex/ctex 迷你构建：源/双语均 1 页，双 checker 通过；translator 为测试替身，不代表真实论文翻译 |
| `m2-codex-translator-attempt.json` | 2026-12-12 真实 Codex 调用记录 | 适配器单测通过；真实 Codex 调用 MCP error/超时，未产出译文 |
| `m2-tex-real-llm-result.json` | `worker/validation/m2-tex-real-llm/result.json` | 真实 OpenAI-compatible 本地网关翻译迷你文档：1→1 页，双 checker 通过；仍非真实论文 |
| `m2-arxiv-scaffold-result.json` | `worker/validation/m2-arxiv-scaffold/arxiv2612/result.json` | 真实 arXiv `2612.17347` scaffold/build/双 checker：21→22 页；`skip_translation`，无中文内容 |
| `m2-caption-auto-result.json` | `worker/validation/m2-caption/result.json`（复现脚本 [worker/tools/m2_caption_evidence.py](../../worker/tools/m2_caption_evidence.py)） | M2-0.4b-1 caption 自动链路：1 个 caption 提取→fake 翻译→`插入 1/1`→`\zhcap`→`built`，1→1 页双 checker；缺翻译 `degraded`；错误 fragment 抛 `CAPTION_INCOMPLETE`。翻译为确定性 fake，非真实 LLM |
| `m2-caption-page1.png` | 同上双语 PDF 第 1 页（150dpi 渲染） | 目视证据：英文 caption 下方有中文「图 1：…」。PDF 文本层是 ctex 缺 CJK ToUnicode 的乱码，只能靠字形/渲染确认 |

| `m2-arxiv-section-result.json` | `worker/validation/m2-arxiv-section/result.json` | 真实引言 7/7 段，7,081 token，翻译 63.04 秒，双 checker 通过，21→22 页，产物为 `degraded` |

| `m2-arxiv-full-result.json` | `worker/validation/m2-arxiv-full/result.json`（复现脚本 [m2_full_paper_evidence.py](../../worker/tools/m2_full_paper_evidence.py)） | 整篇真实翻译：13 个正文文件、`\zh` 83、`\zhcap` 13/13、21→30 页、双 checker 通过；正文 70,909 token + 标题 12,317 token |
| `m2-arxiv-full-page3.png` | 同上双语 PDF 第 3 页 | 目视证据：表格英文标题下方有中文，正文段落逐段追加中文 |

| `m2-pipeline-result.json` | `worker/validation/m2-pipeline/result.json` | 真实 Job 写回隔离库：`ready`、父条目 `I66KY99J`（itemId 5）、双 PDF + 导航 note、重放 `reused/exists`、回读 3 个子项 |
| `m2-replay-check.json` | `worker/validation/m2-pipeline/replay-check.json` | 同一结果包再重放两次：子项 3→3、零新增，附件 `reused/exists` |
| `m2-pipeline-pending-write.json` | 首次写入尝试 | 失败路径：`pending_write / not_authorized`（写授权未给） |
| `m2-pipeline-timeout-failed.json` | 第二次写入尝试 | 失败路径：标题翻译网关超时，Job `failed/translating_sections`（可重试） |
| `m2-pipeline-zotero-stopped.json` | 第三次写入尝试 | 失败路径：`pending_write / zotero_not_running` |
| `plugin-gate-report.json` | `worker/validation/m2-pipeline/gate-report.json` | 插件真实链路：`bridgeKind=file`、`jobFound=true`、按 attachmentId 6/7 打开双 PDF；`readerTabs` 为空（原因见下方 Reader 复核） |
| `m2-gate-rerun-report.json` | `integration/zotero-m1/data/reader-verification/gate-report.json`（2026-12-12 复跑） | gate 复跑：`jobFound=true`、两角色 `settled=ok`；`readerTabs` 仍为 `[]`，说明该内部探测不可靠 |
| `m2-reader-verification.json` | `integration/zotero-m1/data/reader-verification/reader-verification.json` | Reader 实机复核：双语 9/30 正常渲染，原版 1/21 也已单独验证；用户确认只需单个双语对照标签；探针关闭后重启无自动打开 |
| `m2-reader-original-page1.png` | 同上 | 目视：原版第 1/21 页，纯英文 |
| `m2-reader-bilingual-page9.png` | 同上 | 目视：双语第 9/30 页，英文段落后逐段中文 |
| `m2-reader-bilingual-reopened.png` | 同上 | 先开原版再开双语：同一 Reader 标签内显示 9/30，佐证单标签复用 |
| `m2-reader-attachment-original-21p.png` | 同上 | 选中原版附件，右侧信息显示 21 页 |
| `m2-reader-attachment-bilingual-30p.png` | 同上 | 选中双语附件，右侧信息显示 30 页、缩略图含中文 |
| `m2-gate-probe-disabled.png` | 同上 | 关闭 `gate.enabled` 后重启：标签栏无 Reader，gate 报告未重写 |

| `m2-scheduler-result.json` | `worker/validation/m2-scheduler/result.json`（脚本 [m2_schedule_evidence.py](../../worker/tools/m2_schedule_evidence.py)） | M2-1：默认关闭；同日重放同 issue；停机补跑 3 天；`lookback=2` 生效；真实 flush 把 pending Job 推到 ready、队列清零、复用 `I66KY99J` 与附件 6/7 |
| `m2-runtime-result.json` | `worker/validation/m2-runtime/result.json`（脚本 [m2_runtime_evidence.py](../../worker/tools/m2_runtime_evidence.py)） | 常规入口：默认关闭不抓取；同日重启重放；停机补跑 2 天；单实例锁；ACK 崩溃重放只保留 1 次外部写；profile/server 作用域不匹配拒绝；CLI 两次运行 `created`/`replayed` |
| `m2-runtime-real-flush.json` | `worker/validation/m2-runtime-real/result.json`（真实隔离运行） | 真实 daemon flush：`serve --once --flush-pipeline` 将 `job-schedule-flush-1` 推到 `ready`，复用父条目 `I66KY99J` 与附件 6/7，回读子项 3 个；默认库大小/mtime 未变 |
| `m2-budget-result.json` | `worker/validation/m2-budget/result.json`（脚本 [m2_budget_evidence.py](../../worker/tools/m2_budget_evidence.py)） | 租约 fencing：过期/易主 owner 的 update/checkpoint 被拒，写入后不能 ready；token 12>10、cost 1.1>1、turn 超限均 failed；handler 中途取消与 builder 提前取消（合成 handler） |
| `m2-version-result.json` | `worker/validation/m2-version/result.json`（脚本 [m2_version_evidence.py](../../worker/tools/m2_version_evidence.py)） | 常规 tick 的 arXiv+OpenAlex issue 与版本 stale：ready 双语 v1 遇 v2 → Job `degraded`、artifact `stale`；CLI `serve --openalex-json` 读回两源 |
| `m2-plugin-activity.json` | 2026-12-13 插件 UI 构建/测试/实机记录 | Snapshot 可选 `queues`、历史/阅读队列面板、Job 评分按钮；Worker 213/213、插件 119/119；真实 Zotero 菜单、工作台、评分按钮与历史/队列面板已截图 |
| `m2-plugin-menu.png` | 同一真实隔离实例 | Tools 菜单出现 `PaperLoop 工作台（M0 演示）` |
| `m2-plugin-activity-ui.png` | 同一真实隔离实例 | 工作台底部可见评分按钮、历史日报与阅读队列 |
| `m2-reading-queue.json` | 2026-12-13 Worker/插件测试与 XPI 记录 | `reading.enqueue/dequeue` 契约与 Bridge dispatch；插件候选入队/队列移出按钮；Worker 214/214、插件 120/120、XPI `4d9b8376…`；新按钮未单独截图 |

| `m2-recovery-result.json` | `worker/validation/m2-recovery/result.json`（脚本 [m2_recovery_evidence.py](../../worker/tools/m2_recovery_evidence.py)） | M2-2c：失败→checkpoint(`scaffolding`)→retry→ready（attempt=2、ready 后清空）；重试上限 `attempts_exhausted`；预算 `time budget exceeded (1s)` |

| `m2-multi-source-result.json` | `worker/validation/m2-multi-source/result.json`（脚本 [m2_multi_source_evidence.py](../../worker/tools/m2_multi_source_evidence.py)） | M2-3：真实 OpenAlex 抓取 5 条；同 DOI 跨源合并为 1 条（`matchedOn=doi`，arXiv 优先）；两源候选均通过 v0.1 校验；v1→v2 使 artifact `stale`、Job `degraded` |

| `m2-history-result.json` | `worker/validation/m2-history/result.json`（脚本 [m2_history_evidence.py](../../worker/tools/m2_history_evidence.py)） | M2-4：两个真实 ledger 的历史（快照哈希一致）；机器队列 2 Job / 阅读队列 1 项；submit 不改画像；显式应用 `profile-v1 → profile-v1+fb-m2-4` 且 topics 未变 |
| `m2-reading-queue-live.json` | `integration/zotero-m1/data/reading-queue-live/evidence.json` | T0264：真实插件按钮写出 `reading.enqueue`/`reading.dequeue`，常驻 Worker ACK（`added=true`/`removed=true`），快照与 UI 队列 1→2→1；含截图哈希与限制 |
| `m2-schedule-loop.json` | `integration/zotero-m1/data/paperloop/` | T0278：`serve` 每轮 reclaim → tick → **build queued Job** → flush；真实构建（缓存命中）到 `pending_write`，写回停在 Zotero 本地授权弹窗；含 `artifact_per_candidate`、caption 分块/消毒、`job.retry` 不重放 `writing` 四项修复 |
| `m2-in-plugin-write.json` | `integration/zotero-m1/data/paperloop/` + 隔离库 | T0279：插件在 Zotero 内建 `preprint` 条目 `4H68Q67R` + 两个 PDF（14/15）+ 导航 note（16），提交 `write.complete`，Worker 标记 Job `ready`；**全程无本地 API 授权弹窗**；含 archiveID/preprint、原生路径、append 日志三条坑 |
| `m2-arxiv-retry.json` | `worker/paperloop_worker/source_arxiv.py` | T0280：arXiv 抓取 4 次退避（5/15/45s）+ `Retry-After` + 3.5s 最小间隔；真实 12-10 抓取 3.2s 成功、生产 tick 建出 200 候选 issue；抓取失败时 tick 记 `fetch_failed` 且当日不记账，下一轮重试 |
| `m2-daily-run.json` | `integration/paperloop_daily.ps1` + 生产 ledger | T0281：注册 Windows 任务 `PaperLoopDaily`（每天 09:00，NextRun 2026-12-15 09:00）并跑首轮真实日更：首轮补跑 12-11/12/13 三个空 issue，当天 429 被记为 `fetchFailed`，4 分钟后重试成功建出 `issue-2026-12-14-live-demo-49a1a5ed`（镜像无 12-14 投稿 → 0 候选为正确结果） |
| `m2-auto-select.json` | `worker/validation/m2-auto-select/`（`serve --auto-select`） | T0282：按画像评分自动选题：200 个评分候选中选中 `arxiv:2612.16566`（63 分 C 级、gate 通过）并建出 queued Job；重放同一日不再选题；候选已有任意 Job 即跳过 |
| `m2-queue-two-items.png` | 同上 | 阅读队列面板两项（基线 + 新入队），每行带“移出” |
| `m2-queue-after-dequeue.png` | 同上 | 出队后队列回到基线一项 |
| `m2-add-to-reading-queue.png` | 同上 | 候选详情的“加入阅读队列”按钮（与“生成双语 PDF 并入库/只入库原文”并列） |
| `m2-plugin-load-rootcause.json` | `integration/zotero-m1/data/reading-queue-live/plugin-load-rootcause.json` | T0266：根因是 `-jsconsole` 启动时序；普通启动两次均记录 `bootstrap startup` 与 `register main window`；补载脚本仅作 console 会话兜底 |
| `m2-openalex-topic-filter.json` | `integration/zotero-m1/data/openalex-live-fixed/evidence.json` | T0267：按 arXiv 分类映射 OpenAlex subfield、无过滤抓取拒绝、profile 多分类 OR；217 测试与真实 tick 复跑 |
| `m2-weekday-dedupe.json` | `worker/tools/m2_weekday_dedupe.py` | T0269：2026-12-10 工作日真实 arXiv 200 条 + OpenAlex 1574 条（8 页）合并；118 次按 arXiv ID 精确合并（含 3 篇目标论文）；默认 25 条深度 0 次；暴露并修复 OpenAlex 适配器不解析 `ids.arxiv` 的缺陷 |
| `m2-targeted-openalex.json` | `worker/paperloop_worker/multi_source.py`（`serve --openalex`） | 定向抓取：同一真实 arXiv 200 篇 → 10 批 `ids.arxiv` 查询，**200/200** 补齐 OpenAlex ID；`--openalex` 现默认定向、`--openalex-day-dump` 保留旧日抓取（同 feed 仅 2/200）；OpenAlex 读取加 3 次重试 |
| `m2-translator-cancel.json` | `worker/tests/test_http_translator.py` | T0268：阻塞 HTTP 调用的线程化取消（轮询 builder `cancel_check`）与 `TranslationCancelled → BuildCancelled`；221 测试通过（慢请求替身） |
| `m2-translator-real.json` | `worker/tools/m2_translator_real_evidence.py` | T0268：本地网关 `group/paper-translation` 真实翻译（413 tokens / 3.24s）；`max_tokens=50` 实测 `failed`（391 > 50，retryable=false）；20 段请求在 **0.43s** 内取消；报告不含密钥 |
| `m2-arxiv-full-real-gateway.json` | `worker/validation/m2-arxiv-full/result.json`（脚本 `m2_full_paper_evidence.py`） | T0271：真实网关整篇 21→30 页、`\zh` 83、`\zhcap` 13/13、双 checker；**40,487 tokens / 30 次调用 / 690.8s**；模型 `ustc/qwen-flash`（`group/paper-translation` 大请求超时后切换） |
| `m2-daily-real-chain.json` | `worker/validation/m2-daily-chain/`（脚本 `m2_daily_real_chain.py`） | T0276：真实译文进入 Job（正文 49 调用 / 25,308 tokens + 标题 11 调用 / 5,211 tokens；13 节中 10 节本次新译，`\zhcap` 13/13 真实翻译）→ `pending_write` → `serve --once --flush-pipeline` 两阶段 → `ready` → 插件按附件 6/7 打开双 PDF；复用 `I66KY99J` 无重复条目、双语 PDF 字节已更新；默认库与 WAL 未变 |
| `m2-new-paper-chain.json` | `worker/validation/m2-new-paper/arxiv2612_17336/`（脚本 `m2_daily_new_paper.py`） | T0277：只给 arXiv id、不给源码，`scaffold.ps1` 抓 e-print 并编译新论文（26→34 页，11 个 tex）；真实翻译 → 两阶段 flush → `ready` → 插件按附件 11/12 打开双 PDF；新父条目 `4LAAWENN`（itemId 9）与旧论文不冲突；默认库未变 |
| `m2-weekday-tick.json` | `worker/validation/m2-weekday-tick/result.json`（脚本 `m2_weekday_tick.py`） | T0277：tick 按**被 tick 的日期**取当日 feed（`submittedDate:[YYYYMMDD0000 TO YYYYMMDD2359]`）：2026-12-10 真实 200 篇、`localDate=2026-12-10`；同日重放 `created=false`；2026-12-11 镜像无投稿（0 篇，空 issue 属正确行为） |
| `m2-crash-recovery.json` | `worker/validation/m2-new-paper/arxiv2612_17336/runtime.jsonl` | T0277：Worker 在 `writing` 阶段被杀后 Job 停在无租约的 `writing`；`reclaim_expired` 扩展回收 `writing → pending_write`，且 `runtime.step` 每轮调用回收（此前生产路径从不调用）；真实 tick 记录 `reclaimed=[job-2ae7…]` |
| `m2-auto-select-full-chain.json` | `worker/validation/m2-auto-select/`（scratch ledger；用户授权提升） | T0284：修复单文件根目录论文构建后，自动选题 Job `arxiv:2612.16566` 真实构建 37→47 页、正文 145 段、`\zhcap` 30/30、97,079 tokens；插件内写回 `preprint` 父条目 `HMRHP4LF`（itemId 17、附件 18/19、note 20），Worker 置 `ready`，gate 探针按 attachmentId 打开双 PDF；默认库大小/mtime/WAL 未变，prefs 恢复 |
| `m2-daily-task-fix.json` | `integration/paperloop_daily.ps1`（用户授权提升） | T0285：2026-12-15 09:00 计划任务 exit 1 的根因是 `Start-Process` 传含空格路径未加引号；修复并保留 UTF-8 BOM；实际触发注册任务于 09:06:45 成功（LastTaskResult 0、Zotero 启动、建出 2026-12-15 空 issue），任务定义未修改/删除 |
| `m2-build-fallback.json` | `worker/paperloop_worker/auto_select.py`、`runtime.py`、插件 controller（用户授权提升） | T0286：论文级构建失败后在同一 issue 按画像换下一篇（`--fallback-max` 默认 1；`ENV_DEPENDENCY_MISSING`/`CONTRACT_MISMATCH`/`BUDGET_EXCEEDED`/`CANCELLED` 不换篇），发出 `job.failed` 事件并写入 tick `buildFailures`/`fallbacks`，插件对失败 Job 弹提示；degraded 仍不冒充 ready；Worker 270/270、插件 125/125 |
| `m2-budget-guard.json` | `worker/paperloop_worker/http_translator.py` + 契约/测试（用户授权提升） | T0287：`--max-build-tokens`（默认 200000）/`PAPERLOOP_TRANSLATOR_MAX_TOKENS` 预算上限；请求前/响应后检查；HTTP 422 `budget_exceeded` 映射 `BUDGET_EXCEEDED` 不重试；JobRunner 预算错误码、正文+标题 usage 合并；真实网关 1 次请求 247 tokens 触发 `BUDGET_EXCEEDED`，第二段未请求；新增 fixture `jobs/budget_exceeded.json` |
| `ui-review-20261217/` | `plugin/demo/index.html` 无头 Edge 渲染（脚本 [probe.mjs](ui-review-20261217/probe.mjs)，说明见 [README.md](ui-review-20261217/README.md)） | T0313：2026-12-17 工作台界面走查证据 —— 5 个 fake 场景 × 1150/760px + 暗色共 18 张截图、3 份 DOM 度量 JSON；**fake 数据、非真实 Zotero**，用于 `docs/UI_IMPROVEMENT_PLAN.md` 的现状对照 |
| `ui-0-20261217/` | 隔离实例 `integration/zotero-m1` 真实 UI（XPI `e85f99cd…` 与最终 `d00b8382…`，真实 FileBridge 快照） | T0314：UI-0 真实标签页截图 7 张 —— 批次 B/A 后 3 张、批次 C/D 完成后 4 张；三栏独立滚动、真实模式无演示文案、阅读队列右侧抽屉、任务卡折叠诊断与真实质量摘要、手动对账与后台轮询、菜单文案与标签页图标；含启动方式、startupCache 与标签页恢复的坑；说明见 [README.md](ui-0-20261217/README.md) |

> 早期阻塞版 gate 报告（原索引中的 `plugin-gate-report-blocked.json`）未归档：随后成功运行覆盖了同一路径，仓库与本地均无该文件；相关文字记录见 [M2_ACCEPTANCE.md](../M2_ACCEPTANCE.md) 的附条件说明。上表已改为成功版与本次复跑报告。

这些快照只含脱敏结果和绝对路径，不含 API key、cookie、local API 写 key 或 uploadKey。
