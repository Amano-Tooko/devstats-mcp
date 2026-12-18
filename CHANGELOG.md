# Changelog

本项目遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 SemVer。

## [0.1.0] - 2026-12-18

### 新增
- MCP stdio server `devstats-mcp`（包名 `devstats_mcp`），同时兼容 mcp 1.x（FastMCP）与 2.x（MCPServer）。
- `github_traffic(repo)`：最近 14 天 views / clones 汇总 + 每日序列 + popular paths + referrers（需 `GITHUB_TOKEN`）。
- `github_repo(repo)`：stars / forks / watchers（subscribers_count）/ open issues / description / topics + 最新 release 及资产下载数。
- `npm_downloads(pkg, period="last-week")`：last-day / last-week / last-month 下载量与日期范围。
- `npm_daily(pkg, days=14)`：最近 days 天（1..365）的每日下载量序列与合计。
- `pypi_downloads(pkg, period="last-week")`：recent（last_day / last_week / last_month）+ 每日 with_mirrors / without_mirrors。
- `snapshot()`：一次性汇总默认监控的 4 个 GitHub 仓库、npm `dsh-quest-service`、PyPI `cae-lanes` 与 `paper-fetch-mcp`。
- 进程内 60 秒 TTL 缓存（key 为 URL，不含 token）；所有失败返回 `ok=False` + 中文 `message`，不向客户端抛异常。
- 离线测试 `tests/test_basic.py`（unittest + mock，不联网）。
- 文档：README（中文）、`llms.txt`、`server.json`、`glama.json`、`LICENSE`、`CHANGELOG.md`。

### 说明
- npm / PyPI 计数含镜像、CI 与自动抓取，已在每个返回模型的 `note` 字段注明。
- `with_mirrors` 含镜像下载（大于等于 `without_mirrors`）；`without_mirrors` 是剔除镜像后的口径。
