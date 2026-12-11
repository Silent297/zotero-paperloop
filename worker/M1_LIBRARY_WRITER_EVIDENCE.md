# PaperLoop Worker · M1 LibraryWriter 证据

2026-12-11，Windows 11，Python 3.14.5。本轮交付可审计的 Zotero 10 local API 客户端、LibraryWriter 与隔离 smoke CLI。官方基线为 Zotero 10.0.10 local API：`POST /api/local/authorize` 运行时写授权、`Zotero-Server-ID` 实例身份、本地对象版本 CAS、三阶段本地文件上传。**已在隔离实例 `GQ8niRhtqV07` 完成真实授权、父条目/导航、双 PDF 上传与同包重放**；故障注入类用例仍由 fake transport 覆盖。

## 文件清单

| 路径 | 交付 |
|---|---|
| [zotero_local.py](paperloop_worker/zotero_local.py) | `LoopbackTransport`（仅 loopback、无代理、不跟随重定向）、`KeyStore`（内存、按 serverId 分区、单次 key 消耗、拒绝后不再弹窗）、`LocalApiClient`（probe / authorize / 读 / 写 / 三阶段上传）、`classify` 状态分类、`verify_artifact`、`IntentStore`、`LibraryWriter.flush_pending` / `reconcile` / `ensure_pdf_attachment`。只用标准库 |
| [zotero_smoke.py](paperloop_worker/zotero_smoke.py) | `zotero-smoke` 门禁、合成输入校验、离线计划、脱敏报告 |
| [__main__.py](paperloop_worker/__main__.py) | 新增 `zotero-smoke` 子命令；门禁失败退出码 2，运行失败退出码 1 |
| [test_zotero_local.py](tests/test_zotero_local.py) | 61 项 `unittest` + 内存版 `FakeZotero`（Server-ID、运行时 key、409/412/401/403/428、上传中断、key 过期、注册结果未知） |
| [README.md](README.md) | smoke 命令、写入顺序与门禁说明 |
| [m1-smoke-dryrun.json](validation/zotero/m1-smoke-dryrun.json) | 真实 CLI dry-run 报告（未连接 Zotero） |
| [m1-smoke-execute.json](validation/zotero/m1-smoke-execute.json) | 隔离实例真实写入报告；同内容快照见 `integration/evidence/m1-write-execute.json` |
| [m1-smoke-replay.json](validation/zotero/m1-smoke-replay.json) | 同包真实重放报告；同内容快照见 `integration/evidence/m1-write-replay.json` |

本文件不修改 `contracts/`、`fixtures/`、`plugin/` 与根 `README.md`；M1 验收与进度记录由主 Agent 在 `integration/` 与 `_progress.md` 更新。

## 实测结果

| 命令 | 结果 |
|---|---|
| `python -B -m unittest discover -s worker/tests -v` | 61/61 通过（12 项 M0 + 49 项 M1），1.5 秒 |
| `python -B -m worker.paperloop_worker validate-fixtures` | 9/9，退出 0 |
| 隔离实例真实写入 | 退出 0，`outcome.status=ready`，`attempts=2`，父条目 `P9A72QMV`、note `2TND967K`、附件 `TUFHKCXU`/`ERG9BG25` 均 `created`/`uploaded` |
| 同包真实重放 | 退出 0，`outcome.status=ready`，`attempts=3`，两个附件均 `action=reused`、`upload=exists`；条目总数仍 4，版本不变 |
| `python -B -m worker.paperloop_worker zotero-smoke --isolated-profile integration/zotero-m0/profile --expect-server-id sPMHtLD6HHBd --allow-authorization-prompt --synthetic-only --inputs worker/validation/zotero/inputs-iiklsg_k --report worker/validation/zotero/m1-smoke-dryrun.json` | 退出 0，`mode=dry-run`，`plan.writes=false`，`outcome=null`；两个 PDF 的 sha256/md5/bytes/pages 与 manifest 一致；未创建 intent 文件，未发起请求 |
| `python -B -m worker.paperloop_worker zotero-smoke`（无参数） | 退出 2（argparse：缺 `--isolated-profile` 与 `--expect-server-id`） |
| 缺 `--synthetic-only` | 退出 2，`GateError: --synthetic-only is required` |
| `--isolated-profile %USERPROFILE%\Zotero` | 退出 2，`GateError: Refusing the default Zotero profile or data directory` |

M1 覆盖的故障用例（除“同一结果包重放”已在隔离实例实测外，均在 fake transport 上）：授权拒绝不重弹、缺 Server-ID 头（428）、Server-ID 变化（412 → `SERVER_CHANGED`）、库锁 409 退避后成功与耗尽后 `pending_write`、库版本与对象版本 412 重读后重试、401 单次 key 消耗后重新授权、403（`denied:true` → `AUTH_DENIED`，普通 403 → `AUTH_REQUIRED`）、428、上传字节中断恢复、upload key 过期、注册结果未知后回读复用、MD5 `exists:1` 跳过字节传输、同一结果包重放不新增条目/附件、key 与 upload key 不出现在步骤日志/outcome/intent/报告中。

## 主 Agent 在隔离实例执行的精确命令

前提：默认 Zotero 已关闭；隔离实例独占 23119。以下命令已由主 Agent 在 2026-12-11 执行，实例 Server-ID 为 `GQ8niRhtqV07`。

```powershell
# 0. 启动隔离实例（已有 Zotero 进程时脚本会拒绝）
powershell -NoProfile -ExecutionPolicy Bypass -File integration/launch_isolated_zotero.ps1 -Instance zotero-m1

# 1. 只读探测：读取 Zotero-API-Version 与 Zotero-Server-ID（不写、不弹窗）
python -B -m worker.paperloop_worker zotero-smoke --isolated-profile integration/zotero-m1/profile `
  --expect-server-id GQ8niRhtqV07 --allow-authorization-prompt --synthetic-only --probe
# 若 report.probe.matchesExpected=false，改用 report.probe.serverId 作为下一步的 --expect-server-id

# 2. 写入（会弹授权对话框；用户点 "Always Allow"）
python -B -m worker.paperloop_worker zotero-smoke --isolated-profile integration/zotero-m1/profile `
  --expect-server-id GQ8niRhtqV07 --allow-authorization-prompt --synthetic-only `
  --authorization-timeout-seconds 300 `
  --inputs worker/validation/zotero/inputs-iiklsg_k --execute `
  --report worker/validation/zotero/m1-smoke-execute.json

# 3. 同一结果包重放：应不新增条目/附件（attachments[].action=reused, upload=exists）
python -B -m worker.paperloop_worker zotero-smoke --isolated-profile integration/zotero-m1/profile `
  --expect-server-id GQ8niRhtqV07 --allow-authorization-prompt --synthetic-only `
  --authorization-timeout-seconds 300 `
  --inputs worker/validation/zotero/inputs-iiklsg_k --execute `
  --report worker/validation/zotero/m1-smoke-replay.json

# 4. 撤销授权 + 关闭实例 + 确认默认库未变
#    Zotero → Settings → Advanced → "Clear Write Authorizations"
powershell -NoProfile -ExecutionPolicy Bypass -File integration/stop_isolated_zotero.ps1 -Instance zotero-m1
python -B integration/verify_default_db_unchanged.py
```

### 首次人工授权预期

- Zotero 弹出对话框，显示应用名 `PaperLoop Worker`，按钮为 `Allow` / `Always Allow` / `Deny`。
- **选 `Always Allow`**：`remember:true`，同一进程内所有写请求复用该 key，整轮只弹一次。
- 选 `Allow`：`remember:false`，该 key 在第一次通过校验的写请求后即被消耗；一次完整写入需要多次写请求（父条目+note、两个附件创建、两个附件的授权与注册），因此会**反复弹窗**。客户端每次收到 `401` 会重新授权一次。
- 选 `Deny`：返回 `403 {"denied":true}`，客户端记为 `AUTH_DENIED`，**同一轮不再弹窗**，Job 保持 `pending_write` / `not_authorized`，等待新的显式用户动作。
- 本地 API 每分钟最多接受 5 次会弹窗的请求，超出返回 `429` 与 `Retry-After`；客户端按 `Retry-After` 退避后重试。
- 若隔离实例未开启 "Allow other applications on this computer to communicate with Zotero"，`GET /api/` 返回 `403`，探测阶段即报告 `AUTH_REQUIRED`（`classification=forbidden`），不会发起写入。

### 撤销、回滚与清理

- 撤销：隔离实例 `Settings → Advanced → Clear Write Authorizations`（撤销全部记住的本地写授权）。
- 回滚：执行报告 `cleanup` 字段列出 `parentKey`、`noteKey` 与两个 `attachmentKeys`；在隔离库中把父条目移入回收站，子 note 与附件随父条目一并移除。
- 清理：删除 `worker/validation/zotero/intent-<inputs>.json` 与本次 `m1-smoke-*.json` 报告；关闭隔离实例后执行 `integration/verify_default_db_unchanged.py` 对照 `default-db-before.json`。
- dry-run 不产生任何写入，无需回滚。

## 已知限制与未验证项

- **真实实例已验证写入/重放，但未做真实故障注入**。隔离 Zotero 10.0.10 上授权对话框、Server-ID `GQ8niRhtqV07`、父条目/导航/双 PDF 上传与同包重放均已实测；上传中断、key 过期、409/412 仍只有 fake transport 证据。
- `attachmentId`（数字 ID）在真实 local API 响应中为 `null`，需由插件特权层按 `serverId/libraryId/attachmentKey` 解析后回传。
- local API key 只保存在内存中；`Always Allow` 的 key 不会跨进程持久化，重启 Worker 后需要重新授权。
- 单次 key 消耗语义按文档实现（首个通过校验的写请求消耗 key），因此多写流程会多次弹窗；`--max-attempts` 与 `Retry-After` 共同限制重试。
- 去重依赖 quicksearch `q`（DOI → arXiv 基础 ID → 规范化标题）；命中多个候选时返回 `needs_input` + `PAPER_MISMATCH`，不自动选择。
- 只实现集合归属合并，未实现集合创建；只写 Worker 管理的字段（collections/tags/缺失的 DOI 与 arXiv extra），不覆盖用户已有标题或正文。
- 替换已存在的附件文件需要读取隔离实例存储中的实际字节（`file://` 回读）；`--skip-storage-readback` 会使"替换已有文件"直接报 `UPLOAD_INTERRUPTED/storage_readback_required`。
- 未实现生产调度、Job 状态迁移写入 ledger、全文或 caption 翻译——按 M1 范围留给后续里程碑。
- `Zotero-Write-Token` 仅在无法提供版本前置条件时使用；local API 只在内存缓存 token，跨重启不构成幂等依据。
