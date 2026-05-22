#include "../../manager/protocol.hpp"
#include <fstream>
#include <string>

int main(int argc, char** argv) {
    using namespace cj;
    if (argc < 2) verdict::ie("missing input");

    long long s = -1;
    {
        std::ifstream fin(argv[1]);
        if (!fin || !(fin >> s)) verdict::ie("bad input");
    }
    if (s != 0 && s != 1) verdict::ie("s must be 0 or 1");

    limits().max_messages = 10;
    limits().read_timeout_ms = 1200;

    Player alice(3, 4, "alice");
    Player bob(5, 6, "bob");

    alice.send_line(std::to_string(s));
    bob.send_line("1");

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
        if (bits > 1) verdict::wa("too many bits");
        bob.send_line(msg);
    }

    std::string ans = bob.recv_line();
    if (ans.size() < 8 || ans.substr(0, 7) != "ANSWER ") {
        verdict::wa("invalid bob answer format: " + ans);
    }
    long long y = std::stoll(ans.substr(7));
    if (y != s) verdict::wa("expected " + std::to_string(s) + " got " + std::to_string(y));

    verdict::ac(100.0, "s=" + std::to_string(s));
}
