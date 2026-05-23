#!/usr/bin/env bash
# 容器入口
# - 默认进入 bash 供调试
# - 传 'smoke' 参数则跑 smoke_test.sh
# - 其他参数原样 exec

set -eu

CMD=${1:-bash}

case "$CMD" in
    smoke)
        exec /opt/cj/tests/smoke_test.sh
        ;;
    sample)
        exec /opt/cj/scripts/run.sh \
            /opt/cj/problems/private-index \
            /opt/cj/problems/private-index/samples/communication.cpp \
            /opt/cj/problems/private-index/samples/communication.cpp
        ;;
    bash|sh)
        exec "$CMD"
        ;;
    *)
        exec "$@"
        ;;
esac
