// checkerlib.hpp - higher level helpers for communication task checkers.
//
// Include this header from problem checkers when the common pattern is:
//   read one test input file, send role-specific input to Alice/Bob,
//   relay a line-based BIT stream, parse one final answer, then emit verdict.
//
// It builds on protocol.hpp; advanced checkers may still use cj::Player
// directly.

#pragma once

#include "protocol.hpp"

#include <fstream>
#include <limits>
#include <sstream>
#include <string>
#include <tuple>
#include <type_traits>
#include <utility>
#include <vector>

namespace cj {

namespace checker_detail {

template <typename T>
inline std::string token_to_string(const T& value) {
    std::ostringstream oss;
    oss << value;
    return oss.str();
}

inline std::string token_to_string(const std::string& value) {
    return value;
}

inline std::string token_to_string(const char* value) {
    return std::string(value ? value : "");
}

inline std::vector<std::string> split_words(const std::string& line) {
    std::istringstream iss(line);
    std::vector<std::string> out;
    std::string token;
    while (iss >> token) out.push_back(token);
    return out;
}

} // namespace checker_detail

template <typename... Args>
inline std::string join_tokens(const Args&... args) {
    std::ostringstream oss;
    bool first = true;
    ((oss << (first ? "" : " ") << checker_detail::token_to_string(args),
      first = false), ...);
    return oss.str();
}

inline std::string trim(std::string s) {
    size_t l = 0;
    while (l < s.size() && (s[l] == ' ' || s[l] == '\t' ||
                            s[l] == '\r' || s[l] == '\n')) {
        ++l;
    }
    size_t r = s.size();
    while (r > l && (s[r - 1] == ' ' || s[r - 1] == '\t' ||
                     s[r - 1] == '\r' || s[r - 1] == '\n')) {
        --r;
    }
    return s.substr(l, r - l);
}

inline bool is_bit_string(const std::string& s) {
    for (char c : s) {
        if (c != '0' && c != '1') return false;
    }
    return true;
}

inline int ceil_log2(long long n) {
    if (n <= 1) return 0;
    int bits = 0;
    long long value = 1;
    while (value < n) {
        value <<= 1;
        ++bits;
    }
    return bits;
}

inline int bit_width(long long max_value) {
    if (max_value <= 0) return 1;
    int bits = 0;
    while (max_value > 0) {
        ++bits;
        max_value >>= 1;
    }
    return bits;
}

class TestInput {
public:
    explicit TestInput(const std::string& path) : fin_(path) {
        if (!fin_) verdict::ie("manager: cannot open input file: " + path);
    }

    template <typename T>
    T read_one(const std::string& label = "input value") {
        T value{};
        if (!(fin_ >> value)) verdict::ie("manager: bad " + label);
        return value;
    }

    template <typename... Ts>
    std::tuple<Ts...> read(const std::string& label = "input") {
        std::tuple<Ts...> out;
        bool ok = true;
        std::apply([&](auto&... xs) {
            ((ok = ok && static_cast<bool>(fin_ >> xs)), ...);
        }, out);
        if (!ok) verdict::ie("manager: bad " + label);
        return out;
    }

    std::string read_line(const std::string& label = "line") {
        std::string line;
        if (!std::getline(fin_, line)) verdict::ie("manager: bad " + label);
        return line;
    }

    std::string read_rest_line(bool trim_result = true) {
        std::string line;
        std::getline(fin_, line);
        return trim_result ? trim(line) : line;
    }

    void require_end() {
        fin_ >> std::ws;
        if (!fin_.eof()) verdict::ie("manager: extra data in test input");
    }

    std::ifstream& stream() { return fin_; }

private:
    std::ifstream fin_;
};

class Peer {
public:
    Peer(int read_fd, int write_fd, const std::string& name)
        : player_(read_fd, write_fd, name) {}

    const std::string& name() const { return player_.name(); }
    Player& raw() { return player_; }

    void send_line(const std::string& line) { player_.send_line(line); }

    template <typename... Args>
    void send(const Args&... args) {
        player_.send_line(join_tokens(args...));
    }

    std::string recv_line() { return player_.recv_line(); }

    void send_binary(const std::string& payload) { player_.send_binary(payload); }
    void send_binary(const void* data, size_t len) { player_.send_binary(data, len); }
    std::string recv_binary() { return player_.recv_binary(); }

    std::string expect_word_after(const std::string& tag) {
        std::string line = recv_line();
        std::istringstream iss(line);
        std::string got_tag;
        std::string value;
        std::string extra;
        if (!(iss >> got_tag) || got_tag != tag || !(iss >> value) || (iss >> extra)) {
            verdict::wa(name() + " must output exactly: " + tag + " <word>; got: " + line);
        }
        return value;
    }

    template <typename T>
    T expect_value_after(const std::string& tag) {
        static_assert(!std::is_same<T, std::string>::value,
                      "use expect_word_after for string values");
        std::string line = recv_line();
        std::istringstream iss(line);
        std::string got_tag;
        T value{};
        std::string extra;
        if (!(iss >> got_tag) || got_tag != tag || !(iss >> value) || (iss >> extra)) {
            verdict::wa(name() + " must output exactly: " + tag + " <value>; got: " + line);
        }
        return value;
    }

    long long expect_int_after(const std::string& tag) {
        return expect_value_after<long long>(tag);
    }

    long long expect_int_after(const std::string& tag, long long lo, long long hi) {
        long long value = expect_int_after(tag);
        if (value < lo || value > hi) {
            verdict::wa(name() + " output " + tag + " out of range: "
                        + std::to_string(value) + " not in ["
                        + std::to_string(lo) + ", " + std::to_string(hi) + "]");
        }
        return value;
    }

    int expect_bit_after(const std::string& tag) {
        std::string value = expect_word_after(tag);
        if (value != "0" && value != "1") {
            verdict::wa(name() + " must output " + tag + " 0/1; got: "
                        + tag + " " + value);
        }
        return value[0] - '0';
    }

private:
    Player player_;
};

class Checker {
public:
    Checker(int argc, char** argv)
        : input_(input_path(argc, argv)),
          alice_(3, 4, "alice"),
          bob_(5, 6, "bob") {}

    TestInput& input() { return input_; }
    Peer& alice() { return alice_; }
    Peer& bob() { return bob_; }

    Checker& timeout_ms(int ms) {
        limits().read_timeout_ms = ms;
        return *this;
    }

    Checker& max_messages(long long value) {
        limits().max_messages = value;
        return *this;
    }

    Checker& max_bytes(long long value) {
        limits().max_bytes = value;
        return *this;
    }

    Checker& line_mode() {
        limits().wire_mode = WireMode::Line;
        return *this;
    }

    Checker& binary_u32le(size_t max_payload = limits().max_binary_payload) {
        limits().wire_mode = WireMode::BinaryU32LE;
        limits().max_binary_payload = max_payload;
        return *this;
    }

    Peer& peer(const std::string& name) {
        if (name == "alice" || name == "Alice" || name == "A") return alice_;
        if (name == "bob" || name == "Bob" || name == "B") return bob_;
        verdict::ie("manager: unknown peer: " + name);
    }

    int relay_bits(Peer& from, Peer& to, int max_bits) {
        int bits = 0;
        while (true) {
            std::string msg = from.recv_line();
            if (msg == "DONE") {
                to.send_line("DONE");
                return bits;
            }
            if (msg.size() != 5 || msg.substr(0, 4) != "BIT " ||
                (msg[4] != '0' && msg[4] != '1')) {
                verdict::wa(from.name() + " sent invalid bit message: " + msg);
            }
            ++bits;
            if (bits > max_bits) {
                verdict::wa(from.name() + " sent too many bits: "
                            + std::to_string(bits) + " > "
                            + std::to_string(max_bits));
            }
            to.send_line(msg);
        }
    }

    int relay_bits(const std::string& from, const std::string& to, int max_bits) {
        return relay_bits(peer(from), peer(to), max_bits);
    }

    void require(bool condition, const std::string& msg) {
        if (!condition) verdict::wa(msg);
    }

    void require_input(bool condition, const std::string& msg) {
        if (!condition) verdict::ie("manager: " + msg);
    }

    template <typename A, typename B>
    void require_eq(const A& got, const B& expected, const std::string& msg) {
        if (!(got == expected)) {
            verdict::wa(msg + " (got " + checker_detail::token_to_string(got)
                        + ", expected "
                        + checker_detail::token_to_string(expected) + ")");
        }
    }

    [[noreturn]] void ac(const std::string& msg = "", double score = 100.0) {
        verdict::ac(score, msg);
    }

private:
    static std::string input_path(int argc, char** argv) {
        if (argc < 2) verdict::ie("manager: missing input path");
        return argv[1];
    }

    TestInput input_;
    Peer alice_;
    Peer bob_;
};

} // namespace cj
