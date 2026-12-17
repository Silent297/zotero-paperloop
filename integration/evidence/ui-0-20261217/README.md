# UI-0 批次 B/A 真实 Zotero 截图（2026-12-17）

> 台账 T0314 ｜ 隔离实例 `integration/zotero-m1`（profile 与 data 都在项目内，未连接默认文库）
> XPI：`plugin/dist/paperloop-0.0.0.xpi`，SHA-256 `e85f99cd6de8d92477ecc02e8f9f1636476c6e941cecc9ee0e31eb0493e05781`（批次 B + A 之后构建）
> 真实 FileBridge：`integration/zotero-m1/data/paperloop/bridge`（快照 407 KB，2026-12-16 09:00 的日更结果）

## 复现

```bash
cd plugin && npm run build:xpi
# Zotero 完全退出后注册 XPI
python -B worker/tools/m2_install_plugin.py integration/zotero-m1
powershell -NoProfile -ExecutionPolicy Bypass -File integration/launch_isolated_zotero.ps1 -Instance zotero-m1
# 工具 → PaperLoop 工作台 → 截图
powershell -NoProfile -ExecutionPolicy Bypass -File integration/stop_isolated_zotero.ps1 -Instance zotero-m1
```

## 截图

| 文件 | 内容 |
|---|---|
| `01-workbench-real.png` | 打开 PaperLoop 标签页后的首屏：三栏各自滚动、头部常驻、真实模式无演示文案 |
| `02-drawer-open.png` | 头部"阅读队列（0）"打开右侧抽屉，盖住任务栏 |
| `03-diagnostics-open.png` | 第二个任务展开"诊断信息"：任务/候选 ID、产物、质量摘要与原始证据 |

## 核对结果

| 项 | 结果 |
|---|---|
| 真实模式演示文案（徽标 / M0 副标题 / 场景下拉 / 通道标签） | 0 处 |
| 面板数 | 3（历史列表已移除，日期切换在候选面板） |
| 任务卡默认可见内容 | 论文标题、状态、进度、两个打开按钮；ID 与原始证据在折叠区 |
| 真实质量证据 | 摘要"英文完好 · 图表说明 23/23 · 页数 26→34 · 正文 9 节 · 已译 121 段 · 构建完成 · 另有 2 项"，原始 JSON 在折叠区 |
| 详情空态 | "从左侧选择一个候选查看详情" |
| 阅读队列 | 右侧抽屉，"关闭"按钮收回（Esc 在无头演示页已验证） |

## 备注

- 截图里 Worker 健康显示"Zotero 可达：否"：截图时 Worker 守护进程没有运行，快照是 2026-12-16 09:00 的结果，与界面无关。
- 候选面板显示"2026-12-16 · 0 个候选"：该期日报确实没有候选，空 issue 是正确结果。
