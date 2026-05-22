#include "../../manager/checkerlib.hpp"

int main(int argc, char** argv) {
    cj::Checker ck(argc, argv);

    long long s = ck.input().read_one<long long>();
    ck.require_input(s == 0 || s == 1, "s must be 0 or 1");

    ck.max_messages(10).timeout_ms(1200);
    ck.alice().send(s);
    ck.bob().send(1);

    ck.relay_bits("alice", "bob", 1);
    long long y = ck.bob().expect_int_after("ANSWER");
    ck.require_eq(y, s, "wrong ANSWER");

    ck.ac("s=" + std::to_string(s));
}
