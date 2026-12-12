# PaperLoop M2 交接文档

> 交接时间：2026-12-12 09:50（Asia/Shanghai）
> 当前 HEAD：`1631c1e docs: record arXiv scaffold and M2 handoff state`
> 台账：`T0251`（in_progress）
> 目标：按 `docs/M2_PLAN.md` 推进；**不使用子智能体**；M2-0.G 前不启用每日调度、不写默认文库

## 1. 一句话状态

**M2-0.1～0.4a 已完成；M2-0.4b 只完成“真实 scaffold + 迷你真实翻译”，真实论文翻译、caption 自动提取、JobRunner 真实接入、Writer/插件链路仍未完成。** 当前可继续，但不能把 M2 标记完成。

## 2. 已验证结果

| 项 | 结果 |
|---|---|
| Worker tests | **98/98**，`python -B -m unittest discover -s worker/tests` |
| fixtures | **9/9** |
| 插件 tests | 上次 **116/116**；本轮未改插件代码，未重跑 |
| 默认 Zotero 库 | `42,762,240` bytes，mtime `2026-12-09T23:31:16+08:00`，未变 |
| Zotero 进程 | **无** |
| Git | clean；HEAD `1631c1e` |
| 真实 arXiv scaffold | `2612.17347`：src 21 页 → build 22 页，双 checker 通过；`skip_translation`，**无中文** |
| 迷你真实翻译 | 本地 OpenAI-compatible 网关翻译迷你文档，1→1 页，双 checker 通过 |
| 真实日报 | 真实 `cs.AI` 抓取生成不可变 issue；`keyword-profile-v1` 生成 2 个 56/A 可选候选 |
| 候选→Job | 真实候选 `select.submit` 生成 `queued` Job `job-36cb77587bcf49a9b57934ff16e99bac`，未执行 |

证据索引：[integration/evidence/README.md](../integration/evidence/README.md)

## 3. 已完成的 M2 组件

| 组件 | 文件 | 状态 |
|---|---|---|
| Job 控制原语 | `worker/paperloop_worker/ledger.py` | `claim_next_job`、`update_job`、pending/ready 校验；测试通过 |
| JobRunner 骨架 | `worker/paperloop_worker/job_runner.py` | 可注入阶段/writer、failed/pending/cancelled；尚未接真实阶段 |
| arXiv 源 | `worker/paperloop_worker/source_arxiv.py` | Atom 解析、稳定 candidateId、在线抓取 |
| 不可变日报 | `worker/paperloop_worker/daily_issue.py` | 同日期/内容重放不新增 |
| 关键词 scorer | `worker/paperloop_worker/scorer.py` | `keyword-profile-v1`，可复算，不伪造 |
| TeX/双语适配器 | `worker/paperloop_worker/paper_bilingual.py` | 真实 patch/apply/latexmk/双 checker；支持 `source_dir`、arXiv scaffold、caption TSV、`skip_translation` |
| Codex 翻译适配器 | `worker/paperloop_worker/codex_translator.py` | 提示词/行数保护有单测；**真实 Codex CLI 当前挂起/失败** |
| OpenAI-compatible 翻译 | `worker/paperloop_worker/http_translator.py` | 窄接口、单请求、行数保护；本地网关真实跑通迷你文档 |

关键证据：

- 真实 scaffold：[m2-arxiv-scaffold-result.json](../integration/evidence/m2-arxiv-scaffold-result.json)
- 迷你真实翻译：[m2-tex-real-llm-result.json](../integration/evidence/m2-tex-real-llm-result.json)
- 真实日报：[m2-live-profile-issue.json](../integration/evidence/m2-live-profile-issue.json)
- 已选择 Job：[m2-live-selected-job.json](../integration/evidence/m2-live-selected-job.json)
- Codex 失败记录：[m2-codex-translator-attempt.json](../integration/evidence/m2-codex-translator-attempt.json)

## 4. 未完成/阻塞

### 4.1 M2-0.4b 真实论文翻译与 caption

- **真实 2612.17347 只做了 scaffold，没有翻译**；`skip_translation=True`，build 中无 `\zh`，不能当双语交付。
- `PaperBilingualBuilder` 支持显式 `captions=(rel, fragment, zh)`，但**没有自动提取 caption** 或自动翻译 caption。
- Codex CLI 2026-12-12 实测：MCP `codex_apps` 启动超时/`codex_memories_write` 错误后退出 1；后续最小调用 90s 超时。**不要反复重试**，先换翻译通道。
- 本地 OpenAI-compatible 网关可用于翻译，但不要把网关 key 写入仓库；用环境变量。

### 4.2 M2-0.5 / 0.6 / M2-1～M2-4

- 真实构建产物尚未转 `ResultPackage` 交给 LibraryWriter。
- 插件仍主要使用 FakeBridge/FileBridge；真实 JobRunner 进度未接。
- 每日定时、启动补偿、pending_write 真 flush、租约/预算/断点、多源/去重、历史/阅读队列/反馈画像、arXiv stale 均未实现。

## 5. 关键约束（接手必须遵守）

1. **不开子智能体**；主 Agent 串行。
2. 只写隔离 Zotero `integration/zotero-m1/data`；禁止连接 `C:/Users/35150/Zotero/zotero.sqlite`。
3. M2-0.G 之前**不启用每日调度**；`health.kick` / `flushPendingWrite` 目前只返回 pending ID，不是真 flush。
4. 真实论文翻译必须先确认 token/时间预算；2612.17347 为 21 页，整篇翻译成本高，建议先按 section 试跑。
5. `paper-bilingual-tex` 本体不改；通过 `C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex` 调用。
6. Codex CLI 当前不可用；不要把它当作唯一翻译路径。
7. 本地 OpenAI-compatible 网关配置：`PAPERLOOP_TRANSLATOR_URL`、`PAPERLOOP_TRANSLATOR_MODEL`、`PAPERLOOP_TRANSLATOR_KEY`；key 不入库、不进报告、不写 `_progress.md`。

## 6. 复现命令

```powershell
# Worker 基线
python -B -m unittest discover -s worker/tests
python -B -m worker.paperloop_worker validate-fixtures

# 真实 arXiv scaffold（不翻译）
python - <<'PY'
from pathlib import Path
from worker.paperloop_worker.paper_bilingual import BuildSpec, PaperBilingualBuilder
spec = BuildSpec(
    name="arxiv2612",
    out_root=Path("worker/validation/m2-arxiv-scaffold"),
    skill_root=Path(r"C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex"),
    arxiv_id="2612.17347",
    skip_translation=True,
    timeout_seconds=900,
)
print(PaperBilingualBuilder(spec).run().to_dict())
PY

# 迷你真实翻译（env 由本机网关提供，不要提交 key）
# $env:PAPERLOOP_TRANSLATOR_URL = "http://127.0.0.1:3425/v1"
# $env:PAPERLOOP_TRANSLATOR_MODEL = "ustc/deepseek-flash-2"
# $env:PAPERLOOP_TRANSLATOR_KEY = "<local gateway token>"
python - <<'PY'
from pathlib import Path
from worker.paperloop_worker.paper_bilingual import BuildSpec, PaperBilingualBuilder
from worker.paperloop_worker.http_translator import OpenAIChatTranslator
spec = BuildSpec(
    name="mini",
    out_root=Path("worker/validation/m2-tex-real-llm"),
    skill_root=Path(r"C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex"),
    source_dir=Path("worker/tests/data/tex_mini"),
    main_tex="main.tex",
)
print(PaperBilingualBuilder(spec, OpenAIChatTranslator.from_env()).run().to_dict())
PY
```

## 7. 建议的下一步顺序

1. **M2-0.4b-1：caption 自动提取**
   - 从 `src/**/*.tex` 提取 `\caption{...}`（含嵌套花括号）；
   - 生成 `(rel, unique fragment, zh)`；
   - 用 `http_translator` 的 caption 模式翻译；
   - 用 `add_captions.py` 的 `插入 N/N` 断言；
   - 在 mini caption 文档上测试 built，不伪造 missing caption。
2. **M2-0.4b-2：真实单节翻译**
   - 取 2612.17347 的**一个 section**，用 `OpenAIChatTranslator` 翻译；
   - 只在该 section 上跑 apply + 编译 + 双 checker；
   - 记录 token/耗时；不要直接整篇 21 页。
3. **M2-0.4b-3：整篇真实论文**
   - 通过 section loop；逐节编译；确认 `\zh` 数、caption 数、英文 N/N；
   - 生成 `交付说明.md` 和双语 PDF；这是 M2-0.G 的核心证据。
4. **M2-0.5**：把 builder 的 `sourcePdf`/`bilingualPdf`/pages/quality 转 `ResultPackage`，接 `LibraryWriter`，在隔离 Zotero 重放。
5. **M2-0.6**：插件读真实 FileBridge 的 issue/job/events，显示真实阶段；不要用 FakeBridge 冒充。
6. 之后才做 M2-1 定时、M2-2 租约/预算、M2-3 多源、M2-4 历史/反馈。

## 8. 现场细节

- 隔离 M1 实例：`integration/zotero-m1/profile`，Server-ID `GQ8niRhtqV07`，当前停止。
- M0 插件 profile：`integration/zotero-m0/profile`，插件已重装 active，`lifecycleAction=none`。
- 真实 arXiv 2612.17347 的 scaffold 根：`worker/validation/m2-arxiv-scaffold/arxiv2612/`（`validation/` 被 `.gitignore`）。
- 真实日报/选择：`worker/validation/m2-live-profile/`（含 issue + queued Job）。
- 默认库保护记录：[default-db-after.json](../integration/evidence/default-db-after.json)。

## 9. Git / 台账

- 当前 HEAD：`1631c1e`
- 最近关键提交：`c463992` TeX adapter、`8ce269c` mini evidence、`367a0fd` Codex translator、`105a2c5` HTTP translator、`55a6260` scaffold-only、`1631c1e` handoff docs。
- 无远程；M1 标签 `m1-2026-12-11` 仍在 `348f8f1`；M2 尚未打标签。
- 台账 `T0251` 仍为 `in_progress`；完成后追加 `done` 并刷新 `_tasklog/BOARD.md`。

## 10. 交接检查表

- [ ] 读 `docs/M2_PLAN.md` 与 `integration/M2_READINESS.md`
- [ ] 跑 98/98 tests 与 9/9 fixtures
- [ ] 确认无 Zotero 进程、默认库 mtime 未变
- [ ] 从 M2-0.4b-1 caption 提取开始
- [ ] 不启用每日调度、不写默认文库、不开子智能体
