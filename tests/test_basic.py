# -*- coding: utf-8 -*-
"""Offline basic tests: python -m unittest discover -s tests -v

不联网：所有 HTTP 都被 mock.patch.object(server, "_http_get", ...) 拦截。
"""
import json
import os
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from devstats_mcp import server

TOKEN = "ghp_TEST_TOKEN_should_never_appear_0123456789abcdef"


def _json_bytes(obj):
    return json.dumps(obj).encode("utf-8")


def _traffic_payloads():
    return {
        "views": {
            "count": 120, "uniques": 45,
            "views": [
                {"timestamp": "2026-12-04T00:00:00Z", "count": 20, "uniques": 10},
                {"timestamp": "2026-12-05T00:00:00Z", "count": 100, "uniques": 35},
            ],
        },
        "clones": {
            "count": 9, "uniques": 6,
            "clones": [
                {"timestamp": "2026-12-04T00:00:00Z", "count": 4, "uniques": 3},
                {"timestamp": "2026-12-05T00:00:00Z", "count": 5, "uniques": 3},
            ],
        },
        "paths": [
            {"path": "/Amano-Tooko/cae-lanes", "title": "Amano-Tooko/cae-lanes", "count": 80, "uniques": 30},
        ],
        "referrers": [
            {"referrer": "github.com", "count": 50, "uniques": 20},
        ],
    }


def _traffic_fake(payloads=None):
    p = payloads or _traffic_payloads()

    def fake(url, headers=None, timeout=20.0):
        if url.endswith("/traffic/views"):
            return _json_bytes(p["views"])
        if url.endswith("/traffic/clones"):
            return _json_bytes(p["clones"])
        if url.endswith("/traffic/popular/paths"):
            return _json_bytes(p["paths"])
        if url.endswith("/traffic/popular/referrers"):
            return _json_bytes(p["referrers"])
        raise AssertionError("unexpected url: " + url)

    return fake


def _repo_payload():
    return {
        "description": "Lanes for CAE",
        "html_url": "https://github.com/Amano-Tooko/cae-lanes",
        "stargazers_count": 7,
        "forks_count": 2,
        "subscribers_count": 3,
        "watchers_count": 7,
        "open_issues_count": 4,
        "topics": ["cae", "mcp"],
        "language": "Python",
        "license": {"spdx_id": "MIT"},
        "default_branch": "main",
        "archived": False,
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-12-01T00:00:00Z",
        "pushed_at": "2026-12-02T00:00:00Z",
    }


def _release_payload():
    return {
        "tag_name": "v0.1.0",
        "name": "v0.1.0",
        "published_at": "2026-12-01T00:00:00Z",
        "html_url": "https://github.com/Amano-Tooko/cae-lanes/releases/tag/v0.1.0",
        "assets": [
            {"name": "devstats_mcp-0.1.0-py3-none-any.whl", "download_count": 10, "size": 12345},
            {"name": "devstats_mcp-0.1.0.tar.gz", "download_count": 5, "size": 9999},
        ],
    }


def _repo_fake(payload=None, release=None):
    body = _json_bytes(payload if payload is not None else _repo_payload())
    rel = _json_bytes(release if release is not None else _release_payload())

    def fake(url, headers=None, timeout=20.0):
        if url.endswith("/releases/latest"):
            return rel
        return body

    return fake


PI_REPO_PAYLOAD = _repo_payload()
PI_RELEASE_PAYLOAD = _release_payload()


def _pypi_recent():
    return {"data": {"last_day": 48, "last_week": 628, "last_month": 628},
            "package": "cae-lanes", "type": "recent_downloads"}


def _pypi_overall(with_mirrors):
    if with_mirrors:
        return {"data": [
            {"category": "with_mirrors", "date": "2026-12-16", "downloads": 711},
            {"category": "with_mirrors", "date": "2026-12-17", "downloads": 140},
        ], "package": "cae-lanes"}
    return {"data": [
        {"category": "without_mirrors", "date": "2026-12-16", "downloads": 193},
        {"category": "without_mirrors", "date": "2026-12-17", "downloads": 48},
    ], "package": "cae-lanes"}


def _snapshot_fake(url, headers=None, timeout=20.0):
    if "api.github.com" in url:
        p = _traffic_payloads()
        if "/traffic/views" in url:
            return _json_bytes(p["views"])
        if "/traffic/clones" in url:
            return _json_bytes(p["clones"])
        if "/traffic/popular/paths" in url:
            return _json_bytes(p["paths"])
        if "/traffic/popular/referrers" in url:
            return _json_bytes(p["referrers"])
        if url.endswith("/releases/latest"):
            return _json_bytes(PI_RELEASE_PAYLOAD)
        return _json_bytes(PI_REPO_PAYLOAD)
    if "api.npmjs.org" in url:
        if "/downloads/range/" in url:
            return _json_bytes({"start": "2026-12-15", "end": "2026-12-17", "package": "dsh-quest-service",
                                "downloads": [{"day": "2026-12-15", "downloads": 1},
                                              {"day": "2026-12-16", "downloads": 2}]})
        return _json_bytes({"downloads": 508, "start": "2026-12-10", "end": "2026-12-16",
                            "package": "dsh-quest-service"})
    if "pypistats.org" in url:
        pkg = url.split("/packages/")[1].split("/")[0]
        if url.endswith("/recent"):
            body = _pypi_recent()
        elif "mirrors=true" in url:
            body = _pypi_overall(True)
        elif "mirrors=false" in url:
            body = _pypi_overall(False)
        else:
            raise AssertionError("unexpected url: " + url)
        body["package"] = pkg
        return _json_bytes(body)
    raise AssertionError("unexpected url: " + url)


class BaseCase(unittest.TestCase):
    def setUp(self):
        server._cache_clear()


class GitHubTrafficTests(BaseCase):
    def test_parse_traffic(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN}), \
                mock.patch.object(server, "_http_get", side_effect=_traffic_fake()) as m:
            r = server.github_traffic(" Amano-Tooko/cae-lanes ")
        self.assertIsInstance(r, server.TrafficResult)
        self.assertTrue(r.ok)
        self.assertEqual(r.repo, "Amano-Tooko/cae-lanes")
        self.assertEqual(r.window_days, 14)
        self.assertEqual(r.views_total, 120)
        self.assertEqual(r.views_uniques, 45)
        self.assertEqual(r.clones_total, 9)
        self.assertEqual(r.clones_uniques, 6)
        self.assertEqual(len(r.views_daily), 2)
        self.assertEqual(r.views_daily[1].timestamp, "2026-12-05T00:00:00Z")
        self.assertEqual(r.views_daily[1].count, 100)
        self.assertEqual(len(r.clones_daily), 2)
        self.assertEqual(r.clones_daily[0].uniques, 3)
        self.assertEqual(len(r.popular_paths), 1)
        self.assertEqual(r.popular_paths[0].path, "/Amano-Tooko/cae-lanes")
        self.assertEqual(r.popular_paths[0].count, 80)
        self.assertEqual(len(r.referrers), 1)
        self.assertEqual(r.referrers[0].referrer, "github.com")
        self.assertEqual(m.call_count, 4)
        first_url = m.call_args_list[0].args[0]
        self.assertEqual(first_url, "https://api.github.com/repos/Amano-Tooko/cae-lanes/traffic/views")
        headers = m.call_args_list[0].kwargs["headers"]
        self.assertEqual(headers["Authorization"], "Bearer " + TOKEN)
        self.assertIn("GITHUB_TOKEN", server.GITHUB_TOKEN_HINT)
        # token 不进结果（序列化后的 JSON 里不能出现）
        self.assertNotIn(TOKEN, r.model_dump_json())

    def test_cache_avoids_duplicate_requests(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN}), \
                mock.patch.object(server, "_http_get", side_effect=_traffic_fake()) as m:
            r1 = server.github_traffic("Amano-Tooko/cae-lanes")
            r2 = server.github_traffic("Amano-Tooko/cae-lanes")
            self.assertTrue(r1.ok and r2.ok)
            self.assertEqual(m.call_count, 4)
            server._cache_clear()
            server.github_traffic("Amano-Tooko/cae-lanes")
            self.assertEqual(m.call_count, 8)

    def test_cache_entry_expires(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN}), \
                mock.patch.object(server, "_http_get", side_effect=_traffic_fake()) as m:
            server.github_traffic("Amano-Tooko/cae-lanes")
            url = "https://api.github.com/repos/Amano-Tooko/cae-lanes/traffic/views"
            _, body = server._cache[url]
            server._cache[url] = (time.time() - 1.0, body)  # 让 views 这一条过期
            server.github_traffic("Amano-Tooko/cae-lanes")
            self.assertEqual(m.call_count, 5)  # 只有过期的那一条重新请求

    def test_missing_token(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": ""}), \
                mock.patch.object(server, "_http_get") as m:
            r = server.github_traffic("Amano-Tooko/cae-lanes")
            self.assertFalse(r.ok)
            self.assertIn("GITHUB_TOKEN", r.message)
            self.assertIn("Administration", r.message)
            m.assert_not_called()

            r2 = server.github_repo("Amano-Tooko/cae-lanes")
            self.assertFalse(r2.ok)
            self.assertIn("GITHUB_TOKEN", r2.message)
            m.assert_not_called()

        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "   "}), \
                mock.patch.object(server, "_http_get") as m:
            r = server.github_traffic("Amano-Tooko/cae-lanes")
            self.assertFalse(r.ok)
            self.assertIn("GITHUB_TOKEN", r.message)
            m.assert_not_called()

    def test_invalid_repo(self):
        cases = ["", "   ", "cae-lanes", "a/b/c", "https://github.com/Amano-Tooko/cae-lanes",
                 "Amano-Tooko/cae lanes", "Amano-Tooko/.."]
        with mock.patch.object(server, "_http_get") as m:
            for bad in cases:
                with self.subTest(repo=bad):
                    r = server.github_traffic(bad)
                    self.assertFalse(r.ok)
                    self.assertTrue(r.message)
                    r2 = server.github_repo(bad)
                    self.assertFalse(r2.ok)
                    self.assertTrue(r2.message)
            m.assert_not_called()

    def test_403_push_permission_message(self):
        err = server._HttpError(403, '{"message":"Must have push access to repository"}', {})
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN}), \
                mock.patch.object(server, "_http_get", side_effect=err):
            r = server.github_traffic("Amano-Tooko/cae-lanes")
        self.assertFalse(r.ok)
        self.assertIn("push", r.message)
        self.assertNotIn(TOKEN, r.message)
        self.assertNotIn(TOKEN, r.model_dump_json())

    def test_403_rate_limit_message(self):
        reset = str(int(time.time()) + 900)
        err = server._HttpError(403, '{"message":"API rate limit exceeded"}',
                                {"x-ratelimit-remaining": "0", "x-ratelimit-reset": reset})
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN}), \
                mock.patch.object(server, "_http_get", side_effect=err):
            r = server.github_traffic("Amano-Tooko/cae-lanes")
        self.assertFalse(r.ok)
        self.assertIn("rate limit", r.message)
        self.assertIn("重置", r.message)

    def test_401_bad_credentials_message(self):
        err = server._HttpError(401, '{"message":"Bad credentials"}', {})
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN}), \
                mock.patch.object(server, "_http_get", side_effect=err):
            r = server.github_repo("Amano-Tooko/cae-lanes")
        self.assertFalse(r.ok)
        self.assertIn("401", r.message)
        self.assertIn("GITHUB_TOKEN", r.message)

    def test_network_error(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN}), \
                mock.patch.object(server, "_http_get",
                                  side_effect=server._NetworkError("网络错误：timed out")):
            r = server.github_traffic("Amano-Tooko/cae-lanes")
            self.assertFalse(r.ok)
            self.assertIn("网络错误", r.message)
            r2 = server.github_repo("Amano-Tooko/cae-lanes")
            self.assertFalse(r2.ok)
            self.assertIn("网络错误", r2.message)

    def test_non_json_response(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN}), \
                mock.patch.object(server, "_http_get", return_value=b"<html>oops</html>"):
            r = server.github_traffic("Amano-Tooko/cae-lanes")
        self.assertFalse(r.ok)
        self.assertIn("JSON", r.message)


class GitHubRepoTests(BaseCase):
    def test_parse_repo_with_release(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN}), \
                mock.patch.object(server, "_http_get", side_effect=_repo_fake()) as m:
            r = server.github_repo("Amano-Tooko/cae-lanes")
        self.assertIsInstance(r, server.RepoInfoResult)
        self.assertTrue(r.ok)
        self.assertEqual(r.repo, "Amano-Tooko/cae-lanes")
        self.assertEqual(r.description, "Lanes for CAE")
        self.assertEqual(r.html_url, "https://github.com/Amano-Tooko/cae-lanes")
        self.assertEqual(r.stars, 7)
        self.assertEqual(r.forks, 2)
        # watchers 取 subscribers_count(3)，不是 API 里等于 stars 的 watchers_count(7)
        self.assertEqual(r.watchers, 3)
        self.assertEqual(r.open_issues, 4)
        self.assertEqual(r.topics, ["cae", "mcp"])
        self.assertEqual(r.language, "Python")
        self.assertEqual(r.license, "MIT")
        self.assertEqual(r.default_branch, "main")
        self.assertFalse(r.archived)
        self.assertIsNotNone(r.release)
        self.assertEqual(r.release.tag_name, "v0.1.0")
        self.assertEqual(r.release.html_url, "https://github.com/Amano-Tooko/cae-lanes/releases/tag/v0.1.0")
        self.assertEqual(len(r.release.assets), 2)
        self.assertEqual(r.release.assets[0].download_count, 10)
        self.assertEqual(r.release.assets_downloads, 15)
        self.assertEqual(r.release_error, "")
        self.assertEqual(m.call_count, 2)
        self.assertTrue(m.call_args_list[0].args[0].endswith("/repos/Amano-Tooko/cae-lanes"))
        self.assertTrue(m.call_args_list[1].args[0].endswith("/repos/Amano-Tooko/cae-lanes/releases/latest"))
        self.assertNotIn(TOKEN, r.model_dump_json())

    def test_repo_without_release_is_not_error(self):
        def fake(url, headers=None, timeout=20.0):
            if url.endswith("/releases/latest"):
                raise server._HttpError(404, '{"message":"Not Found"}', {})
            return _json_bytes(_repo_payload())

        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN}), \
                mock.patch.object(server, "_http_get", side_effect=fake):
            r = server.github_repo("Amano-Tooko/cae-lanes")
        self.assertTrue(r.ok)
        self.assertIsNone(r.release)
        self.assertEqual(r.release_error, "")
        self.assertIn("没有已发布", r.message)

    def test_release_failure_is_optional(self):
        def fake(url, headers=None, timeout=20.0):
            if url.endswith("/releases/latest"):
                raise server._HttpError(500, '{"message":"boom"}', {})
            return _json_bytes(_repo_payload())

        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN}), \
                mock.patch.object(server, "_http_get", side_effect=fake):
            r = server.github_repo("Amano-Tooko/cae-lanes")
        self.assertTrue(r.ok)  # 仓库信息本身拿到了
        self.assertEqual(r.stars, 7)
        self.assertIsNone(r.release)
        self.assertIn("500", r.release_error)
        self.assertIn("release", r.message)

    def test_repo_not_found(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN}), \
                mock.patch.object(server, "_http_get",
                                  side_effect=server._HttpError(404, '{"message":"Not Found"}', {})):
            r = server.github_repo("Amano-Tooko/no-such-repo")
        self.assertFalse(r.ok)
        self.assertIn("404", r.message)

    def test_repo_missing_fields_use_defaults(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN}), \
                mock.patch.object(server, "_http_get", side_effect=_repo_fake(payload={"name": "x"}, release={})):
            r = server.github_repo("Amano-Tooko/cae-lanes")
        self.assertTrue(r.ok)
        self.assertEqual(r.stars, 0)
        self.assertEqual(r.topics, [])
        self.assertEqual(r.license, "")
        self.assertIsNotNone(r.release)
        self.assertEqual(r.release.assets_downloads, 0)


class NpmTests(BaseCase):
    def test_npm_downloads_ok(self):
        fake = lambda url, headers=None: _json_bytes({
            "downloads": 508, "start": "2026-12-10", "end": "2026-12-16", "package": "dsh-quest-service"})
        with mock.patch.object(server, "_http_get", side_effect=fake) as m:
            r = server.npm_downloads("dsh-quest-service", "last-week")
        self.assertIsInstance(r, server.NpmDownloadsResult)
        self.assertTrue(r.ok)
        self.assertEqual(r.downloads, 508)
        self.assertEqual(r.start, "2026-12-10")
        self.assertEqual(r.end, "2026-12-16")
        self.assertEqual(r.period, "last-week")
        self.assertEqual(r.package, "dsh-quest-service")
        self.assertIn("CI", r.note)
        self.assertEqual(m.call_args.args[0],
                         "https://api.npmjs.org/downloads/point/last-week/dsh-quest-service")

    def test_npm_scoped_name_encoded(self):
        with mock.patch.object(server, "_http_get", side_effect=lambda url, headers=None: _json_bytes(
                {"downloads": 1, "start": "2026-12-15", "end": "2026-12-16", "package": "@scope/name"})) as m:
            r = server.npm_downloads("@scope/name", "last-month")
        self.assertTrue(r.ok)
        self.assertTrue(m.call_args.args[0].endswith("/downloads/point/last-month/@scope%2Fname"))

    def test_npm_invalid_period(self):
        with mock.patch.object(server, "_http_get") as m:
            r = server.npm_downloads("dsh-quest-service", "last-year")
            self.assertFalse(r.ok)
            self.assertIn("last-day", r.message)
            m.assert_not_called()

    def test_npm_invalid_pkg(self):
        with mock.patch.object(server, "_http_get") as m:
            for bad in ("", "   ", "bad name!", "a/b"):
                with self.subTest(pkg=bad):
                    r = server.npm_downloads(bad)
                    self.assertFalse(r.ok)
                    self.assertTrue(r.message)
            m.assert_not_called()

    def test_npm_404(self):
        err = server._HttpError(404, '{"error":"package nope not found"}', {})
        with mock.patch.object(server, "_http_get", side_effect=err):
            r = server.npm_downloads("nope-nope")
        self.assertFalse(r.ok)
        self.assertIn("404", r.message)
        self.assertIn("不存在", r.message)

    def test_npm_daily_ok(self):
        payload = {"start": "2026-12-15", "end": "2026-12-17", "package": "dsh-quest-service",
                   "downloads": [{"day": "2026-12-15", "downloads": 11},
                                 {"day": "2026-12-16", "downloads": 22},
                                 {"day": "2026-12-17", "downloads": 33}]}
        with mock.patch.object(server, "_http_get", side_effect=lambda url, headers=None: _json_bytes(payload)) as m:
            r = server.npm_daily("dsh-quest-service", 3)
        self.assertIsInstance(r, server.NpmDailyResult)
        self.assertTrue(r.ok)
        self.assertEqual(len(r.daily), 3)
        self.assertEqual(r.daily[0].day, "2026-12-15")
        self.assertEqual(r.daily[1].downloads, 22)
        self.assertEqual(r.total, 66)
        self.assertEqual(r.days, 3)
        self.assertEqual(r.start, "2026-12-15")
        self.assertEqual(r.end, "2026-12-17")
        end = (datetime.now(timezone.utc) - timedelta(days=1)).date()
        start = end - timedelta(days=2)
        self.assertEqual(m.call_args.args[0],
                         "https://api.npmjs.org/downloads/range/%s:%s/dsh-quest-service"
                         % (start.isoformat(), end.isoformat()))

    def test_npm_daily_days_validation(self):
        with mock.patch.object(server, "_http_get") as m:
            for bad in (0, 366, -1, True):
                with self.subTest(days=bad):
                    r = server.npm_daily("dsh-quest-service", bad)
                    self.assertFalse(r.ok)
                    self.assertIn("1 到 365", r.message)
            m.assert_not_called()

    def test_npm_daily_bad_payload(self):
        with mock.patch.object(server, "_http_get", return_value=_json_bytes({"downloads": "oops"})):
            r = server.npm_daily("dsh-quest-service", 7)
        self.assertFalse(r.ok)
        self.assertIn("每日序列", r.message)

    def test_npm_daily_network_error(self):
        with mock.patch.object(server, "_http_get",
                               side_effect=server._NetworkError("请求失败：TimeoutError: timed out")):
            r = server.npm_daily("dsh-quest-service", 7)
        self.assertFalse(r.ok)
        self.assertIn("请求失败", r.message)


class PyPITests(BaseCase):
    def _fake(self, url, headers=None, timeout=20.0):
        if url.endswith("/recent"):
            return _json_bytes(_pypi_recent())
        if "mirrors=true" in url:
            return _json_bytes(_pypi_overall(True))
        if "mirrors=false" in url:
            return _json_bytes(_pypi_overall(False))
        raise AssertionError("unexpected url: " + url)

    def test_pypi_downloads_ok(self):
        with mock.patch.object(server, "_http_get", side_effect=self._fake) as m:
            r = server.pypi_downloads("cae-lanes", "last-day")
        self.assertIsInstance(r, server.PyPIDownloadsResult)
        self.assertTrue(r.ok)
        self.assertEqual(r.package, "cae-lanes")
        self.assertEqual(r.period, "last-day")
        self.assertEqual(r.period_downloads, 48)
        self.assertEqual(r.last_day, 48)
        self.assertEqual(r.last_week, 628)
        self.assertEqual(r.last_month, 628)
        self.assertEqual(len(r.daily), 2)
        self.assertEqual(r.daily[0].date, "2026-12-16")
        self.assertEqual(r.daily[0].with_mirrors, 711)
        self.assertEqual(r.daily[0].without_mirrors, 193)
        self.assertEqual(r.daily[1].date, "2026-12-17")
        self.assertEqual(r.daily[1].with_mirrors, 140)
        self.assertEqual(r.daily[1].without_mirrors, 48)
        self.assertEqual(r.daily_start, "2026-12-16")
        self.assertEqual(r.daily_end, "2026-12-17")
        self.assertIn("镜像", r.note)
        self.assertEqual(m.call_count, 3)
        urls = [c.args[0] for c in m.call_args_list]
        self.assertEqual(urls[0], "https://pypistats.org/api/packages/cae-lanes/recent")
        self.assertEqual(urls[1], "https://pypistats.org/api/packages/cae-lanes/overall?mirrors=true")
        self.assertEqual(urls[2], "https://pypistats.org/api/packages/cae-lanes/overall?mirrors=false")

    def test_pypi_default_period(self):
        with mock.patch.object(server, "_http_get", side_effect=self._fake):
            r = server.pypi_downloads("cae-lanes")
        self.assertTrue(r.ok)
        self.assertEqual(r.period, "last-week")
        self.assertEqual(r.period_downloads, 628)

    def test_pypi_invalid_period(self):
        with mock.patch.object(server, "_http_get") as m:
            r = server.pypi_downloads("cae-lanes", "last-year")
            self.assertFalse(r.ok)
            self.assertIn("last-day", r.message)
            m.assert_not_called()

    def test_pypi_invalid_pkg(self):
        with mock.patch.object(server, "_http_get") as m:
            for bad in ("", "   ", "bad pkg!", "a/b"):
                with self.subTest(pkg=bad):
                    r = server.pypi_downloads(bad)
                    self.assertFalse(r.ok)
                    self.assertTrue(r.message)
            m.assert_not_called()

    def test_pypi_404(self):
        with mock.patch.object(server, "_http_get",
                               side_effect=server._HttpError(404, "404", {})):
            r = server.pypi_downloads("no-such-pkg-xyz")
        self.assertFalse(r.ok)
        self.assertIn("pypistats", r.message)
        self.assertIn("404", r.message)

    def test_pypi_5xx(self):
        with mock.patch.object(server, "_http_get",
                               side_effect=server._HttpError(502, "<html>bad gateway</html>", {})):
            r = server.pypi_downloads("cae-lanes")
        self.assertFalse(r.ok)
        self.assertIn("暂时不可用", r.message)

    def test_pypi_empty_daily(self):
        def fake(url, headers=None, timeout=20.0):
            if url.endswith("/recent"):
                return _json_bytes({"data": {"last_day": 0, "last_week": 0, "last_month": 0},
                                    "package": "new-pkg"})
            return _json_bytes({"data": []})

        with mock.patch.object(server, "_http_get", side_effect=fake):
            r = server.pypi_downloads("new-pkg")
        self.assertTrue(r.ok)
        self.assertEqual(r.daily, [])
        self.assertEqual(r.daily_start, "")
        self.assertEqual(r.daily_end, "")
        self.assertIn("暂无每日数据", r.message)


class SnapshotTests(BaseCase):
    def test_snapshot_all_ok_and_cache(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN}), \
                mock.patch.object(server, "_http_get", side_effect=_snapshot_fake) as m:
            r = server.snapshot()
            first_calls = m.call_count
            r2 = server.snapshot()
        self.assertIsInstance(r, server.SnapshotResult)
        self.assertTrue(r.ok)
        self.assertEqual(r.failures, 0)
        self.assertEqual(len(r.github), 4)
        self.assertEqual([g.repo for g in r.github], server.DEFAULT_REPOS)
        for g in r.github:
            self.assertTrue(g.traffic.ok)
            self.assertTrue(g.repo_info.ok)
            self.assertEqual(g.traffic.views_total, 120)
            self.assertEqual(g.repo_info.release.assets_downloads, 15)
        self.assertEqual(len(r.npm), 1)
        self.assertEqual(r.npm[0].package, "dsh-quest-service")
        self.assertTrue(r.npm[0].downloads.ok)
        self.assertTrue(r.npm[0].daily.ok)
        self.assertEqual(r.npm[0].downloads.downloads, 508)
        self.assertEqual(len(r.pypi), 2)
        self.assertEqual([p.package for p in r.pypi], ["cae-lanes", "paper-fetch-mcp"])
        self.assertTrue(all(p.ok for p in r.pypi))
        self.assertEqual(r.pypi[0].period, "last-week")
        self.assertEqual(r.pypi[0].period_downloads, 628)
        self.assertIn("T", r.generated_at)
        # 24 GitHub + 2 npm + 3×2 PyPI = 32 次 HTTP；第二次 snapshot 全部命中缓存
        self.assertEqual(first_calls, 32)
        self.assertEqual(m.call_count, first_calls)
        self.assertTrue(r2.ok)

    def test_snapshot_partial_failure(self):
        good_traffic = server.TrafficResult(ok=True)
        bad_traffic = server.TrafficResult(ok=False, message="rate limit")
        good_repo = server.RepoInfoResult(ok=True)
        good_npm = server.NpmDownloadsResult(ok=True)
        good_daily = server.NpmDailyResult(ok=True)
        good_pypi = server.PyPIDownloadsResult(ok=True)

        def traffic_side(repo):
            return bad_traffic if repo == server.DEFAULT_REPOS[0] else good_traffic

        with mock.patch.object(server, "github_traffic", side_effect=traffic_side), \
                mock.patch.object(server, "github_repo", return_value=good_repo), \
                mock.patch.object(server, "npm_downloads", return_value=good_npm), \
                mock.patch.object(server, "npm_daily", return_value=good_daily), \
                mock.patch.object(server, "pypi_downloads", return_value=good_pypi):
            r = server.snapshot()
        self.assertFalse(r.ok)
        self.assertEqual(r.failures, 1)
        self.assertIn("部分数据源失败", r.message)
        self.assertIn("github:Amano-Tooko/cae-lanes:traffic", r.message)
        self.assertFalse(r.github[0].traffic.ok)
        self.assertTrue(r.github[0].repo_info.ok)
        self.assertTrue(r.github[1].traffic.ok)
        self.assertEqual(len(r.github), 4)
        self.assertEqual(len(r.npm), 1)
        self.assertEqual(len(r.pypi), 2)

    def test_snapshot_without_token_still_returns_npm_pypi(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": ""}), \
                mock.patch.object(server, "_http_get", side_effect=_snapshot_fake) as m:
            r = server.snapshot()
        self.assertFalse(r.ok)
        # 4 个仓库 × (traffic + repo info) = 8 项失败
        self.assertEqual(r.failures, 8)
        for g in r.github:
            self.assertFalse(g.traffic.ok)
            self.assertFalse(g.repo_info.ok)
            self.assertIn("GITHUB_TOKEN", g.traffic.message)
            self.assertIn("GITHUB_TOKEN", g.repo_info.message)
        self.assertTrue(r.npm[0].downloads.ok)
        self.assertTrue(r.npm[0].daily.ok)
        self.assertTrue(all(p.ok for p in r.pypi))
        # 没有 token 时 GitHub 一次请求都不该发（_http_get 只被 npm/PyPI 调用：2 + 6 = 8）
        self.assertEqual(m.call_count, 8)


class ModelTests(BaseCase):
    def test_models_are_structured(self):
        r = server.TrafficResult(ok=False, message="x")
        d = r.model_dump()
        self.assertIn("views_total", d)
        self.assertIn("views_daily", d)
        self.assertEqual(json.loads(r.model_dump_json())["ok"], False)
        t = server.PyPIDownloadsResult(ok=True, last_day=1)
        self.assertIn("with_mirrors", t.model_dump_json())

    def test_token_never_in_headers_of_other_services(self):
        with mock.patch.object(server, "_http_get", side_effect=lambda url, headers=None: _json_bytes(
                {"downloads": 1, "start": "2026-12-15", "end": "2026-12-16", "package": "p"})) as m:
            server.npm_downloads("p")
        self.assertIsNone(m.call_args.kwargs.get("headers"))


if __name__ == "__main__":
    unittest.main()
