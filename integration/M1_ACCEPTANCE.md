# M1 门禁清障验收

> 目标：只清除进入 M1 前的三项门禁；不启动每日自动调度，不写默认 Zotero 文库。
> 执行方式：主 Agent 串行执行；按用户要求，不再启用子智能体。

## 隔离实例

| 项 | 实测 |
|---|---|
| profile / data | `integration/zotero-m1/profile` / `integration/zotero-m1/data` |
| Zotero | 10.0.10，独立全新数据库 |
| Server-ID | `GQ8niRhtqV07` |
| 初始条目 | 0 |
| PaperLoop 插件 | 未安装 |
| 账号同步 | 未登录、未启用 |
| 默认文库 | 未连接 |

## 门禁

| ID | 门禁 | 通过条件 | 状态/证据 |
|---|---|---|---|
| M1-W01 | local API 写授权 | 隔离实例可 Allow/Always Allow/Deny；Server-ID 必填；key 不出现在日志/报告 | **通过**：隔离实例出现 `PaperLoop Worker` 授权框，用户选择 Always Allow；`POST /api/local/authorize` 返回 200，Server-ID 为 `GQ8niRhtqV07`；重跑报告无 key/uploadKey。首次失败原因是授权等待窗口过短，已改为独立 300s deadline 后重跑成功 → `integration/evidence/m1-write-execute.json` |
| M1-W02 | 父条目与导航 | 合成父条目、导航 note、集合归属写入并回读；CAS/冲突分类正确 | **通过**：创建父条目 `P9A72QMV` 与导航 note `2TND967K`，同一有序请求提交；独立回读父项 version 1、子项 3 个，note 内容正确；集合为空（本轮未指定） |
| M1-W03 | 双 PDF 上传 | 原/双语 PDF 三阶段上传、独立 key/MD5/路径、角色与父项回读正确 | **通过**：`TUFHKCXU`（488 B / 1 页 / SHA256 `6a5be7…`）与 `ERG9BG25`（609 B / 2 页 / SHA256 `e8ad0a…`）分别上传；MD5、字节数、页数、父项、`imported_file` 与存储路径均回读一致 |
| M1-W04 | 重放与恢复 | 同一结果包重放不重复建条目/附件；上传中断、key 过期、409/412 可恢复 | **真实重放通过**：同一 inputs/intent 再次 execute，两个附件均为 `action=reused` / `upload=exists`，库中仍为 4 个条目且 key/version 不变 → `integration/evidence/m1-write-replay.json`。上传中断、key 过期、409/412 仍由 61 项 fake-transport 单测覆盖，未做真实故障注入 |
| M1-R01 | Agent Runtime | 可编程触发、串行、resume、取消、超时、退出码均有实测语义 | **通过（范围明确）**：触发/resume/工作区写入/禁子代理/显式 skill 路径/取消/取消后恢复均 PASS；活动 thread 的并发 resume 被 `active writer` 拒绝（1.3s，退出码 1）；无原生 timeout/cancel，适配器用墙钟 + `taskkill /T /F` 实测 → `integration/evidence/runtime-probe-report.json`、`integration/evidence/runtime-concurrency-report.json` |
| M1-P01 | 插件停用/卸载 | 无菜单、tab、window、host 残留；FTL 残留如实记录 | **实现与单测通过**：116/116 tests 覆盖 self_shutdown、disable/uninstall planning、报告先落盘；真实 disable/uninstall 尚未在隔离实例执行 |
| M1-P02 | 多窗口 | 第二主窗口不重复注册；无法安全验证则记录限制 | 待测 |
| M1-S01 | 默认文库保护 | 默认 `zotero.sqlite` 大小与修改时间不变 | **通过（真实写入与重放后复核）**：大小 `42,762,240` bytes，修改时间仍为 `2026-12-09T23:31:16.6822641+08:00` → `integration/evidence/default-db-after.json` |

## 真实写入与重放证据

| 项 | 实测 |
|---|---|
| 首次写入 | `python -B -m worker.paperloop_worker zotero-smoke ... --execute`，退出 0，`outcome.status=ready`，`attempts=2` |
| 重放 | 同一 inputs/intent 再次 execute，退出 0，`outcome.status=ready`，`attempts=3`，两个附件 `action=reused` / `upload=exists` |
| 隔离库条目 | 重放前 4 个，重放后仍 4 个；`P9A72QMV` v1、`2TND967K` v2、`TUFHKCXU` v4、`ERG9BG25` v6 均未变 |
| 文件校验 | 存储文件实际 SHA256/MD5/字节/页数与 manifest 一致；两附件均为 `imported_file`，父项均为 `P9A72QMV` |
| 默认库 | `C:\Users\35150\Zotero\zotero.sqlite` 大小与 mtime 未变 |
| 报告 | [写入报告](evidence/m1-write-execute.json) · [重放报告](evidence/m1-write-replay.json) · [重放前条目](evidence/m1-items-before-replay.json) · [重放后条目](evidence/m1-items-after-replay.json) |

## Git 基线

| 项 | 结果 |
|---|---|
| 仓库范围 | 仅 `zotero-daily-paper/`，父工作区保持非 Git |
| 分支 | `main` |
| 基线提交 | `fbba421` — `chore: establish PaperLoop M0/M1 baseline` |
| 记录提交 | `45f23c7` — `docs: record git baseline and M1 runtime evidence` |
| 标签 | `baseline-2026-12-11`（指向 `fbba421`） |
| 文件规模 | 120 files / 17,957 insertions；约 686 KB |
| 忽略范围 | `node_modules`、构建产物、`worker/validation`、隔离 Zotero profile/data、runtime probe、密钥文件 |
| 审计 | 暂存敏感模式扫描为空；`git diff --cached --check`、`git fsck` 通过 |
| 证据 | `integration/evidence/`、`worker/evidence/` 快照 |

## 约束

- LibraryWriter 只写 `integration/zotero-m1/data`；
- 首次授权必须由用户在隔离 Zotero 窗口确认；
- 不直写 `zotero.sqlite`，不把 key/uploadKey 写入报告；
- 未通过全部必要门禁前，不启用自动调度。

## 结论

**M1 门禁仍未全部通过，但写入门禁 W01–W04 已真实通过。**

- 写授权、父条目/导航、双 PDF 上传、真实重放去重均已在隔离实例 `GQ8niRhtqV07` 完成，默认文库未变。
- 真实重放只覆盖“已完成结果包”的幂等；上传中断、key 过期、409/412 的重试仍以 fake transport 单测为准，未做真实故障注入。
- Agent Runtime 的触发/resume/写入/禁子代理/取消/取消后恢复已 PASS；并发 resume 已实测被 active-writer 拒绝；无原生 timeout，适配器以墙钟 + `taskkill` 归档语义 → [运行时结论](../docs/AGENT_RUNTIME_M1.md)。
- 插件真实 disable/uninstall 与多窗口仍待执行；通过前不启用自动调度。
