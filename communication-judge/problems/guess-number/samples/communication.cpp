// communication.cpp - 合并版示例选手代码
// 同一份源码会分别编译为 alice / bob，可通过可执行文件名判断当前角色。

#include <string>
#include <cmath>
#include <cstdio>
#include <iostream>

namespace alice_side {
// 输入（来自 manager，stdin）：
//   N x
// 输出（给 manager / 转发给 bob，stdout）：
//   逐行 "BIT 0" 或 "BIT 1"，从最高位到最低位（共 ceil(log2 N) 位），最后 "DONE"


int alice_main() {
    std::ios::sync_with_stdio(false);
    long long N, x;
    std::cin >> N >> x;

    int max_bits = 0;
    {
        long long t = 1;
        while (t < N) { t <<= 1; max_bits++; }
        if (N == 1) max_bits = 0;
    }

    // 从最高位到最低位发
    for (int i = max_bits - 1; i >= 0; i--) {
        int b = (int)((x >> i) & 1);
        std::cout << "BIT " << b << "\n";
        std::cout.flush();              // 通信题务必 flush
    }
    std::cout << "DONE\n";
    std::cout.flush();
    return 0;
}

} // namespace alice_side
namespace bob_side {
// 输入（来自 manager 转发，stdin）：
//   N max_bits
//   接着是若干行 "BIT 0" / "BIT 1"，最后一行 "DONE"
// 输出（给 manager，stdout）：
//   GUESS y


int bob_main() {
    std::ios::sync_with_stdio(false);
    long long N;
    int max_bits;
    std::cin >> N >> max_bits;
    std::cin.ignore();

    long long x = 0;
    int seen = 0;
    std::string line;
    while (std::getline(std::cin, line)) {
        if (line == "DONE") break;
        if (line.size() == 5 && line.substr(0, 4) == "BIT ") {
            int b = line[4] - '0';
            x = (x << 1) | b;
            seen++;
        }
    }
    // 若 Alice 实际只用了 k < max_bits，x 已自动等于那 k 位组成的数
    std::cout << "GUESS " << x << "\n";
    std::cout.flush();
    return 0;
}

} // namespace bob_side

int main(int argc, char** argv) {
    std::string exe = argc > 0 ? argv[0] : "";
    if (exe.find("bob") != std::string::npos) {
        return bob_side::bob_main();
    }
    return alice_side::alice_main();
}
