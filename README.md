# PaperLoop for Zotero

Zotero 10 内的论文闭环工作台：每日候选 → 用户选择 → `paper-bilingual-tex` 中英对照 PDF → local API 自动写回 → 原文/双语阅读与反馈。

## 当前状态

**M0：契约与风险验证已完成。M1：门禁清障进行中，尚不可用于真实文库。**

已验证：契约 9/9、前端 116/116、Worker 57/57；真实 arXiv `2504.19413` 的 src/build 均编译为 23 页且零错误/缺字；插件 FileBridge 与 Python Worker 跨端联调通过；隔离 Zotero 10.0.10 中真实加载插件、打开 tab/独立窗口、按两个 attachment ID 打开双 PDF；Codex `exec` 的触发/resume/取消/恢复探针通过。M1 尚缺真实 local API 授权上传验证与插件停用/卸载验证。详见 [M0 验收](integration/M0_ACCEPTANCE.md) 与 [M1 门禁](integration/M1_ACCEPTANCE.md)。

- [调研报告](调研-Zotero每日论文推送插件.md)
- [产品与技术构思](设计构思-Zotero一体化论文工作流.md)
- [三 Agent 分工计划](分工计划-Zotero一体化论文工作流.md)
- [共享契约](contracts/README.md)
- [M0 验收记录](integration/M0_ACCEPTANCE.md)
- [项目断点](_progress.md)

## 目录

- `contracts/`：主 Agent 独占的共享规范；
- `fixtures/`：跨端版本化测试样本；
- `plugin/`：MiniMax M4 负责的 Zotero 插件；
- `worker/`：M0 由 ChatGPT 6.2 Sol（High）交付；后续任何子智能体协作一律使用 MiniMax M4；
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
