#include <stdio.h>
#include "math_utils.h"

int main() {
    int a, b;
    if (scanf("%d %d", &a, &b) != 2) {
        printf("Invalid input\n");
        return 1;
    }

    MathResult res = compute_pair(a, b);
    int ok = 0;
    int q = safe_divide(a, b, &ok);

    printf("Sum = %d\n", res.sum);
    printf("Product = %d\n", res.product);
    if (ok) {
        printf("Division = %d\n", q);
    } else {
        printf("Division not possible\n");
    }
    return 0;
}
