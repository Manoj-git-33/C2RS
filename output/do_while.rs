fn main() {
    let mut i: i32 = 10;
    let mut count: i32 = 0;
    loop {
        count += 1;
        i += 1;
        if !(i < 5) {
            break;
        }
    }
    println!("Count = {}", count);
}
