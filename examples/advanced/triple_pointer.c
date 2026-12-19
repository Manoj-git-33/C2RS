#include <stdio.h>

int main() {
    int value = 100;

    int *ptr1 = &value;
    int **ptr2 = &ptr1;
    int ***ptr3 = &ptr2;

    printf("Original value: %d\n", value);

    printf("Access through ptr1: %d\n", *ptr1);
    printf("Access through ptr2: %d\n", **ptr2);
    printf("Access through ptr3: %d\n", ***ptr3);

    ***ptr3 = 500;

    printf("Modified value: %d\n", value);

    printf("After modification through ptr3: %d\n", ***ptr3);

    return 0;
}