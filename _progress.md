# zotero-daily-paper · 断点

> 项目：`zotero-daily-paper` ｜ 更新：2026-12-11 12:40 by qoder ｜ 台账：T0247 · T0248 · T0249

## 目标

形成 Zotero 10 内每日推荐、论文选择、paper-bilingual-tex 双语 PDF 构建、自动入库与阅读反馈的一体化方案。用户已于 2026-12-10 授权开始推进；当前仅执行 M0 契约、骨架与隔离环境风险验证，不进入 M1 自动调度，不修改真实文库。

## 步骤

- [x] 完成现有方案、插件生态、Zotero 10 能力与中文社媒调研 — 2026-12-10 by qoder → `调研-Zotero每日论文推送插件.md`
- [x] 按真实 paper-bilingual-tex 契约完成一体化产品与技术构思 — 2026-12-10 by qoder → `设计构思-Zotero一体化论文工作流.md`
- [x] 由主 Agent 协调 MiniMax M4 前端与 Kimi K3.1-Pro 后端，产出详细分工计划 — 2026-12-10 by qoder → `分工计划-Zotero一体化论文工作流.md`
- [x] 用户确认开始推进，按推荐默认值进入 M0；真实文库写入和 M1 自动调度仍未授权 — 2026-12-10 by qoder。
- [x] M0：主 Agent 发布契约 v0.1、9 个 fixtures 和隔离验收模板，schema 验证全通过 — 2026-12-11 by qoder → `contracts/` `fixtures/` `integration/M0_ACCEPTANCE.md`
- [x] M0-T02：真实 arXiv 2504.19413 e-print、src 基线与 patched build 均通过，双方 23 页且零错误/缺字 — 2026-12-11 by qoder → `worker/validation/tex/mem0-kufxn2rc/result.json`
- [x] M0：MiniMax M4 交付插件骨架与 fake 工作台；主 Agent 复跑 85/85 tests 与 XPI 构建通过 — 2026-12-11 by qoder → `plugin/M0_EVIDENCE.md`
- [x] M0：真实插件 FileBridge + Python Worker 跨端提交/ACK/重放通过，只生成一个 Job — 2026-12-11 by qoder → `integration/results/bridge-smoke.json`
- [x] M0：ChatGPT 6.2 Sol（High）交付 Worker/文件 Bridge 与 TeX 基线；主 Agent 复跑 12/12 单测、9/9 fixtures 和幂等 demo 均通过 — 2026-12-11 by qoder → `worker/M0_EVIDENCE.md`
- [x] M0：隔离 Zotero 10.0.10 真实加载插件，tab/独立窗口、双 PDF attachment ID、清理 spike 均通过 — 2026-12-11 by qoder → `integration/zotero-m0/spike-report.json`
- [x] M0：主 Agent 完成 go/no-go；结论为 **M0 完成、M1 No-Go**，未通过项已记录 — 2026-12-11 by qoder → `integration/M0_ACCEPTANCE.md`

## M1 门禁清障（T0249）

- [ ] MiniMax M4 实现 LibraryWriter HTTP client/CLI 与故障测试。
- [ ] 主 Agent 在隔离 Zotero 验证授权、父条目/导航/双 PDF 上传、Server-ID/CAS 与重放去重。
- [ ] MiniMax M4 调研生产 Agent Runtime 的可编程触发、串行恢复与超时语义。
- [ ] 主 Agent 验证插件停用/卸载无菜单、tab、window、host 残留，并记录多窗口限制。
- [ ] 更新 M1 门禁结论；未通过前不启用自动调度、不写真实文库。

## 下一步

两个 MiniMax M4 子任务并行：LibraryWriter 实现（worker/**）与 Agent Runtime 只读调研；主 Agent 准备隔离 Zotero 和插件生命周期验证。所有后续子智能体一律使用 MiniMax M4。

## 已知坑

- `paper-bilingual-tex` 位于 `Desktop/Research/.dsh/skills/` 项目级根，不在四个全局 skill 安装位。
- Zotero 10 local API 已支持写与文件上传；旧 zotero skill 的“只读”说明不适用于本方案的 Zotero 10 基线。
- 2026-12-10 全库 `tasklog check` 报 261 个既有历史路径/旧任务错误，均不指向本项目；未修改无关台账，当前项目注册与 `_progress.md` 已单独验证。
