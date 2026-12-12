# PaperLoop · M2-0.G 门禁验收

> 日期：2026-12-12 ｜ 执行：dsh:lead（主 Agent 串行，无子智能体）
> 范围：M2-0 前置闭环（0.1～0.6）与 M2-0.G 门禁。M2-1～M2-5 见文末「未完成」。

## 1. 结论

**M2-0.G 通过（附条件）**：一篇真实论文 `arXiv 2612.17347` 在隔离实例 `GQ8niRhtqV07` 上走完「候选 → 选择 → 构建 → 写回 → 双 PDF 打开」，默认库大小与 mtime 未变，同一请求重放不重复建条目/附件，失败路径有构建失败与授权 pending_write 两类证据。

附条件：插件侧「打开双 PDF」由插件自身探针记录（`openPdf` 返回 ok、`openedKeys` 含两个真实 `attachmentId`），未从 Zotero Reader 的标签栏二次确认（`Zotero_Tabs._tabs` 未观察到 reader 条目）；该限制在 §6 明示，不计为完整 CDP 级证明。

## 2. 链路证据

| 环节 | 事实 | 证据 |
|---|---|---|
| 候选 | 真实 arXiv `cs.AI` 日报，候选 `arxiv:2612.17347`，`gatePassed=true` | [m2-live-profile-issue.json](evidence/m2-live-profile-issue.json) |
| 选择 | `select.submit` 生成 `queued` Job | [m2-live-selected-job.json](evidence/m2-live-selected-job.json) |
| 构建 | 13 个正文文件、`\zh` 83、`\zhcap` 13/13、21→30 页、双 checker 通过 | [m2-arxiv-full-result.json](evidence/m2-arxiv-full-result.json) · [渲染页](evidence/m2-arxiv-full-page3.png) |
| 写回 | Job `ready`；父条目 `I66KY99J`（itemId 5）；原版 `QI3K8R9B`(6)、双语 `QQ9CVS8I`(7)、导航 note | [m2-pipeline-result.json](evidence/m2-pipeline-result.json) |
| 重放 | 同包重放两次：附件 `reused/exists`，子项 3→3，零新增 | [m2-replay-check.json](evidence/m2-replay-check.json) |
| 双 PDF 打开 | 插件真实 FileBridge 读到 Job；`openPdf` 两个角色均 `settled=ok`，`openedKeys` = `...:original_pdf:6`、`...:bilingual_pdf:7` | [plugin-gate-report.json](evidence/plugin-gate-report.json) |
| 默认库保护 | `42,762,240` bytes，mtime `2026-12-09T23:31:16+08:00` 未变 | [default-db-after.json](evidence/default-db-after.json) |

## 3. 失败路径

| 场景 | 结果 | 证据 |
|---|---|---|
| 未授权写入 | Job `pending_write / not_authorized`，不产生半成品 | [m2-pipeline-pending-write.json](evidence/m2-pipeline-pending-write.json) |
| Zotero 未运行 | Job `pending_write / zotero_not_running` | [m2-pipeline-zotero-stopped.json](evidence/m2-pipeline-zotero-stopped.json) |
| 构建期网关超时 | Job `failed / translating_sections`，标记 retryable | [m2-pipeline-timeout-failed.json](evidence/m2-pipeline-timeout-failed.json) |
| 标题未命中 | `CAPTION_INCOMPLETE`（单测 + 迷你实测） | [m2-caption-auto-result.json](evidence/m2-caption-auto-result.json) |
| 坏 fragment | `CAPTION_INCOMPLETE`，不静默通过 | 同上 |

## 4. 复现命令

```powershell
# 1) 整篇双语（真实网关经 PAPERLOOP_TRANSLATOR_* 提供）
python -B worker/tools/m2_full_paper_evidence.py

# 2) 真实 Job 构建 + 写回隔离库（会弹一次 Zotero 写授权，选 Always Allow）
python -B worker/tools/m2_pipeline_run.py --execute --authorization-timeout 900

# 3) 重放幂等
python -B worker/tools/m2_replay_check.py

# 4) 插件真实链路（停实例 → 装 XPI → 预置 prefs → 启动 → 读 gate 报告）
python -B worker/tools/m2_gate_capture.py

# 5) 默认库未变
python -B integration/verify_default_db_unchanged.py
```

## 5. 门禁判定

| 判据 | 结果 |
|---|---|
| 一篇真实论文候选→选择→构建→写回→双 PDF 打开 | ✅（打开为插件侧记录，见 §6） |
| 默认库大小/mtime 不变 | ✅ |
| 同一请求重放不重复建 Job/条目/附件 | ✅ 附件 `reused`，子项 3→3 |
| 失败路径覆盖构建失败与授权/pending_write | ✅ |
| 自动调度未启用 | ✅ 本验收未启用任何定时器 |
| 未写默认文库、未改 `paper-bilingual-tex` 本体 | ✅ 技能目录 0 个文件被改 |

## 6. 已知限制（不掩盖）

1. `readerTabs` 为空：探针通过 `Zotero_Tabs._tabs` 未观察到 reader 条目；双 PDF 打开以插件 `openPdf` 的 `openedKeys` 与 `info` 通知为证，未做截图级确认。
2. Zotero 10 local API 不返回数字 ID，写后需只读回读补齐（已在 `claim_pending_write` 中固化为「续写」而非重建）。
3. 图表标题中文由 `\zhcap` 追加在英文 `\caption` 之后；图内文字与表格数据单元按技能规则不译。
4. ctex PDF 缺 CJK ToUnicode，文本层是乱码；中文是否入 PDF 以 CJK 字体 span 与渲染页确认。

## 7. 未完成（不属 0.G）

- M2-1 每日定时与幂等 tick（未启用）
- M2-2 租约/心跳/崩溃回收、取消/重试/断点、费用上限
- M2-3 多来源与跨源去重、arXiv 新版本 stale
- M2-4 历史日报/阅读队列/显式反馈画像
- M2-5 M2 总验收

## 8. 2026-12-12 复核补记

- **验收要求已满足**：用户确认只需打开一个双语对照 Reader 标签，不要求两个标签页。实测双语 `QQ9CVS8I` 显示 9/30、中文对照正常；原版 `QI3K8R9B` 也单独验证可打开（1/21），但不是验收必需。证据见 [m2-reader-verification.json](evidence/m2-reader-verification.json)、[双语页](evidence/m2-reader-bilingual-page9.png)、[原版页](evidence/m2-reader-original-page1.png)。
- **单 Reader 标签符合要求**：Zotero 10 在该实例中复用同一个 Reader 标签，打开第二个 PDF 会替换当前文档；这正是“单标签”验收所期望的行为。§6.1 的 `readerTabs` 为空应解释为 `Zotero_Tabs._tabs` 探测不可靠，而非打开失败。
- **gate 探针已关闭**：`extensions.zotero.paperloop.gate.enabled=false`；重启后无 Reader 自动打开，gate 报告未重写。见 [m2-gate-probe-disabled.png](evidence/m2-gate-probe-disabled.png) 与 [m2-gate-rerun-report.json](evidence/m2-gate-rerun-report.json)。
- 本节只作补记，不改写 §1 的 0.G 结论。
