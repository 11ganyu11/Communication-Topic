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
    long long expect = (a <= b) ? a : b;

    limits().max_messages = 10;
    limits().read_timeout_ms = 1200;

    Player alice(3, 4, "alice");
    Player bob(5, 6, "bob");

    alice.send_line(std::to_string(a) + " " + std::to_string(b));
    bob.send_line(std::to_string(a) + " " + std::to_string(b) + " 1");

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
    if (ans.size() < 5 || ans.substr(0, 4) != "MIN ") {
        verdict::wa("invalid bob answer format: " + ans);
    }
    long long y = std::stoll(ans.substr(4));
    if (y != expect) {
        verdict::wa("expected MIN " + std::to_string(expect) + " got " + std::to_string(y));
    }

    verdict::ac(100.0, "min=" + std::to_string(expect));
}
