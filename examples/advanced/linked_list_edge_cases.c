#include <stdio.h>
#include <stdlib.h>

struct Node {
    int data;
    struct Node* next;
};

// Create a new node
struct Node* createNode(int data) {
    struct Node* newNode = (struct Node*)malloc(sizeof(struct Node));

    if (newNode == NULL) {
        printf("Memory allocation failed!\n");
        exit(1);
    }

    newNode->data = data;
    newNode->next = NULL;

    return newNode;
}

// Insert at beginning
struct Node* insertBeginning(struct Node* head, int data) {
    struct Node* newNode = createNode(data);
    newNode->next = head;
    return newNode;
}

// Insert at end
struct Node* insertEnd(struct Node* head, int data) {
    struct Node* newNode = createNode(data);

    if (head == NULL) {
        return newNode;
    }

    struct Node* temp = head;

    while (temp->next != NULL) {
        temp = temp->next;
    }

    temp->next = newNode;
    return head;
}

// Delete a node by value
struct Node* deleteNode(struct Node* head, int key) {
    if (head == NULL) {
        return NULL;
    }

    if (head->data == key) {
        struct Node* temp = head->next;
        free(head);
        return temp;
    }

    struct Node* current = head;

    while (current->next != NULL && current->next->data != key) {
        current = current->next;
    }

    if (current->next != NULL) {
        struct Node* temp = current->next;
        current->next = temp->next;
        free(temp);
    }

    return head;
}

// Reverse linked list
struct Node* reverseList(struct Node* head) {
    struct Node* prev = NULL;
    struct Node* current = head;
    struct Node* next = NULL;

    while (current != NULL) {
        next = current->next;
        current->next = prev;
        prev = current;
        current = next;
    }

    return prev;
}

// Search an element
int search(struct Node* head, int key) {
    int position = 0;

    while (head != NULL) {
        if (head->data == key) {
            return position;
        }

        head = head->next;
        position++;
    }

    return -1;
}

// Display linked list
void display(struct Node* head) {
    while (head != NULL) {
        printf("%d -> ", head->data);
        head = head->next;
    }

    printf("NULL\n");
}

// Free entire linked list
void freeList(struct Node* head) {
    while (head != NULL) {
        struct Node* temp = head;
        head = head->next;
        free(temp);
    }
}



int main(void) {
    struct Node* head = NULL;

    printf("TEST 1: Empty list\n");
    display(head);
    printf("Search 10: %d\n", search(head, 10));
    head = reverseList(head);
    display(head);

    printf("\nTEST 2: Single node\n");
    head = insertEnd(head, 50);
    display(head);
    head = deleteNode(head, 50);
    display(head);

    printf("\nTEST 3: Delete middle node\n");
    head = insertEnd(head, 10);
    head = insertEnd(head, 20);
    head = insertEnd(head, 30);
    display(head);
    head = deleteNode(head, 20);
    display(head);

    printf("\nTEST 4: Delete tail node\n");
    head = deleteNode(head, 30);
    display(head);

    printf("\nTEST 5: Delete head node\n");
    head = deleteNode(head, 10);
    display(head);

    printf("\nTEST 6: Duplicate values\n");
    head = insertEnd(head, 100);
    head = insertEnd(head, 200);
    head = insertEnd(head, 100);
    display(head);
    printf("Search 100: %d\n", search(head, 100));

    printf("\nTEST 7: Delete missing value\n");
    head = deleteNode(head, 999);
    display(head);

    printf("\nTEST 8: Reverse multiple nodes\n");
    head = reverseList(head);
    display(head);

    freeList(head);
    return 0;
}
