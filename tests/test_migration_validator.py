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


def test_11_reject_raw_pointer_on_borrowed_plan() -> None:
    plan = MigrationPlan(
        decision_table=[
            MigrationDecision(
                c_construct="int *p",
                planned_rust_representation="&mut i32",
                ownership_mode="mutable_borrow",
                mutable=True,
            )
        ]
    )
    bad_rust = "fn bump(p: *mut i32) { unsafe { *p += 1; } }\n"
    res = MigrationValidator().validate(bad_rust, plan)
    assert res.passed is False
    assert any(i.category == "ownership_consistency" and "raw pointer" in i.actual for i in res.issues)


def test_12_explicit_lifetime_validation() -> None:
    plan = MigrationPlan(
        decision_table=[
            MigrationDecision(
                c_construct="const int* pick(const int *a, const int *b)",
                planned_rust_representation="&'a i32",
                ownership_mode="borrowed",
                mutable=False,
            )
        ]
    )
    good_rust = "fn pick<'a>(a: &'a i32, b: &'a i32) -> &'a i32 { if *a > *b { a } else { b } }\n"
    bad_rust = "fn pick(a: &i32, b: &i32) -> &i32 { a }\n"
    assert MigrationValidator().validate(good_rust, plan).passed is True
    bad_res = MigrationValidator().validate(bad_rust, plan)
    assert bad_res.passed is False
    assert any(i.category == "ownership_consistency" and "lifetime" in i.actual for i in bad_res.issues)


def test_13_signed_unsigned_and_float_width_validation() -> None:
    plan = MigrationPlan(
        decision_table=[
            MigrationDecision(
                c_construct="unsigned int number",
                planned_rust_representation="u32",
                ownership_mode="copy",
            ),
            MigrationDecision(
                c_construct="float a",
                planned_rust_representation="f32",
                ownership_mode="copy",
            ),
        ]
    )
    good_rust = "fn main() { let number: u32 = 4000000000; let a: f32 = 10.5; }\n"
    bad_rust = "fn main() { let number: i32 = 4000000000; let a: f64 = 10.5; }\n"
    assert MigrationValidator().validate(good_rust, plan).passed is True
    bad_res = MigrationValidator().validate(bad_rust, plan)
    assert bad_res.passed is False
    assert len(bad_res.issues) == 2


def test_14_duplicate_function_and_unsafe_safety_comment_warning() -> None:
    plan = MigrationPlan(unsafe_required=True)
    dup_rust = "fn helper() -> i32 { 1 }\nfn helper() -> i32 { 2 }\nfn main() {}\n"
    res = MigrationValidator().validate(dup_rust, plan)
    assert res.passed is False
    assert any("Duplicate function" in i.message for i in res.issues)

    undoc_unsafe = "fn main() { unsafe { let _x = 1; } }\n"
    res_warn = MigrationValidator().validate(undoc_unsafe, plan)
    assert res_warn.passed is True
    assert any("SAFETY:" in w for w in res_warn.warnings)


def test_15_reject_infinite_input_loop_without_eof_handling() -> None:
    plan = MigrationPlan()
    bad_loop = (
        "fn main() {\n"
        "    let mut i = 0;\n"
        "    while i < 5 {\n"
        "        if let Some(token) = next_token(&mut buf) {\n"
        "            if let Ok(val) = token.parse::<i32>() {\n"
        "                i += 1;\n"
        "            }\n"
        "        }\n"
        "    }\n"
        "}\n"
    )
    res_bad = MigrationValidator().validate(bad_loop, plan)
    assert res_bad.passed is False
    assert any("infinite loop" in i.message for i in res_bad.issues)

    good_loop = (
        "fn main() {\n"
        "    let mut i = 0;\n"
        "    while i < 5 {\n"
        "        match next_token(&mut buf).and_then(|s| s.parse::<i32>().ok()) {\n"
        "            Some(_v) => { i += 1; }\n"
        "            None => { std::process::exit(1); }\n"
        "        }\n"
        "    }\n"
        "}\n"
    )
    assert MigrationValidator().validate(good_loop, plan).passed is True
