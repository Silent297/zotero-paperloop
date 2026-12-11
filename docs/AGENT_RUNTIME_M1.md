# PaperLoop · M1 Agent Runtime 语义与 Adapter 结论

> 日期：2026-12-11 ｜ 执行：主 Agent ｜ 不实现生产 adapter
> 证据：[7 项基础探针](../integration/evidence/runtime-probe-report.json) · [并发 resume 探针](../integration/evidence/runtime-concurrency-report.json)

## 1. 结论

**M1 的 Agent Runtime 门禁采用 `CodexExecAdapter`，只记录语义，不写生产代码。**

- Codex CLI 可由 Worker 子进程直接触发、`--json` 事件可解析、thread 可 resume、取消后可恢复。
- 同一 thread 的活动 turn 会被 Codex 持久层拒绝并发 resume，错误为 `thread-store conflict: ... already has an active writer`，退出码 1。该拒绝是 JobManager 单篇串行之外的第二道保护。
- `codex exec` 没有原生 cancel/timeout 命令；取消必须由适配器 `taskkill /T /F`，超时只能按墙钟或事件静默判定。
- 子代理通过 `agents.enabled=false` 禁用；`paper-bilingual-tex` 通过显式 `--add-dir` 暴露，不安装到全局 skills。
- TokenWorks 当前没有可用的独立 CLI/API，不能作为 M1 的可编程执行器；DSH ACP 是备选，但本机未安装，不作为 M1 依赖。

## 2. 实测语义

| 能力 | 实测 | 证据 |
|---|---|---|
| 触发 | 退出 0；`thread.started → turn.started → item.completed → turn.completed`；69.1s（含 MCP 启动告警） | P1 |
| resume | 同一 thread 退出 0，`OK2`，18.5s | P2 |
| 工作区写入 | 退出 0，文件内容 `M1_WRITE_OK`，15.1s | P3 |
| 禁子代理 | 退出 0，无子代理工具/事件；模型明确回复“没有可用的子代理工具” | P4 |
| 显式 skill 路径 | `--add-dir paper-bilingual-tex` 后读到 `name=paper-bilingual-tex`，19.7s | P5 |
| 取消 | 25.4s 时 `taskkill /T /F`；进程退出码 1，未产生 `turn.completed` | P6 |
| 取消后 resume | 同一 thread 退出 0，`RESUMED_OK`，9.3s | P7 |
| 并发 resume | 活动 turn 未结束时第二次 resume 在 1.3s 内失败，退出码 1，事件为空，stderr 明确 `already has an active writer` | P8 |

并发探针的命令与原始输出在 `integration/runtime-probes/20261211T101808Z-concurrency/`；JSON 快照已复制到 `integration/evidence/runtime-concurrency-report.json`。

## 3. 状态映射

| PaperLoop Job 状态 | Runtime 观察 | 处理 |
|---|---|---|
| `queued` | 尚无子进程 | JobManager 认领后启动 `codex exec` |
| `running` | 进程存活；已见 `thread.started`/`turn.started` | 保存 threadId；更新心跳；不重复启动 |
| `completed` | 退出码 0 且出现 `turn.completed` | 读取 `-o` 最后消息与事件 usage，进入产物校验 |
| `cancelled` | 适配器 `taskkill /T /F`；退出码 1；无 `turn.completed` | 记录取消者/时间；保留 threadId 供显式 resume |
| `failed` | 非零退出且无 `turn.completed`；stderr 有错误 | 保存脱敏 stderr；按错误分类决定重试 |
| `needs_input` | 当前 `approval_policy="never"`，不会出现审批等待 | 仅保留契约状态；M1 不产生该状态 |
| `pending_write` | Runtime 完成但 Zotero 写入未完成 | 由 LibraryWriter intent/reconcile 恢复，不重跑 Agent |

## 4. 超时与预算

- **超时**：适配器墙钟计时；到期 `taskkill /T /F`，按 `cancelled` 或 `failed(timeout)` 记账。没有原生 timeout 参数。
- **取消**：只由主控/用户触发；`taskkill` 成功不作为“任务成功”，必须看退出码和 `turn.completed`。
- **预算**：从 `turn.completed.usage` 读取 input/cached/output/reasoning tokens；另加墙钟和 turn 数上限。Runtime 本身不提供金额预算或硬停。
- **重试**：同一 thread 可 resume；但“已取消后恢复”必须作为显式用户动作，不自动无限续跑。
- **并发**：JobManager 仍必须单篇串行；Codex 的 active-writer 拒绝只作为兜底，不替代调度层的幂等。

## 5. Adapter 决策

| 项 | 决定 |
|---|---|
| 首选实现 | `CodexExecAdapter`：子进程 + JSONL 事件 + `-o` 最后消息 + threadId |
| 模型 | 通过配置传入，不硬编码；探针使用本机 `qoder-cn/mmodel_latest` |
| 审批 | `approval_policy="never"`；所有写操作由 PaperLoop 自己的 Worker/API 完成 |
| 子代理 | `agents.enabled=false`；不使用 DSH/Codex 子代理 |
| Skill | `paper-bilingual-tex` 用 `--add-dir` 显式传入 |
| 取消 | `taskkill /PID <pid> /T /F`，记录退出码与 stderr |
| 恢复 | `codex exec resume <threadId>`；只在显式恢复时调用 |
| 备选 | TokenWorks 不可自动化；DSH ACP 未安装，留作后续 transport 适配，不阻塞 M1 |
| 不实现 | 生产 adapter、自动重试编排、金额预算控制留到 M1 之后 |

## 6. 未验证/限制

- 未测试“并发 resume 被拒绝”在多进程/多用户同时写入时的所有边界；本探针只覆盖同一 thread 的单活动 writer。
- 未测试原生网络中断、CLI 升级后的 thread-store 行为、Codex 配置损坏。
- 取消依赖 Windows `taskkill`；跨平台需要替换进程组终止实现。
- 并发探针第一次 turn 被适配器杀死，因此没有 `turn.completed`/usage；这不影响“拒绝并发 resume + 取消后可恢复”的结论。
