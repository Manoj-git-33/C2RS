"""Unit tests for MigrationValidator (all 10 required validation scenarios)."""

from core.migration_validator import MigrationValidator
from models.migration_models import MigrationDecision, MigrationPlan


def test_1_correct_fixed_array_migration() -> None:
    plan = MigrationPlan(
        decision_table=[
            MigrationDecision(
                c_construct="int numbers[5]",
                planned_rust_representation="[i32; 5]",
                ownership_mode="copy",
                reason="Fixed stack array",
            )
        ]
    )
    rust = "fn main() { let numbers: [i32; 5] = [0; 5]; println!(\"{}\", numbers[0]); }\n"
    res = MigrationValidator().validate(rust, plan)
    assert res.passed is True


def test_2_incorrect_fixed_array_migration() -> None:
    plan = MigrationPlan(
        decision_table=[
            MigrationDecision(
                c_construct="int numbers[5]",
                planned_rust_representation="[i32; 5]",
                ownership_mode="copy",
                reason="Fixed stack array",
            )
        ]
    )
    rust = "fn main() { let numbers: Vec<i32> = vec![0; 5]; println!(\"{}\", numbers[0]); }\n"
    res = MigrationValidator().validate(rust, plan)
    assert res.passed is False
    assert any(i.category == "type_consistency" for i in res.issues)


def test_3_correct_pointer_ownership() -> None:
    plan = MigrationPlan(
        memory_strategy="Box heap allocation",
        decision_table=[
            MigrationDecision(
                c_construct="int *ptr",
                planned_rust_representation="Box<i32>",
                ownership_mode="owned",
                mutable=True,
                reason="Single heap-allocated integer",
            )
        ],
    )
    rust = "fn main() { let mut ptr: Box<i32> = Box::new(100); *ptr += 1; }\n"
    res = MigrationValidator().validate(rust, plan)
    assert res.passed is True


def test_4_incorrect_pointer_ownership() -> None:
    plan = MigrationPlan(
        memory_strategy="Box heap allocation",
        decision_table=[
            MigrationDecision(
                c_construct="int *ptr",
                planned_rust_representation="Box<i32>",
                ownership_mode="owned",
                mutable=True,
                reason="Single heap-allocated integer",
            )
        ],
    )
    rust = "fn main() { let mut ptr: *mut i32 = std::ptr::null_mut(); }\n"
    res = MigrationValidator().validate(rust, plan)
    assert res.passed is False
    assert any(i.category == "ownership_consistency" for i in res.issues)


def test_5_const_pointer_migration() -> None:
    plan = MigrationPlan(
        decision_table=[
            MigrationDecision(
                c_construct="const int *p",
                planned_rust_representation="&i32",
                ownership_mode="borrowed",
                mutable=False,
                reason="Read-only borrow",
            )
        ]
    )
    good_rust = "fn read_val(p: &i32) -> i32 { *p }\n"
    bad_rust = "fn read_val(p: &mut i32) -> i32 { *p }\n"
    assert MigrationValidator().validate(good_rust, plan).passed is True
    bad_res = MigrationValidator().validate(bad_rust, plan)
    assert bad_res.passed is False
    assert any(i.category == "mutability_consistency" for i in bad_res.issues)


def test_6_nullable_pointer_migration() -> None:
    plan = MigrationPlan(
        decision_table=[
            MigrationDecision(
                c_construct="int *opt_p",
                planned_rust_representation="Option<&i32>",
                ownership_mode="borrowed",
                nullable=True,
                reason="Pointer may be NULL",
            )
        ]
    )
    good_rust = "fn inspect(opt_p: Option<&i32>) { if let Some(v) = opt_p { println!(\"{}\", v); } }\n"
    bad_rust = "fn inspect(opt_p: &i32) { println!(\"{}\", opt_p); }\n"
    assert MigrationValidator().validate(good_rust, plan).passed is True
    bad_res = MigrationValidator().validate(bad_rust, plan)
    assert bad_res.passed is False
    assert any(i.category == "nullability_consistency" for i in bad_res.issues)


def test_7_struct_field_type_consistency() -> None:
    plan = MigrationPlan(
        struct_mappings={"struct Point": "Point"},
        decision_table=[
            MigrationDecision(
                c_construct="Point.x",
                planned_rust_representation="i32",
                ownership_mode="copy",
            )
        ],
    )
    good_rust = "struct Point { x: i32, y: i32 }\n"
    bad_rust = "struct Point { x: f64, y: i32 }\n"
    assert MigrationValidator().validate(good_rust, plan).passed is True
    bad_res = MigrationValidator().validate(bad_rust, plan)
    assert bad_res.passed is False
    assert any(i.category == "struct_validation" for i in bad_res.issues)


def test_8_dynamic_memory_migration() -> None:
    plan = MigrationPlan(
        memory_strategy="Vec heap allocation",
        decision_table=[
            MigrationDecision(
                c_construct="malloc",
                planned_rust_representation="Vec<i32>",
                ownership_mode="owned",
                mutable=True,
            )
        ],
    )
    good_rust = "fn main() { let mut vals: Vec<i32> = Vec::with_capacity(5); vals.push(1); }\n"
    bad_rust = "fn main() { let vals = [0i32; 5]; }\n"
    assert MigrationValidator().validate(good_rust, plan).passed is True
    bad_res = MigrationValidator().validate(bad_rust, plan)
    assert bad_res.passed is False
    assert any(i.category == "memory_strategy" for i in bad_res.issues)


def test_9_unexpected_unsafe_rust() -> None:
    plan = MigrationPlan(unsafe_required=False)
    rust = "fn main() { unsafe { println!(\"hi\"); } }\n"
    res = MigrationValidator().validate(rust, plan)
    assert res.passed is False
    assert any(i.category == "unsafe_validation" for i in res.issues)


def test_10_semantically_equivalent_rust_representations() -> None:
    plan = MigrationPlan(
        decision_table=[
            MigrationDecision(
                c_construct="int numbers[5]",
                planned_rust_representation="[i32; 5]",
                ownership_mode="copy",
            )
        ]
    )
    # Inferred array literal [0i32; 5] without explicit : [i32; 5] annotation is semantically equivalent
    rust = "fn main() { let numbers = [0i32; 5]; println!(\"{}\", numbers[0]); }\n"
    res = MigrationValidator().validate(rust, plan)
    assert res.passed is True
