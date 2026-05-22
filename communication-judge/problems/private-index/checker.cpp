#include "../../manager/protocol.hpp"

#include <fstream>
#include <string>

static bool is_bit_string(const std::string& s) {
    for (char c : s) {
        if (c != '0' && c != '1') return false;
    }
    return true;
}

int main(int argc, char** argv) {
    using namespace cj;
    if (argc < 2) verdict::ie("missing input");

    int n = 0, k = 0;
    std::string s;
    {
        std::ifstream fin(argv[1]);
        if (!fin || !(fin >> n >> s >> k)) verdict::ie("bad input");
    }
    if (n <= 0 || n > 32 || (int)s.size() != n || !is_bit_string(s)) {
        verdict::ie("bad bit string");
    }
    if (k < 0 || k >= n) verdict::ie("index out of range");

    limits().max_messages = n * 2 + 10;
    limits().read_timeout_ms = 1200;

    Player alice(3, 4, "alice");
    Player bob(5, 6, "bob");

    alice.send_line(std::to_string(n) + " " + s);
    bob.send_line(std::to_string(n) + " " + std::to_string(k) + " " + std::to_string(n));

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
        if (bits > n) verdict::wa("too many bits");
        bob.send_line(msg);
    }

    std::string ans = bob.recv_line();
    if (ans.size() != 8 || ans.substr(0, 7) != "ANSWER " ||
        (ans[7] != '0' && ans[7] != '1')) {
        verdict::wa("invalid bob answer format: " + ans);
    }
    int got = ans[7] - '0';
    int expect = s[k] - '0';
    if (got != expect) {
        verdict::wa("expected ANSWER " + std::to_string(expect) +
                    ", got " + std::to_string(got));
    }

    verdict::ac(100.0, "s[" + std::to_string(k) + "]=" + std::to_string(expect) +
                       ", bits=" + std::to_string(bits));
}
