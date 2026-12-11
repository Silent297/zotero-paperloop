# M0 隔离验证记录

> 目标：验证契约、前端 fake 工作台、Worker 文件 Bridge、真实 paper-bilingual-tex 基线和 local API 能力。
> 禁止：写真实 Zotero 文库、启动每日自动调度、把 mock 结果当真实端到端成功。

## 环境登记

| 项 | 实测值 | 证据 |
|---|---|---|
| OS | Microsoft Windows NT 10.0.26200.0 | `integration/zotero-environment.json` |
| Zotero | **10.0.10**，`C:\Program Files\Zotero\zotero.exe` | 同上；启动前无运行进程 |
| 测试 profile / 数据目录 | `integration/zotero-m0/profile/` + 独立 `data/` | **已初始化**：`user.js` 固定路径；日志确认使用独立 data；新建 `zotero.sqlite`；local API 监听 23119；`/api/users/0/items?limit=1` 返回 0 条 |
| Python / Node | Python 3.14.5 / Node 24.16.0 | `worker/M0_EVIDENCE.md` + 预检 JSON |
| pdflatex / latexmk | pdfTeX 1.40.27 TL2025 / latexmk 4.86a | 同上 |
| paper-bilingual-tex | `Desktop/Research/.dsh/skills/paper-bilingual-tex` | 已读取 SKILL/pipeline/failure-modes |
| 真实文库修改 | **否** | `integration/zotero-m0/default-db-after.json`：默认 DB 大小 42762240B 与 LastWriteTime 均保持 2026-12-09 原值；M0 进程仅获隔离路径 |

## 验收项

| ID | 验证 | 通过条件 | 状态/证据 |
|---|---|---|---|
| M0-C01 | 契约 fixtures | 所有 JSON 可解析并符合 v0.1；前后端消费一致 | **PASS**：主 Agent schema 9/9；前端 116/116、Worker 9/9；`integration/bridge_smoke.ts` 用真实插件 FileBridge + Python Worker 完成跨端提交/ACK/重放 |
| M0-F01 | 插件构建 | 生成 XPI；构建命令可复现 | **PASS（主 Agent 复跑）**：116/116 tests + `npm run build:xpi`；M0 时点 `paperloop-0.0.0.xpi` 69,528B、7 条目；M1 生命周期修复后重建为 69,735B（见 M1 验收）。产物无 `structuredClone/globalThis` |
| M0-F02 | 插件生命周期 | 启用/停用/卸载无重复注册或残留 | **部分通过**：startup、主窗口单次注册、MenuManager、spike 清理均真实通过；手动停用/卸载/多窗口残留未测 |
| M0-F03 | fake 工作台 | 空日报、候选详情、编译失败、pending_write、双 PDF 场景可演示 | **PASS**：真实 tab 与独立窗口均渲染 3 面板、1 候选、1 Job，横向溢出 0；dark theme 未截图 |
| M0-F04 | ReaderAdapter | 两个明确 attachmentId 各开各 PDF，不用 bestAttachment | **PASS**：隔离库真实创建 attachmentId 2/3，两者均打开且 tab item IDs 为 `[2,3]`；4 个负向用例正确失败；adapter 无 bestAttachment 调用 |
| M0-B01 | 文件 Bridge | 原子写、ACK、重复命令、乱序事件、畸形 JSON 测试通过 | **PASS（主 Agent 复跑）**：Worker 12/12；跨端 `integration/results/bridge-smoke.json` 证明插件 FileBridge→Python Worker→ACK/重放同 Job、duplicate:true、snapshot seq=2 |
| M0-B02 | Worker 状态 | 重启恢复；任务/阅读状态分离；队列不进入 Zotero prefs | **PASS**：12 项单测含 SQLite 恢复、独立阅读投影、pending_write、未来版本拒绝；见 `worker/M0_EVIDENCE.md` |
| M0-T01 | skill 环境 | pdflatex/latexmk/Python 可用，依赖缺失会提前停止 | **PASS**：`worker/validation/tex/mem0-xeo8gd1c/preflight.json`；Python 3.14.5、Node 24.16.0、TL2025、latexmk 4.86a、ctex、jsonschema 4.26.0 |
| M0-T02 | 真实论文基线 | 一篇代表 arXiv e-print 下载、src 基线与 patched build 可复现；记录页数 | **PASS（主 Agent 独立复核）**：`worker/validation/tex/mem0-kufxn2rc/result.json`；src/build 均 23 页、退出 0、零 `^!`/缺字；e-print SHA256 `1dae3a…36d3c20`；原 skill 未改 |
| M0-Z01 | local API 授权 | 隔离实例可授权/撤销，Server-ID 回读一致 | **部分通过**：local API 只读稳定返回 Server-ID，并回读 spike 创建的 1 父条目 + 2 PDF；HTTP 写授权/拒绝/撤销尚未执行 |
| M0-Z02 | 隔离写库与双 PDF 上传 | 测试条目、导航、两个附件写入并回读；重放不重复 | **部分通过**：插件进程内真实写入父条目与双 PDF，local API 回读 key/路径/MD5/numChildren=2；LibraryWriter 的 HTTP 授权上传与重放去重尚未执行 |
| M0-A01 | Agent Runtime | 可编程启动并恢复串行 Agent 工作流；若不能，明确 M1 阻塞 | **未验证**：DSH 子智能体可完成 scaffold，但生产 TokenWorks/Worker 的可编程触发、恢复与超时语义未验证，构成 M1 阻塞 |

## Go / No-Go

- **Go 到 M1**：契约/Bridge/插件构建/真实 TeX 基线/隔离写库/Agent 驱动均有通过证据。
- **有条件继续设计**：只有 UI 或纯 headless 项通过，但 local API/Agent/reader 实测未完成。
- **No-Go**：需要修改真实文库才能测试，或必须绕过 paper-bilingual-tex 硬门禁。

结论：**M0 风险验证完成；M1 No-Go。** 契约、前端构建与真实 UI、Worker/文件 Bridge、真实 TeX 基线、隔离双 PDF 打开均已有证据；但 M1 依赖的 LibraryWriter HTTP 写授权/上传重放、可编程 Agent Runtime，以及插件手动停用/卸载/多窗口残留尚未验证。未修改真实文库，未进入自动调度。

证据汇总：
- `integration/results/bridge-smoke.json`
- `integration/zotero-m0/spike-report.json`
- `worker/M0_EVIDENCE.md`
- `plugin/M0_EVIDENCE.md`
- `worker/validation/tex/mem0-kufxn2rc/result.json`
- `integration/zotero-m0/default-db-after.json`
