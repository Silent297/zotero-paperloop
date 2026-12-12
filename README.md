# PaperLoop for Zotero

Zotero 10 内的论文闭环工作台：每日候选 → 用户选择 → `paper-bilingual-tex` 中英对照 PDF → local API 自动写回 → 原文/双语阅读与反馈。

## 当前状态

**M0 与 M1 门禁已完成；M2 自动化与故障恢复启动中。M1 的手动完整闭环仍未完成（真实 Agent 翻译/caption、真实 Writer 注入与插件真实链路尚未接上），因此当前仍不可用于默认文库，也不启用每日定时。**

已验证：契约 9/9、插件 116/116、Worker 98/98；真实 arXiv `cs.AI` 抓取可生成不可变日报（重放不新增），`keyword-profile-v1` 可产生可选候选；迷你 TeX 经真实 pdflatex/ctex 构建并通过双 checker，本地 OpenAI-compatible 网关可产出真实中文译文；真实 arXiv 2612.17347 scaffold 21→22 页且双 checker 通过（未译）；真实 arXiv `2504.19413` 的 src/build 均编译为 23 页且零错误/缺字；FileBridge 跨端联调通过；隔离 Zotero 10.0.10 中真实完成 local API 授权/父条目/双 PDF 上传/重放，以及插件停用、卸载和多窗口探针；Codex `exec` 的并发 resume 被 active-writer 拒绝，取消后可恢复。M2 先补 M1 手动闭环，详见 [M2 规划](docs/M2_PLAN.md) 与 [M2 就绪审计](integration/M2_READINESS.md)。

- [调研报告](调研-Zotero每日论文推送插件.md)
- [产品与技术构思](设计构思-Zotero一体化论文工作流.md)
- [三 Agent 分工计划](分工计划-Zotero一体化论文工作流.md)
- [共享契约](contracts/README.md)
- [M0 验收记录](integration/M0_ACCEPTANCE.md)
- [M1 门禁验收](integration/M1_ACCEPTANCE.md)
- [M2 执行规划](docs/M2_PLAN.md)
- [M2 就绪审计](integration/M2_READINESS.md)
- [M2 交接文档](docs/HANDOFF_M2.md)
- [项目断点](_progress.md)

## 目录

- `contracts/`：主 Agent 独占的共享规范；
- `fixtures/`：跨端版本化测试样本；
- `plugin/`：Zotero 插件（主 Agent 串行维护，不使用子智能体）；
- `worker/`：Python Worker（主 Agent 串行维护；历史交付署名保留在证据文件）；
- `integration/`：主 Agent 负责的隔离联调与验收。

## 当前硬边界

Windows + Zotero `10.0.*` + arXiv e-print；真实 `paper-bilingual-tex` 串行执行；不写 `zotero.sqlite`；不把任务队列放 Zotero prefs；不自动翻译全部推荐；不承诺双 PDF 批注自动同步。

## 版本管理

本项目在 `zotero-daily-paper/` 内独立使用 Git，父目录 `Agentic Coding` 仍不是 Git 仓库，也没有改变其它项目。

- 首个基线提交保存源码、契约、fixtures、文档和小型证据快照；
- `.gitignore` 排除 `plugin/node_modules`、构建产物、`worker/validation`、隔离 Zotero profile/data、runtime probe 和桥接运行目录；
- 小型证据复制到 `integration/evidence/` 与 `worker/evidence/`，避免提交敏感或庞大的运行环境；
- `.gitattributes` 统一文本 LF，PowerShell 保持 CRLF；
- 不提交 `.env`、key、cookie、local API 写 key 或 uploadKey。

常用命令：

```powershell
git status
git diff
git log --oneline --decorate
git add -A
git commit -m "docs: ..."
```
