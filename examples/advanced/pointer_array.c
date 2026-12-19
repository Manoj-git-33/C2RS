#include <stdio.h>

int main() {
    int a = 10;
    int b = 20;
    int c = 30;

    int *ptrs[3];

    ptrs[0] = &a;
    ptrs[1] = &b;
    ptrs[2] = &c;

    printf("Original values:\n");

    for (int i = 0; i < 3; i++) {
        printf("%d ", *ptrs[i]);
    }

    printf("\n");

    *ptrs[0] = 100;
    *ptrs[1] = 200;
    *ptrs[2] = 300;

    printf("Modified values:\n");

    for (int i = 0; i < 3; i++) {
        printf("%d ", *ptrs[i]);
    }

    printf("\n");

    return 0;
}