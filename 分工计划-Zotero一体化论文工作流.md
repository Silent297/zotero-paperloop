# PaperLoop for Zotero · 三 Agent 详细分工计划

> 版本：v0.1（规划稿）｜日期：2026-12-10｜台账：T0247
> 当前阶段：**只制定计划，不写实现代码，不启动真实论文库变更**
> 主 Agent：总体协调 / 产品与架构 / 共享契约 / 集成验收
> 前端：MiniMax M4｜后端 M0 历史交付：ChatGPT 6.2 Sol（High）｜**2026-12-11 起所有后续子智能体一律使用 MiniMax M4**

相关文档：
- [一体化产品与技术构思](设计构思-Zotero一体化论文工作流.md)
- [前期调研](调研-Zotero每日论文推送插件.md)
- `paper-bilingual-tex`：`C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex\SKILL.md`

---

## 0. 分工总原则

这不是“三个人同时写一个插件”，而是三个明确角色：

| 角色 | 核心责任 | 对什么结果负责 |
|---|---|---|
| **主 Agent** | 需求边界、架构、共享契约、依赖排期、冲突裁决、隔离环境联调、最终验收 | 两端能拼起来，整条闭环真实可验收 |
| **MiniMax M4 / 前端** | Zotero 10 插件 UI、交互、前端状态呈现、fake backend、前端测试 | 用户能在 Zotero 内看懂、选择、追踪和打开正确产物 |
| **MiniMax M4 / 后续后端协作** | Worker、推荐、Agent 执行器、TeX 构建编排、任务恢复、local API 写库、后端测试；承接 M0 历史交付后的修复与复核 | 同一论文可靠地产出合格双语 PDF，并且只写一次、失败可续 |

**共享契约由主 Agent 独占发布；前端不改 Worker internals，后端不直接改 UI。**

执行时再加四条纪律：

1. **契约先行**：先冻结对象、状态、命令和错误，再并行实现；
2. **垂直切片**：每个里程碑都跑一条端到端流程，不采用“前端全部画完、后端最后再接”；
3. **实现与验收分离**：主 Agent 不写两端业务实现，负责独立联调；缺陷由原实现 Agent 修复；
4. **真实证据优先**：TeX 编译、local API、附件打开和恢复必须实机验证，fake/mock 只用于并行开发与故障覆盖。

---

## 1. 首版范围与明确非目标

### 1.1 首版基线

- Windows；
- Zotero `10.0.*`；
- arXiv e-print 来源；
- 每日候选在 Zotero 内呈现；
- 用户显式选择后才启动构建与写库；
- 双语执行器是 `paper-bilingual-tex`，保持其串行 Agent 工作流；
- 原 PDF 为权威版本，双语 PDF 为第一阅读产物；
- Zotero 10 local API 为默认写回通道，文件结果包为离线兜底；
- 测试先使用**隔离 Zotero profile / 测试库**，不直接操作用户真实文库。

### 1.2 首版不做

- 不改造 Zotero reader 文本层，不做自研 PDF 渲染器；
- 不承诺 Zotero 7–9、macOS/Linux 或 Zotero 11 兼容；
- 不自动翻译全部推荐，不在 Zotero 关闭时伪装插件仍在工作；
- 不做双 PDF 批注双向复制；
- 不默认把 TeX 源工程同步到 Zotero 文件存储；
- 不自建无认证的 Zotero HTTP 写端点；
- 不直写 `zotero.sqlite`，不把任务队列放 Zotero prefs；
- 不在单篇 `paper-bilingual-tex` 任务内再派子代理并行翻译。

### 1.3 v1 完成定义

一篇用户选定的 arXiv 论文，从「今日候选」开始，经后台构建和验收，最终在 Zotero 中得到：

1. 一个去重后的规范父条目；
2. 一个原始 PDF 附件；
3. 一个通过 `paper-bilingual-tex` 硬门禁的双语 PDF 附件；
4. 一份由原 `交付说明.md` 生成的阅读导航；
5. 两个不会混用的阅读入口；
6. 可重试、可恢复、重复执行不重复入库的任务记录。

---

## 2. 系统边界与数据流

```text
Codex / 推荐适配器
        │ 生成 DailyIssue + Candidate
        ▼
Worker / Job Manager ────────────────┐
        │ job snapshot / event        │ command / selection / feedback
        ▼                            │
PaperLoop 插件（前端）                │
  今日 / 队列 / 详情 / 设置 / 阅读入口 │
        │ 用户确认“对照并入库”         │
        ▼                            │
TokenWorks / Agent Runtime           │
  paper-bilingual-tex 串行构建        │
        │ PDF + 交付说明 + 校验记录    │
        ▼                            │
LibraryWriter ───────────────────────┘
        │ Zotero 10 local API
        ▼
父条目 + 原 PDF + 双语 PDF + 阅读导航
```

### 2.1 前端/后端传输原则

- UI 不直接读取 Worker 的数据库；只消费版本化快照与事件；
- 首选抽象 `WorkerBridge`，把“文件投递”和未来的进程 IPC 隐藏在同一个接口后；
- M0/M1 优先验证**文件型 Bridge**，因为现有 Codex/TokenWorks 的可编程调用方式尚需实测；
- 文件消息采用唯一 request ID、schema version、原子落盘和明确 ACK；
- 文件通道实行**单写者目录**：前端只写 `commands/outbox`，后端只写 `snapshots/events/ack`；不让两端同时追加同一个 JSON/JSONL；
- 前端不直接修改 Job ledger，后端也不回写前端 UI 状态文件；
- 如果后续证实 TokenWorks 或本地 Worker 有稳定 IPC，再增加 transport adapter，**不改变 UI 和业务契约**；
- Zotero local API 主要供 LibraryWriter 写库/回读，不把它当作前端与 Worker 的通用消息队列；
- **文件结果包只是持久化/离线传输格式，不引入第二个 Importer**；恢复后仍由 LibraryWriter 重放与回读，前端启动只发幂等 `kick/flush` 请求，不直接写库。

---

## 3. 目录与文件所有权（实现启动后的约定）

```text
zotero-daily-paper/
├─ docs/                    主 Agent：架构、决策、里程碑与验收报告
├─ contracts/               主 Agent 独占：schema、状态机、错误码、CHANGELOG
├─ plugin/                  MiniMax M4：Zotero 插件与前端测试
│  ├─ src/
│  ├─ test/
│  └─ README.md
├─ worker/                  M0 历史交付 ChatGPT 6.2 Sol（High）；后续由 MiniMax M4 协作
│  ├─ paperloop_worker/
│  ├─ tests/
│  └─ README.md
├─ fixtures/                共用样本；主 Agent 验收索引与语义
│  ├─ issues/
│  ├─ jobs/
│  ├─ artifacts/
│  └─ errors/
├─ integration/             主 Agent：端到端场景、隔离环境说明、验收记录
└─ _progress.md             当前断点；各角色只追加/更新自己负责的步骤
```

### 3.1 文件变更规则

1. 前端只写 `plugin/`，后端只写 `worker/`；
2. `contracts/` 只能由主 Agent 修改；任何一方提交变更请求，不直接改字段；
3. 新增共享 fixture 必须附“输入、预期输出、覆盖场景”，由主 Agent 验收后登记；
4. 跨域集成代码只放 `integration/`，由主 Agent 维护；
5. 不把个人绝对路径、API key、cookie 或真实用户数据写进共享目录；
6. 当前尚未建立代码实现仓，不在规划阶段引入复杂 Git 流程；实现启动后再决定分支策略。

---

## 4. 主 Agent 工作包

| ID | 工作包 | 交付物 | 依赖 | 验收标准 | 量级 |
|---|---|---|---|---|---|
| CO-01 | 冻结首版范围 | 范围/非目标、基线矩阵 | 用户确认 | Windows + Zotero 10 + arXiv + 双 PDF 边界无歧义 | S |
| CO-02 | 发布共享契约 v0.1 | Candidate/DailyIssue/Job/Artifact 等 schema 与示例 | 两端接口清单 | 两端各自成功消费同一批 fixture，无字段私自解释 | L |
| CO-03 | 建立状态与错误语义 | 状态图、允许迁移、错误码、用户动作 | 后端故障清单、前端展示需求 | 每个失败态都有下一步，不出现笼统“AI 失败” | M |
| CO-04 | 组织技术 spike | spike 清单、证据模板、go/no-go 结论 | 双方风险项 | TokenWorks 驱动、local API 写回、双附件打开都有实测证据 | L |
| CO-05 | 准备隔离联调环境 | 测试 profile、测试库、授权与清理说明 | 用户一次授权 | 不触碰真实文库；可重复建立相同测试环境 | M |
| CO-06 | 组织 M1 端到端联调 | 集成场景、问题单、验收报告 | 前后端 M1 交付 | 一篇真实论文完整闭环通过 | L |
| CO-07 | 契约与变更控制 | 决策日志、兼容策略、版本发布 | 双方变更请求 | 所有破坏性变更先迁移示例与测试，再发布 | M |
| CO-08 | 里程碑验收与发布门禁 | M0/M1/M2 验收记录 | 双方测试证据 | 无证据不标 done；未达标不进入下一阶段 | M |

> 量级只表示复杂度：S=单模块，M=跨模块，L=含外部系统或较大不确定性；**不是工期承诺**。

---

## 5. 共享契约基线（主 Agent 冻结前的讨论稿）

### 5.1 通用信封

所有跨进程消息至少包含：

- `contractVersion`：契约版本；
- `requestId / eventId / correlationId`：请求、事件与链路标识；
- `producer`：产生者及版本；
- `occurredAt`：带时区偏移的 ISO 8601 时间；本地日报另存 `localDate + timeZone`；
- `profileId / serverId`：研究画像与 Zotero 实例隔离；
- `payload`：业务对象；
- **跨端 JSON 字段统一 camelCase**，Worker 内部 Python 命名可独立映射；
- 文件写入必须先临时文件、校验完成后原子改名，读取方不得看到半包；
- 契约不兼容时前端显示“需要升级/契约不匹配”，不自行猜测字段语义。

### 5.2 核心对象

| 对象 | 必备语义 | 主要负责人 |
|---|---|---|
| `Candidate` | 跨期稳定 candidateId、规范身份（DOI/arXiv+版本）、标题作者摘要、来源、评分/权重快照与理由、证据等级、库内匹配、TeX 状态、用户处置、后端动作白名单 | 后端产生，前端展示 |
| `DailyIssue` | 本地日期、时区、画像版本、覆盖时间范围、生成状态、来源降级、候选快照与 snapshotHash | 后端产生，前端形成日报 |
| `Job` | 任务/幂等 ID、当前阶段、进度、尝试次数、断点、稳定错误码、产物、pendingWriteReason、写库状态 | 后端独占状态，前端只发命令 |
| `Artifact` | 类型、路径引用、哈希、大小、原/双语页数、**attachmentId + attachmentKey**、质量与 checker 证据 | 后端登记，前端按 ID 打开 |
| `LibraryItemRef` | Server-ID、library/item/parent key、原 PDF/双语 PDF/导航 note key、对象版本 | LibraryWriter 回读后产生 |
| `Feedback` | ignore/later/select/open/finish/rating 等明确动作、对象、时间、可选值 | 前端采集，后端按规则使用 |
| `ErrorInfo` | 稳定错误码、当前阶段、用户可读摘要、诊断引用、是否可重试、建议动作 | 后端分类，前端不猜错误 |

### 5.3 命令与事件

**前端可以发**：生成/刷新日报、选择/稍后/忽略、取消、从指定阶段重试、重新构建、提交反馈。

**前端本地执行**：打开原 PDF、打开双语 PDF、打开笔记、导航到 Zotero 条目；这些不是 Worker 命令。

**后端可以发**：日报更新、任务阶段更新、产物就绪、需要授权、写回等待、写回完成、任务失败、检测到新源版本。

### 5.4 状态基线

```text
selected → confirming_paper → scaffolding → translating_sections
        → translating_captions → verifying → pending_write
        → writing → ready
```

允许旁支：`no_tex_source`、`needs_compiler`、`needs_input`、`blocked_needs_auth`、`pending_write`、`write_conflict`、`failed`、`cancelled`。

- `ready` 只表示机器产物完整且写回成功；
- 人的阅读状态另存 `unread/opened/reading/finished/archived`；**Worker 是共享真源，插件仅缓存/离线 outbox**；v1 不写 Zotero 标签或字段来标记已读；
- 事件必须带单调 `seq`，支持 `since` 对账；事件只是提示，`job.get/item.link` 回读才是最终状态；
- 任何状态迁移必须带时间和阶段证据；
- 不允许前端自行把 `writing` 改成 `ready`。

### 5.5 契约变更流程

1. 提出方写：字段/语义、原因、向后兼容影响、示例和测试；
2. 另一方只评审“能否消费/提供”，不直接改共享文件；
3. 主 Agent 决定接受、拒绝或另开实验字段；
4. 主 Agent 更新 schema、fixtures 与契约变更记录；
5. 两端各自回归后，才允许进入联调。

---

## 6. 前端工作包（MiniMax M4）

### 6.1 前端工作分解

| ID | 工作包与交付物 | 依赖 | 验收标准 | 量级 |
|---|---|---|---|---|
| FE-00/01 | 插件骨架、XPI 构建、bootstrap 生命周期与注册注销表 | CO-01 | Zotero 10.0.10 可启用/停用/卸载；多窗口不重复注册；菜单/区块/标签页/FTL 无残留 | M |
| FE-02/03 | `WorkerBridge`：file/fake 同契约；事件轮询、seq/since 对账、错误归一 | CO-02/03 | 超时、断网、畸形 JSON、重复/乱序事件均有确定表现；重复提交不产生重复 Job | M |
| FE-04/07 | 不可变 store、selectors、乐观更新回滚、最近快照与反馈 outbox | FE-02 | 无 Worker 可用 mock；重启后先展示最后已知状态再对账；本地缓存不是状态真源 | M |
| FE-05/06 | 契约运行时校验、脱敏日志、correlationId 诊断导出 | CO-02 | 契约不符时不崩溃、不猜测渲染；诊断不含 key、PDF 正文或 TeX 源 | S |
| FE-10/15 | Zotero 风格令牌、最小组件集、标签页外壳、通知、键盘/焦点 | S-01/S-02 | 明暗主题、900px 窄窗、长标题可用；反复开关不重复；纯键盘走完主流程 | L |
| FE-20/25 | 今日日报、候选卡、评分拆解、筛选排序、忽略/稍后/撤销、候选↔条目跳转 | DailyIssue/Candidate | 空日报、部分源失败、重复候选、TeX 未知均不误导；已入库候选跳已有条目 | L |
| FE-30/34 | 详情与选择确认：只入库原文/生成双语、重复处理、预检 needs_input | select 命令 | 两路径后果明确；页数/标题不匹配必须阻塞；双击或重试不重复建 Job | L |
| FE-40/46 | 任务队列、阶段时间线、日志与产物、取消/重试/重建、pending_write、费用 | Job/Artifact/ErrorInfo | 显示首个真实错误与阶段；pending 原因可区分；降级不写成成功；日志按纯文本处理 | L |
| FE-50/53 | ItemPane 区块、质量摘要、阅读导航与待核对项 | LibraryItemRef | 无记录/多选/条目已删均有确定行为；不塞入整篇译文 | M |
| FE-51 | 唯一 `ReaderAdapter`，按 attachmentId 显式打开原/双语 PDF | S-04、Artifact | 永远不依赖 best-attachment；附件被删显示失效与重新写回 | M |
| FE-52/54 | 构建质量、stale 状态、人的阅读状态 | Job/Feedback | 页数不同不算失败；打开只上报 opened；构建成功不自动已读；状态变更可撤销 | M |
| FE-55 | M2 自定义列：机器状态/阅读状态/构建时间 | S-06 | 只用于已入库条目；同步 render、无异步 IO；万条滚动可用 | M |
| FE-60/64 | 设置：连接、画像、构建预算、PDF 同步、隐私与诊断 | settings/profile 契约 | 密钥不回显；画像下一期生效；链接文件风险可见；重置二次确认 | M |
| FE-70/74 | 历史日报、已入库齐备度、阅读队列、显式反馈与画像变更说明 | issue/item/feedback | 历史保持当时快照；机器队列与阅读队列视觉区分；反馈不自动改画像 | M |
| FE-80/84 | zh-CN/en-US FTL、统一文案、可访问性与极端内容 | FE-10/15 | 无硬编码文案；缺 key 回退；对比度/焦点/aria-live/减少动效通过 | M |
| FE-90/95 | 前端 fixtures、FakeBackend、单元/组件/真实 Zotero 冒烟、规模与发布检查 | CO-02/05 | fake 场景一键复现；真实响应与 fixture 双向校验；无证据不标完成 | L |

所有前端文件归属 `plugin/`；前端本地类型/校验器放 `plugin/src/contracts/`，**canonical schema 仍由主 Agent 在根 `contracts/` 发布**。

### 6.2 前端 M0 必做技术 spike

1. **S-01 标签页**：独立 PaperLoop tab 的可行创建/复用方式与卸载清理；
2. **S-03 ItemPane**：Zotero 10.0.10 的注册签名、多选与 tabType 行为；
3. **S-04 Reader**：按 attachmentId 打开指定 PDF、复用标签、位置参数与缺失附件行为；
4. **S-08 Bridge**：文件 Bridge 的 atomic/ACK/对账；若未来用 HTTP，再验证特权层 `Zotero.HTTP.request`，不在 tab 内裸 fetch；
5. 次要：设计令牌、ItemTree 自定义列、插件本地缓存、虚拟滚动与 FTL 行为。

### 6.3 Fake backend 场景基线

至少一键演示：空日报、生成超时、部分源失败、编译失败、降级完成、needs_input、五种 pending_write、DOI/arXiv/标题重复、双 PDF 及附件被删、长标题/LaTeX/emoji/多作者、Worker 不可达、契约不符、事件乱序/重复/丢失、stale、取消重试、预算超限、机器完成但未读、多选条目、双击重复提交、暗色/中英/窄窗。

### 6.4 前端不承担

不写 Zotero 条目/附件/笔记/集合；不下载或编译 TeX；不翻译、不打分、不去重；不保存任何 Worker/LLM/local API 写密钥；不实现调度/租约/断点策略；不解析自由文本错误；不承诺双 PDF 批注同步、跨设备阅读状态或段级回跳；不成为机器任务或阅读状态的最终真源。

---

## 7. 后端工作包（M0 历史交付 ChatGPT 6.2 Sol；后续协作 MiniMax M4）

> 协作记录：早期规划由 Kimi K3.1-Pro 返回 BE01～BE10 的部分清单，主 Agent 合并并补齐 local API、LibraryWriter、上传与故障恢复；随后 M0 后端由 ChatGPT 6.2 Sol（High）实现并交付。**2026-12-11 用户进一步指定：此后所有子智能体一律采用 MiniMax M4**，因此后续修复、复核与新工作包均不再派其他模型；既有交付署名保持真实，不追溯改写。

### 7.1 后端工作分解

| ID | 工作包与交付物 | 依赖 | 验收标准 | 量级 |
|---|---|---|---|---|
| BE-00 | Windows Worker 底座与环境预检：Python/Node、pdflatex、latexmk、tar、skill 路径与 OutRoot | CO-01 | 缺 latexmk 等依赖时在任何下载/扣费前停止；路径不含个人硬编码；预检报告可导出 | M |
| BE-01 | Worker 本地 ledger 与迁移：issue/candidate/job/artifact/feedback/settings | CO-02 | 重启不丢状态；原子写与迁移可测；大队列不进 Zotero prefs；任务与阅读状态分表 | L |
| BE-02 | 文件 Bridge：commands/outbox、snapshots/events/ack、schema 校验与原子发布 | CO-02、FE-02 | 单写者目录；半包不可见；重复/乱序消息可对账；契约不符明确拒绝 | L |
| BE-03 | Agent Runtime adapter：TokenWorks/Codex 程序触发、心跳、串行会话与恢复 | CO-04 | 无需用户复制 prompt 即可启动/续跑一篇；若只能手工切换应用，明确判定不满足 M1 | L |
| BE-04 | arXiv Source adapter 与每日 issue：固定源版本、空日/周末、手动刷新 | BE-01/02 | 同一期可重放；候选快照含日期/时区/画像版本；源失败不阻塞已有候选 | M |
| BE-05 | 六维评分、主题门槛、动作白名单与稳定 candidateId | BE-04 | 权重随 issue 快照；总分程序复算；跨期同一论文身份稳定；证据等级不夸大 | M |
| BE-06 | 库内查重与 TeX 预检：DOI/arXiv/规范化标题、标题/页数确认、e-print 可用性 | local API 读、BE-04 | 重复依据可解释；TeX 默认 unknown；不匹配时 needs_input，不继续构建 | M |
| BE-07 | `PaperBilingualTexAdapter`：scaffold、section loop、apply/para、captions、交付说明 | BE-00/03 | 使用真实目录契约；OutRoot 显式；单篇串行且不派子代理；大文件不整篇重写 | L |
| BE-08 | 编译与质量门禁：pdflatex+ctex、周期编译、日志与双 checker | BE-07 | 零 `^!`/缺字、数量一致、英文 N/N、caption 数一致才 ready；页数变化不自动失败 | L |
| BE-09 | JobManager：状态机、单篇租约、取消、按阶段重试、全局暂停/恢复 | BE-01/03 | **M1 全局同时只构建一篇**，其余排队；同论文同版本最多一个活跃构建；认证/限流暂停全局，单篇错误不烧队列 | L |
| BE-10 | 断点、缓存与费用：阶段 checkpoint、源/块哈希、模型/提示词版本、预算 | BE-07/09 | 中断不重复已成功阶段；重复执行不重复扣费；缺失费用为 null 而非 0 | L |
| BE-11 | Zotero local API client：授权、key、Server-ID、实例缓存、健康检查 | CO-05 | 首次授权可引导；拒绝进入 blocked_needs_auth；Server-ID 变化废弃旧缓存；无自由文本分支 | L |
| BE-12 | LibraryWriter：父条目/导航/集合、CAS、回读、统一 pending_write flush | BE-06/11 | 唯一逻辑写者；409 退避、412 重读；文件结果包重放仍经此模块；写后回读一致 | L |
| BE-13 | 双 PDF 文件上传与产物登记 | BE-08/12 | 原/双语附件角色清楚；上传中断可重试；MD5 命中可复用；回传 attachmentId+key | L |
| BE-14 | 安全与密钥：Worker 侧密钥存储、路径白名单、TeX 隔离、日志脱敏 | BE-00/11 | 不写 key 到消息/prefs/日志；默认禁 shell escape；任务包不能越界或执行任意脚本 | M |
| BE-15 | 可观测性与 headless 故障注入：结构化事件、日志游标、fixtures、测试 CLI | BE-02/09 | 前端所需状态均可无 UI 重现；每个稳定 errorCode 至少一个 fixture | L |
| BE-16 | 配置与发布：Windows 安装/依赖说明、隐私与权限、备份/清理策略 | M1 验收 | 新环境可按文档恢复；不含个人路径与真实文库；限制和未覆盖模板明示 | M |

所有后端文件归属 `worker/`。`paper-bilingual-tex` 本体先作为外部执行器读取；**若必须修改原 skill，先向主 Agent 提交变更请求，不在 Worker 里暗贴一份失去同步的副本**。

### 7.2 后端必须提供的契约保证

1. 统一 `contractVersion` 信封与稳定 errorCode；前端不解析自由文本；
2. 所有选择/取消/重试/flush/反馈命令带 idempotencyKey 与 correlationId；
3. Candidate 跨期稳定，评分权重、模型与证据等级随快照保存；
4. Job 明确 stage/state/progress/needsInput/pendingWriteReason；
5. Artifact 同时给 attachmentId 与 attachmentKey，区分原/双语页数；
6. LibraryItemRef 区分数字 itemId 和 8 位 itemKey，并带 serverId/local version；
7. 事件有单调 seq，可按 since 对账；回读优于事件；
8. 动作由后端 actions 白名单下发；费用/耗时未知用 null；
9. `needs_input` 是显式阻塞状态，resume 幂等；ready 必须有质量证据；
10. 反馈只入 Worker ledger；是否影响画像由明确规则/确认决定，不静默自动改写。

### 7.3 后端故障注入矩阵

- 环境：缺 latexmk/pdflatex/Python、路径无权限、磁盘不足；
- 来源：无 e-print、下载超时、版本变化、标题/页数不匹配；
- 翻译：段数不等、译文含非法换行、prompt/verbatim 跳过、长附录、Agent 会话中断；
- 编译：基线失败、ctex+cleveref、aux 残留、缺字、caption 漏插、英文 N/N 失败、图表公式计数不一致；
- 写库：Zotero 关闭、授权拒绝/撤销、401/403/428、409 库锁、412 版本冲突、Server-ID 改变；
- 文件：上传中断、uploadKey 过期、MD5 已存在、附件被删除、双语 PDF 缺失；
- 幂等：命令双击、事件重复/乱序、结果包重放、Zotero 重启、Worker 重启；
- 全局：认证/限流暂停队列，单篇失败不影响其它任务。

### 7.4 后端不承担

不实现 Zotero UI/样式/快捷键；不依赖前端推断任务状态；不直接修改 `zotero.sqlite`；不在单篇翻译中派子代理；不绕过 skill 的双门禁；不把凭据写入共享 fixture；不把文件 Bridge 变成第二个写库者；不未经批准修改 `paper-bilingual-tex` 本体。

---

## 8. 里程碑与依赖顺序

采用**门禁驱动**，不先承诺日历日期。

### M0：契约与风险验证

| 线 | 必须完成 | 出口标准 |
|---|---|---|
| 主 Agent | CO-01～CO-05；确定共享 fixture | 契约 v0.1、隔离测试环境、决策日志可用 |
| 前端 | 插件底座、静态工作台、fake backend 场景 | 无真实 Worker 也能完整演示选择/进度/失败/双 PDF 入口 |
| 后端 | 真实 skill 基线、Agent 驱动验证、local API 沙箱验证 | 一篇代表论文可复现构建；条目/笔记/双 PDF 可在测试库写入并回读 |

**M0 禁止进入条件**：尚未确认 Agent Runtime 如何被程序触发、local API 未授权、真实 skill 基线无法重建。

### M1：手动触发的完整闭环

- 单一 arXiv 来源，手动生成今日；
- 用户选择后启动真实 Worker；
- 串行完成 TeX 翻译、编译、checker；
- LibraryWriter 自动写回；
- 前端显示真实进度与失败阶段；
- 支持「只入库原文」和「生成双语 PDF 并入库」；
- 不启用复杂定时和自动画像学习。

**M1 总验收**：从候选到双语阅读无需复制 DOI/路径、无需手工导入；同一任务重放不重复建条目。

### M2：自动化与故障恢复

- 启动补偿、每日定时、`pending_write` flush；
- 任务取消、断点、租约、重试和费用上限；
- 多来源与跨源去重；
- 历史日报、阅读队列、显式反馈画像；
- 新 arXiv 版本检测与 stale 标记。

### M3：阅读增强与发布候选

- 根据真实使用频率决定是否做段级原文回跳；
- 双语选段加入笔记时保留 origPage/bilingualPage/paraId；
- 评估 HTML/EPUB 导出，但不替换 TeX→PDF 主路线；
- 打包、安装说明、权限说明、Zotero 11 适配评估。

---

## 9. 并行与交接规则

### 9.1 可以并行的工作

- 前端用 fake backend 做全部 UI 场景，后端用 headless fixtures 做真实流水线；
- 前端做双 PDF 打开 spike，后端做 local API 上传 spike；
- 前端做设置页和错误呈现，后端做错误码和诊断记录；
- 主 Agent 在两端并行期间维护契约、fixture 索引和集成场景。

### 9.2 必须串行的门禁

1. 共享契约未冻结前，不开始真实前后端联调；
2. local API 未在隔离库验证前，不接触真实文库；
3. 真实论文的 checker 未通过前，前端不得展示 `ready`；
4. 两端各自测试未通过前，主 Agent 不做“集成成功”结论；
5. M1 未通过前，不开始每日自动调度和复杂阅读增强。

### 9.3 每次交接的最小内容

- 工作包 ID 与契约版本；
- 变更文件与负责人；
- 可复现运行方式（实现阶段）；
- 测试证据与未覆盖项；
- 新增错误/状态/字段；
- 给下一角色的一个明确动作。

---

## 10. 测试与验收分工

| 层 | 负责 | 必须覆盖 |
|---|---|---|
| 前端组件/交互 | MiniMax M4 | 空日报、长标题、无网络、无 TeX、编译中、部分失败、pending_write、授权拒绝、双 PDF、重复候选、取消/重试 |
| Worker/适配器 | MiniMax M4（后续协作；M0 历史交付为 GPT 6.2 Sol High） | 基线编译失败、段数不等、caption 漏插、缺字、英文改变、缺 latexmk、Zotero 关闭、409/412、Server-ID 变化、上传中断、重复写回 |
| 契约/fixture | 主 Agent 验收，双方提供 | schema 校验、允许状态迁移、错误码稳定、跨端语义一致 |
| 端到端 | 主 Agent | 一篇真实论文从候选到双 PDF；隔离库回读；重启恢复；重试幂等 |
| 用户验收 | 用户决策，主 Agent 提供证据 | 是否愿意实际每天使用；阅读入口是否清晰；质量与成本是否可接受 |

### 10.1 禁止的验收口径

- 只有截图、没有写库回读，不算写回成功；
- 只有编译退出码、没有两个 checker，不算双语交付成功；
- AI 生成完毕不等于用户已读；
- fake backend 成功不等于真实 Worker 联调成功；
- 一次成功不代表支持所有 TeX 模板；交付报告必须列出已测论文与未覆盖类型。

### 10.2 主 Agent 端到端验收场景

| ID | 场景 | 通过证据 |
|---|---|---|
| INT-01 | 空日报/无新论文 | UI 明示空态与覆盖时间，无伪候选、无错误 |
| INT-02 | 一篇代表论文正常闭环 | 任务阶段证据、两个 checker、local API 回读、双 PDF 与导航均存在 |
| INT-03 | 无 e-print 或标题/页数不匹配 | 停在 preflight/needs_input；未创建双语成功记录 |
| INT-04 | 基线编译失败 | 显示首个真实错误；不进入翻译；原文入库选择仍可用 |
| INT-05 | 注入译文段数不等/caption 漏插 | 脚本断言中止；UI 显示可定位阶段，不绕过 |
| INT-06 | 英文改变/缺字/图表公式计数不一致 | checker 非零；Artifact 不得为 ready |
| INT-07 | 编译完成时 Zotero 不在线 | 产物保留，Job=pending_write；恢复后由 LibraryWriter 幂等 flush |
| INT-08 | 授权拒绝/撤销 | blocked_needs_auth；不循环弹窗；有明确人工动作 |
| INT-09 | 同一命令双击、超时重发、结果包重放 | 只有一个逻辑 Job、一个父条目和每种角色的一个附件 |
| INT-10 | 双 PDF 阅读入口 | 两个按钮分别命中预期 attachmentId；不依赖双击父条目 |
| INT-11 | 用户删除一个附件/条目 | 对账显示 missing/deleted；提供重新写回，不静默打开另一个 PDF |
| INT-12 | 翻译或编译中途重启 | 从有效断点恢复或明确人工接管；不重复扣费、不重复写库 |
| INT-13 | arXiv 发布新版本 | 旧产物标 stale 并显示版本；不静默覆盖 |
| INT-14 | 机器完成但用户未读 | Job=ready 与阅读 unread 同时成立；打开只上报 opened |
| INT-15 | 409/412/Server-ID 变化 | 按类型退避、重读或重建实例缓存；不盲目重复写入 |

---

## 11. 关键风险与主 Agent 裁决点

| 风险/待定项 | 责任线 | 默认处理 | 升级给主 Agent 的条件 |
|---|---|---|---|
| TokenWorks 是否可编程触发与恢复 | 后端 spike，前端配合 | 先文件 Bridge；验证真实调用链 | 只能手工切换应用才能完成时，M1 不称“一体化完成” |
| `paper-bilingual-tex` 的 Windows 路径与依赖 | 后端 | 显式 OutRoot；环境预检；冻结 Windows 基线 | 需要修改原 skill 才能稳定接入时 |
| local API 首次授权与权限撤销 | 后端提供状态，前端引导 | 隔离库一次授权；凭据可撤销 | 要默认长期 Always Allow 或扩大权限时 |
| 双 PDF 默认打开与附件预览漂移 | 前端 | 两个显式 attachment-ID 入口 | 需要 monkey-patch reader/bestAttachment 时暂停 |
| 原文页码与双语页码不一致 | 后端给数据，前端呈现 | v1 明示两个页码体系，不自动对齐 | 需要引入段级锚点才能满足真实阅读时 |
| 存储与全文索引重复 | 后端计量，前端设置项 | TeX 工程默认本机；PDF 同步可选 | 需要默认同步大源工程时 |
| Zotero 11 reader 变化 | 前端 ReaderAdapter | v1 只声明 10.0.* | 任何 reader 调用想绕过 adapter 时 |
| 推荐画像过窄或误反馈 | 后端规则，前端可见可改 | 显式反馈优先、保留探索位 | 要自动重写研究主线时必须用户确认 |

---

## 12. 实现启动前的用户确认项

1. **首版基线**：接受 Windows + Zotero 10 + arXiv e-print；
2. **测试边界**：先使用隔离 Zotero 测试库，首批真实写库需另行确认；
3. **执行方式**：允许后端实测 TokenWorks/Agent Runtime 的可编程触发，不能只假设有 API；
4. **存储策略**：TeX 工程默认本机保存，原 PDF/双语 PDF 的同步策略由用户选择；
5. **里程碑门禁**：先 M0 技术验证，再决定是否进入 M1 实现，不在本计划里直接开工。

### 主 Agent 收到确认后的第一批动作

1. 发布共享契约 v0.1 与 fixture 清单；
2. 所有后续子智能体任务统一派给 MiniMax M4；M0 后端既有交付不追溯改写；
3. 建立隔离测试环境与验收模板；
4. 收集 spike 证据，裁决是否进入 M1；
5. 全程只追加台账与断点，不把计划写成“已完成实现”。

---

## 附录 A：契约变更请求模板

```text
CR 编号 / 提出方 / 日期：
契约版本：
对象与字段/状态/错误码：
要解决的问题：
向后兼容影响：
fixture 变更：
前端影响与验收：
后端影响与验收：
回退方式：
主 Agent 裁决：接受 / 拒绝 / 实验字段；理由与生效版本：
```

## 附录 B：技术 Spike 证据模板

```text
Spike ID / 负责人：
要验证的问题：
环境：Windows 版本 / Zotero 10.0.x / 隔离 profile / Worker 版本：
输入与固定版本：
实际步骤：
观察结果与日志位置：
结论：可行 / 有条件可行 / 不可行：
限制与未覆盖：
对工作量、契约或架构的影响：
主 Agent go / no-go：
```

## 附录 C：里程碑验收记录模板

```text
里程碑 / 契约版本 / 验收时间：
前端交付与自测：
后端交付与自测：
端到端 INT 场景通过情况：
实际论文与 TeX 模板覆盖：
已知失败与未覆盖项：
真实文库是否被修改：必须为“否”，除非另有明确授权
用户反馈：
主 Agent 结论：通过 / 带条件通过 / 不通过：
下一阶段允许启动的工作包：
```
