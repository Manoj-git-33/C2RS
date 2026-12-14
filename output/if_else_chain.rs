fn main() {
    let marks: i32 = 75;
    if marks >= 90 {
        println!("Grade A");
    } else if marks >= 75 {
        println!("Grade B");
    } else if marks >= 50 {
        println!("Grade C");
    } else {
        println!("Fail");
    }
}
