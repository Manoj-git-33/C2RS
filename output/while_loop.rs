fn main() {
    let mut i: i32 = 1;
    let mut sum: i32 = 0;
    while i <= 5 {
        sum += i;
        i += 1;
    }
    println!("Sum = {}", sum);
}
