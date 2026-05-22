#include "../../manager/checkerlib.hpp"

int main(int argc, char** argv) {
    cj::Checker ck(argc, argv);

    auto [N, x] = ck.input().read<long long, long long>();
    ck.require_input(N > 0, "N must be positive");
    ck.require_input(0 <= x && x < N, "x out of range");

    int max_bits = cj::ceil_log2(N);
    ck.max_messages((long long)max_bits * 2 + 10).timeout_ms(1200);

    ck.alice().send(N, x);
    ck.bob().send(N, max_bits);

    int bits = ck.relay_bits("alice", "bob", max_bits);
    long long y = ck.bob().expect_int_after("GUESS");
    ck.require_eq(y, x, "bob guessed wrong");

    ck.ac("x=" + std::to_string(x)
          + " bits=" + std::to_string(bits)
          + "/" + std::to_string(max_bits));
}
