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

    int n = 0;
    std::string a, b;
    {
        std::ifstream fin(argv[1]);
        if (!fin || !(fin >> n >> a >> b)) verdict::ie("bad input");
    }
    if (n <= 0 || n > 32 || (int)a.size() != n || (int)b.size() != n ||
        !is_bit_string(a) || !is_bit_string(b)) {
        verdict::ie("bad bit strings");
    }

    int expect = 0;
    for (int i = 0; i < n; i++) {
        if (a[i] == '1' && b[i] == '1') expect++;
    }

    limits().max_messages = n * 2 + 10;
    limits().read_timeout_ms = 1200;

    Player alice(3, 4, "alice");
    Player bob(5, 6, "bob");

    alice.send_line(std::to_string(n) + " " + a);
    bob.send_line(std::to_string(n) + " " + b + " " + std::to_string(n));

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
    if (ans.size() < 7 || ans.substr(0, 6) != "INTER ") {
        verdict::wa("invalid bob answer format: " + ans);
    }
    int got = 0;
    try {
        got = std::stoi(ans.substr(6));
    } catch (...) {
        verdict::wa("INTER is not an integer: " + ans);
    }
    if (got != expect) {
        verdict::wa("expected INTER " + std::to_string(expect) +
                    ", got " + std::to_string(got));
    }

    verdict::ac(100.0, "intersection=" + std::to_string(expect) +
                       ", bits=" + std::to_string(bits));
}
