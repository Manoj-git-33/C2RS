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

pub fn sum_array(arr: &[i32], n: i32) -> i32 {
    let mut total: i32 = 0;
    let mut i: i32 = 0;
    while i < n {
        total += arr[i as usize];
        i += 1;
    }
    total
}

pub fn max_array(arr: &[i32], n: i32) -> i32 {
    let mut max_val: i32 = arr[0];
    let mut i: i32 = 1;
    while i < n {
        let val = arr[i as usize];
        if val > max_val {
            max_val = val;
        }
        i += 1;
    }
    max_val
}

fn main() {
    let mut token_buf = std::collections::VecDeque::new();
    print!("Enter number of elements (1-100): ");
    io::stdout().flush().unwrap();

    let n = match next_token(&mut token_buf).and_then(|s| s.parse::<i32>().ok()) {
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
    let mut i: i32 = 0;
    while i < n {
        if let Some(token) = next_token(&mut token_buf) {
            if let Ok(val) = token.parse::<i32>() {
                arr[i as usize] = val;
                i += 1;
            }
        }
    }

    let slice = &arr[..n as usize];
    println!("Sum = {}", sum_array(slice, n));
    println!("Max = {}", max_array(slice, n));
}
