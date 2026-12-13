#include <stdio.h>

int main() {
    int a = 0, b = 0;
    if (scanf("%d %d", &a, &b) != 2) {
        printf("Invalid\n");
        return 1;
    }
    int sum = a + b;
    double ratio = (b != 0) ? ((double)a / (double)b) : 0.0;
    int truncated = (int)ratio;
    printf("Sum=%d Ratio=%d\n", sum, truncated);
    return 0;
}
