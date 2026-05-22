#include "../../manager/protocol.hpp"
#include <fstream>
#include <string>

static int cmp_code(long long a, long long b) {
    if (a < b) return 0;
    if (a == b) return 1;
    return 2;
}

static std::string code_to_result(int c) {
    if (c == 0) return "LT";
    if (c == 1) return "EQ";
    return "GT";
}

int main(int argc, char** argv) {
    using namespace cj;
    if (argc < 2) verdict::ie("missing input");

    long long a = 0, b = 0;
    {
        std::ifstream fin(argv[1]);
        if (!fin || !(fin >> a >> b)) verdict::ie("bad input");
    }
    int code = cmp_code(a, b);
    std::string expect = code_to_result(code);

    limits().max_messages = 12;
    limits().read_timeout_ms = 1200;

    Player alice(3, 4, "alice");
    Player bob(5, 6, "bob");

    alice.send_line(std::to_string(a) + " " + std::to_string(b));
    bob.send_line(std::to_string(a) + " " + std::to_string(b) + " 2");

    int bits = 0;
    while (true) {
        std::string msg = alice.recv_line();
        if (msg == "DONE") {
            bob.send_line("DONE");
            break;
        }
        if (msg.size() != 5 || msg.substr(0, 4) != "BIT " ||
            (msg[4] != '0' && msg[4] != '1')) {
            verdict::wa("invalid alice message: " + msg);
        }
        bits++;
        if (bits > 2) verdict::wa("too many bits");
        bob.send_line(msg);
    }

    std::string ans = bob.recv_line();
    if (ans.size() < 8 || ans.substr(0, 7) != "RESULT ") {
        verdict::wa("invalid bob answer format: " + ans);
    }
    std::string got = ans.substr(7);
    if (got != expect) {
        verdict::wa("expected RESULT " + expect + " got " + got);
    }

    verdict::ac(100.0, "a=" + std::to_string(a) + " b=" + std::to_string(b) + " -> " + expect);
}
