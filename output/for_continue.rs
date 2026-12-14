fn main() {
    let mut sum: i32 = 0;
    let mut j: i32 = 5;
    let mut i: i32 = 0;

    while i < 5 {
        if i == 2 {
            i += 1;
            j -= 1;
            continue;
        }

        sum += i;
        i += 1;
        j -= 1;
    }

    println!("Sum = {}", sum);
    println!("J = {}", j);
}
