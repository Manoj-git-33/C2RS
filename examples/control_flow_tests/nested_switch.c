#include <stdio.h>

int main() {
    int department, role;

    scanf("%d %d", &department, &role);

    switch (department) {
        case 1:
            printf("Engineering\n");

            switch (role) {
                case 1:
                    printf("Developer\n");
                    break;

                case 2:
                    printf("Tester\n");
                    break;

                default:
                    printf("Unknown Role\n");
            }

            break;

        case 2:
            printf("Management\n");

            switch (role) {
                case 1:
                    printf("Manager\n");
                    break;

                case 2:
                    printf("HR\n");
                    break;

                default:
                    printf("Unknown Role\n");
            }

            break;

        default:
            printf("Unknown Department\n");
    }

    return 0;
}