"""Verification Agent (Agent 7): Evaluates migration quality and behavioural equivalence."""

from __future__ import annotations

import logging
import re

from models.analysis_models import CAnalysisReport
from models.migration_models import (
    CompilationResult,
    GeneratedRustCode,
    MemorySafetyEvidence,
    MigrationPlan,
    VerificationChecklist,
    VerificationGateResult,
    VerificationLevel,
    VerificationResult,
    VerificationStatus,
)
from models.test_models import TestSuiteResult

logger = logging.getLogger(__name__)


class VerifierAgent:
    """Reviews analysis, compilation, and differential test results to determine final status."""

    def verify(
        self,
        analysis: CAnalysisReport,
        plan: MigrationPlan,
        generated: GeneratedRustCode,
        compilation: CompilationResult,
        test_suite: TestSuiteResult,
    ) -> VerificationResult:
        """Evaluate all migration evidence without fabricating equivalence claims."""
        result = self._verify_core(analysis, plan, generated, compilation, test_suite)
        return self._apply_gates_and_verdict(result, analysis, plan, generated, compilation, test_suite)

    def _verify_core(
        self,
        analysis: CAnalysisReport,
        plan: MigrationPlan,
        generated: GeneratedRustCode,
        compilation: CompilationResult,
        test_suite: TestSuiteResult,
    ) -> VerificationResult:
        logger.info("Verifying migration for %s", analysis.file)

        unsafe_used = generated.unsafe_used or ("unsafe " in generated.rust_code or "unsafe{" in generated.rust_code)
        memory_notes: list[str] = []
        if unsafe_used:
            memory_notes.append("Generated Rust code contains `unsafe` blocks requiring manual audit.")
        else:
            memory_notes.append(
                "Zero `unsafe` blocks observed (note: absence of `unsafe` alone does not prove "
                "absence of integer overflow, logic errors, or bounds panics)."
            )
        if analysis.dynamic_memory and not unsafe_used:
            memory_notes.append("Dynamic C allocations were migrated to safe Rust ownership.")

        mp = analysis.memory_profile
        memory_findings = self._inspect_memory_safety(analysis, plan, generated, unsafe_used)
        mem_warn = bool(
            mp.pointer_arithmetic_detected
            or (mp.allocation_count > mp.deallocation_count)
            or any(f.status in ("VIOLATION", "POTENTIAL_RISK", "NEEDS_MANUAL_REVIEW") for f in memory_findings)
        )
        mem_status = "WARN" if mem_warn else "PASS"
        unsafe_status = "WARN" if unsafe_used else "PASS"

        manual_reasons: list[str] = []
        if analysis.unsupported_constructs:
            manual_reasons.append(
                f"Unsupported C constructs detected: {', '.join(analysis.unsupported_constructs)}"
            )
        if plan.unsupported_features:
            manual_reasons.append(
                f"Planner flagged unsupported features: {', '.join(plan.unsupported_features)}"
            )
        if unsafe_used:
            manual_reasons.append("Generated Rust uses `unsafe` code.")
        if any(f.status in ("VIOLATION", "POTENTIAL_RISK") for f in memory_findings):
            manual_reasons.append("Memory safety inspection flagged potential risks or violations.")
        if analysis.ub_report.has_critical_ub:
            ub_cats = ", ".join(analysis.ub_report.categories_flagged)
            manual_reasons.append(
                f"Critical C Undefined Behaviour detected ({ub_cats}); review Rust safety semantics."
            )

        resolved_ub: list[str] = []
        unresolved_ub: list[str] = []
        for ub_dec in plan.ub_safety_plan:
            label = f"{ub_dec.ub_category} (line {ub_dec.line or '-'})"
            if ub_dec.required_pattern_hint and re.search(ub_dec.required_pattern_hint, generated.rust_code):
                resolved_ub.append(f"{label}: {ub_dec.rust_strategy} [{ub_dec.behavioural_difference_note}]")
            elif ub_dec.severity == "high":
                unresolved_ub.append(f"{label}: missing `{ub_dec.rust_strategy}`")
            else:
                resolved_ub.append(f"{label}: {ub_dec.behavioural_difference_note}")

        if resolved_ub:
            memory_notes.append(
                "Safety improvement: C undefined behaviour replaced with safe Rust checks; "
                "invalid C execution paths intentionally differ and are not claimed equivalent."
            )

        if not compilation.compiled:
            checklist = VerificationChecklist(
                compilation="FAIL",
                differential_testing="NOT_RUN",
                memory_safety_analysis=mem_status,  # type: ignore[arg-type]
                unsafe_code_review=unsafe_status,  # type: ignore[arg-type]
                edge_case_testing="NOT_RUN",
            )
            return VerificationResult(
                status=VerificationStatus.COMPILATION_FAILED,
                verification_level=None,
                behaviour_classification="MIGRATION_FAILED",
                checklist=checklist,
                summary="Generated Rust code failed to compile within the retry limit.",
                memory_safety_notes=memory_notes,
                memory_safety_findings=memory_findings,
                unsupported_c_features=analysis.unsupported_constructs,
                unsafe_rust_used=unsafe_used,
                manual_review_required=True,
                manual_review_reasons=manual_reasons + ["Rust compilation failed."],
                resolved_ub_findings=resolved_ub,
                unresolved_ub_findings=unresolved_ub,
                formal_equivalence_claimed=False,
            )

        if not test_suite.c_compiled or test_suite.total_tests == 0:
            reasons = manual_reasons + list(test_suite.testing_limitations)
            checklist = VerificationChecklist(
                compilation="PASS",
                differential_testing="NOT_RUN",
                memory_safety_analysis=mem_status,  # type: ignore[arg-type]
                unsafe_code_review=unsafe_status,  # type: ignore[arg-type]
                edge_case_testing="NOT_RUN",
            )
            return VerificationResult(
                status=VerificationStatus.COMPILED_BUT_NOT_FULLY_TESTED,
                verification_level=VerificationLevel.COMPILED,
                checklist=checklist,
                summary=(
                    "Rust code compiled successfully, but differential testing against the "
                    "original C binary could not be completed."
                ),
                memory_safety_notes=memory_notes,
                memory_safety_findings=memory_findings,
                unsupported_c_features=analysis.unsupported_constructs,
                unsafe_rust_used=unsafe_used,
                manual_review_required=True,
                manual_review_reasons=reasons,
                resolved_ub_findings=resolved_ub,
                unresolved_ub_findings=unresolved_ub,
                formal_equivalence_claimed=False,
            )

        unresolved: list[str] = []
        for res in test_suite.results:
            if not res.behaviourally_equivalent:
                unresolved.append(f"[{res.test_case.name}] " + "; ".join(res.differences))

        if test_suite.failed_tests > 0:
            checklist = VerificationChecklist(
                compilation="PASS",
                differential_testing="FAIL",
                memory_safety_analysis=mem_status,  # type: ignore[arg-type]
                unsafe_code_review=unsafe_status,  # type: ignore[arg-type]
                edge_case_testing="FAIL",
            )
            return VerificationResult(
                status=VerificationStatus.BEHAVIOUR_MISMATCH,
                verification_level=VerificationLevel.COMPILED,
                checklist=checklist,
                summary=(
                    f"{test_suite.passed_tests}/{test_suite.total_tests} differential tests passed; "
                    f"{test_suite.failed_tests} failed."
                ),
                unresolved_differences=unresolved,
                memory_safety_notes=memory_notes,
                memory_safety_findings=memory_findings,
                unsupported_c_features=analysis.unsupported_constructs,
                unsafe_rust_used=unsafe_used,
                manual_review_required=True,
                manual_review_reasons=manual_reasons + ["Behavioral differences detected in tests."],
                resolved_ub_findings=resolved_ub,
                unresolved_ub_findings=unresolved_ub,
                formal_equivalence_claimed=False,
            )

        safer_count = sum(1 for r in test_suite.results if r.equivalence_classification == "SAFER_BEHAVIOUR")
        unverif_count = sum(1 for r in test_suite.results if r.equivalence_classification == "UNVERIFIABLE")
        ub_reasons = sorted({r.ub_reason for r in test_suite.results if r.ub_reason})
        unverified_notes: list[str] = []
        if safer_count:
            unverified_notes.append(
                f"{safer_count} test(s) used invalid/UB C input; Rust handled them safely (SAFER_BEHAVIOUR, not C-equivalent)."
            )
        if unverif_count:
            unverified_notes.append(
                f"{unverif_count} test(s) triggered C undefined behaviour ({', '.join(ub_reasons) or 'UB'}) and are classified UNVERIFIABLE as equivalence oracles."
            )

        has_edge_coverage = (
            test_suite.total_tests >= 2
            and not test_suite.testing_limitations
            and not test_suite.nondeterministic_detected
        )
        edge_status = "PASS" if has_edge_coverage else "PARTIAL"
        if edge_status == "PARTIAL":
            unverified_notes.extend(test_suite.testing_limitations)

        beh_class = (
            "VERIFIED_WITH_SAFETY_IMPROVEMENTS"
            if (safer_count > 0 or unverif_count > 0 or resolved_ub)
            else "BEHAVIOUR_PRESERVING"
        )

        checklist = VerificationChecklist(
            compilation="PASS",
            differential_testing="PASS",
            memory_safety_analysis=mem_status,  # type: ignore[arg-type]
            unsafe_code_review=unsafe_status,  # type: ignore[arg-type]
            edge_case_testing=edge_status,  # type: ignore[arg-type]
        )

        if manual_reasons or test_suite.nondeterministic_detected:
            if test_suite.nondeterministic_detected:
                manual_reasons.append("Nondeterministic behavior limits automated equivalence guarantees.")
            level = (
                VerificationLevel.SAFETY_REVIEWED
                if (mem_status == "PASS" and unsafe_status == "PASS")
                else VerificationLevel.BEHAVIOURALLY_VERIFIED
            )
            return VerificationResult(
                status=VerificationStatus.NEEDS_MANUAL_REVIEW,
                verification_level=level,
                behaviour_classification=beh_class,  # type: ignore[arg-type]
                unverified_notes=unverified_notes,
                checklist=checklist,
                summary=(
                    f"All {test_suite.total_tests} tests passed, but manual review is required "
                    "due to safety/nondeterminism/unsupported construct flags."
                ),
                memory_safety_notes=memory_notes,
                memory_safety_findings=memory_findings,
                unsupported_c_features=analysis.unsupported_constructs,
                unsafe_rust_used=unsafe_used,
                manual_review_required=True,
                manual_review_reasons=manual_reasons,
                resolved_ub_findings=resolved_ub,
                unresolved_ub_findings=unresolved_ub,
                formal_equivalence_claimed=False,
            )

        if edge_status == "PASS" and mem_status == "PASS" and unsafe_status == "PASS":
            level = VerificationLevel.FULLY_VERIFIED
        elif mem_status == "PASS" and unsafe_status == "PASS":
            level = VerificationLevel.SAFETY_REVIEWED
        else:
            level = VerificationLevel.BEHAVIOURALLY_VERIFIED

        return VerificationResult(
            status=VerificationStatus.VERIFIED,
            verification_level=level,
            behaviour_classification=beh_class,  # type: ignore[arg-type]
            unverified_notes=unverified_notes,
            checklist=checklist,
            summary=(
                f"Rust compiled cleanly and passed {test_suite.passed_tests}/{test_suite.total_tests} "
                f"differential tests against the original C binary (level: {level.value}). "
                "Empirical differential verification; not a formal mathematical proof."
            ),
            memory_safety_notes=memory_notes,
            memory_safety_findings=memory_findings,
            unsupported_c_features=analysis.unsupported_constructs,
            unsafe_rust_used=unsafe_used,
            manual_review_required=False,
            resolved_ub_findings=resolved_ub,
            unresolved_ub_findings=unresolved_ub,
            formal_equivalence_claimed=False,
        )

    @staticmethod
    def _inspect_memory_safety(
        analysis: CAnalysisReport,
        plan: MigrationPlan,
        generated: GeneratedRustCode,
        unsafe_used: bool,
    ) -> list[MemorySafetyEvidence]:
        """Inspect generated Rust against Stage 1-3 memory/concurrency/unsafe evidence."""
        findings: list[MemorySafetyEvidence] = []
        rust_lines = generated.rust_code.splitlines()

        for idx, raw_line in enumerate(rust_lines, start=1):
            stripped = raw_line.strip()
            if re.search(r"\bunsafe\b", stripped):
                prev_line = rust_lines[idx - 2].strip() if idx >= 2 else ""
                has_safety_comment = "// SAFETY:" in stripped or "// SAFETY:" in prev_line
                findings.append(
                    MemorySafetyEvidence(
                        category="unsafe_block",
                        rust_location=f"line {idx}",
                        affected_symbol="unsafe",
                        root_cause="Raw pointer/FFI/unsafe block used in generated Rust",
                        evidence=f"Found `unsafe` at line {idx} (SAFETY comment={'present' if has_safety_comment else 'missing'})",
                        severity="high" if not has_safety_comment else "medium",
                        confidence="high",
                        detection_method="rust_inspection",
                        status="NEEDS_MANUAL_REVIEW",
                        resolved=False,
                        uncertainty="SAFETY comment is an unverified claim requiring manual audit.",
                    )
                )
            if re.search(r"\bstatic\s+mut\b", stripped):
                findings.append(
                    MemorySafetyEvidence(
                        category="shared_mutable_state",
                        rust_location=f"line {idx}",
                        affected_symbol=stripped[:50],
                        root_cause="Unsynchronized mutable global (`static mut`)",
                        evidence="`static mut` bypasses Rust thread-safety and aliasing guarantees",
                        severity="high",
                        confidence="high",
                        detection_method="rust_inspection",
                        status="POTENTIAL_RISK",
                        resolved=False,
                        uncertainty="Concurrent or reentrant access may cause UB.",
                    )
                )
            if "mem::forget" in stripped or "std::mem::forget" in stripped:
                findings.append(
                    MemorySafetyEvidence(
                        category="ownership_pattern",
                        rust_location=f"line {idx}",
                        affected_symbol="mem::forget",
                        root_cause="Explicitly bypassed Drop via `mem::forget`",
                        evidence="May cause intentional or accidental memory/resource leak",
                        severity="high",
                        confidence="high",
                        detection_method="rust_inspection",
                        status="POTENTIAL_RISK",
                        resolved=False,
                        uncertainty="Verify whether C program intentionally leaked or transferred ownership.",
                    )
                )

        if analysis.dynamic_memory:
            has_forget = any(f.category == "ownership_pattern" for f in findings)
            if not unsafe_used and not has_forget:
                findings.append(
                    MemorySafetyEvidence(
                        category="dynamic_memory",
                        c_location=f"{analysis.file}",
                        affected_symbol="malloc/free",
                        root_cause="Manual C heap allocation",
                        evidence="Migrated to safe Rust ownership (Box/Vec) with zero `unsafe` blocks",
                        severity="low",
                        confidence="medium",
                        detection_method="ub_plan_cross_check",
                        status="SAFELY_TRANSFORMED",
                        resolved=True,
                        uncertainty="Empirical verification only; allocation-failure paths may differ.",
                    )
                )
            else:
                findings.append(
                    MemorySafetyEvidence(
                        category="dynamic_memory",
                        c_location=f"{analysis.file}",
                        affected_symbol="malloc/free",
                        root_cause="Manual C heap allocation retained unsafe or leak-prone patterns",
                        evidence="Generated Rust uses `unsafe` or `mem::forget`",
                        severity="high",
                        confidence="medium",
                        detection_method="ub_plan_cross_check",
                        status="NEEDS_MANUAL_REVIEW",
                        resolved=False,
                        uncertainty="Requires manual ownership and deallocation audit.",
                    )
                )

        if analysis.type_profile.atomic_qualifiers or "concurrency" in analysis.ub_report.categories_flagged:
            findings.append(
                MemorySafetyEvidence(
                    category="concurrency",
                    c_location=f"{analysis.file}",
                    affected_symbol=", ".join(analysis.type_profile.atomic_qualifiers) or "shared_globals",
                    root_cause="Atomic or concurrent shared-memory access in C",
                    evidence="Concurrency primitives inspected statically",
                    severity="medium",
                    confidence="medium",
                    detection_method="static_ast",
                    status="UNVERIFIED",
                    resolved=False,
                    uncertainty="Static inspection cannot prove race freedom across threads.",
                )
            )

        if analysis.type_profile.volatile_qualifiers:
            uses_volatile = "read_volatile" in generated.rust_code or "write_volatile" in generated.rust_code
            findings.append(
                MemorySafetyEvidence(
                    category="volatile_mmio",
                    c_location=f"{analysis.file}",
                    affected_symbol=", ".join(analysis.type_profile.volatile_qualifiers),
                    root_cause="C volatile memory/MMIO semantics",
                    evidence="Uses read_volatile/write_volatile" if uses_volatile else "Missing explicit volatile accessors",
                    severity="medium",
                    confidence="medium",
                    detection_method="rust_inspection",
                    status="NEEDS_MANUAL_REVIEW" if uses_volatile else "POTENTIAL_RISK",
                    resolved=False,
                    uncertainty="Hardware/MMIO timing and side effects cannot be verified in host tests.",
                )
            )

        return findings

    @staticmethod
    def _apply_gates_and_verdict(
        res: VerificationResult,
        analysis: CAnalysisReport,
        plan: MigrationPlan,
        generated: GeneratedRustCode,
        compilation: CompilationResult,
        test_suite: TestSuiteResult,
    ) -> VerificationResult:
        """Populate the 6 verification gates, detect contradictions, and compute final_verdict."""
        contradictions: list[str] = []
        if compilation.compiled and compilation.errors:
            contradictions.append(
                f"Compilation marked compiled=True despite {len(compilation.errors)} compiler error(s)."
            )
        if generated.rust_code.strip() and analysis.functions:
            defined_fns = set(re.findall(r"\bfn\s+([A-Za-z_][A-Za-z0-9_]*)\b", generated.rust_code))
            missing_fns = [fn for fn in analysis.functions if fn not in defined_fns]
            if missing_fns:
                contradictions.append(
                    f"Generated Rust is missing C function(s): {', '.join(missing_fns)}."
                )
        if res.unresolved_ub_findings and res.checklist.memory_safety_analysis == "PASS":
            contradictions.append("Unresolved UB findings exist while memory_safety_analysis is PASS.")

        is_toolchain_blocked = (
            not compilation.compiled
            and bool(compilation.errors)
            and all(e.type in ("toolchain_error", "io_error", "cargo_config_error") for e in compilation.errors)
        )
        c_toolchain_blocked = compilation.compiled and not test_suite.c_compiled

        # 6 deterministic gates
        src_ok = analysis.parse_success and not analysis.unsupported_constructs and not any(
            "missing C function" in c.lower() for c in contradictions
        )
        src_gate = VerificationGateResult(
            gate="source_semantic",
            status="PASS" if src_ok else ("FAIL" if not analysis.parse_success else "WARN"),
            evidence=f"parse_success={analysis.parse_success}, unsupported={len(analysis.unsupported_constructs)}",
        )
        ub_gate = VerificationGateResult(
            gate="undefined_behaviour",
            status="WARN" if (res.unresolved_ub_findings or analysis.ub_report.has_critical_ub) else "PASS",
            evidence=f"resolved={len(res.resolved_ub_findings)}, unresolved={len(res.unresolved_ub_findings)}",
        )
        comp_gate = VerificationGateResult(
            gate="compilation",
            status="BLOCKED" if is_toolchain_blocked else ("FAIL" if (not compilation.compiled or compilation.errors) else "PASS"),
            evidence=f"compiled={compilation.compiled}, errors={len(compilation.errors)}",
        )
        if not compilation.compiled:
            beh_status = "NOT_RUN"
        elif c_toolchain_blocked or test_suite.total_tests == 0:
            beh_status = "BLOCKED"
        elif test_suite.failed_tests > 0:
            beh_status = "FAIL"
        elif not test_suite.conclusive or res.checklist.edge_case_testing == "PARTIAL":
            beh_status = "WARN"
        else:
            beh_status = "PASS"
        beh_gate = VerificationGateResult(
            gate="behavioural",
            status=beh_status,  # type: ignore[arg-type]
            evidence=f"passed={test_suite.passed_tests}/{test_suite.total_tests}, conclusive={test_suite.conclusive}",
        )
        mem_gate = VerificationGateResult(
            gate="memory_safety",
            status=res.checklist.memory_safety_analysis,  # type: ignore[arg-type]
            evidence=f"findings={len(res.memory_safety_findings)}, unsafe={res.unsafe_rust_used}",
        )
        plat_warn = bool(plan.platform_constraints or plan.consistency_warnings)
        plat_gate = VerificationGateResult(
            gate="platform_compatibility",
            status="BLOCKED" if is_toolchain_blocked else ("WARN" if plat_warn else "PASS"),
            evidence=f"platform_constraints={len(plan.platform_constraints)}, consistency_warnings={len(plan.consistency_warnings)}",
        )
        gates = [src_gate, ub_gate, comp_gate, beh_gate, mem_gate, plat_gate]

        if contradictions:
            res.manual_review_required = True
            for c in contradictions:
                if c not in res.manual_review_reasons:
                    res.manual_review_reasons.append(c)

        ep = getattr(analysis, "embedded_profile", None)
        is_embedded = bool((ep and ep.is_embedded) or getattr(plan, "no_std_required", False))
        if is_embedded:
            res.hardware_verification_status = "HARDWARE_HIL_REQUIRED"
            hil_msg = (
                "Embedded/hardware behavior requires target cross-compilation and "
                "hardware-in-the-loop (HIL) verification; host tests cannot verify real hardware/MMIO/ISR timing."
            )
            res.manual_review_required = True
            if hil_msg not in res.manual_review_reasons:
                res.manual_review_reasons.append(hil_msg)
            if hil_msg not in res.unverified_notes:
                res.unverified_notes.append(hil_msg)
            if res.status == VerificationStatus.VERIFIED:
                res.status = VerificationStatus.NEEDS_MANUAL_REVIEW
            plat_gate.status = "WARN"
            plat_gate.evidence = f"embedded=True, no_std={getattr(plan, 'no_std_required', False)}, hil_required=True"

        if is_toolchain_blocked or c_toolchain_blocked:
            verdict = "BLOCKED"
        elif not compilation.compiled or test_suite.failed_tests > 0:
            verdict = "FAILED"
        elif res.manual_review_required or contradictions:
            verdict = "NEEDS_MANUAL_REVIEW"
        elif not test_suite.conclusive or res.checklist.edge_case_testing == "PARTIAL" or res.unverified_notes:
            verdict = "PARTIALLY_VERIFIED"
        else:
            verdict = "VERIFIED"

        res.verification_gates = gates
        res.contradictions_detected = contradictions
        res.final_verdict = verdict  # type: ignore[assignment]
        return res
