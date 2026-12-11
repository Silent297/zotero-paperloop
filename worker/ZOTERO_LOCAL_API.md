# BE-11～BE-13 · Zotero 10 local API 复核

M0 交付接口设计、隔离实例准备材料和两份合成 PDF 输入。Worker 的命令入口保持 headless。隔离库的授权、写请求、附件上传和回读留待后续验证。

## BE-11 · LocalApiClient

| 拟定接口 | 行为 |
|---|---|
| `probe() -> ServerIdentity` | `GET /api/` 读取状态、`Zotero-API-Version`、`Zotero-Server-ID`。测试端点使用 loopback，禁用代理与跨主机重定向。 |
| `authorize(server, app_name) -> Authorization` | 在用户显式选择授权后请求 `POST /api/local/authorize`，携带当前 `Zotero-Server-ID`。解析 `key` 和 `remember`。`Allow` 的 key 校验一次即消耗，`Always Allow` 的 key 可重复使用，保存于 Worker 侧凭据存储。 |
| `get_item(server, library, key) -> ItemRecord` | 读取目标条目并回传本地版本、实例和库标识，其他读方法对齐该作用域。 |
| `write(server, library, request, precondition) -> WriteResponse` | 携带 `Zotero-Server-ID` 与 `Zotero-API-Key`，验证响应实例和写入结果。凭据、授权响应正文和上传 key 不进入 Bridge、SQLite 或用户日志。 |

状态按 HTTP 状态、响应实例和结构化 JSON 识别。网络不可达对应 `ZOTERO_OFFLINE`。`401` 对应 `AUTH_REQUIRED`，授权的 `403` 且 `denied:true` 对应 `AUTH_DENIED`，普通 `403` 需单独确认本地 API 开关或权限。缺 Server-ID 的 `428` 属于请求构造/配置失败，刷新身份后再决定恢复。`429` 遵循 `Retry-After`，授权拒绝后等待新的显式用户动作。缓存按 `(serverId, libraryId)` 分区，发现实例变化即清除旧连接状态并作 `SERVER_CHANGED` 对账。v0.1 的授权阻塞通过 `pending_write`、`not_authorized` 与相应 `ErrorInfo` 表达。 [Zotero Local API](https://www.zotero.org/support/dev/web_api/v3/local_api) · [Zotero 10 for Developers](https://www.zotero.org/support/dev/zotero_10_for_developers)

## BE-12 · LibraryWriter

```text
flush_pending(job_id, verified_result_package, expected_target) -> WriteOutcome
reconcile(expected_target, canonical_paper_id, known_roles) -> ObservedWriteState
```

`expected_target` 固定 `serverId`、本地库和目标集合。Worker 在发出任何写请求前先持久化父条目、导航子笔记、集合归属以及所需附件角色的写入意图和已知键。按服务器、库、论文规范身份串行化写入。同一结果包由同一个 `flush_pending` 处理，使用发布完成的 manifest、受控路径与哈希校验后从断点继续。

父条目查重先比 DOI，再比 arXiv 基础 ID 和版本。规范化标题作为候选依据，歧义时交给用户选择。创建与变更分别使用库级或对象级本地版本条件。先读当前集合成员，再合并 Worker 所管的字段。对 `200` 写响应检查每条 `successful`、`unchanged`、`failed` 结果。`409` 库锁有限退避后回读。`412` 先识别 Server-ID 变化，再重新读取对象版本和内容，重新计算变更。超时后凭本地持久意图、确定的对象 key、规范身份和哈希核对实际写入。`Zotero-Write-Token` 只用于本次运行的短期防重。完整回读前保留 `pending_write` 或 `writing`，只有读回目标父项、导航和必需附件并通过质量门禁时才能进入 `ready`。 [Zotero Local API](https://www.zotero.org/support/dev/web_api/v3/local_api) · [Zotero Web API Write Requests](https://www.zotero.org/support/dev/web_api/v3/write_requests)

## BE-13 · PDF 上传与产物登记

```text
ensure_pdf_attachment(target, parent_key, role, verified_file) -> AttachmentReceipt
```

`verified_file` 包含受控相对路径、SHA-256、大小、毫秒 mtime 和 MD5。解路径时确认解析出的文件在产物根内，确认实际大小、哈希和角色后处理。以 `(serverId, libraryId, parentKey, role, sha256)` 关联本地写入意图。先定位或创建 `imported_file` 子附件。使用不同的 `original_pdf` 与 `bilingual_pdf` 角色及键，必要时保留已识别的相同角色、相同内容附件。

1. 授权上传。`POST /api/users/0/items/{attachmentKey}/file` 提供 `md5`、`filename`、`filesize`、`mtime`。新文件使用 `If-None-Match: *`，替换已存在文件使用 `If-Match` 携带当前文件 MD5。收到 `exists:1` 时检查当前附件回读。
2. 上传字节。仅接受本地 Zotero 响应中匹配 `/api/local/uploads/<uploadKey>` 的同源地址，按返回的 `contentType` 提交原始 PDF 字节。预期 `201`。该步骤由短时 upload key 授权，不附带 local API key 或 Server-ID。
3. 注册。向文件端点提交 `upload=<uploadKey>` 并重带第 1 步的条件头和写鉴权头，预期 `204`。如果上传 key 过期、流中断或注册结果未知，回读当前角色和实际哈希再决定复用或从授权阶段重试。验证角色、父项、哈希和页数后登记 `attachmentKey` 与本实例数字 `attachmentId`。

文档保证 8 位附件 key，数字 ID 的读取来源仍须在 10.0.10 隔离实例验证。若 local HTTP 响应不暴露数字 ID，由插件特权层按匹配的 `serverId/libraryId/attachmentKey` 解析数字 ID 并回传。两个测试 PDF 都需分别验证打开命中。 [Zotero Local API 文件上传](https://www.zotero.org/support/dev/web_api/v3/local_api#file_uploads) · [Zotero Web API 文件上传](https://www.zotero.org/support/dev/web_api/v3/file_upload)

## 隔离验证准备

- 使用集成侧已准备的独立 profile 和固定数据目录，确保同机只有该实例占用 23119 并记录它的 Server-ID。默认库的数据库大小及时间由集成脚本用于前后对照，测试库保持无同步。 [隔离实例说明](../integration/zotero-m0/README.md) · [启动脚本](../integration/launch_isolated_zotero.ps1)
- `python -B worker/validation/prepare_zotero_inputs.py` 生成独立验证目录，提供 1 页原文测试 PDF、2 页双语测试 PDF、HTML 导航和带双哈希的 manifest。运行记录见 [合成输入 manifest](validation/zotero/inputs-iiklsg_k/manifest.json)。
- 后续验证顺序为探测 API/实例、人工允许和拒绝授权、创建合成父条目和集合归属、写导航和双 PDF、回读键/数字 ID/文件哈希，再从同一结果包重放并核对条目计数。故障用例覆盖 409、412、Server-ID 切换、上传中断及注册超时。证据记录脱敏 HTTP 状态、对象版本和结果数量。完成后撤销测试授权并关闭隔离实例。
