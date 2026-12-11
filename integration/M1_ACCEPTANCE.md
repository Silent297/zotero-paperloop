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
| M1-W01 | local API 写授权 | 隔离实例可 Allow/Always Allow/Deny；Server-ID 必填；key 不出现在日志/报告 | 待测 |
| M1-W02 | 父条目与导航 | 合成父条目、导航 note、集合归属写入并回读；CAS/冲突分类正确 | 待测 |
| M1-W03 | 双 PDF 上传 | 原/双语 PDF 三阶段上传、独立 key/MD5/路径、角色与父项回读正确 | 待测 |
| M1-W04 | 重放与恢复 | 同一结果包重放不重复建条目/附件；上传中断、key 过期、409/412 可恢复 | 待测 |
| M1-R01 | Agent Runtime | 可编程触发、串行、resume、取消、超时、退出码均有实测语义 | 调研中 |
| M1-P01 | 插件停用/卸载 | 无菜单、tab、window、host 残留；FTL 残留如实记录 | 探针实现中 |
| M1-P02 | 多窗口 | 第二主窗口不重复注册；无法安全验证则记录限制 | 待测 |
| M1-S01 | 默认文库保护 | 默认 `zotero.sqlite` 大小与修改时间不变 | 待最终复核 |

## 约束

- LibraryWriter 只写 `integration/zotero-m1/data`；
- 首次授权必须由用户在隔离 Zotero 窗口确认；
- 不直写 `zotero.sqlite`，不把 key/uploadKey 写入报告；
- 未通过全部必要门禁前，不启用自动调度。

## 结论

待主 Agent 填写。
