#include "../../manager/checkerlib.hpp"

int main(int argc, char** argv) {
    cj::Checker ck(argc, argv);

    auto [S, T] = ck.input().read<std::string, std::string>();
    ck.require_input(!S.empty() && S.size() == T.size(), "invalid S/T length");
    ck.require_input(S.size() <= 1000000, "S/T too long");
    ck.require_input(cj::is_bit_string(S) && cj::is_bit_string(T), "invalid S/T");

    int diff_count = 0;
    int expected = 0;
    for (int i = 0; i < (int)S.size(); i++) {
        if (S[i] != T[i]) {
            diff_count++;
            expected = i + 1;
        }
    }
    ck.require_input(diff_count <= 1, "testdata has more than one different position");

    ck.max_messages(8).timeout_ms(2200);
    ck.alice().send(S);

    long long X = ck.alice().expect_int_after("X", 0, (1 << 20) - 1);
    ck.bob().send(T, X);

    long long P = ck.bob().expect_int_after("P", 0, (long long)T.size());
    ck.require_eq(P, expected, "wrong P");

    ck.ac("N=" + std::to_string(S.size())
          + ", P=" + std::to_string(expected)
          + ", X=" + std::to_string(X));
}
