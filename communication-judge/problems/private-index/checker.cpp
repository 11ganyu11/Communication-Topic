#include "../../manager/checkerlib.hpp"

int main(int argc, char** argv) {
    cj::Checker ck(argc, argv);

    auto [n, s, k] = ck.input().read<int, std::string, int>();
    ck.require_input(n > 0 && n <= 32, "n out of range");
    ck.require_input((int)s.size() == n && cj::is_bit_string(s), "bad bit string");
    ck.require_input(0 <= k && k < n, "index out of range");

    ck.max_messages(n * 2 + 10).timeout_ms(1200);
    ck.alice().send(n, s);
    ck.bob().send(n, k, n);

    int bits = ck.relay_bits("alice", "bob", n);
    int got = ck.bob().expect_bit_after("ANSWER");
    int expected = s[k] - '0';
    ck.require_eq(got, expected, "wrong ANSWER");

    ck.ac("s[" + std::to_string(k) + "]=" + std::to_string(expected)
          + ", bits=" + std::to_string(bits));
}
