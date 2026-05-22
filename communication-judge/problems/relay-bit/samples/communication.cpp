// communication.cpp - 合并版示例选手代码
// 同一份源码会分别编译为 alice / bob，可通过可执行文件名判断当前角色。

#include <string>
#include <iostream>

namespace alice_side {
int alice_main() {
    long long s;
    std::cin >> s;
    std::cout << "BIT " << s << "\nDONE\n" << std::flush;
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
        if (line.size() == 5 && line[0] == 'B') s = line[4] - '0';
    }
    std::cout << "ANSWER " << s << "\n" << std::flush;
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
