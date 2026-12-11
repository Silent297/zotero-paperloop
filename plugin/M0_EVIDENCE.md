# M0 证据（PaperLoop 前端 / plugin）

> 本文件只记录**实际执行过**的命令与输出，以及**明确未验证**的项。
> 未在此列出的任何“已通过”结论都不存在。

## 1. 环境

| 项 | 实测值 |
|---|---|
| 日期 | 2026-12-11（Asia/Shanghai） |
| OS | Windows（`C:\Users\35150\Desktop\Agentic Coding\zotero-daily-paper`） |
| Node | v24.16.0 |
| npm | 11.13.0 |
| TypeScript / esbuild | `typescript@^5.7.2`、`esbuild@^0.24.0`（仅开发依赖） |
| 本机 Zotero | 10.0.10（`C:\Program Files\Zotero\app\application.ini`，BuildID 20261204171240）——**仅做只读静态检查，未启动** |
| 真实文库修改 | **否**（未启动 Zotero，未写入任何文库） |
| 改动范围 | 仅 `plugin/**`；`contracts/`、`fixtures/`、`worker/`、`integration/`、`README.md`、`_progress.md` 均未修改 |

## 2. 实际执行的命令

```bash
cd plugin
npm install            # added 5 packages
npm test               # exit 0
npm run build:xpi      # exit 0
unzip -l dist/paperloop-0.0.0.xpi
```

完整输出保存在 `plugin/.evidence/`（`npm-test.log`、`npm-build-xpi.log`、`xpi-listing.log`），下方为原文。

## 3. `npm test` 输出（原文）

```text
> paperloop-plugin@0.0.0 test
> npm run typecheck && npm run test:unit

> paperloop-plugin@0.0.0 typecheck
> tsc -p tsconfig.json --noEmit

> paperloop-plugin@0.0.0 test:unit
> tsc -p tsconfig.test.json && node scripts/run-tests.mjs

running 7 test files
▶ FakeBridge
  ✔ candidate scenario starts with one candidate and no job (2.8787ms)
  ✔ a select command creates exactly one job (1.5135ms)
  ✔ the same requestId replays the first ACK and creates no second job (0.3129ms)
  ✔ a new requestId with the same idempotencyKey still creates no second job (0.2688ms)
  ✔ a different idempotencyKey is a different command (0.2825ms)
  ✔ an empty issue rejects the select without creating a job (0.1747ms)
  ✔ the fake drives a job to ready with two distinct attachments (0.7644ms)
  ✔ the compile_failed scenario stops at scaffolding with a stable error code (0.3551ms)
  ✔ the pending_write scenario keeps attachmentId null (0.4002ms)
  ✔ a seeded terminal job is never advanced again (0.3327ms)
  ✔ events are monotonic and only returned after sinceSeq (2.5091ms)
  ✔ an invalid command is rejected as a contract mismatch (0.2655ms)
✔ FakeBridge (11.2114ms)
▶ mergeEvents
  ✔ duplicates and already-seen events are dropped (0.2146ms)
  ✔ out-of-order events are sorted, older ones dropped (0.1146ms)
  ✔ a gap is reported so the caller re-reads the snapshot (0.084ms)
  ✔ a contiguous batch reports no gap (0.0708ms)
✔ mergeEvents (0.6079ms)
▶ FileBridge
  ✔ reads the fixed snapshots/latest.json (12.0258ms)
  ✔ a missing snapshot is a not_found, not a crash (1.339ms)
  ✔ malformed JSON and contract mismatches are reported, never rendered (9.0176ms)
  ✔ a half-written .tmp snapshot is never read (2.175ms)
  ✔ submit writes one immutable outbox file named after the requestId (4.9781ms)
  ✔ a repeated requestId does not rewrite the outbox file (5.5614ms)
  ✔ an ACK file is validated against $defs/Ack and mapped for the UI (6.3054ms)
  ✔ an ACK for another requestId is a contract mismatch (6.6094ms)
  ✔ events after sinceSeq are returned, malformed files are skipped deterministically (6.1649ms)
✔ FileBridge (55.6498ms)
▶ contract v0.1 validation
  ✔ embedded schema copy is identical to contracts/v0.1 (7.5158ms)
  ✔ every manifest fixture validates against its definition (1.1944ms)
  ✔ every fake scenario snapshot is contract valid (0.624ms)
  ✔ a contract mismatch is reported, never thrown and never guessed (0.342ms)
  ✔ non-object input does not throw (0.1338ms)
  ✔ a wrong contractVersion is rejected (0.7427ms)
  ✔ a timestamp without offset is rejected (0.3926ms)
✔ contract v0.1 validation (12.2068ms)
▶ WorkbenchController
  ✔ a ready scenario opens the two PDFs by explicit attachmentId (4.7411ms)
  ✔ a double select creates one job and reports the idempotent replay (1.3137ms)
  ✔ a job that is not written back cannot be opened (0.5666ms)
  ✔ the fake can drive a selected job to ready and then open both PDFs (21.9792ms)
  ✔ switching scenario resets the workbench (29.8488ms)
  ✔ a contract mismatch from the bridge is shown, not rendered as data (0.4413ms)
✔ WorkbenchController (60.0729ms)
▶ workbench store
  ✔ state objects are never mutated in place (0.1211ms)
  ✔ pdf/opened is recorded once per key (0.1104ms)
  ✔ scenario/changed clears jobs, events and notices (0.1712ms)
✔ workbench store (0.5541ms)
▶ fixture copies
  ✔ the plugin ships copies, never the originals (0.678ms)
  ✔ every manifest fixture exists in both locations and is byte-identical (13.0789ms)
  ✔ the manifest itself is copied unchanged (0.8549ms)
✔ fixture copies (15.5897ms)
▶ ReaderAdapter (explicit attachmentId only)
  ✔ the original and the bilingual PDF open two different attachments (1.4027ms)
  ✔ a null attachmentId is refused without touching Zotero (0.1582ms)
  ✔ a non-integer or non-positive attachmentId is refused (0.1637ms)
  ✔ a missing attachment is a structured failure (0.1206ms)
  ✔ a deleted attachment and a non-PDF attachment are distinguished (0.1341ms)
  ✔ an attachmentKey that does not match the record is refused (0.1842ms)
  ✔ a reader failure is reported, not thrown (0.1803ms)
  ✔ the artifact role must match the button (0.2342ms)
  ✔ a pending_write artifact has no attachmentId and cannot be opened (0.1306ms)
  ✔ bestAttachment is never used, even though it exists (1.6252ms)
✔ ReaderAdapter (explicit attachmentId only) (5.3685ms)
▶ job view
  ✔ compile failure shows the stable code, the stage and the retry hint (0.8169ms)
  ✔ pending_write shows the distinguishable reason and no attachmentId (0.326ms)
  ✔ a ready job exposes two distinct attachmentIds and is deliverable (0.2632ms)
  ✔ ready without quality evidence is a contract violation, not a success (0.2194ms)
  ✔ ready without a LibraryItemRef is a contract violation (0.1586ms)
  ✔ ready with an attachmentId that was never written back is a violation (0.6957ms)
  ✔ a missing attachment in the library disables the button with a reason (0.2123ms)
  ✔ progress is never invented when it is null (0.1429ms)
✔ job view (3.7708ms)
▶ candidate and issue views
  ✔ the candidate keeps unknown cost as unknown, never zero (0.3068ms)
  ✔ a degraded source is surfaced, not hidden (0.1944ms)
  ✔ an empty issue has no candidates and no fake warning (0.116ms)
✔ candidate and issue views (0.7558ms)
▶ zh-CN strings
  ✔ no key used by the views is missing (0.9534ms)
  ✔ a missing key falls back to the key itself (0.0879ms)
  ✔ placeholders are filled and null renders as a dash (0.067ms)
✔ zh-CN strings (1.2181ms)
ℹ tests 68
ℹ suites 11
ℹ pass 68
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 167.5441
```

## 4. `npm run build:xpi` 输出（原文）

```text
> paperloop-plugin@0.0.0 build:xpi
> node scripts/build.mjs --xpi

bundled src/content/plugin.ts -> dist/staging/content/paperloop.js (139692 bytes)
bundled src/content/workbenchEntry.ts -> dist/staging/content/workbench.js (121251 bytes)
staged   manifest.json
staged   bootstrap.js
staged   content/workbench.xhtml
staged   content/icon.svg
staged   content/locale/zh-CN/paperloop.ftl
staging contains 7 files
XPI      dist/paperloop-0.0.0.xpi (63120 bytes, 7 entries)
         - bootstrap.js
         - content/icon.svg
         - content/locale/zh-CN/paperloop.ftl
         - content/paperloop.js
         - content/workbench.js
         - content/workbench.xhtml
         - manifest.json
```

## 5. XPI 归档校验（`unzip -l`，原文）

```text
Archive:  dist/paperloop-0.0.0.xpi
  Length      Date    Time    Name
---------  ---------- -----   ----
     2002  1980-01-01 00:00   bootstrap.js
      301  1980-01-01 00:00   content/icon.svg
       57  1980-01-01 00:00   content/locale/zh-CN/paperloop.ftl
   139692  1980-01-01 00:00   content/paperloop.js
   121251  1980-01-01 00:00   content/workbench.js
      641  1980-01-01 00:00   content/workbench.xhtml
      520  1980-01-01 00:00   manifest.json
---------                     -------
   264464                     7 files
```

构建自检：脚本在写完归档后会重新读取中央目录，确认 `manifest.json` / `bootstrap.js` / `content/paperloop.js` / `content/workbench.js` 四个必需条目存在。
另：`content/paperloop.js` 与 `content/workbench.js` 中没有 Node 专属 import（唯一的 `node:` 字样是对象属性名 `node: item`）。

## 6. tab / window spike 结论

**结论：官方 tab 注入在 Zotero 10.0.10 中没有公开插件 API；实现采用「优先 `Zotero_Tabs.add`（内部 API），失败回退独立窗口」双路径，两条路径本次都未在真实 Zotero 中运行验证。**

本次只做了**只读静态核对**（解压读取本机 `omni.ja`，未启动 Zotero）：

| 核对点 | 结果 |
|---|---|
| `Zotero_Tabs.add({id,type,data,title,index,select,onClose,preventJumpback})` | 存在，同步返回 `{id, container}`，container 是 append 到 deck 的 `tab-content` XUL 元素 |
| `data` 必须为对象 | `_update()` 读取 `tab.data.icon`，实现中传 `{}` |
| 未知 `type` 是否抛错 | 不抛：`parseTabType()` 只按 `-` 拆分，`_getHook()` 缺钩子时返回空函数 |
| `tab-content` 能否承载自定义内容 | 是 `XULElementBase` 且内容为空，可挂 XHTML 容器 |
| 是否官方插件扩展点 | **否**。官方为 `PreferencePanes` / `ItemTreeManager` / `ItemPaneManager` / `MenuManager`；`Zotero_Tabs` 属内部 API |
| `Zotero.MenuManager.registerMenu` | 存在，`target` 支持 `main/menubar/tools`；菜单项只有 `l10nID`（无纯 `label`），因此需要 FTL + chrome 注册；实现里带 XUL `menuitem` 回退 |
| `Zotero.Reader.open(itemID, location, {allowDuplicate,...})` | 存在 |
| `Zotero.Item.prototype.isAttachment / isPDFAttachment` | 存在 |
| `Zotero.Attachments.getBestAttachment` | 存在；本插件**从不调用**（接口层即无该方法，单测用陷阱验证） |
| `Zotero.Prefs` 非 global 分支 | `extensions.zotero.` |
| `Zotero.initializationPromise` / `unlockPromise` / `getMainWindow()` / `Zotero.version` | 存在 |

## 7. 未通过 / 未验证项

| 项 | 状态 |
|---|---|
| 插件在真实 Zotero 10.0.10 中加载 / 启用 / 停用 / 卸载 | **未实测** |
| 官方 tab 注入是否可行 | **未实测**（静态结论：无官方 API，内部 API 可用但未运行） |
| 独立窗口回退 | **未实测** |
| ReaderAdapter 在真实文库中打开两个明确 attachmentId | **未实测**（仅 fake + 单测） |
| 菜单注册 / 注销、FTL 残留 | **未实测** |
| 暗色 / 900px 窄窗 / 长标题不破版 | **未实测**（CSS 已写，未截图） |
| 多窗口不重复注册 | **未实测** |
| 真实 Worker / 文件 Bridge 端到端 | **未做**（只实现并单测了客户端） |
| 真实 local API、PDF 编译、写库 | **范围外** |
| `src/spike/probe.ts` 诊断探针 | **未运行**（默认关闭，需 pref 显式开启） |

## 8. 范围与契约合规自查

- 仅创建/修改 `plugin/**`（含 `plugin/.evidence/` 日志）。
- `contracts/`、`fixtures/`、`worker/`、`integration/`、根 `README.md`、`_progress.md` 未改动。
- 插件内使用的是 fixtures / schema 的**副本**（`plugin/src/fixtures/**`、`plugin/src/contracts/paperloop.schema.json`），并有单测保证与原件逐字节一致。
- 未启动 Zotero，未写任何真实文库；工作台默认使用 FakeBridge + fake ReaderAdapter，真实 ReaderAdapter 需 `paperloop.reader.real=true` 才启用。
- 未实现设置 / 历史 / 自定义列 / 真实 Worker / 真实 local API / 真实 PDF 编译。
