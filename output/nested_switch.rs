fn next_token(buf: &mut std::collections::VecDeque<String>) -> Option<String> {
    while buf.is_empty() {
        let mut line = String::new();
        if std::io::stdin().read_line(&mut line).ok()? == 0 {
            return None;
        }
        buf.extend(line.split_whitespace().map(String::from));
    }
    buf.pop_front()
}

fn main() {
    let mut tokens = std::collections::VecDeque::new();

    let department = next_token(&mut tokens)
        .and_then(|s| s.parse::<i32>().ok())
        .unwrap_or(0);
    let role = next_token(&mut tokens)
        .and_then(|s| s.parse::<i32>().ok())
        .unwrap_or(0);

    match department {
        1 => {
            println!("Engineering");
            match role {
                1 => {
                    println!("Developer");
                }
                2 => {
                    println!("Tester");
                }
                _ => {
                    println!("Unknown Role");
                }
            }
        }
        2 => {
            println!("Management");
            match role {
                1 => {
                    println!("Manager");
                }
                2 => {
                    println!("HR");
                }
                _ => {
                    println!("Unknown Role");
                }
            }
        }
        _ => {
            println!("Unknown Department");
        }
    }
}
