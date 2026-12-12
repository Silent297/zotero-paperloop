# PaperLoop · M2 就绪审计（M2-0.1）

> 日期：2026-12-11 ｜ 执行：主 Agent ｜ 基线：`348f8f1` / tag `m1-2026-12-11`
> 结论：**M2 不能直接开始每日调度；必须先完成 M1 手动闭环（M2-0）。**

## 1. 审计范围

只读检查：

- `worker/paperloop_worker/`：ledger、Bridge、CLI、LibraryWriter、preflight；
- `plugin/src/`：FileBridge、FakeBridge、controller、tab/window；
- `contracts/v0.1/` 与 `fixtures/`；
- M0/M1 验收与真实证据。

未修改业务代码，未启动 Zotero，未连接默认文库。

## 2. 能力盘点

| 能力 | 状态 | 事实/证据 |
|---|---|---|
| 契约 v0.1 + fixtures | **REAL** | 9/9 fixtures；`contracts/v0.1/paperloop.schema.json` |
| 文件 Bridge 原子提交/ACK/事件/快照 | **REAL** | M0 跨端 smoke；`worker/paperloop_worker/bridge.py` |
| 选择命令创建 Job | **REAL** | `select.submit` 建 `queued/selected`；`bridge.py` `_select` |
| Job 执行器 | **MISSING** | 无 `runner.py`；`worker/README.md` 明确“Job 执行、取消和重试仍待接入” |
| 单一 arXiv 源/每日 issue | **MISSING** | `fixtures/issues/*` 是静态样本；无 source adapter |
| 真实 TeX/双语构建适配器 | **PARTIAL** | `worker/validation/scaffold_baseline.py` 是一次性 M0 验证，不是 JobRunner 适配器 |
| 真实 LibraryWriter | **REAL（隔离）** | 真实写入/重放通过；尚未接 JobRunner |
| pending_write 自动 flush | **MISSING** | `health.kick` / `job.flushPendingWrite` 只返回 `pendingJobIds`，不执行写回；`bridge.py` `_dispatch` |
| 插件 FileBridge | **REAL（传输层）** | 可读写快照/命令；默认仍可用 FakeBridge；`host.ts` `createController` |
| 插件真实进度/失败阶段 | **PARTIAL** | 取决于 Worker 是否写 Job 阶段；当前没有真实执行器 |
| 取消/租约/重试/断点/费用上限 | **MISSING** | ledger schema v1 无租约/预算/checkpoint 表 |
| 历史日报 | **PARTIAL** | issues 表保留全部 issue；无历史查询/UI |
| 阅读队列/反馈画像 | **PARTIAL** | feedback/reading_state 已有；无画像应用、无前端队列 |
| 多来源/跨源去重 | **MISSING** | 只有单源 fixture；无跨源身份合并 |
| arXiv 新版本/stale | **MISSING** | `isStale` 字段存在，但无版本检测/构建失效链 |

## 3. 关键代码事实

1. `worker/paperloop_worker/ledger.py` 的 schema 只有 v1：issues/jobs/artifacts/feedback/reading_state/requests/events。没有 lease、attempt deadline、budget、checkpoint 或 scheduler 表。
2. `worker/paperloop_worker/bridge.py` 的 `health.kick` 与 `job.flushPendingWrite` 只查 `pending_jobs()` 并返回 ID；没有调用 LibraryWriter。
3. `select.submit` 只创建 Job，不启动任何执行；Job 会永久停在 `queued/selected`，除非外部直接改库。
4. `worker/paperloop_worker/__main__.py` 的 `demo` 只验证 seed→select→ACK→重放，不执行 Job。
5. `plugin/src/content/host.ts` 的 `createController` 默认 `FakeBridge`；只有显式 `paperloop.bridge.root` 才用 `FileBridge`。插件没有真实 JobRunner 可连。
6. `worker/validation/scaffold_baseline.py` 只产出验证报告，不是可被 JobRunner 调用的模块；没有 `PaperBilingualTexAdapter` 生产接口。
7. M2 需要的“自动 flush”当前是**假实现**：命令返回 pending 列表，不代表已经写回。

## 4. 契约差异

M2 不需要立刻改公共 schema；优先把控制面放进 Worker 私有表，避免 v0.1 前端大改。需要新增的公共命令/字段在 M2-0.2 前冻结：

| 需求 | 建议 |
|---|---|
| 取消 | 新增 `job.cancel` 命令（payload `jobId`，幂等） |
| 重试 | 新增 `job.retry` 命令（payload `jobId`，可选 `fromStage`） |
| 定时 tick | 新增 `schedule.tick` 或内部调度器；不把时钟写进 UI |
| 租约/预算/checkpoint | Worker 私有表，不进入 Snapshot 公共字段 |
| 费用上限 | Job 私有预算字段 + `cost` 继续用公共对象；缺失仍为 null |
| stale | 继续用 `DailyIssue.isStale`；Job 增加构建来源版本到 `artifact.provenance` |
| 历史/阅读队列 | 先用现有 issues/feedback/reading_state；不新增 schema 直到前端需要 |

公共 schema 的任何新增必须先有 fixture、影响分析和 M2-0 证据；不在本轮修改。

## 5. M2-0.G 未通过前的禁止项

- 不启用每日定时；
- 不把 `queued` 当成“正在构建”；
- 不把 `pendingJobIds` 当成“已 flush”；
- 不用 FakeBridge 结果冒充真实闭环；
- 不连接默认 `C:/Users/35150/Zotero/zotero.sqlite`；
- 不在真实论文上随机试错，先用指定论文/合成输入。

## 6. 下一步：M2-0.2 JobRunner

第一条可执行任务：

1. 新增 `worker/paperloop_worker/job_runner.py`，先支持“claim 一个 queued Job + 执行可注入的阶段函数”；
2. 用 fake 阶段函数证明 `queued → running → verifying → pending_write → writing → ready` 与失败/取消路径；
3. 不改公共契约，不接真实 TeX；
4. 单测覆盖：重复 claim、阶段失败、取消、重启后 pending 恢复、ready 必须有 resultItem/质量证据；
5. 通过后再接单一 arXiv 源与真实构建。

**M2-0.1 出口：审计完成，M2-0.2 可开工。**

## 7. M2-0.2a 已落地（2026-12-11）

已把 JobRunner 依赖的持久化原语放进 `worker/paperloop_worker/ledger.py`：

- `claim_next_job()`：单事务把唯一 `queued` Job 置为 `running`，`attempt+1`，不并发抢同一 Job；
- `update_job()`：整 Job + 整 artifact 集合同事务替换，重新执行 pending/ready 交叉校验，并发出 `job.updated` / `write.pending`；
- `_validate_job()`：insert/update 共用的 ready 与 pending 门禁。

测试：`worker/tests/test_job_control.py` 6 项；全量 **67/67**。覆盖单次 claim、重启持久化、非 queued 不抢、pending 事件、artifact 全量替换、ready 缺 resultItem 拒绝、未知 Job 拒绝。

**M2-0.2b 骨架已落地（2026-12-11）**：新增 [job_runner.py](../worker/paperloop_worker/job_runner.py)，支持可注入阶段处理器与 writer、`running/writing/ready/failed/pending_write/cancelled` 语义、阶段边界取消、错误码和 ready 门禁；`test_job_runner.py` 7 项。

**M2-0.3a 源/issue 已落地（2026-12-11）**：新增 [source_arxiv.py](../worker/paperloop_worker/source_arxiv.py) 与 [daily_issue.py](../worker/paperloop_worker/daily_issue.py)；解析 arXiv Atom、稳定 candidateId、不可变 DailyIssue、重复 tick 不新增；离线 CLI `daily-issue` 生成 1 个 issue/2 个 candidate，重放 `created=false`；**真实 arXiv `cs.AI` 抓取** 2 条并生成 issue `issue-2026-12-11-default-6f6e8cb1`，重放同样 `created=false`。证据 [离线](evidence/m2-daily-issue.json) · [真实源](evidence/m2-live-daily-issue.json)。

**M2-0.3b scorer 已落地（2026-12-11）**：新增 [scorer.py](../worker/paperloop_worker/scorer.py) 的 `keyword-profile-v1`；真实 arXiv + `--profile` 生成 issue `issue-2026-12-11-live-demo-9121fcf9`，两个候选 56/A、`gatePassed=true`、动作含 `build_bilingual`；重放 `created=false`；不匹配 profile 仍 gate=false。对该 issue 提交 `select.submit` 后生成 `queued` Job `job-36cb77587bcf49a9b57934ff16e99bac`，证明动作白名单与 Job 创建接通。证据 [真实评分 issue](evidence/m2-live-profile-issue.json) · [已选择 Job](evidence/m2-live-selected-job.json) · [profile](evidence/m2-profile-live.json)。

**M2-0.4a TeX 适配器已落地（2026-12-12）**：新增 [paper_bilingual.py](../worker/paperloop_worker/paper_bilingual.py)，可注入 translator，真实执行 `patch_bilingual → apply_zh2 → latexmk(pdflatex+ctex) → verify_counts → check_english_intact`；迷你 1 页文档源/双语均 1 页、双 checker 通过；caption 翻译可插入并编译；无 caption 的构建明确返回 `degraded`，不伪装 ready。证据 [mini result](evidence/m2-tex-mini-result.json)。全量 **98/98**。

**M2-0.4b 翻译适配器（部分验证）**：新增 [codex_translator.py](../worker/paperloop_worker/codex_translator.py) 与 [http_translator.py](../worker/paperloop_worker/http_translator.py)；Codex 真实调用 MCP error/超时（[attempt](evidence/m2-codex-translator-attempt.json)），OpenAI-compatible 本地网关真实翻译迷你文档成功，1→1 页、双 checker 通过（[result](evidence/m2-tex-real-llm-result.json)）。真实 arXiv 2612.17347 scaffold 已通过（21→22 页、双 checker；`skip_translation`，无中文），见 [scaffold result](evidence/m2-arxiv-scaffold-result.json)；真实论文翻译与自动 caption 仍未验证，不能标记 0.4b 完成。

**M2-0.4b-1 caption 自动链路（2026-12-12，完成）**：[paper_bilingual.py](../worker/paperloop_worker/paper_bilingual.py) 新增 `scan_captions()`/`extract_captions()`，从 `src/**/*.tex` 提取 `\caption{...}` 与 `\captionof{..}{...}`，支持嵌套花括号、转义 `\{`/`\}`、跳过 `%` 注释，输出 `(相对路径, 唯一 caption fragment, 英文原文)`；`\caption*` 与多行 caption 记入 `unsupported`，构建随即 `degraded` 而不是假装已翻译。`BuildSpec` 新增 `caption_translator`：显式 `captions` 仍优先，未给出时自动翻译，无 caption 的文档行为不变；[http_translator.py](../worker/paperloop_worker/http_translator.py) 增加同网关的 `OpenAIChatCaptionTranslator`。`add_captions.py` 必须回报 `插入 N/N` 且 N 等于全部可插入 caption，否则抛 `CAPTION_INCOMPLETE`；caption 行数不足同样失败。迷你 caption 文档实测：1 个 caption 自动提取→翻译→插入 `\zhcap`→`built`，源/双语 1 页、双 checker 通过，渲染页可见中文标题；缺 caption 翻译时 `degraded`；错误 fragment 抛 `CAPTION_INCOMPLETE`。证据 [caption result](evidence/m2-caption-auto-result.json)，渲染页 [page1](evidence/m2-caption-page1.png)。全量 **102/102**。**仍未验证**：真实论文的 caption 质量与真实网关 caption 翻译（0.4b-2/3）。

**M2-0.4b-2 单节试跑通过**。真实引言 7/7 段，双 checker 通过，21→22 页。网关报告 7,081 token，翻译 63.04 秒，构建总用时 87.05 秒。产物为 `degraded`，其余正文和图表标题待整篇阶段处理。[单节证据](evidence/m2-arxiv-section-result.json)

**M2-0.4b-3 整篇完成**：真实 arXiv `2612.17347` 整篇 `built`——13 个正文文件、`\zh` 83 段、13/13 跨行/单行图表标题 `\zhcap`、21→30 页、双 checker 通过、无占位泄漏。正文 70,909 token + 标题 12,317 token，构建 856 秒。证据 [整篇结果](evidence/m2-arxiv-full-result.json)。跨行标题不再 `unsupported`：`scan_captions` 改为按字符偏移解析平衡花括号，插入时保留原英文换行。

**M2-0.5 隔离写回（完成）**：[pipeline.py](../worker/paperloop_worker/pipeline.py) 把 Job 串成 `selected→confirming_paper→scaffolding→translating_sections→verifying→writing`，artifact 携带 checker 质量，`writer` 回读真实 `resultItem`；Zotero 10 的 local API 不返回数字 ID，改由隔离库只读回读补齐（`claim_pending_write` 只续写、不重建）。实测：Job `ready`、`I66KY99J`（itemId 5）、双 PDF + 导航 note、重放两次零新增。证据 [写入](evidence/m2-pipeline-result.json) · [重放](evidence/m2-replay-check.json)。

**M2-0.6 探针（部分验证）**：插件支持真实 FileBridge/reader 与一次性 gate 探针（`plugin/src/spike/gate.ts`），隔离实例已加载并启动，报告 `bridgeKind=file`；探针在读取快照前被 Zotero 的路径 API 阻塞，`jobFound` 证据待补。

**M2-1 自动化核心（完成，默认关闭）**：[scheduler.py](../worker/paperloop_worker/scheduler.py) 提供幂等 `tick()`、停机补跑（受 `lookback_days` 约束）与 pending flush；[bridge.py](../worker/paperloop_worker/bridge.py) 的 `flush` 回调让 `job.flushPendingWrite` 真正写回，未配置时明确 `flush_not_configured`。证据 [scheduler result](evidence/m2-scheduler-result.json)：同日重放同 id、补跑 3 天、真实 flush 复用 `I66KY99J` 且队列清零。

**M2-2a/b 故障恢复（完成）**：ledger v2 增加 `leases`/`cancels`；无租约的 running Job 被判崩溃并回收（保留 attempt，原因进事件）；取消意图持久化且 runner 在阶段边界执行。**M2-2c 完成**：ledger v3 `checkpoints`，失败保留续跑点、重试按 checkpoint 继续、attempt 上限拒绝、时间预算在阶段边界停止；`job.cancel`/`job.retry` 命令可用。证据 [recovery result](evidence/m2-recovery-result.json)。**M2-3 来源与版本（完成）**：中立 `PaperRecord` + OpenAlex 适配器、跨源去重（DOI→arXiv→OpenAlex→标题，arXiv 优先并保留 `also_seen_in`）、按来源生成 candidateId、版本变更把 artifact 置 stale 并让 Job 离开 ready。证据 [multi-source result](evidence/m2-multi-source-result.json)（含一次真实 OpenAlex 抓取）。**M2-4 历史与反馈（完成）**：历史只读已存快照；阅读队列（ledger v4 私有表）与 Job 队列分离；反馈仅在显式调用 `apply_feedback_to_profile` 时生效，且不学习关键词、只做版本跃迁与归因。证据 [history result](evidence/m2-history-result.json)。**仍未完成**：M2-5 总验收；Codex CLI 当前不可用，翻译改走环境变量提供的 OpenAI-compatible 网关。默认 `source-only-v1` 候选 `gatePassed=false`，不可选择，不得把它当成推荐。
