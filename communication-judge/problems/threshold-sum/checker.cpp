#include "../../manager/checkerlib.hpp"

int main(int argc, char** argv) {
    cj::Checker ck(argc, argv);

    auto [max_value, x, y, threshold] = ck.input().read<int, int, int, int>();
    ck.require_input(max_value > 0, "max_value must be positive");
    ck.require_input(0 <= x && x <= max_value, "x out of range");
    ck.require_input(0 <= y && y <= max_value, "y out of range");

    int max_bits = cj::bit_width(max_value);
    int expected = (x + y >= threshold) ? 1 : 0;

    ck.max_messages(max_bits * 2 + 10).timeout_ms(1200);
    ck.alice().send(max_value, x);
    ck.bob().send(max_value, y, threshold, max_bits);

    int bits = ck.relay_bits("alice", "bob", max_bits);
    int got = ck.bob().expect_bit_after("GE");
    ck.require_eq(got, expected, "wrong GE");

    ck.ac("x+y=" + std::to_string(x + y)
          + ", threshold=" + std::to_string(threshold)
          + ", bits=" + std::to_string(bits));
}
