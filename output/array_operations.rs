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

fn sum_array(arr: &[i32]) -> i32 {
    arr.iter().sum()
}

fn max_array(arr: &[i32]) -> i32 {
    let mut max_val = arr[0];
    for &val in &arr[1..] {
        if val > max_val {
            max_val = val;
        }
    }
    max_val
}

fn main() {
    let mut tokens = std::collections::VecDeque::new();

    print!("Enter number of elements (1-100): ");
    io::stdout().flush().unwrap();

    let n = match next_token(&mut tokens) {
        Some(tok) => match tok.parse::<i32>() {
            Ok(val) => val,
            Err(_) => {
                println!("Invalid size");
                std::process::exit(1);
            }
        },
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
        let val = match next_token(&mut tokens) {
            Some(tok) => match tok.parse::<i32>() {
                Ok(v) => v,
                Err(_) => 0,
            },
            None => 0,
        };
        arr.push(val);
    }

    println!("Sum = {}", sum_array(&arr));
    println!("Max = {}", max_array(&arr));
}
