#ifndef MATH_UTILS_H
#define MATH_UTILS_H

typedef struct {
    int sum;
    int product;
} MathResult;

MathResult compute_pair(int a, int b);
int safe_divide(int a, int b, int *ok);

#endif
