unsafe fn update_value(ptr: *mut *mut i32) {
    **ptr = 100;
}

unsafe fn change_pointer(ptr: *mut *mut i32, new_address: *mut i32) {
    *ptr = new_address;
}

fn main() {
    let mut first: i32 = 25;
    let mut second: i32 = 200;

    let mut p: *mut i32 = &mut first as *mut i32;
    let pp: *mut *mut i32 = &mut p as *mut *mut i32;

    println!("TEST 1: Double pointer");
    unsafe {
        println!("Original: {}", **pp);
    }

    unsafe {
        update_value(pp);
    }
    println!("Updated: {}", first);

    println!("\nTEST 2: Pointer address update");
    unsafe {
        println!("Before: {}", *p);
        change_pointer(&mut p as *mut *mut i32, &mut second as *mut i32);
        println!("After: {}", *p);
    }

    println!("\nTEST 3: Pointer-to-pointer dereference");
    unsafe {
        **pp = 500;
    }
    println!("Second: {}", second);
}
