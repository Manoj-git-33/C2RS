use std::io::{self, BufRead, Write};

fn sum_array(arr: &[i32]) -> i32 {
    let mut total = 0;
    for &val in arr {
        total += val;
    }
    total
}

fn max_array(arr: &[i32]) -> i32 {
    let mut max_val = arr[0];
    for &val in arr.iter().skip(1) {
        if val > max_val {
            max_val = val;
        }
    }
    max_val
}

fn next_i32<R: BufRead>(reader: &mut R, pending: &mut String) -> Option<i32> {
    loop {
        if let Some(token) = pending.split_whitespace().next().map(str::to_owned) {
            let start = pending.len() - pending.trim_start().len();
            pending.drain(..start + token.len());
            return token.parse().ok();
        }
        pending.clear();
        if reader.read_line(pending).ok()? == 0 {
            return None;
        }
    }
}

fn main() {
    let stdin = io::stdin();
    let mut stdin_lock = stdin.lock();
    let mut pending = String::new();

    print!("Enter number of elements (1-100): ");
    io::stdout().flush().unwrap();

    let n = match next_i32(&mut stdin_lock, &mut pending) {
        Some(val) => val,
        None => {
            println!("Invalid size");
            std::process::exit(1);
        }
    };

    if n <= 0 || n > 100 {
        println!("Invalid size");
        std::process::exit(1);
    }

    let mut arr = Vec::with_capacity(n as usize);
    for _ in 0..n {
        if let Some(val) = next_i32(&mut stdin_lock, &mut pending) {
            arr.push(val);
        } else {
            std::process::exit(1);
        }
    }

    println!("Sum = {}", sum_array(&arr));
    println!("Max = {}", max_array(&arr));
    std::process::exit(0);
}
