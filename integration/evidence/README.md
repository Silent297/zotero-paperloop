# 证据快照

这里存放从隔离环境复制出来的小型 JSON 证据，便于 Git 基线自包含。原始运行目录（Zotero profile/data、runtime probes、validation）被 `.gitignore` 排除。

| 文件 | 来源 | 内容 |
|---|---|---|
| `zotero-m0-spike-report.json` | `integration/zotero-m0/spike-report.json` | Zotero 10.0.10 真实 tab/window、双 PDF attachment ID、负向用例、清理 |
| `default-db-after.json` | `integration/zotero-m0/default-db-after.json` | 默认文库大小/修改时间未变化 |
| `runtime-probe-report.json` | 最新 `integration/runtime-probes/*/report.json` | Codex exec 触发、resume、写入、禁子代理、取消与取消后恢复 |

这些快照只含脱敏结果和绝对路径，不含 API key、cookie、local API 写 key 或 uploadKey。
