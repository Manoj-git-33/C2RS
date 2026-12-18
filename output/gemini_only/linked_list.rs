struct Node {
    data: i32,
    next: Option<Box<Node>>,
}

impl Node {
    fn new(data: i32) -> Box<Node> {
        Box::new(Node {
            data,
            next: None,
        })
    }

    fn insert_beginning(head: Option<Box<Node>>, data: i32) -> Option<Box<Node>> {
        let mut new_node = Node::new(data);
        new_node.next = head;
        Some(new_node)
    }

    fn insert_end(head: Option<Box<Node>>, data: i32) -> Option<Box<Node>> {
        let new_node = Node::new(data);
        let mut head = head;

        match head {
            None => Some(new_node),
            Some(ref mut h) => {
                let mut temp = h;
                while temp.next.is_some() {
                    temp = temp.next.as_mut().unwrap();
                }
                temp.next = Some(new_node);
                head
            }
        }
    }

    fn delete(head: Option<Box<Node>>, key: i32) -> Option<Box<Node>> {
        let mut head = head;

        if let Some(ref mut h) = head {
            if h.data == key {
                let next_node = h.next.take();
                return next_node;
            }
        }

        let mut current = head.as_mut();
        while let Some(curr) = current {
            if let Some(ref mut next_node) = curr.next {
                if next_node.data == key {
                    curr.next = next_node.next.take();
                    break;
                }
            }
            current = curr.next.as_mut();
        }

        head
    }

    fn reverse(head: Option<Box<Node>>) -> Option<Box<Node>> {
        let mut prev: Option<Box<Node>> = None;
        let mut current = head;

        while let Some(mut curr) = current {
            let next = curr.next.take();
            curr.next = prev;
            prev = Some(curr);
            current = next;
        }

        prev
    }

    fn search(head: &Option<Box<Node>>, key: i32) -> i32 {
        let mut position = 0;
        let mut current = head;

        while let Some(curr) = current {
            if curr.data == key {
                return position;
            }
            current = &curr.next;
            position += 1;
        }

        -1
    }

    fn display(head: &Option<Box<Node>>) {
        let mut current = head;
        while let Some(curr) = current {
            print!("{} -> ", curr.data);
            current = &curr.next;
        }
        println!("NULL");
    }
}

fn main() {
    let mut head: Option<Box<Node>> = None;

    head = Node::insert_beginning(head, 30);
    head = Node::insert_beginning(head, 20);
    head = Node::insert_beginning(head, 10);

    head = Node::insert_end(head, 40);
    head = Node::insert_end(head, 50);

    println!("Original Linked List:");
    Node::display(&head);

    println!("\nSearching for 30:");
    println!("Position: {}", Node::search(&head, 30));

    println!("\nDeleting 20:");
    head = Node::delete(head, 20);
    Node::display(&head);

    println!("\nReversing Linked List:");
    head = Node::reverse(head);
    Node::display(&head);
}
