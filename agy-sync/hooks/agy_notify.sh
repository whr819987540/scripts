#!/usr/bin/env bash
# Antigravity CLI (agy) hook 入口：Linux / macOS 机器上 hooks.json 统一写
#   bash "<AGY_DIR>/hooks/agy_notify.sh"
# 由这里决定这台机器跑哪个脚本、用哪个 Python，参数和 stdin 原样传过去。
#
# 跑哪个脚本：
#   - 不是 Windows，且同目录有 agy_notify_remote.py（如 Ubuntu 上经 ssh 把通知交给 Windows 中继的机器）：
#     跑 agy_notify_remote.py。它复用 agy_notify.py，只把 toast / ntfy 改为写 ~/.cc/notify/events.jsonl。
#     agy_notify_remote.py 是机器专属的，不在仓库里、也不同步，有没有它就决定了这台机器的角色。
#   - 其他情况（Windows、没有 agy_notify_remote.py 的机器）跑 agy_notify.py。
#   - 带参数的调用（phone status / --ntfy ...）总是交给 agy_notify.py（--later 除外）。
#
# 用哪个 Python：按 python3、python、py 的顺序挑第一个不在 WindowsApps 里的解释器。

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

script="$here/agy_notify.py"
case "$(uname -s 2>/dev/null)" in
  MINGW* | MSYS* | CYGWIN*) ;;
  *)
    if [ -f "$here/agy_notify_remote.py" ] && { [ $# -eq 0 ] || [ "${1:-}" = "--later" ]; }; then
      script="$here/agy_notify_remote.py"
    fi
    ;;
esac

for cand in python3 python py; do
  p="$(command -v "$cand" 2>/dev/null)" || continue
  [ -n "$p" ] || continue
  case "$p" in *WindowsApps*) continue ;; esac
  if [ "$cand" = "py" ]; then
    exec "$p" -3 -I "$script" "$@"
  fi
  exec "$p" -I "$script" "$@"
done

echo "agy_notify: 找不到可用的 Python 3（试过 python3、python、py）" >&2
exit 1
