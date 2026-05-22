// communication.cpp - 合并版示例选手代码
// 同一份源码会分别编译为 alice / bob，可通过可执行文件名判断当前角色。

#include <string>
#include <iostream>

namespace alice_side {

static int bit_length(int max_value) {
    int bits = 0;
    int t = 1;
    while (t <= max_value) {
        t <<= 1;
        bits++;
    }
    return bits > 0 ? bits : 1;
}

int alice_main() {
    int max_value, x;
    std::cin >> max_value >> x;

    int bits = bit_length(max_value);
    for (int i = bits - 1; i >= 0; i--) {
        std::cout << "BIT " << ((x >> i) & 1) << "\n";
    }
    std::cout << "DONE\n" << std::flush;
    return 0;
}

} // namespace alice_side
namespace bob_side {

int bob_main() {
    int max_value, y, threshold, max_bits;
    std::cin >> max_value >> y >> threshold >> max_bits;
    std::cin.ignore();

    int x = 0;
    std::string line;
    while (std::getline(std::cin, line)) {
        if (line == "DONE") break;
        if (line.size() == 5 && line.substr(0, 4) == "BIT ") {
            x = (x << 1) | (line[4] - '0');
        }
    }

    int ge = (x + y >= threshold) ? 1 : 0;
    std::cout << "GE " << ge << "\n" << std::flush;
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
