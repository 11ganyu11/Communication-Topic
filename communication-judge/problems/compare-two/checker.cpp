#include "../../manager/checkerlib.hpp"

static std::string cmp_result(long long a, long long b) {
    if (a < b) return "LT";
    if (a == b) return "EQ";
    return "GT";
}

int main(int argc, char** argv) {
    cj::Checker ck(argc, argv);

    auto [a, b] = ck.input().read<long long, long long>();
    std::string expected = cmp_result(a, b);

    ck.max_messages(12).timeout_ms(1200);
    ck.alice().send(a, b);
    ck.bob().send(a, b, 2);

    ck.relay_bits("alice", "bob", 2);
    std::string got = ck.bob().expect_word_after("RESULT");
    ck.require_eq(got, expected, "wrong RESULT");

    ck.ac("a=" + std::to_string(a)
          + " b=" + std::to_string(b)
          + " -> " + expected);
}
