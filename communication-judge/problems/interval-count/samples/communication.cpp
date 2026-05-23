// communication.cpp - 合并版示例选手代码
// 同一份源码会分别编译为 alice / bob，可通过可执行文件名判断当前角色。

#include <iostream>
#include <string>

namespace alice_side {

int alice_main() {
    int n;
    std::string s;
    std::cin >> n >> s;

    for (char c : s) {
        std::cout << "BIT " << c << "\n";
    }
    std::cout << "DONE\n" << std::flush;
    return 0;
}

} // namespace alice_side

namespace bob_side {

int bob_main() {
    int n, l, r, max_bits;
    std::cin >> n >> l >> r >> max_bits;
    std::cin.ignore();

    std::string s;
    std::string line;
    while (std::getline(std::cin, line)) {
        if (line == "DONE") break;
        if (line.size() == 5 && line.substr(0, 4) == "BIT ") {
            s.push_back(line[4]);
        }
    }

    int count = 0;
    for (int i = l; i <= r && i < (int)s.size(); ++i) {
        count += (s[i] == '1');
    }
    std::cout << "COUNT " << count << "\n" << std::flush;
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
