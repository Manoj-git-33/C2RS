use std::io::{self, BufRead, Write};

fn sum_array(arr: &[i32]) -> i32 {
    arr.iter().sum()
}

fn max_array(arr: &[i32]) -> i32 {
    *arr.iter().max().unwrap_or(&0)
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

    let mut arr = [0i32; 100];
    for i in 0..(n as usize) {
        match next_i32(&mut reader, &mut pending) {
            Some(val) => {
                arr[i] = val;
            }
            None => {
                break;
            }
        }
    }

    let slice = &arr[0..(n as usize)];
    println!("Sum = {}", sum_array(slice));
    println!("Max = {}", max_array(slice));
}
