# UI-0 真实 Zotero 截图（2026-12-17）

> 台账 T0314 ｜ 隔离实例 `integration/zotero-m1`（profile 与 data 都在项目内，未连接默认文库）
> 真实 FileBridge：`integration/zotero-m1/data/paperloop/bridge`（快照 407 KB，2026-12-16 09:00 的日更结果）
> 两次拍摄：批次 B + A 之后（XPI `e85f99cd…`），以及批次 C + D 全部完成之后（XPI `d00b8382…`）

## 复现

```bash
cd plugin && npm run build:xpi
# Zotero 完全退出后注册 XPI
python -B worker/tools/m2_install_plugin.py integration/zotero-m1
# 替换过 XPI 时先清掉隔离 profile 的脚本缓存（见"备注 2"）
rm -rf integration/zotero-m1/profile/startupCache
powershell -NoProfile -ExecutionPolicy Bypass -File integration/launch_isolated_zotero.ps1 -Instance zotero-m1
# 工具 → PaperLoop 工作台 → 截图
powershell -NoProfile -ExecutionPolicy Bypass -File integration/stop_isolated_zotero.ps1 -Instance zotero-m1
```

## 截图

| 文件 | XPI | 内容 |
|---|---|---|
| `01-workbench-real.png` | `e85f99cd…` | 批次 B/A：打开标签页后的首屏，三栏各自滚动、头部常驻、真实模式无演示文案 |
| `02-drawer-open.png` | `e85f99cd…` | 批次 B/A：头部"阅读队列（0）"打开右侧抽屉，盖住任务栏 |
| `03-diagnostics-open.png` | `e85f99cd…` | 批次 B/A：任务卡展开"诊断信息"，真实质量摘要与原始证据 |
| `04-final-workbench.png` | `d00b8382…` | 最终：标签页带 preprint 图标、刷新按钮正常、"最后更新"时间戳 |
| `05-final-drawer.png` | `d00b8382…` | 最终：阅读队列抽屉 |
| `06-final-diagnostics.png` | `d00b8382…` | 最终：任务卡展开"诊断信息" |
| `07-final-tools-menu.png` | `d00b8382…` | 最终：工具菜单项为"PaperLoop 工作台"（无"M0 演示"），标签页图标为 preprint |

## 核对结果

| 项 | 结果 |
|---|---|
| 真实模式演示文案（徽标 / M0 副标题 / 场景下拉 / 通道标签） | 0 处 |
| 面板数 | 3（历史列表已移除，日期切换在候选面板） |
| 任务卡默认可见内容 | 论文标题、状态、进度、两个打开按钮；ID 与原始证据在折叠区 |
| 真实质量证据 | 摘要"英文完好 · 图表说明 23/23 · 页数 26→34 · 正文 9 节 · 已译 121 段 · 构建完成 · 另有 2 项"，原始 JSON 在折叠区 |
| 详情空态 | "从左侧选择一个候选查看详情" |
| 阅读队列 | 右侧抽屉，"关闭"按钮收回（Esc 在无头演示页已验证） |
| 手动对账 | 点击后按钮进入"对账中…"，完成后恢复"重新对账快照"，时间戳更新 |
| 后台轮询 | 空闲状态下时间戳每分钟前进一次（12:45:30 → 12:46:30 → 12:47:30） |
| 菜单与标签页 | 菜单项"PaperLoop 工作台"；标签页图标为条目类型 `preprint` |
| 默认文库 | 42,762,240 bytes / 2026-12-15T12:15:30.80，前后一致 |

## 备注

1. **启动方式**：`launch_isolated_zotero.ps1` 在本会话里启动后 Zotero 立即退出（PowerShell `&` 调用返回即结束，无进程留存）。最终截图改用同一可执行文件、同一参数（`-profile <隔离 profile> -no-remote -ZoteroDebugText`）直接启动；隔离 profile 与 data 目录不变，未连接默认文库。
2. **替换 XPI 后要清 `startupCache`**：新 XPI 已安装、日志里 rootURI 也指向它，但页面仍运行旧 bundle（按钮卡在"对账中…"、标签页图标是旧值）。清掉 `integration/zotero-m1/profile/startupCache` 后重启，日志里的 tab add 变为 `{"icon":"preprint","type":"paperloop"}`。原因是 Gecko 的脚本缓存按 jar 条目校验，而本构建写出的条目时间戳固定为 1980-01-01。
3. **真实标签页里发现并修复的缺陷**：手动对账时若快照没有变化，控制器会跳过 `snapshot/loaded`，状态停在 `loading`，按钮一直显示"对账中…"。已新增 `snapshot/settled` 动作收尾（插件 136/136）。
4. **标签页图标**：`Zotero_Tabs` 的 `data.icon` 由标签栏按条目类型图标名渲染，插件 SVG 的 URL 不生效；`preprint` 可用。
5. **既有遗留（不在 UI-0 范围）**：上一次会话留有 PaperLoop 标签页时，重启会在 `chrome://zotero/content/tabs.js:611` 抛 `TypeError: undefined has no properties`（自定义标签类型没有 `restoreState` 钩子）。启动继续，但该标签页恢复不完整。
6. 截图里 Worker 健康显示"Zotero 可达：否"：截图时 Worker 守护进程没有运行，快照是 2026-12-16 09:00 的结果，与界面无关。候选面板显示"2026-12-16 · 0 个候选"：该期日报确实没有候选。
