use std::io::Read;
fn main() {
    let mut s = String::new();
    let _ = std::io::stdin().read_to_string(&mut s);
    let nums: Vec<i32> = s.split_whitespace().filter_map(|x| x.parse().ok()).collect();
    if nums.len() >= 2 { println!("Sum={}", nums[0] + nums[1]); }
}
