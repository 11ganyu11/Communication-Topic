// protocol.hpp - 通信题 manager 端的协议封装
//
// 设计目标：
//   1. 出题人只需 include 此头文件，即可与 Alice/Bob 双方通信
//   2. 通信单位为「行」，每条消息一行（不含换行符）
//   3. 自动统计通信量（消息条数 + 字节数）
//   4. 提供 verdict::ac / wa / pe 输出标准评测结果
//
// 约定的 fd 布局（由外层 judge 进程通过 dup2 注入）：
//   fd 3: 读 Alice 的输出
//   fd 4: 写给 Alice 的输入
//   fd 5: 读 Bob   的输出
//   fd 6: 写给 Bob   的输入
//   fd 1 (stdout): 写最终 verdict（最后一行 AC/WA/PE）
//   fd 2 (stderr): 调试日志（不影响判定）

#pragma once

#include <atomic>
#include <chrono>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <stdexcept>
#include <string>
#include <unistd.h>
#include <fcntl.h>
#include <poll.h>

namespace cj {

// 可被 manager 修改的全局通信量上限（0 表示不限制）。
struct Limits {
    long long max_messages = 0; // 总消息条数上限（双向合计）
    long long max_bytes    = 0; // 总通信字节数上限（双向合计）
    int       read_timeout_ms = 5000; // 单次 recv 等待上限
};

class Player {
public:
    Player(int read_fd, int write_fd, const std::string& name)
        : rfd_(read_fd), wfd_(write_fd), name_(name) {
        // 设非阻塞读，便于 poll 超时控制；写仍走阻塞。
        int fl = fcntl(rfd_, F_GETFL, 0);
        if (fl != -1) fcntl(rfd_, F_SETFL, fl | O_NONBLOCK);
    }

    const std::string& name() const { return name_; }

    // 发送一行消息（自动追加 '\n'，自动 flush）
    void send_line(const std::string& s);

    // 接收一行（阻塞至遇到 '\n'，或超时/EOF 抛异常）
    std::string recv_line();

    // 是否已 EOF（对端关闭）
    bool eof() const { return eof_; }

    // 统计
    long long bytes_sent() const     { return bytes_sent_; }
    long long bytes_received() const { return bytes_recv_; }
    long long messages_sent() const     { return msgs_sent_; }
    long long messages_received() const { return msgs_recv_; }

private:
    int rfd_, wfd_;
    std::string name_;
    std::string rbuf_;
    bool eof_ = false;
    long long bytes_sent_ = 0, bytes_recv_ = 0;
    long long msgs_sent_  = 0, msgs_recv_  = 0;
};

// 全局通信总量计数器与上限
inline Limits& limits() {
    static Limits L;
    return L;
}
inline long long& g_total_messages() { static long long v = 0; return v; }
inline long long& g_total_bytes()    { static long long v = 0; return v; }

namespace verdict {

// 输出最终 verdict 并退出。约定输出到 stdout 的最后一行：
//   AC <score> [<message>]   通过（Accepted）
//   WA <message>             答案错误
//   PE <message>             协议错误（选手输出格式不对）
//   RE <message>             运行错误 / 评测器异常
[[noreturn]] inline void emit(const char* tag, double score, const std::string& msg) {
    std::fflush(stdout);
    std::fflush(stderr);
    if (std::strcmp(tag, "AC") == 0) {
        std::printf("%s %.6f %s\n", tag, score, msg.c_str());
    } else {
        std::printf("%s %s\n", tag, msg.c_str());
    }
    std::fflush(stdout);
    std::_Exit(0); // 评测器进程必须以 0 退出，让外层 judge 读到 verdict
}

[[noreturn]] inline void ac(double score = 100.0, const std::string& msg = "") {
    emit("AC", score, msg);
}
[[noreturn]] inline void wa(const std::string& msg) {
    emit("WA", 0, msg);
}
[[noreturn]] inline void pe(const std::string& msg) {
    emit("PE", 0, msg);
}
[[noreturn]] inline void ie(const std::string& msg) {
    // 内部异常统一收敛为 RE，避免向用户暴露系统内部状态。
    emit("RE", 0, msg);
}

} // namespace verdict

// ------------------------ Player 实现 ------------------------

inline void Player::send_line(const std::string& s) {
    std::string buf = s;
    if (buf.empty() || buf.back() != '\n') buf.push_back('\n');
    const char* p = buf.data();
    size_t left = buf.size();
    while (left > 0) {
        ssize_t n = ::write(wfd_, p, left);
        if (n < 0) {
            if (errno == EINTR) continue;
            verdict::ie("write to " + name_ + " failed: " + std::strerror(errno));
        }
        p    += n;
        left -= (size_t)n;
    }
    bytes_sent_ += (long long)buf.size();
    msgs_sent_  += 1;
    g_total_bytes()    += (long long)buf.size();
    g_total_messages() += 1;

    if (limits().max_messages > 0 && g_total_messages() > limits().max_messages) {
        verdict::wa("communication exceeded message limit ("
                    + std::to_string(g_total_messages()) + " > "
                    + std::to_string(limits().max_messages) + ")");
    }
    if (limits().max_bytes > 0 && g_total_bytes() > limits().max_bytes) {
        verdict::wa("communication exceeded byte limit ("
                    + std::to_string(g_total_bytes()) + " > "
                    + std::to_string(limits().max_bytes) + ")");
    }
}

inline std::string Player::recv_line() {
    using namespace std::chrono;
    auto deadline = steady_clock::now() + milliseconds(limits().read_timeout_ms);

    while (true) {
        // 先看缓冲区里有没有完整行
        auto pos = rbuf_.find('\n');
        if (pos != std::string::npos) {
            std::string line = rbuf_.substr(0, pos);
            rbuf_.erase(0, pos + 1);
            bytes_recv_ += (long long)(line.size() + 1);
            msgs_recv_  += 1;
            g_total_bytes()    += (long long)(line.size() + 1);
            g_total_messages() += 1;
            return line;
        }
        if (eof_) {
            // 选手程序提前退出/未按协议输出完整行 → 视为答案错误（WA），便于 OJ 展示
            verdict::wa(name_ + " exited before completing protocol (no full line)");
        }

        // poll 等数据
        auto remain = duration_cast<milliseconds>(deadline - steady_clock::now()).count();
        if (remain <= 0) {
            verdict::wa("timeout waiting for message from " + name_);
        }
        struct pollfd pfd { rfd_, POLLIN, 0 };
        int pr = ::poll(&pfd, 1, (int)remain);
        if (pr < 0) {
            if (errno == EINTR) continue;
            verdict::ie("poll on " + name_ + " failed: " + std::strerror(errno));
        }
        if (pr == 0) {
            verdict::wa("timeout waiting for message from " + name_);
        }

        char tmp[4096];
        ssize_t n = ::read(rfd_, tmp, sizeof(tmp));
        if (n < 0) {
            if (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR) continue;
            verdict::ie("read from " + name_ + " failed: " + std::strerror(errno));
        }
        if (n == 0) { eof_ = true; continue; }
        rbuf_.append(tmp, tmp + n);
    }
}

} // namespace cj
