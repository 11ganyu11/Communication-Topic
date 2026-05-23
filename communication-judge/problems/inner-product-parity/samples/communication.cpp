// communication.cpp - 合并版示例选手代码
// 同一份源码会分别编译为 alice / bob，可通过可执行文件名判断当前角色。

#include <iostream>
#include <string>

namespace alice_side {

int alice_main() {
    int n;
    std::string a;
    std::cin >> n >> a;

    for (char c : a) {
        std::cout << "BIT " << c << "\n";
    }
    std::cout << "DONE\n" << std::flush;
    return 0;
}

} // namespace alice_side

namespace bob_side {

int bob_main() {
    int n, max_bits;
    std::string b;
    std::cin >> n >> b >> max_bits;
    std::cin.ignore();

    std::string a;
    std::string line;
    while (std::getline(std::cin, line)) {
        if (line == "DONE") break;
        if (line.size() == 5 && line.substr(0, 4) == "BIT ") {
            a.push_back(line[4]);
        }
    }

    int parity = 0;
    for (int i = 0; i < n && i < (int)a.size(); ++i) {
        if (a[i] == '1' && b[i] == '1') parity ^= 1;
    }
    std::cout << "PARITY " << parity << "\n" << std::flush;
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
