# 通信题评测器运行环境
# 构建：  docker build -t cj-judge -f docker/Dockerfile .
# 运行：  docker run --rm -it cj-judge bash
#
# 镜像内目录:
#   /opt/cj/                   通信题评测器源码（构建时复制进来）
#   /opt/cj/bin/judge          外层调度器二进制
#   /opt/cj/scripts/run.sh     一键测评脚本入口
FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        g++ \
        make \
        python3 \
        python3-dev \
        openjdk-17-jdk-headless \
        ca-certificates \
        coreutils \
        bash \
        git \
        libcap-dev \
        pkg-config \
        && rm -rf /var/lib/apt/lists/*

# IOI isolate 沙箱（namespaces + cgroups）
RUN git clone --depth 1 https://github.com/ioi/isolate.git /tmp/isolate && \
    make -C /tmp/isolate install && \
    rm -rf /tmp/isolate

# 创建非 root 用户跑评测（更安全；MVP 阶段也方便后续接沙箱）
RUN useradd -m -u 1000 -s /bin/bash judge

WORKDIR /opt/cj
COPY --chown=judge:judge . /opt/cj/

# 修正 Windows 编辑器写出的 CRLF 行尾（否则 bash/make 会报错）
RUN find /opt/cj -type f \( \
        -name '*.sh' -o -name 'Makefile' -o \
        -name '*.cpp' -o -name '*.hpp' -o \
        -name '*.py' -o -name '*.java' \
    \) -exec sed -i 's/\r$//' {} + && \
    chmod +x /opt/cj/scripts/*.sh /opt/cj/tests/*.sh /opt/cj/docker/*.sh && \
    chmod +x /opt/cj/scripts/cj_service.py

# 预编译 judge 二进制
RUN make -C /opt/cj/manager && \
    chown -R judge:judge /opt/cj

USER judge
ENV PATH=/opt/cj/scripts:$PATH

ENTRYPOINT ["/opt/cj/docker/entrypoint.sh"]
CMD ["bash"]
