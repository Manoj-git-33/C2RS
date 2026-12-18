#include <stdio.h>

int main() {
    int sum = 0;
    int j = 5;

    for (int i = 0; i < 5; i++, j--) {
        if (i == 2) {
            continue;
        }

        sum += i;
    }

    printf("Sum = %d\n", sum);
    printf("J = %d\n", j);

    return 0;
}