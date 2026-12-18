#include <stdio.h>

int marks = 75;

int main() {
    if (marks >= 90) {
        printf("Grade A\n");
    }
    else if (marks >= 75) {
        printf("Grade B\n");
    }
    else if (marks >= 50) {
        printf("Grade C\n");
    }
    else {
        printf("Fail\n");
    }

    return 0;
}