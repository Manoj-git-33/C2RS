#include <stdio.h>

int add_op(int a, int b) { return a + b; }
int mul_op(int a, int b) { return a * b; }

int apply_op(int x, int y, int (*op)(int, int)) {
    return op(x, y);
}

int main() {
    int x = 0, y = 0;
    if (scanf("%d %d", &x, &y) != 2) {
        printf("Invalid\n");
        return 1;
    }
    printf("Add=%d Mul=%d\n", apply_op(x, y, add_op), apply_op(x, y, mul_op));
    return 0;
}
