fn main() {
    let choice: i32 = 2;

    match choice {
        1 => {
            println!("One");
        }
        2 => {
            println!("Two");
        }
        3 => {
            println!("Three");
        }
        _ => {
            println!("Invalid choice");
        }
    }
}
