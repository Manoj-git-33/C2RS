fn main() {
    let mut a: i32 = 10;
    let mut b: i32 = 20;
    let mut c: i32 = 30;

    let mut ptrs: [&mut i32; 3] = [&mut a, &mut b, &mut c];

    println!("Original values:");

    for i in 0..3 {
        print!("{} ", *ptrs[i]);
    }

    println!();

    *ptrs[0] = 100;
    *ptrs[1] = 200;
    *ptrs[2] = 300;

    println!("Modified values:");

    for i in 0..3 {
        print!("{} ", *ptrs[i]);
    }

    println!();
}
