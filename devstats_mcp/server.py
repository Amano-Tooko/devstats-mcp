# -*- coding: utf-8 -*-
"""devstats-mcp —— 开源项目实时数据 MCP server。

覆盖四类数据：
  - GitHub Traffic（views / clones 汇总 + 每日序列 + 热门路径 + referrers，需 GITHUB_TOKEN）
  - GitHub 仓库基础信息（stars / forks / watchers / open issues / topics + 最新 release 资产下载数）
  - npm 下载量（api.npmjs.org：last-day / last-week / last-month + 每日序列）
  - PyPI 下载量（pypistats.org：recent + overall 每日，区分 with_mirrors / without_mirrors）

设计要点：
  - 依赖只有 mcp + pydantic + 标准库（urllib），零额外依赖；
  - 兼容 mcp 1.x（FastMCP）与 2.x（MCPServer）；
  - 所有工具返回 pydantic 模型，失败时 ok=False + 中文 message，不把异常抛给 MCP 客户端；
  - 进程内 60 秒缓存（key 为 URL），snapshot 与单工具调用可共享结果，省 GitHub rate limit；
  - GITHUB_TOKEN 只出现在请求头里：不写日志、不进缓存 key、不进错误 message。
"""
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from pydantic import BaseModel, Field

try:  # mcp >= 2.x (MCPServer)
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x (FastMCP)
    from mcp.server.fastmcp import FastMCP as _Server

__version__ = "0.2.1"

mcp = _Server("devstats-mcp")

# ── 常量 ──────────────────────────────────────────────────────────────
_CACHE_TTL = 60.0
_TIMEOUT = 20.0
_MAX_CACHE_ENTRIES = 512
_UA = "devstats-mcp/" + __version__
_GITHUB_API = "https://api.github.com"
_NPM_API = "https://api.npmjs.org"
_PYPI_STATS_API = "https://pypistats.org/api"

DEFAULT_REPOS = [
    "Amano-Tooko/cae-lanes",
    "Amano-Tooko/dsh-quest",
    "Amano-Tooko/paper-fetch-mcp",
    "Amano-Tooko/gemini-ip-checker",
]
DEFAULT_NPM_PACKAGES = ["dsh-quest-service"]
DEFAULT_PYPI_PACKAGES = ["cae-lanes", "paper-fetch-mcp"]

TRAFFIC_NOTE = (
    "GitHub Traffic API 只保留最近 14 天；只有对该仓库有 push 权限的 token 可读。"
    "uniques 为去重计数。"
)
NPM_NOTE = "npm 下载计数包含 CI、镜像与自动抓取，不等于真实用户数。"
PYPI_NOTE = (
    "pypistats 计数包含镜像与自动抓取；with_mirrors 含镜像下载（大于等于 without_mirrors），"
    "without_mirrors 是剔除镜像后的口径。"
)
REPO_NOTE = (
    "watchers 取 GitHub API 的 subscribers_count（真正 Watch 该仓库的人数）；"
    "GitHub API 的 watchers / watchers_count 字段因历史原因等于 stars。"
    "open_issues 含未关闭的 pull request（GitHub API 口径）。"
)
SNAPSHOT_NOTE = (
    "snapshot 一次调用约触发 24 个 GitHub API 请求（4 仓库 × (4 个 traffic 接口 + 仓库信息 + 最新 release)）"
    "以及 npm / pypistats 请求；进程内 60 秒缓存会合并重复调用。"
    "默认监控清单可用环境变量 DEVSTATS_TARGETS 或 ~/.devstats-mcp.json 配置："
    'JSON 形如 {"repos":["owner/repo"],"npm":["pkg"],"pypi":["pkg"]}，缺省键用内置默认。'
)


def _load_targets():
    """snapshot() 的默认监控清单可配置（2026-12-18）：
    环境变量 DEVSTATS_TARGETS 或 ~/.devstats-mcp.json（JSON）：
      {"repos": ["owner/repo"], "npm": ["pkg"], "pypi": ["pkg"]}
    环境变量里的键覆盖文件里的键；缺失/非法的键用内置默认值。
    """
    cfg = {}
    try:
        p = os.path.expanduser("~/.devstats-mcp.json")
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as f:
                cfg = json.load(f) or {}
    except Exception:
        cfg = {}
    raw = (os.environ.get("DEVSTATS_TARGETS") or "").strip()
    if raw:
        try:
            env_cfg = json.loads(raw) or {}
            if isinstance(env_cfg, dict):
                cfg = {**cfg, **env_cfg}
        except Exception:
            pass

    def pick(key, default):
        v = cfg.get(key) if isinstance(cfg, dict) else None
        if isinstance(v, list):
            items = [str(x).strip() for x in v if isinstance(x, str) and x.strip()]
            if items:
                return items
        return list(default)

    return pick("repos", DEFAULT_REPOS), pick("npm", DEFAULT_NPM_PACKAGES), pick("pypi", DEFAULT_PYPI_PACKAGES)

GITHUB_TOKEN_HINT = (
    "缺少环境变量 GITHUB_TOKEN。GitHub 的 traffic 接口只有仓库所有者能读，所以需要一个 PAT："
    "Classic PAT 勾选 repo scope；Fine-grained PAT 选中目标仓库并授予 Administration: Read（traffic）"
    "与 Metadata: Read（仓库信息）。把 token 放进 MCP 配置的 env.GITHUB_TOKEN 后重启服务。"
)

# ── 进程内缓存（60 秒）─────────────────────────────────────────────
_cache: dict = {}
_cache_lock = threading.Lock()


def _cache_clear() -> None:
    """清空进程内缓存（主要给测试用）。"""
    with _cache_lock:
        _cache.clear()


def _cached_get(url: str, headers: Optional[dict] = None) -> bytes:
    """带 TTL 的 GET：命中未过期缓存则不发请求。缓存 key 只含 URL（不含 token）。"""
    now = time.time()
    with _cache_lock:
        hit = _cache.get(url)
        if hit is not None and hit[0] > now:
            return hit[1]
    body = _http_get(url, headers=headers)
    with _cache_lock:
        if len(_cache) >= _MAX_CACHE_ENTRIES:
            for k in [k for k, v in _cache.items() if v[0] <= now]:
                _cache.pop(k, None)
        _cache[url] = (time.time() + _CACHE_TTL, body)
    return body


# ── HTTP 层（urllib，零额外依赖）──────────────────────────────────
class _HttpError(Exception):
    def __init__(self, status: int, body: str = "", headers: Optional[dict] = None):
        super().__init__("HTTP %s" % status)
        self.status = status
        self.body = body
        self.headers = headers or {}


class _NetworkError(Exception):
    pass


def _http_get(url: str, headers: Optional[dict] = None, timeout: float = _TIMEOUT) -> bytes:
    """发 GET 请求；HTTP 状态错误抛 _HttpError，网络/超时错误抛 _NetworkError。"""
    req = urllib.request.Request(url, headers=headers or {}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")
        except Exception:
            body = ""
        hdrs = {str(k).lower(): str(v) for k, v in (e.headers or {}).items()}
        raise _HttpError(e.code, body, hdrs) from None
    except urllib.error.URLError as e:
        raise _NetworkError("网络错误：%s" % (e.reason,)) from None
    except Exception as e:  # timeout / connection reset ...
        raise _NetworkError("请求失败：%s: %s" % (type(e).__name__, str(e)[:200])) from None


def _json_get(url: str, headers: Optional[dict] = None) -> Any:
    body = _cached_get(url, headers=headers)
    try:
        return json.loads(body.decode("utf-8", "replace"))
    except Exception:
        raise _NetworkError("接口返回的不是合法 JSON：%s" % url.split("?")[0])


def _as_int(v: Any) -> int:
    try:
        return int(v)
    except Exception:
        return 0


def _body_hint(body: str, limit: int = 160) -> str:
    """从错误响应里取一句可读提示（JSON 的 message/error 优先），截断防刷屏。"""
    txt = (body or "").strip()
    if not txt:
        return ""
    try:
        j = json.loads(txt)
        if isinstance(j, dict):
            msg = j.get("message") or j.get("error")
            if isinstance(msg, str) and msg:
                return msg[:limit]
    except Exception:
        pass
    return " ".join(txt.split())[:limit]


def _github_http_message(err: "_HttpError") -> str:
    status = err.status
    hint = _body_hint(err.body)
    low = hint.lower()
    if status == 401:
        return "GitHub 认证失败（401）：GITHUB_TOKEN 无效或已过期，请重新生成 PAT 并更新环境变量。"
    if status == 404:
        return "GitHub 返回 404：仓库不存在，或当前 token 无权访问该仓库（私有仓库需在 PAT 里授权）。"
    if status in (403, 429):
        remaining = err.headers.get("x-ratelimit-remaining")
        if remaining == "0" or status == 429 or "rate limit" in low or "abuse" in low:
            reset_txt = ""
            reset = err.headers.get("x-ratelimit-reset")
            if reset and str(reset).isdigit():
                try:
                    reset_dt = datetime.fromtimestamp(int(reset), tz=timezone.utc)
                    mins = max(0, int((reset_dt - datetime.now(timezone.utc)).total_seconds() // 60))
                    reset_txt = "；%s UTC 重置（约 %d 分钟后）" % (reset_dt.strftime("%H:%M:%S"), mins)
                except Exception:
                    reset_txt = ""
            if "secondary" in low or err.headers.get("retry-after"):
                return "GitHub 二级限流（HTTP %d）%s；请稍后重试（Retry-After）。" % (status, reset_txt)
            return "GitHub API rate limit 已用尽%s；请等待重置，或换一个限额更高的 token。" % reset_txt
        base = (
            "GitHub 返回 403：当前 token 对该仓库权限不足。Traffic 接口需要对该仓库有 push 权限的 PAT"
            "（Classic PAT 勾选 repo scope；Fine-grained PAT 选中该仓库并授予 Administration: Read）。"
        )
        if hint:
            base += " GitHub 说：%s" % hint
        return base
    return "GitHub 返回 HTTP %d：%s" % (status, hint or "（无响应体）")


def _npm_http_message(err: "_HttpError") -> str:
    hint = _body_hint(err.body)
    if err.status == 404:
        return "npm 返回 404：包不存在，或尚未发布到 npm registry。"
    if err.status in (403, 429):
        return "npm API 限流或拒绝请求（HTTP %d）：%s；请稍后重试。" % (err.status, hint or "无响应体")
    return "npm API 返回 HTTP %d：%s" % (err.status, hint or "（无响应体）")


def _pypi_http_message(err: "_HttpError") -> str:
    hint = _body_hint(err.body)
    if err.status == 404:
        return "pypistats 返回 404：包不存在，或尚未在 PyPI 发布。"
    if err.status in (403, 429):
        return "pypistats 限流（HTTP %d）：%s；请稍后重试。" % (err.status, hint or "无响应体")
    if err.status >= 500:
        return "pypistats 服务暂时不可用（HTTP %d）；请稍后重试。" % err.status
    return "pypistats 返回 HTTP %d：%s" % (err.status, hint or "（无响应体）")


# ── 参数校验 ───────────────────────────────────────────────────────
_REPO_PART_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_NPM_NAME_RE = re.compile(r"^(?:@[A-Za-z0-9][A-Za-z0-9._-]*/)?[A-Za-z0-9][A-Za-z0-9._-]*$")
_PYPI_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


def _check_repo(repo: str) -> Optional[str]:
    """校验 owner/name；合法返回 None，否则返回中文错误提示。"""
    s = (repo or "").strip() if isinstance(repo, str) else ""
    if not s:
        return "repo 不能为空。格式应为 owner/name，例如 Amano-Tooko/cae-lanes。"
    if "github.com" in s.lower() or s.lower().startswith("http"):
        return "repo 不要带 URL，只给 owner/name，例如 Amano-Tooko/cae-lanes。"
    parts = s.split("/")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return "repo 格式应为 owner/name（只有两段），例如 Amano-Tooko/cae-lanes。"
    owner, name = parts
    if name in (".", "..") or not _REPO_PART_RE.match(owner) or not _REPO_PART_RE.match(name):
        return "repo 不合法：owner/name 只能包含字母、数字、点、下划线、连字符，例如 Amano-Tooko/cae-lanes。"
    if len(owner) > 100 or len(name) > 100:
        return "repo 参数太长（owner/name 各不超过 100 个字符）。"
    return None


def _check_npm_pkg(pkg: str) -> Optional[str]:
    s = (pkg or "").strip() if isinstance(pkg, str) else ""
    if not s:
        return "pkg 不能为空，例如 dsh-quest-service 或 @scope/name。"
    if len(s) > 214 or not _NPM_NAME_RE.match(s):
        return "pkg 不是合法的 npm 包名：只能包含字母、数字、点、下划线、连字符；作用域包形如 @scope/name。"
    return None


def _check_pypi_pkg(pkg: str) -> Optional[str]:
    s = (pkg or "").strip() if isinstance(pkg, str) else ""
    if not s:
        return "pkg 不能为空，例如 cae-lanes。"
    if not _PYPI_NAME_RE.match(s):
        return "pkg 不是合法的 PyPI 包名：只能包含字母、数字、点、下划线、连字符（不超过 100 个字符）。"
    return None


def _quote_npm(pkg: str) -> str:
    # scoped 包名的 "/" 需要编码成 %2F，但保留 "@"
    return urllib.parse.quote(pkg, safe="@")


# ── GitHub ─────────────────────────────────────────────────────────
def _github_token() -> str:
    return (os.environ.get("GITHUB_TOKEN") or "").strip()


def _github_headers(token: str) -> dict:
    return {
        "Accept": "application/vnd.github+json",
        "Authorization": "Bearer " + token,
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": _UA,
    }


def _github_get(path: str, token: str) -> Any:
    return _json_get(_GITHUB_API + path, headers=_github_headers(token))


def _github_repo_path(repo: str) -> str:
    owner, name = repo.split("/")
    return "/repos/" + urllib.parse.quote(owner, safe="") + "/" + urllib.parse.quote(name, safe="")


class TrafficDay(BaseModel):
    timestamp: str = Field(default="", description="ISO8601 时间戳（UTC）")
    count: int = Field(default=0, description="访问/克隆次数")
    uniques: int = Field(default=0, description="去重数")


class PopularPath(BaseModel):
    path: str = Field(default="", description="仓库内路径")
    title: str = Field(default="", description="页面标题")
    count: int = Field(default=0, description="访问次数")
    uniques: int = Field(default=0, description="去重访客数")


class Referrer(BaseModel):
    referrer: str = Field(default="", description="来源域名")
    count: int = Field(default=0, description="访问次数")
    uniques: int = Field(default=0, description="去重访客数")


class TrafficResult(BaseModel):
    ok: bool = Field(default=True, description="True=成功；False=失败，见 message")
    message: str = Field(default="", description="失败原因或提示")
    repo: str = Field(default="", description="owner/name")
    window_days: int = Field(default=14, description="GitHub Traffic API 固定只给最近 14 天")
    views_total: int = Field(default=0, description="14 天浏览量（views）")
    views_uniques: int = Field(default=0, description="14 天去重访客数")
    clones_total: int = Field(default=0, description="14 天克隆次数（clones）")
    clones_uniques: int = Field(default=0, description="14 天去重克隆者数")
    views_daily: list[TrafficDay] = Field(default_factory=list, description="每日 views 序列，旧→新")
    clones_daily: list[TrafficDay] = Field(default_factory=list, description="每日 clones 序列，旧→新")
    popular_paths: list[PopularPath] = Field(default_factory=list, description="热门路径（按访问量）")
    referrers: list[Referrer] = Field(default_factory=list, description="来源 referrer（按访问量）")
    note: str = Field(default=TRAFFIC_NOTE, description="口径说明")


def _traffic_days(raw: Any, key: str) -> list:
    rows = raw.get(key) if isinstance(raw, dict) else None
    out = []
    if not isinstance(rows, list):
        return out
    for it in rows:
        if not isinstance(it, dict):
            continue
        out.append(TrafficDay(
            timestamp=str(it.get("timestamp", "") or ""),
            count=_as_int(it.get("count")),
            uniques=_as_int(it.get("uniques")),
        ))
    return out


@mcp.tool()
def github_traffic(repo: str) -> TrafficResult:
    """GitHub 仓库最近 14 天流量（Traffic API）：views / clones 的汇总与每日序列 + 热门路径 + referrers。

    Args:
        repo: owner/name，例如 Amano-Tooko/cae-lanes。
    需要环境变量 GITHUB_TOKEN（对该仓库有 push 权限的 PAT）；GitHub Traffic API 只保留最近 14 天。
    """
    bad = _check_repo(repo)
    if bad:
        return TrafficResult(ok=False, message=bad)
    repo = repo.strip()
    token = _github_token()
    if not token:
        return TrafficResult(ok=False, repo=repo, message=GITHUB_TOKEN_HINT)
    base = _github_repo_path(repo)
    try:
        views = _github_get(base + "/traffic/views", token)
        clones = _github_get(base + "/traffic/clones", token)
        paths = _github_get(base + "/traffic/popular/paths", token)
        referrers = _github_get(base + "/traffic/popular/referrers", token)
    except _HttpError as e:
        return TrafficResult(ok=False, repo=repo, message=_github_http_message(e))
    except _NetworkError as e:
        return TrafficResult(ok=False, repo=repo, message=str(e))

    if not isinstance(views, dict) or not isinstance(clones, dict):
        return TrafficResult(ok=False, repo=repo, message="GitHub traffic 接口返回了无法解析的响应。")

    popular = []
    if isinstance(paths, list):
        for it in paths:
            if isinstance(it, dict):
                popular.append(PopularPath(
                    path=str(it.get("path", "") or ""),
                    title=str(it.get("title", "") or ""),
                    count=_as_int(it.get("count")),
                    uniques=_as_int(it.get("uniques")),
                ))
    refs = []
    if isinstance(referrers, list):
        for it in referrers:
            if isinstance(it, dict):
                refs.append(Referrer(
                    referrer=str(it.get("referrer", "") or ""),
                    count=_as_int(it.get("count")),
                    uniques=_as_int(it.get("uniques")),
                ))

    return TrafficResult(
        ok=True,
        message="已获取最近 14 天流量。",
        repo=repo,
        window_days=14,
        views_total=_as_int(views.get("count")),
        views_uniques=_as_int(views.get("uniques")),
        clones_total=_as_int(clones.get("count")),
        clones_uniques=_as_int(clones.get("uniques")),
        views_daily=_traffic_days(views, "views"),
        clones_daily=_traffic_days(clones, "clones"),
        popular_paths=popular,
        referrers=refs,
    )


class ReleaseAsset(BaseModel):
    name: str = Field(default="", description="资产文件名")
    download_count: int = Field(default=0, description="该资产累计下载次数")
    size: int = Field(default=0, description="文件大小（字节）")


class ReleaseInfo(BaseModel):
    tag_name: str = Field(default="", description="release tag，例如 v0.1.0")
    name: str = Field(default="", description="release 标题")
    published_at: str = Field(default="", description="发布时间（ISO8601）")
    html_url: str = Field(default="", description="release 页面链接")
    assets: list[ReleaseAsset] = Field(default_factory=list, description="release 资产及各自下载数")
    assets_downloads: int = Field(default=0, description="所有资产的 download_count 之和")


class RepoInfoResult(BaseModel):
    ok: bool = Field(default=True, description="True=仓库信息获取成功；False=失败，见 message")
    message: str = Field(default="", description="失败原因或提示")
    repo: str = Field(default="", description="owner/name")
    description: str = Field(default="", description="仓库简介")
    html_url: str = Field(default="", description="仓库链接")
    stars: int = Field(default=0, description="stargazers_count")
    forks: int = Field(default=0, description="forks_count")
    watchers: int = Field(default=0, description="subscribers_count（真正 Watch 该仓库的人数）")
    open_issues: int = Field(default=0, description="open_issues_count（含未关闭的 PR）")
    topics: list[str] = Field(default_factory=list, description="仓库 topics")
    language: str = Field(default="", description="主要语言")
    license: str = Field(default="", description="许可证 SPDX 标识（如 MIT）")
    default_branch: str = Field(default="", description="默认分支")
    archived: bool = Field(default=False, description="是否已归档")
    created_at: str = Field(default="", description="创建时间")
    updated_at: str = Field(default="", description="最近更新时间")
    pushed_at: str = Field(default="", description="最近 push 时间")
    release: Optional[ReleaseInfo] = Field(default=None, description="最新 release 及资产下载数；无 release 时为 None")
    release_error: str = Field(default="", description="最新 release 获取失败时的原因（仓库信息本身仍 ok=True）")
    note: str = Field(default=REPO_NOTE, description="口径说明")


def _parse_release(rel: Any) -> ReleaseInfo:
    assets = []
    total = 0
    rows = rel.get("assets") if isinstance(rel, dict) else None
    if isinstance(rows, list):
        for a in rows:
            if not isinstance(a, dict):
                continue
            dc = _as_int(a.get("download_count"))
            total += dc
            assets.append(ReleaseAsset(
                name=str(a.get("name", "") or ""),
                download_count=dc,
                size=_as_int(a.get("size")),
            ))
    return ReleaseInfo(
        tag_name=str(rel.get("tag_name", "") or ""),
        name=str(rel.get("name") or ""),
        published_at=str(rel.get("published_at") or ""),
        html_url=str(rel.get("html_url") or ""),
        assets=assets,
        assets_downloads=total,
    )


@mcp.tool()
def github_repo(repo: str) -> RepoInfoResult:
    """GitHub 仓库基础信息：stars / forks / watchers / open issues / description / topics，
    外加最新 release 及资产下载数（没有 release 时 release=None）。

    Args:
        repo: owner/name，例如 Amano-Tooko/cae-lanes。
    需要环境变量 GITHUB_TOKEN。watchers 取 subscribers_count（真正 Watch 的人数）。
    """
    bad = _check_repo(repo)
    if bad:
        return RepoInfoResult(ok=False, message=bad)
    repo = repo.strip()
    token = _github_token()
    if not token:
        return RepoInfoResult(ok=False, repo=repo, message=GITHUB_TOKEN_HINT)
    base = _github_repo_path(repo)
    try:
        data = _github_get(base, token)
    except _HttpError as e:
        return RepoInfoResult(ok=False, repo=repo, message=_github_http_message(e))
    except _NetworkError as e:
        return RepoInfoResult(ok=False, repo=repo, message=str(e))
    if not isinstance(data, dict):
        return RepoInfoResult(ok=False, repo=repo, message="GitHub 仓库接口返回了无法解析的响应。")

    lic = data.get("license")
    lic_id = str(lic.get("spdx_id") or "") if isinstance(lic, dict) else ""
    topics = [str(t) for t in (data.get("topics") or []) if isinstance(t, (str, int, float))] if isinstance(data.get("topics"), list) else []

    release: Optional[ReleaseInfo] = None
    release_error = ""
    try:
        rel = _github_get(base + "/releases/latest", token)
        if isinstance(rel, dict):
            release = _parse_release(rel)
    except _HttpError as e:
        if e.status == 404:
            # 仓库没有已发布的 release：不是错误
            release_error = ""
        else:
            release_error = "最新 release 获取失败：" + _github_http_message(e)
    except _NetworkError as e:
        release_error = "最新 release 获取失败：%s" % e

    if release is not None:
        message = "已获取仓库信息与最新 release。"
    elif release_error:
        message = "仓库信息已获取，但最新 release 获取失败（见 release_error）。"
    else:
        message = "已获取仓库信息；该仓库没有已发布的 release。"

    return RepoInfoResult(
        ok=True,
        message=message,
        repo=repo,
        description=str(data.get("description") or ""),
        html_url=str(data.get("html_url") or ""),
        stars=_as_int(data.get("stargazers_count")),
        forks=_as_int(data.get("forks_count")),
        watchers=_as_int(data.get("subscribers_count")),
        open_issues=_as_int(data.get("open_issues_count")),
        topics=topics,
        language=str(data.get("language") or ""),
        license=lic_id,
        default_branch=str(data.get("default_branch") or ""),
        archived=bool(data.get("archived")),
        created_at=str(data.get("created_at") or ""),
        updated_at=str(data.get("updated_at") or ""),
        pushed_at=str(data.get("pushed_at") or ""),
        release=release,
        release_error=release_error,
    )


# ── npm ────────────────────────────────────────────────────────────
_NPM_PERIODS = ("last-day", "last-week", "last-month")
_PYPI_PERIOD_KEYS = {"last-day": "last_day", "last-week": "last_week", "last-month": "last_month"}


class NpmDownloadsResult(BaseModel):
    ok: bool = Field(default=True, description="True=成功；False=失败，见 message")
    message: str = Field(default="", description="失败原因或提示")
    package: str = Field(default="", description="npm 包名")
    period: str = Field(default="", description="last-day / last-week / last-month")
    downloads: Optional[int] = Field(default=None, description="该周期下载量")
    start: str = Field(default="", description="统计起始日期（YYYY-MM-DD）")
    end: str = Field(default="", description="统计结束日期（YYYY-MM-DD）")
    note: str = Field(default=NPM_NOTE, description="口径说明")


class NpmDailyPoint(BaseModel):
    day: str = Field(default="", description="日期（YYYY-MM-DD）")
    downloads: int = Field(default=0, description="当日下载量")


class NpmDailyResult(BaseModel):
    ok: bool = Field(default=True, description="True=成功；False=失败，见 message")
    message: str = Field(default="", description="失败原因或提示")
    package: str = Field(default="", description="npm 包名")
    days: int = Field(default=0, description="请求的天数")
    start: str = Field(default="", description="统计起始日期")
    end: str = Field(default="", description="统计结束日期")
    total: int = Field(default=0, description="序列内下载量合计")
    daily: list[NpmDailyPoint] = Field(default_factory=list, description="每日下载量，旧→新")
    note: str = Field(default=NPM_NOTE, description="口径说明")


@mcp.tool()
def npm_downloads(pkg: str, period: str = "last-week") -> NpmDownloadsResult:
    """npm 包下载量汇总：返回 downloads 与日期范围。

    Args:
        pkg: npm 包名，例如 dsh-quest-service 或 @scope/name。
        period: last-day / last-week / last-month，默认 last-week。
    数据来自 api.npmjs.org；计数包含 CI、镜像与自动抓取，不代表真实用户数。
    """
    bad = _check_npm_pkg(pkg)
    if bad:
        return NpmDownloadsResult(ok=False, package=str(pkg or ""), period=str(period or ""), message=bad)
    s = pkg.strip()
    if period not in _NPM_PERIODS:
        return NpmDownloadsResult(ok=False, package=s, period=str(period or ""),
                                  message="period 只能是 last-day / last-week / last-month。")
    url = _NPM_API + "/downloads/point/" + period + "/" + _quote_npm(s)
    try:
        data = _json_get(url)
    except _HttpError as e:
        return NpmDownloadsResult(ok=False, package=s, period=period, message=_npm_http_message(e))
    except _NetworkError as e:
        return NpmDownloadsResult(ok=False, package=s, period=period, message=str(e))
    if not isinstance(data, dict):
        return NpmDownloadsResult(ok=False, package=s, period=period, message="npm 返回了无法解析的响应。")
    return NpmDownloadsResult(
        ok=True,
        message="已获取 npm 下载量。",
        package=str(data.get("package") or s),
        period=period,
        downloads=_as_int(data.get("downloads")),
        start=str(data.get("start") or ""),
        end=str(data.get("end") or ""),
    )


@mcp.tool()
def npm_daily(pkg: str, days: int = 14) -> NpmDailyResult:
    """npm 包最近 days 天的每日下载量序列（含合计）。

    Args:
        pkg: npm 包名，例如 dsh-quest-service。
        days: 1..365 的整数，默认 14。日期窗口以 UTC 昨天为最后一天（npm 下载统计约 T+1）。
    数据来自 api.npmjs.org；计数包含 CI、镜像与自动抓取。
    """
    bad = _check_npm_pkg(pkg)
    if bad:
        return NpmDailyResult(ok=False, package=str(pkg or ""), message=bad)
    s = pkg.strip()
    if isinstance(days, bool) or not isinstance(days, int) or days < 1 or days > 365:
        return NpmDailyResult(ok=False, package=s, message="days 必须是 1 到 365 之间的整数。")
    end = (datetime.now(timezone.utc) - timedelta(days=1)).date()
    start = end - timedelta(days=days - 1)
    url = (_NPM_API + "/downloads/range/" + start.isoformat() + ":" + end.isoformat()
           + "/" + _quote_npm(s))
    try:
        data = _json_get(url)
    except _HttpError as e:
        return NpmDailyResult(ok=False, package=s, days=days, message=_npm_http_message(e))
    except _NetworkError as e:
        return NpmDailyResult(ok=False, package=s, days=days, message=str(e))
    if not isinstance(data, dict) or not isinstance(data.get("downloads"), list):
        return NpmDailyResult(ok=False, package=s, days=days, message="npm 返回了无法解析的每日序列。")
    daily = []
    total = 0
    for it in data.get("downloads"):
        if not isinstance(it, dict):
            continue
        d = _as_int(it.get("downloads"))
        total += d
        daily.append(NpmDailyPoint(day=str(it.get("day") or ""), downloads=d))
    return NpmDailyResult(
        ok=True,
        message="已获取 npm 每日下载量。",
        package=str(data.get("package") or s),
        days=days,
        start=str(data.get("start") or start.isoformat()),
        end=str(data.get("end") or end.isoformat()),
        total=total,
        daily=daily,
    )


# ── PyPI (pypistats.org) ───────────────────────────────────────────
class PyPIDailyPoint(BaseModel):
    date: str = Field(default="", description="日期（YYYY-MM-DD）")
    with_mirrors: int = Field(default=0, description="含镜像的下载量（with_mirrors）")
    without_mirrors: int = Field(default=0, description="剔除镜像后的下载量（without_mirrors）")


class PyPIDownloadsResult(BaseModel):
    ok: bool = Field(default=True, description="True=成功；False=失败，见 message")
    message: str = Field(default="", description="失败原因或提示")
    package: str = Field(default="", description="PyPI 包名")
    period: str = Field(default="", description="last-day / last-week / last-month（决定 period_downloads 取 recent 的哪一项）")
    period_downloads: Optional[int] = Field(default=None, description="recent 中对应 period 的下载量")
    last_day: Optional[int] = Field(default=None, description="recent.last_day")
    last_week: Optional[int] = Field(default=None, description="recent.last_week")
    last_month: Optional[int] = Field(default=None, description="recent.last_month")
    daily: list[PyPIDailyPoint] = Field(default_factory=list, description="每日下载量（with_mirrors / without_mirrors），旧→新")
    daily_start: str = Field(default="", description="每日序列起始日期")
    daily_end: str = Field(default="", description="每日序列结束日期")
    note: str = Field(default=PYPI_NOTE, description="口径说明")


def _pypi_overall_rows(payload: Any) -> list:
    rows = payload.get("data") if isinstance(payload, dict) else None
    return rows if isinstance(rows, list) else []


@mcp.tool()
def pypi_downloads(pkg: str, period: str = "last-week") -> PyPIDownloadsResult:
    """PyPI 包下载量：recent（last_day / last_week / last_month 三项）+ 每日数据
    （同时给 with_mirrors 与 without_mirrors）。

    Args:
        pkg: PyPI 包名，例如 cae-lanes。
        period: last-day / last-week / last-month，默认 last-week；决定 period_downloads 取哪一项。
    数据来自 pypistats.org；计数包含镜像与自动抓取。
    """
    bad = _check_pypi_pkg(pkg)
    if bad:
        return PyPIDownloadsResult(ok=False, package=str(pkg or ""), period=str(period or ""), message=bad)
    s = pkg.strip()
    if period not in _PYPI_PERIOD_KEYS:
        return PyPIDownloadsResult(ok=False, package=s, period=str(period or ""),
                                   message="period 只能是 last-day / last-week / last-month。")
    base = _PYPI_STATS_API + "/packages/" + urllib.parse.quote(s, safe="")
    try:
        recent = _json_get(base + "/recent")
        with_m = _json_get(base + "/overall?mirrors=true")
        without_m = _json_get(base + "/overall?mirrors=false")
    except _HttpError as e:
        return PyPIDownloadsResult(ok=False, package=s, period=period, message=_pypi_http_message(e))
    except _NetworkError as e:
        return PyPIDownloadsResult(ok=False, package=s, period=period, message=str(e))

    data = recent.get("data") if isinstance(recent, dict) else None
    if not isinstance(data, dict):
        return PyPIDownloadsResult(ok=False, package=s, period=period, message="pypistats recent 返回了无法解析的响应。")

    by_date: dict = {}
    for payload in (with_m, without_m):
        for it in _pypi_overall_rows(payload):
            if not isinstance(it, dict):
                continue
            date = str(it.get("date") or "")
            if not date:
                continue
            cat = str(it.get("category") or "")
            if cat not in ("with_mirrors", "without_mirrors"):
                continue
            by_date.setdefault(date, {})[cat] = _as_int(it.get("downloads"))
    daily = [
        PyPIDailyPoint(date=d, with_mirrors=v.get("with_mirrors", 0), without_mirrors=v.get("without_mirrors", 0))
        for d, v in sorted(by_date.items())
    ]
    # 上限保护：pypistats 当前 overall 只回最近几天；若将来回全量历史，只保留最近 60 天防返回体过大
    daily = daily[-60:]

    counts = {}
    for key in ("last_day", "last_week", "last_month"):
        val = data.get(key)
        counts[key] = _as_int(val) if val is not None else None
    period_key = _PYPI_PERIOD_KEYS[period]
    message = "已获取 PyPI 下载量。"
    if not daily:
        message = "已获取 PyPI recent；pypistats overall 暂无每日数据（新包或数据源未更新）。"
    return PyPIDownloadsResult(
        ok=True,
        message=message,
        package=str(recent.get("package") or s),
        period=period,
        period_downloads=counts.get(period_key),
        last_day=counts.get("last_day"),
        last_week=counts.get("last_week"),
        last_month=counts.get("last_month"),
        daily=daily,
        daily_start=daily[0].date if daily else "",
        daily_end=daily[-1].date if daily else "",
    )


# ── snapshot ───────────────────────────────────────────────────────
class GitHubSnapshot(BaseModel):
    repo: str = Field(default="", description="owner/name")
    repo_info: RepoInfoResult = Field(description="仓库基础信息 + 最新 release")
    traffic: TrafficResult = Field(description="最近 14 天 Traffic")


class NpmSnapshot(BaseModel):
    package: str = Field(default="", description="npm 包名")
    downloads: NpmDownloadsResult = Field(description="last-week 汇总")
    daily: NpmDailyResult = Field(description="最近 14 天每日序列")


class SnapshotResult(BaseModel):
    ok: bool = Field(default=True, description="True=全部子项成功；False=至少一项失败（见 failures 与 message）")
    message: str = Field(default="", description="总体提示；失败时列出失败子项")
    generated_at: str = Field(default="", description="生成时间（UTC ISO8601）")
    github: list[GitHubSnapshot] = Field(default_factory=list, description="默认监控的 GitHub 仓库")
    npm: list[NpmSnapshot] = Field(default_factory=list, description="默认监控的 npm 包")
    pypi: list[PyPIDownloadsResult] = Field(default_factory=list, description="默认监控的 PyPI 包")
    failures: int = Field(default=0, description="失败子项个数（各自子项里 ok=False）")
    note: str = Field(default=SNAPSHOT_NOTE, description="口径/请求量说明")


@mcp.tool()
def snapshot() -> SnapshotResult:
    """一次性汇总默认监控的全部项目（默认清单可配置：环境变量 DEVSTATS_TARGETS 或 ~/.devstats-mcp.json：
    {"repos":["owner/repo"],"npm":["pkg"],"pypi":["pkg"]}）：
    - GitHub：Amano-Tooko/cae-lanes、dsh-quest、paper-fetch-mcp、gemini-ip-checker（每个给 traffic + 仓库信息/最新 release）
    - npm：dsh-quest-service（last-week 汇总 + 最近 14 天每日）
    - PyPI：cae-lanes、paper-fetch-mcp（recent + 每日 with_mirrors / without_mirrors）

    子项独立容错：某项失败只影响该项（子项 ok=False + message）；全部成功时 ok=True，
    有失败时 failures>0 且总体 ok=False。单次约 24 个 GitHub API 请求，60 秒缓存合并重复调用。
    """
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    failures = 0
    fail_names = []
    repos, npm_pkgs, pypi_pkgs = _load_targets()

    gh = []
    for repo in repos:
        traffic = github_traffic(repo)
        info = github_repo(repo)
        if not traffic.ok:
            failures += 1
            fail_names.append("github:%s:traffic" % repo)
        if not info.ok:
            failures += 1
            fail_names.append("github:%s:repo" % repo)
        gh.append(GitHubSnapshot(repo=repo, repo_info=info, traffic=traffic))

    npm_list = []
    for pkg in npm_pkgs:
        downloads = npm_downloads(pkg, "last-week")
        daily = npm_daily(pkg, 14)
        if not downloads.ok:
            failures += 1
            fail_names.append("npm:%s:downloads" % pkg)
        if not daily.ok:
            failures += 1
            fail_names.append("npm:%s:daily" % pkg)
        npm_list.append(NpmSnapshot(package=pkg, downloads=downloads, daily=daily))

    pypi_list = []
    for pkg in pypi_pkgs:
        res = pypi_downloads(pkg, "last-week")
        if not res.ok:
            failures += 1
            fail_names.append("pypi:%s" % pkg)
        pypi_list.append(res)

    if failures == 0:
        message = "全部数据源获取成功。"
    else:
        message = "部分数据源失败（%d 项：%s）。详见对应子项的 message。" % (failures, "、".join(fail_names))
    return SnapshotResult(
        ok=failures == 0,
        message=message,
        generated_at=generated,
        github=gh,
        npm=npm_list,
        pypi=pypi_list,
        failures=failures,
    )


_HELP = """devstats-mcp —— 开源项目实时数据 MCP server（GitHub traffic / npm / PyPI）+ 本地 Web 仪表盘

用法：
  devstats-mcp                 启动 MCP stdio server（MCP 客户端默认方式）
  devstats-mcp web [选项]      启动本地 Web 仪表盘（默认 http://127.0.0.1:8787/）
  devstats-mcp report [选项]   生成单文件静态 HTML 报告
  devstats-mcp --version       显示版本
  devstats-mcp --help          显示本帮助

web 选项：    --host 127.0.0.1   --port 8787   --no-open
report 选项： --out devstats-report.html

环境变量：GITHUB_TOKEN（GitHub 工具 / traffic / repo 信息所需；npm / PyPI 不需要）
"""


def main(argv=None) -> None:
    """入口：无参数 = MCP stdio server；web / report 子命令用于浏览器查看数据。"""
    args = list(sys.argv[1:] if argv is None else argv)
    if args:
        head = args[0]
        if head in ("-h", "--help"):
            print(_HELP)
            return
        if head in ("-V", "--version"):
            print("devstats-mcp " + __version__)
            return
        if head == "web":
            from .web import cmd_web
            raise SystemExit(cmd_web(args[1:]))
        if head == "report":
            from .web import cmd_report
            raise SystemExit(cmd_report(args[1:]))
        print("未知子命令或参数: %s\n" % head, file=sys.stderr)
        print(_HELP, file=sys.stderr)
        raise SystemExit(2)
    mcp.run()


if __name__ == "__main__":
    main()
