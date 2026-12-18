pub struct Node {
    pub data: i32,
    pub next: Option<Box<Node>>,
}

pub fn create_node(data: i32) -> Option<Box<Node>> {
    Some(Box::new(Node { data, next: None }))
}

pub fn insert_beginning(head: Option<Box<Node>>, data: i32) -> Option<Box<Node>> {
    let mut new_node = create_node(data);
    if let Some(ref mut node) = new_node {
        node.next = head;
    }
    new_node
}

pub fn insert_end(mut head: Option<Box<Node>>, data: i32) -> Option<Box<Node>> {
    let new_node = create_node(data);

    if head.is_none() {
        return new_node;
    }

    let mut temp: Option<&mut Node> = head.as_deref_mut();

    while let Some(node) = temp {
        if node.next.is_none() {
            node.next = new_node;
            break;
        }
        temp = node.next.as_deref_mut();
    }

    head
}

pub fn delete_node(mut head: Option<Box<Node>>, key: i32) -> Option<Box<Node>> {
    if head.is_none() {
        return None;
    }

    if let Some(ref node) = head {
        if node.data == key {
            return head.unwrap().next;
        }
    }

    let mut current: Option<&mut Node> = head.as_deref_mut();

    while let Some(node) = current {
        if let Some(ref mut next_node) = node.next {
            if next_node.data == key {
                let removed = node.next.take();
                if let Some(mut rem) = removed {
                    node.next = rem.next.take();
                }
                break;
            }
        }
        current = node.next.as_deref_mut();
    }

    head
}

pub fn reverse_list(head: Option<Box<Node>>) -> Option<Box<Node>> {
    let mut prev: Option<Box<Node>> = None;
    let mut current = head;
    while let Some(mut curr_node) = current {
        let next_node = curr_node.next.take();
        curr_node.next = prev;
        prev = Some(curr_node);
        current = next_node;
    }
    prev
}

pub fn search(head: &Option<Box<Node>>, key: i32) -> i32 {
    let mut position = 0;
    let mut current = head;
    while let Some(node) = current {
        if node.data == key {
            return position;
        }
        current = &node.next;
        position += 1;
    }
    -1
}

pub fn display(head: &Option<Box<Node>>) {
    let mut current = head;
    while let Some(node) = current {
        print!("{} -> ", node.data);
        current = &node.next;
    }
    println!("NULL");
}

fn main() {
    let mut head: Option<Box<Node>> = None;

    head = insert_beginning(head, 30);
    head = insert_beginning(head, 20);
    head = insert_beginning(head, 10);

    head = insert_end(head, 40);
    head = insert_end(head, 50);

    println!("Original Linked List:");
    display(&head);

    println!("\nSearching for 30:");
    println!("Position: {}", search(&head, 30));

    println!("\nDeleting 20:");
    head = delete_node(head, 20);
    display(&head);

    println!("\nReversing Linked List:");
    head = reverse_list(head);
    display(&head);
}
