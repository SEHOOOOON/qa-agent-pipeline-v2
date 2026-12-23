"""The target Requirement's SRS rules must reach separate, real checks (srs-scope-1.0)."""
from types import SimpleNamespace

import pytest

from pipeline_test_support import *
from qa_pipeline_agent1 import AGENT1_SYSTEM_INSTRUCTIONS
from qa_pipeline_agent2 import AGENT2_SYSTEM_INSTRUCTIONS
from qa_pipeline_contracts import *
from qa_pipeline_grounding import build_grounding_input
from qa_pipeline_srs_scope import (EXCLUSION_PREFIX, QA_SRS_SCOPE_RULES, srs_rule_parts, srs_scope_check1,
                                   srs_scope_check2)

TARGET = "REQ-FAN-001"


def scope_case(*quotes, excluded=(), out_of_scope=(), role="유지"):
    requirement = SrsRequirement(requirement_id=TARGET, statement="LOW·MED 풍량을 고를 수 있어야 합니다.",
        acceptance_criteria="잠금 장비, 오류 장비 → 거부하고 값 유지. 내부 값은 24.5처럼 소수일 수 있습니다. **(답 3)**")
    request = SimpleNamespace(target_requirement_id=TARGET, out_of_scope=list(out_of_scope))
    conditions = [ConfirmedCondition(condition_id=f"COND-{n:03d}", statement=f"규칙 {n}", source_type="SRS", source_text=quote,
                                     requirement_ids=[TARGET], 변경_구분=role) for n, quote in enumerate(quotes, 1)]
    return request, SimpleNamespace(confirmed_conditions=conditions, excluded_scope=list(excluded)), {TARGET: requirement}


def design(*tcs, reused=()):
    """tcs: (condition_execution, [(condition ids, action), ...])."""
    cases = []
    for number, (kind, results) in enumerate(tcs, 1):
        cases.append(SimpleNamespace(tc_id=f"TC-CAND-{number:03d}", condition_execution=ConditionExecution(kind),
            expected_results=[SimpleNamespace(result_id=f"ER-{i:03d}", source_condition_ids=list(ids), verify_after_step=action)
                              for i, (ids, action) in enumerate(results, 1)],
            execution_spec=SimpleNamespace(verifications=[SimpleNamespace(result_id=f"ER-{i:03d}", after_action_id=action)
                                                          for i, (_, action) in enumerate(results, 1)])))
    return SimpleNamespace(test_cases=cases, related_existing_tests=[SimpleNamespace(source_condition_ids=list(ids)) for ids in reused])


ALL = ("LOW·MED 풍량을 고를 수 있어야 합니다.", "잠금 장비 | 거부하고 값 유지", "오류 장비 | 거부하고 값 유지",
       "내부 값은 24.5처럼 소수일 수 있습니다.")


def test_requirement_is_cut_into_sentences_and_listed_items_without_notes():
    parts = srs_rule_parts(scope_case()[2][TARGET])
    assert parts == ["LOW·MED 풍량을 고를 수 있어야 합니다", "잠금 장비", "오류 장비", "거부하고 값 유지",
                     "내부 값은 24.5처럼 소수일 수 있습니다"]


@pytest.mark.parametrize("dropped", range(4))
def test_cp1_names_each_srs_part_that_disappeared(dropped):
    assert srs_scope_check1(*scope_case(*ALL)).status == CheckStatus.PASS
    result = srs_scope_check1(*scope_case(*(q for i, q in enumerate(ALL) if i != dropped)))
    assert result.status == CheckStatus.FAIL
    assert ALL[dropped].split(" | ")[0].rstrip(".") in result.message


def test_cp1_accepts_an_omission_only_with_the_request_exclusion():
    quotes = [q for q in ALL if not q.startswith("오류")]
    line = f"{EXCLUSION_PREFIX} 오류 장비 | 오류 장비 시험"
    assert srs_scope_check1(*scope_case(*quotes, excluded=[line], out_of_scope=["오류 장비 시험"])).status == CheckStatus.PASS
    assert srs_scope_check1(*scope_case(*quotes, excluded=[line])).status == CheckStatus.FAIL
    assert srs_scope_check1(*scope_case(*quotes, excluded=["오류 장비"], out_of_scope=["오류 장비 시험"])).status == CheckStatus.FAIL


def test_cp2_requires_a_check_for_every_kept_rule():
    request, analysis, _ = scope_case(*ALL[:3])
    one_each = [("SINGLE_FLOW", [([f"COND-{n:03d}"], "A1")]) for n in (1, 2, 3)]
    assert srs_scope_check2(request, analysis, design(*one_each)).status == CheckStatus.PASS
    missing = srs_scope_check2(request, analysis, design(*one_each[:2]))
    assert missing.status == CheckStatus.FAIL and "COND-003" in missing.message
    assert srs_scope_check2(request, analysis, design(*one_each[:2], reused=[["COND-003"]])).status == CheckStatus.PASS


def test_cp2_rejects_separable_rules_piled_into_one_tc():
    request, analysis, _ = scope_case(*ALL[:3])
    piled = design(("INDEPENDENT_VARIANTS", [(["COND-001"], "A1"), (["COND-002"], "A2"), (["COND-003"], "A3")]))
    result = srs_scope_check2(request, analysis, piled)
    assert result.status == CheckStatus.FAIL and "COND-001·COND-002" in result.message
    # One press decides them together, or the order itself is the requirement: one TC is right.
    together = design(("SINGLE_FLOW", [(["COND-001"], "A1"), (["COND-002"], "A1"), (["COND-003"], "A1")]))
    assert srs_scope_check2(request, analysis, together).status == CheckStatus.PASS
    ordered = design(("SEQUENTIAL_TRANSITION", [(["COND-001"], "A1"), (["COND-002"], "A2"), (["COND-003"], "A2")]))
    assert srs_scope_check2(request, analysis, ordered).status == CheckStatus.PASS


def test_supporting_notes_do_not_demand_a_test():
    request, analysis, _ = scope_case(*ALL, role="보조_근거")
    assert srs_scope_check2(request, analysis, design()) is None


def test_author_and_reviewer_read_the_same_scope_rules():
    assert QA_SRS_SCOPE_RULES in AGENT1_SYSTEM_INSTRUCTIONS and QA_SRS_SCOPE_RULES in AGENT2_SYSTEM_INSTRUCTIONS
    request, analysis, requirements = cp1_request(), cp1_valid_analysis(), cp1_requirements()
    payload = build_grounding_input("AGENT1", request, requirements, analysis)
    documents = {d["source_id"]: d["text"] for d in payload["source_documents"]}
    assert documents["SRS_SCOPE_RULES"] == QA_SRS_SCOPE_RULES
    items = {i["item_id"]: i["content"] for i in payload["items"] if i["kind"] == "SRS_SCOPE"}
    # Listed from the SRS, not from the analysis: a dropped rule cannot drop its own review.
    assert items["SRS_SCOPE/acceptance"]["source_text"] == requirements["REQ-TEMP-001"].acceptance_criteria


def test_live_cp1_stops_an_analysis_that_drops_the_acceptance_criteria():
    request, analysis, requirements = cp1_request(), cp1_valid_analysis(), cp1_requirements()
    assert pipeline_execution._agent1_checkpoint(request, analysis, requirements).status == CheckStatus.PASS
    analysis.confirmed_conditions[2].source_text = requirements["REQ-TEMP-001"].statement
    result = pipeline_execution._agent1_checkpoint(request, analysis, requirements)
    assert result.status == CheckStatus.FAIL and cp1_check(result, "CP1-SRS-SCOPE").status == CheckStatus.FAIL
