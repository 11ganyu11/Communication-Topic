// communication.cpp - 合并版示例选手代码
// 同一份源码会分别编译为 alice / bob，可通过可执行文件名判断当前角色。

#include <string>
#include <iostream>

namespace alice_side {
int alice_main() {
    long long a, b;
    std::cin >> a >> b;
    long long s = a + b;
    int max_bits = 0;
    long long t = 1, limit = s + 1;
    if (limit < 2) limit = 2;
    while (t < limit) { t <<= 1; max_bits++; }
    for (int i = max_bits - 1; i >= 0; i--)
        std::cout << "BIT " << ((s >> i) & 1) << "\n";
    std::cout << "DONE\n" << std::flush;
    return 0;
}

} // namespace alice_side
namespace bob_side {
int bob_main() {
    int max_bits;
    std::cin >> max_bits;
    std::cin.ignore();
    long long s = 0;
    std::string line;
    while (std::getline(std::cin, line)) {
        if (line == "DONE") break;
        if (line.size() == 5 && line[0] == 'B')
            s = (s << 1) | (line[4] - '0');
    }
    std::cout << "SUM " << s << "\n" << std::flush;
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
