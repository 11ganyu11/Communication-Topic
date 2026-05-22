#include "../../manager/checkerlib.hpp"

int main(int argc, char** argv) {
    cj::Checker ck(argc, argv);

    auto [n, a, b] = ck.input().read<int, std::string, std::string>();
    ck.require_input(n > 0 && n <= 32, "n out of range");
    ck.require_input((int)a.size() == n && (int)b.size() == n, "bad string length");
    ck.require_input(cj::is_bit_string(a) && cj::is_bit_string(b), "bad bit strings");

    int expected = 0;
    for (int i = 0; i < n; i++) {
        if (a[i] == '1' && b[i] == '1') expected++;
    }

    ck.max_messages(n * 2 + 10).timeout_ms(1200);
    ck.alice().send(n, a);
    ck.bob().send(n, b, n);

    int bits = ck.relay_bits("alice", "bob", n);
    long long got = ck.bob().expect_int_after("INTER");
    ck.require_eq(got, expected, "wrong INTER");

    ck.ac("intersection=" + std::to_string(expected)
          + ", bits=" + std::to_string(bits));
}
