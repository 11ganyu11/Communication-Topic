# 算法竞赛通信题在线评测系统原型

本项目是面向算法竞赛通信题（Communication Task）的在线评测系统原型。系统只聚焦通信题的录入、测试数据管理、代码提交、双进程交互评测与结果日志展示，不包含普通用户账号、排行榜、公告、比赛等完整 OJ 社区功能，但保留管理员登录用于题目维护与运维。

核心评测模型为 Alice、Bob、Manager 三进程结构：选手提交的代码分别以 Alice / Bob 身份运行，题目自带的 `checker.cpp` 作为 Manager 控制通信过程、读取测试数据并输出 verdict。

## 功能概览

### 前端

- 通信题编辑界面：支持题干、交互协议、角色/进程模型、通信格式、消息约束、样例、checker、资源限制。
- 交互测试数据管理：支持 zip 批量追加/替换、手动新增、测试点预览、删除、分值配置。
- 多语言代码提交：支持 C、C++、Python、Java；函数式 C++ 通信题可提供选手头文件。
- 提交记录列表：支持昵称模糊搜索、题目筛选、状态/语言筛选与分页浏览。
- 评测结果展示：展示状态、分数、每个测试点得分/耗时/内存/失败原因、源码高亮、通信过程轨迹与完整评测日志。
- 评测队列运维：展示队列状态、worker 状态、卡住任务恢复、按题批量重测。
- 管理员登录：仅管理员可新增、编辑、删除题目，并管理测试点与评测队列。

### 后端

- SQLite 存储通信题、提交记录与持久化评测队列。
- `problem.json` 加载题目元数据、测试点、资源限制与协议说明。
- `compile.sh` / `compile_function_cpp.sh` 统一处理多语言编译与可执行文件生成。
- `judge.cpp` 负责 fork、pipe、双向通信、资源限制、超时控制与 verdict 汇总。
- `cj_service.py` 提供 CLI / JSON 评测接口，并组织编译、运行和测试点结果解析。
- 安全隔离包含 isolate/cgroup（可用时）、rlimit、禁网、进程数限制、文件大小限制与 seccomp(auto)。
- Flask worker 异步调度评测任务，提交后页面轮询结果。

## 目录结构

```text
communication-judge/
├── manager/
│   ├── judge.cpp              # 外层通信调度器：fork + pipe + rlimit + seccomp
│   ├── protocol.hpp           # checker 编写辅助库
│   └── Makefile
├── problems/
│   └── guess-number/
│       ├── problem.json       # 题目元数据、协议、限制、测试点
│       ├── checker.cpp        # Manager / checker
│       ├── testdata/*.in      # 测试输入
│       └── samples/           # 示例提交
├── scripts/
│   ├── compile.sh             # 多语言编译入口
│   ├── compile_function_cpp.sh
│   ├── run.sh                 # 评测 CLI / JSON 入口
│   ├── cj_service.py          # 评测服务
│   └── isolate_sandbox.sh     # isolate 包装
├── web/
│   ├── app.py                 # Flask 入口
│   ├── models.py              # SQLite schema
│   ├── routes_problems.py     # 通信题与测试点
│   ├── routes_submissions.py  # 提交、结果、队列
│   ├── routes_admin.py        # 原型运维概览
│   └── templates/             # 前端页面
├── tests/
└── docker/
```

## 快速启动

推荐在 WSL2 / Linux / Docker 中运行。Windows 原生可以打开页面，但评测依赖 `bash`、`g++`、`fork/pipe` 等 Linux 能力。

### 本地运行

```bash
cd communication-judge

# 编译评测内核
make -C manager

# 启动 Web
cd web
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python seed.py
python app.py
```

浏览器打开：

```text
http://127.0.0.1:5000/
```

### Docker

```bash
cd communication-judge
docker build -t cj-judge -f docker/Dockerfile .
docker run --rm cj-judge smoke
```

## 题目格式

每道通信题对应 `problems/<problem-dir>/` 目录，至少包含：

- `problem.json`：题目标题、协议说明、测试点、资源限制、提交模式。
- `checker.cpp`：Manager 程序，负责与 Alice/Bob 通信并输出 verdict。
- `testdata/*.in`：交互测试输入。

出题人编写 checker 时建议先阅读 [通信题 checker 编写要求手册](docs/CHECKER_GUIDE.md)。新题可直接使用 `manager/checkerlib.hpp` 提供的输入解析、消息转发、答案解析和判定辅助函数。

`problem.json` 示例：

```json
{
  "name": "guess-number",
  "title": "猜数字",
  "type": "communication",
  "submission_model": "process_io",
  "protocol": {
    "mode": "line_text",
    "description": "Alice 发送二进制位，Bob 输出猜测值",
    "communication_format": "BIT 0 / BIT 1 / DONE，每条消息后必须 flush"
  },
  "limits": {
    "tl_alice_sec": 1.0,
    "tl_bob_sec": 1.0,
    "tl_manager_sec": 5.0,
    "ml_alice_mb": 256,
    "ml_bob_mb": 256,
    "ml_manager_mb": 256
  },
  "testcases": [
    { "input": "testdata/1.in", "score": 50 },
    { "input": "testdata/2.in", "score": 50 }
  ]
}
```

提交模式：

- `process_io`：选手代码自己写 `main`，通过 stdin/stdout 与 Manager 通信。
- `cpp_functions`：选手只实现 Alice/Bob 函数，不写 `main`，系统自动生成 wrapper。

## 管理员登录

默认管理员账号为 `admin / admin`。可通过环境变量修改：

```bash
export ADMIN_USERNAME=admin
export ADMIN_PASSWORD=change-me
```

未登录时只能浏览已发布通信题、查看提交记录与提交代码；新增、编辑、删除题目以及测试点和队列管理都需要管理员登录。

## 通信协议

### 行协议

Manager 视角的 fd 布局：

- `fd 3`：读取 Alice 输出。
- `fd 4`：写入 Alice 输入。
- `fd 5`：读取 Bob 输出。
- `fd 6`：写入 Bob 输入。

选手程序通过标准输入输出通信，必须在每条消息后 flush。

### 二进制协议

`manager/protocol.hpp` 提供二进制帧收发辅助函数。默认帧格式为：

```text
uint32 little-endian length + payload
```

可在 `problem.json` 中写入：

```json
"protocol": { "mode": "binary_u32le" }
```

## Verdict

`checker.cpp` 最后一行输出 verdict：

- `AC <score> <message>`：通过。
- `WA <message>`：答案错误或通信协议不满足。
- `PE <message>`：输出格式错误。
- `TLE <message>`：超时。
- `MLE <message>`：内存超限。
- `RE <message>`：运行错误或评测器异常。
- `CE <message>`：编译错误，由上层编译阶段产生。

## JSON 评测接口

```bash
./scripts/run.sh --json <<'EOF'
{
  "problem_dir": "problems/guess-number",
  "alice_src": "problems/guess-number/samples/communication.cpp",
  "bob_src": "problems/guess-number/samples/communication.cpp",
  "test_index": null,
  "sandbox": true
}
EOF
```

响应字段包含：

- `status`
- `score`
- `detail`
- `testcases`
- `sandbox`
- `elapsed_sec`
- `raw_log`

## 安全隔离

当前原型提供多层限制：

- isolate/cgroup：环境可用时启用文件系统、进程与资源隔离。
- rlimit：CPU、内存、栈、文件大小、进程/线程数限制。
- 禁网：Linux 下默认对选手子进程尝试 `unshare(CLONE_NEWNET)`。
- seccomp(auto)：默认对 C/C++ 等原生 ELF 选手进程与 checker 启用 seccomp-BPF；Python/Java 包装脚本默认跳过 seccomp，继续使用 isolate/rlimit/禁网约束。

常用环境变量：

```bash
CJ_SANDBOX=0              # 禁用 isolate，仅使用 rlimit
CJ_SECCOMP=auto           # auto / 0 / 1
CJ_NO_NET=1               # 默认禁网
CJ_MAX_PROC=256           # 进程/线程数限制
CJ_FSIZE_KB=65536         # 最大输出文件大小
CJ_TRACE_COMM=1           # 输出通信过程轨迹，0 可关闭
CJ_TRACE_PAYLOAD_MAX=240  # 单条通信内容在日志中的展示上限
JUDGE_WORKERS=1           # Web 评测 worker 数
```

安装 isolate：

```bash
sudo ./scripts/setup_isolate.sh
```

WSL2 默认可能缺少 cpuset cgroup，此时系统会回退到 `rlimit-only`，评测仍可运行。

## Web 评测流程

1. 在“录入题目”页面填写题干、协议、checker 与测试点。
2. 在题目详情页进入“提交”，上传或粘贴代码。
3. 提交记录进入 SQLite 持久化队列，worker 异步评测。
4. 结果页轮询 `/submission/<id>/status`。
5. 评测完成后展示测试点详情、通信轨迹、源码与完整日志。

## 测试

```bash
# Python 路由与队列冒烟测试
web/.venv/bin/python tests/test_admin_routes.py
web/.venv/bin/python tests/test_web_judge.py

# 通信评测烟测
bash tests/smoke_test.sh
bash tests/test_phase2.sh
bash tests/test_new_problems.sh
```

## 已知限制

- 本项目是系统原型，不实现普通用户系统和比赛系统。
- SQLite 队列适合原型与单机演示，高并发部署可替换为 Redis/Celery/RQ。
- 沙盒已包含多层限制，但生产环境仍建议放入独立容器、专用评测机和更严格的文件系统策略。
