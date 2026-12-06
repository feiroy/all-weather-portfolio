#!/usr/bin/env python
"""把当天收益简报发到邮箱（走企业微信邮件），给定时任务用。

2026-11-19 用户：「发邮件吧」—— 企业微信里的消息他找不到，微信插件也没开成，
邮件是他手机上一定会弹通知的通道。内容和企业微信那条完全同源（`brief.py::build_mail`），
不另算一遍，避免两个渠道的数字打架。

收件人：环境变量 `AW_MAIL_TO`，默认 QQ 邮箱（用户 2026-11-19 指定「只发 qq 邮箱」）。多个用逗号分隔。

**只读，不拉数据**（用户 2026-11-25：「拉数据和查数据互不影响」）。
缓存里有什么就报什么，没出的照原样写「待公布」。补数据归 H5 服务里的整点任务
（`api/server.py::_auto_loop`，08 / 18~23 点各一次），两条腿不互相等、也不互相改判据 ——
之前正是发信时顺手插了一次「要不要补」，才把「账户 asof 是今天」当成「每只都到今天」，
晚出的场外基金天天显示「待公布」。
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(1, str(ROOT / "streamlit_app"))

MAIL_TO = [x.strip() for x in os.environ.get("AW_MAIL_TO", "1004013491@qq.com").split(",") if x.strip()]


def _brief():
    spec = importlib.util.spec_from_file_location("aw_brief", ROOT / "scripts" / "brief.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="把当天收益简报发到邮箱")
    ap.add_argument("--dry-run", action="store_true", help="只打印正文，不发邮件")
    args = ap.parse_args(argv)

    import pandas as pd

    brief = _brief()
    now = pd.Timestamp.now()
    # 优先 HTML 版（带涨跌色、卡片排版）；万一哪天回退到没有它的旧实现，仍发 Markdown
    html_fn = getattr(brief, "build_mail_html", None)
    body, ctype = (html_fn(now), "html") if html_fn else (brief.build_mail(now), "markdown")
    # 主题跟正文同一个「报告日」：凌晨 1 点发的是前一天的收益，主题不能写成当天
    # （`brief.report_day`，见 scripts/brief.py）
    day = getattr(brief, "report_day", lambda t: t)(now)
    subject = f"收益简报 {day:%m/%d}"
    if args.dry_run:
        print(body)
        return 0

    # 正文文件必须落在 CLI 允许的目录里（项目目录或 /private/tmp）；
    # 系统默认的 /var/folders/... 会被拒（893006 目标路径超出可访问范围）
    base = Path("/private/tmp") if Path("/private/tmp").exists() else ROOT
    suffix = ".html" if ctype == "html" else ".md"
    with tempfile.NamedTemporaryFile("w", suffix=suffix, delete=False, encoding="utf-8", dir=base) as f:
        f.write(body)
        path = f.name
    try:
        payload = {
            "to": {"emails": MAIL_TO},
            "subject": subject,
            "file_path": path,
            "content_type": ctype,
        }
        r = subprocess.run(["wecom-cli", "mail", "send", "--json",
                            json.dumps(payload, ensure_ascii=False)],
                           capture_output=True, text=True)
        out = (r.stdout or "").strip()
        err = (r.stderr or "").strip()
        # CLI 有时 exit 0 却回一段错误 JSON（如 893006 路径超范围），所以要看内容：
        # 只要出现 "code" 字段就当成失败，否则某天会「静默成功」而其实没发出去。
        if r.returncode != 0 or '"code"' in out:
            print(f"发送失败：{err or out[-400:]}")
            return 1
        # 成功时 stdout 是一大段 JSON（含安全提示），只回一行可读结论给定时任务
        print(f"已发送「{subject}」→ {', '.join(MAIL_TO)}")
        return 0
    finally:
        Path(path).unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
