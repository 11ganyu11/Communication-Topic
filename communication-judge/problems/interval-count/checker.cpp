#include "../../manager/checkerlib.hpp"

int main(int argc, char** argv) {
    cj::Checker ck(argc, argv);

    auto [n, s, l, r] = ck.input().read<int, std::string, int, int>();
    ck.require_input(n > 0 && n <= 32, "n out of range");
    ck.require_input((int)s.size() == n && cj::is_bit_string(s), "bad bit string");
    ck.require_input(0 <= l && l <= r && r < n, "bad interval");

    int expected = 0;
    for (int i = l; i <= r; ++i) {
        expected += (s[i] == '1');
    }

    ck.max_messages(n * 2 + 10).timeout_ms(1200);
    ck.alice().send(n, s);
    ck.bob().send(n, l, r, n);

    int bits = ck.relay_bits("alice", "bob", n);
    long long got = ck.bob().expect_int_after("COUNT", 0, n);
    ck.require_eq(got, expected, "wrong COUNT");

    ck.ac("count=" + std::to_string(expected)
          + ", bits=" + std::to_string(bits));
}
