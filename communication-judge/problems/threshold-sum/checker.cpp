#include "../../manager/protocol.hpp"

#include <fstream>
#include <string>

static int bit_length(int max_value) {
    int bits = 0;
    int t = 1;
    while (t <= max_value) {
        t <<= 1;
        bits++;
    }
    return bits > 0 ? bits : 1;
}

int main(int argc, char** argv) {
    using namespace cj;
    if (argc < 2) verdict::ie("missing input");

    int max_value = 0, x = 0, y = 0, threshold = 0;
    {
        std::ifstream fin(argv[1]);
        if (!fin || !(fin >> max_value >> x >> y >> threshold)) verdict::ie("bad input");
    }
    if (max_value <= 0 || x < 0 || y < 0 || x > max_value || y > max_value) {
        verdict::ie("x,y out of range");
    }

    int max_bits = bit_length(max_value);
    int expect = (x + y >= threshold) ? 1 : 0;

    limits().max_messages = max_bits * 2 + 10;
    limits().read_timeout_ms = 1200;

    Player alice(3, 4, "alice");
    Player bob(5, 6, "bob");

    alice.send_line(std::to_string(max_value) + " " + std::to_string(x));
    bob.send_line(std::to_string(max_value) + " " + std::to_string(y) + " " +
                  std::to_string(threshold) + " " + std::to_string(max_bits));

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
        if (bits > max_bits) verdict::wa("too many bits");
        bob.send_line(msg);
    }

    std::string ans = bob.recv_line();
    if (ans.size() != 4 || ans.substr(0, 3) != "GE " ||
        (ans[3] != '0' && ans[3] != '1')) {
        verdict::wa("invalid bob answer format: " + ans);
    }
    int got = ans[3] - '0';
    if (got != expect) {
        verdict::wa("expected GE " + std::to_string(expect) +
                    ", got " + std::to_string(got));
    }

    verdict::ac(100.0, "x+y=" + std::to_string(x + y) +
                       ", threshold=" + std::to_string(threshold) +
                       ", bits=" + std::to_string(bits));
}
