# PaperLoop 工作台 · 界面整洁化改进计划（UI-0）

> 撰写：2026-12-17 by dsh:lead ｜ 台账：T0313（计划）· T0314（实施） ｜ 状态：**5 项全部确认，进入实施**
> 执行顺序：**B → A → C → D**（2026-12-17 用户确认：先做 B 降噪，再调布局）
> 依据：2026-12-17 前端走查（源码 + 真实 Zotero 截图 + 无头渲染度量），证据归档在 `integration/evidence/ui-review-20261217/`
> 范围：只改插件前端 —— `plugin/src/ui/`、`plugin/src/state/views.ts`、`plugin/src/i18n/zh-CN.ts`、`plugin/src/content/host.ts`、FTL 文案
> 不改：契约 `contracts/v0.1`、fixtures、Worker、任何写库逻辑
> 独立计划：不并入 `docs/M3_PLAN.md` 与分工计划的 FE 任务（2026-12-17 用户确认）

## 1. 背景与目标

M0–M2 已把"选题 → 构建 → 写回 → 打开"全链路打通，但工作台仍停留在 M0 的工程演示界面：四个面板挤进三列网格、任务卡铺开原始 JSON、内部 ID 直接面向用户、多数操作没有即时反馈。本计划只做一件事：把工作台变成可以每天使用的整洁界面。

**目标**

1. 一屏三栏、头部常驻、三栏各自滚动。
2. 面向用户只显示论文标题与状态；ID、原始枚举、原始证据放进 tooltip 或折叠区。
3. 每张卡片只回答一个问题，次要信息折叠。
4. 每个操作都有即时反馈，状态自动更新，不必手动刷新。
5. 演示控件与"M0 演示 / 假数据"文案只在 fake bridge 下出现。

**非目标**

- 不引入前端框架，不改渲染方式（仍是无框架 DOM）。
- 不做设置页、ItemPane 区块、自定义列（分工计划 FE-50/55/60 另议）。
- 不迁移 FTL（FE-80/84 另议），本次只补 zh-CN 字典键。
- 不改契约与 Worker，因此不需要重跑 M2 链路验收。

## 2. 现状证据

走查方法：

- **源码**：`plugin/src/ui/workbench.ts`、`workbench.css`、`controller.ts`、`plugin/src/state/views.ts`、`plugin/src/store/workbenchStore.ts`、`plugin/src/i18n/zh-CN.ts`、`plugin/src/content/host.ts`。
- **真实 Zotero 截图**：`integration/evidence/m2-plugin-activity-ui.png`、`m2-queue-two-items.png`、`m2-add-to-reading-queue.png`。
- **无头渲染**：`plugin/demo/index.html`，5 个 fake 场景 × 1150px / 760px 两种宽度 + 暗色，量 DOM 尺寸。脚本、截图与度量已归档到 `integration/evidence/ui-review-20261217/`。

关键度量（1150×900，ready 场景）：

| 观察项 | 现状 | 证据 |
|---|---|---|
| 首屏内可见面板 | 3 个；"历史与阅读队列"在 y=954，右侧约 800px 空白 | 探针度量 |
| 页面滚动 | 整页滚动，根 scrollHeight 1125 > 900 | 探针度量 |
| 详情面板高度 | 839px，超过可视高度 | 探针度量 |
| 选中候选的视觉差异 | 无（border / box-shadow / background 与未选中完全相同） | 计算样式 |
| 任务卡默认可见文本 | fake 299 字符；真实数据下 `quality` 原始 JSON 数十行 | 探针 + `m2-plugin-activity-ui.png` |
| 真实模式下的演示文案 | "演示数据"徽标、"M0 演示工作台（假数据，不写任何真实文库）"副标题、点不动的"演示场景"下拉 | 源码无条件渲染 |
| 操作后界面更新 | 评分、入队、出队后不变，需手动"重新对账快照" | `controller.ts` 不 dispatch、不 refresh |

## 3. 设计原则

1. **三栏各自滚动，头部常驻。** 根容器不再滚动；候选、详情、任务各滚各的。
2. **用户看到的是论文，不是 ID。** 标题用论文标题；jobId、candidateId、attachmentId、诊断编号只在 tooltip 或"诊断信息"折叠区出现。
3. **一张卡只回答一个问题。** 任务卡默认只显示：标题、状态、进度、两个打开按钮。
4. **状态自己动。** 标签页可见时轮询；每个操作立即给反馈。
5. **演示与真实分开。** 只有 fake bridge 才显示场景切换、fake 推进和"演示数据"标识。

## 4. 任务分解

### 批次 A：布局与正确性（纯 CSS + 条件渲染，风险最低）

| ID | 任务 | 现状位置 | 改动要点 | 验收 |
|---|---|---|---|---|
| UI-A1 | 选中候选有视觉反馈 | `workbench.css` 的 `.pl-card[data-selected="true"]` 是死选择器；`workbench.ts` `renderCandidateCard` 只设了 `aria-pressed` | 选择器改为 `.pl-card-button[aria-pressed="true"]`，加左侧色条与底色（或给按钮补 `data-selected`） | 探针里选中卡与未选中卡的 border / background 不同 |
| UI-A2 | 演示文案与控件只在 fake 出现 | `workbench.ts` `renderHeader` 无条件渲染徽标、副标题、场景下拉；`host.ts` `allowDemoControls` 默认 true；`controller.setScenario` 对真实 bridge 直接返回 | 徽标、副标题、下拉仅在 `state.bridgeKind === 'fake'` 时渲染；真实模式只显示 Worker 版本与 Zotero 可达性 | 真实 FileBridge 截图里 0 处"演示 / M0 / 假数据"；下拉消失 |
| UI-A3 | 三栏独立滚动、头部常驻 | `workbench.css` `.pl-root { overflow: auto }`、`.pl-main { align-items: start }` | `.pl-root { overflow: hidden }`；`.pl-main { flex: 1 1 auto; min-height: 0; align-items: stretch }`；`.pl-panel { height: 100%; overflow: auto }` | 根 scrollHeight 等于视口高；滚动详情时头部与候选列表不动 |
| UI-A4 | 阅读队列移出主网格 | `workbench.ts` `render()` 把 4 个 section 放进 3 列网格 | 主网格只留 3 个面板；阅读队列改为头部按钮 + 右侧抽屉（覆盖式，§8.1）；历史列表移除，日期切换已在 UI-B5 落地 | 1150×900 首屏 3 个面板、无空白列；阅读队列入口在头部可见 |
| UI-A5 | 提示条可关闭 | `workbench.ts` `renderNotice` 没有关闭按钮；`common.close` / `common.dismiss` 已定义未使用 | 加关闭按钮（dispatch `notice/set null`）；info 5 秒自动消失，error 保留到手动关闭 | 点击关闭后提示消失；error 不自动消失 |
| UI-A6 | 详情空态文案 | `workbench.ts` `renderDetail` 未选中时显示 `issue.empty.title`（"今天没有候选"） | 新增 `detail.empty` = "从左侧选择一个候选查看详情" | 空日报与未选中两种情况文案不同 |

### 批次 B：信息层级与降噪

| ID | 任务 | 现状位置 | 改动要点 | 验收 |
|---|---|---|---|---|
| UI-B1 | 任务卡重构 | `workbench.ts` `renderJobCard` | 标题改为论文标题（按 `job.candidateId` 回查候选，查不到回退到 ID）；默认只留标题、状态 pill、进度条、两个打开按钮；"第 N 次尝试"仅在 >1 时显示；产物、附件号、质量、诊断编号进 `<details>`；评分改成右上角两个小按钮并回显已选；阅读状态并入状态行；该角色没有产物时不渲染按钮 | ready 场景任务卡默认可见文本 ≤ 120 字符；真实数据下不再出现 JSON 墙 |
| UI-B2 | `quality` 摘要化 | `views.ts` `describeArtifact` 把整个对象拼成 `key=value`，嵌套值再 `JSON.stringify` | 已知键转成人话（英文完好、图表公式数、caption 插入数、页数、token 用量），未知键只给数量，原文放折叠区。契约里 `quality` 的详细 schema 推迟到 v0.2，摘要必须容忍未知结构、不得抛错 | 任务卡默认视图不出现由 `{` `"` 组成的原始 JSON |
| UI-B3 | 文案与本地化补齐 | `zh-CN.ts`、`views.ts`、`workbench.ts` | 新增 `score.topic/method/source/network/application/archive` 与 `duplicate.same_doi/…`；出错阶段复用已有 `stage.*`；`costEstimate` 解析成"约 $x / n tokens"，未知写"未知"（契约规定 null 表示未知，不得写成 0）；去掉"未知（null，不以 0 冒充）""未知（未探测）"里的开发口径；阅读队列显示论文标题而不是 `candidate arxiv:…`；失败提示用标题而不是 candidateId | `npm test` 的"无缺 key"用例通过；界面上无英文键与原始枚举 |
| UI-B4 | 候选卡 pill 收敛 | `workbench.ts` `renderCandidateCard`（4 个 pill，总分恒为绿色） | 每卡最多 2 个（总分 + 证据等级）；总分按分数段给色；"未处理"等默认态不显示 | 卡片 pill 不换行；同屏卡片颜色有区分 |
| UI-B5 | 候选面板一次只显示一期 | `workbench.ts` `renderCandidates` 遍历全部 issues | 只渲染当前选中的一期，顶部加日期切换；历史列表在 UI-A4 移除前暂时保留 | 两期日报时列表不混排 |

批次 B 先做时，UI-A1（选中态）只是一行 CSS，可以顺手带上，不必等批次 A。

### 批次 C：交互与反馈

| ID | 任务 | 现状位置 | 改动要点 | 验收 |
|---|---|---|---|---|
| UI-C1 | 自动刷新与加载态 | `controller.start()` 只对账一次；`snapshot/loading` 没有任何地方渲染 | 自适应轮询（§8.2）：有活跃任务 5 秒，全部终态后 60 秒兜底；标签页未选中或窗口隐藏时暂停；`refresh()` 加进行中保护；刷新按钮 loading；头部显示"最后更新 hh:mm:ss" | 任务进度不点刷新也会更新；点刷新有可见反馈 |
| UI-C2 | 操作即时反馈 | `controller.rateJob` / `readingCommand` 不 dispatch、不 refresh；`renderDetail` 用全局 pending 禁用所有候选的按钮 | 评分、入队、出队后立即 `refresh()`；评分按钮回显已选；pending 只禁用相关候选的按钮 | 点击后 1 秒内界面有变化；其他候选按钮不被连带禁用 |
| UI-C3 | 重渲染不丢焦点与滚动 | `workbench.ts` `render()` 每次状态变化都 `replaceChildren` 整树重建 | 按面板粒度更新，或在重渲染前后恢复焦点与各栏 scrollTop | 轮询刷新时键盘焦点不跳走、滚动位置不回到顶部 |
| UI-C4 | 主题跟随 | `detectDark` 只在挂载时采样一次 | 监听 `matchMedia` 的 change 与 `documentElement` 属性变化 | 运行中切换深浅色，工作台跟随 |

### 批次 D：收尾

| ID | 任务 | 改动要点 | 验收 |
|---|---|---|---|
| UI-D1 | 菜单与标签页文案 | FTL 去掉"M0 演示"；tab 标题与图标（`host.ts` 目前 `data: {}`） | 菜单与 tab 文案和真实模式一致 |
| UI-D2 | 窄窗布局（<900px） | 单列堆叠改为"列表 ↔ 详情"切换，或把任务卡折叠到详情下方 | 760px 下首屏能看到列表与详情 |
| UI-D3 | 回归证据与文档 | 重拍真实隔离 Zotero 截图；更新 `plugin/README.md` 的界面说明 | 截图与说明和实现一致 |

## 5. 验收口径

每批完成后：

1. `cd plugin && npm test` 全绿。改 `views.ts` / `zh-CN.ts` 时同步 `test/state.test.ts` 的断言（`costText`、`qualityText` 两处会变；`errorStage` 保持原始键，只在 UI 层本地化）。
2. `npm run build` 后用 `plugin/demo/index.html` 跑 5 个 fake 场景截图，对照下表。
3. 批次 B、A 结束后在隔离 Zotero 实例重拍真实 UI（手工启动一律走 `integration/launch_isolated_zotero.ps1`，不碰默认库）。

| 指标 | 现状 | 目标 |
|---|---|---|
| 1150×900 首屏面板数 | 3，第四面板在首屏外 | 3，无空白列 |
| 根容器是否滚动 | 是（1125 > 900） | 否 |
| 选中卡与未选中卡样式 | 相同 | 不同 |
| 任务卡默认可见文本（ready，不含标题） | 275 字符；真实数据含 JSON 墙 | ≤ 60 字符，无原始 JSON（批次 B 实测 56） |
| 真实模式"演示 / M0 / 假数据"字样 | 3 处 | 0 处 |
| 内部 ID 默认可见 | jobId、candidateId、attachmentId、诊断编号 | 0 处（tooltip 或折叠区） |
| 操作后界面更新 | 需手动刷新 | 1 个轮询周期内自动更新 |

## 6. 与分工计划的对应（仅供参照，不并入）

| 本计划 | 分工计划 |
|---|---|
| UI-A1、UI-A3、UI-A5、UI-C3、UI-C4 | FE-10/15 令牌、组件、标签页外壳、通知、键盘/焦点 |
| UI-A6、UI-B4、UI-B5 | FE-20/25 日报、候选卡、评分拆解 |
| UI-B1、UI-B2、UI-B3 | FE-40/46 任务队列、产物、错误、费用 |
| UI-A4 | FE-70/74 历史日报、阅读队列 |
| UI-B3 | FE-80/84 统一文案（本次只补 zh-CN，不迁 FTL） |

不在本计划内、留作后续：候选的"忽略 / 稍后再看 / 打开已有条目"按钮（契约 `actions` 已有 `ignore` / `later` / `open_existing`，界面尚未渲染），对应 FE-20/25。

## 7. 风险与回滚

- **整树重渲染 + 轮询 = 焦点与滚动丢失。** UI-C1 与 UI-C3 最好同批做；若分开，先限制轮询时的重渲染范围。
- **改 `views.ts` 会碰到 `test/state.test.ts` 的断言。** 改完跑 `npm test`，同步断言，不放宽契约校验。
- **真实模式隐藏演示控件后，`plugin/demo/index.html` 仍需可演示。** 判定依据是 `bridgeKind`，fake 场景不受影响。
- **不动契约、Worker、写库逻辑**，因此不需要重跑 M2 验收；每批独立提交，可单独回滚。

## 8. 决策记录

| # | 事项 | 状态 | 结论 |
|---|---|---|---|
| 1 | 阅读队列位置 | 已确认 2026-12-17 | 右侧抽屉（覆盖式），见 §8.1 |
| 2 | 轮询间隔 | 已确认 2026-12-17 | 自适应：有活跃任务 5 秒，全部终态后 60 秒兜底，见 §8.2 |
| 3 | 批次顺序 | 已确认 2026-12-17 | 先做 B（降噪），再 A → C → D |
| 4 | 是否并入 M3 计划 / 分工计划 | 已确认 2026-12-17 | 不并入，本计划独立维护 |
| 5 | 走查证据归档 | 已完成 2026-12-17 | `integration/evidence/ui-review-20261217/`（脚本、18 张截图、3 份度量、README） |

### 8.1 阅读队列位置（已确认：右侧抽屉）

- **右侧抽屉**：入口在头部常驻，关闭后不占版面；打开时覆盖任务栏（1150px 下任务栏只有约 365px）。要自己处理开合状态、Esc 关闭与焦点归还。
- **底部整行折叠条**：实现最简单（第四面板改成跨三列的 `<details>`），不遮挡任何一栏；展开时吃掉 150–250px 高度，矮窗口下三栏可视区会被压到约 450px，入口也不如头部按钮明显。
- 结论：右侧抽屉，覆盖式。入口是头部按钮"阅读队列 (n)"；打开时盖住任务栏，不挤压三栏。

### 8.2 轮询间隔（已确认：自适应）

- 一次 `refresh()` = 读快照 + JSON 解析 + 契约校验 + 列事件目录（有新事件再读一次快照）+ 列写入请求目录。开销主要不在 I/O，而在每次 `snapshot/loaded` 都会触发整树重渲染。
- **5 秒**：反馈最及时。**10 秒**：开销减半，对几分钟的构建体感差别不大。**只在有活跃任务时轮询**：空闲零开销，但要定义活跃状态（queued / running / needs_input / writing / pending_write）并留空闲兜底。
- 结论：自适应 —— 有活跃任务 5 秒，全部终态后降到 60 秒兜底；与 UI-C3 同批做（只在快照变化时重渲染），否则每次轮询都会重建 DOM。
- 现有先例：自动写入器已是 15 秒轮询；`autoWrite` 打开时两个 controller 各轮询一次，可考虑合并。

## 9. 进度

- [x] 走查与改进计划成文 — 2026-12-17 by dsh:lead → `docs/UI_IMPROVEMENT_PLAN.md`
- [x] 用户确认批次顺序（B → A → C → D）与不并入 M3 / 分工计划；走查证据归档 — 2026-12-17 by dsh:lead → `integration/evidence/ui-review-20261217/`
- [x] 用户确认阅读队列用右侧抽屉、轮询用自适应 — 2026-12-17 by dsh:lead
- [x] 批次 B：信息层级与降噪（UI-B1～B5，含顺带的 UI-A1 选中态）— 2026-12-17 by dsh:lead → 插件 130/130，demo 截图自检
- [x] 批次 A：布局与正确性（UI-A2～A6；A1 随批次 B 完成）— 2026-12-17 by dsh:lead → 插件 130/130，demo 1150/760 截图自检
- [x] 批次 B/A 真实 Zotero 截图（隔离实例，真实 FileBridge）— 2026-12-17 by dsh:lead → `integration/evidence/ui-0-20261217/`
- [x] 批次 C：交互与反馈（UI-C1～C4）— 2026-12-17 by dsh:lead → 插件 135/135，demo 探针自检
- [x] 批次 D：收尾与回归证据（UI-D1～D3）— 2026-12-17 by dsh:lead → 插件 136/136；最终真实截图 `integration/evidence/ui-0-20261217/04–07`
- [x] 实施中发现并处理：手动对账后按钮卡在"对账中…"（新增 `snapshot/settled`）；标签页图标只接受条目类型图标名（改用 `preprint`）；替换 XPI 后需清隔离 profile 的 `startupCache` — 2026-12-17 by dsh:lead
