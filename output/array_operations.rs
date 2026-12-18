use std::io::{self, BufRead, Write};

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

fn sum_array(arr: &[i32]) -> i32 {
    arr.iter().sum()
}

fn max_array(arr: &[i32]) -> i32 {
    *arr.iter().max().unwrap_or(&0)
}

fn main() {
    let stdin = io::stdin();
    let mut reader = stdin.lock();
    let mut pending = String::new();

    print!("Enter number of elements (1-100): ");
    io::stdout().flush().unwrap();

    let n = match next_i32(&mut reader, &mut pending) {
        Some(val) if val > 0 && val <= 100 => val,
        _ => {
            println!("Invalid size");
            std::process::exit(1);
        }
    };

    let mut arr = [0i32; 100];
    let usize_n = n as usize;
    for i in 0..usize_n {
        if let Some(val) = next_i32(&mut reader, &mut pending) {
            arr[i] = val;
        }
    }

    let slice = &arr[..usize_n];
    println!("Sum = {}", sum_array(slice));
    println!("Max = {}", max_array(slice));
}
