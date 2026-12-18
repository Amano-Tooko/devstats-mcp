<div align="center">

# devstats-mcp

**开源项目的实时仪表盘，直接问AI。**

<p>
GitHub traffic / stars · npm下载量 · PyPI下载量<br>
一个MCP stdio server + 自带本地Web仪表盘（<code>devstats-mcp web</code>），只依赖 <code>mcp</code>，请求全走标准库 <code>urllib</code>
</p>

<p>
<a href="#快速开始">快速开始</a> &nbsp;·&nbsp;
<a href="#工具">工具</a> &nbsp;·&nbsp;
<a href="#环境变量">环境变量</a> &nbsp;·&nbsp;
<a href="#已知限制">已知限制</a>
</p>

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9%2B-blue.svg)]
[![MCP](https://img.shields.io/badge/MCP-1.x%20%7C%202.x-8a2be2.svg)]
[![PyPI](https://img.shields.io/pypi/v/devstats-mcp)](https://pypi.org/project/devstats-mcp/)
[![GitHub stars](https://img.shields.io/github/stars/Amano-Tooko/devstats-mcp?style=social)](https://github.com/Amano-Tooko/devstats-mcp/stargazers)
[![Devstats MCP on mcprush](https://mcprush.com/badge/devstats-mcp/score.svg)](https://mcprush.com/to/devstats-mcp?ref=badge)

</div>

---

`devstats-mcp` 把开源项目的实时数据搬进MCP客户端：GitHub仓库流量与star、npm下载量、PyPI下载量，一个`snapshot`就能全部看完。返回的是pydantic结构化模型；失败时`ok=False`并附中文`message`，不会把异常抛给客户端。

<!-- mcp-name: io.github.Amano-Tooko/devstats-mcp -->

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>🚦 GitHub Traffic</h3>
      <p>最近14天的<code>views</code>/<code>clones</code>汇总与每日序列，外加热门路径<code>popular paths</code>和来源<code>referrers</code>。<br>
      Traffic API只有仓库所有者能读——带上<code>GITHUB_TOKEN</code>。</p>
    </td>
    <td width="50%" valign="top">
      <h3>⭐ GitHub仓库概览</h3>
      <p><code>stars</code>/<code>forks</code>/<code>watchers</code>/<code>open issues</code>/<code>description</code>/<code>topics</code>，
      外加最新release和每个资产的累计下载数。</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>📦 npm下载量</h3>
      <p><code>last-day</code>/<code>last-week</code>/<code>last-month</code>的下载量与日期范围；
      另有<code>npm_daily</code>给最近N天的每日序列。</p>
    </td>
    <td width="50%" valign="top">
      <h3>🐍 PyPI下载量</h3>
      <p>pypistats的<code>recent</code>（<code>last_day</code>/<code>last_week</code>/<code>last_month</code>）
      与每日序列，同时给<code>with_mirrors</code>和<code>without_mirrors</code>。</p>
    </td>
  </tr>
</table>

## 快速开始

### 1) 安装

```bash
pip install devstats-mcp
# 或者不安装，直接用 uv 跑：
uvx devstats-mcp
```

> PyPI发布之前，可以先从Git源码装：`pip install "git+https://github.com/Amano-Tooko/devstats-mcp"`，
> 或 `uvx --from git+https://github.com/Amano-Tooko/devstats-mcp devstats-mcp`。

### 2) 配置MCP客户端

通用（Claude Desktop、Cursor、Codex等使用`mcpServers`的客户端）：

```json
{
  "mcpServers": {
    "devstats": {
      "command": "uvx",
      "args": ["devstats-mcp"],
      "env": {
        "GITHUB_TOKEN": "ghp_xxx"
      }
    }
  }
}
```

用pip装过的话，把`command`换成`"devstats-mcp"`并去掉`args`：

```json
{
  "mcpServers": {
    "devstats": {
      "command": "devstats-mcp",
      "env": { "GITHUB_TOKEN": "ghp_xxx" }
    }
  }
}
```

DSH（`profiles/<profile>/cordis.patch.yml`）：

```yaml
- id: mcp-devstats
  name: "@deepseek-ai/dsh-mcp-client"
  config:
    transport: stdio
    serverName: devstats
    command: "devstats-mcp"
    env:
      GITHUB_TOKEN: "ghp_xxx"
```

### 3) 问它

- 「看一眼我们几个开源项目这周的流量和下载量」→ 调`snapshot()`
- 「Amano-Tooko/cae-lanes最近14天的views和clones各多少？」→ 调`github_traffic`
- 「dsh-quest-service最近14天的npm每日下载量」→ 调`npm_daily`
- 「cae-lanes在PyPI上昨天、上周、上个月各下载多少？」→ 调`pypi_downloads`

### `GITHUB_TOKEN`怎么拿

GitHub的Traffic接口只对仓库所有者开放，所以需要一个对该仓库有push权限的Personal Access Token：

- **Classic PAT**：GitHub → Settings → Developer settings → Personal access tokens → Tokens (classic)，勾选`repo` scope。
- **Fine-grained PAT**：选目标仓库（Repository access），Repository permissions里给`Administration: Read`（Traffic接口需要）和`Metadata: Read`（仓库信息）。
- 把token放进MCP配置的`env.GITHUB_TOKEN`，重启MCP客户端。

`GITHUB_TOKEN`缺失或为空时，GitHub工具直接返回`ok=False`和清晰的配置指引（不会抛异常）；npm和PyPI工具不需要token。

## 📊 Web 仪表盘（v0.2.0 新增）

不想走MCP客户端、想直接打开浏览器看？`devstats-mcp`自带一个本地Web看板（只用Python标准库，零额外依赖）：

```bash
devstats-mcp web                       # 启动并在浏览器打开 http://127.0.0.1:8787/
devstats-mcp web --port 9000 --no-open # 换端口、不自动开浏览器
python -m devstats_mcp web             # 等价写法
devstats-mcp report --out devstats-report.html   # 生成单文件静态HTML报告（双击可看，无需服务）
```

![devstats-mcp Web 仪表盘（演示数据）](docs/dashboard.png)

> 上图为界面预览（演示数据，非真实读数）。

- 页面一屏看完：4个GitHub仓库的 stars / forks / watchers / open issues、最近14天views/clones汇总与每日柱状图、热门路径与referrers；npm最近一周与每日下载柱状图；PyPI recent三项与每日`with_mirrors`/`without_mirrors`柱状图。
- 数据源就是`snapshot()`（同一进程60秒缓存），所以`GITHUB_TOKEN`没设时GitHub卡片会显示配置提示（`ok=False`的message），npm/PyPI照常显示。
- 页面每60秒自动刷新（可取消勾选），右上角有「刷新」按钮；接口`GET /api/snapshot`返回与MCP工具同源的JSON。
- 默认只监听`127.0.0.1`（仅本机）；用`--host 0.0.0.0`会把页面暴露给局域网（页面含服务端数据），请只在可信网络用。
- `report`生成的HTML把数据内嵌在文件里（`initial-data`脚本块，`</`已转义），可离线打开、可分享；静态报告不支持在线刷新。
- 安全：页面与`/api/snapshot`不显示、不包含`GITHUB_TOKEN`；token只在服务端请求GitHub时使用。

## 工具

| 工具 | 返回模型 | 说明 |
|---|---|---|
| `github_traffic(repo)` | `TrafficResult` | 最近14天的`views`/`clones`总量与去重数、每日序列、热门路径`popular_paths`、来源`referrers`。`repo`形如`Amano-Tooko/cae-lanes`；需要`GITHUB_TOKEN`。 |
| `github_repo(repo)` | `RepoInfoResult` | `stars`、`forks`、`watchers`、`open_issues`、`description`、`topics`、语言、许可证、时间戳，以及最新release的`tag_name`、资产列表和`assets_downloads`合计。 |
| `npm_downloads(pkg, period="last-week")` | `NpmDownloadsResult` | npm下载量汇总：`period`可选`last-day`/`last-week`/`last-month`；返回`downloads`与`start`/`end`日期范围。 |
| `npm_daily(pkg, days=14)` | `NpmDailyResult` | 最近`days`天（1..365）的每日下载量序列与合计`total`；窗口以UTC昨天为最后一天。 |
| `pypi_downloads(pkg, period="last-week")` | `PyPIDownloadsResult` | pypistats的`recent`三项（`last_day`/`last_week`/`last_month`）+`period_downloads`（对应`period`的那一项）+每日`daily[]`（`with_mirrors`/`without_mirrors`）。 |
| `snapshot()` | `SnapshotResult` | 一次性汇总默认监控的全部项目（见下）。 |

### `snapshot()`默认监控什么

| 来源 | 项目 | 内容 |
|---|---|---|
| GitHub | `Amano-Tooko/cae-lanes`、`Amano-Tooko/dsh-quest`、`Amano-Tooko/paper-fetch-mcp`、`Amano-Tooko/gemini-ip-checker` | 每个仓库：`traffic`（最近14天）+`repo_info`（含最新release） |
| npm | `dsh-quest-service` | `last-week`汇总+最近14天每日序列 |
| PyPI | `cae-lanes`、`paper-fetch-mcp` | `recent`（`period="last-week"`）+每日`with_mirrors`/`without_mirrors` |

`SnapshotResult`包含`github[]`、`npm[]`、`pypi[]`、`failures`（失败子项个数）、`generated_at`（UTC时间）和`message`。子项独立容错：某个子项失败只影响它自己（子项`ok=False`+`message`）；全部成功时总体`ok=True`，有失败时总体`ok=False`、`failures>0`、`message`列出失败的子项名。

**默认清单可以换成你自己的项目**（不是作者的）：设环境变量`DEVSTATS_TARGETS`，或写一份`~/.devstats-mcp.json`，JSON形如：

```json
{"repos": ["your-name/your-repo"], "npm": ["your-npm-pkg"], "pypi": ["your-pypi-pkg"]}
```

缺失的键用内置默认值；环境变量里的键覆盖文件里的键。单工具（`github_traffic`等）不受这个配置影响，传什么查什么。

### 返回字段速览

- `TrafficResult`：`ok`、`message`、`repo`、`window_days`、`views_total`、`views_uniques`、`clones_total`、`clones_uniques`、`views_daily[]`、`clones_daily[]`、`popular_paths[]`、`referrers[]`、`note`
- `RepoInfoResult`：`ok`、`message`、`repo`、`description`、`html_url`、`stars`、`forks`、`watchers`、`open_issues`、`topics[]`、`language`、`license`、`default_branch`、`archived`、`created_at`、`updated_at`、`pushed_at`、`release{tag_name,name,published_at,html_url,assets[],assets_downloads}`、`release_error`、`note`
- `NpmDownloadsResult`：`ok`、`message`、`package`、`period`、`downloads`、`start`、`end`、`note`
- `NpmDailyResult`：`ok`、`message`、`package`、`days`、`start`、`end`、`total`、`daily[]{day,downloads}`、`note`
- `PyPIDownloadsResult`：`ok`、`message`、`package`、`period`、`period_downloads`、`last_day`、`last_week`、`last_month`、`daily[]{date,with_mirrors,without_mirrors}`、`daily_start`、`daily_end`、`note`

MCP的`tools/list`里能看到每个参数的完整schema与说明。

## 环境变量

| 变量 | 是否必需 | 说明 |
|---|---|---|
| `GITHUB_TOKEN` | 仅GitHub工具（`github_traffic`、`github_repo`，以及`snapshot`里的GitHub部分）必需；npm/PyPI工具不需要 | 调GitHub API的PAT。Traffic接口需要对该仓库有push权限：Classic PAT勾`repo` scope；Fine-grained PAT选目标仓库并授予`Administration: Read`（traffic）与`Metadata: Read`（仓库信息）。 |
| `DEVSTATS_TARGETS` | 可选 | `snapshot()`默认监控清单的JSON覆盖：`{"repos":["owner/repo"],"npm":["pkg"],"pypi":["pkg"]}`；也可写`~/.devstats-mcp.json`。 |

没有其他必填环境变量。`GITHUB_TOKEN`只出现在请求头里：不写日志、不进缓存键、不进返回结果。

## 行为细节

- **缓存**：进程内60秒TTL（`_CACHE_TTL = 60.0`），缓存键是URL（不含token）。`snapshot()`和单工具调用共享缓存——连续两次`snapshot()`不会重复请求上游。
- **请求**：标准库`urllib.request`，超时20秒；零额外依赖，只依赖`mcp`（以及它自带的pydantic）。
- **兼容性**：优先`from mcp.server.mcpserver import MCPServer`（mcp 2.x），`ImportError`时回退`from mcp.server.fastmcp import FastMCP`（mcp 1.x）。两种版本都用`@mcp.tool()`注册。
- **错误处理**：所有工具捕获HTTP/网络/解析错误并返回`ok=False`+中文`message`；缺token、401、403权限不足、rate limit（含重置时间）、404、5xx、超时都有对应的提示。
- **不泄露token**：`Authorization`只在请求头里；错误message来自上游响应体与状态码，不含请求头。

## 已知限制

- **GitHub Traffic只有最近14天**：GitHub API固定窗口（`window_days=14`），更早的数据拿不到；`views`/`clones`的`uniques`是去重计数。
- **GitHub Traffic只有仓库所有者能读**：需要对该仓库有push权限的PAT（见上）。权限不足会返回`ok=False`+说明；`403`也可能是rate limit，message里会区分。
- **GitHub rate limit**：认证请求约5000次/小时。`snapshot()`一次约24个GitHub API请求（4仓库×(4个traffic接口+仓库信息+最新release)），60秒缓存会合并重复调用；用尽时返回`ok=False`与重置时间。
- **npm计数含CI、镜像与自动抓取**：每次返回的`npm_*`模型`note`字段都注明，不等于真实用户数。
- **PyPI计数含镜像与自动抓取**：`with_mirrors`含镜像下载（≥`without_mirrors`），`without_mirrors`是剔除镜像后的口径；两个口径都在`daily[]`里给出，`note`字段有注明。
- **pypistats每日数据目前只覆盖最近几天**：2026-12实测`/overall`只返回最近3天（`start`/`end`参数被服务端忽略），`recent`三项完整。`daily[]`以pypistats实际返回为准，`daily_start`/`daily_end`给出覆盖范围。
- **watchers口径**：取GitHub API的`subscribers_count`（真正Watch该仓库的人数）；GitHub API的`watchers`/`watchers_count`字段因历史原因等于stars。
- **open_issues含未关闭的PR**：直接取GitHub API的`open_issues_count`。
- **release是可选项**：仓库没有release时`release=None`且不算失败；release接口失败时`release=None`、`release_error`非空，但仓库信息本身仍`ok=True`。
- **npm每日序列以UTC昨天结束**：npm下载统计约T+1，今天的数据不完整。
- **缓存60秒**：刚发布或刚改名的数据最多延迟60秒可见。
- **范围**：只覆盖GitHub traffic/仓库信息/release、npm下载量、PyPI下载量；不含GitHub Actions、Issues详情等其他指标。

## 从源码跑 / 开发

```bash
git clone https://github.com/Amano-Tooko/devstats-mcp.git
cd devstats-mcp
uv venv .venv
uv pip install --python .venv -e .
.venv/Scripts/python -m unittest discover -s tests -v    # Linux/macOS 用 .venv/bin/python
python -m build --no-isolation                           # 构建 wheel / sdist 到 dist/
python server.py                                         # 兼容启动方式，等价于 devstats-mcp
```

测试完全离线：`unittest`+`mock`，不联网、不需要真实token，覆盖解析示例数据、缓存命中与过期、缺token、参数校验、错误处理与`snapshot`部分失败。

## 合规说明

- 只读访问GitHub、npm、pypistats的公开（或token授权的）数据，不绕过任何鉴权。
- 请遵守各服务的使用条款；缓存60秒也是为了让调用保持克制。
- 追踪自己的项目时没问题；用别人的token读别人的私有仓库不属于本工具的支持范围。

## License

[MIT](LICENSE)

如果这个项目对你有用，点个star会让更多人看到它。
