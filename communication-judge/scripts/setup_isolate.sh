#!/usr/bin/env bash
# setup_isolate.sh - 安装并配置 IOI isolate（沙箱 + cgroup）
#
# 用法: sudo ./scripts/setup_isolate.sh
# WSL 下建议以 root 运行一次；成功后普通用户即可使用 isolate --cg。

set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo "请使用 root 运行: sudo $0" >&2
    exit 1
fi

ROOT=$(cd "$(dirname "$0")/.." && pwd)
ISOLATE_VERSION="${CJ_ISOLATE_VERSION:-master}"

echo "[setup] 安装编译依赖..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq build-essential libcap-dev pkg-config git >/dev/null

if ! command -v isolate >/dev/null 2>&1; then
    echo "[setup] 从源码安装 isolate..."
    TMP=$(mktemp -d)
    git clone --depth 1 -b "$ISOLATE_VERSION" \
        https://github.com/ioi/isolate.git "$TMP/isolate" 2>/dev/null \
        || git clone --depth 1 https://github.com/ioi/isolate.git "$TMP/isolate"
    make -C "$TMP/isolate" install
    rm -rf "$TMP"
else
    echo "[setup] isolate 已安装: $(command -v isolate)"
fi

echo "[setup] 配置 subuid/subgid (用户 isolate)..."
if ! id isolate >/dev/null 2>&1; then
    useradd -r -M -s /usr/sbin/nologin isolate 2>/dev/null || true
fi
if ! grep -q '^isolate:' /etc/subuid 2>/dev/null; then
    echo 'isolate:100000:65536' >> /etc/subuid
fi
if ! grep -q '^isolate:' /etc/subgid 2>/dev/null; then
    echo 'isolate:100000:65536' >> /etc/subgid
fi

echo "[setup] 配置 cgroup v2 层级..."
mkdir -p /run/isolate/locks
pkill -f isolate-cg-keeper 2>/dev/null || true
sleep 0.5

CGROOT=""
if command -v isolate-cg-keeper >/dev/null 2>&1; then
    nohup isolate-cg-keeper >/var/log/isolate-cg-keeper.log 2>&1 &
    sleep 1
    if [ -f /run/isolate/cgroup ]; then
        CGROOT=$(cat /run/isolate/cgroup)
    fi
fi

if [ -z "$CGROOT" ] || [ ! -d "$CGROOT" ] || [[ "$CGROOT" == *init.scope* ]]; then
    # WSL / 无 systemd：手动创建 isolate.slice（需 cpuset 已在 subtree_control 中）
    if [ -f /sys/fs/cgroup/cgroup.controllers ]; then
        if grep -qw cpuset /sys/fs/cgroup/cgroup.controllers 2>/dev/null; then
            printf '%s\n' '+cpuset +memory +pids +cpu' \
                > /sys/fs/cgroup/cgroup.subtree_control 2>/dev/null || true
        fi
        if [ -d /sys/fs/cgroup/isolate.slice ] || mkdir -p /sys/fs/cgroup/isolate.slice 2>/dev/null; then
            printf '%s\n' '+cpuset +memory +pids +cpu' \
                > /sys/fs/cgroup/isolate.slice/cgroup.subtree_control 2>/dev/null || true
            mkdir -p /sys/fs/cgroup/isolate.slice/isolate.service 2>/dev/null || true
            if [ -f /sys/fs/cgroup/isolate.slice/isolate.service/cpuset.cpus ]; then
                CGROOT=/sys/fs/cgroup/isolate.slice/isolate.service
                echo "$CGROOT" > /run/isolate/cgroup
                chmod a+w "$CGROOT/cgroup.procs" 2>/dev/null || true
            fi
        fi
    fi
fi

echo "[setup] 验证环境..."
if command -v isolate-check-environment >/dev/null 2>&1; then
    isolate-check-environment || true
fi

if [ -f /run/isolate/cgroup ]; then
    echo "[setup] cgroup root: $(cat /run/isolate/cgroup)"
else
    echo "[setup] 错误: cgroup 仍未就绪，请检查 /var/log/isolate-cg-keeper.log" >&2
    exit 1
fi

# 冒烟：多进程 fork
BOX=1
WORK=$(mktemp -d)
echo 'int main(){return 0;}' | g++ -x c++ - -o "$WORK/t"
chmod a+rx "$WORK/t"
isolate --box-id=$BOX --cg --init >/dev/null 2>&1 || isolate --box-id=$BOX --init >/dev/null
if isolate --box-id=$BOX \
    --dir=/box="$WORK" --dir=/usr --dir=/lib --dir=/lib64 --dir=/bin \
    --cg --processes=8 --time=2 --mem=65536 \
    --run -- /box/t 2>/dev/null; then
    echo "[setup] isolate 多进程沙箱测试通过"
elif isolate --box-id=$BOX \
    --dir=/box="$WORK" --dir=/usr --dir=/lib --dir=/lib64 --dir=/bin \
    --time=2 --mem=65536 \
    --run -- /box/t 2>/dev/null; then
    echo "[setup] isolate 单进程沙箱可用（--cg 不可用，通信题 judge 需回退 rlimit）"
else
    echo "[setup] 警告: 沙箱测试失败，评测将使用 rlimit 模式" >&2
fi
isolate --box-id=$BOX --cg --cleanup >/dev/null 2>&1 || isolate --box-id=$BOX --cleanup >/dev/null 2>&1 || true
rm -rf "$WORK"

echo "[setup] 完成。运行 ./tests/test_phase2.sh 验证通信题评测。"
