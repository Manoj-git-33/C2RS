#include <stdio.h>

typedef unsigned int u32_t;

enum Status { STATUS_OK = 0, STATUS_ERR = 1 };

struct SensorReading {
    u32_t id;
    double value;
    enum Status status;
};

int main() {
    struct SensorReading r;
    r.id = 42;
    r.value = 36.5;
    r.status = STATUS_OK;
    printf("ID=%u Val=%.1f Status=%d\n", r.id, r.value, r.status);
    return 0;
}
