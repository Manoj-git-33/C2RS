use std::collections::VecDeque;
use std::io::{self, Write};

fn next_token(buf: &mut VecDeque<String>) -> Option<String> {
    while buf.is_empty() {
        let mut line = String::new();
        if io::stdin().read_line(&mut line).ok()? == 0 {
            return None;
        }
        buf.extend(line.split_whitespace().map(String::from));
    }
    buf.pop_front()
}

fn main() {
    let mut token_buf = VecDeque::new();

    print!("Enter first number: ");
    let _ = io::stdout().flush();
    let a: i32 = match next_token(&mut token_buf).and_then(|s| s.parse().ok()) {
        Some(val) => val,
        None => 0,
    };

    print!("Enter second number: ");
    let _ = io::stdout().flush();
    let b: i32 = match next_token(&mut token_buf).and_then(|s| s.parse().ok()) {
        Some(val) => val,
        None => 0,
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
