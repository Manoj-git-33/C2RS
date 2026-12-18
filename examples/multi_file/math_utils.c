#include "math_utils.h"

MathResult compute_pair(int a, int b) {
    MathResult res;
    res.sum = a + b;
    res.product = a * b;
    return res;
}

int safe_divide(int a, int b, int *ok) {
    if (b == 0) {
        *ok = 0;
        return 0;
    }
    *ok = 1;
    return a / b;
}
