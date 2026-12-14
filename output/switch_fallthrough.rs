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

    let choice_opt = next_token(&mut token_buf).and_then(|s| s.parse::<i32>().ok());

    match choice_opt {
        Some(choice) => match choice {
            1 => {
                println!("One");
                println!("Two");
                println!("Three");
            }
            2 => {
                println!("Two");
                println!("Three");
            }
            3 => {
                println!("Three");
            }
            _ => {
                println!("Invalid");
            }
        },
        None => {
            println!("Invalid input");
            std::process::exit(1);
        }
    }
}
