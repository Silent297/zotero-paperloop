# zotero-daily-paper · 断点

> 项目：`zotero-daily-paper` ｜ 更新：2026-12-15 12:00 by dsh:lead（T0264–T0289 · T0295） ｜ 台账：T0247 · T0248 · T0249 · T0250 · T0251 · T0252 · T0253 · T0254 · T0255 · T0260 · T0261 · T0262 · T0263 · T0264 · T0265 · T0266 · T0267 · T0268 · T0269 · T0270 · T0271 · T0272 · T0273 · T0275 · T0276 · T0277 · T0278 · T0279 · T0280 · T0281 · T0282 · T0283 · T0284 · T0285 · T0286 · T0287 · T0288 · T0289 · T0295

## 目标

形成 Zotero 10 内每日推荐、论文选择、paper-bilingual-tex 双语 PDF 构建、自动入库与阅读反馈的一体化方案。M0、M1 门禁已通过；M2 自动化与故障恢复已完成，总验收为 **Go（附条件）**；Reader 实机与 gate 探针已在 T0252 复核关闭。每日调度已由用户授权并注册（`PaperLoopDaily`，每日 09:00），不写默认文库。项目已在子目录内建立 Git 基线与 M1 标签。

## 步骤

- [x] 完成现有方案、插件生态、Zotero 10 能力与中文社媒调研 — 2026-12-10 by qoder → `调研-Zotero每日论文推送插件.md`
- [x] 按真实 paper-bilingual-tex 契约完成一体化产品与技术构思 — 2026-12-10 by qoder → `设计构思-Zotero一体化论文工作流.md`
- [x] 由主 Agent 协调 MiniMax M4 前端与 Kimi K3.1-Pro 后端，产出详细分工计划 — 2026-12-10 by qoder → `分工计划-Zotero一体化论文工作流.md`
- [x] 用户确认开始推进，按推荐默认值进入 M0；真实文库写入和 M1 自动调度仍未授权 — 2026-12-10 by qoder。
- [x] M0：主 Agent 发布契约 v0.1、9 个 fixtures 和隔离验收模板，schema 验证全通过 — 2026-12-11 by qoder → `contracts/` `fixtures/` `integration/M0_ACCEPTANCE.md`
- [x] M0-T02：真实 arXiv 2504.19413 e-print、src 基线与 patched build 均通过，双方 23 页且零错误/缺字 — 2026-12-11 by qoder → `worker/validation/tex/mem0-kufxn2rc/result.json`
- [x] M0：MiniMax M4 交付插件骨架与 fake 工作台；主 Agent 复跑当前 116/116 tests 与 XPI 构建通过 — 2026-12-11 by qoder → `plugin/M0_EVIDENCE.md`
- [x] M0：真实插件 FileBridge + Python Worker 跨端提交/ACK/重放通过，只生成一个 Job — 2026-12-11 by qoder → `integration/results/bridge-smoke.json`
- [x] M0：ChatGPT 6.2 Sol（High）交付 Worker/文件 Bridge 与 TeX 基线；主 Agent 复跑 12/12 单测、9/9 fixtures 和幂等 demo 均通过 — 2026-12-11 by qoder → `worker/M0_EVIDENCE.md`
- [x] M0：隔离 Zotero 10.0.10 真实加载插件，tab/独立窗口、双 PDF attachment ID、清理 spike 均通过 — 2026-12-11 by qoder → `integration/zotero-m0/spike-report.json`
- [x] M0：主 Agent 完成 go/no-go；结论为 **M0 完成、M1 No-Go**，未通过项已记录 — 2026-12-11 by qoder → `integration/M0_ACCEPTANCE.md`

## M1 门禁清障（T0249）

- [x] LibraryWriter HTTP client/CLI 与 61 项故障测试；主 Agent 复跑 61/61、9/9 fixtures 与隔离 dry-run 通过 — 2026-12-11 by qoder → `worker/M1_LIBRARY_WRITER_EVIDENCE.md`
- [x] A4/A5：隔离实例 `GQ8niRhtqV07` 真实 Always Allow、父条目/导航/双 PDF 上传、独立回读、同包重放去重均通过；默认库大小与 mtime 未变 — 2026-12-11 by qoder → `integration/evidence/m1-write-execute.json`、`m1-write-replay.json`
- [x] Agent Runtime：7 项基础探针 + 并发 resume 探针通过；活动 thread 被 `active writer` 拒绝，取消后可恢复；Adapter 结论已归档 — 2026-12-11 by qoder → `integration/evidence/runtime-concurrency-report.json`、`docs/AGENT_RUNTIME_M1.md`
- [x] C1 self_shutdown：真实 M0 实例报告先落盘；shutdown 后 context/hosts/menu/tab 清空，主窗口存活，`errors=[]` — 2026-12-11 by qoder → `integration/evidence/lifecycle-self-shutdown.json`
- [x] C2 disable：`isActive=false/userDisabled=true`，XPI 保留；重启不重跑；重装恢复 active — 2026-12-11 by qoder → `integration/evidence/lifecycle-disable.json`、`lifecycle-reenabled.json`
- [x] C3 uninstall：XPI 与 registry 条目移除，addon 不存在；重启无 startup；已重装恢复 — 2026-12-11 by qoder → `integration/evidence/lifecycle-uninstall.json`
- [x] C4 多窗口：窗口/注册 1→2→1，无重复注册，第二窗口正常关闭 — 2026-12-11 by qoder → `integration/evidence/lifecycle-multiwindow.json`
- [x] D1/D2：汇总 M1_ACCEPTANCE / _progress / 台账 / 标签，M1 结论 Go；自动调度仍不启用 — 2026-12-11 by qoder → `integration/M1_ACCEPTANCE.md`、`docs/AGENT_RUNTIME_M1.md`

## M2 自动化与故障恢复（T0251）

- [x] M2-0.1 只读审计：确认 M1 手动闭环尚未实现；M2 不能直接开始每日调度 — 2026-12-11 by qoder → `integration/M2_READINESS.md`、`docs/M2_PLAN.md`
- [x] M2-0.2a Job 控制原语：`claim_next_job` 单事务 claim、`update_job` 全量 artifact 替换、pending/ready 门禁；新增 6 项测试 — 2026-12-11 by qoder → `worker/paperloop_worker/ledger.py`、`worker/tests/test_job_control.py`
- [x] M2-0.2b 阶段循环骨架：`JobRunner` 支持注入阶段/writer、failed/pending/cancelled/ready 语义与 ready 门禁；7 项测试 — 2026-12-11 by qoder → `worker/paperloop_worker/job_runner.py`、`worker/tests/test_job_runner.py`
- [x] M2-0.3a 单一 arXiv 源/日报：Atom 解析、稳定 candidateId、不可变 issue、重复 tick 不新增；离线与真实 arXiv 均跑通 — 2026-12-11 by qoder → `worker/paperloop_worker/source_arxiv.py`、`daily_issue.py`、`integration/evidence/m2-daily-issue.json`、`m2-live-daily-issue.json`
- [x] M2-0.3b 画像 scorer：`keyword-profile-v1` 可复算评分；真实 arXiv + profile 生成 2 个 56/A 可选候选；Worker 86/86 — 2026-12-11 by qoder → `worker/paperloop_worker/scorer.py`、`integration/evidence/m2-live-profile-issue.json`
- [x] M2-0.4a TeX 适配器：可注入 translator；真实 `patch→apply_zh2→latexmk→双 checker` 迷你文档通过（源/双语 1 页）；caption 插入通过；无 caption 返回 degraded — 2026-12-12 by qoder → `worker/paperloop_worker/paper_bilingual.py`、`integration/evidence/m2-tex-mini-result.json`
- [x] M2-0.4b-1 caption 自动链路：`scan_captions` 提取 `\caption`/`\captionof`（嵌套花括号、跳过注释），`BuildSpec.caption_translator` 自动翻译，`add_captions` 强制 `插入 N/N` 否则 `CAPTION_INCOMPLETE`；迷你 caption 文档 1→1 页 `built`，缺翻译 `degraded`；Worker 102/102 — 2026-12-12 by dsh:lead → `worker/paperloop_worker/paper_bilingual.py`、`integration/evidence/m2-caption-auto-result.json`
- [ ] M2-0.4b 真实翻译通道：Codex CLI 不可用（MCP error/超时），改用 OpenAI-compatible 本地网关真实翻译迷你文档，1→1 页、双 checker 通过；真实 arXiv scaffold 未翻译；Worker 98/98；真实 arXiv 2612.17347 scaffold 21→22 页、双 checker（skip_translation）— 2026-12-12 by qoder → `worker/paperloop_worker/http_translator.py`、`integration/evidence/m2-tex-real-llm-result.json`、`m2-arxiv-scaffold-result.json`
- [x] M2-0.4b-2 真实引言翻译，7/7 段，7,081 token，翻译 63.04 秒，21→22 页且双 checker 通过，单节产物为 `degraded`。Worker 105/105。2026-12-12 by dsh:lead → [单节证据](integration/evidence/m2-arxiv-section-result.json)
- [x] M2-0.4b-3 真实整篇：13 个正文文件、`\zh` 83、`\zhcap` 13/13（含跨行标题）、21→30 页、双 checker 通过；正文 70,909 token + 标题 12,317 token — 2026-12-12 by dsh:lead → `integration/evidence/m2-arxiv-full-result.json`
- [x] M2-0.5 适配层：`pipeline.py` 把 Job 串成 `selected→confirming_paper→scaffolding→translating_sections→verifying→writing`，artifact 带 checker 质量、writer 返回真实 resultItem；真实 Job 构建已完成（13/13 译文缓存命中、`built`、30 页、双 checker）— 2026-12-12 by dsh:lead → `worker/paperloop_worker/pipeline.py`
- [x] M2-0.5 写回：真实 Job → 隔离库 `I66KY99J`（itemId 5），双 PDF + 导航 note，Job `ready`；同一结果包重放两次零新增，回读 3 子项 — 2026-12-12 by dsh:lead → `integration/evidence/m2-pipeline-result.json`、`m2-replay-check.json`
- [x] M2-0.6 插件真实链路：真实 FileBridge 读到 `ready` Job（`I66KY99J`），按 `attachmentId 6/7` 打开原版与双语 PDF（`openedKeys` 两条、notice=info）；插件 117/117 — 2026-12-12 by dsh:lead → `integration/evidence/plugin-gate-report.json`
- [x] M2-0.G 门禁：真实论文候选→选择→构建→写回→双 PDF 打开；默认库未变、重放零新增、失败路径齐全 — 2026-12-12 by dsh:lead → `integration/M2_ACCEPTANCE.md`
- [x] M2-1 自动化核心：`scheduler.py` 幂等 tick、停机补跑（lookback 约束）、真实 pending flush；默认 `enabled=False`；Worker 134/134 — 2026-12-12 by dsh:lead → `integration/evidence/m2-scheduler-result.json`
- [x] M2-2a/b 租约与恢复：ledger v2（`leases`/`cancels`）、崩溃回收保留 attempt、持久取消意图 + 阶段边界取消、runner 持租约并心跳 — 2026-12-12 by dsh:lead → `worker/tests/test_recovery.py`
- [x] M2-2c 恢复：ledger v3 checkpoint、按阶段续跑、attempt 上限拒绝、时间预算；`job.cancel`/`job.retry` 命令 — 2026-12-12 by dsh:lead → `integration/evidence/m2-recovery-result.json`
- [x] M2-3 多源与版本：OpenAlex 适配器 + 跨源去重（arXiv 优先、保留 also_seen_in）+ 候选身份 + stale 失效 — 2026-12-12 by dsh:lead → `integration/evidence/m2-multi-source-result.json`
- [x] M2-4 历史与反馈：只读快照历史、阅读队列与机器队列分离、显式画像应用（不学习关键词） — 2026-12-12 by dsh:lead → `integration/evidence/m2-history-result.json`
- [x] M2-3 多源已接入调度（`Scheduler(extra_fetches=…)`，去重后截断候选）— 2026-12-12 by dsh:lead
- [x] M2-5 M2 总验收：结论 **M2 Go（附条件）**，含核对命令与已知限制 — 2026-12-12 by dsh:lead → `integration/M2_FINAL_ACCEPTANCE.md`
- [ ] M2-0.G 与 M2-1～M2-5 按规划推进；M2-0.G 通过前不启用每日定时。
- [x] M2 交接文档：当前能力、阻塞、复现命令、下一步顺序与安全边界 — 2026-12-12 by qoder → `docs/HANDOFF_M2.md`

## M2 复核实测（T0252）

- [x] Reader 实机复核：隔离实例中原版 `QI3K8R9B`（21 页）与双语 `QQ9CVS8I`（30 页，9/30 中文对照）均在真实 Reader 中渲染；用户确认只需单个双语对照标签，不要求双标签；Zotero 10 复用单标签，`readerTabs` 探测不可靠 — 2026-12-12 by dsh:lead → `integration/evidence/m2-reader-verification.json`
- [x] gate 探针关闭：`gate.enabled=false`、`reportPath` 恢复；重启后无 Reader 自动打开，历史 gate 报告未重写 — 2026-12-12 by dsh:lead → `integration/evidence/m2-gate-probe-disabled.png`
- [x] 证据提升与索引修正：新增 Reader/gate 证据 8 项；`evidence/README.md` 补成功版 gate 报告并注明阻塞版未归档 — 2026-12-12 by dsh:lead → `integration/evidence/README.md`
- [x] 验收文档回写：M2 总验收附条件 1 关闭；0.G 追加复核补记 — 2026-12-12 by dsh:lead → `integration/M2_FINAL_ACCEPTANCE.md`、`integration/M2_ACCEPTANCE.md`

## 常规 Worker 入口（T0253）

- [x] `serve` 守护循环：Bridge 轮询 + tick + flush，支持 `--once` / `--enable-schedule`，状态 JSON 与 JSONL 日志 — 2026-12-12 by dsh:lead → `worker/paperloop_worker/runtime.py`、`worker/paperloop_worker/__main__.py`
- [x] 单实例锁：OS 文件锁 + owner 文件；第二个进程退出码 3 — 2026-12-12 by dsh:lead → `worker/paperloop_worker/runtime.py`
- [x] 作用域 flush：Bridge/Scheduler 把 `(jobId, scope)` 传给 flush；pipeline flush 对 profile/server 不匹配返回 `scope_mismatch` — 2026-12-12 by dsh:lead → `worker/paperloop_worker/runtime_flush.py`
- [x] ACK 重放：外部写入成功后 ACK 未提交，重启重放 ACK `completed` 且外部写仍为 1 次 — 2026-12-12 by dsh:lead → `worker/tests/test_scheduler.py`
- [x] 测试与证据：Worker 199/199；离线 CLI 同日重放；证据提升 — 2026-12-12 by dsh:lead → `integration/evidence/m2-runtime-result.json`
- [x] 真实隔离 daemon flush：`serve --once --flush-pipeline` 将 `job-schedule-flush-1` 从 `pending_write` 推到 `ready`，复用 `I66KY99J` 与附件 6/7，回读 3 个子项，默认库未变 — 2026-12-12 by dsh:lead → `integration/evidence/m2-runtime-real-flush.json`

## 租约/预算/取消（T0254）

- [x] 租约 fencing：`update_job`/`save_checkpoint`/`clear_checkpoint` 接受 `lease_owner`；过期或易主 owner 抛 `LeaseLost`，写入完成后也不能标记 ready — 2026-12-12 by dsh:lead → `worker/paperloop_worker/ledger.py`、`worker/paperloop_worker/job_runner.py`
- [x] 预算硬上限：`max_tokens`/`max_cost`/`max_turns`，`StageOutput.usage` 累计到 `job.cost`；超限 failed、`retryable=false` — 2026-12-12 by dsh:lead → `worker/paperloop_worker/job_runner.py`
- [x] 中途取消：handler 可接收 `StageContext` 轮询；builder 在 section 边界检查 `cancel_check`；取消走 cancelled 并清理意图 — 2026-12-12 by dsh:lead → `job_runner.py`、`paper_bilingual.py`、`pipeline.py`
- [x] 测试与证据：Worker 210/210；租约旧 owner 更新/checkpoint 拒绝、token/cost/turn 超限、handler 与 builder 取消 — 2026-12-12 by dsh:lead → `integration/evidence/m2-budget-result.json`
- [ ] 真实 translator 的 token/成本与单次阻塞 HTTP 调用内取消尚未实测（网关环境未配置）。

## 版本与多源常规入口（T0255）

- [x] `Scheduler.tick` 用本次 fetch 记录调用 `check_versions`；`serve` 支持 `--openalex` / `--openalex-json`，默认仍单源 — 2026-12-12 by dsh:lead → `worker/paperloop_worker/scheduler.py`、`worker/paperloop_worker/__main__.py`
- [x] 构建构件记录 `quality.sourceVersion` / `sourceUpdated`；`apply_version_checks` 只对有记录的 ready 双语构件判 stale — 2026-12-12 by dsh:lead → `worker/paperloop_worker/multi_source.py`、`pipeline.py`
- [x] 测试与证据：Worker 213/213；v1→v2 使 Job `degraded`、双语 artifact `stale`；CLI 两源 issue — 2026-12-12 by dsh:lead → `integration/evidence/m2-version-result.json`
- [ ] 真实 OpenAlex 常规联网 tick 仍需单独复跑。

## 插件活动面板（T0260）

- [x] Snapshot 增加可选 `queues {machine, reading}`；`Ledger.snapshot()` 发布机器队列与阅读队列 — 2026-12-13 by dsh:lead → `contracts/v0.1/paperloop.schema.json`、`plugin/src/contracts/paperloop.schema.json`、`worker/paperloop_worker/ledger.py`
- [x] 工作台新增历史/阅读队列只读面板；Job 卡新增“有帮助/没帮助”评分按钮，提交 `feedback.submit`（`appliedToProfile=false`）— 2026-12-13 by dsh:lead → `plugin/src/ui/workbench.ts`、`plugin/src/ui/controller.ts`
- [x] 测试与构建：Worker 213/213、插件 119/119、typecheck 通过、XPI `b9418215…` 构建成功（T0261 FTL 修复后）— 2026-12-13 by dsh:lead → `integration/evidence/m2-plugin-activity.json`
- [x] 真实 Zotero 截图已取得：FTL 根 `locale/` 修复后菜单/工作台可见，见 T0261 与 `m2-plugin-menu.png`、`m2-plugin-activity-ui.png`。

## 插件真实 UI 复核（T0261）

- [x] Browser Console 定位 FTL 资源缺失：改为 XPI 根 `locale/zh-CN/paperloop.ftl`，并用 `insertFTLIfNeeded("paperloop.ftl")` 相对名加载。
- [x] 真实 Zotero 隔离实例：Tools 菜单出现 `PaperLoop 工作台（M0 演示）`，可打开 `PaperLoop` tab。
- [x] 真实 UI 可见：原文/双语打开按钮、`有帮助/没帮助` 评分按钮、历史日报与阅读队列（候选 + 备注）。
- [x] 截图证据：`integration/evidence/m2-plugin-menu.png`、`integration/evidence/m2-plugin-activity-ui.png`；spike 原生路径也可写。
- [x] 测试与构建：Worker 213/213、插件 119/119，XPI `b9418215…` 已装入隔离 profile。

## 阅读队列操作（T0262）

- [x] 契约新增 `reading.enqueue` / `reading.dequeue`（canonical + plugin schema + CommandName）— 2026-12-13 by dsh:lead → `contracts/v0.1/paperloop.schema.json`、`plugin/src/contracts/types.ts`
- [x] Bridge dispatch：校验 kind/target/note，调用 `Ledger.enqueue_reading` / `dequeue_reading` — 2026-12-13 by dsh:lead → `worker/paperloop_worker/bridge.py`
- [x] 插件：候选详情“加入阅读队列”按钮；队列行“移出”按钮 — 2026-12-13 by dsh:lead → `plugin/src/ui/workbench.ts`、`plugin/src/ui/controller.ts`
- [x] 测试与构建：Worker 214/214、插件 120/120，XPI `4d9b8376…` 已装入隔离 profile — 2026-12-13 by dsh:lead → `integration/evidence/m2-reading-queue.json`
- [ ] 新加入/移出按钮未单独重截真实 UI；现有活动面板截图早于该 XPI。

## 交接文档（T0263）

- [x] 重写 `docs/HANDOFF_M2.md`：当前 HEAD/测试/XPI/现场边界、T0252–T0262 结果、证据索引、接手首轮、下一阶段与已知坑 — 2026-12-13 by dsh:lead → `docs/HANDOFF_M2.md`、`integration/evidence/README.md`

## 接手复测与 M2 后修复（T0264–T0267）

- [x] T0264 阅读队列实机联验：真实插件按钮入队/出队，常驻 Worker 2 秒内 ACK（`added=true` / `removed=true`），快照与 UI 队列 1→2→1；补“加入阅读队列”“移出”真实截图 — 2026-12-13 by dsh:lead → `integration/evidence/m2-reading-queue-live.json`、`m2-queue-two-items.png`、`m2-queue-after-dequeue.png`、`m2-add-to-reading-queue.png`
- [x] T0265 真实 OpenAlex tick：双源 issue 创建、同日重放幂等；发现 OpenAlex 只按日期取全库，候选全是天文观测记录 — 2026-12-13 by dsh:lead → `integration/evidence/m2-openalex-topic-filter.json`
- [x] T0267 修复 OpenAlex 主题过滤：arXiv 分类映射 OpenAlex subfield、无过滤抓取直接拒绝、profile 多分类用 OR；Worker 217/217、fixtures 9/9；真实 tick 候选回到 CS/AI — 2026-12-13 by dsh:lead → `worker/paperloop_worker/multi_source.py`、`integration/evidence/m2-openalex-topic-filter.json`
- [x] 适配器补 `ids.arxiv` 解析：OpenAlex 记录现在带 arXiv ID/版本（含 `10.48550/arxiv.*` DOI 回退），跨源去重从“仅标题”变为精确匹配；Worker 219/219 — 2026-12-13 by dsh:lead → `worker/paperloop_worker/multi_source.py`、`worker/tests/test_multi_source.py`
- [x] T0269 工作日双源跨源去重：2026-12-10 真实 arXiv 200 条 + OpenAlex 1574 条（AI+CV，8 页）合并；118 次按 arXiv ID 精确合并（3 篇目标论文全部命中）；默认 25 条深度 0 次 — 2026-12-13 by dsh:lead → `worker/tools/m2_weekday_dedupe.py`、`integration/evidence/m2-weekday-dedupe.json`
- [x] OpenAlex 定向补抓（`serve --openalex-targeted`）：按 `ids.arxiv` 批量查询，真实 200 篇 arXiv **全部**补齐 OpenAlex ID（10 批）；默认 25 条 day dump 仍 0 命中；现已设为 `--openalex` 默认，旧行为用 `--openalex-day-dump`
- [x] OpenAlex 读取重试：`IncompleteRead`/`URLError` 最多重试 3 次；日抓取 tick 由失败变为成功（同 feed 2/200 命中，对照定向 200/200）— 2026-12-13 by dsh:lead → `worker/paperloop_worker/multi_source.py` — 2026-12-13 by dsh:lead → `worker/paperloop_worker/multi_source.py`、`integration/evidence/m2-targeted-openalex.json`
- [x] 整篇真实网关构建：预算恢复后用 `ustc/qwen-flash` 完成（`group/paper-translation` 大请求 600s 超时后切换）；21→30 页、`\zh` 83、`\zhcap` 13/13、双 checker、**40,487 tokens / 30 调用 / 690.8s** — 2026-12-13 by dsh:lead → `worker/validation/m2-arxiv-full/result.json`、`integration/evidence/m2-arxiv-full-real-gateway.json`
- [x] T0268 真实 translator 预算/调用内取消：本地网关 `group/paper-translation` 实测真实翻译（413 tokens / 3.24s）；`max_tokens=50` 触发 `failed`（391 > 50，retryable=false）；20 段请求在 0.43s 内取消；Worker 221/221；密钥只在进程环境变量、未入库 — 2026-12-13 by dsh:lead → `worker/paperloop_worker/http_translator.py`、`paper_bilingual.py`、`integration/evidence/m2-translator-real.json`
- [x] T0266 插件重启不加载：根因是 `-jsconsole` 启动时序（AddonManager 激活晚于 `Zotero.Plugins.init`）；普通启动两次均记录 `bootstrap startup` 与 `register main window`，补载脚本保留为 console 会话兜底 — 2026-12-13 by dsh:lead → `integration/evidence/m2-plugin-load-rootcause.json`
- [ ] T0266 上游反馈：是否把 `-jsconsole` 下的插件加载时序问题报给 Zotero（未做，需用户决定）
- [ ] 默认库 WAL：09:25 与 12:16 两次误连使 WAL 393KB→4.8MB；用户选择保持现状，主库未改 — 2026-12-13 by dsh:lead（见已知坑）

## 交接文档（T0275）

- [x] 重写 `docs/HANDOFF_M2.md`：基线 `1266efe`、Worker 224/224、fixtures 9/9、插件 120/120、T0264–T0273 结果、P0/P1/P2 剩余任务、首轮命令与更新后的已知坑（`-jsconsole`、网关预算/超时、OpenAlex 定向与重试、默认库 WAL）— 2026-12-13 by dsh:lead → `docs/HANDOFF_M2.md`、`_progress.md`

## 真实日更全链路（T0276）

- [x] 真实译文进入 Job：`m2_daily_real_chain.py build` 新建 Job，`translation_cache=True` 但构建目录全冷；正文 49 次调用 / 25,308 tokens / 342.8s，标题 11 次 / 5,211 tokens / 75.5s；13 节中 10 节本次新译（3 节复用已付费缓存），`\zhcap` 13/13 真实翻译、缓存 0 命中；21→30 页、双 checker 通过，Job 停在 `pending_write` — 2026-12-13 by dsh:lead → `worker/tools/m2_daily_real_chain.py`
- [x] runtime flush 两阶段：`serve --once --flush-pipeline` 第 1 次 82.1s 写入成功但 `pending_write`（Zotero 10 不回数字 ID），`ids` 只读回读后第 2 次 0.93s → `ready`；复用 `I66KY99J`（itemId 5, version 23）与附件 6/7，无重复条目 — 2026-12-13 by dsh:lead → `worker/validation/m2-daily-chain/flush-1.json`、`flush-2.json`
- [x] 插件真实打开：gate 报告 `jobFound=true`/`jobState=ready`/`bridgeKind=file`，原文与双语均 `settled=ok`（附件 6/7）；只读回读 3 个子项；默认库 `42,762,240` bytes 与 WAL `4,820,456` 均未变；gate 已关闭并恢复 prefs，Zotero 已停止 — 2026-12-13 by dsh:lead → `integration/evidence/m2-daily-real-chain.json`
- [x] 翻译容错：`ustc/qwen-flash` 在 7 段请求上并成 4 行、长段落折成两行都会触发 `TRANSLATION_COUNT_MISMATCH`；翻译层改为单段多行合并并计入 `joinedBlocks`（多段错位仍按原契约失败），新增 2 条用例，Worker 224→226 — 2026-12-13 by dsh:lead → `worker/paperloop_worker/http_translator.py`、`worker/tests/test_http_translator.py`
- [x] 模型策略实测：`group/paper-translation` 在 `4_proposed` 上 600s 超时重试、20 分钟未完成；改用 `ustc/qwen-flash` + `PAPERLOOP_TRANSLATOR_CHUNK=1` 后 8 分钟完成整篇 — 2026-12-13 by dsh:lead

## 新论文获取、工作日 tick 与崩溃恢复（T0277）

- [x] 按 arXiv id 获取并构建新论文：`m2_daily_new_paper.py` 只给 `arxiv_id`、不给 `source_dir`，走 `scaffold.ps1` 抓 e-print 并基线编译，再走真实翻译（chunk=1）；26→34 页、11 个 tex、Job 到 `pending_write` — 2026-12-13 by dsh:lead → `worker/tools/m2_daily_new_paper.py`、`integration/evidence/m2-new-paper-chain.json`
- [x] 新论文写回与打开：两阶段 flush 后 `ready`（父条目 `4LAAWENN` / itemId 9，附件 11/12），插件 gate 打开双 PDF；与旧论文不冲突，默认库未变 — 2026-12-13 by dsh:lead
- [x] 按真实日期的工作日 tick：`fetch_entries_for_day` 用 `submittedDate:[YYYYMMDD0000 TO YYYYMMDD2359]` 取当日 feed，`serve`/`daily-issue` 都改为按被 tick 的日期取数；2026-12-10 真实 200 篇、`localDate=2026-12-10`，同日重放 `created=false`，12-11 镜像无投稿 → 空 issue — 2026-12-13 by dsh:lead → `worker/tools/m2_weekday_tick.py`、`integration/evidence/m2-weekday-tick.json`
- [x] 契约补 `QUALITY_DEGRADED`：降级构建此前无法落盘（`Job /error` anyOf 失败、runner 直接崩），现按该码干净 `failed`；canonical + plugin schema + `types.ts` 同步 — 2026-12-13 by dsh:lead → `contracts/v0.1/paperloop.schema.json`
- [x] 构建重试幂等：`_prepare_build` 一律从 `src/` 重建，避免重试时在已插入 `\zh` 的 `build/` 上重复插入 — 2026-12-13 by dsh:lead → `worker/paperloop_worker/paper_bilingual.py`
- [x] 长标题被当正文：caption 覆盖的 run 一律跳过（`caption_line_ranges`），且守卫改为按空白归一化比较；`apply_zh2` 改用“守卫后”的行文件 — 2026-12-13 by dsh:lead
- [x] 崩溃回收：`reclaim_expired` 回收无租约的 `writing`（回 `pending_write`，不重放构建），`runtime.step` 每轮调用回收（此前生产路径从不调用）— 2026-12-13 by dsh:lead → `integration/evidence/m2-crash-recovery.json`
- [x] 插件 prefs 前缀缺陷：`m2_set_plugin_prefs.py` 原写裸 `paperloop.*`（插件不可见），改为直写 `extensions.zotero.paperloop.*` — 2026-12-13 by dsh:lead
- [x] 测试：Worker 226→**234/234**、fixtures 9/9、插件 120/120 — 2026-12-13 by dsh:lead

## 每日调度闭环（T0278）

- [x] runtime 增加构建步骤：`runtime_build.py` 领取 queued Job → scaffold → 真实翻译 → 写入；`serve` 每轮顺序改为 reclaim → tick → **build** → flush（`--build-max` 控制每轮数量）— 2026-12-13 by dsh:lead → `worker/paperloop_worker/runtime_build.py`、`worker/paperloop_worker/runtime.py`
- [x] 构建与写回共用产物命名：`artifact_per_candidate` 时统一为 `build/<base>-<candidateId>`，否则 flush 找不到 note/PDF — 2026-12-13 by dsh:lead → `worker/paperloop_worker/runtime_flush.py`、`pipeline.py`
- [x] `job.retry` 不再重放 `writing`：构建产物已在时只回 `pending_write`（此前会进入没有 `writing` 处理器的构建循环并 `INTERNAL_ERROR`）— 2026-12-13 by dsh:lead
- [x] 标题翻译分块 + 消毒：一次 9+ 条会让模型重复输出（9→11 行）；`\` + 中文（`\与`）会被 TeX 当未定义控制序列，构建器现删除非 ASCII 前的反斜杠 — 2026-12-13 by dsh:lead
- [x] `serve` 新增 `--gateway-file/--gateway-model/--gateway-chunk/--zotero-db/--tick-date/--build-max`；网关密钥只进进程环境 — 2026-12-13 by dsh:lead
- [x] 每日入口脚本：`integration/paperloop_daily.ps1`（起隔离 Zotero → 一次 Worker 周期 → 可选停止）— 2026-12-13 by dsh:lead
- [x] 首次真实周期：真实构建（缓存命中）到 `pending_write`，写回停在 Zotero 授权弹窗（`not_authorized`，300s）；崩溃回收在同轮真实触发（`reclaimed=[job-32649a…]`）→ `integration/evidence/m2-schedule-loop.json`
- [x] 首次**无人值守写回**：改由 T0279 的插件内写入实现（`write.complete`），不再需要 Zotero 本地 API 授权弹窗（`paperloop.autoWrite=true`，启动即跑的 headless 写入器）
- [x] 测试：Worker 234→**242/242**、fixtures 9/9 — 2026-12-13 by dsh:lead

## 插件内写入（T0279）

- [x] 协议：快照之外新增 `<bridge>/writes/<jobId>.json`（Worker 写需求，含绝对路径）；新增命令 `write.complete`（插件回报 item/attachment 的 key+id）；`Ledger.complete_write` 校验角色齐全后把 Job 置 `ready` — 2026-12-13 by dsh:lead → `worker/paperloop_worker/runtime_build.py`、`bridge.py`、`ledger.py`、`contracts/v0.1/paperloop.schema.json`
- [x] 插件写入器：`applyWriteRequest` 在 Zotero 内建父条目 + 每角色一个附件 + 导航 note；`FileBridge.listWriteRequests()` 读取写需求；controller 在每次 refresh 后自动应用并回报 — 2026-12-13 by dsh:lead → `plugin/src/content/writer.ts`、`plugin/src/ui/controller.ts`
- [x] 无人值守启动：插件启动时若 `paperloop.autoWrite=true` 就起一个无 UI 的 WorkbenchController 并每 15s refresh（此前只有打开工作台标签才启动）— 2026-12-13 by dsh:lead → `plugin/src/content/plugin.ts`
- [x] 测试：Worker **246/246**（新增 write.complete 四例 + 构建发布写需求）、插件 **124/124**（新增 writer 三例 + controller 自动写入一例）
- [x] 实机闭环：插件建 `preprint` 条目 `4H68Q67R`（itemId 13）+ 两个 PDF（`9VIDJW9F`/14、`7DUBMW7W`/15）+ 导航 note（`5B9NUNFC`/16），提交 `write.complete`，Worker 置 `ready`；**全程无本地 API 授权弹窗**；陈旧 Job 已取消 — 2026-12-14 by dsh:lead → `integration/evidence/m2-in-plugin-write.json`
- [x] 三个实机坑：`journalArticle` 不认 `archiveID`/`publicationTitle`（改用 `preprint` 且字段容错）；Zotero 文件 API 拒绝混合分隔符（日志路径归一化）；日志读-改-写在并发 refresh 下丢行（改 IOUtils append + 串行队列）— 2026-12-14 by dsh:lead

## arXiv 抓取退避（T0280）

- [x] `source_arxiv` 重试：429/5xx/403-限流/URLError/Timeout/ConnectionError/IncompleteRead 最多 4 次，退避 5/15/45s，遵守 `Retry-After`（秒或 HTTP 日期），并保证请求最小间隔 3.5s — 2026-12-14 by dsh:lead → `worker/paperloop_worker/source_arxiv.py`
- [x] tick 韧性：抓取最终失败时 `tick` 返回 `status=fetch_failed` + `fetchFailed[day]`，**不把该日记入 state**，下一轮自动重试；已建 issue 的日子不受影响 — 2026-12-14 by dsh:lead → `worker/paperloop_worker/scheduler.py`
- [x] 真实复跑：限流解除后 2026-12-10 抓取 3.2s 成功；生产 tick（`--tick-date 2026-12-10`）建出 **200 候选** issue `issue-2026-12-10-live-demo-68ca9bde`；2026-12-14 镜像无投稿（0 条，空 issue 属正确）— 2026-12-14 by dsh:lead → `integration/evidence/m2-arxiv-retry.json`
- [x] 测试：Worker **251/251**、fixtures 9/9 — 2026-12-14 by dsh:lead

## 每日调度注册（T0281）

- [x] 注册 Windows 计划任务：`integration/register_daily_task.ps1` → 任务 `PaperLoopDaily`，每天 09:00，`StartWhenAvailable`，NextRun **2026-12-15 09:00**，动作是 `paperloop_daily.ps1` — 2026-12-14 by dsh:lead → `integration/register_daily_task.ps1`
- [x] 首轮真实日更（2026-12-14）：补跑 12-11/12/13 三个空 issue；当天抓取撞 **HTTP 429** 被记入 `fetchFailed` 且不记账；约 4 分钟后重试成功建出 `issue-2026-12-14-live-demo-49a1a5ed`（镜像无 12-14 投稿 → 0 候选） — 2026-12-14 by dsh:lead → `integration/evidence/m2-daily-run.json`
- [x] 启动器两个坑：PS 5.1 读无 BOM 的 .ps1 会按 ANSI 解析，`网关.txt` 字面量直接失效（已加 BOM）；`Invoke-WebRequest` 会被 Zotero 本地 API 断连（Python 正常），探测改用 TCP 端口 — 2026-12-14 by dsh:lead → `integration/paperloop_daily.ps1`
- [x] 测试：Worker **251/251**、fixtures 9/9、插件 124/124 — 2026-12-14 by dsh:lead

## 画像自动选题（T0282）

- [x] `auto_select.py`：策略（每轮最多 N 篇、要求 profile gate、可选最低分、动作过滤）+ 去重（候选已有任意 Job 即跳过）+ 按分数降序 — 2026-12-14 by dsh:lead → `worker/paperloop_worker/auto_select.py`
- [x] runtime 接入：tick 之后对**本轮新建**的 issue 选题 → 提交 `select.submit` → 同一轮 poll + 构建；重放的日子不重复选题 — 2026-12-14 by dsh:lead → `worker/paperloop_worker/runtime.py`
- [x] CLI/入口：`--auto-select/--auto-select-max/--auto-select-min-score/--allow-ungated`；`paperloop_daily.ps1` 默认带 `--profile` 与 `--auto-select` — 2026-12-14 by dsh:lead
- [x] 实跑：12-10 的 200 个评分候选中选中 **`arxiv:2612.16566`（63 分、C 级、gate 通过）**，建出 queued Job；同日重放 `autoSelect=null`、Job 数不变 — 2026-12-14 by dsh:lead → `integration/evidence/m2-auto-select.json`
- [x] 测试：Worker **258/258**（新增 auto_select 6 例 + runtime 接线 1 例）— 2026-12-14 by dsh:lead

## 交接文档（T0283）

- [x] 重写 `docs/HANDOFF_M2.md`：基线 `b467681`、Worker 258/258、fixtures 9/9、插件 124/124、XPI `259f816e…`、隔离/生产现场、T0276–T0282 结果、P0/P1/P2 剩余任务、首轮命令与已知坑（preprint 字段、原生分隔符、plog append、PS5.1 BOM、IWR→TCP、profileId 覆盖、既有 issue 挡同日评分 issue） — 2026-12-15 by dsh:lead → `docs/HANDOFF_M2.md`、`_progress.md`

## Git 基线（T0250）

- [x] 仅在 `zotero-daily-paper/` 初始化独立 `main` 仓库；父工作区仍无 Git — 2026-12-11 by qoder。
- [x] 添加 `.gitignore` / `.gitattributes`，排除 node_modules、构建产物、validation、隔离 Zotero profile/data、runtime probe 与密钥 — 2026-12-11 by qoder。
- [x] 首个基线提交 `fbba421`：120 files / 17,957 insertions；敏感模式扫描与 `git fsck` 通过 — 2026-12-11 by qoder → `.git`
- [x] 记录提交 `45f23c7`，标签 `baseline-2026-12-11`；工作区干净、无远程、仓库约 287 KiB — 2026-12-11 by qoder。

## 自动选题全链路实跑（T0284）

- [x] 修复单文件根目录论文构建：`_translate_sections` 不再把根目录主文件排除在正文翻译之外，`_verify` 保留根目录布局的空字符串，根目录英文完整性检查使用剔除生成 BILINGUAL PATCH 预导言块后的视图；新增单文件根目录回归测试 — 2026-12-15 by dsh:lead → `worker/paperloop_worker/paper_bilingual.py`、`worker/tests/test_paper_bilingual.py`
- [x] 测试：Worker **259/259**（新增 1 例）— 2026-12-15 by dsh:lead
- [x] 自动选题 Job `job-df463c6f0899403b97b89d5d5d0ab8a1`（`arxiv:2612.16566`）首次构建因单文件根目录缺陷在 `VERIFY_COUNTS_FAILED` 失败；修复后第 2 次尝试构建通过：原版 37 页 → 双语 47 页、`\\zh` 145 段、`\\zhcap` 30/30、counts/english 双 checker 通过，正文 146 调用 / 97,079 tokens / 1059.8s，标题复用首次缓存 — 2026-12-15 by dsh:lead → `worker/validation/m2-auto-select/chain-evidence.json`
- [x] 插件内自动写回：`autoWrite=true` 建 `preprint` 父条目 `HMRHP4LF`（itemId 17）+ 原版附件 18/`EVF2KJVG`、双语附件 19/`ICNSCQAF`、note 20/`RUDF9CSN`，提交 `write.complete` 后 Worker 置 Job `ready`；gate 探针打开双 PDF（openedKeys 两条、settled=ok），隔离 server `GQ8niRhtqV07` 回读 3 子项；默认库 `42,762,240` bytes / mtime 未变、WAL 0；prefs 已恢复 — 2026-12-15 by dsh:lead → scratch `write.json`、`gate.json`、`gate-report.json`
- [x] 测试：Worker 259/259、fixtures 9/9、插件 124/124；证据保留在 scratch，未提升到 `integration/evidence`（待用户确认） — 2026-12-15 by dsh:lead
- [x] 发现：2026-12-15 09:00 计划任务 `PaperLoopDaily` 实际触发但 exit 1（Zotero 未启动、生产状态未变）；根因是 `paperloop_daily.ps1` 传给 `Start-Process` 的启动脚本路径含空格未加引号，另立 T0285 修复

## 每日任务启动修复（T0285）

- [x] 修复 `paperloop_daily.ps1` 的 `Start-Process` 路径引号（`$launcherArg = '"' + $launcher + '"'`），保留 UTF-8 BOM 并通过 PowerShell 解析 — 2026-12-15 by dsh:lead → `integration/paperloop_daily.ps1`
- [x] 实际触发注册任务 `PaperLoopDaily` 验证：LastRunTime 2026-12-15 09:06:45、LastTaskResult **0**、Zotero 3 进程启动、生产 `localDate=2026-12-15` 建出 issue `issue-2026-12-15-live-demo-35813caa`（0 候选，镜像无数据）、下次运行 2026-12-16 09:00；任务定义未改未删；随后停止隔离 Zotero、默认库未变 — 2026-12-15 by dsh:lead → scratch `daily-task-fix-evidence.json`

## 构建失败换下一篇与通知（T0286）

- [x] 自动选题新增 `plan_issue`：同一 issue 内跳过已有 Job 的候选（含失败候选），按画像 gate/分数选下一篇 — 2026-12-15 by dsh:lead → `worker/paperloop_worker/auto_select.py`
- [x] runtime 构建失败处理：记录 `buildFailures`，对论文级失败自动提交 `select.submit` 并在同轮构建下一篇（`--fallback-max` 默认 1；`ENV_DEPENDENCY_MISSING`/`CONTRACT_MISMATCH`/`BUDGET_EXCEEDED`/`CANCELLED` 不换篇）；`BUDGET_EXCEEDED` 停止本轮后续构建；发出 `job.failed` 事件（含 `fallbackCandidateId`）；tick 写入 `fallbacks`/`budgetExceeded` — 2026-12-15 by dsh:lead → `worker/paperloop_worker/runtime.py`、`__main__.py`
- [x] 插件通知：新进入 `failed` 的 Job 在 Workbench refresh 时提示 `job.failedNotice` 错误；任务卡继续显示错误码/阶段/是否可重试 — 2026-12-15 by dsh:lead → `plugin/src/ui/controller.ts`、`plugin/src/i18n/zh-CN.ts`
- [x] 测试：Worker 270/270、插件 125/125、fixtures 10/10；证据 `worker/validation/m2-auto-select/fallback-evidence.json` — 2026-12-15 by dsh:lead

## 网关预算护栏（T0287）

- [x] translator 预算上限：`max_total_tokens`（env `PAPERLOOP_TRANSLATOR_MAX_TOKENS`），请求前/响应后检查，超限抛 `BUDGET_EXCEEDED`；HTTP 402/422 budget 映射为 `BUDGET_EXCEEDED` 不重试 — 2026-12-15 by dsh:lead → `worker/paperloop_worker/http_translator.py`
- [x] `serve --max-build-tokens`（默认 200000）同时约束 JobRunner 与 translator；JobRunner 的 token/cost/time/turn 预算失败改用 `BUDGET_EXCEEDED`；正文+标题 usage 合并计入 `Job.cost` — 2026-12-15 by dsh:lead → `__main__.py`、`job_runner.py`、`paper_bilingual.py`
- [x] 契约加入 `BUDGET_EXCEEDED`（canonical + plugin schema + types.ts + state-machine），新增 fixture `jobs/budget_exceeded.json`；真实网关小预算实测 1 次请求 247 tokens 触发 `BUDGET_EXCEEDED`，第二段未请求 — 2026-12-15 by dsh:lead → `budget-evidence.json`

## 契约、验收与交接文档刷新（T0288）

- [x] 契约新增 `BUDGET_EXCEEDED`（canonical/plugin schema/types.ts/state-machine），补租约丢失与 `stale` 说明；新增 `jobs/budget_exceeded.json`，插件 fixture 副本与校验器同步（10/10） — 2026-12-15 by dsh:lead → `contracts/v0.1/`、`fixtures/`、`plugin/src/fixtures/`
- [x] `M2_FINAL_ACCEPTANCE.md` §3 测试数刷新为 Worker 270/270、fixtures 10/10、插件 125/125；§5 更新错误码/多源/Zotero ID/单文件结构；新增 §8 T0284–T0289 结果表 — 2026-12-15 by dsh:lead → `integration/M2_FINAL_ACCEPTANCE.md`
- [x] `README.md` 与 `docs/HANDOFF_M2.md` 刷新当前状态、测试数、XPI `4450bb7d…`、每日任务实跑结果、新入口（`--fallback-max`/`--max-build-tokens`/`plan_issue`）、新坑与当前剩余 — 2026-12-15 by dsh:lead
- [x] 重建插件 XPI（SHA-256 `4450bb7d476a0d56c2e164009f63ff1d0dac8a4ec3e9fa3e718582014b08e731`）并安装到隔离 profile，两者哈希一致；插件 125/125 — 2026-12-15 by dsh:lead → `plugin/dist/paperloop-0.0.0.xpi`

## 证据提升（T0289）

- [x] 用户确认“全部”后，将 T0284–T0287 证据提升到 `integration/evidence/`：`m2-auto-select-full-chain.json`、`m2-daily-task-fix.json`、`m2-build-fallback.json`、`m2-budget-guard.json`；更新 `integration/evidence/README.md`（目录 80 个文件，索引链接 0 缺失） — 2026-12-15 by dsh:lead
- [x] 最终复测：Worker 270/270、fixtures 10/10、插件 125/125；默认库 `42,762,240` bytes / mtime `2026-12-14T01:43:53Z` / WAL 0；计划任务 LastRun 2026-12-15 09:06:45、LastTaskResult 0、NextRun 2026-12-16 09:00；Zotero 0 进程 — 2026-12-15 by dsh:lead

## GitHub 发布（T0295）

- [x] 添加 GitHub 远程 `Silent297/zotero-paperloop`（fetch 用用户给出的 HTTPS URL；本机 HTTPS 被重置，push URL 用 SSH 443，经 `ssh.github.com:443` 已验证身份 Silent297）；推送 `main` 至 `c7e4fb9`，远端 `refs/heads/main` 与 API 核对一致 — 2026-12-15 by dsh:lead
- [x] 推送前核对：工作区干净（271 个跟踪文件）、`网关.txt`/隔离 profile/data/validation/dist 均被忽略、凭据模式扫描 0 命中；仓库为 public，证据 JSON 含本地绝对路径但无密钥 — 2026-12-15 by dsh:lead

## 工作台界面整洁化计划（T0313）

- [x] 前端走查（源码 + 真实 Zotero 截图 + 无头渲染度量）并成文改进计划：批次 A 布局与正确性、批次 B 信息层级与降噪、批次 C 交互与反馈、批次 D 收尾；含验收口径、风险与 5 项待确认 — 2026-12-17 by dsh:lead → `docs/UI_IMPROVEMENT_PLAN.md`
- [x] 用户确认：批次顺序先 B 再 A→C→D、不并入 M3 计划 / 分工计划；走查证据归档（脚本 + 18 张截图 + 3 份度量 + README）并登记到 `integration/evidence/README.md` — 2026-12-17 by dsh:lead → `integration/evidence/ui-review-20261217/`
- [x] 用户确认阅读队列用右侧抽屉、轮询用自适应；实施已立项为 T0314 — 2026-12-17 by dsh:lead

## 工作台界面整洁化实施（T0314）

- [x] 批次 B：任务卡重构、`quality` 摘要、文案与本地化补齐、候选卡 pill 收敛、候选面板一次一期（含顺带的选中态修复）；插件 130/130，demo 截图自检 — 2026-12-17 by dsh:lead → `plugin/src/ui/workbench.ts`、`plugin/src/state/views.ts`、`plugin/src/i18n/zh-CN.ts`、`plugin/src/store/workbenchStore.ts`
- [x] 批次 A：演示文案只在 fake、三栏独立滚动、阅读队列右侧抽屉、提示条可关闭；插件 130/130，1150/760 截图自检 — 2026-12-17 by dsh:lead → `plugin/src/ui/workbench.ts`、`plugin/src/ui/workbench.css`、`plugin/src/ui/controller.ts`
- [x] 隔离 Zotero 真实截图核对批次 B/A（真实模式 0 处演示文案、三栏、右侧抽屉、真实质量摘要）；默认库 42,762,240 bytes / mtime 未变 — 2026-12-17 by dsh:lead → `integration/evidence/ui-0-20261217/`
- [x] 批次 C：自适应轮询（活跃 5 秒 / 空闲 60 秒 / 隐藏暂停）、操作即时反馈、面板级重渲染（焦点与滚动保持）、主题跟随；插件 135/135 — 2026-12-17 by dsh:lead → `plugin/src/ui/workbench.ts`、`plugin/src/ui/controller.ts`、`plugin/src/store/workbenchStore.ts`、`plugin/src/bridge/fakeBridge.ts`
- [x] 批次 D：菜单文案去掉"M0 演示"、标签页图标（条目类型名 `preprint`）、窄窗面板切换、README 界面说明、最终真实截图；修复手动对账后按钮卡在"对账中…"（新增 `snapshot/settled`）；插件 136/136 — 2026-12-17 by dsh:lead → `plugin/src/ui/workbench.ts`、`plugin/src/ui/controller.ts`、`plugin/src/store/workbenchStore.ts`、`plugin/src/content/host.ts`、`plugin/content/locale/zh-CN/paperloop.ftl`、`plugin/README.md`、`integration/evidence/ui-0-20261217/`

## 下一步

2026-12-17 by dsh:lead — T0314：UI-0 四个批次（B→A→C→D，18 项）全部完成并自检，插件 136/136；批次 B/A 与最终状态各拍了一轮隔离 Zotero 真实截图（`integration/evidence/ui-0-20261217/`，默认库未变）。本任务无剩余断点。后续项（不在 UI-0 内）：① 自定义标签类型没有 `restoreState` 钩子，上次会话留有 PaperLoop 标签页时重启会在 `tabs.js:611` 报错；② 替换 XPI 后要清隔离 profile 的 `startupCache`，否则 Gecko 脚本缓存会继续跑旧 bundle；③ `launch_isolated_zotero.ps1` 在本会话里启动即退出，最终截图改用同一参数直接启动。均未推送远端。

2026-12-17 by dsh:lead — T0313：工作台界面整洁化改进计划已成文（`docs/UI_IMPROVEMENT_PLAN.md`），只改插件前端，不动契约与 Worker。已确认 3 项：先做 B 再 A→C→D；不并入 M3 计划 / 分工计划；走查证据已归档到 `integration/evidence/ui-review-20261217/`。当前断点：① 阅读队列位置（右侧抽屉 / 底部折叠条）与轮询间隔（5 秒 / 10 秒 / 仅活跃任务）待用户确认，只影响批次 A 与 C；② 批次 B（UI-B1～B5）不依赖这两项，待用户授权后立项；③ 每批验收为 `npm test` + demo 5 场景截图 + 隔离 Zotero 真实截图。

2026-12-15 by dsh:lead — T0295：仓库已推送到 https://github.com/Silent297/zotero-paperloop （`main`，基线 `c7e4fb9`），git 提交因本机 HTTPS 重置改用 SSH 443 推送；本机 HTTPS fetch 仍可能被重置，可用 `git@github.com:Silent297/zotero-paperloop.git` 或 `ssh.github.com:443`。其余项目状态见上一节。

2026-12-15 by dsh:lead — T0286–T0289 完成：构建失败换篇+通知、网关预算护栏（`BUDGET_EXCEEDED`）、契约/验收/交接/README 刷新、证据提升（80 文件）；Worker 270/270、fixtures 10/10、插件 125/125、XPI `4450bb7d…`、`PaperLoopDaily` 已实跑成功。剩余长期项见 `docs/HANDOFF_M2.md` 的「2026-12-15 后续」节。

2026-12-15 by dsh:lead — T0284/T0285 完成后：① 自动选题→构建→写回→打开全链路已在 scratch 实跑通过（Job `job-df463c6f…`，预印本 `HMRHP4LF`，证据留 scratch，待确认是否提升）；② 单文件根目录论文构建缺陷已修复，Worker 259/259；③ 09:00 计划任务启动失败已修复并由注册任务实跑验证，2026-12-15 issue 已建；④ 仍待：任意论文鲁棒性（编译失败/多文件结构）、网关预算护栏、M2 契约与文档刷新、证据提升确认。每日任务定义未改未删。

2026-12-15 by dsh:lead — 交接（T0283）：T0276–T0282 完成，日更主干全线已通：真实译文进 Job → `serve` 每轮 reclaim/tick/build/flush → 插件内写入（无授权弹窗）→ 画像自动选题 → arXiv 退避重试 → Windows 任务 `PaperLoopDaily`（每日 09:00，尚未首次运行）已注册。历史 M2 验收仍为 **Go（附条件）**。当前断点：① **一次完整的“自动选中→构建→写回”实跑**（生产 ledger 无 queued Job；`arxiv:2612.16566` 只在 scratch ledger 里 queued，需要带 `--build-max 1` 的 30 分钟构建）；② 既有 issue 会挡住同日评分 issue（要用新 ledger 或新 profileId）；③ 任意论文鲁棒性（编译失败/多文件结构 → `QUALITY_DEGRADED`）；④ 网关预算护栏（$30/3h 无告警）；⑤ M2 契约遗留与 `M2_FINAL_ACCEPTANCE.md` §3/§5 刷新；⑥ 镜像数据止于 2026-12-10，空日报是正确结果。详见 `docs/HANDOFF_M2.md`。本节为当前断点，早期记录保留供追溯。

## 已知坑

- `paper-bilingual-tex` 位于 `Desktop/Research/.dsh/skills/` 项目级根，不在四个全局 skill 安装位。
- Worker 测试在 `worker/tests` 下建临时目录；DSH 沙箱 `workspace-write` 模式曾无法给新建目录授权（`os.listdir` → WinError 5、`sqlite3` → unable to open database file），切到 full access 后恢复；177 个残留 `tmp*` 目录已清理。若改回受限模式仍失败，先查目录权限，不要改测试逻辑。
- ctex 生成的双语 PDF 缺 CJK ToUnicode，`pypdf`/`pymupdf` 抽出的中文是乱码；验证中文是否真的进 PDF 要看 CJK 字体 span（SimSun）或渲染页目视，不能只看文本层。
- `add_captions.py` 只能给**单行** `\caption{`/`\captionof{` 行插入 `\zhcap`；`\caption*` 与跨行 caption 会 `unsupported`，构建只能 `degraded`，不要绕过。
- Zotero 10 local API 已支持写与文件上传；旧 zotero skill 的“只读”说明不适用于本方案的 Zotero 10 基线。
- 2026-12-10 全库 `tasklog check` 报 261 个既有历史路径/旧任务错误，均不指向本项目；未修改无关台账，当前项目注册与 `_progress.md` 已单独验证。
- Zotero 的 Windows 文件 API 只接受原生反斜杠，混用 `/` 会 `NS_ERROR_FILE_UNRECOGNIZED_PATH`；插件的 `FileBridge` 已统一规范化，改路径拼接时别绕开它。
- 把 XPI 放进 `profile/extensions/` 不会被新版 Zotero 自动安装；必须按已安装条目的完整字段写 `extensions.json`（`worker/tools/m2_install_plugin.py` 从 M0 条目克隆）。
- 隔离实例的 `prefs.js` 要在 Zotero 完全退出后再改，否则会被退出时的事务覆盖；插件读 `extensions.zotero.paperloop.*`。
- **`-jsconsole` 会打乱插件加载时序**：Zotero 10 在该 flag 下 `Zotero.Plugins.init()` 可能在 AddonManager 激活插件之前执行，导致 PaperLoop 不启动；普通启动可稳定加载（两次重启已验证）。诊断时用 `-ZoteroDebugText` + stdout 重定向查 `Calling bootstrap method 'startup'`。
- **新建 Zotero profile 的 `user.js` 必须用双反斜杠**：`user_pref("extensions.zotero.dataDir", "C:\\...")`。单反斜杠会解析失败并回落到默认库；启动前先在生成的 `prefs.js` 核对 `extensions.zotero.dataDir`。
- **默认库只应读元数据**：本项目三次误连（09:25 与 T0279 21:32 未加引号的 `-profile`、12:16 新 profile 的 dataDir 未生效）使默认库 WAL 从 393KB 涨到 5.2MB（主库始终未变：42,762,240 bytes / 2026-12-09 23:31:16）。用户选择保持现状；**手工启动一律走 `launch_isolated_zotero.ps1`，不要自己拼 `Start-Process` 参数**。
- **插件写入要用 `preprint`**：`journalArticle` 不拥有 `archiveID`/`repository`/`publicationTitle`，`setField` 会直接抛错；写入器按 `preprint` 建条目并对每个字段容错。
- **插件日志**：`plog` 用 `IOUtils.writeUTF8(..., {mode:'append'})` 并串行化；读-改-写会在并发 refresh 下丢行。日志落在 `<bridge>/plugin.log`，排查插件问题时先看它。
- **`Start-Process -ArgumentList` 不自动加引号**：路径含空格必须自行用双引号包裹（`'"' + $path + '"'`）；编辑 `paperloop_daily.ps1` 后必须核对 UTF-8 BOM，否则 PS 5.1 按 ANSI 读错 `网关.txt` 字面量。
