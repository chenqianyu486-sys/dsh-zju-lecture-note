#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Regression tests for v2.2.14 Agent Plugins 1.0, login window, and math support."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import mcp_server  # noqa: E402
from zju_lecture import browser_login, note_lint, paths, study_notes  # noqa: E402


class TestMcpRootsSupport(unittest.TestCase):
    def setUp(self):
        self.ws_a = tempfile.mkdtemp(prefix="zju-roots-a-")
        self.ws_b = tempfile.mkdtemp(prefix="zju-roots-b-")
        self.ws_env = tempfile.mkdtemp(prefix="zju-roots-env-")
        self._reset_mcp_roots_state()

    def tearDown(self):
        self._reset_mcp_roots_state()
        for d in (self.ws_a, self.ws_b, self.ws_env):
            shutil.rmtree(d, ignore_errors=True)

    @staticmethod
    def _reset_mcp_roots_state():
        paths.set_mcp_roots([])
        mcp_server._CLIENT_SUPPORTS_ROOTS = False
        mcp_server._PENDING_ROOTS_IDS.clear()
        mcp_server._OUTBOUND_QUEUE.clear()

    def test_roots_handshake_and_write_note_destination(self):
        init_resp = mcp_server.handle_request({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"capabilities": {"roots": {"listChanged": True}}},
        })
        self.assertIsNotNone(init_resp)
        self.assertIsNone(
            mcp_server.handle_request({
                "jsonrpc": "2.0",
                "method": "notifications/initialized",
            })
        )
        outbound = mcp_server.drain_outbound_requests()
        self.assertEqual(len(outbound), 1)
        self.assertEqual(outbound[0]["method"], "roots/list")
        req_id = outbound[0]["id"]

        uri_a = Path(self.ws_a).as_uri()
        self.assertIsNone(
            mcp_server.handle_request({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"roots": [{"uri": uri_a, "name": "notes"}]},
            })
        )
        self.assertEqual(
            [os.path.normcase(p) for p in paths.mcp_roots()],
            [os.path.normcase(os.path.abspath(self.ws_a))],
        )

        clean_env = {
            k: v for k, v in os.environ.items() if k not in ("ZJU_WORKSPACE", "PWD")
        }
        with mock.patch.dict(os.environ, clean_env, clear=True):
            self.assertEqual(paths.workspace_source(), "mcp_roots")
            self.assertEqual(
                os.path.normcase(paths.primary_workspace()),
                os.path.normcase(os.path.abspath(self.ws_a)),
            )
            out = mcp_server.handle_tool_call(
                "zju_write_note",
                {
                    "sub_id": "123456",
                    "name": "知识总结-2026-11-24-测试-MCP工作区",
                    "content": "# 课程知识总结：测试\n\n## 一、本课速览\n\n正文内容 [00:01]。\n",
                    "pdf": False,
                },
            )
            expected = os.path.join(self.ws_a, "知识总结-2026-11-24-测试-MCP工作区.md")
            self.assertTrue(os.path.isfile(expected), out)
            self.assertNotIn("工作区提示:", out)

    def test_zju_workspace_env_overrides_mcp_roots(self):
        paths.set_mcp_roots([self.ws_a])
        with mock.patch.dict(os.environ, {"ZJU_WORKSPACE": self.ws_env}):
            self.assertEqual(paths.workspace_source(), "env")
            self.assertEqual(
                os.path.normcase(paths.primary_workspace()),
                os.path.normcase(os.path.abspath(self.ws_env)),
            )

    def test_roots_list_changed_refreshes_roots(self):
        mcp_server.handle_request({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"capabilities": {"roots": {"listChanged": True}}},
        })
        mcp_server.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"})
        req1 = mcp_server.drain_outbound_requests()[0]["id"]
        mcp_server.handle_request({
            "jsonrpc": "2.0",
            "id": req1,
            "result": {"roots": [{"uri": Path(self.ws_a).as_uri()}]},
        })

        mcp_server.handle_request({
            "jsonrpc": "2.0",
            "method": "notifications/roots/list_changed",
        })
        outbound2 = mcp_server.drain_outbound_requests()
        self.assertEqual(len(outbound2), 1)
        req2 = outbound2[0]["id"]
        mcp_server.handle_request({
            "jsonrpc": "2.0",
            "id": req2,
            "result": {"roots": [{"uri": Path(self.ws_b).as_uri()}]},
        })
        self.assertEqual(
            [os.path.normcase(p) for p in paths.mcp_roots()],
            [os.path.normcase(os.path.abspath(self.ws_b))],
        )

    def test_client_without_roots_capability_sends_no_requests(self):
        mcp_server.handle_request({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"capabilities": {}},
        })
        mcp_server.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertEqual(mcp_server.drain_outbound_requests(), [])

    def test_file_uri_to_path_parses_local_and_rejects_remote(self):
        self.assertEqual(
            os.path.normcase(paths.file_uri_to_path(Path(self.ws_a).as_uri())),
            os.path.normcase(os.path.abspath(self.ws_a)),
        )
        cjk_dir = os.path.join(self.ws_a, "智云笔记")
        os.makedirs(cjk_dir, exist_ok=True)
        self.assertEqual(
            os.path.normcase(paths.file_uri_to_path(Path(cjk_dir).as_uri())),
            os.path.normcase(os.path.abspath(cjk_dir)),
        )
        self.assertIsNone(paths.file_uri_to_path("https://example.com/notes"))
        self.assertIsNone(paths.file_uri_to_path("file://evil.example/share"))

    def test_doctor_reports_workspace_and_warns_when_cwd_is_plugin_dir(self):
        clean_env = {
            k: v for k, v in os.environ.items() if k not in ("ZJU_WORKSPACE", "PWD")
        }
        old_cwd = os.getcwd()
        try:
            os.chdir(mcp_server.CURRENT_DIR)
            with mock.patch.dict(os.environ, clean_env, clear=True):
                report = mcp_server._doctor_report(False)
        finally:
            os.chdir(old_cwd)
        self.assertIn("工作区:", report)
        self.assertIn("来源 cwd", report)
        self.assertIn("当前工作区落在插件安装目录", report)


class TestBrowserLoginLauncherResilience(unittest.TestCase):
    def test_launcher_early_exit_with_live_cdp_succeeds(self):
        tmp = tempfile.TemporaryDirectory(prefix="zju-login-cdp-")
        self.addCleanup(tmp.cleanup)
        proc = mock.Mock()
        proc.poll.return_value = 21  # Windows Edge forwarding exit

        cdp = mock.Mock()
        cdp.call.return_value = {"targetInfos": [{"type": "page", "targetId": "t1"}]}

        cookie_calls = {"n": 0}

        def fake_cookies(_cdp):
            cookie_calls["n"] += 1
            if cookie_calls["n"] == 1:
                return []
            return [{"domain": ".zju.edu.cn", "name": "_token", "value": "tok-abc"}]

        with mock.patch.dict(os.environ, {"ZJU_LOGIN_DIR": tmp.name, "ZJU_LOGIN_STORAGE": "memory"}), \
                mock.patch.object(browser_login, "find_browser", return_value="msedge.exe"), \
                mock.patch.object(browser_login, "_windows_desktop_error", return_value=None), \
                mock.patch.object(browser_login, "_launch_browser", return_value=proc), \
                mock.patch.object(browser_login, "_wait_endpoint", return_value="ws://127.0.0.1:9222/devtools/browser/1"), \
                mock.patch.object(browser_login, "_Cdp", return_value=cdp), \
                mock.patch.object(browser_login, "_get_cookies", side_effect=fake_cookies), \
                mock.patch.object(browser_login, "_close_browser"), \
                mock.patch.object(browser_login, "_wipe_profile", return_value=(True, "")), \
                mock.patch("time.sleep"):
            result = browser_login.open_login_window("https://classroom.zju.edu.cn/livingroom?sub_id=1", timeout_s=30)
        self.assertEqual(result["names"], ["_token"])
        self.assertGreaterEqual(cookie_calls["n"], 2)

    def test_launcher_exit_with_no_live_pages_raises_closed(self):
        tmp = tempfile.TemporaryDirectory(prefix="zju-login-closed-")
        self.addCleanup(tmp.cleanup)
        proc = mock.Mock()
        proc.poll.return_value = 0

        cdp = mock.Mock()
        cdp.call.return_value = {"targetInfos": []}

        with mock.patch.dict(os.environ, {"ZJU_LOGIN_DIR": tmp.name, "ZJU_LOGIN_STORAGE": "memory"}), \
                mock.patch.object(browser_login, "find_browser", return_value="msedge.exe"), \
                mock.patch.object(browser_login, "_windows_desktop_error", return_value=None), \
                mock.patch.object(browser_login, "_launch_browser", return_value=proc), \
                mock.patch.object(browser_login, "_wait_endpoint", return_value="ws://127.0.0.1:9222/devtools/browser/1"), \
                mock.patch.object(browser_login, "_Cdp", return_value=cdp), \
                mock.patch.object(browser_login, "_get_cookies", return_value=[]), \
                mock.patch.object(browser_login, "_close_browser"):
            with self.assertRaises(browser_login.LoginError) as caught:
                browser_login.open_login_window("https://classroom.zju.edu.cn/livingroom?sub_id=1", timeout_s=30)
        self.assertEqual(caught.exception.reason, "closed")

    def test_launch_browser_sets_windows_show_normal_startupinfo(self):
        fake_si = mock.Mock()
        fake_si.dwFlags = 0
        fake_si.wShowWindow = 0
        with mock.patch.object(browser_login, "IS_WIN", True), \
                mock.patch.object(subprocess, "STARTUPINFO", return_value=fake_si, create=True), \
                mock.patch.object(subprocess, "STARTF_USESHOWWINDOW", 0x00000001, create=True), \
                mock.patch.object(subprocess, "Popen", return_value=mock.Mock()) as popen:
            browser_login._launch_browser("msedge.exe", "profile-dir", "https://classroom.zju.edu.cn")
        args = popen.call_args.args[0]
        self.assertIn("--new-window", args)
        kwargs = popen.call_args.kwargs
        self.assertIn("startupinfo", kwargs)
        self.assertTrue(kwargs["startupinfo"].dwFlags & 0x00000001)
        self.assertEqual(kwargs["startupinfo"].wShowWindow, 1)

    def test_isolated_desktop_blocks_hidden_browser_launch(self):
        with mock.patch.object(browser_login, "find_browser", return_value="msedge.exe"), \
                mock.patch.object(
                    browser_login,
                    "_windows_desktop_error",
                    return_value=("WinSta0", "exebox-test", "当前进程运行在隔离桌面，弹窗对用户不可见"),
                ), \
                mock.patch.object(browser_login, "_launch_browser") as launch:
            with self.assertRaises(browser_login.LoginError) as caught:
                browser_login.open_login_window("https://classroom.zju.edu.cn/", timeout_s=30)
        self.assertEqual(caught.exception.reason, "isolated_desktop")
        self.assertIn("zju_login", caught.exception.hint)
        launch.assert_not_called()

    def test_activate_login_window_restores_minimized_and_activates(self):
        cdp = mock.Mock()

        def fake_call(method, params=None, timeout=3.0):
            if method == "Target.getTargets":
                return {"targetInfos": [{"type": "page", "targetId": "page-1"}]}
            if method == "Browser.getWindowForTarget":
                return {"windowId": 42, "bounds": {"windowState": "minimized"}}
            return {}

        cdp.call.side_effect = fake_call
        browser_login._activate_login_window(cdp)
        called_methods = [call.args[0] for call in cdp.call.call_args_list]
        self.assertIn("Target.activateTarget", called_methods)
        self.assertIn("Browser.setWindowBounds", called_methods)
        bounds_call = next(c for c in cdp.call.call_args_list if c.args[0] == "Browser.setWindowBounds")
        self.assertEqual(bounds_call.args[1], {"windowId": 42, "bounds": {"windowState": "normal"}})


class TestXArrowMathConversion(unittest.TestCase):
    def test_xrightarrow_and_xleftarrow_convert_idempotently(self):
        cases = (
            r"X_n \xrightarrow{P} a",
            r"X_n \xrightarrow{d} N(0, 1)",
            r"X_n \xrightarrow[n \to \infty]{P} \mu",
            r"X_n \xrightarrow{\text{a.s.}} Y",
            r"A \xleftarrow{f} B",
            r"A \xrightarrow{} B",
        )
        for expr in cases:
            with self.subTest(expr=expr):
                converted, warnings = study_notes.latex_to_typst(expr)
                self.assertEqual(warnings, [], expr)
                again, warnings2 = study_notes.latex_to_typst(converted)
                self.assertEqual(again, converted)
                self.assertEqual(warnings2, [])
                self.assertTrue(study_notes._looks_like_typst_math(converted), converted)

    def test_note_lint_recognizes_xrightarrow_and_xleftarrow(self):
        md = "$X_n \\xrightarrow{P} a$ 与 $Y_n \\xleftarrow{f} b$"
        self.assertEqual(note_lint.unmapped_latex_commands(md), [])


if __name__ == "__main__":
    unittest.main()
