# 算法竞赛通信题在线评测系统原型

本项目是面向算法竞赛通信题（Communication Task）的在线评测系统原型。系统只聚焦通信题的录入、测试数据管理、代码提交、双进程交互评测与结果日志展示，不包含普通用户账号、排行榜、公告、比赛等完整 OJ 社区功能，但保留管理员登录用于题目维护与运维。

核心评测模型为 Alice、Bob、Manager 三进程结构：选手提交的代码分别以 Alice / Bob 身份运行，题目自带的 `checker.cpp` 作为 Manager 控制通信过程、读取测试数据并输出 verdict。

## 功能概览

### 前端

- 通信题编辑界面：支持题干、Markdown 实时预览、协议模板、交互协议、角色/进程模型、通信格式、消息约束、样例、checker 模板、资源限制。
- 交互测试数据管理：支持 zip 批量追加/替换、手动新增、测试点预览、删除、分值配置、格式校验与示例源码逐点自测。
- checker 在线自测：管理员可在题目页选择 samples 示例或临时粘贴 Alice/Bob 源码，运行全部/单个正式测试点或临时测试点，并查看通信日志。
- 发布前校验：发布题目前检查题面、协议说明、checker 编译、测试点文件/分值、函数式头文件与示例源码自测；校验失败时自动保留为草稿。
- 多语言代码提交：支持 C、C++、Python、Java；函数式 C++ 通信题可提供选手头文件。
- 提交记录列表：支持昵称模糊搜索、题目筛选、状态/语言筛选与分页浏览。
- 评测结果展示：展示状态、分数、每个测试点得分/耗时/内存/失败原因、源码高亮、按测试点展开的通信轨迹与完整评测日志；通信轨迹同时包含协议接口层与底层 fd 转发层，二进制数据可展开十六进制视图。
- 评测队列运维：展示队列状态、worker 状态、卡住任务恢复、按题批量重测。
- 管理员登录：仅管理员可新增、编辑、删除题目，并管理测试点与评测队列。

### 后端

- SQLite 存储通信题、提交记录与持久化评测队列。
- `problem.json` 加载题目元数据、测试点、资源限制与协议说明。
- `compile.sh` / `compile_function_cpp.sh` 统一处理多语言编译与可执行文件生成。
- `judge.cpp` 负责 fork、pipe、双向通信、资源限制、超时控制与 verdict 汇总。
- `judge.cpp` 的父进程会代理 Alice/Bob 与 Manager 之间的 fd 通信并记录底层 trace，即使 checker 直接读写 fd 也能保留通信块日志。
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
│   └── private-index/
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

## 系统架构

```mermaid
flowchart LR
    A[管理员后台] --> B[题目管理]
    A --> C[测试点管理]
    A --> D[checker 自测]
    U[提交页面] --> S[提交记录]
    S --> Q[SQLite 持久化评测队列]
    Q --> W[Flask Judge Worker]
    W --> R[scripts/run.sh / cj_service.py]
    R --> J[manager/judge.cpp]
    J --> P1[Alice 进程]
    J --> P2[Bob 进程]
    J --> M[Manager/checker.cpp]
    B --> FS[problems/problem-dir]
    C --> FS
    M --> FS
    W --> DB[(SQLite)]
    B --> DB
    S --> DB
```

主要模块：

- Web 层：Flask + Jinja，负责题目录入、测试点管理、提交、结果展示、管理员登录与运维面板。
- 题目层：每题独立目录保存 `problem.json`、`checker.cpp`、`testdata/`、`samples/`。
- 调度层：提交进入 SQLite 持久化队列，后台 worker 领取任务并写回状态。
- 评测层：`run.sh` / `cj_service.py` 编译选手代码和 checker，再调用 `manager/judge.cpp` 运行三进程通信。
- 展示层：解析测试点结果、资源使用、通信 trace，并在提交详情页按测试点展开。

## 评测流程

```mermaid
sequenceDiagram
    participant Browser as 浏览器
    participant Web as Flask Web
    participant Queue as SQLite 队列
    participant Worker as Judge Worker
    participant Runner as run.sh/cj_service.py
    participant Judge as judge.cpp
    participant Checker as checker.cpp
    participant Alice as Alice
    participant Bob as Bob

    Browser->>Web: 提交源码
    Web->>Web: 保存 submissions 与源码文件
    Web->>Queue: 写入 judge_jobs
    Browser->>Web: 轮询 /submission/id/status
    Worker->>Queue: 领取 queued job
    Worker->>Runner: 调用评测入口
    Runner->>Runner: 编译 Alice/Bob/checker
    Runner->>Judge: 按测试点运行
    Judge->>Alice: fork + pipe + sandbox
    Judge->>Bob: fork + pipe + sandbox
    Judge->>Checker: fork + fd 3/4/5/6
    Checker->>Alice: 发送输入/协议消息
    Alice-->>Checker: 返回消息
    Checker->>Bob: 发送输入/转发消息
    Bob-->>Checker: 返回答案
    Checker-->>Judge: 输出 verdict
    Judge-->>Runner: 汇总测试点结果与 trace
    Runner-->>Worker: JSON 结果
    Worker->>Web: 更新 submissions
    Browser->>Web: 查看结果页
```

## 通信结构

```mermaid
flowchart TB
    subgraph Judge[judge.cpp 父进程]
        Proxy[fd 代理与 trace 记录]
    end
    Manager[Manager / checker.cpp]
    Alice[Alice 选手进程]
    Bob[Bob 选手进程]

    Manager -- fd4 写入 Alice stdin --> Proxy
    Proxy --> Alice
    Alice --> Proxy
    Proxy -- fd3 读取 Alice stdout --> Manager

    Manager -- fd6 写入 Bob stdin --> Proxy
    Proxy --> Bob
    Bob --> Proxy
    Proxy -- fd5 读取 Bob stdout --> Manager

    Proxy -. cj-trace: layer=fd .-> Log[评测日志]
    Manager -. cj-trace: layer=api .-> Log
```

`checkerlib.hpp` / `protocol.hpp` 会记录协议接口层 trace；`judge.cpp` 的父进程还会在 fd 层代理并记录原始字节块，因此即使 checker 直接读写 fd，也能在提交详情页看到底层通信。

## 数据库表

| 表 | 用途 | 关键字段 |
| --- | --- | --- |
| `problems` | 题目索引与后台展示信息 | `title`, `statement`, `problem_dir`, `visibility`, `tags`, `time_limit`, `memory_limit` |
| `submissions` | 提交记录、评测结果与日志 | `problem_id`, `nickname`, `alice_path`, `bob_path`, `status`, `score`, `raw_output`, `time_used`, `memory_used`, `judge_sandbox` |
| `judge_jobs` | SQLite 持久化评测队列 | `submission_id`, `status`, `priority`, `attempts`, `run_after`, `locked_by`, `last_error` |

SQLite 队列支持服务重启后的任务恢复、失败重试与单机多 worker。它适合课程设计和原型演示；如果要多机评测或高并发部署，建议替换为 Redis / Celery / RQ 一类的外部队列。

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

仓库内置例题只保留具有信息不对称的通信任务：

- `private-index`：Bob 查询 Alice 私有 01 串中的一位。
- `hamming-distance`：Bob 根据双方私有 01 串计算汉明距离。
- `set-intersection`：Bob 根据双方私有集合计算交集大小。
- `threshold-sum`：Bob 根据自己的数值与阈值判断 `x + y >= T`。
- `one-diff-position`：函数式通信题，Alice 用一个整数帮助 Bob 找到唯一不同位置。
- `equality-check`：Bob 根据双方私有 01 串判断是否相等。
- `interval-count`：Bob 根据私有区间统计 Alice 私有串中的 1 的个数。
- `inner-product-parity`：Bob 根据双方私有 01 串计算二进制内积奇偶性。

原来只用于演示评测器、直接传递答案或协议过于空泛的弱例题已移除。

出题人编写 checker 时建议先阅读 [通信题 checker 编写要求手册](docs/CHECKER_GUIDE.md)。新题可直接使用 `manager/checkerlib.hpp` 提供的输入解析、消息转发、答案解析和判定辅助函数。

管理员录题后可进入题目详情页的「checker 自测」：

- 选择 `problems/<problem-dir>/samples/` 下的示例提交，或临时粘贴 Alice/Bob 源码。
- 选择全部测试点、单个测试点，或粘贴一个不会保存到题库的临时测试点。
- 自测结果会展示状态、测试点明细、通信轨迹与完整评测器日志，便于在发布前检查 checker、协议和测试数据。

题目详情页还提供「发布前校验」。当管理员在录题或编辑页面直接选择“已发布”时，系统也会自动执行同一套校验；若存在阻塞问题，题目会保存为草稿并显示失败原因。

`problem.json` 示例：

```json
{
  "name": "private-index",
  "title": "私有下标查询",
  "type": "communication",
  "submission_model": "process_io",
  "protocol": {
    "mode": "line_text",
    "description": "Alice 持有 01 串，Bob 持有私有下标",
    "communication_format": "Alice 发送 BIT 0 / BIT 1，最后 DONE；Bob 输出 ANSWER 0/1"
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
  "problem_dir": "problems/private-index",
  "alice_src": "problems/private-index/samples/communication.cpp",
  "bob_src": "problems/private-index/samples/communication.cpp",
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

管理员后台会显示当前沙箱能力自检，包括 isolate/cgroup 状态、禁网、seccomp 策略、进程数限制、文件大小限制和原型环境提示。若用于生产环境，仍建议统一容器化运行，并将评测机与 Web 服务隔离部署。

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
