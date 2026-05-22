#include "../../manager/checkerlib.hpp"

int main(int argc, char** argv) {
    cj::Checker ck(argc, argv);

    auto [a, b] = ck.input().read<long long, long long>();
    long long expected = (a <= b) ? a : b;

    ck.max_messages(10).timeout_ms(1200);
    ck.alice().send(a, b);
    ck.bob().send(a, b, 1);

    ck.relay_bits("alice", "bob", 1);
    long long y = ck.bob().expect_int_after("MIN");
    ck.require_eq(y, expected, "wrong MIN");

    ck.ac("min=" + std::to_string(expected));
}
