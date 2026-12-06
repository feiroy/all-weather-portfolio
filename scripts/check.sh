#!/usr/bin/env bash
# 开发结束必跑：单元测试 + 账户数字体检 + 服务运行态。
#
#   bash scripts/check.sh                   # 或 ./scripts/check.sh
#
# 体检和运行态是两件事，别混：
#   doctor.py         账户的「数字对不对」（净值停在哪天、口径自洽）—— 用户看
#   runtime_check.py  代码的「进程跑得对不对」（常驻进程缓存失效）—— 改代码的人看
#
# 任何一项红都返回 1。不要用「环境问题」「不影响」绕过 —— 先看堆栈、先试着修。
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

PY=./myenv/bin/python
[ -x "$PY" ] || PY=python3
fail=0

echo "== 单元测试"
if ! "$PY" -m pytest tests -q; then
  fail=1
  echo "!! 单测没全过"
fi

echo
echo "== 账户数字（体检）"
if ! "$PY" scripts/doctor.py; then
  fail=1
  echo "!! 自检有红项（先试 scripts/doctor.py --fix）"
fi

echo
echo "== 服务运行态（代码）"
if ! "$PY" scripts/runtime_check.py; then
  fail=1
  echo "!! 常驻进程没跟上磁盘数据，重启接口服务：SKIP_BUILD=1 scripts/run_h5.sh"
fi

echo
if [ "$fail" -eq 0 ]; then
  echo "全部通过"
else
  echo "有失败项，看上面的输出"
fi
exit "$fail"
