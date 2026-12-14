use std::io::{self, Write};

fn next_token(buf: &mut std::collections::VecDeque<String>) -> Option<String> {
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
    let mut token_buffer = std::collections::VecDeque::new();

    print!("Enter first number: ");
    io::stdout().flush().unwrap();

    let a: i32 = match next_token(&mut token_buffer).and_then(|s| s.parse().ok()) {
        Some(val) => val,
        None => {
            eprintln!("Error reading first number");
            std::process::exit(1);
        }
    };

    print!("Enter second number: ");
    io::stdout().flush().unwrap();

    let b: i32 = match next_token(&mut token_buffer).and_then(|s| s.parse().ok()) {
        Some(val) => val,
        None => {
            eprintln!("Error reading second number");
            std::process::exit(1);
        }
    };

    println!("Addition = {}", a + b);
    println!("Subtraction = {}", a - b);
    println!("Multiplication = {}", a * b);

    if b != 0 {
        println!("Division = {}", a / b);
    } else {
        println!("Division not possible");
    }
}
