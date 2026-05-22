#include "../../manager/checkerlib.hpp"

int main(int argc, char** argv) {
    cj::Checker ck(argc, argv);

    auto [a, b] = ck.input().read<long long, long long>();
    ck.require_input(0 <= a && a <= 1023, "a must be in [0,1023]");
    ck.require_input(0 <= b && b <= 1023, "b must be in [0,1023]");

    long long expected = a + b;
    int max_bits = cj::ceil_log2(expected + 1);
    if (max_bits < 1) max_bits = 1;

    ck.max_messages((long long)max_bits * 2 + 10).timeout_ms(1200);
    ck.alice().send(a, b);
    ck.bob().send(max_bits);

    int bits = ck.relay_bits("alice", "bob", max_bits);
    long long y = ck.bob().expect_int_after("SUM");
    ck.require_eq(y, expected, "wrong SUM");

    ck.ac("a+b=" + std::to_string(expected)
          + " bits=" + std::to_string(bits));
}
