# Communication Judge (MVP)

算法竞赛 OJ 的「通信题」（Communication Task）测评模块，IOI 风格 / 方案 A
实现：3 个进程（Alice、Bob、Manager）通过 4 条管道双向通信，由独立的
`judge` 二进制做调度、超时与资源控制。

> 本目录是 **MVP 版本**，仅做端到端跑通，**不含完整沙箱与反作弊**。
> 后续阶段会接入 isolate / nsjail，并加入更细粒度的限制。

---

## 目录结构

```
communication-judge/
├── manager/
│   ├── judge.cpp        外层调度器（fork+pipe+rlimit+wall-clock）
│   ├── protocol.hpp     给出题人 manager 用的 C++ 头文件
│   └── Makefile
├── problems/
│   └── guess-number/
│       ├── problem.json     题目元数据（限制、测试点、协议说明）
│       ├── checker.cpp      题目自带 manager（出题人写）
│       ├── testdata/*.in    测试输入
│       └── samples/         示例选手代码（cpp/py/java × Alice/Bob）
├── scripts/
│   ├── compile.sh       多语言编译统一入口
│   └── run.sh           一键测评（编译+逐测试点判分）
├── tests/
│   └── smoke_test.sh    9 种语言组合 + 多个错误用例
├── docker/
│   ├── Dockerfile       ubuntu:22.04 + g++/python3/openjdk-17
│   └── entrypoint.sh
└── README.md
```

---

## 快速开始（推荐：WSL2 / Linux 容器）

> **Windows 用户注意**：本仓库源文件可能是 CRLF 行尾，
> 在 WSL2 下首次跑前请执行：
> ```bash
> cd communication-judge
> find . -type f \( -name '*.sh' -o -name 'Makefile' -o \
>      -name '*.cpp' -o -name '*.hpp' -o -name '*.py' -o -name '*.java' \) \
>      -exec sed -i 's/\r$//' {} +
> chmod +x scripts/*.sh tests/*.sh docker/*.sh
> ```
> Docker 方式已自动处理，无需手动转换。

### 方式 A：宿主机直接跑（需 g++ / python3 / openjdk-17）

```bash
cd communication-judge

# 1. 编译外层 judge
make -C manager

# 2. 跑一道题
./scripts/run.sh \
    problems/guess-number \
    problems/guess-number/samples/communication.cpp \
    problems/guess-number/samples/communication.cpp

# 3. 跑全部 smoke test（合并版样例 + 错误用例）
./tests/smoke_test.sh
```

### 方式 B：Docker（最干净）

```bash
cd communication-judge
docker build -t cj-judge -f docker/Dockerfile .

# 跑 sample
docker run --rm cj-judge sample

# 跑 smoke test
docker run --rm cj-judge smoke

# 进容器调试
docker run --rm -it cj-judge bash
```

---

## 通信协议（默认约定）

- **通信单位**：一行一条消息（不含换行）
- **管道布局**（manager 视角）：
  - `fd 3` 读 Alice 输出
  - `fd 4` 写给 Alice
  - `fd 5` 读 Bob 输出
  - `fd 6` 写给 Bob
- **选手程序**：直接 `printf/print/println` 走 stdin/stdout 即可
  - **必须每条消息后 flush**（C++ `<< std::flush` / Python `flush=True` /
    Java `PrintWriter(out, true)`）
- **Manager 输出 verdict**（写到自己 stdout 的最后一行）：
  - `AC <score> <message>` —— 通过（Accepted）
  - `WA <message>` —— 答案错误 / 超过通信量上限
  - `CE <message>` —— 编译错误
  - `PE <message>` —— 协议错误（选手输出格式不对）
  - `TLE <message>` —— 运行超时
  - `MLE <message>` —— 内存超限
  - `RE <message>` —— 运行错误或评测器异常

---

## 出新题的流程

1. 在 `problems/<your-problem>/` 下建目录
2. 写 `checker.cpp`（include `manager/protocol.hpp`，用 `Player` 与 Alice/Bob 通信，最后调 `verdict::ac` 等）
3. 写 `problem.json`，列出 testcases 和限制
4. 把测试输入放到 `testdata/`
5. （可选）在 `samples/` 放标程供回归测试

提交模式可以在 `problem.json` 里配置：

- 默认 `process_io`：选手代码自己写 `main`，通过 stdin/stdout 与 manager 通信。
- `cpp_functions`：选手只提交 C++ 函数，不写 `main`；系统会生成 Alice/Bob wrapper。
- 函数式题可额外提供头文件，例如：

```json
{
  "submission_model": "cpp_functions",
  "function_header": { "filename": "communication.h" }
}
```

将 `communication.h` 放在题目目录下，选手源码可直接 `#include "communication.h"`。

最小 `checker.cpp` 模板：

```cpp
#include "../../manager/protocol.hpp"
int main(int argc, char** argv) {
    using namespace cj;
    cj::Player alice(3, 4, "alice");
    cj::Player bob  (5, 6, "bob");

    // 读 argv[1] 拿到测试输入
    // 调 alice.send_line / bob.recv_line / ... 完成对局
    // 最后 verdict::ac(100) 或 verdict::wa("...")
}
```

---

## 已知限制（MVP 阶段）

- **没有真正的沙箱**：仅靠 `setrlimit` 限 CPU/内存/进程数，
  仍可被「共享 `/dev/shm`」「读取 `/etc/hostname`」等手段串数据
- **暂只支持单向通信**（Alice 发 → Bob 收 → Bob 输出）；双向通信题需扩展
- **协议等待超时按 WA 处理**：选手不输出完整消息视为交互协议错误；真正吃 CPU 超限才是 TLE
- **沙箱隔离与异步队列仍待加强**：Web 端目前是同步评测，生产环境需要任务队列与更强隔离

下一阶段计划：
1. 接入 `isolate` 做沙箱（namespaces + cgroups）
2. 支持双向通信、更复杂的协议（自定义二进制流）
3. 把 `run.sh` 改写为 JSON 输入/输出的服务，便于上层 OJ 调用

---

## 调试技巧

- **死锁**：先看 `judge` 的 stderr 调试输出（`[debug] alice=... bob=... manager=...`）
- **看不到选手输出**：检查代码是否 flush；Python 用 `python3 -u` 已自动禁用缓冲
- **Java 类名报错**：`Communication.java` 中必须是 `public class Communication`
- **判定结果在哪**：`run.sh` / `judge` 的 stdout 最后一行就是 verdict
