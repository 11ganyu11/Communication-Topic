#include "communication.h"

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
    int y = 0;
    for (int i = 0; i < (int)T.size(); i++) {
        if (T[i] == '1') {
            y ^= (i + 1);
        }
    }
    return X ^ y;
}
