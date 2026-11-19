"""发邮件那条腿：收件人、补数据、dry-run、失败判定。

用户 2026-11-19：「1004013491@qq.com，只发qq邮箱」。
所以这里守四件事：

- 默认收件人就是那个 QQ 邮箱，`AW_MAIL_TO` 能覆盖（多个用逗号）；
- 数据日不是今天就先补一次（`_do_update`），是今天就不补 —— 别每封都白跑 40 秒；
- `--dry-run` 只打印正文，**一根邮件都不许发**；
- CLI 输出里带 `"code"` 就算失败（它 exit 0 却报错的坑）。
"""
from __future__ import annotations

import importlib.util
import io
import os
import pathlib
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "scripts" / "mail_brief.py"

TODAY = "2026-11-19"
YDAY = "2026-11-18"


def _load():
    """每次重新执行一遍模块：`MAIL_TO` 是模块级常量，改环境变量必须重新加载。"""
    spec = importlib.util.spec_from_file_location("aw_mail_brief", SRC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _brief(body="# 收益简报 · 2026年11月19日\n\n| 今日收益 | 累计收益 |\n|---|---|\n| **+1.00**（+0.01%） | **+2.00**（+0.02%） |\n"):
    return SimpleNamespace(build_mail=lambda now: body,
                           build_mail_html=lambda now: f"<div>今日收益</div>{body}")


class MailToCase(unittest.TestCase):
    def test_default_is_qq(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AW_MAIL_TO", None)
            self.assertEqual(_load().MAIL_TO, ["1004013491@qq.com"])

    def test_env_override_multi(self):
        with patch.dict(os.environ, {"AW_MAIL_TO": " a@qq.com , b@qq.com ,"}, clear=False):
            self.assertEqual(_load().MAIL_TO, ["a@qq.com", "b@qq.com"])


class RefreshCase(unittest.TestCase):
    def test_skip_when_fresh(self):
        m = _load()
        with patch.object(m, "_asof_list", lambda now: [("我的账户", TODAY)]), \
             patch("api.server._do_update") as upd:
            msg = m._refresh(pd.Timestamp("2026-11-19 21:50"))
        self.assertIn("跳过", msg)
        upd.assert_not_called()

    def test_runs_when_stale(self):
        m = _load()
        called = []

        def fake_update():
            called.append(1)
            import api.server as S
            S._UPD["errors"] = []

        with patch.object(m, "_asof_list", lambda now: [("我的账户", YDAY)]), \
             patch("api.server._do_update", side_effect=fake_update), \
             patch("api.server._UPD", {"errors": []}):
            msg = m._refresh(pd.Timestamp("2026-11-19 21:50"))
        self.assertEqual(len(called), 1, "数据日是昨天，必须补一次")
        self.assertIn("已补数据", msg)
        self.assertIn("11/18", msg, "过程说明里要带上原来的数据日，出问题好查")

    def test_update_crash_still_returns_message(self):
        m = _load()
        with patch.object(m, "_asof_list", lambda now: [("我的账户", YDAY)]), \
             patch("api.server._do_update", side_effect=RuntimeError("断网")):
            msg = m._refresh(pd.Timestamp("2026-11-19 21:50"))
        self.assertIn("补数据没成功", msg)
        self.assertIn("断网", msg)


class SendCase(unittest.TestCase):
    def _run(self, m, argv, stdout=None, returncode=0):
        buf = io.StringIO()
        with patch.object(m, "_brief", lambda: _brief()), \
             patch.object(m, "_asof_list", lambda now: [("我的账户", TODAY)]), \
             patch.object(m, "subprocess", SimpleNamespace(
                 run=lambda *a, **k: SimpleNamespace(returncode=returncode, stdout=stdout or '{"ok": true}', stderr=""))), \
             redirect_stdout(buf):
            rc = m.main(argv)
        return rc, buf.getvalue()

    def test_dry_run_sends_nothing(self):
        m = _load()
        sent = []
        buf = io.StringIO()
        with patch.object(m, "_brief", lambda: _brief()), \
             patch.object(m, "subprocess", SimpleNamespace(run=lambda *a, **k: sent.append(1))), \
             redirect_stdout(buf):
            rc = m.main(["--dry-run"])
        self.assertEqual(rc, 0)
        self.assertEqual(sent, [], "dry-run 不许真发")
        self.assertIn("今日收益", buf.getvalue(), "dry-run 要把正文打出来，改排版靠它")

    def test_ok_message_names_recipient(self):
        m = _load()
        rc, out = self._run(m, ["--no-refresh"])
        self.assertEqual(rc, 0)
        self.assertIn("已发送", out)
        self.assertIn("1004013491@qq.com", out, "automation 的 prompt 认这一行做成功特征")

    def test_code_field_means_failure(self):
        m = _load()
        rc, out = self._run(m, ["--no-refresh"], stdout='{"code": 893006, "message": "路径超范围"}')
        self.assertEqual(rc, 1, "exit 0 但回错误 JSON，也算没发出去")
        self.assertIn("发送失败", out)

    def test_no_refresh_skips_update(self):
        m = _load()
        with patch("api.server._do_update") as upd:
            self._run(m, ["--no-refresh"])
        upd.assert_not_called()

    def test_sends_html_body(self):
        """2026-11-19 起正文发 HTML（卡片 + 涨跌色），不再发 Markdown 表格。"""
        import json
        m = _load()
        seen = {}

        def fake_run(cmd, **kw):
            seen["payload"] = json.loads(cmd[-1])
            return SimpleNamespace(returncode=0, stdout='{"ok": true}', stderr="")

        with patch.object(m, "_brief", lambda: _brief()), \
             patch.object(m, "_asof_list", lambda now: [("我的账户", TODAY)]), \
             patch.object(m, "subprocess", SimpleNamespace(run=fake_run)), \
             redirect_stdout(io.StringIO()):
            self.assertEqual(m.main(["--no-refresh"]), 0)
        self.assertEqual(seen["payload"]["content_type"], "html")
        self.assertTrue(seen["payload"]["file_path"].endswith(".html"),
                        "正文文件后缀要跟 content_type 对上，否则 CLI 会当 Markdown 解析")

    def test_falls_back_to_markdown(self):
        """万一 build_mail_html 不在了，仍要发出去（只是没颜色）。"""
        import json
        m = _load()
        seen = {}
        md_only = SimpleNamespace(build_mail=lambda now: "# 收益简报 · 2026年11月19日\n\n今日收益 +1.00\n")

        def fake_run(cmd, **kw):
            seen["payload"] = json.loads(cmd[-1])
            return SimpleNamespace(returncode=0, stdout='{"ok": true}', stderr="")

        with patch.object(m, "_brief", lambda: md_only), \
             patch.object(m, "_asof_list", lambda now: [("我的账户", TODAY)]), \
             patch.object(m, "subprocess", SimpleNamespace(run=fake_run)), \
             redirect_stdout(io.StringIO()):
            self.assertEqual(m.main(["--no-refresh"]), 0)
        self.assertEqual(seen["payload"]["content_type"], "markdown")
        self.assertTrue(seen["payload"]["file_path"].endswith(".md"))

    def test_probe_crash_still_sends(self):
        m = _load()
        buf = io.StringIO()
        with patch.object(m, "_brief", lambda: _brief()), \
             patch.object(m, "_asof_list", side_effect=RuntimeError("读不到账户")), \
             patch.object(m, "subprocess", SimpleNamespace(
                 run=lambda *a, **k: SimpleNamespace(returncode=0, stdout='{"ok": true}', stderr=""))), \
             redirect_stdout(buf):
            rc = m.main([])
        self.assertEqual(rc, 0, "查不到数据日也得把邮件发出去（正文会自己说净值没出）")
        self.assertIn("已发送", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
