// checker.cpp - guess-number 题目的 manager
//
// 协议：
//   1. 读测试输入文件首行: N x
//   2. 计算 max_bits = ceil(log2(N))
//   3. 给 Alice 发: "N x"
//      给 Bob   发: "N max_bits"
//   4. 循环读 Alice: "BIT 0" / "BIT 1" / "DONE"
//        - 转发给 Bob
//        - 计数；若 bits > max_bits 直接 WA
//   5. 读 Bob 一行: "GUESS y"
//   6. 比较 y == x ? AC : WA

#include "../../manager/protocol.hpp"

#include <cmath>
#include <fstream>
#include <iostream>
#include <string>

int main(int argc, char** argv) {
    using namespace cj;

    if (argc < 2) verdict::ie("manager: missing input path");

    long long N = 0, x = 0;
    {
        std::ifstream fin(argv[1]);
        if (!fin) verdict::ie("manager: cannot open input file");
        if (!(fin >> N >> x)) verdict::ie("manager: bad input format");
    }
    if (N <= 0)        verdict::ie("manager: N must be positive");
    if (x < 0 || x >= N) verdict::ie("manager: x out of range");

    int max_bits = 0;
    {
        long long t = 1;
        while (t < N) { t <<= 1; max_bits++; }
        if (N == 1) max_bits = 0;
    }

    // 通信量上限：转发时 recv+send 各计 1 条，故约 2*(max_bits+1) 条
    // GUESS 走 Bob→manager，另计 1 条，留余量
    limits().max_messages = (long long)max_bits * 2 + 10;
    limits().read_timeout_ms = 1200;

    Player alice(3, 4, "alice");
    Player bob  (5, 6, "bob");

    // 1. 给 Alice 和 Bob 各自发自己看到的输入
    alice.send_line(std::to_string(N) + " " + std::to_string(x));
    bob.send_line  (std::to_string(N) + " " + std::to_string(max_bits));

    // 2. 转发 Alice -> Bob 的 bit 流
    int bits_used = 0;
    while (true) {
        std::string msg = alice.recv_line();
        if (msg == "DONE") {
            bob.send_line("DONE");
            break;
        }
        if (msg.size() != 5 || msg.substr(0, 4) != "BIT " ||
            (msg[4] != '0' && msg[4] != '1')) {
            verdict::wa("alice sent invalid message: \"" + msg + "\"");
        }
        bits_used++;
        if (bits_used > max_bits) {
            verdict::wa("alice sent too many bits: "
                        + std::to_string(bits_used) + " > "
                        + std::to_string(max_bits));
        }
        bob.send_line(msg);
    }

    // 3. 读 Bob 的 GUESS
    std::string ans = bob.recv_line();
    if (ans.size() < 7 || ans.substr(0, 6) != "GUESS ") {
        verdict::wa("bob sent invalid answer format: \"" + ans + "\"");
    }
    long long y;
    try {
        y = std::stoll(ans.substr(6));
    } catch (...) {
        verdict::wa("bob's GUESS is not a valid integer: \"" + ans + "\"");
    }

    if (y != x) {
        verdict::wa("bob guessed " + std::to_string(y)
                    + " but expected " + std::to_string(x)
                    + " (used " + std::to_string(bits_used) + " bits)");
    }

    verdict::ac(100.0,
                "x=" + std::to_string(x)
                + " bits=" + std::to_string(bits_used)
                + "/" + std::to_string(max_bits));
}