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

    std::string S, T;
    {
        std::ifstream fin(argv[1]);
        if (!fin || !(fin >> S >> T)) verdict::ie("bad input");
    }

    if (S.empty() || S.size() != T.size() || S.size() > 1000000 ||
        !is_bit_string(S) || !is_bit_string(T)) {
        verdict::ie("invalid S/T");
    }

    int diff_count = 0;
    int expected = 0;
    for (int i = 0; i < (int)S.size(); i++) {
        if (S[i] != T[i]) {
            diff_count++;
            expected = i + 1;
        }
    }
    if (diff_count > 1) verdict::ie("testdata has more than one different position");

    limits().max_messages = 8;
    limits().read_timeout_ms = 2200;

    Player alice(3, 4, "alice");
    Player bob(5, 6, "bob");

    alice.send_line(S);

    std::string x_line = alice.recv_line();
    if (x_line.size() < 3 || x_line.substr(0, 2) != "X ") {
        verdict::wa("Alice must return an integer X");
    }

    long long X = -1;
    try {
        X = std::stoll(x_line.substr(2));
    } catch (...) {
        verdict::wa("Alice returned non-integer X: " + x_line);
    }
    if (X < 0 || X >= (1 << 20)) {
        verdict::wa("Alice returned X out of range: " + std::to_string(X));
    }

    bob.send_line(T + " " + std::to_string(X));

    std::string p_line = bob.recv_line();
    if (p_line.size() < 3 || p_line.substr(0, 2) != "P ") {
        verdict::wa("Bob must return an integer P");
    }

    long long P = -1;
    try {
        P = std::stoll(p_line.substr(2));
    } catch (...) {
        verdict::wa("Bob returned non-integer P: " + p_line);
    }
    if (P < 0 || P > (long long)T.size()) {
        verdict::wa("Bob returned P out of range: " + std::to_string(P));
    }

    if (P != expected) {
        verdict::wa("expected P=" + std::to_string(expected) +
                    ", got P=" + std::to_string(P));
    }

    verdict::ac(100.0, "N=" + std::to_string(S.size()) +
                       ", P=" + std::to_string(expected) +
                       ", X=" + std::to_string(X));
}
