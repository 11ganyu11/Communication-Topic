# 通信题 checker 编写要求手册

本文面向出题人，说明本系统中 `checker.cpp` 的职责、硬性要求和推荐写法。新题优先使用 `manager/checkerlib.hpp`，只有在协议非常特殊时才直接使用底层 `protocol.hpp`。

## checker 的职责

通信题的 checker 是 Manager 程序。一次测试点运行时，系统会启动三个进程：

- Alice：选手程序的一端。
- Bob：选手程序的另一端。
- Manager/checker：出题人编写的 `checker.cpp`。

checker 负责读取测试点输入，给 Alice/Bob 发各自可见的信息，按题目协议转发或交换消息，检查 Bob/Alice 的最终答案，并输出标准 verdict。

## 文件位置与 include

每道题的目录必须包含：

```text
problems/<problem-dir>/
├── checker.cpp
├── problem.json
└── testdata/*.in
```

推荐 checker 开头：

```cpp
#include "checkerlib.hpp"
```

系统编译 checker 时会自动添加 `manager/` 为 include 目录。仓库内示例题也可以写成：

```cpp
#include "../../manager/checkerlib.hpp"
```

## 最小 checker 模板

```cpp
#include "checkerlib.hpp"

int main(int argc, char** argv) {
    cj::Checker ck(argc, argv);

    auto [n, expected] = ck.input().read<int, long long>();
    ck.require_input(n > 0, "n must be positive");

    ck.max_messages((long long)n * 2 + 10).timeout_ms(1200);
    ck.alice().send(n);
    ck.bob().send(n);

    int bits = ck.relay_bits("alice", "bob", n);
    long long got = ck.bob().expect_int_after("ANSWER");
    ck.require_eq(got, expected, "wrong ANSWER");

    ck.ac("bits=" + std::to_string(bits));
}
```

## 必须遵守的要求

1. checker 必须是 C++17 程序，入口为 `int main(int argc, char** argv)`。
2. 测试点输入文件路径由 `argv[1]` 传入，不要自行固定路径。
3. checker 只能通过系统提供的 fd 与 Alice/Bob 通信：
   - fd 3：读取 Alice 输出。
   - fd 4：写入 Alice 输入。
   - fd 5：读取 Bob 输出。
   - fd 6：写入 Bob 输入。
4. 最终必须输出一个 verdict：`AC / WA / PE / RE` 等。使用 `ck.ac(...)` 或 `cj::verdict::wa(...)` 即可。
5. 调试信息请写到 `stderr`，不要把普通日志写到 `stdout`。
6. 不要在 checker 中调用选手程序、访问上传源码、开启网络或读写题目目录以外的临时文件。
7. 所有选手输出都必须校验格式、范围和通信次数，不能只比较最终答案。
8. 测试数据自身错误用 `ck.require_input(...)` 或 `cj::verdict::ie(...)`；选手协议/答案错误用 `ck.require(...)`、`ck.require_eq(...)` 或 `cj::verdict::wa(...)`。

## 常用 API

### 初始化

```cpp
cj::Checker ck(argc, argv);
```

创建 checker，并自动打开测试点输入、连接 Alice/Bob。

### 读取测试点

```cpp
auto [n, s, k] = ck.input().read<int, std::string, int>();
long long x = ck.input().read_one<long long>();
```

读取失败会自动判为系统内部错误 `RE`，因为这是测试数据格式问题。

### 发送给选手

```cpp
ck.alice().send(n, s);
ck.bob().send(n, k, max_bits);
ck.alice().send_line("HELLO");
```

`send(...)` 会把参数用空格拼接并自动换行。

### 接收并解析答案

```cpp
long long y = ck.bob().expect_int_after("GUESS");
long long p = ck.bob().expect_int_after("P", 0, n);
int bit = ck.bob().expect_bit_after("ANSWER");
std::string word = ck.bob().expect_word_after("RESULT");
```

这些函数会严格要求输出形如：

```text
GUESS 123
ANSWER 0
RESULT LT
```

如果格式不对，会自动给 `WA`。

### 转发 BIT 流

适合 “Alice 发 `BIT 0/1`，最后 `DONE`，Manager 转发给 Bob” 的题：

```cpp
int bits = ck.relay_bits("alice", "bob", max_bits);
```

合法消息只有：

```text
BIT 0
BIT 1
DONE
```

超过 `max_bits`、格式错误、超时都会自动 `WA`。

### 限制

```cpp
ck.timeout_ms(1200);
ck.max_messages(100);
ck.max_bytes(4096);
ck.binary_u32le();
```

建议每道题明确设置读取超时和通信量上限。通信量上限按 Manager 视角统计，`relay_bits` 中一次 Alice 到 Bob 的转发通常会计为一次接收加一次发送。

### 判定

```cpp
ck.require(condition, "message");       // 选手错误，WA
ck.require_input(condition, "message"); // 测试数据错误，RE
ck.require_eq(got, expected, "wrong answer");
ck.ac("ok");
```

## 常见模板

### Alice 单向传 bit，Bob 输出整数

```cpp
#include "checkerlib.hpp"

int main(int argc, char** argv) {
    cj::Checker ck(argc, argv);
    auto [n, expected] = ck.input().read<int, long long>();

    ck.max_messages((long long)n * 2 + 10).timeout_ms(1200);
    ck.alice().send(n);
    ck.bob().send(n);

    int bits = ck.relay_bits("alice", "bob", n);
    long long got = ck.bob().expect_int_after("ANSWER");
    ck.require_eq(got, expected, "wrong ANSWER");

    ck.ac("bits=" + std::to_string(bits));
}
```

### Alice 返回一个整数，Bob 再输出答案

```cpp
#include "checkerlib.hpp"

int main(int argc, char** argv) {
    cj::Checker ck(argc, argv);
    auto [alice_input, bob_input, expected] =
        ck.input().read<long long, long long, long long>();

    ck.max_messages(8).timeout_ms(1200);
    ck.alice().send(alice_input);

    long long x = ck.alice().expect_int_after("X");
    ck.bob().send(bob_input, x);

    long long got = ck.bob().expect_int_after("ANSWER");
    ck.require_eq(got, expected, "wrong ANSWER");

    ck.ac("ok");
}
```

### 二进制帧协议

```cpp
#include "checkerlib.hpp"

int main(int argc, char** argv) {
    cj::Checker ck(argc, argv);
    auto [rounds, secret] = ck.input().read<int, std::string>();

    ck.binary_u32le().max_messages(32).max_bytes(4096).timeout_ms(1500);

    ck.alice().send_binary(secret);
    std::string payload = ck.alice().recv_binary();
    ck.require_eq(payload, secret, "payload mismatch");

    ck.ac("binary ok");
}
```

二进制帧格式为：

```text
uint32 little-endian length + payload
```

## Verdict 约定

checker 最终应使用：

```cpp
ck.ac("message");                  // AC 100
cj::verdict::wa("message");        // 选手答案或协议错误
cj::verdict::pe("message");        // 输出格式错误，也可统一用 WA
cj::verdict::ie("message");        // checker 或测试数据错误，显示为 RE
```

不要手写 `printf("AC ...")` 后继续运行。`checkerlib.hpp` 的 verdict 函数会自动输出并退出。

## 调试建议

- 本地先用仓库自带样例题跑通，再改自己的 checker。
- 在题目详情页点击「checker 自测」，用 `samples/` 示例或临时粘贴的 Alice/Bob 源码跑正式测试点；也可以粘贴一个临时测试点，不会写入题库。
- 在「管理测试点」页面先点「校验格式」检查路径、UTF-8、空文件与分值合计，再用「示例逐点自测」确认正确示例能逐个测试点 AC。
- 发布前点击「发布前校验」，确认 checker 可编译、正式测试点可读取、分值有效，并让示例源码跑通。
- 建议在 `problems/<problem-dir>/samples/` 保留一份正确示例，必要时再放一个错误答案或协议错误示例，方便在线自测回归。
- 若选手程序卡住，优先检查是否每条消息后 flush。
- 若 checker 报格式错误，把收到的原始行放进 `WA` 信息中，例如 `invalid message: ` + msg。
- 提交详情中的通信轨迹会同时显示协议接口层和底层 fd 层；二进制载荷可以展开十六进制视图。
- 如果是测试数据格式错误，用 `require_input`，不要误判选手 `WA`。
- 修改 checker 后至少跑一个正确样例、一个错误答案、一个协议格式错误样例。

## 不建议的写法

- 不建议在 checker 中使用无限等待的 `std::getline` 直接读 fd；应通过 `ck.alice()/ck.bob()` 接收，保留超时控制。
- 不建议让 Alice/Bob 共享同一份完整输入，除非题目本身就是这样设计。
- 不建议只检查最终答案而不检查通信上限。
- 不建议把 `catch (...)` 后直接 `AC` 或忽略异常。
