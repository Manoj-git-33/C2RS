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
    let mut stdin_lock = stdin.lock();
    let mut pending = String::new();

    let n = match next_i32(&mut stdin_lock, &mut pending) {
        Some(val) => val,
        None => {
            println!("Invalid count");
            std::process::exit(1);
        }
    };

    if n <= 0 {
        println!("Invalid count");
        std::process::exit(1);
    }

    let mut values = Vec::new();
    for _ in 0..n {
        match next_i32(&mut stdin_lock, &mut pending) {
            Some(val) => values.push(val),
            None => {
                println!("Invalid input");
                std::process::exit(1);
            }
        }
    }

    if n >= 2 {
        values.swap(0, (n - 1) as usize);
    }

    for val in &values {
        print!("{} ", val);
    }
    println!();
}
