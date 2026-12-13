#include <stdio.h>

int main() {
    int i = 10;
    int count = 0;

    do {
        count++;
        i++;
    } while (i < 5);

    printf("Count = %d\n", count);

    return 0;
}