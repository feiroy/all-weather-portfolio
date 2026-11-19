#!/usr/bin/env python
"""把当天收益简报发到邮箱（走企业微信邮件），给定时任务用。

2026-11-19 用户：「发邮件吧」—— 企业微信里的消息他找不到，微信插件也没开成，
邮件是他手机上一定会弹通知的通道。内容和企业微信那条完全同源（`brief.py::build_mail`），
不另算一遍，避免两个渠道的数字打架。

收件人：环境变量 `AW_MAIL_TO`，默认 QQ 邮箱（用户 2026-11-19 指定「只发 qq 邮箱」）。多个用逗号分隔。

发信前会先补一次数据（`--no-refresh` 可关）：数据日不是今天时，简报只能诚实地写
「今天的净值还没出来」，天天如此这个推送就等于没发。这里调的是和「更新数据」按钮
同一个 `_do_update()`，不另写取数逻辑。
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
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


def _asof_list(now) -> list[tuple[str, str]]:
    """[(账户名, 数据日)]：判断要不要先补数据，别的什么都不做。"""
    from allweather import accounts as AC
    import api.server as S

    out = []
    for a in AC.list_accounts():
        P, _ = S._portfolio(a["id"])
        out.append((a.get("name") or a["id"], str(P.summary().get("asof") or "")))
    return out


def _refresh(now) -> str:
    """数据不是今天的就补一次。返回一行给人看的过程说明（进日志、不进邮件）。"""
    stale = [f"{n} {d[5:].replace('-', '/')}" for n, d in _asof_list(now) if d != f"{now:%Y-%m-%d}"]
    if not stale:
        return "数据已是今天，跳过更新"
    import api.server as S

    t0 = time.time()
    try:
        S._do_update()
    except Exception as e:  # noqa: BLE001  补数据失败不该连邮件一起吞掉
        return f"补数据没成功（{str(e)[:100]}），按现有数据发"
    errs = [e for e in (S._UPD.get("errors") or []) if e]
    msg = f"已补数据（{int(time.time() - t0)}s，原数据日 {'、'.join(stale)}）"
    if errs:
        msg += f"，{len(errs)} 条提示：{errs[0][:80]}"
    return msg


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="把当天收益简报发到邮箱")
    ap.add_argument("--no-refresh", action="store_true", help="不先补数据（默认会先补一次）")
    ap.add_argument("--dry-run", action="store_true", help="只打印正文，不发邮件、不补数据")
    args = ap.parse_args(argv)

    import pandas as pd

    brief = _brief()
    now = pd.Timestamp.now()
    if not args.no_refresh and not args.dry_run:
        try:
            print(_refresh(now), file=sys.stderr)
        except Exception as e:  # noqa: BLE001  探测数据日失败也不拦着发信
            print(f"检查数据日失败（{str(e)[:100]}），按现有数据发", file=sys.stderr)
    # 优先 HTML 版（带涨跌色、卡片排版）；万一哪天回退到没有它的旧实现，仍发 Markdown
    html_fn = getattr(brief, "build_mail_html", None)
    body, ctype = (html_fn(now), "html") if html_fn else (brief.build_mail(now), "markdown")
    subject = f"收益简报 {now:%m/%d}"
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
