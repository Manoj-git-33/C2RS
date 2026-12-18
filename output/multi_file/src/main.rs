mod math_utils;

use std::collections::VecDeque;
use std::io::{self, Read};

fn main() {
    let mut buffer = String::new();
    if io::stdin().read_to_string(&mut buffer).is_err() {
        println!("Invalid input");
        std::process::exit(1);
    }

    let mut tokens = VecDeque::new();
    for part in buffer.split_whitespace() {
        tokens.push_back(part);
    }

    let a = match tokens.pop_front() {
        Some(s) => match s.parse::<i32>() {
            Ok(v) => v,
            Err(_) => {
                println!("Invalid input");
                std::process::exit(1);
            }
        },
        None => {
            println!("Invalid input");
            std::process::exit(1);
        }
    };

    let b = match tokens.pop_front() {
        Some(s) => match s.parse::<i32>() {
            Ok(v) => v,
            Err(_) => {
                println!("Invalid input");
                std::process::exit(1);
            }
        },
        None => {
            println!("Invalid input");
            std::process::exit(1);
        }
    };

    let res = math_utils::compute_pair(a, b);
    let mut ok = false;
    let q = math_utils::safe_divide(a, b, &mut ok);

    println!("Sum = {}", res.sum);
    println!("Product = {}", res.product);
    if ok {
        println!("Division = {}", q);
    } else {
        println!("Division not possible");
    }
}
