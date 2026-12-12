# PaperLoop · M2 执行规划

> 制定：2026-12-11 ｜ 执行：主 Agent 串行，**不使用任何子智能体**
> 基线：M1 门禁 `348f8f1` / tag `m1-2026-12-11`，Git clean
> 范围：自动化与故障恢复；不启用默认文库写入，不启用每日调度直到 M2-0 门禁通过
> **2026-12-12 10:30 状态：M2-0.1～0.4a 与 0.4b-1（caption 自动提取/翻译/插入）已落地（102/102 tests）；真实 arXiv 2612.17347 scaffold 21→22 页、双 checker；OpenAI-compatible 网关真实翻译迷你文档；仍缺真实论文翻译（0.4b-2/3）。**

## 1. 先校正事实：M2 不能直接建在空壳上

M1 的门禁清障已经通过，但 **M1 的“手动触发完整闭环”还没有实现**。当前代码的真实能力是：

| 能力 | 现状 | 证据 |
|---|---|---|
| 契约/fixtures | v0.1，9/9 | `contracts/`、`fixtures/` |
| Worker ledger/Bridge | 有 issue/job/feedback/reading_state；可排队与重放 | `worker/paperloop_worker/ledger.py`、`bridge.py` |
| Job 执行 | **没有** JobRunner；`select.submit` 只建 `queued/selected` | `worker/README.md` 第 44 行明确“Job 执行、取消和重试仍待接入” |
| 真实来源 | **没有** arXiv 每日 issue 生成器 | 只有 fixtures |
| TeX/双语构建 | 只有 M0 scaffold 验证脚本，没有可从 Job 调用的生产适配器 | `worker/validation/scaffold_baseline.py` |
| 真实写库 | LibraryWriter/smoke 已有；尚未接 JobRunner | `zotero_local.py`、`zotero_smoke.py` |
| 插件真实链路 | 工作台可用 FakeBridge/FileBridge；未接真实 Job 进度 | `plugin/src/content/plugin.ts` |
| 取消/租约/预算/断点 | 未实现 | 本规划 M2-2 |

因此 M2 分成两段：

- **M2-0 前置闭环**：把 M1 的手动链路做成真的，否则“每日自动”只会自动制造空 Job。
- **M2-1 以后**：在真实闭环上做自动化、恢复、来源扩展与反馈。

## 2. 执行顺序与门禁

```text
M2-0  M1 手动闭环补齐
  M2-0.1 基线审计与契约差异清单
  M2-0.2 JobRunner：claim → 执行 → 阶段/错误 → 产物
  M2-0.3 单一 arXiv 源 + 日报生成
  M2-0.4 真实 TeX/双语构建适配器
  M2-0.5 LibraryWriter 接入 + 重放
  M2-0.6 插件真实触发/进度/双 PDF
  M2-0.G 门禁：一篇真实论文隔离闭环

M2-1  自动化核心
  M2-1.1 每日定时与幂等 tick
  M2-1.2 启动补偿与 pending_write flush
  M2-1.3 后台循环/守护进程

M2-2  故障恢复
  M2-2.1 租约、心跳、崩溃回收
  M2-2.2 取消、重试、断点、阶段 checkpoint
  M2-2.3 费用/turn/时间上限

M2-3  来源与版本
  M2-3.1 多来源 adapter、跨源去重
  M2-3.2 arXiv 新版本检测与 stale

M2-4  历史与反馈
  M2-4.1 历史日报、阅读队列
  M2-4.2 显式反馈画像（只显式，不自动学习）

M2-5  M2 验收
```

### 门禁规则

1. **M2-0.G 未通过，不启用每日定时**。
2. 任何真实写入只允许 `integration/zotero-m1`；默认 `C:/Users/35150/Zotero/zotero.sqlite` 不得连接。
3. 真实论文只使用 arXiv e-print；先固定一篇合成/指定论文，不用随机推荐。
4. 每个阶段必须同时有：代码、自动测试、真实或隔离证据、失败路径；只有 fake 证据不得标 PASS。
5. 所有命令、报告、commit、tag 可回退；不 amend 已提交历史。
6. 不开子智能体；`paper-bilingual-tex` 本体不修改，Worker 通过显式技能目录调用。

## 3. M2-0 工作分解

### M2-0.1 基线审计与契约差异（本次立即执行）

产出 `integration/M2_READINESS.md`：

- 逐项列出“已实现 / 只有 fake / 完全缺失”；
- 列出 M2 需要的契约新增字段/命令；
- 给出 M2-0.2 的第一条可执行任务；
- 不改业务代码。

### M2-0.2 JobRunner（a 控制原语 / b 阶段循环）

- **M2-0.2a（完成）**：`claim_next_job()` / `update_job()` / 共用 `_validate_job()`；单事务 claim、artifact 全量替换、pending/ready 门禁；6 项新测试，全量 67/67。
- **M2-0.2b（骨架完成）**：`job_runner.py` 已支持可注入阶段处理器/writer、正常阶段、失败、pending、阶段边界取消与 ready 门禁；7 项新测试，全量 74/74。真实源/TeX/Writer 适配器仍未接入，不得把骨架当成生产 Runner。

最小接口：

```text
claim(jobId|next) → run(stage callbacks) → completed|failed|pending_write|cancelled
```

要求：

- 单篇串行；同一 Job 不会被两个进程同时推进；
- 每个阶段写 `Job.stage/state` 与结构化错误；
- `queued → running → verifying → pending_write → writing → ready` 的正常路径；
- 任意阶段失败保留 `attempt/stage/error`，不伪造 ready；
- 取消请求在阶段边界生效；
- 结果包交给 LibraryWriter，重放不重复建条目/附件。

### M2-0.3 单一 arXiv 源 + 日报（a 源/issue / b 画像 scorer）

- **M2-0.3a（完成）**：`source_arxiv.py` 解析 Atom、稳定 candidateId、版本字段；`daily_issue.py` 生成不可变 issue，重复 tick 不新增；空日/源失败/重复条目有测试；离线与**真实 arXiv `cs.AI`** CLI 均跑通，重放不新增，证据 `integration/evidence/m2-daily-issue.json`、`m2-live-daily-issue.json`。
- **M2-0.3b（完成）**：`scorer.py` 实现可复算的 `keyword-profile-v1` 六维关键词评分；`--profile` 下真实 arXiv 两个候选均为 56/A、`gatePassed=true`，动作含 `build_bilingual`；不匹配 profile 仍 gate=false，不伪造质量。证据 `integration/evidence/m2-live-profile-issue.json`、`m2-profile-live.json`。
- 固定 arXiv API/列表源，保存源版本与抓取时间；
- 同一 `localDate+timeZone+profileVersion` 只生成一个 issue；
- 空日、源失败、部分候选可解释；
- 先做单源，不做跨源去重（留给 M2-3）。

### M2-0.4 真实构建适配器（a 适配器 / b 真实 Agent）

- **M2-0.4a（完成）**：`paper_bilingual.py` 可注入 translator；支持本地 source_dir 与 arXiv scaffold 路径；真实 `patch→apply_zh2→latexmk→verify_counts→check_english_intact` 跑通迷你 1 页文档，源/双语均 1 页、双 checker 通过；caption 翻译可插入并编译；无 caption 时明确 `degraded`。证据 `integration/evidence/m2-tex-mini-result.json`。
- **M2-0.4b（进行中，部分验证）**：`codex_translator.py` + 5 项单测完成，真实 Codex 调用 MCP error/超时（[attempt](integration/evidence/m2-codex-translator-attempt.json)）；新增 `http_translator.py`，本地 OpenAI-compatible 网关真实翻译迷你文档，源/双语 1→1 页、双 checker 通过（[result](integration/evidence/m2-tex-real-llm-result.json)）。真实 arXiv 2612.17347 scaffold 已通过（21→22 页、双 checker；`skip_translation`，无中文），证据 `integration/evidence/m2-arxiv-scaffold-result.json`；仍缺真实论文翻译与 caption 自动提取，不得把迷你文档当成真实论文。
- **M2-0.4b-1（完成）**：caption 自动链路。`scan_captions()` 从 `src/**/*.tex` 提取 `\caption{...}`/`\captionof{..}{...}`，支持嵌套花括号、`\{`/`\}` 转义、跳过 `%` 注释，生成 `(相对路径, 唯一 caption fragment, 英文原文)`；`\caption*`、多行 caption 明确记为 `unsupported` 而不是猜测。新增 `BuildSpec.caption_translator`（未显式给 `captions` 时自动翻译；无 caption 的文档行为不变；无 caption 翻译时仍为 `degraded`）。`add_captions.py` 必须回报 `插入 N/N` 且 N 等于全部可插入 caption，否则抛 `CAPTION_INCOMPLETE`（不静默通过）。迷你 caption 文档（新 fixture `worker/tests/data/tex_mini_caption`，含 1 个真 caption 与 1 行注释掉的 caption）：1 个 caption 自动提取→翻译→插入 `\zhcap`→`built`，源/双语 1 页、双 checker 通过；渲染页可见中文标题；证据 `integration/evidence/m2-caption-auto-result.json`。全量 **102/102**。真实论文翻译仍未做。
- **M2-0.4b-2（单节试跑通过）**：真实 arXiv `2612.17347` 的引言 7/7 段写入 `\zh`，网关返回 1,112 输入、5,969 输出，共 7,081 token。翻译请求用时 63.04 秒，构建总用时 87.05 秒，21→22 页，双 checker 通过。试跑产物为 `degraded`。整篇所需 13 条图表标题中有 7 条跨行，留待 0.4b-3 验证。[单节证据](../integration/evidence/m2-arxiv-section-result.json)
- **M2-0.4b-3（真实整篇完成）**：同一篇 arXiv `2612.17347` 整篇双语构建 `built`：13 个正文文件（5 节 + 摘要/标题/脚注 + 7 个附录）全部翻译，`\zh` 83 段；13/13 图表标题插入 `\zhcap`（含 7 条跨行标题，按原偏移插入、英文原文不改动）；21→30 页，双 checker 通过，无 `PaperLoopCaption` 占位泄漏。翻译成本：正文 19 次请求 / 70,909 token / 672 秒，标题 11 次请求 / 12,317 token / 141 秒，构建总 856 秒。证据 [整篇结果](../integration/evidence/m2-arxiv-full-result.json) · [渲染页](../integration/evidence/m2-arxiv-full-page3.png)
- **M2-0.5（隔离写回完成）**：真实候选 → `select.submit` → Job → `pipeline.py` 五阶段 → `LibraryWriter` → 隔离库 `I66KY99J`（itemId 5），父条目下 2 个 PDF 附件（`QI3K8R9B` 原版、`QQ9CVS8I` 双语）+ 阅读导航 note，Job `ready`。同一结果包再重放两次：附件均 `reused/exists`，子项 3→3，零新增对象；写后回读 `get_children` 为 3。证据 [写入](evidence/m2-pipeline-result.json) · [重放](evidence/m2-replay-check.json)。失败路径已留存：`not_authorized`、`zotero_not_running`、网关超时各一份。
- **M2-0.6（探针就绪，实时采集受阻）**：插件改为可读真实 `FileBridge` + 真实 reader，新增 gate 探针按 `attachmentId` 打开双 PDF；隔离实例已加载新 XPI 并启动，报告显示 `bridgeKind=file`（非 FakeBridge）。残留阻塞：Zotero 侧 `IOUtils` 对含空格/混合分隔符路径的读取未返回，导致探针在读写快照前挂起，尚未产出 `jobFound` 证据。证据 [受阻报告](evidence/plugin-gate-report-blocked.json)。
- 从 Job 调用 `paper-bilingual-tex`，输出到显式 `OutRoot`；
- 保留 M0 已验证的 `pdflatex + ctex`、双 checker、英文 N/N、caption 数门禁；
- 产物写 Artifact（sha256/bytes/pages/quality），不把 TeX 正文写入消息；
- 单篇串行，不派子代理。

### M2-0.5 LibraryWriter 接入

- 真实 Job 的 Artifact 转 ResultPackage；
- 父条目/导航/双 PDF 写回隔离库；
- pending_write、授权、409/412、重放去重全部走既有 LibraryWriter；
- 写后回读并生成 `resultItem`。

### M2-0.6 插件真实链路

- 插件从真实 FileBridge 读 issue/job/events；
- 选择后轮询真实进度、显示阶段/错误/pending；
- 按 attachmentId 打开原/双语 PDF；
- 不使用 FakeBridge 冒充真实链路。

### M2-0.G 门禁（2026-12-12 通过，附条件）

验收记录见 [integration/M2_ACCEPTANCE.md](../integration/M2_ACCEPTANCE.md)：真实论文候选→选择→构建→写回→插件按 `attachmentId` 打开双 PDF；默认库未变；重放零新增；失败路径含授权 pending_write 与构建期超时。已知限制：`readerTabs` 未观察到，双 PDF 打开以插件 `openPdf` 的 `openedKeys` 为证。


- 一篇真实论文：候选 → 选择 → 构建 → 写回 → 双 PDF 打开；
- 默认库大小/mtime 不变；
- 同一请求重放不重复建 Job/条目/附件；
- 失败路径至少覆盖一个构建失败与一个授权/pending_write；
- 全部证据写入 `integration/M2_ACCEPTANCE.md`（新建）。

### M2-2 故障恢复（a/b 完成，c 待做）

- **M2-2a 租约/回收**：ledger v2 迁移新增 `leases` 与 `cancels`；`acquire_lease`/`heartbeat`/`release_lease`/`reclaim_expired`。没有有效租约的 running Job 判定为崩溃：回到 `queued/confirming_paper`、保留 `attempt`，原因写入 `job.updated` 事件（v0.1 ErrorInfo 无租约码，不擅自扩枚举）。
- **M2-2b 取消**：`request_cancel` 持久化取消意图，`JobRunner` 默认读它并在阶段边界取消、随后清除意图；runner 持租约、每次阶段边界心跳、任何退出路径释放租约。证据：`worker/tests/test_recovery.py`、`test_job_runner.py`。Worker **144/144**。
- **M2-2c 完成（2026-12-12）**：ledger v3 增加 `checkpoints`；阶段成功后写续跑点，失败时保留失败阶段，`job.retry` 从 checkpoint 续跑并在 `attempt >= max_attempts` 时拒绝（不改契约、不伪造错误码）；`JobRunner(max_seconds=...)` 在阶段边界检查时间预算并停止。取消/重试已接 `job.cancel`/`job.retry` 命令。证据 [m2-recovery-result.json](../integration/evidence/m2-recovery-result.json)：失败→checkpoint→重试→ready（`scaffolding` 只再执行一次、attempt=2、ready 后 checkpoint 清空）、重试上限 `attempts_exhausted`、预算 `time budget exceeded (1s)`。Worker **156/156**。

### M2-1 自动化核心（2026-12-12 完成，默认仍关闭）

- `scheduler.py`：`ScheduleConfig(enabled=False)` 为默认；`tick()` 只对缺失日期逐日生成 issue，`catchUpDays` 受 `lookback_days` 限制；同日重复 tick 直接返回既有 issue（不重新抓取）。
- `Bridge` 新增可选 `flush`：配置后 `job.flushPendingWrite`/`health.kick` 真正调用写回；未配置时返回 `reason=flush_not_configured` 并保留队列，绝不再把 `pendingJobIds` 当成已写。
- 证据 [m2-scheduler-result.json](../integration/evidence/m2-scheduler-result.json)：默认关闭；12-09 首次建 1 个 issue；同日重放同 id；停机后补跑 2 天建 3 个；`lookback=2` 只补 2 个；对隔离库的**真实 flush** 把 `job-schedule-flush-1` 从 `pending_write` 推到 `ready`，队列清零，复用父条目 `I66KY99J` 与附件 6/7（未新建）。Worker **134/134**。

### M2-3 来源与版本（2026-12-12 完成）

- **多源适配器**：[multi_source.py](../worker/paperloop_worker/multi_source.py) 提供中立 `PaperRecord`、`from_arxiv_entry`、`from_openalex_work`、`fetch_openalex`（opener 可注入，离线可测）。
- **跨源去重**：`merge_records` 按 DOI → arXiv id → OpenAlex id → 归一化标题匹配，保留优先级更高的来源（arXiv）作为身份，并把另一来源记入 `also_seen_in`；合并过程写入 `MergeReport.merged` 可审计。
- **候选身份**：`candidate_id_for` 按来源生成 `arxiv:…` / `openalex:…`，两源候选均通过 v0.1 `Candidate` 校验。
- **stale**：`version_changed` 比较构建时记录的版本与更新日期；`mark_stale` 把双语 artifact 置为 `stale` 并让 Job 离开 `ready`（契约无 stale Job 态，用 `degraded` 承载，精确含义在 artifact 上）。
- **接入调度**：`Scheduler(extra_fetches=…)` 在去重后再截断候选，`build_multi_source_issue` 的 `sources` 保留全部来源；默认 tick 不注入第二源。
- 证据 [m2-multi-source-result.json](../integration/evidence/m2-multi-source-result.json)：真实 OpenAlex 抓取 5 条；同 DOI 的 arXiv+OpenAlex 合并为 1 条（`matchedOn=doi`）；两个来源的候选均合规；版本 v1→v2 使 artifact `stale`、Job `degraded`。Worker **170/170**。

### M2-4 历史与反馈（2026-12-12 完成）

- **历史日报**：`issue_history` 只读 ledger 里存下的 issue（按日期倒序，含 `snapshotHash`/候选计数/过门数），`issue_snapshot` 原样返回当天快照，不重算。
- **阅读队列 ≠ 机器队列**：ledger v4 新增私有 `reading_queue`（用户显式加入、幂等、可移除），`queues()` 把 Job 队列与阅读队列并列输出，互不推导。
- **显式反馈**：`feedback.submit` 仍恒为 `appliedToProfile=false`；只有显式调用 `apply_feedback_to_profile(feedback_id, profile, applied_by=...)` 才生效——它**不学习任何关键词**，只做 profile 版本号跃迁并记录应用者与原反馈，同一 feedback 二次应用被拒。
- 证据 [m2-history-result.json](../integration/evidence/m2-history-result.json)：两个真实 ledger 的历史（1+7 期，`hashMatchesRow=true`）；机器队列 2 个 Job、阅读队列 1 项；submit 后 profile 未变；显式应用后 `profile-v1 → profile-v1+fb-m2-4`、`topicsUnchanged=true`。Worker **179/179**。

## 4. M2-1 至 M2-4 的验收要点

| 阶段 | 必须证明 |
|---|---|
| M2-1 自动调度 | 同一日重复 tick 只生成一个 issue；启动补跑漏掉的 tick；pending_write 自动 flush 成功或保持可解释 |
| M2-2 恢复 | 租约过期可回收；崩溃后从 checkpoint 继续；取消不留下 running Job；重试有上限；费用上限触发后停止 |
| M2-3 来源 | 多源候选可追溯；跨源同一论文只保留一个候选；arXiv 新版本使旧构建 stale |
| M2-4 历史/反馈 | 历史日报保留当时快照；阅读队列与机器队列分开；显式反馈不自动改画像 |
| M2-5 | 全部必要门禁有真实或隔离证据；自动调度默认仍关闭，需用户显式启用 |

## 5. 里程碑判定

- **M2 Go**：M2-1 自动调度、M2-2 恢复、M2-3 来源/去重、M2-4 历史/反馈均有真实隔离证据，且 M2-0.G 通过。
- **M2 No-Go**：M2-0.G 未通过，或自动调度只靠 fake，或默认文库被触碰。
- 无论结论如何，默认不启用每日推送；启用需要用户单独授权。

## 6. 本次立即执行

从 **M2-0.1** 开始：审计当前 Worker/插件/契约，写 `integration/M2_READINESS.md`，只读代码与现有证据，不改业务逻辑。审计完成后再进入 M2-0.2。
