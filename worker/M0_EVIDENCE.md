# PaperLoop Worker · M0 实测证据

2026-12-11，Windows 11。本轮 M0 的 Worker 文件 Bridge、ledger、9 个共享 fixtures 与 Mem0 scaffold 基线均通过。BE-11～BE-13 完成接口复核和隔离试验输入准备。Zotero 授权、真实上传与回读仍待隔离验证，因此这份证据只覆盖后端 M0 所列切片。

## 文件清单

| 路径 | 交付 |
|---|---|
| [pyproject.toml](pyproject.toml)、[包版本](paperloop_worker/__init__.py)、[CLI](paperloop_worker/__main__.py) | 独立 Python 包、只读 fixture 验证、环境预检、seed/poll/demo、事件与阅读状态回读 |
| [contracts.py](paperloop_worker/contracts.py) | canonical v0.1 Draft 2020-12 加载、严格 JSON、版本校验、产物相对路径验证 |
| [ledger.py](paperloop_worker/ledger.py) | SQLite v1 迁移、事务回放、issue/job/artifact/feedback、独立阅读投影 |
| [bridge.py](paperloop_worker/bridge.py) | 原子写入、重复 ACK、事件序号、快照及恢复发布 |
| [test_worker.py](tests/test_worker.py) | 12 项 `unittest` |
| [preflight.py](paperloop_worker/preflight.py)、[scaffold_baseline.py](validation/scaffold_baseline.py)、[run_scaffold.ps1](validation/run_scaffold.ps1)、[scaffold_latexmk.py](validation/scaffold_latexmk.py) | 预检、真实技能入口和基线日志收集 |
| [prepare_zotero_inputs.py](validation/prepare_zotero_inputs.py)、[Zotero 接口复核](ZOTERO_LOCAL_API.md) | 隔离验证准备、BE-11～BE-13 接口和故障用例 |
| [README.md](README.md) | CLI、Bridge 接线、支持范围和真实 scaffold 复现命令 |

Worker 代码、demo 数据、TeX 产物和合成 PDF 均位于 `worker/`。共享契约由主 Agent 发布，本轮 Worker 对其只读。未对 Zotero 实例发起请求或写入文库，未改外部技能，也未安装系统软件。

## Headless 测试

| 命令 | 实测结果 |
|---|---|
| `python -B -m unittest discover -s worker/tests -v` | 12/12，0.994 秒。覆盖原子替换和异常保留旧值、忽略 `.tmp`、同 requestId 与新 requestId 的幂等重放、发布中断后从 SQLite 恢复、事件乱序/重传、损坏 JSON/UTF-8/重复字段/版本不符/文件名不符、批量事务回滚、pending_write 重启和健康 kick、阅读与机器状态独立、未来 ledger 版本拒绝。 |
| `python -B -m worker.paperloop_worker validate-fixtures` | 9/9，退出 0。原有 8 个 fixture 和主 Agent 补充的 ACK fixture 全部通过。Worker CLI 不调用会重建 ready snapshot 的共享集成脚本。 [fixture manifest](../fixtures/manifest.json) |
| `python -B -m worker.paperloop_worker demo` | 退出 0。同一 `req-select-0001` 首次返回 `completed/duplicate:false`，重新打开 ledger 后返回 `duplicate:true`。两次 ACK 的 Job ID 和时间戳一致。Snapshot `seq=2` 含一个 `queued/selected` Job，事件为 `issue.updated`、`job.updated`。 [重放 ACK](validation/demo/demo-c2l2vkr_/commands/ack/req-select-0001.json) · [快照](validation/demo/demo-c2l2vkr_/snapshots/latest.json) |
| `python -B -m worker.paperloop_worker events --root worker/validation/demo/demo-c2l2vkr_ --since 1` | 退出 0，仅返回 `seq=2` 的 `job.updated`。 |
| `python -B -m paperloop_worker --help`（从 `worker/` 执行） | 退出 0，验证独立源码包入口。 |
| `python -B worker/validation/prepare_zotero_inputs.py` | 退出 0，生成 1/2 页两种 PDF、HTML 导航与 SHA-256/MD5/大小/mtime 清单。 [合成输入 manifest](validation/zotero/inputs-iiklsg_k/manifest.json) |

## 环境预检

| 项 | 实测 |
|---|---|
| Windows | Windows 11，build 26200 |
| Python / SQLite | 3.14.5 / 3.50.4 |
| Node.js | v24.16.0 |
| pdflatex | pdfTeX 1.40.27，TeX Live 2025 |
| latexmk | 4.86a |
| tar | GNU tar 1.35 |
| PowerShell | 5.1.26100.8875 |
| Python 库 | jsonschema 4.26.0，pypdf 6.20.0 |
| ctex | `kpsewhich ctex.sty` 成功 |

必需项均可用。预检报告包括实际解析到的命令路径、退出码和原始版本输出。依赖缺失时，运行器会先写 `ENV_DEPENDENCY_MISSING` 证据并在下载前退出。 [实测预检](validation/tex/mem0-kufxn2rc/preflight.json)

## Mem0 · scaffold 基线 PASS

```powershell
python -B worker/validation/scaffold_baseline.py --skill-root "<paper-bilingual-tex 安装目录>"
```

技能文档中的样本为 `Mem0`（arXiv `2504.19413`）。运行器以 `-Name Mem0 -Arxiv 2504.19413 -OutRoot <worker/validation/tex/运行目录>` 调用已安装的原版 `scaffold.ps1`。真实下载归档 969,156 字节，SHA-256 `1dae3aede2be3a87203a8e701a7c0902fc82c0b21c7d135b4e423fb0336d3c20`。两次 latexmk 退出 0，入口都是 `main.tex`。pypdf 独立计页 23 → 23，两个 TeX 日志均 0 行 `^!`、0 条 `Missing character`。 [arXiv e-print](https://arxiv.org/e-print/2504.19413) · [结果 JSON](validation/tex/mem0-kufxn2rc/result.json) · [原始编译日志](validation/tex/mem0-kufxn2rc/Mem0/src/main.log) · [补丁编译日志](validation/tex/mem0-kufxn2rc/Mem0/build/main.log)

首次拿到完整的编译器日志时，`src` 已通过，`build` 退出 12。原 scaffold 从 `src` 复制 `main.log` 与 PDF，又清掉 `main.aux`。latexmk 4.86a 随后依据旧日志先跑 BibTeX，空 aux 触发 `I found no citation commands` 等错误。Worker 包装器在补丁编译前仅清理新建 `build/` 内这两个复制件，随后由相同编译命令完成，并添加 `-norc` 和 `-no-shell-escape`。早期的 PowerShell 捕获/作用域诊断也保留在相应运行目录。 [可复现失败日志](validation/tex/mem0-dm_gan2y/latexmk-build.log) · [成功 src 转录](validation/tex/mem0-kufxn2rc/latexmk-src.log) · [成功 build 转录](validation/tex/mem0-kufxn2rc/latexmk-build.log) · [原始控制台日志，Windows CP936](validation/tex/mem0-kufxn2rc/scaffold.log)

## BE-11～BE-13 复核

- **BE-11** 确认 Zotero 10 本地写 API 的人工授权、单次／记住 key、Server-ID 和本地对象版本语义。授权撤销、实例切换与版本冲突各自具有独立处理路径。
- **BE-12** 给出 `flush_pending` / `reconcile` 接口、写入意图的持久化键、父条目／集合／导航的版本条件、409/412 与超时后回读。离线结果包重放沿用同一入口。
- **BE-13** 给出 `ensure_pdf_attachment` 接口、三阶段本地上传、MD5 命中、上传中断／过期恢复，以及 `attachmentId` + `attachmentKey` 回读要求。已备妥合成测试材料。 [Zotero 接口与验证步骤](ZOTERO_LOCAL_API.md)

## 未验证项

- Zotero 10.0.10 隔离实例的实际授权、撤销、三阶段上传、数字附件 ID 回读、双阅读入口和重放去重。9 个共享 fixtures 中的 ready/pending 都是合成状态证据。
- TokenWorks/Codex 的可编程串行启动、真实论文标题与库内页数核对、正文或 caption 翻译、全文双 checker 及其他 arXiv 模板。Mem0 两份 23 页文件只证明 scaffold 基线。
- 前后端实际环境的 Bridge 联调、持续调度和长期事件目录规模。M0 Worker 的 `pending_write` 测试验证持久化和查询，不执行 Zotero 写回。
