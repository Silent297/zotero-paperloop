# PaperLoop 插件（M0 骨架 + fake 工作台）

> M0 目标：一个**可构建**的 Zotero 10.0.* TypeScript 插件骨架，加上一个**可演示的 fake 工作台**。
> 不做完整生产功能；不写任何真实 Zotero 文库；不实现设置 / 历史 / 自定义列 / 真实 Worker / 真实 local API / 真实 PDF 编译。

## 1. 安装依赖

```bash
cd plugin
npm install
```

依赖只有三个开发期包：`typescript`、`esbuild`、`@types/node`。没有插件框架、没有模板工程、没有运行时依赖。

## 2. 测试

```bash
npm test          # = tsc --noEmit 类型检查 + 编译到 .test-out + node --test
npm run test:unit # 只跑单测（仍会先编译）
```

当前结果：**116 passed / 0 failed（19 个 suite）**，`npm test` 于 2026-12-11 复跑通过。M0 历史输出见 `M0_EVIDENCE.md`；M1 生命周期真实验收见 `integration/M1_ACCEPTANCE.md`。

单测覆盖：

| 文件 | 覆盖点 |
|---|---|
| `test/contracts.test.ts` | 9 个 fixture 全部按 `$defs` 校验；schema 副本与 `contracts/v0.1` 逐字节一致；契约不符只报错不崩溃；无时区时间被拒 |
| `test/fixtures-parity.test.ts` | `plugin/src/fixtures/**` 是根 `fixtures/**` 的逐字节副本（漂移即失败） |
| `test/bridge-fake.test.ts` | 5 个 fake 场景；requestId / idempotencyKey 幂等（重复提交不产生第二个 Job）；fake 可驱动 queued→ready / failed / pending_write；事件 seq 单调；`mergeEvents` 的重复 / 乱序 / 缺口 |
| `test/bridge-file.test.ts` | `snapshots/latest.json` 固定文件名；缺文件 / 畸形 JSON / 契约不符的确定表现；`.tmp` 半包不可见；outbox 原子写且重复 requestId 不重写；ACK 按 `$defs/Ack` 校验；事件轮询跳过畸形文件 |
| `test/reader.test.ts` | 只接受明确 `attachmentId`；原/双语两个 id 各开各的；null / 非整数 / 缺失 / 已删 / 非 PDF / key 不符 / 角色不符均为结构化失败；`bestAttachment` 陷阱从未被调用 |
| `test/state.test.ts` | 编译失败、pending_write、ready 的展示语义；`ready` 缺质量证据或缺 LibraryItemRef 判为契约不符而不是成功；未知进度不编造；zh-CN 文案无缺 key |
| `test/controller.test.ts` | 端到端：选择 → 幂等 → fake 推进 → 按 attachmentId 打开两个 PDF；未写回不可打开；契约不符不渲染；store 不可变 |

## 3. 构建与 XPI

```bash
npm run build      # 只打包到 dist/staging/
npm run build:xpi  # 额外生成 XPI
```

XPI 路径：`plugin/dist/paperloop-0.0.0.xpi`（当前 69,735 字节，7 个条目）。

XPI 内容：

```text
bootstrap.js
manifest.json
content/paperloop.js          插件主 bundle（生命周期、菜单、tab/window host）
content/workbench.js          独立窗口 / 浏览器演示用的工作台 bundle
content/workbench.xhtml       独立窗口回退文档
content/icon.svg
content/locale/zh-CN/paperloop.ftl
```

打包脚本是自写的最小 ZIP writer（`scripts/zip.mjs`，store/deflate + CRC32），没有引入打包框架；构建后会自检必需条目是否都在归档里。

## 4. 不启动 Zotero 也能看的工作台

```bash
npm run build
# 用浏览器打开 plugin/demo/index.html
```

`demo/index.html` 加载与 Zotero 内完全相同的 `workbench.js`，数据全部来自 FakeBridge，PDF 按钮走 fake ReaderAdapter。它用于演示**界面与状态语义**，不代表任何真实链路已打通。

可一键切换的 fake 场景（演示用控件，界面右上角）：

| 场景 | 内容 |
|---|---|
| 空日报 | `issues/empty.json`，无候选 |
| 1 个候选（源降级） | `issues/today.json`，来源 `degraded` + warning |
| 编译失败 | `jobs/compile_failed.json`，`BASELINE_COMPILE_FAILED` @ `scaffolding` |
| pending_write | `jobs/pending_write.json`，`zotero_not_running`，`attachmentId: null` |
| 双 PDF ready | `snapshots/ready.json`，attachmentId 102 / 103 |

任务状态区还提供两个 fake 专用按钮：**推进 fake 任务一步 / 推进到终态**。

### 4.1 界面结构

工作台是三栏布局：**今日候选**（一次只显示一期，多期时顶部有日期切换）、**候选详情**、**任务状态**。三栏各自滚动，头部常驻；阅读队列在右侧抽屉里（头部按钮打开，Esc 或"关闭"收回）。

- 任务卡默认只显示论文标题、状态、进度和两个打开按钮；任务/候选 ID、附件号、质量证据原文收在"诊断信息"折叠区，质量证据另有一行摘要。
- 真实模式下不显示"演示数据"徽标、场景下拉和 fake 推进按钮；这些只在 FakeBridge 下出现。
- 后台自动对账：有任务在跑时 5 秒一次，全部终态后 60 秒一次，标签页未选中或窗口隐藏时暂停；头部显示"最后更新"。点"重新对账快照"立即对账。
- 窗口宽度小于 900px 时改为单栏，顶部用"候选 / 候选详情 / 任务状态"切换面板。
- 界面与状态语义的设计说明见 [`docs/UI_IMPROVEMENT_PLAN.md`](../docs/UI_IMPROVEMENT_PLAN.md)。

## 5. 隔离 profile 安装与验证（M1 已在隔离实例跑通）

> M1 已在 `integration/zotero-m0` 隔离实例完成加载、菜单/tab、self_shutdown、disable、重装恢复、uninstall 与多窗口探针。默认 profile 仍未触碰；以下步骤仍只允许在隔离 profile 执行。

### 5.1 之前被卸载的根因（只读核对 `C:\Program Files\Zotero\omni.ja`，Zotero 10.0.10 / Gecko 140.17.0）

Zotero 的 `ExtensionData.parseManifest()` 对 `type == "extension"` 强制要求
`applications.zotero.id` / `applications.zotero.update_url` / `applications.zotero.strict_max_version`。
M0 的 manifest 恰好缺 `update_url` → `manifestError` → `loadManifest()` 抛错 →
`XPIDatabaseReconcile.addMetadata()` / `updateMetadata()` 走 catch 分支调用 `installer.uninstallAddon(id)`：
**XPI 被删除、`extensions.json` 条目被移除并重写为 `{"schemaVersion":37,"addons":[]}`**。
「直接复制 XPI 到 `profile/extensions/`」和「只写 `extensions.json`」两条路径命中的是同一段代码，所以表现完全一致。

补充事实：

- `extensions.json` 不是唯一真相：启动时 `processFileChanges()` 以 `addonStartup.json.lz4`（XPIStates）+ 磁盘扫描为准；
  DB 条目只要 `updateDate != XPI 文件 mtime(ms)` 就被当作「文件被改动」而重新读 manifest。
  默认 profile 里 7 个已装插件的 `updateDate` 与各自 XPI 的 mtime **完全相等**。
- 签名不是原因：`AppConstants.MOZ_REQUIRE_SIGNING = false`，Zotero 默认 `xpinstall.signatures.required = false`；
  默认 profile 的 7 个插件 `signedState: 0`（未签名）且全部 `visible/active = true`。
- `update_url` 必须是 https，否则 `providesUpdatesSecurely === false` → `appDisabled`。
- 受支持的人工路径仍然有效：工具 → 插件 → 齿轮 →「从文件安装」。脚本只是把同一份登记离线写好，不绕过任何签名策略。

### 5.2 步骤

1. 构建 XPI（`update_url` 已写进 `manifest.json`）：
   ```bash
   cd plugin && npm run build:xpi
   ```
2. **先停掉隔离实例的 Zotero 进程**（进程由主 Agent 负责；`profile/parent.lock` 被占用时安装脚本会直接拒绝写入），再登记到隔离 profile（只写 `integration/zotero-m0/profile`，不碰默认 profile）：
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File integration\stop_isolated_zotero.ps1
   ```
   ```bash
   python integration/install_isolated_plugin.py
   ```
   脚本会先校验 manifest 三要素（缺 `update_url` 直接报错而不是让 Zotero 静默卸载），复制 XPI 到
   `profile/extensions/paperloop@local.xpi`，并以 `updateDate = XPI mtime(ms)` 写入与默认 profile 同形状的条目。
3. 启动隔离实例并核验：
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File integration\launch_isolated_zotero.ps1
   ```
   ```bash
   python integration/install_isolated_plugin.py --verify
   ```
   `status: OK`（XPI 仍在、条目仍在、`updateDate` 仍等于 mtime）且 debug 输出出现
   `Calling bootstrap method 'startup' for plugin paperloop@local` 才算加载成功；
   若仍是 `addons: []` + XPI 被删，说明 manifest 又被判为无效 —— 不要绕过，回查 manifest。
4. 预期可见：工具菜单出现「PaperLoop 工作台（M0 演示）」；点击后打开 PaperLoop 标签页（若 tab 注入失败则弹出独立窗口）。
5. 在工作台里依次验证：切换 5 个场景 → 选择候选 → 「推进到终态」→ 编译失败显示错误码与阶段 → pending_write 显示原因且两个 PDF 按钮禁用并说明原因 → ready 场景两个按钮分别打开 attachmentId 102 / 103（隔离库里不存在这两个附件，预期得到「库内找不到该附件」的结构化失败，这本身也是正确行为）。
6. 停用插件：工具 → 插件 → 停用。检查无残留标签页、菜单项消失、再次启用不重复注册。
7. 可选诊断（opt-in，默认关闭）：在隔离 profile 的 `user.js` 写入
   ```js
   user_pref("extensions.zotero.paperloop.spike.enabled", true);
   user_pref("extensions.zotero.paperloop.spike.reportPath", "C:\\path\\to\\paperloop-spike.json");
   user_pref("extensions.zotero.paperloop.spike.allowLibraryWrites", true); // 仅隔离 profile
   ```
   重启后插件会把 tab / 独立窗口 / ReaderAdapter / 清理情况写成 JSON 报告。M1 已用该探针在隔离实例完成 self_shutdown / disable / uninstall / 多窗口实测，证据见 `integration/evidence/lifecycle-*.json`。

## 6. 验证状态（M1 更新）

> 下表保留 M0 时点的限制，并标出 M1 已关闭的项；当前权威结论以 [M1 验收](../integration/M1_ACCEPTANCE.md) 为准。

| 项 | 状态 | 说明 |
|---|---|---|
| 插件在真实 Zotero 10.0.10 中的加载 / 启用 / 停用 / 卸载 | **M1 已验证** | 隔离 M0 实例：加载、self_shutdown、disable、重装恢复、uninstall 均通过 |
| 官方 tab 注入是否可行 | **M1 已验证** | `Zotero_Tabs.add` 真实打开 PaperLoop tab；D0/M1 报告保留 tab id |
| 独立窗口回退（`chrome://paperloop/content/workbench.xhtml`） | **M1 已验证** | `openDialog` 返回窗口、DOM 3 panels；窗口 unload 后引用清理 |
| ReaderAdapter 在真实文库中按 attachmentId 打开两个 PDF | **M0 已验证** | 原始/双语 attachment ID 2/3，两个 Reader tab |
| 菜单项（MenuManager + FTL）注册与注销 | **部分验证** | 注册成功；shutdown 后注册状态 null，`unregisterMenu` 返回 false；FTL 无卸载 API，见下 |
| 暗色主题 / 900px 窄窗 / 长标题不破版 | **未实测** | CSS 已按 `prefers-color-scheme` + `[data-pl-theme]` 写好，未截图验证 |
| 多窗口不重复注册 | **M1 已验证** | 窗口 1→2→1，注册 1→2→1，`duplicateRegistration=false` |
| FTL 无残留 | **限制** | Zotero 未提供 FTL 卸载 API；运行中无法撤销，重启后不再加载。报告如实记录，不伪造“已移除” |
| 真实 Worker / 文件 Bridge 端到端 | **M0 已验证** | 跨端提交/ACK/重放通过，见 `integration/results/bridge-smoke.json` |
| 真实 local API / PDF 编译 / 写库 | **M1 已验证** | local API 写入/重放与真实 TeX 构建均有独立证据；前端不承担 |

## 7. tab / window spike 结论

**结论：官方 tab 注入在 Zotero 10.0.10 中没有公开插件 API；实现上采用「优先 `Zotero_Tabs.add` 内部 API，失败则独立窗口」的双路径。M1 已在隔离实例真实打开 tab 与独立窗口，但 `Zotero_Tabs` 仍是内部 API，跨大版本需回归。**

已核对的静态事实（读取本机 `C:\Program Files\Zotero\app\omni.ja`，Zotero 10.0.10 / BuildID 20261204171240）：

- `Zotero_Tabs.add({ id, type, data, title, index, select, onClose, preventJumpback })` 存在，同步返回 `{ id, container }`，`container` 是 append 到 deck 的 `tab-content` XUL 元素。
- `Zotero_Tabs._update()` 会读 `tab.data.icon`，因此 `data` **必须**是对象（实现里传 `{}`）。
- 未知 `type` 不会抛错：`parseTabType()` 只按 `-` 拆分，`_getHook()` 找不到钩子时返回空函数。
- `tab-content` 是 `XULElementBase` 且内容为空，可以挂我们自己的 XHTML 容器。
- 但 `Zotero_Tabs` **不是**官方插件扩展点（官方的是 `PreferencePanes` / `ItemTreeManager` / `ItemPaneManager` / `MenuManager`），属于内部 API，跨大版本有风险。
- `Zotero.MenuManager.registerMenu({ menuID, pluginID, target, menus })` 存在，`target` 支持 `main/menubar/tools`；菜单项**只有 `l10nID`**，没有纯 `label`，所以需要 FTL + chrome 注册（`bootstrap.js` 里用 `amIAddonManagerStartup.registerChrome`）。
- `Zotero.Reader.open(itemID, location, { allowDuplicate, ... })`、`Zotero.Item.prototype.isAttachment / isPDFAttachment`、`Zotero.Attachments.getBestAttachment`（存在但本插件**从不调用**）均已确认。
- `Zotero.Prefs` 非 global 分支是 `extensions.zotero.`；`Zotero.initializationPromise` / `unlockPromise` / `getMainWindow()` / `Zotero.version` 存在。

## 8. 契约相关说明（前端侧）

- 规范源仍是根 `contracts/`；`plugin/src/contracts/` 只放映射类型、校验器和 schema **副本**（有测试保证逐字节一致）。
- `plugin/src/fixtures/` 是根 `fixtures/` 的**副本**（有测试保证逐字节一致），不修改原件。
- 快照文件名按主 Agent 2026-12-11 通知固定为 `snapshots/latest.json`。
- ACK 使用契约新增的 `$defs/Ack`（`status: accepted|rejected|completed|failed`、`duplicate`、`payload`、`error`），前端不再自定义 ACK 结构。
- `CommandAck.replayed` 是**插件本地**字段（表示这次提交被 requestId/idempotencyKey 去重并回放首次 ACK），不是契约字段。
- fake 场景的「候选不存在」拒绝理由放在 `payload.reason = "CANDIDATE_NOT_FOUND"`，没有伪造契约错误码。
- 前端**不**迁移 Job 状态，只发命令；`ready` 缺质量证据或缺 LibraryItemRef 时界面按「契约不符」显示，不显示成功。

## 9. 目录结构

```text
plugin/
├─ manifest.json            Zotero 插件清单（id / strict_min 10.0.0 / strict_max 10.0.* / update_url，缺 update_url 会被 Zotero 10 卸载）
├─ bootstrap.js             生命周期 + chrome 注册（无框架）
├─ content/                 静态资源（workbench.xhtml / icon.svg / zh-CN FTL）
├─ demo/index.html          浏览器演示页（假数据）
├─ scripts/                 build.mjs / zip.mjs / run-tests.mjs / clean.mjs
├─ src/
│  ├─ contracts/            types.ts + validate.ts（最小 JSON Schema 子集校验器）+ schema 副本
│  ├─ fixtures/             根 fixtures 的副本 + 场景装配
│  ├─ bridge/               types.ts（统一接口 + mergeEvents）/ fakeBridge.ts / fileBridge.ts / ack.ts
│  ├─ reader/               adapter.ts（唯一 ReaderAdapter）+ fakeReader.ts
│  ├─ state/views.ts        纯视图模型（Job / Candidate / Issue）
│  ├─ store/                不可变 store + reducer
│  ├─ i18n/zh-CN.ts         zh-CN 基础文案（缺 key 回退到 key）
│  ├─ ui/                   controller.ts（无 DOM）/ workbench.ts（DOM）/ workbench.css
│  ├─ content/              Zotero 胶水：zotero.ts / host.ts / plugin.ts / zoteroReaderApi.ts / zoteroFs.ts
│  └─ spike/                probe.ts（opt-in 诊断探针）+ lifecycle.ts（self_shutdown / disable / uninstall）
├─ test/                    node:test 单测
├─ README.md
└─ M0_EVIDENCE.md           本次实际运行的命令与输出
```

## 10. M1 生命周期探针（opt-in，默认全部不执行）

> 仅当 `paperloop.spike.enabled=true` **且** `paperloop.spike.reportPath` 非空时运行；否则插件不碰任何生命周期动作。

### 10.1 prefs（写在隔离 profile 的 `user.js`）

| pref（完整名） | 取值 | 默认 | 作用 |
|---|---|---|---|
| `extensions.zotero.paperloop.spike.enabled` | bool | false | 总开关 |
| `extensions.zotero.paperloop.spike.reportPath` | 绝对路径 | — | JSON 报告路径 |
| `extensions.zotero.paperloop.spike.allowLibraryWrites` | bool | false | 仅隔离 profile：跑 ReaderAdapter 实测 |
| `extensions.zotero.paperloop.spike.lifecycleAction` | `none` / `self_shutdown` / `disable` / `uninstall` | `none` | 生命周期动作；未知值按 `none` 处理并在报告里标记 `prefValid=false` |
| `extensions.zotero.paperloop.spike.multiWindow` | bool | false | 打开第二个主窗口 → 记录注册 → 关闭（只读） |

### 10.2 三种动作

| action | 行为 | 清理由谁做 |
|---|---|---|
| `none` | M0 行为：tab / 独立窗口 / Reader spike → 手动 `unmount()` → 记录 `cleanup` | 探针手动卸载 |
| `self_shutdown` | spike 完成后**保留** tab / 独立窗口挂载，调用插件自己的 `shutdown()`，记录 menu / tab / window / hosts / context 的清理结果与主窗口是否存活 | 插件 `shutdown()` |
| `disable` / `uninstall` | 通过公共 API 取得当前 addon 并调用 `addon.disable()` / `addon.uninstall()`；Zotero 随后调用本插件 bootstrap 的 `shutdown`（与 `uninstall`） | Zotero / AddonManager |

动作顺序固定为：**spike → 计划（只读）→ 报告落盘（含 `<reportPath>.pre`）→ 执行动作 → 动作后报告**。
若报告无法落盘，动作**不会执行**（`lifecycle.execution.status = "skipped"`）。

### 10.3 disable / uninstall 走的是哪条 API

只使用公共 API，没有任何 monkey-patch：

```text
ChromeUtils.importESModule("resource://gre/modules/AddonManager.sys.mjs").AddonManager
  → getAddonByID("paperloop@local")      // 公共 AddonWrapper
  → addon.disable() / addon.uninstall()  // 与 about:addons 同一个入口
```

以下任一条件不满足时，结果是 `unsupported` + 具体原因，**不会**绕过：

- 作用域内没有 `ChromeUtils.importESModule`（也不使用已被 Zotero 弃用并打桩的 `ChromeUtils.import`）；
- 模块导入抛错；
- 模块里没有 `AddonManager.getAddonByID`；
- `getAddonByID` 没有返回当前插件；
- `addon.disable` / `addon.uninstall` 不是函数。

### 10.4 报告里新增的字段

| 字段 | 含义 |
|---|---|
| `multiWindow` | `supported` / `attempted` / `verified`、`windowsBefore/AfterOpen/AfterClose`、`registerMainWindowCount*`、`duplicateRegistration` |
| `lifecycle.action` / `rawPref` / `prefValid` / `prefReason` / `pluginId` | 解析后的动作与原始 pref |
| `lifecycle.plan` | 只读计划：`status`（`planned`/`skipped`/`unsupported`）、`willExecute`、`method`、`addonManager`、`addon` |
| `lifecycle.preAction` | 动作前快照：`diagnostics` + `residue`（主窗口存活、paperloop tab 数、菜单 DOM 节点数、`MenuManager.unregisterMenu` 返回值） |
| `lifecycle.reportFlushedBeforeAction` | `{pre, main}`：动作前两份报告是否成功落盘 |
| `lifecycle.execution` | `status`（`executed`/`failed`/`unsupported`/`skipped`）、`method`、`callResult`、`postAction`（`diagnostics` / `residue` / `addon` / `pluginShutdownObserved`）、`error` |

### 10.5 已知限制（写死在这里，不猜）

- `residue.menuNodesInDom` **不是**结论：`Zotero.MenuManager` 在 `popupshowing` 时才构建菜单项，DOM 里为 0 可能是「从未渲染」。结论看 `diagnostics.menuRegistration === null` 与 `menuUnregisterResult`。
- `uninstall()` 之后隔离 profile 里的 XPI 与 `extensions.json` 条目会被移除，**必须重新执行 `integration/install_isolated_plugin.py`** 才能再测。
- 探针只在**隔离** profile 上跑；默认 profile 永远不要打开这些 pref。
