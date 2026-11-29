#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for personal course schedule lookup (``zju_list_courses`` / ``cli courses``)."""

import datetime
import io
import json
import os
import sys
import unittest
import urllib.error
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import mcp_server  # noqa: E402
from zju_lecture import cli  # noqa: E402
from zju_lecture import client as zju_client  # noqa: E402
from zju_lecture.client import (  # noqa: E402
    ClassroomAuthError,
    ZJUAPIError,
    build_replay_url,
    fetch_my_courses,
    parse_iso_date,
)

CST = datetime.timezone(datetime.timedelta(hours=8))
SECRET_TOKEN = "tok-secret-987654"
COOKIE = f"sid=classroom-session; _token={SECRET_TOKEN}"


def _ts(year: int, month: int, day: int, hour: int, minute: int) -> int:
    return int(datetime.datetime(year, month, day, hour, minute, tzinfo=CST).timestamp())


class TestReplayUrlAndDateHelpers(unittest.TestCase):
    def test_build_replay_url(self):
        self.assertEqual(
            build_replay_url("58133", "123456"),
            "https://classroom.zju.edu.cn/livingroom?course_id=58133&sub_id=123456&tenant_code=112",
        )
        self.assertEqual(
            build_replay_url("", "123456", tenant_code="112"),
            "https://classroom.zju.edu.cn/livingroom?sub_id=123456&tenant_code=112",
        )

    def test_parse_iso_date(self):
        self.assertEqual(parse_iso_date("2026-11-29"), datetime.date(2026, 11, 29))
        with self.assertRaises(ValueError):
            parse_iso_date("2026/11/29", "start_date")
        with self.assertRaises(ValueError):
            parse_iso_date("2026-02-30", "start_date")


class TestFetchMyCourses(unittest.TestCase):
    def setUp(self):
        mcp_server._COOKIE_CACHE.clear()
        zju_client.REDACTOR.clear()

    def tearDown(self):
        mcp_server._COOKIE_CACHE.clear()
        zju_client.REDACTOR.clear()

    def test_multi_month_query_uses_bearer_only_and_normalises_sessions(self):
        calls = []

        def fake_fetch_bytes(url, headers, timeout):
            calls.append((url, dict(headers)))
            if "month=2026-10" in url:
                payload = {
                    "code": 0,
                    "list": [
                        {
                            "day": "2026-10-30",
                            "course": [
                                {
                                    "id": "1001",
                                    "title": "大学物理(甲)Ⅱ",
                                    "sub_id": "2001",
                                    "sub_title": "第8周 星期五",
                                    "realname": "张老师",
                                    "course_begin": _ts(2026, 10, 30, 8, 0),
                                    "course_over": _ts(2026, 10, 30, 9, 35),
                                },
                                {
                                    # Earlier than 2026-10-25 -> filtered out
                                    "id": "1001",
                                    "title": "大学物理(甲)Ⅱ",
                                    "sub_id": "1999",
                                    "sub_title": "第7周 星期一",
                                    "realname": "张老师",
                                    "course_begin": _ts(2026, 10, 19, 8, 0),
                                    "course_over": _ts(2026, 10, 19, 9, 35),
                                },
                            ],
                        }
                    ],
                }
                return json.dumps(payload).encode("utf-8")
            if "month=2026-11" in url:
                payload = {
                    "code": 0,
                    "list": [
                        {
                            "day": "2026-11-04",
                            "course": [
                                # Duplicate of 2001 without times -> dedup keeps richer record
                                {
                                    "id": "1001",
                                    "title": "大学物理(甲)Ⅱ",
                                    "sub_id": "2001",
                                    "sub_title": "第8周 星期五",
                                },
                                {
                                    "id": "1002",
                                    "title": "微积分(甲)Ⅱ",
                                    "sub_id": "3001",
                                    "sub_title": "第9周 星期三",
                                    "realname": "李老师",
                                    "course_begin": _ts(2026, 11, 4, 14, 0),
                                    "course_over": _ts(2026, 11, 4, 15, 35),
                                },
                                {
                                    "id": "1001",
                                    "title": "大学物理(甲)Ⅱ",
                                    "sub_id": "2002",
                                    "sub_title": "第9周 星期五",
                                    "realname": "张老师",
                                    "course_begin": _ts(2026, 11, 6, 8, 0),
                                    "course_over": _ts(2026, 11, 6, 9, 35),
                                },
                                {
                                    # Upcoming relative to `now` (2026-11-07 12:00)
                                    "id": "1001",
                                    "title": "大学物理(甲)Ⅱ",
                                    "sub_id": "2003",
                                    "sub_title": "第10周 星期三",
                                    "realname": "张老师",
                                    "course_begin": _ts(2026, 11, 8, 8, 0),
                                    "course_over": _ts(2026, 11, 8, 9, 35),
                                },
                            ],
                        }
                    ],
                }
                return json.dumps(payload).encode("utf-8")
            raise AssertionError(f"Unexpected URL: {url}")

        now = datetime.datetime(2026, 11, 7, 12, 0, tzinfo=CST)
        with mock.patch.object(zju_client, "_fetch_bytes", side_effect=fake_fetch_bytes):
            res = fetch_my_courses(
                cookie=COOKIE,
                start_date=datetime.date(2026, 10, 25),
                end_date=datetime.date(2026, 11, 10),
                course_name="大学物理",
                now=now,
            )

        self.assertEqual(len(calls), 2)
        self.assertIn("month=2026-10", calls[0][0])
        self.assertIn("month=2026-11", calls[1][0])
        for _url, hdrs in calls:
            self.assertEqual(hdrs.get("Authorization"), f"Bearer {SECRET_TOKEN}")
            self.assertNotIn("Cookie", hdrs)

        self.assertEqual(res["total"], 2)
        self.assertEqual(res["skipped_upcoming"], 1)
        self.assertEqual([c["sub_id"] for c in res["courses"]], ["2001", "2002"])
        self.assertEqual(res["courses"][0]["date"], "2026-10-30")
        self.assertEqual(res["courses"][0]["start_time"], "08:00")
        self.assertEqual(res["courses"][0]["end_time"], "09:35")
        self.assertEqual(
            res["courses"][0]["url"],
            "https://classroom.zju.edu.cn/livingroom?course_id=1001&sub_id=2001&tenant_code=112",
        )

        # include_upcoming=True keeps future session as well
        with mock.patch.object(zju_client, "_fetch_bytes", side_effect=fake_fetch_bytes):
            res_all = fetch_my_courses(
                cookie=COOKIE,
                start_date=datetime.date(2026, 10, 25),
                end_date=datetime.date(2026, 11, 10),
                course_name="大学物理",
                include_upcoming=True,
                now=now,
            )
        self.assertEqual(res_all["total"], 3)
        self.assertEqual(res_all["skipped_upcoming"], 0)
        self.assertEqual([c["sub_id"] for c in res_all["courses"]], ["2001", "2002", "2003"])

    def test_single_day_uses_day_endpoint_with_dict_list_shape(self):
        calls = []

        def fake_fetch_bytes(url, headers, timeout):
            calls.append(url)
            payload = {
                "code": 0,
                "list": {
                    "slot1": {
                        "course": [
                            {
                                "id": "58133",
                                "title": "大学物理(乙)",
                                "sub_id": "123456",
                                "sub_title": "刚体转动",
                                "realname": "王教授",
                            }
                        ]
                    }
                },
            }
            return json.dumps(payload).encode("utf-8")

        now = datetime.datetime(2026, 11, 20, 20, 0, tzinfo=CST)
        with mock.patch.object(zju_client, "_fetch_bytes", side_effect=fake_fetch_bytes):
            res = fetch_my_courses(
                cookie=COOKIE,
                start_date=datetime.date(2026, 11, 20),
                end_date=datetime.date(2026, 11, 20),
                teacher="王",
                now=now,
            )
        self.assertEqual(len(calls), 1)
        self.assertIn("get-my-course-day?day=2026-11-20", calls[0])
        self.assertEqual(res["total"], 1)
        self.assertEqual(res["courses"][0]["date"], "2026-11-20")
        self.assertEqual(res["courses"][0]["teacher"], "王教授")

    def test_month_failure_falls_back_to_day_queries_within_31_days(self):
        calls = []

        def fake_fetch_bytes(url, headers, timeout):
            calls.append(url)
            if "get-my-course-month" in url:
                return json.dumps({"code": 500, "msg": "month api unavailable"}).encode("utf-8")
            if "day=2026-11-18" in url:
                return json.dumps({
                    "code": 0,
                    "list": {
                        "0": {
                            "course": [
                                {
                                    "id": "10",
                                    "title": "大学物理",
                                    "sub_id": "888",
                                    "sub_title": "波动光学",
                                    "realname": "陈老师",
                                }
                            ]
                        }
                    },
                }).encode("utf-8")
            return json.dumps({"code": 0, "list": {}}).encode("utf-8")

        now = datetime.datetime(2026, 11, 20, 12, 0, tzinfo=CST)
        with mock.patch.object(zju_client, "_fetch_bytes", side_effect=fake_fetch_bytes):
            res = fetch_my_courses(
                cookie=COOKIE,
                start_date=datetime.date(2026, 11, 18),
                end_date=datetime.date(2026, 11, 19),
                now=now,
            )
        self.assertTrue(any("get-my-course-month" in u for u in calls))
        self.assertTrue(any("get-my-course-day?day=2026-11-18" in u for u in calls))
        self.assertTrue(any("get-my-course-day?day=2026-11-19" in u for u in calls))
        self.assertEqual(res["total"], 1)
        self.assertEqual(res["courses"][0]["date"], "2026-11-18")

    def test_auth_errors_raise_without_fallback(self):
        calls = []

        def fake_http_401(url, headers, timeout):
            calls.append(url)
            raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, None)

        with mock.patch.object(zju_client, "_fetch_bytes", side_effect=fake_http_401):
            with self.assertRaises(ClassroomAuthError):
                fetch_my_courses(cookie=COOKIE, days=7)
        self.assertEqual(len(calls), 1)

        with mock.patch.object(
            zju_client,
            "_fetch_bytes",
            return_value=json.dumps({"code": 1001, "msg": "token 已过期"}).encode("utf-8"),
        ):
            with self.assertRaises(ClassroomAuthError):
                fetch_my_courses(cookie=COOKIE, days=7)

    def test_validation_guards(self):
        for bad_days in (0, -1, 181, True):
            with self.assertRaises(ValueError):
                fetch_my_courses(cookie=COOKIE, days=bad_days)
        with self.assertRaises(ValueError):
            fetch_my_courses(
                cookie=COOKIE,
                start_date=datetime.date(2026, 11, 20),
                end_date=datetime.date(2026, 11, 10),
            )
        with self.assertRaises(ValueError):
            fetch_my_courses(
                cookie=COOKIE,
                start_date=datetime.date(2026, 1, 1),
                end_date=datetime.date(2026, 10, 1),
            )


class TestMcpListCoursesTool(unittest.TestCase):
    def setUp(self):
        mcp_server._COOKIE_CACHE.clear()
        zju_client.REDACTOR.clear()

    def tearDown(self):
        mcp_server._COOKIE_CACHE.clear()
        zju_client.REDACTOR.clear()

    def test_core_tool_stays_registered_when_optional_modules_off(self):
        with mock.patch.dict(
            os.environ,
            {
                "ZJU_ENABLE_SLIDES": "0",
                "ZJU_ENABLE_STUDY_NOTES": "0",
                "ZJU_ENABLE_LOGIN_TOOLS": "0",
            },
        ):
            names = [t["name"] for t in mcp_server.available_tools()]
        self.assertIn("zju_list_courses", names)

    def test_missing_cookie_points_to_zju_login(self):
        with mock.patch.object(
            mcp_server,
            "_resolve_cookie",
            return_value=(None, "未登录", None, "no_credentials"),
        ):
            with self.assertRaises(ZJUAPIError) as caught:
                mcp_server.handle_tool_call("zju_list_courses", {"course_name": "大学物理"})
        msg = str(caught.exception)
        self.assertIn("zju_login", msg)
        self.assertNotIn(SECRET_TOKEN, msg)

    def test_auth_error_forgets_saved_session_and_redacts_secret(self):
        with mock.patch.object(
            mcp_server,
            "_resolve_cookie",
            return_value=(COOKIE, None, "session", None),
        ), mock.patch.object(
            mcp_server,
            "fetch_my_courses",
            side_effect=ClassroomAuthError(401, f"invalid {SECRET_TOKEN}"),
        ), mock.patch.object(
            mcp_server, "_forget_cookie"
        ) as forget:
            with self.assertRaises(ZJUAPIError) as caught:
                mcp_server.handle_tool_call("zju_list_courses", {})
        forget.assert_called_once_with("session")
        msg = str(caught.exception)
        self.assertIn("zju_login", msg)
        self.assertNotIn(SECRET_TOKEN, msg)

    def test_over_four_matches_emits_batch_limit_hint(self):
        courses = [
            {
                "date": f"2026-11-1{i}",
                "start_time": "08:00",
                "end_time": "09:35",
                "course_name": "大学物理(甲)Ⅱ",
                "sub_title": f"第{i}讲",
                "teacher": "张老师",
                "room": "",
                "course_id": "58133",
                "sub_id": f"100{i}",
                "url": f"https://classroom.zju.edu.cn/livingroom?course_id=58133&sub_id=100{i}&tenant_code=112",
            }
            for i in range(1, 6)
        ]
        fake_res = {
            "start_date": "2026-11-10",
            "end_date": "2026-11-23",
            "total": 5,
            "skipped_upcoming": 0,
            "courses": courses,
        }
        with mock.patch.object(
            mcp_server,
            "_resolve_cookie",
            return_value=(COOKIE, None, "cache", None),
        ), mock.patch.object(mcp_server, "fetch_my_courses", return_value=fake_res):
            out = mcp_server.handle_tool_call(
                "zju_list_courses", {"course_name": "大学物理", "days": 14}
            )
        self.assertIn("共 5 节", out)
        self.assertIn("超过单次自动总结上限 4 节", out)
        self.assertIn("https://classroom.zju.edu.cn/livingroom?course_id=58133&sub_id=1001&tenant_code=112", out)

    def test_empty_result_mentions_official_timetable_scope(self):
        fake_res = {
            "start_date": "2026-11-16",
            "end_date": "2026-11-29",
            "total": 0,
            "skipped_upcoming": 0,
            "courses": [],
        }
        with mock.patch.object(
            mcp_server,
            "_resolve_cookie",
            return_value=(COOKIE, None, "cache", None),
        ), mock.patch.object(mcp_server, "fetch_my_courses", return_value=fake_res):
            out = mcp_server.handle_tool_call("zju_list_courses", {"course_name": "不存在的课"})
        self.assertIn("正式选课课程", out)

    def test_bool_days_is_rejected(self):
        with self.assertRaises(ValueError):
            mcp_server.handle_tool_call("zju_list_courses", {"days": True})


class TestCliCoursesCommand(unittest.TestCase):
    def test_cli_courses_text_and_json(self):
        fake_res = {
            "start_date": "2026-11-16",
            "end_date": "2026-11-29",
            "total": 1,
            "skipped_upcoming": 0,
            "courses": [
                {
                    "date": "2026-11-20",
                    "start_time": "08:00",
                    "end_time": "09:35",
                    "course_name": "大学物理(甲)Ⅱ",
                    "sub_title": "狭义相对论",
                    "teacher": "张老师",
                    "room": "",
                    "course_id": "58133",
                    "sub_id": "123456",
                    "url": "https://classroom.zju.edu.cn/livingroom?course_id=58133&sub_id=123456&tenant_code=112",
                }
            ],
        }
        with mock.patch.object(cli, "_load_cookie", return_value=COOKIE), mock.patch.object(
            cli, "fetch_my_courses", return_value=fake_res
        ):
            buf = io.StringIO()
            with mock.patch.object(sys, "argv", ["zju-lecture", "courses", "--course", "大学物理"]), mock.patch(
                "sys.stdout", buf
            ):
                cli.main()
            text_out = buf.getvalue()
            self.assertIn("大学物理(甲)Ⅱ", text_out)
            self.assertIn("2026-11-20 08:00-09:35", text_out)
            self.assertIn("sub_id=123456", text_out)

            buf_json = io.StringIO()
            with mock.patch.object(sys, "argv", ["zju-lecture", "courses", "--json"]), mock.patch(
                "sys.stdout", buf_json
            ):
                cli.main()
            parsed = json.loads(buf_json.getvalue())
            self.assertEqual(parsed["total"], 1)
            self.assertEqual(parsed["courses"][0]["sub_id"], "123456")


if __name__ == "__main__":
    unittest.main(verbosity=2)
