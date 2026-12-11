# Zotero 内一体化论文工作流 · 产品与技术构思

> 2026-12-10 · v3 · 仅做产品/架构设计，不写实现代码
> 工作名：**PaperLoop for Zotero**（论文闭环工作台）
> 前置调研：[Zotero 每日论文推送插件调研](调研-Zotero每日论文推送插件.md)
>
> **v3 已读取真实 `paper-bilingual-tex`**：`C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex`。实际路线为 **arXiv e-print → Agent 串行逐节翻译 → pdflatex + ctex 重编译 → 双 checker 验收 → 双语 PDF + 交付说明**。双语 PDF 是第一阅读产物；早期 EPUB/Markdown-first 设计作废。Zotero 10 local API 写能力与文件上传按官方文档设计。

---

## 0. 一句话方案

**在 Zotero 里放一个论文工作台：每天生成可解释的候选清单；你选定论文后，后台调用 `paper-bilingual-tex` 下载对应版本的 TeX 源码、翻译并重编译；系统把原始 PDF、双语 PDF、来源映射与阅读导航自动挂到同一条目下，后续阅读和反馈再影响推荐。**

> **插件负责“看、选、管、读”，Worker 负责“下载、翻译、编译、校验”，统一 LibraryWriter 负责“查重、写库、回读”。**

一体化不等于把 LLM 和 LaTeX 引擎塞进 XPI，而是让用户不再切换应用、复制 DOI、搬运 PDF 或解释重复上下文。

---

## 1. 当前流程与目标流程

| 当前环节 | 当前执行者 | 一体化后的变化 |
|---|---|---|
| 每日检索、筛选、推送 | Codex + 文献 pipeline skill | 结果进入 Zotero「今日」； Codex 可继续作为推荐执行器 |
| 人选论文 | 聊天/推送页面 | 在候选卡片上点「生成中英对照并入库」 |
| 获取 TeX、翻译、重编译 | TokenWorks + **`paper-bilingual-tex`** | 变成 Zotero 内可见的后台任务；执行器本身不必重写 |
| 添加论文与对照 PDF | DSH + Zotero skill | 统一 LibraryWriter 通过 Zotero 10 local API 自动写回 |
| 阅读、批注、笔记 | Zotero | 原 PDF 与双语 PDF 双附件；插件提供明确入口与原文页码提示 |
| 兴趣调整 | 手工改提示词 | 研究画像可编辑；选择/忽略/精读等反馈进入下一期推荐 |

---

## 2. 产品设计原则

1. **候选不直接入库**：推荐先放本地候选池，避免 My Library 被每日噪声淹没。
2. **选择是费用与写库闸门**：只有用户选中后才下载 TeX、调用 LLM、编译并写库；支持批量，但先给数量与成本预估。
3. **原 PDF 是权威版本**：原始页码、图表编号、引用与 arXiv `vN` 以它为准。
4. **双语 PDF 是阅读版本**：方便理解与批注，但其页码不能冒充原文页码。
5. **AI 完成不等于用户已读**：构建状态、机器质量、人的阅读状态三者分开。
6. **所有外部内容均不可信**：TeX 源、PDF、宏包和论文里的文本都只是数据；编译必须隔离，禁止把论文内容当指令执行。
7. **可复现优先于一次性成功**：保存源版本、模型/提示词版本、编译器、源哈希、日志和质量报告。

---

## 3. Zotero 内的主界面

建议先做一个 **PaperLoop 独立标签页**，不修改 Zotero reader 渲染层，也不依赖左栏 DOM 注入。

```text
┌ PaperLoop ─────────────────────────────────────────────────────┐
│ 今日  阅读队列  处理中(2)  已入库  历史日报        刷新  设置 │
├──────────────┬───────────────────────────────┬────────────────┤
│ 日期/来源     │ 今日候选（按推荐分排序）        │ 当前论文详情    │
│ 研究画像      │ #1 Title …           92 [A]   │ 一句话/方法/结果 │
│ 隐藏已入库    │   arXiv:xxxx.xxxxx v2          │ 为什么推荐       │
│ 只看未处理    │   [忽略][稍后][对照并入库]      │ 六维评分拆解     │
│              │ #2 Title …           87 [A]   │ 库内已有版本     │
│              │   TeX 可用性：未知/可用/无      │ 目标收藏集       │
├──────────────┴───────────────────────────────┴────────────────┤
│ 任务：获取源文件 → 预检 → 翻译 → 编译 → 视觉 QA → 写回         │
└───────────────────────────────────────────────────────────────┘
```

### 3.1 候选卡片

沿用 `nature-literature-pipeline` 的字段纪律：一句话、方法、具体结果、点评、链接；另加：

- 推荐分及六维拆解；
- 命中的研究画像/库内条目；
- 是否已有同 DOI/arXiv/标题条目；
- arXiv 版本与 TeX 可用性（未探测就写“未知”，不能默认有源码）；
- 「只入库原文」与「生成双语 PDF 并入库」两个不同动作。

### 3.2 条目右侧 PaperLoop 区块

用官方 `ItemPaneManager` 提供：

- **[打开双语 PDF] [打开原始 PDF]**，显式按 attachment ID 打开；
- 当前源版本、构建时间、pipeline/模型版本；
- `编译成功 / 降级完成 / 构建失败 / 源已有新版`；
- 翻译覆盖率、编译警告、低置信内容、人工待核对项；
- 「重新构建」「查看日志」「打开源工程目录」「标记已读」。

**不能依赖双击父条目**：两份 PDF 同属一个父条目时，Zotero 的 best-attachment 机制不保证永远选中你希望的那一份。

---

## 4. 双语 PDF 的条目结构

```text
Preprint / Journal Article（规范元数据父条目）
├─ [ORIGINAL] Paper Title.pdf           权威原文；引用与原始页码基准
├─ [BILINGUAL] Paper Title.zh-en.pdf    第一阅读产物；由 TeX 重编译
├─ Note: 阅读导航                       短笔记，不放整篇译文
│   ├─ 推荐理由与一句话
│   ├─ 原文/双语 PDF 的明确入口
│   ├─ arXiv vN、源哈希、构建与模型版本
│   ├─ 编译与质量摘要
│   ├─ 术语表与人工待核对项
│   └─ 阅读状态与个人笔记链接
└─ source-project.zip（可选）           默认不同步，避免源文件/图片吃文件配额
```

直接沿用 skill 已有的目录与交付约定，由适配器把 `OutRoot` 指到受管任务区：

```text
<OutRoot>/<短名>/
├─ <短名>_中英对照.pdf        最终交付件
├─ 交付说明.md                来源、页数、覆盖度、checker 原文、修正与未译项
├─ src/                      官方 e-print；先基线编译并记录原版页数
├─ build/                    src 副本 + ctex/\zh/\zht/\zhcap 补丁 + 双语 sections
├─ _work/                    行段清单、zh_*.txt、captions.tsv
└─ _tools/                   checker 与 known_fixes.txt（若有源级不可见修复）
```

编排层另外保存 `request.json / manifest.json / logs/`。`manifest.json` 由适配器生成，记录论文身份、arXiv 版本、文件哈希、页数、checker 退出码和最终状态；**不要求改动 skill 的现有目录契约**。

### 4.1 为什么不再默认 EPUB/HTML

- 你的现有质量与排版经验已经在 TeX→PDF 流程里，应优先复用；
- 双语 PDF 可直接使用 Zotero 原生 reader、附件预览、批注与文件同步；
- 不需要为公式、浮动图表和参考文献另写一套 HTML/EPUB 渲染器；
- HTML/EPUB 以后可作为增强导出，但不能取代 TeX 工程和双语 PDF 的主产物地位。

---

## 5. 双 PDF 的可追溯性与批注边界

### 5.1 现有 skill 已提供的硬保证

- 英文原文**逐字节不变**，中文只追加，不改写、删除、调序或 paraphrase；
- 公式、`\cite`、`\ref`、`\label`、表格数值、float、脚注和 URL 原样保留；
- `src/` 先独立基线编译并记录原版页数；论文标题/页数与库内原件不匹配就停止；
- `verify_counts.py` 检查图/表/公式数量、页数差与编译缺字；
- `check_english_intact.py` 去掉中文块后逐行比较英文，必须 N/N 一致；
- 不可见的源级修复必须登记 `known_fixes.txt`，不得借“修复”改英文 prose。

**这些已经构成 v1 的可追溯主干，不需要先发明另一套段级锚点才能上线。**

### 5.2 两个仍必须正面处理的硬事实

1. 加中文和 ctex 补丁都可能改变分页；**页数变化本身不是失败**，但双语 PDF 页码不能冒充原文页码。
2. Zotero 批注属于具体 attachment；双语 PDF 上的高亮不会自动出现在原 PDF，加入笔记时携带的也是双语附件定位。

v1 因此只做：双 PDF 明确入口、交付说明记录原/双语页数、所有引用回到原 PDF 核对。**不承诺双 PDF 批注自动同步。**

### 5.3 段级对照是后续增强，不阻塞 v1

如果实际阅读证明“经常需要跳原文同段”，再按可靠性逐层增加：

1. 在双语 PDF 印刷 `paraId / 原文页 / section` 边注；
2. 用 SyncTeX 与英文不变性生成 `source_map.json` 双坐标；
3. 在批注旁显示“原文 p.X”并提供跳原文按钮；
4. PDF 内 `zotero://` 链接只有在 Zotero 10 reader 实测放行后才启用。

这些增强必须作为 `paper-bilingual-tex` 的可选补丁验证，不能为了段级锚点破坏英文一致性和现有模板。

---

## 6. `paper-bilingual-tex` 的真实接入方式

已定位并读取：`C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex`。它是**确定性脚本 + Agent 翻译判断 + 编译验收**的串行流程，不是一个无需 Agent 的单命令黑盒。

### 6.1 执行器分工

| 部分 | 谁执行 | 说明 |
|---|---|---|
| `scaffold.ps1 -Name <短名> -Arxiv <id> [-Main …] -OutRoot …` | 编排层可调用 | 建目录、下载 e-print、基线编译、复制 build、补丁与 clean build；已有缓存可复用 |
| `apply_zh2.py` / `para_zh.py` 的 `list/dump/apply` | 脚本 + Agent | 产出可译单元；Agent 生成一行一段的 `zh_*.txt`；数量不等必须中止 |
| `add_captions.py` / `cap_zh.py` | 脚本 + Agent | Agent 准备 captions TSV；插入数必须等于应插入总数 |
| `latexmk -pdf -interaction=nonstopmode` | Worker | 使用 **pdflatex + ctex**，串行编译，每 2–3 节重编一次 |
| `verify_counts.py` + `check_english_intact.py` | Worker | 两个硬门禁；保留原始输出与退出码 |
| LLM/Agent 逐节翻译 | **TokenWorks 类 Agent Runtime** | 需要文件读写、shell、术语一致性与失败判断；不是简单 PDF 文本替换 |

**该 skill 明确要求串行工作、不要为翻译派发子代理。** Worker 可以排队处理多篇论文，但单篇流程应保持一个可恢复的串行执行上下文。

### 6.2 适配器输入

- `Name`：论文短名；`Arxiv`：含明确版本的 ID；可选 `Main`；
- `OutRoot`：必须显式覆盖当前脚本里的个人默认路径；
- 库内原始 PDF/标题/页数，供 skill 的论文确认步骤使用；
- 输出语言、既有 `terminology-zh-en.md`、单篇预算与超时；
- Agent Runtime 的会话/任务 ID，供中断恢复；密钥只引用 Worker 侧凭据名。

### 6.3 适配器输出

- `<短名>_中英对照.pdf`、`交付说明.md` 及文件哈希；
- src/build 原版与补丁后页数、最终双语页数；
- `\zh`、`\zht`、`\zhcap` 数量与图/表/公式计数；
- 两个 checker 的原始输出和退出码；caption inserted/total；
- 所有 `-` 跳过项、未译范围、`known_fixes.txt` 与版式修正；
- `ready / failed / needs_input`；只有全部硬门禁通过才是 `ready`。

### 6.4 状态机与现有流程一一对应

```text
selected
  → confirming_paper       标题与库内原件/页数匹配
  → scaffolding            下载 e-print、基线编译、build 副本与 preamble 补丁
  → translating_sections   dump → Agent 翻译 zh_*.txt → apply；每 2–3 节编译
  → translating_captions   captions.tsv → 插入并核对 inserted == total
  → verifying              零 ^! / 零 Missing character / 数量一致 / 英文 N/N
  → pending_write          等 Zotero 可用与 local API 授权
  → writing                LibraryWriter 串行写库并回读
  → ready
```

旁支直接复用 skill 的故障分类：缺 `latexmk`、基线编译失败、ctex+cleveref、硬编码负间距、模板导致页数变化、aux 残留、硬换行误判、caption 多行漏插、prompt/verbatim 跳过等。失败时显示**首个真实编译错误与当前阶段**，不笼统写“AI 失败”。

### 6.5 安全与附加 QA

- 原始 `src/` 永不作为翻译工作区；只修改它的 `build/` 副本；
- 默认禁用 shell escape，不执行 e-print 中夹带的任意脚本；
- 限制编译时间、资源、输出大小与目录访问；
- 术语沿用 `references/terminology-zh-en.md`，新术语进入当篇交付说明；
- 页面渲染抽检可以作为 PaperLoop 的附加 QA，但不能替代 skill 已有的两个 checker。

---

## 7. 推荐架构：插件薄壳 + 现有 Worker + 官方写回通道

```text
┌────────────────────────── Zotero 10 ──────────────────────────┐
│ PaperLoop 插件                                                │
│  今日/队列/任务 UI · Item pane · 阅读入口 · 用户选择与反馈    │
│  本地候选与任务视图 · 启动时触发 pending work                 │
└───────────────────────┬───────────────────────────────────────┘
                        │ 选择/配置/状态查询
                        ▼
┌──────────────── Worker / Agent Runtime ───────────────────────┐
│ Codex 推荐器（可保留）                                        │
│ paper-bilingual-tex / TokenWorks Adapter（翻译与编译）         │
│ Job Manager：队列、租约、断点、缓存、重试、成本                │
│ LibraryWriter：唯一逻辑写库模块，查重 → 写入 → 回读            │
└───────────────────────┬───────────────────────────────────────┘
                        │ Zotero 10 local API（主）
                        ▼
        条目 + 子笔记 + 原 PDF + 双语 PDF + 可选全文索引
```

### 7.1 为什么现在可以把 LibraryWriter 放在 Worker

Zotero 10 官方 local API 已支持条目、子笔记、集合、全文和**文件上传**的写请求，并提供：

- 首次人工授权与可撤销 key；
- `Zotero-Server-ID` 实例确认，写请求必须携带；
- 本地对象版本与 CAS 并发控制；
- 三阶段文件上传。

因此不再必须为了“插件导入附件”自造一个 HTTP 写端点。**写库仍只有一个逻辑 owner：LibraryWriter**；传输使用官方 API，实际修改由 Zotero 进程完成。

### 7.2 通道选择

| 通道 | 定位 | 约束 |
|---|---|---|
| **Zotero 10 local API** | 默认写回与回读校验 | Zotero 必须运行；首次授权；Server-ID、写 key、CAS；不跨实例复用缓存 |
| **文件结果包** | 离线、授权不可用、历史回填的兜底 | manifest 最后原子写入；插件下次启动后重放；校验路径和哈希 |
| `Zotero.Server.Endpoints` | 仅在确需插件进程内能力时使用 | 默认不开写；若开，loopback + token + Host/Origin/UA 校验 + POST + 幂等 |
| 独立 loopback/MCP server | 只有需要 MCP 工具面时考虑 | 优先复用现有 `zotero-mcp`，不重复造服务 |

**任何路线都不直写 `zotero.sqlite`。** Zotero 10 已启用 WAL 和独立全文索引，外部直写既危险又绕过同步/通知机制。

### 7.3 为什么不是纯插件

纯插件内调用 LLM 已被 `zotero-AI-Butler` 证明可行，但你的核心还包括 TeX 源处理、LLM 长文翻译、LaTeX 编译、字体/宏包、视觉 QA。这些天然属于 Worker，不应为了“单 XPI”牺牲现有 `paper-bilingual-tex` 的能力。

---

## 8. 任务与阅读状态

### 8.1 机器状态

- 状态、阶段产物、错误、重试次数、执行者、租约写入 Worker 的 SQLite/JSONL ledger；
- **不把大型任务队列序列化进 Zotero prefs**；
- 同一论文同一源版本同一 pipeline 使用持久幂等键；重试不得重复建父条目或附件；
- Zotero 不在线时任务进入 `pending_write`，编译可继续，写回等下次启动；
- 写超时先回读查 DOI/附件哈希，再决定是否重发；`Zotero-Write-Token` 不能替代跨重启的本地幂等记录；
- 409 库锁退避，412 版本冲突先重读；Server-ID 变化则废弃旧实例缓存；
- 全局认证/限流错误暂停队列，单篇编译错误只降级该篇。

### 8.2 人的阅读状态

```text
unread → opened → reading → finished / archived
```

AI 已翻译、编译成功、已入库都不代表已读。只有用户打开、标记或明确反馈才推进人的状态。

---

## 9. 推荐与反馈闭环

研究画像由三层组成：

1. 显式研究问题、关键词、排除词、跟踪作者与来源；
2. 用户选定收藏集/标签及近期入库条目；
3. 行为反馈：选择双语精读是强正信号，忽略是弱负信号，完成阅读和主动评分更强。

每日生成固定 `issue = 日期 + 画像版本 + 候选快照`，保留当时评分和理由。画像变化可见、可编辑，不因一次误点自动改写研究方向；保留探索位，防止兴趣不断收窄。

继续复用六维评分：主题 35 / 方法 20 / 来源 15 / 研究网络 10 / 应用 10 / 存档 10；主题门槛和总分程序复算。

---

## 10. 数据归属与同步

| 数据 | 所有者 | 默认同步策略 |
|---|---|---|
| 父条目、原 PDF、双语 PDF、阅读导航、各自批注 | Zotero | 条目/笔记随数据同步；文件按账号配额与用户设置 |
| TeX 源工程、编译中间文件、SyncteX、完整日志、QA 图片 | Worker 任务目录 | **默认本机**；源工程 ZIP 按需附加 |
| 候选、评分、日报、任务、缓存、费用 | Worker/插件本地状态 | 默认不同步，可导出 |
| 研究画像与输出偏好 | Worker 配置 | 可导出/迁移，修改可见 |
| 人的阅读状态 | PaperLoop | v1 本机，跨设备另做身份映射 |

双 PDF 会增加存储与全文搜索重复命中；设置中应提供「只同步原 PDF / 两个都同步 / 双语用链接文件」等选择，并明确链接文件的移动端限制。

---

## 11. 版本策略

- **v1 只声明 Zotero `10.0.*`**，不承诺 7–9；
- Zotero 10 的 Reading Mode 已提供原文重排与批注连续体验，插件不再造一个原文重排器；
- 不改造 reader 文本层，不依赖 undocumented 的异构分屏；
- 所有 reader 打开、页码跳转和事件挂载集中进 `ReaderAdapter`；
- Zotero 11 已出现 beta/dev 变化，未来升级先改 adapter 与兼容层，不让 reader 调用散布全项目。

---

## 12. 分阶段实施蓝图

### 阶段 0：用一篇真实论文做五个验证

1. 用一篇真实 arXiv 论文跑通现有 `paper-bilingual-tex` 基线，采集实际耗时、产物大小和失败模式；
2. 原 PDF + 双语 PDF 同条目挂载，显式打开正确附件；
3. 把现有 `交付说明.md` 转成 Zotero 阅读导航，确认原/双语页数、checker 结果与未译项清楚可见；
4. local API 一次授权、条目+笔记+双 PDF 写回、重复执行不重复；
5. 编译中途/写回中途退出后，能从断点恢复且不重复扣费。

### 阶段 1：手动触发的完整闭环

- arXiv 单源，手动「生成今日候选」；
- 规则评分与候选卡片；
- 选择后调用 `PaperBilingualTexAdapter`；
- 自动写回原 PDF + 双语 PDF + 阅读导航；
- 今日、处理中、已入库三个视图；
- 编译失败时保留原文与可重试任务，不假装双语成功。

**验收**：从候选到打开双语 PDF，全程不离开 Zotero、不复制路径/DOI、不手工导入。

### 阶段 2：自动化与可靠性

- 启动补偿、每日定时、pending_write 自动 flush；
- 队列、取消、租约、断点、成本预算；
- 多来源与 DOI/arXiv/标题去重；
- 新版本检测、旧构建 stale 标记；
- 历史日报、阅读队列与反馈画像。

### 阶段 3：阅读体验增强

- 双语批注旁的原文页码与「跳原文」；
- 双语选段加入笔记，强制保存 paraId/origPage/bilingualPage；
- 经实测后再决定是否启用 PDF 内 `zotero://` 回跳；
- 可选 HTML/EPUB 导出、手机日报与跨设备状态。

---

## 13. 反模式

| 不要做 | 替代 |
|---|---|
| 把所有候选自动翻译并入库 | 候选暂存，用户选择触发 |
| 默认双击父条目打开“正确 PDF” | 两个显式入口按 attachment ID 打开 |
| 假设双语页码等于原文页码 | 印刷锚点 + 双坐标 source map |
| 把双语批注复制成原 PDF 批注 | v1 不搬运；沉淀到带来源字段的笔记 |
| 把 TeX 翻译改成整文本正则替换 | 结构感知、受保护块与占位符校验 |
| 在原 TeX 目录上边改边编译 | 隔离副本、版本与哈希固定 |
| 为 TeX 源开启 shell escape | 默认禁用，限制资源与文件访问 |
| 让 Codex/TokenWorks/DSH 各自随意写库 | 统一 LibraryWriter + local API + 回读 |
| 把大队列放 Zotero prefs | Worker ledger/SQLite |
| 编译返回 0 就宣称完整成功 | 零编译错误/缺字、图表公式计数、英文 N/N、caption 数断言全过才 ready |

---

## 14. 推荐默认决策

1. Zotero 10 only；reader 访问通过 adapter。
2. 主视图是 PaperLoop 标签页，条目页提供双 PDF 明确入口。
3. `paper-bilingual-tex` 是指定翻译/编译执行器；插件只通过 adapter 依赖它。
4. 原 PDF 是权威版本，双语 PDF 是第一阅读产物。
5. TeX 源工程默认本机保存，双语 PDF 是否同步由用户选择。
6. local API 是默认写回通道，文件结果包是离线兜底；不自建写端点。
7. 只翻译用户选中的论文；批量操作先显示成本与风险。
8. v1 不追求双 PDF 批注自动同步，先保证每条沉淀都有可核验的原文定位。
9. 第一里程碑不是“每日定时”，而是**一篇真实论文从推荐到双语 PDF 阅读完整闭环且可重试**。

---

## 15. 依据与待核实项

### 官方/源码依据

- [Zotero 10 for Developers](https://www.zotero.org/support/dev/zotero_10_for_developers)：local API 写请求、Server-ID、CAS、WAL/FTS5、ItemTree 与 HTTP 硬化。
- [Zotero Local API](https://www.zotero.org/support/dev/web_api/v3/local_api) / [Write Requests](https://www.zotero.org/support/dev/web_api/v3/write_requests)：授权、条目/笔记与文件上传。
- [Zotero 10 官方介绍](https://www.zotero.org/blog/zotero-10/)：Reading Mode 与批注/阅读位置连续。
- [Zotero 7 官方介绍](https://www.zotero.org/blog/zotero-7/)：reader 与插件扩展点。
- [PDF Reader and Note Editor](https://www.zotero.org/support/pdf_reader)：批注、笔记与原 PDF 定位。
- Zotero 源码中 reader/fileHandlers/attachment 行为由子智能体只读核查；正式实现前仍需在本机版本做最小实测。

### 可复用 skill

- **`paper-bilingual-tex`**：已读取项目级实际文件 `C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex\SKILL.md` 及其 `references/pipeline.md`、`references/failure-modes.md`、`references/terminology-zh-en.md`；方案采用其真实目录、pdflatex+ctex、串行 Agent 翻译、双 checker 和交付说明契约。
- `nature-literature-pipeline`：六维评分、推送字段、去重与证据等级。
- `nature-reader` / `nature-shared`：仅复用来源锚点、术语一致性、公式与缺失内容纪律；**不是本方案的 TeX 执行器**。
- `zotero`：现有本地库操作经验；其“local API 只读”文档对 Zotero 10 已过时，应以官方 10 文档为准。
- `research-workflow`：AI 产物不等于用户已读、共享状态归属与暂停语义。

### 仍需实测，不得提前承诺

- PDF 内 `zotero://` 链接在 Zotero 10 reader 中的点击行为；
- 复杂 TeX 工程的编译成功率、中文字体/宏包策略与降级版式；
- 原 PDF 页码到 TeX 源块在不同论文上的自动映射准确率；
- 双 PDF 在移动端的阅读、批注与链接行为；
- Zotero 11 reader 变化对 adapter 的具体影响。
