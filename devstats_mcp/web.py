# -*- coding: utf-8 -*-
"""devstats-mcp 的本地 Web 仪表盘与静态报告（只用标准库，零额外依赖）。

命令行（由 devstats_mcp.server:main 分发）：
    devstats-mcp web [--host 127.0.0.1] [--port 8787] [--no-open]
    devstats-mcp report [--out devstats-report.html]

Web 端点：
    GET /              仪表盘 HTML（内联 CSS/JS，无外部资源）
    GET /api/snapshot  与 MCP 工具 snapshot() 同源的 JSON（同一 60 秒缓存）
"""
import argparse
import json
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import server as _server

# ── 页面模板（CSS / JS / HTML）──────────────────────────────────────
_CSS = r"""
:root { --bg:#f3f5f9; --card:#ffffff; --text:#0f172a; --muted:#64748b; --border:#e2e8f0; --accent:#2563eb; --shadow:0 1px 2px rgba(15,23,42,.04),0 8px 24px rgba(15,23,42,.06); --radius:16px; }
* { box-sizing:border-box; }
html { -webkit-text-size-adjust:100%; }
body { margin:0; background:var(--bg); color:var(--text); font-family:ui-sans-serif,system-ui,-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif; line-height:1.55; }
.wrap { max-width:1180px; margin:0 auto; padding:0 20px; }
.top { background:linear-gradient(135deg,#0f172a 0%,#1e293b 55%,#1d4ed8 100%); color:#fff; padding:22px 0 26px; }
.headrow { display:flex; flex-wrap:wrap; gap:16px; justify-content:space-between; align-items:center; }
.brand { display:flex; align-items:center; gap:14px; }
.logo { width:46px; height:46px; border-radius:13px; background:rgba(255,255,255,.12); display:grid; place-items:center; font-size:24px; }
h1 { margin:0; font-size:22px; letter-spacing:.2px; }
h1 .ver { font-size:12px; font-weight:500; opacity:.7; margin-left:6px; }
.sub { margin:2px 0 0; font-size:13px; opacity:.78; }
.actions { display:flex; align-items:center; gap:12px; flex-wrap:wrap; font-size:13px; }
.stamp { opacity:.75; }
.btn { cursor:pointer; border:0; border-radius:10px; padding:8px 14px; font-size:13px; font-weight:600; }
.btn.primary { background:#fff; color:#0f172a; }
.btn:disabled { opacity:.5; cursor:default; }
.auto { display:inline-flex; align-items:center; gap:6px; opacity:.9; cursor:pointer; }
main { padding-top:20px; padding-bottom:8px; }
.loading { color:var(--muted); padding:40px 0; text-align:center; }
h2.sec { font-size:15px; letter-spacing:.3px; margin:26px 0 12px; color:#334155; display:flex; align-items:center; gap:8px; }
h2.sec::after { content:""; flex:1; height:1px; background:var(--border); }
.grid { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:16px; }
@media (max-width:900px) { .grid { grid-template-columns:1fr; } }
.card { background:var(--card); border:1px solid var(--border); border-radius:var(--radius); box-shadow:var(--shadow); padding:18px 18px 16px; min-width:0; }
.cardhead { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
.repo { font-weight:700; font-size:15px; color:var(--text); text-decoration:none; }
a.repo:hover { color:var(--accent); text-decoration:underline; }
.desc { margin:6px 0 10px; color:#334155; font-size:13.5px; }
.stats { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:8px; margin:10px 0 12px; }
.stats .s { background:#f8fafc; border:1px solid var(--border); border-radius:12px; padding:8px 10px; min-width:0; }
.stats .l { font-size:11px; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.stats .v { font-size:18px; font-weight:700; letter-spacing:-.2px; font-variant-numeric:tabular-nums; }
.stats.two { grid-template-columns:repeat(2,minmax(0,1fr)); }
.stats.two .v { font-size:15px; }
.note { font-size:11.5px; color:var(--muted); margin:8px 0 0; }
.meta { font-size:12.5px; color:#475569; margin:6px 0 0; }
.warnline { font-size:12px; color:#b45309; margin:6px 0 0; }
.err { margin:8px 0; padding:8px 10px; background:#fef2f2; border:1px solid #fecaca; color:#b91c1c; border-radius:10px; font-size:12.5px; white-space:pre-wrap; word-break:break-word; }
.banner { margin:0 0 6px; padding:10px 14px; border-radius:12px; font-size:13px; }
.banner.warn { background:#fffbeb; border:1px solid #fde68a; color:#92400e; }
.banner.ok { background:#ecfdf5; border:1px solid #a7f3d0; color:#065f46; }
.chart-title { font-size:12px; color:#475569; margin:12px 0 2px; font-weight:600; }
svg.chart { width:100%; height:auto; display:block; }
svg.chart .axis { font-size:10px; fill:#94a3b8; }
table.mini { width:100%; border-collapse:collapse; margin-top:8px; font-size:12px; }
table.mini th { text-align:left; color:var(--muted); font-weight:600; padding:4px 6px; border-bottom:1px solid var(--border); }
table.mini td { padding:4px 6px; border-bottom:1px dashed #eef2f7; word-break:break-all; }
table.mini td.num, table.mini th.num { text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }
.topics { display:flex; flex-wrap:wrap; gap:6px; margin-top:8px; }
.tag { font-size:11px; background:#eef2ff; color:#3730a3; border-radius:999px; padding:2px 8px; }
.foot { color:var(--muted); font-size:11.5px; padding-bottom:30px; }
.foot-note { margin:16px 0 0; }
""".strip()

_JS = r"""
(function () {
  "use strict";
  var app = document.getElementById("app");
  var stamp = document.getElementById("stamp");
  var refreshBtn = document.getElementById("refresh");
  var autoBox = document.getElementById("auto");
  var timer = null;

  function fmt(n) {
    if (n === null || n === undefined || n === "") return "—";
    var x = Number(n);
    if (!isFinite(x)) return String(n);
    return x.toLocaleString("en-US");
  }

  function el(tag, attrs) {
    var n = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        var v = attrs[k];
        if (v === null || v === undefined || v === false) return;
        if (k === "class") n.className = v;
        else if (k === "text") n.textContent = v;
        else n.setAttribute(k, v);
      });
    }
    for (var i = 2; i < arguments.length; i++) {
      var kid = arguments[i];
      if (kid === null || kid === undefined || kid === false) continue;
      n.appendChild(kid.nodeType ? kid : document.createTextNode(String(kid)));
    }
    return n;
  }

  var NS = "http://www.w3.org/2000/svg";
  function svgEl(tag, attrs) {
    var n = document.createElementNS(NS, tag);
    if (attrs) Object.keys(attrs).forEach(function (k) { n.setAttribute(k, attrs[k]); });
    return n;
  }

  function barChart(points, opts) {
    var H = (opts && opts.height) || 128;
    var W = 560;
    var padBottom = 22, padTop = 14, padLeft = 4, padRight = 4;
    var svg = svgEl("svg", {viewBox: "0 0 " + W + " " + H, "class": "chart", role: "img"});
    points = points || [];
    if (!points.length) {
      var nt = svgEl("text", {x: W / 2, y: H / 2, "text-anchor": "middle", "class": "axis"});
      nt.textContent = "暂无每日数据";
      svg.appendChild(nt);
      return svg;
    }
    var max = 1;
    points.forEach(function (p) { var v = Number(p.value) || 0; if (v > max) max = v; });
    var n = points.length;
    var bw = (W - padLeft - padRight) / n;
    var barW = Math.max(3, Math.min(44, bw * 0.66));
    var color = (opts && opts.color) || "#2563eb";
    points.forEach(function (p, i) {
      var v = Math.max(0, Number(p.value) || 0);
      var h = (H - padBottom - padTop) * v / max;
      var x = padLeft + i * bw + (bw - barW) / 2;
      var y = H - padBottom - h;
      var r = svgEl("rect", {x: x.toFixed(2), y: y.toFixed(2), width: barW.toFixed(2), height: Math.max(h, 0.5).toFixed(2), rx: "3", fill: color, opacity: "0.88"});
      var t = svgEl("title"); t.textContent = p.label + "：" + fmt(p.value);
      r.appendChild(t);
      svg.appendChild(r);
      var every = Math.ceil(n / 7);
      if (i % every === 0 || i === n - 1) {
        var tx = svgEl("text", {x: (padLeft + i * bw + bw / 2).toFixed(1), y: H - 5, "text-anchor": "middle", "class": "axis"});
        tx.textContent = p.label;
        svg.appendChild(tx);
      }
    });
    var mt = svgEl("text", {x: W - 2, y: 11, "text-anchor": "end", "class": "axis"});
    mt.textContent = "峰值 " + fmt(max);
    svg.appendChild(mt);
    return svg;
  }

  function stat(label, value) {
    return el("div", {class: "s"}, el("div", {class: "l", text: label}), el("div", {class: "v", text: value}));
  }

  function miniTable(headers, rows, numFrom) {
    var thead = el("tr", null);
    headers.forEach(function (h, i) { thead.appendChild(el("th", {class: i >= numFrom ? "num" : "", text: h})); });
    var tb = el("tbody", null);
    rows.forEach(function (r) {
      var tr = el("tr", null);
      r.forEach(function (c, i) { tr.appendChild(el("td", {class: i >= numFrom ? "num" : "", text: c})); });
      tb.appendChild(tr);
    });
    return el("table", {class: "mini"}, el("thead", null, thead), tb);
  }

  function githubCard(g) {
    var info = g.repo_info || {};
    var tr = g.traffic || {};
    var card = el("article", {class: "card"});
    var head = el("div", {class: "cardhead"});
    head.appendChild(el("a", {class: "repo", href: info.html_url || ("https://github.com/" + g.repo), target: "_blank", rel: "noopener", text: g.repo}));
    if (info.archived) head.appendChild(el("span", {class: "tag", text: "已归档"}));
    card.appendChild(head);
    if (info.description) card.appendChild(el("p", {class: "desc", text: info.description}));
    if (!info.ok) {
      card.appendChild(el("div", {class: "err", text: info.message || "仓库信息获取失败"}));
    } else {
      var s = el("div", {class: "stats"});
      s.appendChild(stat("⭐ Stars", fmt(info.stars)));
      s.appendChild(stat("🍴 Forks", fmt(info.forks)));
      s.appendChild(stat("👁 Watchers", fmt(info.watchers)));
      s.appendChild(stat("📌 Open Issues", fmt(info.open_issues)));
      card.appendChild(s);
      if (info.release) {
        var rel = info.release;
        card.appendChild(el("p", {class: "meta", text: "最新 release " + (rel.tag_name || rel.name || "?") + " · 资产下载合计 " + fmt(rel.assets_downloads) + (rel.published_at ? " · " + String(rel.published_at).slice(0, 10) : "")}));
        if (rel.assets && rel.assets.length) {
          card.appendChild(miniTable(["资产", "下载数"], rel.assets.slice(0, 8).map(function (a) { return [a.name, fmt(a.download_count)]; }), 1));
        }
      } else if (info.release_error) {
        card.appendChild(el("p", {class: "warnline", text: info.release_error}));
      }
      if (info.topics && info.topics.length) {
        var topics = el("div", {class: "topics"});
        info.topics.forEach(function (t) { topics.appendChild(el("span", {class: "tag", text: t})); });
        card.appendChild(topics);
      }
    }
    if (!tr.ok) {
      card.appendChild(el("div", {class: "err", text: tr.message || "GitHub Traffic 获取失败"}));
    } else {
      var ts = el("div", {class: "stats"});
      ts.appendChild(stat("👀 Views · 14天", fmt(tr.views_total)));
      ts.appendChild(stat("👤 去重访客", fmt(tr.views_uniques)));
      ts.appendChild(stat("📥 Clones · 14天", fmt(tr.clones_total)));
      ts.appendChild(stat("🧬 去重克隆者", fmt(tr.clones_uniques)));
      card.appendChild(ts);
      card.appendChild(el("div", {class: "chart-title", text: "Views 每日"}));
      card.appendChild(barChart((tr.views_daily || []).map(function (d) { return {label: String(d.timestamp || "").slice(5, 10), value: d.count}; }), {color: "#2563eb"}));
      card.appendChild(el("div", {class: "chart-title", text: "Clones 每日"}));
      card.appendChild(barChart((tr.clones_daily || []).map(function (d) { return {label: String(d.timestamp || "").slice(5, 10), value: d.count}; }), {color: "#16a34a"}));
      if (tr.popular_paths && tr.popular_paths.length) {
        card.appendChild(el("div", {class: "chart-title", text: "热门路径 popular paths"}));
        card.appendChild(miniTable(["路径", "访问", "去重"], tr.popular_paths.slice(0, 6).map(function (p) { return [p.path, fmt(p.count), fmt(p.uniques)]; }), 1));
      }
      if (tr.referrers && tr.referrers.length) {
        card.appendChild(el("div", {class: "chart-title", text: "来源 referrers"}));
        card.appendChild(miniTable(["来源", "访问", "去重"], tr.referrers.slice(0, 6).map(function (p) { return [p.referrer, fmt(p.count), fmt(p.uniques)]; }), 1));
      }
      card.appendChild(el("p", {class: "note", text: tr.note || ""}));
    }
    return card;
  }

  function npmCard(n) {
    var d = n.downloads || {};
    var daily = n.daily || {};
    var card = el("article", {class: "card"});
    card.appendChild(el("div", {class: "cardhead"}, el("span", {class: "repo", text: "📦 " + n.package})));
    if (!d.ok) {
      card.appendChild(el("div", {class: "err", text: d.message || "npm 汇总获取失败"}));
    } else {
      var s = el("div", {class: "stats two"});
      s.appendChild(stat("Last week 下载", fmt(d.downloads)));
      s.appendChild(stat("统计区间", (d.start || "?") + " ~ " + (d.end || "?")));
      card.appendChild(s);
    }
    if (daily.ok) {
      card.appendChild(el("div", {class: "chart-title", text: "每日下载量（最近 " + daily.days + " 天，合计 " + fmt(daily.total) + "）"}));
      card.appendChild(barChart((daily.daily || []).map(function (p) { return {label: String(p.day || "").slice(5), value: p.downloads}; }), {color: "#cb3837"}));
    } else {
      card.appendChild(el("div", {class: "err", text: daily.message || "npm 每日序列获取失败"}));
    }
    if (d.note) card.appendChild(el("p", {class: "note", text: d.note}));
    return card;
  }

  function pypiCard(p) {
    var card = el("article", {class: "card"});
    card.appendChild(el("div", {class: "cardhead"}, el("span", {class: "repo", text: "🐍 " + p.package})));
    if (!p.ok) {
      card.appendChild(el("div", {class: "err", text: p.message || "pypistats 获取失败"}));
      return card;
    }
    var s = el("div", {class: "stats"});
    s.appendChild(stat("Last day", fmt(p.last_day)));
    s.appendChild(stat("Last week", fmt(p.last_week)));
    s.appendChild(stat("Last month", fmt(p.last_month)));
    card.appendChild(s);
    if (p.daily && p.daily.length) {
      card.appendChild(el("div", {class: "chart-title", text: "with_mirrors 每日（含镜像）"}));
      card.appendChild(barChart(p.daily.map(function (d) { return {label: String(d.date || "").slice(5), value: d.with_mirrors}; }), {color: "#3775a9"}));
      card.appendChild(el("div", {class: "chart-title", text: "without_mirrors 每日（剔除镜像）"}));
      card.appendChild(barChart(p.daily.map(function (d) { return {label: String(d.date || "").slice(5), value: d.without_mirrors}; }), {color: "#38bdf8"}));
      card.appendChild(el("p", {class: "note", text: "每日序列覆盖 " + (p.daily_start || "?") + " ~ " + (p.daily_end || "?") + "。" + (p.note || "")}));
    } else {
      card.appendChild(el("p", {class: "note", text: p.message || "暂无每日数据"}));
    }
    return card;
  }

  function section(title, cards) {
    var wrap = el("section", null);
    wrap.appendChild(el("h2", {class: "sec", text: title}));
    var grid = el("div", {class: "grid"});
    cards.forEach(function (c) { grid.appendChild(c); });
    wrap.appendChild(grid);
    return wrap;
  }

  function render(data) {
    app.textContent = "";
    if (!data) { app.appendChild(el("div", {class: "loading", text: "没有数据"})); return; }
    stamp.textContent = "更新于 " + (data.generated_at || "?");
    if (data.ok) {
      app.appendChild(el("div", {class: "banner ok", text: "✅ 全部数据源获取成功"}));
    } else {
      app.appendChild(el("div", {class: "banner warn", text: "⚠️ " + (data.message || "部分数据源失败")}));
    }
    app.appendChild(section("GitHub 仓库 · 基础信息 + 最近 14 天 Traffic", (data.github || []).map(githubCard)));
    app.appendChild(section("npm 下载量", (data.npm || []).map(npmCard)));
    app.appendChild(section("PyPI 下载量", (data.pypi || []).map(pypiCard)));
    if (data.note) app.appendChild(el("p", {class: "note foot-note", text: data.note}));
  }

  function setAuto(on) {
    if (timer) { clearInterval(timer); timer = null; }
    if (on) timer = setInterval(function () { load(); }, 60000);
  }

  function load() {
    refreshBtn.disabled = true;
    fetch("/api/snapshot", {cache: "no-store"}).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    }).then(function (data) {
      render(data);
      var old = document.getElementById("loaderr");
      if (old) old.remove();
    }).catch(function (e) {
      var old = document.getElementById("loaderr");
      if (old) old.remove();
      var d = el("div", {class: "banner warn", id: "loaderr", text: "加载失败：" + e.message + "（可点右上角「刷新」重试）"});
      app.insertBefore(d, app.firstChild);
    }).then(function () {
      refreshBtn.disabled = false;
    });
  }

  var initialNode = document.getElementById("initial-data");
  var initial = null;
  try { initial = JSON.parse(initialNode.textContent); } catch (e) { initial = null; }
  if (initial) {
    // 静态报告：数据已内嵌，没有后端
    refreshBtn.disabled = true;
    refreshBtn.title = "静态报告不支持在线刷新";
    autoBox.checked = false;
    autoBox.disabled = true;
    render(initial);
  } else {
    refreshBtn.addEventListener("click", function () { load(); });
    autoBox.addEventListener("change", function () { setAuto(autoBox.checked); });
    load();
    setAuto(autoBox.checked);
  }
})();
""".strip()

_PAGE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>devstats · 开源项目数据面板</title>
<style>
__CSS__
</style>
</head>
<body>
<header class="top">
  <div class="wrap headrow">
    <div class="brand">
      <div class="logo">📊</div>
      <div>
        <h1>devstats <span class="ver">v__VERSION__</span></h1>
        <p class="sub">开源项目数据面板 · GitHub traffic / stars · npm &amp; PyPI downloads</p>
      </div>
    </div>
    <div class="actions">
      <span id="stamp" class="stamp"></span>
      <button id="refresh" class="btn primary" type="button">↻ 刷新</button>
      <label class="auto"><input id="auto" type="checkbox" checked> 每60秒自动刷新</label>
    </div>
  </div>
</header>
<main class="wrap" id="app"><div class="loading">加载数据中…</div></main>
<footer class="wrap foot">
  <p>数据来自 GitHub API / api.npmjs.org / pypistats.org；同一进程内缓存 60 秒。npm 与 PyPI 的计数包含 CI、镜像与自动抓取，不代表真实用户数。</p>
</footer>
<script id="initial-data" type="application/json">__DATA__</script>
<script>
__JS__
</script>
</body>
</html>
"""


# ── 渲染 ───────────────────────────────────────────────────────────
def page_html(data_json: str = "null") -> str:
    """组装页面；data_json 为要内嵌进 <script type="application/json"> 的 JSON 文本。"""
    safe = (data_json or "null").replace("</", "<\\/")
    return (_PAGE.replace("__CSS__", _CSS)
            .replace("__JS__", _JS)
            .replace("__VERSION__", _server.__version__)
            .replace("__DATA__", safe))


def static_report_html(result=None) -> str:
    """生成单文件静态报告：把 snapshot() 的结果内嵌进页面（不需要后端）。"""
    res = result if result is not None else _server.snapshot()
    return page_html(res.model_dump_json())


# ── HTTP 服务 ──────────────────────────────────────────────────────
class _Handler(BaseHTTPRequestHandler):
    server_version = "devstats-mcp/" + _server.__version__

    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802 (http.server naming)
        path = urllib.parse.urlparse(self.path).path
        try:
            if path in ("/", "/index.html"):
                self._send(200, page_html().encode("utf-8"), "text/html; charset=utf-8")
            elif path == "/api/snapshot":
                res = _server.snapshot()
                self._send(200, res.model_dump_json().encode("utf-8"), "application/json; charset=utf-8")
            elif path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
            else:
                self._send(404, b'{"ok": false, "message": "not found"}', "application/json; charset=utf-8")
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:  # 任何异常都不能杀死服务线程
            try:
                body = json.dumps({"ok": False, "message": str(e)[:300]}).encode("utf-8")
                self._send(500, body, "application/json; charset=utf-8")
            except Exception:
                pass

    def log_message(self, fmt, *args):
        return  # 静默访问日志


def make_server(host: str = "127.0.0.1", port: int = 8787) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer((host, port), _Handler)
    srv.daemon_threads = True
    return srv


def serve(host: str = "127.0.0.1", port: int = 8787, open_browser: bool = True) -> None:
    srv = make_server(host, port)
    real_host = host if host not in ("0.0.0.0", "::", "") else "127.0.0.1"
    url = "http://%s:%d/" % (real_host, srv.server_address[1])
    print("devstats-mcp web 仪表盘: " + url)
    print("按 Ctrl+C 停止。数据来自 snapshot()，同一进程内缓存 60 秒。")
    if host not in ("127.0.0.1", "localhost", "::1"):
        print("警告：绑定在 " + host + "，同一网络的其他机器也能访问该页面（页面会显示服务端的 GitHub 数据）。")
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        srv.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        srv.server_close()


# ── 命令行 ────────────────────────────────────────────────────────
def cmd_web(argv) -> int:
    p = argparse.ArgumentParser(prog="devstats-mcp web",
                                description="启动本地 Web 仪表盘（只读数据来自 snapshot()）。")
    p.add_argument("--host", default="127.0.0.1", help="监听地址，默认 127.0.0.1（仅本机）")
    p.add_argument("--port", type=int, default=8787, help="监听端口，默认 8787")
    p.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    a = p.parse_args(argv)
    if not (0 <= a.port <= 65535):
        p.error("port 必须在 0..65535 之间")
    serve(host=a.host, port=a.port, open_browser=not a.no_open)
    return 0


def cmd_report(argv) -> int:
    p = argparse.ArgumentParser(prog="devstats-mcp report",
                                description="生成单文件静态 HTML 报告（数据内嵌，无需服务端）。")
    p.add_argument("--out", default="devstats-report.html", help="输出文件路径，默认 devstats-report.html")
    a = p.parse_args(argv)
    res = _server.snapshot()
    out = Path(a.out).expanduser().resolve()
    if out.parent and not out.parent.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(static_report_html(res), encoding="utf-8")
    print("已生成静态报告: " + str(out))
    print("snapshot: ok=%s failures=%s %s" % (res.ok, res.failures, str(res.message)[:300]))
    if res.failures:
        print("提示：有子项失败（如缺少 GITHUB_TOKEN），报告中对应卡片会显示原因；npm / PyPI 不受影响。")
    return 0
