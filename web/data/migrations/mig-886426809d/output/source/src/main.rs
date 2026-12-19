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
    for word in buffer.split_whitespace() {
        tokens.push_back(word.to_string());
    }

    let parse_next =
        |tokens: &mut VecDeque<String>| -> Option<i32> { tokens.pop_front()?.parse::<i32>().ok() };

    let a = match parse_next(&mut tokens) {
        Some(val) => val,
        None => {
            println!("Invalid input");
            std::process::exit(1);
        }
    };

    let b = match parse_next(&mut tokens) {
        Some(val) => val,
        None => {
            println!("Invalid input");
            std::process::exit(1);
        }
    };

    let res = math_utils::compute_pair(a, b);
    let mut ok = 0;
    let q = math_utils::safe_divide(a, b, &mut ok);

    println!("Sum = {}", res.sum);
    println!("Product = {}", res.product);
    if ok != 0 {
        println!("Division = {}", q);
    } else {
        println!("Division not possible");
    }
}
