#include "../../manager/checkerlib.hpp"

#include <sstream>

int main(int argc, char** argv) {
    cj::Checker ck(argc, argv);

    auto [rounds, secret] = ck.input().read<int, std::string>();
    ck.require_input(1 <= rounds && rounds <= 8, "invalid rounds");

    ck.binary_u32le().max_messages(32).max_bytes(4096).timeout_ms(1500);

    ck.alice().send_binary(secret);
    ck.bob().send_binary(secret);

    for (int r = 1; r <= rounds; ++r) {
        std::string from_a = ck.alice().recv_binary();
        std::ostringstream tag;
        tag << "A" << r << ":" << from_a;
        ck.bob().send_binary(tag.str());

        std::string from_b = ck.bob().recv_binary();
        std::ostringstream expected;
        expected << "B" << r << ":" << tag.str();
        ck.require_eq(from_b, expected.str(),
                      "round " + std::to_string(r) + " bob payload mismatch");
        ck.alice().send_binary(from_b);
    }

    std::string final_a = ck.alice().recv_binary();
    std::string final_b = ck.bob().recv_binary();
    std::string expected = "DONE:" + secret;
    ck.require(final_a == expected && final_b == expected, "final handshake failed");

    ck.ac("binary ping-pong ok rounds=" + std::to_string(rounds));
}
