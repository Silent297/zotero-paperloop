# PaperLoop 共享契约

当前版本：`v0.1`（M0 实验版，仅用于插件/Worker 并行开发与隔离测试）。

## 所有者与变更

- `contracts/` 仅由主 Agent 修改。
- 前端可在 `plugin/src/contracts/` 保存映射类型/校验器；后端可在 `worker/` 保存 Python 模型，但二者都不是规范源。
- 字段或枚举变更必须附 fixture、影响分析和验收证据；未升级契约前不得自行兼容猜测。

## 文件 Bridge v0.1

共享根由部署配置指定，不写入个人绝对路径。目录职责：

```text
commands/outbox/     前端唯一写入：一个 requestId 一个不可变 JSON 文件
commands/ack/        Worker 写入：接收/拒绝/执行结果
snapshots/           Worker 唯一写入：完整状态快照，原子替换
events/              Worker 唯一写入：单调 seq 的事件 JSON
```

规则：

1. 写入 `<name>.tmp` → flush/关闭 → 原子改名为 `.json`；读取方只读 `.json`。
2. Command/ACK 文件名为 `<requestId>.json`；事件为 `<seq>-<eventId>.json`；最新快照固定为 `snapshots/latest.json`（可另存历史快照）。重复 requestId 必须返回首次 ACK 的副本并标 `duplicate:true`，不重复执行。
3. ACK 使用 `$defs/Ack`：`accepted/rejected/completed/failed`；错误使用统一 `ErrorInfo`。快照是全量对账依据；事件只是变更提示。乱序/重复事件不得覆盖更新快照。
4. 凭据、PDF 正文、TeX 正文不得进入消息；Artifact 只携带受控相对路径与哈希。
5. `pending_write` 由 Worker/LibraryWriter 持有；前端启动只发送幂等 `health.kick`，不直接写库。

## 通用约定

- JSON 字段使用 camelCase；时间使用带 offset 的 ISO 8601；本地日报使用 `localDate + timeZone`。
- 缺失的可选数值用 `null` 或省略，不能用 0 冒充“未知”。
- 所有 ID 字符串在自身作用域稳定；`candidateId` 跨期稳定。
- 规范条目身份区分 arXiv 基础 ID 与版本；附件同时携带数字 `attachmentId` 与 8 位 `attachmentKey`，未写回时为 `null`。
- 前端不解析自由文本错误，不使用 `bestAttachment` 猜测原/双语 PDF。
