# -*- coding: utf-8 -*-
"""Web 仪表盘 / 静态报告 / CLI 分发的离线测试（unittest + mock，不联网）。"""
import io
import json
import os
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

from devstats_mcp import server, web


def _sample():
    return server.SnapshotResult(
        ok=True,
        message="全部数据源获取成功。",
        generated_at="2026-12-18T03:00:00Z",
        github=[server.GitHubSnapshot(
            repo="Amano-Tooko/cae-lanes",
            repo_info=server.RepoInfoResult(
                ok=True, repo="Amano-Tooko/cae-lanes", description="Lanes for CAE",
                html_url="https://github.com/Amano-Tooko/cae-lanes", stars=7, forks=2,
                watchers=3, open_issues=4, topics=["cae", "mcp"],
                release=server.ReleaseInfo(tag_name="v0.2.0", assets_downloads=15,
                                           assets=[server.ReleaseAsset(name="a.whl", download_count=15)])),
            traffic=server.TrafficResult(
                ok=True, repo="Amano-Tooko/cae-lanes", views_total=120, views_uniques=45,
                clones_total=9, clones_uniques=6,
                views_daily=[server.TrafficDay(timestamp="2026-12-04T00:00:00Z", count=20, uniques=10),
                             server.TrafficDay(timestamp="2026-12-05T00:00:00Z", count=100, uniques=35)],
                popular_paths=[server.PopularPath(path="/x", count=80, uniques=30)],
                referrers=[server.Referrer(referrer="github.com", count=50, uniques=20)])),
        ],
        npm=[server.NpmSnapshot(
            package="dsh-quest-service",
            downloads=server.NpmDownloadsResult(ok=True, package="dsh-quest-service", period="last-week",
                                                 downloads=508, start="2026-12-10", end="2026-12-16"),
            daily=server.NpmDailyResult(ok=True, package="dsh-quest-service", days=2, total=3,
                                         start="2026-12-15", end="2026-12-16",
                                         daily=[server.NpmDailyPoint(day="2026-12-15", downloads=1),
                                                server.NpmDailyPoint(day="2026-12-16", downloads=2)]))],
        pypi=[server.PyPIDownloadsResult(
            ok=True, package="cae-lanes", period="last-week", period_downloads=628,
            last_day=48, last_week=628, last_month=628,
            daily=[server.PyPIDailyPoint(date="2026-12-16", with_mirrors=711, without_mirrors=193),
                   server.PyPIDailyPoint(date="2026-12-17", with_mirrors=140, without_mirrors=48)],
            daily_start="2026-12-16", daily_end="2026-12-17")],
        failures=0,
    )


def _embedded(html):
    m = re.search(r'<script id="initial-data" type="application/json">(.*?)</script>', html, re.S)
    assert m, "initial-data block not found"
    return json.loads(m.group(1))


class WebPageTests(unittest.TestCase):
    def test_page_html_has_no_embedded_data(self):
        html = web.page_html()
        self.assertIn("devstats", html)
        self.assertIn('id="refresh"', html)
        self.assertIn("/api/snapshot", html)
        self.assertIsNone(_embedded(html))  # web 页面不内嵌数据，前端走 fetch
        self.assertIn("v" + server.__version__, html)

    def test_page_has_no_external_scripts(self):
        html = web.page_html()
        self.assertNotIn("<script src", html)
        self.assertNotIn("<link rel=\"stylesheet\"", html)

    def test_static_report_embeds_data(self):
        data = _sample()
        html = web.static_report_html(data)
        embedded = _embedded(html)
        self.assertEqual(embedded["generated_at"], "2026-12-18T03:00:00Z")
        self.assertEqual(embedded["github"][0]["repo_info"]["stars"], 7)
        self.assertEqual(embedded["github"][0]["traffic"]["views_daily"][1]["count"], 100)
        self.assertEqual(embedded["npm"][0]["downloads"]["downloads"], 508)
        self.assertEqual(embedded["pypi"][0]["daily"][0]["with_mirrors"], 711)
        self.assertTrue(embedded["ok"])

    def test_static_report_uses_snapshot_when_no_arg(self):
        with mock.patch.object(server, "snapshot", return_value=_sample()) as m:
            html = web.static_report_html()
        m.assert_called_once()
        self.assertEqual(_embedded(html)["github"][0]["repo"], "Amano-Tooko/cae-lanes")

    def test_script_breakout_is_escaped(self):
        bad = server.SnapshotResult(ok=False, generated_at="x", message="</script><script>alert(1)</script>")
        html = web.static_report_html(bad)
        self.assertNotIn("</script><script>alert(1)", html)
        self.assertIn("<\\/script>", html)
        self.assertEqual(_embedded(html)["message"], bad.message)

    def test_cmd_report_writes_file(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "sub", "report.html")
            with mock.patch.object(server, "snapshot", return_value=_sample()), \
                    mock.patch("sys.stdout", new_callable=io.StringIO):
                rc = web.cmd_report(["--out", out])
            self.assertEqual(rc, 0)
            self.assertTrue(os.path.exists(out))
            with open(out, encoding="utf-8") as fh:
                html = fh.read()
            self.assertEqual(_embedded(html)["pypi"][0]["last_week"], 628)


class WebServerTests(unittest.TestCase):
    def test_http_endpoints(self):
        with mock.patch.object(server, "snapshot", return_value=_sample()) as m:
            srv = web.make_server("127.0.0.1", 0)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
            t.start()
            try:
                with urllib.request.urlopen("http://127.0.0.1:%d/" % port, timeout=10) as r:
                    html = r.read().decode("utf-8")
                    self.assertEqual(r.status, 200)
                    self.assertIn("text/html", r.headers.get("Content-Type", ""))
                with urllib.request.urlopen("http://127.0.0.1:%d/api/snapshot" % port, timeout=10) as r:
                    body = r.read().decode("utf-8")
                    self.assertEqual(r.status, 200)
                    self.assertIn("application/json", r.headers.get("Content-Type", ""))
                data = json.loads(body)
                self.assertEqual(data["generated_at"], "2026-12-18T03:00:00Z")
                self.assertEqual(data["github"][0]["repo_info"]["stars"], 7)
                self.assertEqual(len(data["pypi"]), 1)
                self.assertTrue(m.called)
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen("http://127.0.0.1:%d/nope" % port, timeout=10)
                self.assertEqual(cm.exception.code, 404)
                cm.exception.close()
            finally:
                srv.shutdown()
                srv.server_close()
                t.join(timeout=5)
        self.assertIsNone(_embedded(html))

    def test_api_error_returns_500_json(self):
        with mock.patch.object(server, "snapshot", side_effect=RuntimeError("boom")):
            srv = web.make_server("127.0.0.1", 0)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
            t.start()
            try:
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen("http://127.0.0.1:%d/api/snapshot" % port, timeout=10)
                self.assertEqual(cm.exception.code, 500)
                body = json.loads(cm.exception.read().decode("utf-8"))
                self.assertFalse(body["ok"])
                self.assertIn("boom", body["message"])
                cm.exception.close()
            finally:
                srv.shutdown()
                srv.server_close()
                t.join(timeout=5)


class CliTests(unittest.TestCase):
    def test_version_flag(self):
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            server.main(["--version"])
        self.assertEqual(buf.getvalue().strip(), "devstats-mcp " + server.__version__)

    def test_help_flag(self):
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            server.main(["--help"])
        text = buf.getvalue()
        self.assertIn("devstats-mcp web", text)
        self.assertIn("report", text)

    def test_default_runs_mcp(self):
        with mock.patch.object(server.mcp, "run") as run:
            server.main([])
        run.assert_called_once_with()

    def test_web_subcommand_dispatch(self):
        with mock.patch.object(web, "cmd_web", return_value=0) as f:
            with self.assertRaises(SystemExit) as cm:
                server.main(["web", "--port", "8765", "--no-open"])
            self.assertEqual(cm.exception.code, 0)
        f.assert_called_once_with(["--port", "8765", "--no-open"])

    def test_report_subcommand_dispatch(self):
        with mock.patch.object(web, "cmd_report", return_value=0) as f:
            with self.assertRaises(SystemExit) as cm:
                server.main(["report", "--out", "x.html"])
            self.assertEqual(cm.exception.code, 0)
        f.assert_called_once_with(["--out", "x.html"])

    def test_unknown_subcommand(self):
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            with self.assertRaises(SystemExit) as cm:
                server.main(["bogus"])
            self.assertEqual(cm.exception.code, 2)
        self.assertIn("未知子命令", err.getvalue())

    def test_web_help_does_not_serve(self):
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            with self.assertRaises(SystemExit) as cm:
                web.cmd_web(["--help"])
            self.assertEqual(cm.exception.code, 0)
        self.assertIn("--port", buf.getvalue())

    def test_web_invalid_port(self):
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            with self.assertRaises(SystemExit) as cm:
                web.cmd_web(["--port", "70000"])
            self.assertEqual(cm.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
