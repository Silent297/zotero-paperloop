# PaperLoop · M2 总验收（M2-5）

> 日期：2026-12-12 ｜ 执行：dsh:lead（主 Agent 串行，全程未使用子智能体）
> 范围：M2-0 前置闭环、M2-1 自动化、M2-2 恢复、M2-3 来源、M2-4 历史与反馈

## 1. 结论：**M2 Go（附条件）**

M2 的每个里程碑都有真实或隔离证据；默认文库未被触碰；每日调度**默认关闭**，需用户单独授权后才可启用。

> 2026-12-12 补记：附条件 1 已关闭。用户确认验收只要求“打开一个双语对照 Reader 标签”，不要求两个标签页并存；实测双语 9/30 正常渲染，详见 §5。其余附条件不变。

## 2. 里程碑与证据

| 里程碑 | 状态 | 关键事实 | 证据 |
|---|---|---|---|
| M2-0.1 审计 | 完成 | 结论：M2 不能直接开调度，需先补 M1 闭环 | [M2_READINESS.md](M2_READINESS.md) |
| M2-0.2 JobRunner | 完成 | 控制原语 + 阶段循环，pending/ready 门禁 | `worker/tests/test_job_control.py`、`test_job_runner.py` |
| M2-0.3 单一 arXiv 源/日报/scorer | 完成 | 真实 arXiv `cs.AI`，幂等 issue，keyword-profile-v1 | [m2-live-profile-issue.json](evidence/m2-live-profile-issue.json) |
| M2-0.4a TeX 适配器 | 完成 | 真实 patch→apply→latexmk→双 checker | [m2-tex-mini-result.json](evidence/m2-tex-mini-result.json) |
| M2-0.4b-1 caption 自动链路 | 完成 | 嵌套花括号、跳过注释、`插入 N/N` 强制 | [m2-caption-auto-result.json](evidence/m2-caption-auto-result.json) |
| M2-0.4b-2 单节真实翻译 | 完成 | 引言 7/7，7,081 token | [m2-arxiv-section-result.json](evidence/m2-arxiv-section-result.json) |
| M2-0.4b-3 整篇真实翻译 | 完成 | 13 正文文件、`\zh` 83、`\zhcap` 13/13、21→30 页、双 checker | [m2-arxiv-full-result.json](evidence/m2-arxiv-full-result.json) · [渲染页](evidence/m2-arxiv-full-page3.png) |
| M2-0.5 LibraryWriter 接入 | 完成 | Job `ready`，`I66KY99J` + 双 PDF + note；重放零新增 | [m2-pipeline-result.json](evidence/m2-pipeline-result.json) · [m2-replay-check.json](evidence/m2-replay-check.json) |
| M2-0.6 插件真实链路 | 完成 | `bridgeKind=file`、`jobFound=true`、按 attachmentId 打开双 PDF | [plugin-gate-report.json](evidence/plugin-gate-report.json) |
| M2-0.G 门禁 | 通过（附条件） | 真实论文全链路 + 失败路径 | [M2_ACCEPTANCE.md](M2_ACCEPTANCE.md) |
| M2-1 定时与幂等 tick | 完成（默认关闭） | 同日重放同 issue、补跑 2 天、真实 flush 复用条目 | [m2-scheduler-result.json](evidence/m2-scheduler-result.json) |
| M2-2 租约/取消/重试/预算 | 完成 | 无租约即回收、持久取消、checkpoint 续跑、attempt 上限、时间预算 | [m2-recovery-result.json](evidence/m2-recovery-result.json) |
| M2-3 多源与 stale | 完成 | 真实 OpenAlex 抓取、DOI 跨源合并、v1→v2 使 artifact stale、tick 可注入第二源 | [m2-multi-source-result.json](evidence/m2-multi-source-result.json) |
| M2-4 历史与反馈 | 完成 | 只读快照历史、阅读队列与机器队列分离、显式画像应用 | [m2-history-result.json](evidence/m2-history-result.json) |

## 3. 验收核对（2026-12-12 实测）

```text
python -B -m unittest discover -s worker/tests   → 190 tests, OK
python -B -m worker.paperloop_worker validate-fixtures → PASS all 9 registered fixtures
cd plugin && npm run test                        → 117 pass / 0 fail
python -B integration/verify_default_db_unchanged.py
  → Length 42,762,240 / LastWriteTime 2026-12-09T23:31:16.6822641+08:00（未变）
paper-bilingual-tex 目录 09:40 后被修改的文件数 → 0
密钥扫描（git ls-files + 凭据模式）→ 仅命中 test_zotero_local.py 的脱敏负例
ScheduleConfig().enabled → False
```

## 4. 约束遵守情况

| 约束 | 结果 |
|---|---|
| 不使用子智能体 | 全程主 Agent 串行 |
| 只写隔离文库 `integration/zotero-m1` | 写回实例 `GQ8niRhtqV07`；默认库大小/mtime 未变 |
| M2-0.G 前不启用每日定时 | 调度默认 `enabled=False`；本轮未启用任何定时器 |
| 不改 `paper-bilingual-tex` 本体 | 技能目录 0 个文件被改 |
| 不写密钥/网关 token | 仓库内无凭据；网关仅经环境变量；证据 JSON 只含脱敏结果 |
| 不把 fake 标 PASS | 迷你/fake 用例一律标注；真实论文、真实写回、真实抓取单独成证据 |

## 5. 附条件与已知限制（不掩盖）

1. **Reader 打开（2026-12-12 已关闭）**：验收要求为用户确认的“打开一个双语对照标签即可”，不要求两个标签页并存。实测双语 `QQ9CVS8I` 在真实 Reader 中显示第 9/30 页，中文对照正常，截图见 [m2-reader-bilingual-page9.png](evidence/m2-reader-bilingual-page9.png)；原版 `QI3K8R9B` 也单独验证可打开（1/21，见 [m2-reader-original-page1.png](evidence/m2-reader-original-page1.png)），但不是验收必需。Zotero 10 复用单个 Reader 标签，正好符合该要求；`Zotero_Tabs._tabs` 返回空仍属探测限制，不作为失败依据。详见 [m2-reader-verification.json](evidence/m2-reader-verification.json)。
2. **租约/预算错误码**：v0.1 `ErrorInfo` 无租约或预算码，回收原因写入事件，预算超限以 `INTERNAL_ERROR` + `retryable=false` 表示；新增枚举需要 fixture 与影响分析。
3. **stale Job 状态**：契约无 `stale` Job 状态，用 `degraded` 承载，精确含义在 artifact 的 `status=stale` 与 `quality.staleReasons`。
4. **Zotero 10 数字 ID**：local API 不返回 `itemId`，写后需只读回读补齐（已固化为续写，不重建）。
5. **多源接入方式**：`Scheduler(extra_fetches=...)` 会在去重后再做候选截断，默认 tick 仍只跑 arXiv（未注入第二源即不产生多源 issue）。
6. **ctex 文本层**：中文在 PDF 文本层是乱码，判定以 CJK 字体 span 与渲染页为准。

## 6. 复现入口

```powershell
python -B worker/tools/m2_full_paper_evidence.py        # 整篇双语
python -B worker/tools/m2_pipeline_run.py --execute     # 真实 Job 写回
python -B worker/tools/m2_replay_check.py               # 重放幂等
python -B worker/tools/m2_gate_capture.py               # 插件真实链路
python -B worker/tools/m2_schedule_evidence.py          # M2-1
python -B worker/tools/m2_recovery_evidence.py          # M2-2
python -B worker/tools/m2_multi_source_evidence.py      # M2-3
python -B worker/tools/m2_history_evidence.py           # M2-4
python -B integration/verify_default_db_unchanged.py    # 默认库保护
```

## 7. 启用每日调度的前置（需用户单独授权）

1. 用户显式确认；
2. 配置 `ScheduleConfig(enabled=True)` 并提供时区与 `lookback_days`；
3. 为 Bridge 注入 `flush` 回调（否则 `flushPendingWrite` 仍只列出队列）；
4. 首次启用后观察一次真实 tick 与一次真实 flush。
