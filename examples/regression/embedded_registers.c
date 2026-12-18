#include <stdio.h>
#include <stdint.h>

typedef struct {
    volatile uint32_t ctrl;
    volatile uint32_t status;
} DeviceRegs;

int main() {
    DeviceRegs regs = {0, 0};
    regs.ctrl |= (1u << 0);
    regs.ctrl |= (1u << 3);
    regs.status = (regs.ctrl & 0x0Fu);
    printf("CTRL=%u STATUS=%u\n", regs.ctrl, regs.status);
    return 0;
}
