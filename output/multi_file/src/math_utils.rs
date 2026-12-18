pub struct MathResult {
    pub sum: i32,
    pub product: i32,
}

pub fn compute_pair(a: i32, b: i32) -> MathResult {
    MathResult {
        sum: a + b,
        product: a * b,
    }
}

pub fn safe_divide(a: i32, b: i32, ok: &mut bool) -> i32 {
    if b == 0 {
        *ok = false;
        return 0;
    }
    *ok = true;
    a / b
}
