// protocol.hpp - 通信题 manager 端的协议封装
//
// 设计目标：
//   1. 出题人只需 include 此头文件，即可与 Alice/Bob 双方**双向**通信
//   2. 行协议（默认）：每条消息一行（不含换行符），适合文本交互题
//   3. 二进制协议：uint32 小端长度前缀 + 载荷，适合自定义二进制流
//   4. 自动统计通信量（消息条数 + 字节数）
//   5. 提供 verdict::ac / wa / pe 输出标准评测结果
//
// 约定的 fd 布局（由外层 judge 进程通过 dup2 注入）：
//   fd 3: 读 Alice 的输出
//   fd 4: 写给 Alice 的输入
//   fd 5: 读 Bob   的输出
//   fd 6: 写给 Bob   的输入
//   fd 1 (stdout): 写最终 verdict（最后一行 AC/WA/PE）
//   fd 2 (stderr): 调试日志（不影响判定）

#pragma once

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdarg>
#include <cstdint>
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
enum class WireMode {
    Line,        // send_line / recv_line
    BinaryU32LE, // send_binary / recv_binary（4 字节小端长度 + 载荷）
};

struct Limits {
    WireMode  wire_mode = WireMode::Line;
    long long max_messages = 0; // 总消息条数上限（双向合计）
    long long max_bytes    = 0; // 总通信字节数上限（双向合计）
    size_t    max_binary_payload = 16 * 1024 * 1024; // 单条二进制消息上限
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

    // 二进制帧：uint32 小端长度 + 原始字节（长度不含 4 字节头）
    void send_binary(const std::string& payload);
    void send_binary(const void* data, size_t len);
    std::string recv_binary();

    // 是否已 EOF（对端关闭）
    bool eof() const { return eof_; }

    // 统计
    long long bytes_sent() const     { return bytes_sent_; }
    long long bytes_received() const { return bytes_recv_; }
    long long messages_sent() const     { return msgs_sent_; }
    long long messages_received() const { return msgs_recv_; }

private:
    void account_send(size_t wire_bytes);
    void account_recv(size_t wire_bytes);
    bool read_exact(void* dst, size_t n);
    void write_all(const void* data, size_t n);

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
inline long long& g_trace_seq()      { static long long v = 0; return v; }

inline bool trace_enabled() {
    static int enabled = [] {
        const char* raw = std::getenv("CJ_TRACE_COMM");
        if (!raw) return 1;
        std::string v(raw);
        return (v == "0" || v == "false" || v == "FALSE" ||
                v == "off" || v == "OFF") ? 0 : 1;
    }();
    return enabled != 0;
}

inline size_t trace_payload_limit() {
    static size_t limit = [] {
        const char* raw = std::getenv("CJ_TRACE_PAYLOAD_MAX");
        if (!raw) return (size_t)240;
        char* end = nullptr;
        long value = std::strtol(raw, &end, 10);
        if (end == raw || value < 0) return (size_t)240;
        if (value > 4096) return (size_t)4096;
        return (size_t)value;
    }();
    return limit;
}

inline std::string json_escape_sample(const char* data, size_t len, size_t max_len) {
    size_t n = std::min(len, max_len);
    std::string out;
    out.reserve(n + 16);
    for (size_t i = 0; i < n; ++i) {
        unsigned char c = static_cast<unsigned char>(data[i]);
        switch (c) {
            case '\\': out += "\\\\"; break;
            case '"':  out += "\\\""; break;
            case '\b': out += "\\b"; break;
            case '\f': out += "\\f"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (c >= 0x20 && c <= 0x7e) {
                    out.push_back(static_cast<char>(c));
                } else {
                    char buf[7];
                    std::snprintf(buf, sizeof(buf), "\\u%04x", (unsigned)c);
                    out += buf;
                }
        }
    }
    return out;
}

inline std::string hex_sample(const char* data, size_t len, size_t max_len) {
    static const char* digits = "0123456789abcdef";
    size_t n = std::min(len, max_len);
    std::string out;
    out.reserve(n * 3);
    for (size_t i = 0; i < n; ++i) {
        unsigned char c = static_cast<unsigned char>(data[i]);
        if (i) out.push_back(' ');
        out.push_back(digits[c >> 4]);
        out.push_back(digits[c & 0x0f]);
    }
    return out;
}

inline void trace_message(const std::string& peer,
                          const std::string& direction,
                          const char* kind,
                          size_t wire_bytes,
                          const char* payload,
                          size_t payload_len) {
    if (!trace_enabled()) return;
    size_t max_len = trace_payload_limit();
    bool truncated = payload_len > max_len;
    std::string escaped = json_escape_sample(payload, payload_len, max_len);
    std::string hexed = hex_sample(payload, payload_len, max_len);
    long long seq = ++g_trace_seq();
    std::fprintf(
        stderr,
        "[cj-trace] {\"seq\":%lld,\"peer\":\"%s\",\"direction\":\"%s\","
        "\"kind\":\"%s\",\"bytes\":%zu,\"payload_len\":%zu,"
        "\"payload\":\"%s\",\"payload_hex\":\"%s\",\"truncated\":%s}\n",
        seq,
        json_escape_sample(peer.data(), peer.size(), peer.size()).c_str(),
        json_escape_sample(direction.data(), direction.size(), direction.size()).c_str(),
        kind,
        wire_bytes,
        payload_len,
        escaped.c_str(),
        hexed.c_str(),
        truncated ? "true" : "false"
    );
    std::fflush(stderr);
}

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

inline void Player::account_send(size_t wire_bytes) {
    bytes_sent_ += (long long)wire_bytes;
    msgs_sent_  += 1;
    g_total_bytes()    += (long long)wire_bytes;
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

inline void Player::account_recv(size_t wire_bytes) {
    bytes_recv_ += (long long)wire_bytes;
    msgs_recv_  += 1;
    g_total_bytes()    += (long long)wire_bytes;
    g_total_messages() += 1;
    if (limits().max_messages > 0 && g_total_messages() > limits().max_messages) {
        verdict::wa("communication exceeded message limit");
    }
    if (limits().max_bytes > 0 && g_total_bytes() > limits().max_bytes) {
        verdict::wa("communication exceeded byte limit");
    }
}

inline void Player::write_all(const void* data, size_t n) {
    const char* p = static_cast<const char*>(data);
    size_t left = n;
    while (left > 0) {
        ssize_t w = ::write(wfd_, p, left);
        if (w < 0) {
            if (errno == EINTR) continue;
            verdict::ie("write to " + name_ + " failed: " + std::strerror(errno));
        }
        p += w;
        left -= (size_t)w;
    }
}

inline bool Player::read_exact(void* dst, size_t n) {
    using namespace std::chrono;
    auto deadline = steady_clock::now() + milliseconds(limits().read_timeout_ms);
    char* p = static_cast<char*>(dst);
    size_t got = 0;
    while (got < n) {
        if (!rbuf_.empty()) {
            size_t take = std::min(n - got, rbuf_.size());
            std::memcpy(p + got, rbuf_.data(), take);
            rbuf_.erase(0, take);
            got += take;
            if (got >= n) return true;
        }
        if (eof_) return false;
        auto remain = duration_cast<milliseconds>(deadline - steady_clock::now()).count();
        if (remain <= 0) {
            verdict::wa("timeout waiting for binary data from " + name_);
        }
        struct pollfd pfd { rfd_, POLLIN, 0 };
        int pr = ::poll(&pfd, 1, (int)remain);
        if (pr < 0) {
            if (errno == EINTR) continue;
            verdict::ie("poll on " + name_ + " failed: " + std::strerror(errno));
        }
        if (pr == 0) verdict::wa("timeout waiting for binary data from " + name_);
        char tmp[4096];
        ssize_t rd = ::read(rfd_, tmp, sizeof(tmp));
        if (rd < 0) {
            if (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR) continue;
            verdict::ie("read from " + name_ + " failed: " + std::strerror(errno));
        }
        if (rd == 0) { eof_ = true; return false; }
        rbuf_.append(tmp, tmp + rd);
    }
    return true;
}

inline void Player::send_binary(const void* data, size_t len) {
    if (len > limits().max_binary_payload) {
        verdict::wa("binary payload too large to send to " + name_);
    }
    uint32_t le = static_cast<uint32_t>(len);
    unsigned char hdr[4] = {
        static_cast<unsigned char>(le & 0xff),
        static_cast<unsigned char>((le >> 8) & 0xff),
        static_cast<unsigned char>((le >> 16) & 0xff),
        static_cast<unsigned char>((le >> 24) & 0xff),
    };
    write_all(hdr, 4);
    if (len > 0) write_all(data, len);
    trace_message(
        name_,
        "manager->" + name_,
        "binary",
        4 + len,
        static_cast<const char*>(data),
        len
    );
    account_send(4 + len);
}

inline void Player::send_binary(const std::string& payload) {
    send_binary(payload.data(), payload.size());
}

inline std::string Player::recv_binary() {
    unsigned char hdr[4];
    if (!read_exact(hdr, 4)) {
        verdict::wa(name_ + " closed before binary frame header");
    }
    uint32_t le = (uint32_t)hdr[0]
                | ((uint32_t)hdr[1] << 8)
                | ((uint32_t)hdr[2] << 16)
                | ((uint32_t)hdr[3] << 24);
    if (le > limits().max_binary_payload) {
        verdict::wa("binary payload too large from " + name_);
    }
    std::string out(le, '\0');
    if (le > 0 && !read_exact(out.data(), le)) {
        verdict::wa(name_ + " closed before full binary payload");
    }
    trace_message(name_, name_ + "->manager", "binary", 4 + le, out.data(), out.size());
    account_recv(4 + le);
    return out;
}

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
    trace_message(name_, "manager->" + name_, "line", buf.size(), s.data(), s.size());
    account_send(buf.size());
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
            trace_message(name_, name_ + "->manager", "line", line.size() + 1,
                          line.data(), line.size());
            account_recv(line.size() + 1);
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
