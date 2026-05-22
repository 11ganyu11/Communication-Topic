#include "../../manager/protocol.hpp"
#include <fstream>
#include <string>

int main(int argc, char** argv) {
    using namespace cj;
    if (argc < 2) verdict::ie("missing input");

    long long a = 0, b = 0;
    {
        std::ifstream fin(argv[1]);
        if (!fin || !(fin >> a >> b)) verdict::ie("bad input");
    }
    if (a < 0 || b < 0 || a > 1023 || b > 1023) verdict::ie("a,b must be in [0,1023]");

    long long s = a + b;
    int max_bits = 0;
    {
        long long t = 1;
        long long limit = s + 1;
        if (limit < 2) limit = 2;
        while (t < limit) { t <<= 1; max_bits++; }
    }

    limits().max_messages = (long long)max_bits * 2 + 10;
    limits().read_timeout_ms = 1200;

    Player alice(3, 4, "alice");
    Player bob(5, 6, "bob");

    alice.send_line(std::to_string(a) + " " + std::to_string(b));
    bob.send_line(std::to_string(max_bits));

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
    if (ans.size() < 5 || ans.substr(0, 4) != "SUM ") {
        verdict::wa("invalid bob answer format: " + ans);
    }
    long long y = std::stoll(ans.substr(4));
    if (y != s) {
        verdict::wa("expected SUM " + std::to_string(s) + " got " + std::to_string(y));
    }

    verdict::ac(100.0, "a+b=" + std::to_string(s) + " bits=" + std::to_string(bits));
}
