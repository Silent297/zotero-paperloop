# PaperLoop · M1 门禁收尾执行规划

> 制定：2026-12-11 ｜ 执行者：主 Agent 单线程 ｜ **不再使用任何子智能体**
> 范围：只清除进入 M1 前的门禁，不启动每日自动调度，不写默认 Zotero 文库。
> 基线：Git `87f24bd`（`checkpoint-2026-12-11`）；M0 已完成。
> **2026-12-11 18:53 状态更新：A/B/C 已全部执行，D 已汇总，M1 必要门禁结论 Go。以下保留原始计划；逐项证据以 [M1 验收](../integration/M1_ACCEPTANCE.md) 为准。**

---

## 0. 当前事实

| 项 | 状态 |
|---|---|
| Git | 项目级 `main`，基线 `fbba421`，当前检查点 `87f24bd`，工作区 clean |
| M0 | 契约 9/9、前端 116/116、Worker 57/57、真实 TeX 23→23 页、隔离 Zotero 插件/双 PDF spike 通过 |
| M1 隔离实例 | `integration/zotero-m1/profile`，Server-ID `GQ8niRhtqV07`，初始库 0 条，当前已停止 |
| LibraryWriter | 代码与 45 项故障测试已交付；真实 execute 在授权阶段超时，尚未写入 |
| Agent Runtime | Codex exec 真实探针 7 项通过；并发 resume / 并发串行尚未实测 |
| 插件生命周期 | self_shutdown/disable/uninstall/多窗口探针代码与单测已入库；真实执行未做 |
| 默认文库 | 多轮检查大小/修改时间未变 |

## 1. 执行规则

1. **不开子智能体**：所有分析、改码、测试、Zotero 启动/停止由主 Agent 完成。
2. **单项闭环**：一项任务完成 → 复跑测试 → 写证据 → 更新断点 → Git 提交 → 下一项。
3. **隔离边界**：LibraryWriter 只允许 `integration/zotero-m1/data`；插件生命周期只允许 `integration/zotero-m0`；绝不连接默认 profile。
4. **不绕过授权**：必须由用户在隔离 Zotero 对话框确认；Deny 就记录 `AUTH_DENIED`，不重复弹窗、不改策略。
5. **不确定就停**：任何写入、上传、卸载前先确认目标实例的 Server-ID 和 profile 路径；不匹配立即停止。
6. **不伪造通过**：没有真实回读/真实启动/真实报告的项目保持“未通过”。
7. **每次提交可回退**：小步提交，不 amend 已推送历史；当前无 remote。

## 2. 执行顺序总览

```text
A. LibraryWriter 授权与真实写回
   A1 可配置授权等待窗口（代码）
   A2 fake transport 单测 + dry-run
   A3 启动 M1 隔离实例 + 只读 probe
   A4 用户 Always Allow + 真实 execute
   A5 回读 + 重放去重 + 默认库复核
   A6 Git 提交 A

B. Agent Runtime 串行语义
   B1 并发 resume 实测
   B2 取消/超时/退出码语义归档
   B3 AgentRuntimeAdapter 结论（不写生产 adapter）
   B4 Git 提交 B

C. 插件生命周期
   C1 self_shutdown 真实报告
   C2 disable 真实报告 + 重启确认
   C3 uninstall 真实报告 + 重启确认 + 重装
   C4 多窗口探针（可安全执行时）
   C5 Git 提交 C

D. M1 门禁结论
   D1 汇总 M1_ACCEPTANCE
   D2 更新 _progress / 台账 / 标签
   D3 M1 go/no-go
```

---

## A. LibraryWriter 授权与真实写回

### A1 可配置授权等待窗口

**问题**：真实 execute 中 `POST /api/local/authorize` 使用普通 HTTP timeout（约 15s），3 次重试共 47s；用户约 4 分钟后才点 Always Allow，进程已放弃。

**改动目标（仅 `worker/**`）**：

- `LoopbackTransport` 或 `LocalApiClient.authorize()` 支持独立的 `authorization_timeout`，默认保持 15s，但 CLI 可设置 300s；
- 授权请求不参与普通写请求的短超时重试；
- 一次授权等待期间只发一个请求，不在超时前重发；
- 授权成功后的 Always Allow key 在进程内复用，后续写请求不再重复弹窗；
- 报告不出现 key/uploadKey；
- 新增 CLI 参数 `--authorization-timeout-seconds`；
- 测试覆盖：长等待、超时、Deny、429、key 复用。

**验收**：

```powershell
python -B -m unittest discover -s worker/tests -v
python -B -m worker.paperloop_worker zotero-smoke ... --probe
```

### A2 dry-run 与门禁

- 无参数/缺 `--synthetic-only`/默认 profile → 仍拒绝；
- `--probe` 只读，Server-ID 匹配；
- dry-run 不创建 intent、不发写请求。

### A3 启动 M1 隔离实例

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File integration/launch_isolated_zotero.ps1 -Instance zotero-m1
```

- 确认 `/api/` 返回 Server-ID；
- 确认库为 0 条；
- 用户只操作这个窗口。

### A4 用户 Always Allow + 真实 execute

```powershell
python -B -m worker.paperloop_worker zotero-smoke `
  --isolated-profile integration/zotero-m1/profile `
  --expect-server-id GQ8niRhtqV07 `
  --allow-authorization-prompt `
  --authorization-timeout-seconds 300 `
  --synthetic-only `
  --inputs worker/validation/zotero/inputs-iiklsg_k `
  --execute `
  --report worker/validation/zotero/m1-smoke-execute.json
```

- 启动后立即请用户在 `PaperLoop Worker` 对话框点 **Always Allow**；
- 如果用户没看到窗口，先检查是否被其它窗口遮挡，不盲目重试；
- Deny → 记录并停止，不自动再次弹窗。

### A5 回读与重放

1. local API 读父条目、children、双附件、note、MD5/大小/pages；
2. 确认父条目 `numChildren` 包含 note + 2 PDF；
3. 同一命令完整再跑一次，确认：
   - 不新增父条目；
   - 不新增附件；
   - `action=reused` / upload exists；
   - 结果报告 `complete=true`；
4. 默认库大小/修改时间复核；
5. 保留隔离库合成数据用于证据；清理命令写入报告。

### A6 提交

```powershell
git add worker/**
git commit -m "fix(worker): honor a configurable authorization wait window"
```

---

## B. Agent Runtime 串行语义

### B1 并发 resume 实测

目的：证明同一 Codex thread 在运行时不能被并发 resume，作为 JobManager 之外的第二道串行保险。

步骤：

1. 启动一个长任务，读取 `thread.started` 得到 thread ID；
2. 在主 turn 未结束时，对同一 thread 发起 `exec resume`；
3. 预期非零退出/明确 “already running”；
4. 主 turn 取消后再次 resume，确认可恢复；
5. 记录进程退出码、事件、耗时、token usage；
6. 不修改业务文件，只写 `integration/runtime-probes/`。

### B2 语义归档

- 触发成功退出码 0；被 taskkill 后退出码 1；
- resume 成功/取消后 resume 成功；
- 禁用子代理时没有子代理工具；
- 显式 `--add-dir` 可读 skill；
- 无原生 timeout/cancel，适配器强制；
- 并发 resume 由 runtime 拒绝（待 B1 实测）；
- 预算只能靠墙钟/turn 数/usage 事件。

### B3 Adapter 结论

只写结论，不实现生产 adapter：

- 首选 `CodexExecAdapter`；
- 状态映射与错误/超时策略；
- `paper-bilingual-tex` 通过 `--add-dir` 显式传入，不安装到全局 `~/.codex/skills`；
- JobManager 全局单篇串行 + runtime 拒绝并发 resume 双层保证；
- TokenWorks 现状不可自动化；
- DSH ACP 作为备选，未安装不阻塞 M1。

### B4 提交

`docs: record agent runtime concurrency and adapter decision`

---

## C. 插件生命周期

只在 `integration/zotero-m0` 执行；当前该 profile 已安装 XPI 且有 3 个合成条目，可保留。

### C1 self_shutdown

设置隔离 `user.js`：

```js
user_pref("extensions.zotero.paperloop.spike.enabled", true);
user_pref("extensions.zotero.paperloop.spike.reportPath", ".../lifecycle-self-shutdown.json");
user_pref("extensions.zotero.paperloop.spike.lifecycleAction", "self_shutdown");
user_pref("extensions.zotero.paperloop.spike.multiWindow", false);
```

启动 M0 实例，等待报告，验证：

- 报告先落盘；
- plugin context/hosts/menu/tab/window 清理；
- 主窗口仍存活；
- 不自动重跑 spike。

### C2 disable

1. 停止实例；
2. 设置 `lifecycleAction=disable`、新报告路径；
3. 启动，等待报告；
4. 检查 `extensions.json` 条目 `userDisabled=true`/`active=false`，XPI 仍存在；
5. 再次启动，debug 不应出现 bootstrap startup；
6. 重新启用（设置 active/disabled 或重新安装）并确认启动恢复。

### C3 uninstall

1. 设置 `lifecycleAction=uninstall`、新报告路径；
2. 启动，等待报告；
3. 检查 XPI 和 `extensions.json` 条目均被移除；
4. 再次启动，debug 无 PaperLoop startup/menu；
5. 用 `integration/install_isolated_plugin.py` 重装，恢复 M0 可用状态。

### C4 多窗口

仅在探针代码支持且不崩溃时执行：

- 设置 `multiWindow=true`；
- 启动，读取报告 `multiWindow.supported/verified`；
- 检查 `registerMainWindowCount` 是否只增加一次；
- 若无法安全打开第二窗口，记录 `unsupported/unverified`，不伪造。

### C5 提交

`test(plugin): verify shutdown, disable, uninstall and multi-window behavior`

---

## D. M1 门禁结论

### D1 更新 `integration/M1_ACCEPTANCE.md`

每行填：PASS / PARTIAL / BLOCKED + 证据路径。重点：

- W01/W02/W03/W04；
- R01；
- P01/P02；
- S01 默认库。

### D2 更新断点与台账

- `_progress.md` 勾掉实际完成项，写明断点；
- `_tasklog`：T0249 只在全部必要门禁通过后 done；未通过则保持 in_progress 或 blocked；
- 新任务按需登记；
- `board` 刷新。

### D3 Go/No-Go

- **M1 Go**：授权/上传/回读/重放、Runtime 串行、插件停用/卸载都有实测证据；
- **M1 No-Go**：任一项只靠 fake/单测，或默认库被触碰；
- 无论结论如何，自动调度仍不启用，等待用户单独授权。

---

## 3. 本次立即执行

从 **A1** 开始：读取 `zotero_local.py` 的 transport/authorize 与 `zotero_smoke.py` 参数，实施可配置授权等待窗口，跑 57+ 单测与 dry-run。完成后提交 A1/A2，再进入 A3。
