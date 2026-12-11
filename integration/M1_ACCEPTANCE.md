# M1 门禁清障验收

> 目标：只清除进入 M1 前的三项门禁；不启动每日自动调度，不写默认 Zotero 文库。
> 所有后续子智能体：MiniMax M4。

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
| M1-W01 | local API 写授权 | 隔离实例可 Allow/Always Allow/Deny；Server-ID 必填；key 不出现在日志/报告 | **部分通过**：隔离实例出现 `PaperLoop Worker` 授权框，用户选择 Always Allow；但客户端授权等待窗口约 47s，用户在约 4 分钟后点击，POST 已超时并重试 3 次，未取得 key、未写入条目 |
| M1-W02 | 父条目与导航 | 合成父条目、导航 note、集合归属写入并回读；CAS/冲突分类正确 | **阻塞**：授权超时；隔离库仍为 0 条 |
| M1-W03 | 双 PDF 上传 | 原/双语 PDF 三阶段上传、独立 key/MD5/路径、角色与父项回读正确 | **阻塞**：授权超时；未发起上传 |
| M1-W04 | 重放与恢复 | 同一结果包重放不重复建条目/附件；上传中断、key 过期、409/412 可恢复 | **阻塞**：fake transport 覆盖通过，真实重放待授权修复 |
| M1-R01 | Agent Runtime | 可编程触发、串行、resume、取消、超时、退出码均有实测语义 | **部分通过**：Codex exec 的触发/resume/工作区写入/禁子代理/显式 skill 路径/取消/取消后恢复均 PASS；并发 resume 与原生超时未实测（取消由适配器 taskkill 强制） → `integration/evidence/runtime-probe-report.json` |
| M1-P01 | 插件停用/卸载 | 无菜单、tab、window、host 残留；FTL 残留如实记录 | **实现与单测通过**：116/116 tests 覆盖 self_shutdown、disable/uninstall planning、报告先落盘；真实 disable/uninstall 尚未在隔离实例执行 |
| M1-P02 | 多窗口 | 第二主窗口不重复注册；无法安全验证则记录限制 | 待测 |
| M1-S01 | 默认文库保护 | 默认 `zotero.sqlite` 大小与修改时间不变 | **通过（截至最近检查）**：`integration/evidence/default-db-after.json` |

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

**M1 门禁仍未全部通过。** Git 基线已建立。当前首要缺陷是 LibraryWriter 的授权等待窗口必须独立可配置；修复后重跑真实授权/上传/重放。Agent Runtime 已具备可用的 Codex exec 路径，但需补并发串行实测。插件停用/卸载仍待真实探针。
