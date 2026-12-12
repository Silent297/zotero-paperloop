# PaperLoop Worker（M1 门禁已通过，M2 控制面进行中）

Python 3.11+。运行时依赖 SQLite（Python 标准库）和 `jsonschema`，TeX 验证另用本机 PowerShell、TeX 工具与 `pypdf`。Worker 从项目根读取共享 v0.1 schema，将日报、任务、产物、反馈和阅读投影保存在独立 SQLite。配置一个本地 Bridge 根给一个部署信任域，Zotero 插件通过该目录交换 JSON。

## 快速验证

从项目根执行，直接使用现有 Python 环境。

```powershell
python -B -m worker.paperloop_worker validate-fixtures
python -B -m unittest discover -s worker/tests -v
python -B -m worker.paperloop_worker demo
python -B -m worker.paperloop_worker daily-issue --root worker/validation/m2-daily --xml worker/tests/data/arxiv_sample.xml --date 2026-01-03
```

`daily-issue` 从离线 arXiv Atom 或在线源生成一个不可变 `DailyIssue`，重复执行同一日期/内容不会新增 issue。默认 `source-only-v1` scorer 把候选标为 `gatePassed=false`，只用于检查来源与展示，**不可选择**；传 `--profile <json>` 会使用 `keyword-profile-v1` 对候选做可复算的关键词评分，只有 `gatePassed=true` 的候选才带 `import_original`/`build_bilingual` 动作。`validate-fixtures` 只读根目录的 manifest 和样本。`demo` 在 `worker/validation/demo/` 下创建独立运行目录并输出路径。它载入合成日报、提交 `select.json`、建立一个 `queued/selected` Job，关闭并重开 SQLite，然后重放同一请求。预期首次 ACK 为 `completed/duplicate:false`，重放为同一内容加 `duplicate:true`，快照 `seq=2`，其中两条事件是 `issue.updated` 和 `job.updated`。

`worker/` 可作为独立包构建。安装后的命令为 `paperloop-worker`，使用 `--project-root <项目根>` 指向 canonical 契约和示例。也可以从 `worker/` 运行 `python -B -m paperloop_worker`。使用 `--help` 查看入口和参数。 [包配置](pyproject.toml)

## 文件 Bridge

```text
<root>/
  ledger.sqlite3                     Worker 私有
  commands/outbox/<requestId>.json  生产者原子提交
  commands/ack/<requestId>.json     Worker 发布
  snapshots/latest.json             Worker 全量快照
  events/<seq>-<eventId>.json        Worker 变更提示
```

```powershell
python -B -m worker.paperloop_worker seed-issue --root worker/validation/manual fixtures/issues/today.json
```

生产者应把 [选择样本](../fixtures/commands/select.json) 中的命令写成 `commands/outbox/req-select-0001.json`。同目录下先写 `.tmp`、flush、关闭，再原子发布最终文件名。协议支持由字母、数字、点、连字符和下划线组成的 `requestId`，避开系统保留名。处理和对账命令如下。

```powershell
python -B -m worker.paperloop_worker poll --root worker/validation/manual
python -B -m worker.paperloop_worker events --root worker/validation/manual --since 0
```

- `poll` 扫描 `.json` 并原子发布全部输出。SQLite 同一事务保存命令 ACK、Job 和事件。进程中断后下一轮可补发文件。保留 outbox 中的命令会在下轮被识别为重复。首次 ACK 持久保留，重放仅置 `duplicate:true`。客户端可在确认后归档自己管理的 outbox 命令。
- `select.submit` 按 `candidateIds` 创建 Job，要求 `idempotencyKey` 和日报动作白名单。同一画像、实例、候选和幂等键复用任务。单篇 ACK `payload` 使用 `jobId` 和 `state`，多篇使用 `jobIds`。M0 排队后保留 `options` 的契约入口，翻译、重复策略和 ZIP 选项的执行留给后续适配器。
- `feedback.submit` 的 `payload` 使用 Feedback 对象的客户端字段，`appliedToProfile` 由 Worker 固定为 `false`。独立阅读投影按 UTC `clientTime`、`feedbackId` 对账，显式 `read_state` 可撤销或推进，打开只推进 `unread` 到 `opened`。`reading-state` 可从 headless CLI 回读，v0.1 Snapshot 当前没有阅读投影字段。
- `health.kick` 和 `job.flushPendingWrite` 回报现有 `pendingJobIds`，保留已验证产物和等待原因。M2-0.2a 已加入 `claim_next_job` / `update_job` 的持久化控制原语；M2-0.2b 已加入可注入阶段处理器/writer 的 `JobRunner` 骨架；M2-0.3a 已加入 arXiv Atom 解析与 DailyIssue 生成；M2-0.3b 已加入 `keyword-profile-v1` 画像 scorer；M2-0.4a 已加入可注入 translator 的 TeX/双语构建适配器（真实迷你 pdflatex/ctex 双 checker 与 caption 插入通过）；M2-0.4b 已加入 Codex 与 OpenAI-compatible 两种翻译后端；本地网关实际翻译迷你文档通过，但真实论文与自动 caption 未验证。Worker 测试为 98/98；真实 arXiv scaffold 已通过 2612.17347（21→22 页、双 checker，skip_translation）；真实论文翻译/caption 自动提取、真实 LibraryWriter 注入仍待接入（见 [M2 规划](../docs/M2_PLAN.md)）。损坏 JSON、契约不符或不支持的命令都写入 `status:rejected` 的 ACK，错误码为 `CONTRACT_MISMATCH`，CLI 以非零退出。
- `events --since N` 按数值 `seq` 去重排序。事件只指示变化，页面重启或遇到事件冲突可用 `snapshots/latest.json` 对账。事件与 ACK 随 ledger 保留，当前轮询适合 M0 规模。

[共享文件契约](../contracts/README.md) · [任务状态机](../contracts/v0.1/state-machine.md)

## 真实 scaffold 与隔离输入

```powershell
python -B -m worker.paperloop_worker preflight --skill-root "<paper-bilingual-tex 安装目录>"
python -B worker/validation/scaffold_baseline.py --skill-root "<paper-bilingual-tex 安装目录>"
python -B worker/validation/prepare_zotero_inputs.py
```

scaffold 使用技能文档的 Mem0 样本，显式将 `OutRoot` 设在 `worker/validation/tex/` 的临时运行目录。缺依赖时在下载前写报告并停止。成功运行保存 e-print、两个编译目录、控制台及编译器输出，并独立验证 PDF 页数和 TeX 日志。M0 到补丁基线为止。 [验证证据](M0_EVIDENCE.md) · [Zotero 隔离接口](ZOTERO_LOCAL_API.md)

## Zotero 隔离 smoke（M1 · LibraryWriter）

`zotero-smoke` 只面向隔离实例，默认是 **dry-run**：不发起任何网络请求，只校验输入、计算确定性对象键并输出计划。只有同时给出 `--isolated-profile`、`--expect-server-id`、`--allow-authorization-prompt`、`--synthetic-only` 才会运行；只有再加 `--execute` 才会写入。缺少任一门禁时以退出码 2 拒绝，并且拒绝默认 profile / 默认数据目录。 [实现](paperloop_worker/zotero_local.py) · [CLI](paperloop_worker/zotero_smoke.py) · [证据](M1_LIBRARY_WRITER_EVIDENCE.md)

```powershell
# 只读探测（不写）：确认实例与 Server-ID
python -B -m worker.paperloop_worker zotero-smoke --isolated-profile integration/zotero-m1/profile `
  --expect-server-id <Server-ID> --allow-authorization-prompt --synthetic-only --probe

# 写入（隔离实例内，会弹一次授权对话框）
python -B -m worker.paperloop_worker zotero-smoke --isolated-profile integration/zotero-m1/profile `
  --expect-server-id <Server-ID> --allow-authorization-prompt --synthetic-only `
  --inputs worker/validation/zotero/inputs-iiklsg_k --execute --report worker/validation/zotero/m1-smoke-execute.json
```

写入顺序固定为 `probe → authorize → reconcile → 父条目+导航 note（同一有序请求）→ original_pdf → bilingual_pdf → 回读`。父条目、note 与两个附件使用由规范身份派生的确定性键，因此同一结果包重放不会新建条目或附件。报告只包含状态码、对象键、版本与哈希；local API key、upload key 与授权响应正文不进入报告、intent 文件或日志。

`--probe` 与 `--execute` 的完整命令、首次人工授权预期、撤销与回滚步骤见 [M1 证据](M1_LIBRARY_WRITER_EVIDENCE.md)。
