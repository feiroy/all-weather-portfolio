"""发邮件那条腿：收件人、dry-run、失败判定，以及「发信不拉数据」。

用户 2026-11-19：「1004013491@qq.com，只发qq邮箱」。
用户 2026-11-25：「拉数据和查数据互不影响」—— 所以这里还要守第五件事：
发信只读缓存，不许顺手触发任何更新（补数据归 H5 服务里的整点任务 `_auto_loop`）。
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

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "scripts" / "mail_brief.py"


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


class SendCase(unittest.TestCase):
    def _run(self, m, argv, stdout=None, returncode=0):
        buf = io.StringIO()
        with patch.object(m, "_brief", lambda: _brief()), \
             patch.object(m, "subprocess", SimpleNamespace(
                 run=lambda *a, **k: SimpleNamespace(returncode=returncode, stdout=stdout or '{"ok": true}', stderr=""))), \
             redirect_stdout(buf):
            rc = m.main(argv)
        return rc, buf.getvalue()

    def test_reads_only_never_updates(self):
        """发信这条腿不许拉数据：整点任务自己会补，发信时顺手补会把两件事耦在一起。"""
        m = _load()
        with patch("api.server._do_update") as upd:
            rc, _out = self._run(m, [])
        self.assertEqual(rc, 0)
        upd.assert_not_called()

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
        rc, out = self._run(m, [])
        self.assertEqual(rc, 0)
        self.assertIn("已发送", out)
        self.assertIn("1004013491@qq.com", out, "automation 的 prompt 认这一行做成功特征")

    def test_code_field_means_failure(self):
        m = _load()
        rc, out = self._run(m, [], stdout='{"code": 893006, "message": "路径超范围"}')
        self.assertEqual(rc, 1, "exit 0 但回错误 JSON，也算没发出去")
        self.assertIn("发送失败", out)

    def test_sends_html_body(self):
        """2026-11-19 起正文发 HTML（卡片 + 涨跌色），不再发 Markdown 表格。"""
        import json
        m = _load()
        seen = {}

        def fake_run(cmd, **kw):
            seen["payload"] = json.loads(cmd[-1])
            return SimpleNamespace(returncode=0, stdout='{"ok": true}', stderr="")

        with patch.object(m, "_brief", lambda: _brief()), \
             patch.object(m, "subprocess", SimpleNamespace(run=fake_run)), \
             redirect_stdout(io.StringIO()):
            self.assertEqual(m.main([]), 0)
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
             patch.object(m, "subprocess", SimpleNamespace(run=fake_run)), \
             redirect_stdout(io.StringIO()):
            self.assertEqual(m.main([]), 0)
        self.assertEqual(seen["payload"]["content_type"], "markdown")
        self.assertTrue(seen["payload"]["file_path"].endswith(".md"))


if __name__ == "__main__":
    unittest.main()
