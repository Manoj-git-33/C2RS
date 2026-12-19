fn main() {
    let mut value: i32 = 100;

    let mut ptr1 = &mut value;
    let mut ptr2 = &mut ptr1;
    let mut ptr3 = &mut ptr2;

    println!("Original value: {}", value);

    println!("Access through ptr1: {}", *ptr1);
    println!("Access through ptr2: {}", **ptr2);
    println!("Access through ptr3: {}", ***ptr3);

    ***ptr3 = 500;

    println!("Modified value: {}", value);

    println!("After modification through ptr3: {}", ***ptr3);
}
