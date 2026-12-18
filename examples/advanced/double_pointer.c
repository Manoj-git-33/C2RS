
#include <stdio.h>

void updateValue(int **ptr) {
    **ptr = 100;
}

void changePointer(int **ptr, int *newAddress) {
    *ptr = newAddress;
}

int main(void) {
    int first = 25;
    int second = 200;

    int *p = &first;
    int **pp = &p;

    printf("TEST 1: Double pointer\n");
    printf("Original: %d\n", **pp);

    updateValue(pp);
    printf("Updated: %d\n", first);

    printf("\nTEST 2: Pointer address update\n");
    printf("Before: %d\n", *p);

    changePointer(&p, &second);
    printf("After: %d\n", *p);

    printf("\nTEST 3: Pointer-to-pointer dereference\n");
    **pp = 500;
    printf("Second: %d\n", second);

    return 0;
}
