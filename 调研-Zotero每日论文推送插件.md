# Zotero「每日论文推送」插件 · 调研报告

> 调研时间：2026-12-10 · 性质：**只调研与方案比选，未写任何插件代码、未安装、未改配置**
> 证据口径：GitHub API 实时值 + Zotero 官方开发者文档 + 中文社媒一手内容（知乎/抖音/B站）
> 目标产品：在 Zotero **内部**实现「每天自动把与你研究相关的新论文推到我面前」

---

## 一、结论速览

1. **这个需求目前是真空**。Zotero **外面**有 6198★ 的成熟方案（`zotero-arxiv-daily`，GitHub Actions + 邮件），Zotero **里面**只有 3 个 1–9★ 的雏形（RSSrch / feed-riffle / breeze）。**没有一个成熟插件把「每日推送」做进 Zotero UI**——这是空白，也是风险（说明没有已被验证的交互范式）。

2. **最值得抄的近邻是 RSSrch（9★, Zotero 10, TypeScript）**。它做对了一件关键事：**不自建订阅系统，直接骑在 Zotero 原生 RSS Feeds 上**（"Zotero manages the subscriptions and stores the articles"），插件只加「文件夹 + 过滤规则 + Score 列 + 独立工作区」。这条路把工程量砍掉一半。

3. **Zotero 原生能力比预想的强**：`manifest.json + bootstrap.js` 插件框架（Zotero 7 起，当前稳定版 **10.0.10**）提供 4 个官方 UI 扩展点——`PreferencePanes` / `ItemTreeManager`（自定义列）/ `ItemPaneManager`（区块 + 信息行）/ `MenuManager`；且 **Feeds（RSS/OPML）是内置功能**，自带未读态、刷新间隔、去重保存。

4. **最大的硬约束不是技术，是「Zotero 关着的时候插件不跑」**。codex 侧 `nature-literature-pipeline` 的坑列表里就有一条 `Cron locality: machine must be running`，换成插件后同样成立，而且更严重（用户会关 Zotero）。必须先在三种补偿里选一条：**启动补偿（推荐）/ 进程内定时 / 外部调度**。

5. **中文社媒的口径高度一致，且指出了现有方案的真实痛点**。`zotero-arxiv-daily` 被点名批评三点：只认 Zotero 阅读器与文库、兴趣领域不能临时改、LLM 筛选不可控（知乎 17 赞 / 7 评）。这三点应当直接变成我们的需求差异点。

6. **一句话建议**：**原生 Feeds 做订阅底座 + 自建「今日」标签页做视图 + 规则分（可解释）打底 + LLM 只做 top-5 摘要与重排 + 启动补偿触发**。不要一上来做嵌入模型和左栏 DOM 注入。

---

## 二、现状盘点：两类方案，壁垒位置完全不同

### 2.1 外挂类（算在 Zotero 之外，推送到 Zotero 之外）

| 项目 | ★ | 技术形态 | 呈现 | 关键点 |
|---|---:|---|---|---|
| [TideDra/zotero-arxiv-daily](https://github.com/TideDra/zotero-arxiv-daily) | **6198** | Python + GitHub Actions，零安装 fork 即用 | **邮件** | 读 Zotero 文库 → 向量化摘要 → 与每日新论文算相似度加权平均（新入库权重更高）→ LLM 出 TLDR；源支持 arXiv/bioRxiv/medRxiv/chemRxiv；有 `include_path` glob 过滤、去重、本地 embedding 或 API 两档 |
| 知乎分叉 [Customize-Arxiv-Daily](https://zhuanlan.zhihu.com/p/25194262740) | 17 赞 / 7 评（2025-02） | 爬 arXiv 网页 + LLM 打分 + SMTP + crontab | 邮件 | **明确列出上游三大不便**：① 只支持 Zotero 阅读器/文库，无开放查询接口；② 兴趣领域只能来自已导入文献，不能临时自定义；③ LLM 筛选机制不可控 |
| [ziwen 的推荐系统](https://zhuanlan.zhihu.com/p/2043392507745236180) | 6 赞 · 自称 500+★ | fork 即用 → 抓 → 筛 → 排 → 中文摘要 → 生成网页 | **网页** | 中文摘要 + 会议论文（ICML/NeurIPS）集成 + 论文图表提取；成本 ~¥0.05/词条/天；作者原话"最初版本只是在飞书上每天推论文" |

**共同点**：算力放在云端/本机脚本，呈现一律在 Zotero **之外**（邮件/网页/飞书）。所以它们解决的是「看到新论文」，**没解决「S 进入文献库」**——中间永远有一道手动复制 DOI 的墙。

### 2.2 插件类（算在 Zotero 之内）

| 插件 | ★ | 建立时间 | 做法 | 呈现 |
|---|---:|---|---|---|
| [SolveSaint/RSSrch-for-Zotero](https://github.com/SolveSaint/RSSrch-for-Zotero) | 9 | 2026-08 | Zotero 10 插件；**复用原生 Feeds 订阅**，加文件夹/包含排除规则/概念加权打分/文章类型权重/去重/文库比对 | Feeds **独立标签页或独立窗口**、自定义 **Score 列**、侧栏计数、Reader 里看摘要与 Score Breakdown、弹窗提醒（35 个占位符）、Discord 推送、27 条后端命令 |
| [ievlevpn/zotero-feed-riffle](https://github.com/ievlevpn/zotero-feed-riffle) | 2 | 2026-08 | 清 RSS 积压 | **卡片流**：一次一张，左滑丢弃、右滑归档 |
| [zeyu42/breeze](https://github.com/zeyu42/breeze) | 1 | 2026-03 | LLM 从文库总结研究兴趣 → 按相关度过滤 RSS | 过滤结果 |

**判断**：插件侧的空白不是没人想做，而是**归档-评分-过滤**这条线已被 RSSrch 占住，**「推送」这个动词（主动、每天、少量、带摘要、带理由）还没人做**。

### 2.3 相邻重仓（说明生态口味）

| 插件 | ★ | 与本项目关系 |
|---|---:|---|
| windingwind/zotero-pdf-translate | 12435 | 插件生态天花板；说明 Zotero 内做重 UI 是被接受的 |
| windingwind/zotero-better-notes | 8523 | 自建 workspace 窗口的成熟先例 |
| MuiseDestiny/zotero-style | 5373 | **自定义列 + 图表视图**的先例（我们要的 Score 列同源） |
| steven-jianhao-li/zotero-AI-Butler | 1928 | **中文用户接受「插件内置 LLM + 自填 key」**的直接证据（自动精读→子笔记） |
| cookjohn/zotero-mcp | 1309 | 插件对外暴露能力（MCP）的先例 |
| syt2/zotero-addons | 1879 | 分发渠道：插件市场内装 |

---

## 三、codex 侧 skill 能给什么（算法层直接可搬）

本机 `skills/nature-literature-pipeline`（nature-skills 家族，上游仓库 55k★）把「每日推送」拆成五段流水线，**这一段是可以逐条落到插件代码里的**：

```
Cron 08:30
 ├ ① SEARCH   30 候选 ← arXiv / OpenAlex / Crossref / Semantic Scholar（自动降级）
 ├ ② COARSE   30 → 5    六维加权：主题 35 + 方法 20 + 期刊 15 + 网络 10 + 应用 10 + 存档 10
 ├ ③ FINE READ top5，标注证据等级：Full-text / Abstract only / Metadata only
 ├ ④ DELIVER  🏅排名 | 标题 | 期刊 | ⭐分 | 💡一句话；🔬方法 | 📊结果 | 🧭点评
 └ ⑤ ARCHIVE  DOI/arXiv 去重 → 分类 → 写笔记 → 更新索引
```

**可直接照搬的 4 条**：六维权重表（变成可配置的打分器）、三重去重（DOI/arXiv/OpenAlex）、源降级策略、推送文案模板（④ 的字段结构就是我们的卡片布局）。
**必须重写的 3 条**：`cron` → 进程内定时/启动补偿；`subagent 精读` → LLM API 单次调用；`写入 raw/ 目录` → 写入 Zotero 条目/子笔记/自定义表。
**它自己列出的 5 个坑**里有 3 个会原样发生在我们身上：keyword drift（关键词要能按月改）、score inflation（LLM 打分通胀，要做分数上限与复算）、duplicate creep（经典论文反复出现）。

其他可复用 skill：`zotero`（本地 API 23119 + connector 导入——决定了「外部程序怎么把结果送进 Zotero」）、`paper-library`（库体检/去重口径）、`paper-briefing`（批量速览的文案结构）、`research-workflow`（阅读队列，可与「今日推送」衔接）。

---

## 四、技术底座（官方扩展点，均有文档依据）

当前 Zotero 稳定版 **10.0.10**（GitHub tags 实测）。Zotero 7 起插件框架稳定：`manifest.json`（`applications.zotero.strict_min/max_version`）+ `bootstrap.js`（`startup/shutdown/install/uninstall` + `onMainWindowLoad/onMainWindowUnload`），**可热启停、无需重启**。

| 能力 | 官方 API | 成熟度 | 用在哪 |
|---|---|---|---|
| 设置页 | `Zotero.PreferencePanes.register` | 官方 | 关键词、源、模型、时间 |
| 列表自定义列 | `Zotero.ItemTreeManager.registerColumn` | 官方 | **Score / 来源 / 为什么推荐** |
| 条目详情区块 | `Zotero.ItemPaneManager.registerSection` / `registerInfoRow` | 官方 | 单篇的 TLDR、打分拆解、一键入库 |
| 菜单项 | `Zotero.MenuManager`（`pluginAPI/menuManager.js`） | 官方 | Tools → 每日推送 / 立即刷新 |
| RSS 订阅 | **内置 Feeds**（RSS/OPML、未读态、刷新间隔、保留策略、Save to My Library） | 官方功能 | 订阅底座，**别自己造** |
| 弹窗提醒 | `Zotero.ProgressWindow` | 事实标准 | 「今日 8 篇新推荐」 |
| 自建窗口/标签页 | 插件自有 XHTML + `<browser>`，`rootURI` 载入 | 事实标准（better-notes / RSSrch） | 日报工作区 |
| 左栏树自定义行 | DOM 注入 | **非官方，有版本风险** | 「📥 今日」入口 |
| 本地 HTTP 端点 | `Zotero.Server.Endpoints` | 事实标准 | 给外部 agent/脚本一个投递口 |
| 自有数据表 | `Zotero.DB.queryAsync` + 自建表 | 事实标准 | 历史推送记录、去重索引 |

**脚手架**：[windingwind/zotero-plugin-template](https://github.com/windingwind/zotero-plugin-template)（860★，TS + esbuild + 热重载，2026-12 仍活跃）、[zotero-plugin-toolkit](https://github.com/windingwind/zotero-plugin-toolkit)（v6+）、[zotero-plugin-scaffold](https://github.com/zotero-plugin-dev/zotero-plugin-scaffold)（32★，打包与发布）。
**分发**：GitHub Releases 出 `.xpi` → 用户拖入「工具 → 插件」；中文用户主入口是 Zotero 中文社区插件广场（zoterocn.org，按 **Zotero 大版本** 列适配）+ 插件市场 `zotero-addons`。

---

## 五、呈现形式对比（本项目最需要先定的一件事）

| # | 形态 | 用户看到什么 | 实现成本 | 版本风险 | 谁在用 | 评价 |
|---|---|---|---|---|---|---|
| A | **原生 Feeds + 自定义 Score 列** | 左侧 Feeds 树、未读加粗、按 Score 排序 | 低 | 低 | RSSrch | **最稳**，Zotero 帮你管订阅/未读/去重 |
| B | **独立收藏集**「📥 今日 2026-12-10」 | 和普通文件夹一样的条目列表 | 极低 | 极低 | 很多轻插件 | 最省事，但没有"推荐"语义，像堆垃圾 |
| C | **保存搜索**（Saved Search） | 左栏一个会自动更新的视图 | 极低 | 低 | 原生功能 | 「近 7 天入库 + 标签=daily」零代码视图 |
| D | **自建标签页/窗口工作区** | 日报卡片流 + 右侧摘要/Methods/为什么推荐 | 高 | 中 | RSSrch（Feeds 独立 tab）、better-notes | **最像产品**，也是工作量最大的一档 |
| E | **Item pane 区块** | 选中任意条目，右下出现「本篇为什么推荐 / TLDR / 入库」 | 低 | 低 | 官方 API 支持 | 做「单篇解释」性价比最高 |
| F | **子笔记当日报** | 每天一条 note，Zotero 同步 → 手机也能看 | 低 | 低 | zotero-AI-Butler 思路 | **唯一能天然跨设备**的形态 |
| G | **弹窗提醒** | 启动时「今日 8 篇，查看」 | 极低 | 低 | RSSrch Actions | 解决"用户不知道有新内容" |
| H | **卡片式扫读** | 一次一篇，左滑弃右滑存 | 中 | 中 | feed-riffle | 有创意、留存好，但不适合"批量略读" |
| I | **外部推送**（邮件/网页/飞书） | 邮件 HTML / GitHub Pages | 中（要服务端或 Actions） | 低 | zotero-arxiv-daily / ziwen | 手机端体验最好，但**出圈**，回到手动入库 |

**推荐组合（不是单选）**：`A（底座） + D（主视图，第二阶段） + E（单篇解释） + F（可同步日报） + G（启动提醒）`，I 作为**可选导出**先不做。

---

## 六、管线设计（可落地的分层）

**源**：arXiv（分类 + 交叉列表开关）/ bioRxiv / medRxiv / chemRxiv（走 Crossref）/ OpenAlex / PubMed / 特定期刊 RSS。
**兴趣画像**（三档可叠加，让用户能"临时改方向"——直接回应知乎吐槽第 ② 条）：
1. 显式：关键词 / 作者 / 分类 / 排除词
2. 隐式：所选集合与标签的条目（近期入库加权）
3. LLM 画像：从文库摘要生成 200 字研究兴趣陈述（breeze 思路），可人工编辑

**打分**（三层，逐层加钱）：
1. **规则分**（RSSrch 式概念加权 + 文章类型权重，零成本、可解释、可审计）→ 粗排
2. **语义分**（TF-IDF/BM25 over 摘要 + 画像；不引入 embedding 模型）→ 中排
3. **LLM 重排 + TLDR**（只对 top 10 做，输出一句中文摘要 + 推荐理由 + 方法/结论）→ 精排

**去重**：DOI → arXiv ID → PMID → 规范化标题（RSSrch 已验证这套顺序有效）。
**证据分级**：Full-text / Abstract only / Metadata only（照抄 skill ③，避免把没读到全文的结论写进摘要）。
**降级**：任一源失败不阻塞整条管线，记 warning 继续。

---

## 七、约束与风险（越早对齐越省事）

| 风险 | 具体后果 | 对策 |
|---|---|---|
| **Zotero 关闭 = 插件不跑** | 用户三天没开 Zotero，推送就断了 | ①启动补偿（推荐：开 Zotero 即补齐"自上次以来"）②进程内定时器 ③本机计划任务/GitHub Actions 走 connector(23119) 投递 |
| **插件内没有 Python** | 拿不到 sentence-transformers / pymupdf | 纯 JS BM25 起步；真要做嵌入就 ONNX/wasm 打包（体积 +20~80MB）或调 API |
| **DOM 注入的左栏行** | Zotero 大版本升级就坏 | 优先官方 API；左栏入口做成"锦上添花"，坏了不影响主流程 |
| **LLM 费用与幻觉** | 摘要编造、分数通胀 | 只用摘要级输入、要求引用原句、分数上限与复算（skill 的 score validation） |
| **密钥存储** | `Zotero.Prefs` 非加密 | 在设置页明说；支持"用户自填 key"（zotero-AI-Butler 已教育过市场） |
| **抓取礼仪** | 出版社 RSS 高频拉取会被拦 | 尊重 feed 的 ttl、单源每小时 ≤1 次、遵守 robots |
| **版本适配** | Zotero 7→10 官方 API 稳定但 `strict_max_version` 要维护 | 首发 `7.0.*`–`10.0.*`，用 scaffold 的 CI 出多版本包 |

---

## 八、三条可行路线（供选型，不含代码）

| | A. 轻量版 | B. 标准版（推荐） | C. 双引擎版 |
|---|---|---|---|
| 谁算 | 插件内规则分 | 插件内规则分 + top10 LLM 摘要 | **agent（codex）算，插件只展示** |
| 订阅 | 原生 Feeds + OPML | 原生 Feeds + 内置源抓取 | 插件暴露本地端点 / connector 投递 |
| 视图 | 收藏集 + Score 列 + 启动提醒 | **今日独立标签页** + 卡片 + Item pane 区块 + 子笔记 | 同 B，但内容由外部写入 |
| 触发 | 启动补偿 | 启动补偿 + 每日定时 | 外部 cron/agent 推送 |
| 工程量 | 小（1–2 周量级） | 中（1–1.5 月量级） | 中（两端各一半） |
| 主要风险 | 太朴素，无"推送感" | LLM 质量与费用 | 依赖外部进程活着，跨设备难 |
| 适合 | 先验证"有没有人用" | **做成能发布的产品** | 你自己就是唯一用户、且已在用 agent |

**我的建议**：先做 A 把闭环跑通（尤其验证"启动补偿 + Score 列"是否够用），再按 B 补「今日标签页」。C 只在与 agent 深度绑定时才划算。

---

## 九、需要你拍板的 6 个问题

1. **源**：只 arXiv，还是要覆盖 bioRxiv/PubMed/期刊 RSS？（决定抓取器数量与合规面）
2. **呈现主体**：A 原生 Feeds+Score 列 / D 自建今日标签页 / F 子笔记（可同步手机）——选一个做 v0.1 主视图。
3. **LLM**：要不要 AI 摘要？谁付钱、key 放哪、模型档位（国内可直连 vs 需代理）。
4. **触发**：接受"开 Zotero 才补推"，还是必须"关了也每天跑"（后者要外部调度）。
5. **范围**：只服务你自己（可以硬编码偏好），还是要能给别人装（要设置页、i18n、版本适配）。
6. **分发**：GitHub Release 自用，还是上 Zotero 中文社区插件广场 + 插件市场。

---

## 十、证据清单

**官方**
- [Zotero 7 for Developers](https://www.zotero.org/support/dev/zotero_7_for_developers) — bootstrap.js / PreferencePanes / ItemTreeManager / ItemPaneManager 官方写法
- [Zotero 插件开发目录 `xpcom/pluginAPI/`](https://github.com/zotero/zotero/tree/main/chrome/content/zotero/xpcom/pluginAPI) — 实际只有 4 个官方管理器：itemPane / itemTree / menu / base
- [Feeds（RSS/OPML）文档](https://www.zotero.org/support/feeds) — 未读态、刷新间隔、保留策略、Save to My Library
- Zotero 版本标签实测：`10.0.10` 为当前最新（GitHub tags，2026-12-10）

**GitHub**（星数为 2026-12-10 实时值）
- [TideDra/zotero-arxiv-daily](https://github.com/TideDra/zotero-arxiv-daily) 6198★ · AGPLv3 · Python
- [SolveSaint/RSSrch-for-Zotero](https://github.com/SolveSaint/RSSrch-for-Zotero) 9★ · TS · Zotero 10 · [文档站](https://solvesaint.github.io/RSSrch-for-Zotero/)
- [ievlevpn/zotero-feed-riffle](https://github.com/ievlevpn/zotero-feed-riffle) 2★ · 卡片滑读
- [zeyu42/breeze](https://github.com/zeyu42/breeze) 1★ · LLM 兴趣画像过滤 RSS
- [windingwind/zotero-plugin-template](https://github.com/windingwind/zotero-plugin-template) 860★ · [toolkit](https://github.com/windingwind/zotero-plugin-toolkit) · [scaffold](https://github.com/zotero-plugin-dev/zotero-plugin-scaffold) 32★
- [steven-jianhao-li/zotero-AI-Butler](https://github.com/steven-jianhao-li/zotero-AI-Butler) 1928★ · 中文用户接受"插件内 LLM"

**中文社媒**（口径差异：知乎=长文论证，抖音=短平快安利，B站=实操演示）
- 知乎 [根据你的Zotero，每日自动推送相关的arxiv新论文](https://zhuanlan.zhihu.com/p/12945193720) · 泷汐 · 2024-12-16 · 60 赞
- 知乎 [让DeepSeek给你推送每天arXiv｜Customize-Arxiv-Daily](https://zhuanlan.zhihu.com/p/25194262740) · 2025-02-20 · 17 赞 7 评 —— **上游三大痛点出处**
- 知乎 [自所读研，自用六个月的论文推荐系统](https://zhuanlan.zhihu.com/p/2043392507745236180) · 2026-05-28 · 6 赞 —— 中文摘要+网页形态+成本 ¥0.05/条
- 知乎 [为什么是Zotero](https://zhuanlan.zhihu.com/p/2018466618921985024) · MRLE · 2026-03-20 · 22 赞 —— 真实用户旅程（为毕设选题每天要推送）
- 抖音 `7577820584051035444` 「【Zotero】订阅研究领域最新文献，自动推送至Zotero」· 199 赞 / 212 收藏 / 13 评（收藏>点赞，教程型内容特征）
- 抖音 `7648623801185406208` 「这个工具每天自动给你推送最相关的论文」· 303 赞 / 387 收藏
- 抖音 `7208572834455538999` 「Zotero｜如何及时跟踪研究领域的文献更新？#RSS #Pubmed」· 118 赞
- B站 [不懂编程开发的我用AI编程开发了自己的第一个Zotero插件项目-Zotero One](https://www.bilibili.com/video/BV1uA3vztEno) · 1739 播放 —— "小白用 AI 也能做出 Zotero 插件"的可行性证据

**本机 skill**
- [nature-literature-pipeline](../skills/nature-literature-pipeline/SKILL.md) — 五段流水线 + 六维权重 + 5 个坑
- `zotero` / `paper-library` / `paper-briefing` / `research-workflow` — 库操作、去重口径、速览文案、阅读队列

---

## 十一、未覆盖的缺口（不粉饰）

1. **B站搜索两次均被风控**（`request was banned` / HTTP 412），按规则不做换词硬刷，因此**没有 B 站"论文推送"类视频的字幕/弹幕样本**；只拿到一条泛"插件开发"搜索结果。
2. **小红书未取到样本**：搜索需要登录，当前是 `login gate + captcha`，需人工在那个浏览器窗口扫码+过验证后才能继续。
3. `zotero-plugin-template` 的 `package.json` 抓取超时，其 **Zotero 10 官方支持程度未逐字核实**（旁证：RSSrch 已是 Zotero 10 插件；zoterocn 有 Zotero 10 适配列表）。
4. 未逐字读 RSSrch 源码，其"左栏注入/独立标签页"具体实现方式仍是**文档级证据**，动手前应实测一次。
