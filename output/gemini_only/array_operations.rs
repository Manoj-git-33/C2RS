use std::io::{self, BufRead, Write};

fn sum_array(arr: &[i32], _n: i32) -> i32 {
    arr.iter().sum()
}

fn max_array(arr: &[i32], _n: i32) -> i32 {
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
    print!("Enter number of elements (1-100): ");
    io::stdout().flush().unwrap();

    let stdin = io::stdin();
    let mut reader = stdin.lock();
    let mut pending = String::new();

    let n = match next_i32(&mut reader, &mut pending) {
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
        match next_i32(&mut reader, &mut pending) {
            Some(val) => arr.push(val),
            None => {
                println!("Invalid or insufficient input");
                std::process::exit(1);
            }
        }
    }

    println!("Sum = {}", sum_array(&arr, n));
    println!("Max = {}", max_array(&arr, n));
}
