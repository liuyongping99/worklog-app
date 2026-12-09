#!/usr/bin/env bash
# 临时脚本：posted-order-edit 分支浏览器实测全流程（5051 副本实例）
#   1. 重置临时库（删 _bt5051.db → init_db 重建）
#   2. 播种实测数据
#   3. 起 5051 实例
#   4. 跑 Playwright 实测
#   5. 停实例
# ⚠️ 全程不碰生产库 D:\worklog-app\worklog.db，也不碰生产 upload\
set -u
WT=/d/worklog-app/.claude/worktrees/posted-order-edit
cd "$WT" || exit 1

export WORKLOG_DB="$WT/_bt5051.db"
export PYTHONUTF8=1

echo "=== [1/4] 重置临时库 + 播种数据（一次跑完，不要跑两次）==="
BT_RESET=1 python _seed_5051.py || exit 1

echo "=== [3/4] 起 5051 ==="
python _start_5051.py > /tmp/bt5051.log 2>&1 &
SRV=$!
sleep 12
curl -s -o /dev/null -w "health=%{http_code}\n" http://127.0.0.1:5051/login

echo "=== [4/4] 浏览器实测 ==="
python _browser_test_5051.py
RC=$?

kill $SRV 2>/dev/null
sleep 2
echo "=== 服务日志尾部 ==="
tail -15 /tmp/bt5051.log
echo "=== RESULT rc=$RC ==="
exit $RC
