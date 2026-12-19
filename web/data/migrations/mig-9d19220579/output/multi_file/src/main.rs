mod math_utils;

use math_utils::{compute_pair, safe_divide, MathResult};
use std::collections::VecDeque;
use std::io::{self, Read};

fn main() {
    let mut input = String::new();
    if io::stdin().read_to_string(&mut input).is_err() {
        println!("Invalid input");
        std::process::exit(1);
    }

    let mut tokens: VecDeque<&str> = input.split_whitespace().collect();

    let parse_next =
        |tokens: &mut VecDeque<&str>| -> Option<i32> { tokens.pop_front()?.parse::<i32>().ok() };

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

    let res: MathResult = compute_pair(a, b);
    let mut ok: i32 = 0;
    let q = safe_divide(a, b, &mut ok);

    println!("Sum = {}", res.sum);
    println!("Product = {}", res.product);
    if ok != 0 {
        println!("Division = {}", q);
    } else {
        println!("Division not possible");
    }
}
