fn main() {
    let mut value: i32 = 100;

    let mut ptr1: *mut i32 = &mut value as *mut i32;
    let mut ptr2: *mut *mut i32 = &mut ptr1 as *mut *mut i32;
    let mut ptr3: *mut *mut *mut i32 = &mut ptr2 as *mut *mut *mut i32;

    println!("Original value: {}", value);

    unsafe {
        println!("Access through ptr1: {}", *ptr1);
        println!("Access through ptr2: {}", **ptr2);
        println!("Access through ptr3: {}", ***ptr3);

        ***ptr3 = 500;

        println!("Modified value: {}", value);
        println!("After modification through ptr3: {}", ***ptr3);
    }
}
