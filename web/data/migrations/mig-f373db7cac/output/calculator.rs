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

fn main() {
    let stdin = io::stdin();
    let mut reader = stdin.lock();
    let mut pending = String::new();

    print!("Enter first number: ");
    io::stdout().flush().unwrap();
    let a = match next_i32(&mut reader, &mut pending) {
        Some(val) => val,
        None => return,
    };

    print!("Enter second number: ");
    io::stdout().flush().unwrap();
    let b = match next_i32(&mut reader, &mut pending) {
        Some(val) => val,
        None => return,
    };

    println!("Addition = {}", a.wrapping_add(b));
    println!("Subtraction = {}", a.wrapping_sub(b));
    println!("Multiplication = {}", a.wrapping_mul(b));

    if b != 0 {
        println!("Division = {}", a / b);
    } else {
        println!("Division not possible");
    }
}
