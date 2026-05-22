#include <string>

int Alice(std::string S) {
    int x = 0;
    for (int i = 0; i < (int)S.size(); i++) {
        if (S[i] == '1') {
            x ^= (i + 1);
        }
    }
    return x;
}

int Bob(std::string T, int X) {
    return 0;
}
