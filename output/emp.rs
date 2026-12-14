use std::io::{self, Write};

pub struct Employee {
    pub id: i32,
    pub name: String,
    pub salary: f32,
}

fn next_token(buf: &mut std::collections::VecDeque<String>) -> Option<String> {
    while buf.is_empty() {
        let mut line = String::new();
        if io::stdin().read_line(&mut line).ok()? == 0 {
            return None;
        }
        buf.extend(line.split_whitespace().map(String::from));
    }
    buf.pop_front()
}

fn display_employees(emp: &[Employee], n: i32) {
    println!("\n----- Employee Details -----");
    let limit = if n < 0 { 0 } else { n as usize };
    for i in 0..limit {
        if i >= emp.len() {
            break;
        }
        print!("\nEmployee ID: {}", emp[i].id);
        print!("\nName: {}", emp[i].name);
        print!("\nSalary: {:.2}\n", emp[i].salary);
    }
}

fn search_employee(emp: &[Employee], n: i32, search_id: i32) {
    let mut found = 0;
    let limit = if n < 0 { 0 } else { n as usize };
    for i in 0..limit {
        if i >= emp.len() {
            break;
        }
        if emp[i].id == search_id {
            print!("\nEmployee Found!");
            print!("\nName: {}", emp[i].name);
            print!("\nSalary: {:.2}\n", emp[i].salary);
            found = 1;
            break;
        }
    }
    if found == 0 {
        print!("\nEmployee not found!\n");
    }
}

fn main() {
    let mut token_buf = std::collections::VecDeque::new();
    let mut emp = Vec::new();

    print!("Enter number of employees: ");
    let _ = io::stdout().flush();

    let n_str = match next_token(&mut token_buf) {
        Some(s) => s,
        None => return,
    };
    let n: i32 = n_str.parse().unwrap_or(0);

    let limit = if n < 0 { 0 } else { n as usize };
    for _ in 0..limit {
        print!("\nEnter Employee ID: ");
        let _ = io::stdout().flush();
        let id_str = next_token(&mut token_buf).unwrap_or_else(|| "0".to_string());
        let id: i32 = id_str.parse().unwrap_or(0);

        print!("Enter Employee Name: ");
        let _ = io::stdout().flush();
        let name = next_token(&mut token_buf).unwrap_or_else(|| "".to_string());

        print!("Enter Employee Salary: ");
        let _ = io::stdout().flush();
        let salary_str = next_token(&mut token_buf).unwrap_or_else(|| "0.0".to_string());
        let salary: f32 = salary_str.parse().unwrap_or(0.0);

        emp.push(Employee {
            id,
            name,
            salary,
        });
    }

    display_employees(&emp, n);

    print!("\nEnter Employee ID to search: ");
    let _ = io::stdout().flush();
    let search_id_str = next_token(&mut token_buf).unwrap_or_else(|| "0".to_string());
    let search_id: i32 = search_id_str.parse().unwrap_or(0);

    search_employee(&emp, n, search_id);
}
