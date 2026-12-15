# Job 状态机与错误语义 v0.1

## 正常阶段

```text
selected → confirming_paper → scaffolding → translating_sections
        → translating_captions → verifying → pending_write
        → writing → ready
```

`stage` 表示正在/最后执行的阶段；`state` 表示对外的任务状态：

- `queued`：等待 Worker；M1 全局同时最多一个构建运行；
- `running`：正在 confirming/scaffolding/translating/verifying；
- `needs_input`：标题/页数/重复条目/预算等需用户选择，保持阻塞；
- `pending_write`：机器产物已完成，等待 Zotero 可用或授权；
- `writing`：LibraryWriter 正在提交并回读；
- `ready`：质量门禁和写库回读均通过；不代表用户已读；
- `degraded`：仅用于明确声明的部分结果；不能冒充完整双语交付；
- `failed`：当前尝试失败，保留阶段与错误证据；
- `cancelled`：用户取消，记录最后完成阶段。

## 阅读状态（独立）

`unread → opened → reading → finished / archived`

Worker 是共享真源，插件只缓存/离线 outbox。打开 PDF 只能产生 `opened` 反馈；`ready` 不得自动推进阅读状态。

## 稳定错误码

| code | 含义 | 默认用户动作 |
|---|---|---|
| `SOURCE_UNAVAILABLE` | 无 e-print 或源不可用 | 只入库原文/稍后重试 |
| `PAPER_MISMATCH` | 标题或页数与库内原件不匹配 | 核对/放弃 |
| `ENV_DEPENDENCY_MISSING` | 缺 latexmk/pdflatex/Python 等 | 安装依赖后重试 |
| `BASELINE_COMPILE_FAILED` | src 基线编译失败 | 查看首个编译错误 |
| `TRANSLATION_COUNT_MISMATCH` | 中文行数与可译单元不一致 | 修正译文后从当前节重试 |
| `CAPTION_INCOMPLETE` | caption 插入数不等于应插数 | 修正片段后重试 |
| `VERIFY_COUNTS_FAILED` | 图表公式/缺字等门禁失败 | 查看 checker 输出 |
| `ENGLISH_CHANGED` | 英文完整性 N/N 失败 | 构建无效，回到出错节 |
| `ZOTERO_OFFLINE` | Zotero/local API 不可达 | 等启动后自动 flush |
| `AUTH_REQUIRED` | 需要一次人工授权 | 在 Zotero 弹窗允许 |
| `AUTH_DENIED` | 授权被拒绝/撤销 | 明示重新授权，不循环弹窗 |
| `WRITE_LOCKED` | 409 库锁 | 后台退避 |
| `WRITE_CONFLICT` | 412 本地版本冲突 | 回读后重试 |
| `SERVER_CHANGED` | Server-ID 与缓存实例不符 | 废弃旧实例缓存并重建 |
| `UPLOAD_INTERRUPTED` | 文件上传中断/key 过期 | 回读后重传或复用 |
| `CONTRACT_MISMATCH` | 契约/schema 不符 | 升级对应端，不执行命令 |
| `BUDGET_EXCEEDED` | 本轮 token/时间/轮次预算或网关 422 `budget_exceeded` | 不重试；等预算恢复或调高上限后再跑 |
| `CANCELLED` | 用户取消 | 可从断点重新排队 |
| `INTERNAL_ERROR` | 未分类内部错误 | 查看脱敏诊断，由负责人归类 |

补充说明：

- 预算类失败（token/cost/time/turn 或网关 402/422 `budget_exceeded`）统一使用 `BUDGET_EXCEEDED`，`retryable=false`，不自动换下一篇。
- 租约丢失不写入 `Job.error`：旧 owner 已被 fencing 拒绝写入，JobRunner 返回 `status=lease_lost`，`reclaim_expired` 在 `job.updated` 事件中记录 `reason=lease_expired`；因此没有单独的租约 ErrorInfo 枚举。
- `stale` 没有独立 Job 状态：以 Job `degraded` 与 artifact `status=stale` / `quality.staleReasons` 承载。

## 迁移纪律

- 只有 Worker 可迁移 Job；前端发命令，不直接改状态。
- 每次迁移记录 `occurredAt`、`attempt`、`stage`、证据引用。
- 写超时后先回读 DOI/附件哈希再重发；内存 write token 不是跨重启幂等依据。
- `ready` 必须同时具备质量证据与 LibraryItemRef；否则停留 failed/pending_write。
