"""역할별 테스트가 공유하는 fixture, builder와 import."""

import json

import os

import subprocess

import sys

import time

import zipfile

from pathlib import Path

from qa_pipeline_v2 import load_srs_requirements, render_srs_context

REPO_ROOT = Path(__file__).resolve().parents[1]

from types import SimpleNamespace

import pytest

import qa_pipeline_ui as pipeline_ui


@pytest.fixture
def isolated_ui_srs(tmp_path_factory, monkeypatch):
    """Approval/rollback tests must never write the repository's real SRS."""
    original = pipeline_ui.DEFAULT_SRS
    before = original.read_bytes()
    isolated = tmp_path_factory.mktemp("isolated-ui-srs") / "srs.md"
    isolated.write_bytes(before)
    for function in (pipeline_ui.decide_candidate_asset,
                     pipeline_ui._decide_candidate_asset_impl,
                     pipeline_ui.PipelineUiBridge.__init__):
        monkeypatch.setattr(function, "__kwdefaults__",
                            {**function.__kwdefaults__, "srs_path": isolated})
    yield isolated
    assert original.read_bytes() == before, "UI test modified the repository SRS"

import qa_pipeline_execution as pipeline_execution
import qa_pipeline_orchestrator as pipeline_orchestrator

import qa_pipeline_reporting as pipeline_reporting

from qa_pipeline_v2 import Agent1Error, OpenAIAgent1

from qa_pipeline_v2 import (
    Agent1Analysis,
    AnalysisDecision,
    ChangeRequest,
    ConditionSource,
    ConfirmedCondition,
    RequirementEffect,
    RequirementRelation,
    SrsRequirement,
)

def agent1_analysis() -> Agent1Analysis:
    return Agent1Analysis(
        request_id="CR-TEST-001",
        change_type="MODIFIED",
        target_requirement_id="REQ-TEMP-001",
        change_summary="AUTO 모드 설정 범위를 변경한다.",
        before_condition="16~30°C",
        after_condition="18~30°C",
        confirmed_conditions=[
            ConfirmedCondition(
                condition_id="COND-001",
                statement="AUTO 모드의 설정 범위는 18~30°C다.",
                source_type=ConditionSource.CHANGE_REQUEST,
                source_text="AUTO 모드의 설정 범위는 18~30°C입니다.",
                requirement_ids=["REQ-TEMP-001"],
            )
        ],
        requirement_effects=[
            RequirementEffect(
                requirement_id="REQ-TEMP-001",
                relation=RequirementRelation.MODIFIED,
                reason="AUTO 모드 설정 범위가 변경된다.",
            )
        ],
        excluded_scope=[],
        information_gaps=[],
        user_questions=[],
        decision=AnalysisDecision.PROCEED,
    )

class Agent1FakeResponses:
    def __init__(self) -> None:
        self.kwargs = None

    def parse(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(
            id="resp_test",
            output_parsed=kwargs["text_format"].model_validate(agent1_analysis().model_dump(mode="json")),
            usage=SimpleNamespace(input_tokens=100, output_tokens=50, total_tokens=150),
        )

from pathlib import Path

from qa_pipeline_v2 import evaluate_checkpoint1

from qa_pipeline_v2 import (
    Agent1Analysis,
    AnalysisDecision,
    ChangeRequest,
    CheckStatus,
    HandoffStatus,
    ConditionSource,
    ConfirmedCondition,
    RequirementEffect,
    RequirementRelation,
)

from qa_pipeline_v2 import load_srs_requirements

REPO_ROOT = Path(__file__).resolve().parents[1]

def cp1_request() -> ChangeRequest:
    return ChangeRequest(
        request_id="CR-TEST-001",
        change_type="MODIFIED",
        target_requirement_id="REQ-TEMP-001",
        before_value="16~30°C",
        after_value="AUTO 모드는 18~30°C",
        description="AUTO 모드의 설정 범위를 18~30°C로 변경한다.",
        acceptance_notes=[
            "AUTO 모드에서 18°C는 허용합니다.",
            "AUTO 모드에서 18°C 미만 요청은 차단합니다.",
        ],
    )

# The whole target Requirement: CP1-SRS-SCOPE rejects an analysis that drops part of it.
CP1_TARGET_SRS_TEXT = "섭씨 설정 범위는 16~30°C여야 합니다. | " + load_srs_requirements(
    REPO_ROOT / "docs" / "01_PRODUCT_SRS.md")["REQ-TEMP-001"].acceptance_criteria


def cp1_valid_analysis() -> Agent1Analysis:
    return Agent1Analysis(
        request_id="CR-TEST-001",
        change_type="MODIFIED",
        target_requirement_id="REQ-TEMP-001",
        change_summary="AUTO 모드 설정 온도 하한을 18°C로 변경한다.",
        before_condition="현재 섭씨 설정 범위는 16~30°C다.",
        after_condition="변경 후 AUTO 모드는 18~30°C다.",
        confirmed_conditions=[
            ConfirmedCondition(
                condition_id="COND-001",
                statement="AUTO 모드에서 18°C는 허용한다.",
                source_type=ConditionSource.CHANGE_REQUEST,
                source_text="AUTO 모드에서 18°C는 허용합니다.",
                requirement_ids=["REQ-TEMP-001"],
            ),
            ConfirmedCondition(
                condition_id="COND-002",
                statement="AUTO 모드에서 18°C 미만 요청은 차단한다.",
                source_type=ConditionSource.CHANGE_REQUEST,
                source_text="AUTO 모드에서 18°C 미만 요청은 차단합니다.",
                requirement_ids=["REQ-TEMP-001"],
            ),
            ConfirmedCondition(
                condition_id="COND-003",
                statement="기존 섭씨 설정 범위는 16~30°C다.",
                source_type=ConditionSource.SRS,
                source_text=CP1_TARGET_SRS_TEXT,
                requirement_ids=["REQ-TEMP-001"],
            ),
            ConfirmedCondition(
                condition_id="COND-005",
                statement="AUTO 모드의 변경 후 설정 범위는 18~30°C다.",
                source_type=ConditionSource.CHANGE_REQUEST,
                source_text="AUTO 모드는 18~30°C",
                requirement_ids=["REQ-TEMP-001"],
            ),
        ],
        requirement_effects=[
            RequirementEffect(
                requirement_id="REQ-TEMP-001",
                relation=RequirementRelation.MODIFIED,
                reason="AUTO 모드 설정 범위가 변경된다.",
            ),
            RequirementEffect(
                requirement_id="REQ-CONTROL-001",
                relation=RequirementRelation.NO_IMPACT,
                reason="적용 명령 정책은 이번 단위 입력에서 변경하지 않는다.",
            ),
            RequirementEffect(
                requirement_id="REQ-NOTIFY-001",
                relation=RequirementRelation.NO_IMPACT,
                reason="알림 정책은 이번 단위 입력에서 변경하지 않는다.",
            ),
            RequirementEffect(
                requirement_id="REQ-STATE-001",
                relation=RequirementRelation.NO_IMPACT,
                reason="공통 상태 정합성 정책은 이번 단위 입력에서 변경하지 않는다.",
            )
        ],
        excluded_scope=["화씨 표시 정책"],
        information_gaps=[],
        user_questions=[],
        decision=AnalysisDecision.PROCEED,
    )

def cp1_requirements():
    return load_srs_requirements(REPO_ROOT / "docs" / "01_PRODUCT_SRS.md")

def cp1_check(result, rule_id: str):
    return next(item for item in result.checks if item.rule_id == rule_id)


def cp1_combined_srs_case():
    request, analysis, requirements = cp1_request(), cp1_valid_analysis(), cp1_requirements()
    target = requirements[request.target_requirement_id]
    analysis.confirmed_conditions[2].source_text = f"{target.statement} | {target.acceptance_criteria}"
    return request, analysis, requirements


def cp1_scope_case(*, direct=False, requirement_id="REQ-NOTIFY-001"):
    """Grounded scope evidence, independent of a specific product control point."""
    from qa_pipeline_contracts import RequirementScopeEvidence, ScopeBasis

    request = cp1_request()
    analysis = cp1_valid_analysis()
    requirements = cp1_requirements()
    statement = ("처리 결과와 일치하는 Toast를 표시합니다."
                 if requirement_id == "REQ-NOTIFY-001"
                 else "화면과 내부 상태가 일치합니다.")
    requirements[requirement_id] = SrsRequirement(
        requirement_id=requirement_id, statement=statement,
        acceptance_criteria=statement,
    )
    if direct:
        request.acceptance_notes.append(statement)
    analysis.confirmed_conditions.append(ConfirmedCondition(
        condition_id="COND-006", statement=statement, source_text=statement,
        source_type=ConditionSource.CHANGE_REQUEST if direct else ConditionSource.SRS,
        requirement_ids=[requirement_id],
    ))
    effect = next(item for item in analysis.requirement_effects
                  if item.requirement_id == requirement_id)
    effect.relation = RequirementRelation.VERIFY
    effect.reason = "하한 변경으로 차단되는 요청의 처리 결과에 영향을 줄 수 있습니다."
    effect.scope_evidence = RequirementScopeEvidence(
        basis=ScopeBasis.DIRECT_REQUEST if direct else ScopeBasis.CHANGE_DEPENDENCY,
        request_condition_ids=["COND-006"] if direct else ["COND-002"],
        srs_source_text=statement,
    )
    return request, analysis, requirements

from pathlib import Path

from types import SimpleNamespace

import pytest

from qa_pipeline_v2 import Agent2Error, OpenAIAgent2, AGENT2_SYSTEM_INSTRUCTIONS

from qa_pipeline_v2 import (
    Agent1Analysis,
    Agent2TestDesign,
    AnalysisDecision,
    CommonQaCriterion,
    ConfirmedCondition,
    ConditionChangeRole,
    ConditionSource,
    ControlPath,
    DomainQaCriterion,
    DoubleAssertPolicy,
    ExistingTestSelection,
    ExpectedResult,
    ObservationLayer,
    ProductTestCaseCandidate,
    RequirementEffect,
    RequirementRelation,
    TcPurpose,
    TcType,
    TestData as StructuredTestData,
)

def agent2_design() -> Agent2TestDesign:
    return Agent2TestDesign(
        request_id="CR-TEST-001",
        existing_tc_comparison_completed=True,
        test_cases=[
            ProductTestCaseCandidate(
                tc_id="TC-CAND-001",
                title="AUTO 모드 하한 차단 검증",
                purpose=TcPurpose.CHANGE_VALIDATION,
                test_type=TcType.BOUNDARY,
                requirement_ids=[
                    "REQ-TEMP-001",
                    "REQ-STATE-001",
                    "REQ-NOTIFY-001",
                ],
                source_condition_ids=["COND-001", "COND-002", "COND-003"],
                control_path=ControlPath.CENTRAL,
                target_role="PRIMARY_TEST_DEVICE",
                test_data=StructuredTestData(
                    initial_mode="AUTO",
                    requested_mode="AUTO",
                    initial_temperature_c=18,
                    requested_temperature_c=17,
                ),
                preconditions=["대상 장비가 AUTO 모드이고 설정 온도가 18°C다."],
                steps=["설정 온도를 18°C 미만으로 변경 요청한다."],
                    expected_results=[
                    ExpectedResult(
                        result_id="ER-001",
                        statement="화면의 설정 온도가 기존 값을 유지한다.",
                        observation_layer=ObservationLayer.UI,
                        source_condition_ids=["COND-001", "COND-002"],
                    ),
                    ExpectedResult(
                        result_id="ER-002",
                        statement="내부 설정 온도가 기존 값을 유지한다.",
                        observation_layer=ObservationLayer.INTERNAL_STATE,
                        source_condition_ids=["COND-002"],
                    ),
                    ExpectedResult(
                        result_id="ER-003",
                        statement="차단 안내 Toast가 표시된다.",
                        observation_layer=ObservationLayer.NOTIFICATION,
                        source_condition_ids=["COND-003"],
                    ),
                ],
                common_qa_criteria=[CommonQaCriterion.BOUNDARY_VALUE],
                domain_qa_criteria=[
                    DomainQaCriterion.TARGET_DEVICE_ACCURACY,
                    DomainQaCriterion.UI_INTERNAL_STATE_CONSISTENCY,
                ],
                feature_requirement_ids=["REQ-TEMP-001"],
                independent_execution=True,
                independence_reason="사전조건에서 대상 장비의 AUTO 모드와 초기 온도를 직접 구성한다.",
                double_assert_policy=DoubleAssertPolicy.REQUIRED,
                restore_required=False,
                restore_steps=[],
                automation_candidate=True,
                automation_reason="화면과 내부 상태를 모두 조회할 수 있다.",
            )
        ],
        coverage_summary="확정 조건 3개를 한 개의 경계값 TC로 연결했다.",
    )

class Agent2FakeResponses:
    def __init__(self) -> None:
        self.kwargs = None

    def parse(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(
            id="resp_agent2",
            output_parsed=agent2_design(),
            usage=SimpleNamespace(input_tokens=200, output_tokens=100, total_tokens=300),
        )

from qa_pipeline_v2 import evaluate_checkpoint2, evaluate_checkpoint3_plan



from qa_pipeline_v2 import (
    Agent1Analysis,
    Agent2TestDesign,
    AnalysisDecision,
    CheckStatus,
    CommonQaCriterion,
    ConfirmedCondition,
    ConditionSource,
    ControlPath,
    DomainQaCriterion,
    DoubleAssertPolicy,
    ExpectedResult,
    ObservationLayer,
    ProductTestCaseCandidate,
    RequirementEffect,
    RequirementRelation,
    SrsRequirement,
    TcPurpose,
    TcType,
    TestData as StructuredTestData,
)

def cp2_analysis() -> Agent1Analysis:
    return Agent1Analysis(
        request_id="CR-TEST-001",
        change_type="MODIFIED",
        target_requirement_id="REQ-TEMP-001",
        change_summary="AUTO 모드 하한 변경",
        before_condition="16~30°C",
        after_condition="18~30°C",
        confirmed_conditions=[
            ConfirmedCondition(
                condition_id="COND-001",
                statement="18°C 미만 요청을 차단한다.",
                source_type=ConditionSource.CHANGE_REQUEST,
                source_text="18°C 미만 요청을 차단한다.",
                requirement_ids=["REQ-TEMP-001"],
            ),
            ConfirmedCondition(
                condition_id="COND-002",
                statement="화면과 내부 온도가 기존 값을 유지한다.",
                source_type=ConditionSource.SRS,
                source_text="화면과 내부 설정 온도가 기존 값을 유지합니다.",
                requirement_ids=["REQ-STATE-001"],
            ),
            ConfirmedCondition(
                condition_id="COND-003",
                statement="차단 안내를 표시한다.",
                source_type=ConditionSource.CHANGE_REQUEST,
                source_text="차단 안내 Toast를 표시한다.",
                requirement_ids=["REQ-NOTIFY-001"],
            ),
        ],
        requirement_effects=[
            RequirementEffect(
                requirement_id="REQ-TEMP-001",
                relation=RequirementRelation.MODIFIED,
                reason="하한 변경",
            ),
            RequirementEffect(
                requirement_id="REQ-STATE-001",
                relation=RequirementRelation.VERIFY,
                reason="상태 유지 확인",
            ),
            RequirementEffect(
                requirement_id="REQ-NOTIFY-001",
                relation=RequirementRelation.VERIFY,
                reason="차단 안내 확인",
            ),
        ],
        decision=AnalysisDecision.PROCEED,
    )

def compound_reuse_fixture(values=("MED", "HIGH"), layout="split"):
    statement = f"{values[0]} 및 {values[1]} 값을 적용한 결과를 각각 확인한다."
    request = cp1_request().model_copy(update={"after_value": statement, "acceptance_notes": []})
    analysis = cp2_analysis().model_copy(update={
        "confirmed_conditions": [ConfirmedCondition(
            condition_id="COND-010", statement=statement, source_type=ConditionSource.CHANGE_REQUEST,
            source_text=statement, requirement_ids=["REQ-TEMP-001"],
        )],
        "requirement_effects": [RequirementEffect(requirement_id="REQ-TEMP-001",
            relation=RequirementRelation.MODIFIED, reason="두 입력 조건 검증")],
    })
    specs = tuple(pipeline.ExistingRegressionSpec(
        tc_id=f"TC-SPLIT-{i:03d}", test_function=f"test_split_{i}",
        requirement_ids=("REQ-TEMP-001",), covered_behaviors=(f"{value} 값을 적용한 결과를 확인한다.",),
        source="APPROVED",
    ) for i, value in enumerate(values, 1))
    if layout == "one_complete":
        specs = (pipeline.ExistingRegressionSpec(tc_id="TC-SPLIT-001", test_function="test_split_1",
            requirement_ids=("REQ-TEMP-001",), covered_behaviors=(statement,), source="APPROVED"),)
    elif layout == "actual_gap":
        specs = (specs[0], pipeline.ExistingRegressionSpec(tc_id="TC-SPLIT-002", test_function="test_split_2",
            requirement_ids=("REQ-TEMP-001",), covered_behaviors=(f"{values[0]} 값을 적용한다.",), source="APPROVED"))
    selections = [ExistingTestSelection(tc_id=s.tc_id, source_condition_ids=["COND-010"],
        selection_reason="조건 중 실제 담당 부분을 확인한다.") for s in specs]
    if layout == "missing_link":
        # Selected for a different condition, not coverage of the compound one.
        extra = analysis.confirmed_conditions[0].model_copy(update={
            "condition_id": "COND-011", "statement": f"{values[1]} 값을 확인한다.",
            "source_text": f"{values[1]} 값을 확인한다.",
        })
        analysis = analysis.model_copy(update={"confirmed_conditions": [*analysis.confirmed_conditions, extra]})
        selections[1] = selections[1].model_copy(update={"source_condition_ids": ["COND-011"]})
    design = Agent2TestDesign(request_id=request.request_id, existing_tc_comparison_completed=True,
        related_existing_tests=selections, test_cases=[], coverage_summary="조건별 기존 검증 연결")
    return request, analysis, design, specs


def cp2_requirements():
    return {
        item.requirement_id: item
        for item in [
            SrsRequirement(
                requirement_id="REQ-TEMP-001",
                statement="온도 범위",
                acceptance_criteria="범위 밖 차단",
            ),
            SrsRequirement(
                requirement_id="REQ-STATE-001",
                statement="상태 정합성",
                acceptance_criteria="화면과 내부 상태 일치",
            ),
            SrsRequirement(
                requirement_id="REQ-NOTIFY-001",
                statement="결과 안내",
                acceptance_criteria="Toast 표시",
            ),
        ]
    }

CP2_APPLY_STEP = "18°C 미만 온도를 요청한다."
import qa_pipeline_v2 as pipeline
CP2_RESTORATION = pipeline.StructuredRestoration(
    operation_steps=["준비 전 관찰한 설정 온도로 복원하고 적용한다."],
    confirmations=[pipeline.RestoreConfirmation(
        source_text=f"{target}를 준비 전 관찰값과 비교한다.", result_ids=[result_id],
        comparisons=[pipeline.RestoreComparison(result_id=result_id,
            source_excerpt=f"{target}를 준비 전 관찰값과 비교한다.", basis="OBSERVED_BASELINE")])
        for result_id, target in (("ER-001", "화면 온도"), ("ER-002", "내부 온도"))],
    verify_when="AFTER_RESTORE")


def cp2_valid_design() -> Agent2TestDesign:
    """Current-contract CP2 design (state effect, structured restoration, SRS proposal)."""
    return Agent2TestDesign(
        request_id="CR-TEST-001",
        existing_tc_comparison_completed=True,
        related_existing_tests=[
            ExistingTestSelection(
                tc_id="TC-TEMP-001",
                source_condition_ids=["COND-001"],
                selection_reason="변경된 온도 정책이 기존 상한 경계에 영향을 주는지 회귀 확인한다.",
            )
        ],
        test_cases=[
            ProductTestCaseCandidate(
                tc_id="TC-CAND-001",
                title="AUTO 모드 하한 차단",
                purpose=TcPurpose.CHANGE_VALIDATION,
                test_type=TcType.BOUNDARY,
                requirement_ids=[
                    "REQ-TEMP-001",
                    "REQ-STATE-001",
                    "REQ-NOTIFY-001",
                ],
                source_condition_ids=["COND-001", "COND-002", "COND-003"],
                control_path=ControlPath.CENTRAL,
                target_role="PRIMARY_TEST_DEVICE",
                test_data=StructuredTestData(
                    initial_mode="AUTO",
                    requested_mode="AUTO",
                    initial_temperature_c=18,
                    requested_temperature_c=17,
                ),
                preconditions=["AUTO 모드이고 설정 온도가 18°C다."],
                steps=[CP2_APPLY_STEP],
                expected_results=[
                    ExpectedResult(
                        result_id="ER-001",
                        statement="화면 온도가 기존 값을 유지한다.",
                        observation_layer=ObservationLayer.UI,
                        source_condition_ids=["COND-001", "COND-002"],
                        verify_after_step=CP2_APPLY_STEP,
                        observation_target="화면 온도",
                    ),
                    ExpectedResult(
                        result_id="ER-002",
                        statement="내부 온도가 기존 값을 유지한다.",
                        observation_layer=ObservationLayer.INTERNAL_STATE,
                        source_condition_ids=["COND-002"],
                        verify_after_step=CP2_APPLY_STEP,
                        observation_target="내부 온도",
                    ),
                    ExpectedResult(
                        result_id="ER-003",
                        statement="차단 안내가 표시된다.",
                        observation_layer=ObservationLayer.NOTIFICATION,
                        source_condition_ids=["COND-003"],
                        verify_after_step=CP2_APPLY_STEP,
                        observation_target="차단 안내",
                    ),
                ],
                common_qa_criteria=[CommonQaCriterion.BOUNDARY_VALUE],
                domain_qa_criteria=[
                    DomainQaCriterion.TARGET_DEVICE_ACCURACY,
                    DomainQaCriterion.UI_INTERNAL_STATE_CONSISTENCY,
                ],
                feature_requirement_ids=["REQ-TEMP-001"],
                independent_execution=True,
                independence_reason="사전조건에서 AUTO 모드와 초기 온도를 직접 구성한다.",
                double_assert_policy=DoubleAssertPolicy.REQUIRED,
                state_effect=pipeline.TcStateEffect.BLOCKED_CHANGE,
                restore_required=True,
                restoration=CP2_RESTORATION,
                restore_steps=[*CP2_RESTORATION.operation_steps,
                               *(item.source_text for item in CP2_RESTORATION.confirmations)],
                automation_candidate=True,
                automation_reason="UI와 내부 상태를 조회할 수 있다.",
            )
        ],
        srs_revision_proposals=[pipeline.SrsRevisionProposal(
            proposal_id="SRS-REV-001", requirement_id="REQ-TEMP-001", source_condition_ids=["COND-001"],
            current_acceptance_criteria="범위 밖 차단", proposed_acceptance_criteria="18°C 미만 요청을 차단한다.",
            reason="요청한 하한 변경")],
        coverage_summary="확정 조건 3개를 반영했다.",
    )

def cp2_check(result, rule_id: str):
    return next(item for item in result.checks if item.rule_id == rule_id)


def detailed_boundary_design():
    design = cp2_valid_design()
    tc = design.test_cases[0]
    tc.steps = [
        "중앙 관제 화면에서 대상 장비 카드를 선택한다.",
        "제어 패널의 설정 온도 입력란에 17°C를 입력한다.",
        "제어 패널의 적용 버튼을 누른다.",
    ]
    for result, target in zip(tc.expected_results, ["화면 온도", "내부 온도", "차단 안내"]):
        result.verify_after_step = tc.steps[-1]
        result.observation_target = target
    return design

def grouped_boundary_design() -> Agent2TestDesign:
    design = cp2_valid_design()
    test_case = design.test_cases[0]
    lower_step = "AUTO 모드에서 17°C를 요청해 하한 차단을 확인한다."
    reset_step = "상한 검증을 위해 AUTO 모드와 설정 온도 30°C를 독립적으로 다시 준비한다."
    upper_step = "AUTO 모드에서 31°C를 요청해 상한 차단을 확인한다."
    expected_results = [
        test_case.expected_results[0].model_copy(
            update={"verify_after_step": lower_step}
        ),
        test_case.expected_results[1].model_copy(
            update={"verify_after_step": lower_step}
        ),
        test_case.expected_results[2].model_copy(
            update={"verify_after_step": upper_step}
        ),
    ]
    grouped = test_case.model_copy(
        update={
            "title": "AUTO 모드 설정 온도 범위",
            "test_data": test_case.test_data.model_copy(
                update={
                    "requested_mode": None,
                    "requested_modes": ["AUTO"],
                    "requested_temperature_c": None,
                    "requested_temperatures_c": [17.0, 30.0, 31.0],
                }
            ),
            "condition_execution": pipeline.ConditionExecution.INDEPENDENT_VARIANTS,
            "grouping_reason": "같은 설정 온도 관제점의 AUTO 허용 범위라는 하나의 업무 규칙이다.",
            "intermediate_reset_steps": [reset_step],
            "steps": [lower_step, reset_step, upper_step],
            "expected_results": expected_results,
            "independence_reason": "하한과 상한 조건 사이에 AUTO 30°C 상태를 다시 준비해 서로 의존하지 않는다.",
        }
    )
    return design.model_copy(update={"test_cases": [grouped]})

from qa_pipeline_v2 import (
    _load_verified_agent1_run,
    _sha256_file,
    _write_json,
    _write_text_atomic,
)

def build_verified_agent1_run(tmp_path: Path) -> tuple[Path, str]:
    """A current-contract Agent 1 run (scripted review, not a live model result)."""
    from qa_pipeline_grounding import attach_grounding_check, check_review_record
    run_id = "RUN-20260813-120000-ABC123"
    run_dir = tmp_path / run_id
    run_dir.mkdir()
    request = cp1_request()
    analysis = cp1_valid_analysis()
    request_file = run_dir / "request.json"
    srs_file = run_dir / "srs_snapshot.md"
    analysis_file = run_dir / "agent1_change_analysis.json"
    checkpoint_file = run_dir / "checkpoint1.json"
    _write_json(request_file, request.model_dump(mode="json"))
    _write_text_atomic(
        srs_file,
        (REPO_ROOT / "docs" / "01_PRODUCT_SRS.md").read_text(encoding="utf-8"),
    )
    requirements = load_srs_requirements(srs_file)
    draft_file = run_dir / "agent1_link_draft_attempt_1.json"
    _write_json(draft_file, pipeline.agent1_link_draft(analysis).model_dump(mode="json"))
    payload = pipeline_execution._agent1_grounding_input(request, requirements, analysis)
    record = fake_grounding_record(payload)
    review_file = run_dir / "agent1_grounding_review.json"
    _write_json(review_file, record)
    checkpoint = attach_grounding_check(pipeline_execution._agent1_checkpoint(request, analysis, requirements),
                                        check_review_record(payload, record))
    _write_json(analysis_file, analysis.model_dump(mode="json"))
    _write_json(checkpoint_file, checkpoint.model_dump(mode="json"))
    _write_json(
        run_dir / "run_manifest.json",
        {
            **pipeline_execution._current_agent1_contract(),
            "run_id": run_id,
            "stage": "AGENT_1_CP1",
            "status": checkpoint.status.value,
            "handoff_status": checkpoint.handoff_status.value,
            "requirement_link_source": {"file": draft_file.name, "sha256": _sha256_file(draft_file)},
            "grounding_review_sha256": _sha256_file(review_file),
            "request_sha256": _sha256_file(request_file),
            "srs_sha256": _sha256_file(srs_file),
            "agent1_analysis_sha256": _sha256_file(analysis_file),
            "checkpoint1_sha256": _sha256_file(checkpoint_file),
        },
    )
    return run_dir, run_id


import qa_pipeline_v2 as pipeline

from qa_pipeline_v2 import (
    Agent3AutomationPlan,
    Agent3EligibilityStatus,
    AssertionStrategy,
    AutomationAction,
    AutomationActionType,
    AutomationAssertion,
    AutomationCandidateStatus,
    AutomationPhase,
    CheckStatus,
    ObservedUiElement,
    OpenAIAgent3,
    ProductTestCaseCandidate,
    TrialOutcome,
    UiObservation,
    compile_automation_candidate,
    build_agent3_model_input,
    evaluate_agent3_eligibility,
    evaluate_compiled_candidate,
    inspect_target_ui,
    run_candidate_trial,
)


def current_agent2_design(request, analysis) -> Agent2TestDesign:
    """A design that passes the current CP2 for cp1_request()/cp1_valid_analysis()."""
    conditions = ["COND-001", "COND-002", "COND-003", "COND-005"]
    step = "변경된 하한 경계값을 요청한다."
    restore = ["대상 장비를 시험 전 온도로 복원한다.", "화면 온도가 시험 전 기록한 상태와 같은지 확인한다."]
    tc = ProductTestCaseCandidate(
        tc_id="TC-CAND-001", title="AUTO 모드 변경 범위 확인", purpose=TcPurpose.CHANGE_VALIDATION,
        test_type=TcType.BOUNDARY, requirement_ids=["REQ-TEMP-001"], source_condition_ids=conditions,
        control_path=ControlPath.CENTRAL, target_role="PRIMARY_TEST_DEVICE",
        test_data=StructuredTestData(initial_mode="AUTO", requested_mode="AUTO",
                                     initial_temperature_c=18, requested_temperature_c=17),
        preconditions=["대상 장비가 AUTO 모드다."],
        steps=["중앙 관제 화면에서 대상 장비 카드를 선택한다.", step],
        expected_results=[ExpectedResult(result_id="ER-001", statement="화면 온도가 변경 조건과 일치한다.",
            observation_target="화면 온도", verify_after_step=step, observation_layer=ObservationLayer.UI,
            source_condition_ids=conditions)],
        common_qa_criteria=[CommonQaCriterion.BOUNDARY_VALUE],
        domain_qa_criteria=[DomainQaCriterion.TARGET_DEVICE_ACCURACY],
        feature_requirement_ids=["REQ-TEMP-001"], independent_execution=True,
        independence_reason="사전조건에서 대상 장비의 모드와 초기 온도를 직접 구성한다.",
        double_assert_policy=DoubleAssertPolicy.UI_ONLY,
        double_assert_reason="이 단위 Fixture는 화면 경계 결과만 확인한다.",
        state_effect=pipeline.TcStateEffect.BLOCKED_CHANGE, restore_required=True, restore_steps=restore,
        restoration=pipeline.StructuredRestoration(operation_steps=restore[:1],
            confirmations=[pipeline.RestoreConfirmation(source_text=restore[1], result_ids=["ER-001"],
                comparisons=[pipeline.RestoreComparison(result_id="ER-001", source_excerpt=restore[1],
                                                       basis="OBSERVED_BASELINE")])],
            verify_when="AFTER_RESTORE"),
        automation_candidate=True, automation_reason="화면에서 요청 결과를 확인할 수 있다.")
    return Agent2TestDesign(
        request_id=request.request_id, existing_tc_comparison_completed=True,
        related_existing_tests=[ExistingTestSelection(tc_id="TC-TEMP-001", source_condition_ids=["COND-001"],
            selection_reason="변경 대상 온도 정책의 기존 경계 TC를 회귀 확인한다.")],
        test_cases=[tc],
        srs_revision_proposals=[pipeline.SrsRevisionProposal(
            proposal_id="SRS-REV-001", requirement_id="REQ-TEMP-001", source_condition_ids=conditions,
            current_acceptance_criteria=("범위 안 요청은 반영되고 범위 밖 요청은 차단되며 "
                                         "화면·내부 설정 온도가 기존 값을 유지합니다."),
            proposed_acceptance_criteria=("AUTO 모드에서는 18~30°C 요청을 허용하고 범위 밖 요청은 "
                                          "차단하며 화면·내부 설정 온도가 기존 값을 유지합니다."),
            reason="AUTO 모드 하한 변경을 SRS 인수 기준에 반영합니다.")],
        coverage_summary="확정 조건을 변경 검증 TC에 연결했다.",
        excluded_scope=analysis.excluded_scope, excluded_information_gaps=analysis.information_gaps)


def build_verified_agent2_run(tmp_path: Path) -> tuple[Path, str]:
    """A current-contract Agent 2 run made by run_agent2 with scripted model/review."""
    run_dir, run_id = build_verified_agent1_run(tmp_path)

    class ScriptedAgent2:
        def __init__(self, *, model=None):
            self.model = model or "scripted-agent2"

        def design(self, request, analysis, requirements, **kwargs):
            return pipeline.Agent2Response(design=current_agent2_design(request, analysis), response_id=None,
                model=self.model, usage={"input_tokens": 0, "output_tokens": 0, "total_tokens": 0})

    reviewer = SimpleNamespace(review=lambda payload: fake_grounding_record(payload))
    saved = pipeline_execution.OpenAIAgent2, pipeline_execution.OpenAIGroundingReviewer
    pipeline_execution.OpenAIAgent2 = ScriptedAgent2
    pipeline_execution.OpenAIGroundingReviewer = lambda **kwargs: reviewer
    try:
        code = pipeline_execution.run_agent2(SimpleNamespace(run_id=run_id, runs_root=str(tmp_path), model=None,
            approved_assets_root=str(REPO_ROOT / "approved_assets")))
    finally:
        pipeline_execution.OpenAIAgent2, pipeline_execution.OpenAIGroundingReviewer = saved
    assert code == 0, (run_dir / "agent2_error.json").read_text(encoding="utf-8") if (run_dir / "agent2_error.json").exists() else code
    return run_dir, run_id

def agent3_test_case() -> ProductTestCaseCandidate:
    return ProductTestCaseCandidate.model_validate(
        {
            "tc_id": "TC-CAND-003",
            "title": "Block AUTO temperature below lower bound",
            "purpose": "CHANGE_VALIDATION",
            "test_type": "BOUNDARY",
            "requirement_ids": ["REQ-TEMP-001"],
            "source_condition_ids": ["COND-001"],
            "control_path": "CENTRAL",
            "target_role": "CENTRAL_COMMAND_ALLOWED_ROLE",
            "test_data": {
                "initial_mode": "AUTO",
                "requested_mode": None,
                "initial_temperature_c": 18.0,
                "requested_temperature_c": 17.0,
            },
            "preconditions": ["Select an allowed device at AUTO 18 degrees."],
            "steps": ["Request 17 degrees and apply the pending command."],
            "expected_results": [
                {"result_id": "ER-005", "statement": "UI remains at 18 degrees.", "observation_layer": "UI", "source_condition_ids": ["COND-001"]},
                {"result_id": "ER-006", "statement": "Internal setTemp remains at 18 degrees.", "observation_layer": "INTERNAL_STATE", "source_condition_ids": ["COND-001"]},
                {"result_id": "ER-007", "statement": "A blocking Toast is visible.", "observation_layer": "NOTIFICATION", "source_condition_ids": ["COND-001"]},
            ],
            "restore_required": False,
            "restore_steps": [],
            "automation_candidate": True,
            "automation_reason": "The central control-panel UI and internal state are observable.",
        }
    )

def generic_new_control_test_case() -> ProductTestCaseCandidate:
    """Feature-neutral fixture for a newly added control point."""
    return ProductTestCaseCandidate.model_validate(
        {
            "tc_id": "TC-CAND-090",
            "title": "Enable a newly added control and verify state",
            "purpose": "CHANGE_VALIDATION",
            "test_type": "STATE_CONSISTENCY",
            "requirement_ids": ["REQ-NEW-001", "REQ-STATE-002"],
            "source_condition_ids": ["COND-090"],
            "control_path": "CENTRAL",
            "target_role": "NEW_CONTROL_POINT",
            "test_data": {},
            "preconditions": ["새 제어 스위치는 꺼짐 상태다."],
            "steps": ["새 제어 스위치를 켠다."],
            "expected_results": [
                {
                    "result_id": "ER-090",
                    "statement": "새 제어 스위치는 켜짐 상태다.",
                    "observation_layer": "UI",
                    "source_condition_ids": ["COND-090"],
                },
                {
                    "result_id": "ER-091",
                    "statement": "내부 enabled 값은 true다.",
                    "observation_layer": "INTERNAL_STATE",
                    "source_condition_ids": ["COND-090"],
                },
            ],
            "restore_required": True,
            "restore_steps": ["새 제어 스위치를 끈다."],
            "automation_candidate": True,
            "automation_reason": "The new control is expected to expose UI and state evidence.",
        }
    )

def agent3_observation() -> UiObservation:
    selectors = [
        "#device-card-1 .card-body-split",
        "#det-mode-cool",
        "#det-mode-heat",
        "#det-mode-fan",
        "#det-mode-dry",
        "#det-mode-auto",
        "#det-temp-display",
        "#det-temp-down-btn",
        "#det-temp-up-btn",
        "#det-temp-adjust-card",
        ".btn-apply-cmd",
        "#global-toast",
    ]
    return UiObservation(
        target_file="virtual-controller.html",
        target_sha256="a" * 64,
        page_title="Virtual Controller",
        elements=[ObservedUiElement(selector=item, tag="button", text="", visible=True, enabled=True, action_hint="observed") for item in selectors],
        harness_keys=["devices", "pendingState", "selectedUnitId", "selectUnit", "applyPanelCommands"],
        device_state_fields=["id", "mode", "setTemp"],
        observed_at="2026-08-13T00:00:00+00:00",
    )


def generic_control_guard_fixture():
    case = generic_new_control_test_case()
    observation = agent3_observation()
    observation.elements.append(ObservedUiElement(selector="#new-feature-toggle", tag="input",
        text="새 제어", visible=True, enabled=True, action_hint="CHECK_OR_UNCHECK"))
    observation.harness_values["window.__vccs.feature.enabled"] = False
    plan = Agent3AutomationPlan(tc_id=case.tc_id, target_device_id=1, summary="범용 스위치 시험",
        actions=[
            AutomationAction(action_id="ACT-090", phase="TEST", action_type="CHECK", selector="#new-feature-toggle", source_text=case.steps[0]),
            AutomationAction(action_id="ACT-091", phase="RESTORE", action_type="UNCHECK", selector="#new-feature-toggle", source_text=case.restore_steps[0]),
        ], assertions=[
            AutomationAssertion(result_id="ER-090", observation_layer="UI", strategy="UI_CHECKED_EQUALS", selector="#new-feature-toggle", expected_value=True),
            AutomationAssertion(result_id="ER-091", observation_layer="INTERNAL_STATE", strategy="INTERNAL_VALUE_EQUALS", selector="window.__vccs.feature.enabled", expected_value=True),
        ])
    return case, plan, observation

def precondition_guard_fixture():
    case, plan, observation = generic_control_guard_fixture()
    plan.precondition_checks = [pipeline.PreconditionCheck(
        source_text=case.preconditions[0], read_kind="UI_CHECKED",
        selector="#new-feature-toggle", expected_value=False,
    )]
    return case, plan, observation


def mixed_restore_comparison_fixture(connector="확인하고,"):
    """Display labels differ from internal codes; UI restoration uses an observed baseline."""
    case, plan, observation = precondition_guard_fixture()
    case.preconditions = ["내부 fanSpeed의 초기값은 LOW이다."]
    case.steps = ["풍량 입력란에 MED를 입력한다."]
    operation = "풍량 입력란에 LOW를 입력해 복원한다."
    ui_clause = f"복원 후 풍량 표시가 실행 전 상태와 같은지 {connector}"
    internal_clause = "내부 fanSpeed가 초기값 LOW와 같은지 확인한다."
    line = ui_clause + " " + internal_clause
    case.restore_steps = [operation, line]
    for result, target, statement in zip(case.expected_results, ["풍량 표시", "내부 fanSpeed"],
                                      ["풍량 표시에 중풍이 표시된다.", "내부 fanSpeed는 MED이다."]):
        result.observation_target = target
        result.statement = statement
        result.verify_after_step = case.steps[0]
    plan.actions = [AutomationAction(action_id=f"ACT-{90+i:03}", phase=phase, action_type="FILL",
        selector="#new-feature-toggle", value=value, source_text=source)
        for i, (phase, value, source) in enumerate([("TEST", "MED", case.steps[0]), ("RESTORE", "LOW", operation)])]
    plan.assertions = [AutomationAssertion(result_id="ER-090", observation_layer="UI",
        strategy="UI_TEXT_CONTAINS", selector="#feature-label", expected_text="중풍", after_action_id="ACT-090"),
        AutomationAssertion(result_id="ER-091", observation_layer="INTERNAL_STATE", strategy="INTERNAL_VALUE_EQUALS",
            selector="window.__vccs.feature.fanSpeed", expected_value="MED", after_action_id="ACT-090")]
    plan.precondition_checks = [pipeline.PreconditionCheck(source_text=case.preconditions[0], read_kind="INTERNAL_VALUE",
        selector="window.__vccs.feature.fanSpeed", expected_value="LOW")]
    plan.restore_confirmations = [pipeline.RestoreConfirmation(source_text=line, result_ids=["ER-090", "ER-091"], comparisons=[
        pipeline.RestoreComparison(result_id="ER-090", source_excerpt=ui_clause, basis="OBSERVED_BASELINE"),
        pipeline.RestoreComparison(result_id="ER-091", source_excerpt=internal_clause, basis="PROVED_INITIAL")])]
    observation.harness_values = {"window.__vccs.feature.fanSpeed": "LOW"}
    observation.elements[-1].text = "풍량 입력란"
    observation.elements[-1].action_hint = "FILL"
    observation.elements.append(ObservedUiElement(selector="#feature-label", tag="span",
        text="풍량 표시 약풍", visible=True, enabled=True, action_hint="READ"))
    return case, plan, observation


def structured_restoration_fixture(wording="실행 전 관찰값과 같은지 확인한다."):
    case, plan, observation = precondition_guard_fixture()
    case.state_effect = pipeline.TcStateEffect.STATE_CHANGE
    confirmations = []
    for result, assertion, target in zip(case.expected_results, plan.assertions,
                                         ["새 제어 스위치", "내부 enabled 값"]):
        result.observation_target = target
        result.verify_after_step = case.steps[-1]
        assertion.after_action_id = plan.actions[0].action_id
        line = f"{target}: {wording}"
        confirmations.append(pipeline.RestoreConfirmation(source_text=line,
            result_ids=[result.result_id], comparisons=[pipeline.RestoreComparison(
                result_id=result.result_id, source_excerpt=line, basis="OBSERVED_BASELINE")]))
    case.restoration = pipeline.StructuredRestoration(operation_steps=list(case.restore_steps),
        confirmations=confirmations, verify_when="AFTER_RESTORE")
    case.restore_steps += [c.source_text for c in confirmations]
    plan.restore_confirmations = [c.model_copy(deep=True) for c in confirmations]
    return case, plan, observation

def fan_transition_restoration_fixture(initial, changed):
    """One TC/plan template for the product's fan transitions; no value-specific execution."""
    labels = {"LOW": "약풍", "MED": "중풍", "HIGH": "강풍"}
    case, plan, observation = structured_restoration_fixture()
    case.title = f"풍량 {initial} → {changed}: 화면·내부값 적용 및 복원"
    case.requirement_ids = ["REQ-FAN-001", "REQ-STATE-001"]
    case.preconditions = [
        "대상 장비는 오류와 잠금이 없는 단일 장비다.",
        f"대상 장비의 내부 fanSpeed는 {initial}이고 장비 카드에 {labels[initial]}이 표시된다.",
    ]
    case.steps = ["대상 장비 카드를 선택한다.", f"풍량 {changed}를 선택한다.", "선택한 풍량을 적용한다."]
    operations = [f"풍량 {initial}를 선택해 시험 전 값으로 복원한다.", "복원한 풍량을 적용한다."]
    targets = ["대상 장비 카드의 풍량 표시", "대상 장비의 내부 fanSpeed"]
    for result, target, statement in zip(case.expected_results, targets,
            [f"대상 장비 카드에 {labels[changed]}이 표시된다.", f"대상 장비의 내부 fanSpeed는 {changed}이다."]):
        result.statement, result.observation_target = statement, target
        result.verify_after_step = case.steps[-1]
    confirmations = [pipeline.RestoreConfirmation(
        source_text=f"{target}가 시험 전 관찰값과 같은지 확인한다.",
        result_ids=[result.result_id], comparisons=[pipeline.RestoreComparison(
            result_id=result.result_id, source_excerpt=f"{target}가 시험 전 관찰값과 같은지 확인한다.",
            basis="OBSERVED_BASELINE")]) for result, target in zip(case.expected_results, targets)]
    case.restoration = pipeline.StructuredRestoration(operation_steps=operations,
        confirmations=confirmations, verify_when="AFTER_RESTORE")
    case.restore_steps = operations + [c.source_text for c in confirmations]
    plan.actions = [AutomationAction(action_id=f"ACT-{i:03}", phase=phase, action_type=kind,
        selector=selector, value=value, source_text=source) for i, (phase, kind, selector, value, source) in enumerate([
            ("TEST", "SELECT_DEVICE", "#device-card-1 .card-body-split", 1, case.steps[0]),
            ("TEST", "CLICK", f"#det-fan-{changed.lower()}", None, case.steps[1]),
            ("TEST", "CLICK", ".btn-apply-cmd", None, case.steps[2]),
            ("RESTORE", "CLICK", f"#det-fan-{initial.lower()}", None, operations[0]),
            ("RESTORE", "CLICK", ".btn-apply-cmd", None, operations[1]),
        ], 1)]
    plan.assertions = [
        AutomationAssertion(result_id=case.expected_results[0].result_id, observation_layer="UI",
            strategy="UI_TEXT_CONTAINS", selector="#device-card-1", expected_text=labels[changed], after_action_id="ACT-003"),
        AutomationAssertion(result_id=case.expected_results[1].result_id, observation_layer="INTERNAL_STATE",
            strategy="INTERNAL_VALUE_EQUALS", selector="window.__vccs.devices[0].fanSpeed",
            expected_value=changed, after_action_id="ACT-003"),
    ]
    plan.precondition_checks = [pipeline.PreconditionCheck(source_text=case.preconditions[0],
        read_kind="BASELINE_CONTEXT", selector=key, expected_value=True) for key in ["target_device_visible", "error_free", "unlocked"]] + [
        pipeline.PreconditionCheck(source_text=case.preconditions[1], read_kind="UI_TEXT",
            selector="#device-card-1", expected_value=labels[initial]),
        pipeline.PreconditionCheck(source_text=case.preconditions[1], read_kind="INTERNAL_VALUE",
            selector="window.__vccs.devices[0].fanSpeed", expected_value=initial),
    ]
    plan.restore_confirmations = [c.model_copy(deep=True) for c in confirmations]
    observation.harness_values = {"window.__vccs.devices[0].id": 1, "window.__vccs.devices[0].fanSpeed": initial}
    observation.verified_execution_context = observation.verified_execution_context.model_copy(update={
        "target_device_visible": True, "device_state_available": True, "error_free": True, "unlocked": True})
    observation.device_state_fields = ["id", "fanSpeed"]
    observation.elements = [ObservedUiElement(selector=selector, tag="button", text=text,
        visible=True, enabled=True, action_hint="CLICK") for selector, text in [
            ("#device-card-1 .card-body-split", "대상 장비"), ("#device-card-1", f"풍량 {labels[initial]}"),
            (".btn-apply-cmd", "적용"), *[(f"#det-fan-{value.lower()}", label) for value, label in labels.items()],
        ]]
    return case, plan, observation


def controller_lifecycle_fixture(field, initial, requested, *, blocked=False, read_only=False, blocked_by_lock=True, prepare=None, prove_ui=False):
    """One data-driven contract for all five controls; setup always uses UI actions."""
    case, plan, observation = structured_restoration_fixture()
    labels = {'status': '전원', 'mode': '모드', 'fanSpeed': '풍량', 'setTemp': '온도', 'locked': '잠금'}
    case.title = f'{labels[field]} {initial} → {requested}: 준비·시험·원상 복원'
    case.requirement_ids = [{'status': 'REQ-POWER-001', 'mode': 'REQ-MODE-001', 'fanSpeed': 'REQ-FAN-001',
                             'setTemp': 'REQ-TEMP-001', 'locked': 'REQ-LOCK-001'}[field]]
    case.test_data = pipeline.TestData()
    if field == 'mode':
        case.test_data.initial_mode = initial
        if not read_only:
            case.test_data.requested_mode = requested
    if field == 'setTemp':
        case.test_data.initial_mode = 'COOL'
        case.test_data.initial_temperature_c = initial
        if not read_only:
            case.test_data.requested_temperature_c = requested
    case.state_effect = pipeline.TcStateEffect.READ_ONLY if read_only else (pipeline.TcStateEffect.BLOCKED_CHANGE if blocked else pipeline.TcStateEffect.STATE_CHANGE)
    case.restore_required = not read_only
    prepared = {field: initial}
    if field == 'setTemp':
        prepared = {'mode': 'COOL', 'setTemp': initial}
    if prepare:
        # Explicit preparation comes first (e.g. unlock before mode/temperature).
        # Override a default context without reordering the existing setup.
        prepared = {**prepare, **{key: prepare.get(key, value) for key, value in prepared.items()}, field: initial}
        if field == 'setTemp':
            case.test_data.initial_mode = prepared['mode']
    if blocked and blocked_by_lock and field != 'locked':
        prepared['locked'] = True
    case.preconditions = [f'대상 장비의 {k} 값은 {str(v).lower() if isinstance(v, bool) else v}이다.' for k, v in prepared.items()]
    case.steps = [f'대상 장비의 {field} 값 {str(requested).lower() if isinstance(requested, bool) else requested}를 선택한다.', '선택한 값을 적용한다.']
    if read_only:
        case.steps = ['대상 장비 카드를 선택한다.']
    expected = initial if blocked or read_only else requested
    targets = [f'대상 장비 카드의 {field} 표시', f'대상 장비의 내부 {field}']
    for result, target in zip(case.expected_results, targets):
        result.statement = f'{target} 값은 {str(expected).lower() if isinstance(expected, bool) else expected}이다.'
        result.observation_target = target
        result.verify_after_step = case.steps[-1]
    operation = '준비와 시험으로 바뀐 관제점 값을 준비 전 관찰한 원래 상태로 복원하고 적용한다.'
    confirmations = [pipeline.RestoreConfirmation(source_text=f'{target}를 준비 전 관찰값과 비교한다.',
        result_ids=[result.result_id], comparisons=[pipeline.RestoreComparison(result_id=result.result_id,
        source_excerpt=f'{target}를 준비 전 관찰값과 비교한다.', basis='OBSERVED_BASELINE')])
        for result, target in zip(case.expected_results, targets)]
    case.restoration = None if read_only else pipeline.StructuredRestoration(operation_steps=[operation], confirmations=confirmations, verify_when='AFTER_RESTORE')
    case.restore_steps = [] if read_only else [operation] + [c.source_text for c in confirmations]
    plan.actions = []
    def action(phase, kind, selector, value, source):
        plan.actions.append(AutomationAction(action_id=f'ACT-{len(plan.actions)+1:03}', phase=phase,
            action_type=kind, selector=selector, value=value, source_text=source))
    def set_value(phase, key, value, source):
        if key == 'setTemp':
            action(phase, 'SET_TEMPERATURE', '#det-temp-display', value, source)
        elif key == 'mode':
            action(phase, 'SET_MODE', pipeline._MODE_SELECTOR[value], value, source)
        else:
            action(phase, 'CLICK', pipeline._CONTROLLER_BUTTONS[key][value], None, source)
        action(phase, 'APPLY_COMMANDS', '.btn-apply-cmd', None, source)
    action('TEST' if read_only else 'PRECONDITION', 'SELECT_DEVICE', '#device-card-1 .card-body-split', 1,
           case.steps[0] if read_only else case.preconditions[0])
    if not read_only:
        for (key, value), source in zip(prepared.items(), case.preconditions):
            set_value('PRECONDITION', key, value, source)
        if field == 'setTemp':
            action('TEST', 'SET_TEMPERATURE', '#det-temp-display', requested, case.steps[0])
        elif field == 'mode':
            action('TEST', 'SET_MODE', pipeline._MODE_SELECTOR[requested], requested, case.steps[0])
        else:
            action('TEST', 'CLICK', pipeline._CONTROLLER_BUTTONS[field][requested], None, case.steps[0])
        action('TEST', 'APPLY_COMMANDS', '.btn-apply-cmd', None, case.steps[-1])
    anchor = plan.actions[-1].action_id
    if not read_only:
        action('RESTORE', 'RESTORE_OBSERVED_CONTROLLER', '.btn-apply-cmd', None, operation)
    plan.assertions = [AutomationAssertion(result_id=r.result_id, observation_layer=r.observation_layer,
        strategy='CONTROLLER_UI_FIELDS_EQUALS' if r.observation_layer == ObservationLayer.UI else 'INTERNAL_DEVICE_FIELDS_EQUALS',
        selector='#device-card-1' if r.observation_layer == ObservationLayer.UI else 'window.__vccs.devices',
        expected_fields=[pipeline.DeviceFieldExpectation(field_name=field, expected_value=expected)], after_action_id=anchor)
        for r in case.expected_results]
    plan.precondition_checks = [pipeline.PreconditionCheck(source_text=source, read_kind='INTERNAL_VALUE',
        selector=f'window.__vccs.devices[0].{key}', expected_value=value)
        for (key, value), source in zip(prepared.items(), case.preconditions)]
    if prove_ui:
        for (key, value), source in zip(prepared.items(), case.preconditions):
            for location in ('card', 'panel'):
                plan.precondition_checks.append(pipeline.PreconditionCheck(source_text=source,
                    read_kind='CONTROLLER_UI_FIELD', selector=f'{location}.{key}', expected_value=value))
        selection = '시험 대상 장비 카드를 선택한 상태인지 확인한다.'
        case.preconditions.append(selection)
        plan.precondition_checks.append(pipeline.PreconditionCheck(source_text=selection,
            read_kind='CONTROLLER_UI_FIELD', selector='card.selected', expected_value=True))
    plan.restore_confirmations = [] if read_only else confirmations
    return case, plan


def frozen_tc_and_bindings(case, plan):
    """Test fixture only: freeze a reviewed reference plan; production never infers this."""
    case = case.model_copy(deep=True)
    case.execution_spec = pipeline.TcExecutionSpec(
        operations=[pipeline.TcOperation(**a.model_dump(exclude={"selector"}), target=a.source_text) for a in plan.actions],
        verifications=[pipeline.TcVerification.model_validate(a.model_dump(exclude={"selector"})) for a in plan.assertions],
        precondition_verifications=[pipeline.TcPreconditionVerification(**c.model_dump(exclude={"selector"}),
                                    observation_target=c.selector.rsplit(".", 1)[-1])
                                   for c in plan.precondition_checks])
    bindings = pipeline.Agent3UiBindings(planning_status="READY",
        operations=[pipeline.OperationBinding(action_id=a.action_id, selector=a.selector) for a in plan.actions],
        verifications=[pipeline.VerificationBinding(result_id=a.result_id, selector=a.selector) for a in plan.assertions],
        preconditions=[pipeline.PreconditionBinding(verification_index=i, selector=c.selector)
                       for i, c in enumerate(plan.precondition_checks)],
        extension_reasons=[], technical_notes=[])
    return case, bindings



def repeated_restoration_fixture(field="setTemp", initial=27, requested=21):
    """Same reader used by separate ERs; no altered product expectations."""
    case, _ = mapped_tc_fixture(field, initial, requested)
    # Preparation-only checks (IMP-015) have no ER to repeat; keep them last.
    preparation = [c for c in case.restoration.confirmations if c.precondition_indexes]
    case.restoration.confirmations = [c for c in case.restoration.confirmations if not c.precondition_indexes]
    for index, (er, check, confirmation) in enumerate(zip(
            list(case.expected_results), list(case.execution_spec.verifications),
            list(case.restoration.confirmations)), 97):
        rid = f"ER-{index:03d}"
        case.expected_results.append(er.model_copy(deep=True, update={"result_id": rid}))
        case.execution_spec.verifications.append(check.model_copy(deep=True, update={"result_id": rid}))
        duplicate = confirmation.model_copy(deep=True)
        duplicate.result_ids = [rid]
        duplicate.comparisons[0].result_id = rid
        case.restoration.confirmations.append(duplicate)
    case.restoration.confirmations += preparation
    case.restore_steps = case.restoration.operation_steps + [c.source_text for c in case.restoration.confirmations]
    return case

def mapped_tc_fixture(field="setTemp", initial=27, requested=21, **kwargs):
    """Local reference builder only; production never infers keys from selectors."""
    from qa_pipeline_agent3 import controller_connection_catalog
    case, plan = controller_lifecycle_fixture(field, initial, requested, **kwargs)
    case, bindings = frozen_tc_and_bindings(case, plan)
    catalog = controller_connection_catalog()
    case.execution_spec.binding_contract = "controller-map-1.0"
    for op, action in zip(case.execution_spec.operations, plan.actions):
        op.target = next(key for key, (kind, selector) in catalog["actions"].items()
                         if kind == action.action_type.value and selector == action.selector)
    for check, assertion in zip(case.execution_spec.verifications, plan.assertions):
        location = "internal" if assertion.observation_layer == ObservationLayer.INTERNAL_STATE else "card"
        check.target = f"{location}.{field}"
    for check, proof in zip(case.execution_spec.precondition_verifications, plan.precondition_checks):
        check.observation_target = next(key for key, (kind, selector) in catalog["preconditions"].items()
            if kind == proof.read_kind.value and selector == proof.selector)
    # IMP-015: a field set in preparation without its own ER (mode in a temperature TC) gets a restore check.
    indexes = [i for i, check in enumerate(case.execution_spec.precondition_verifications)
               if check.read_kind.value in {"CONTROLLER_UI_FIELD", "INTERNAL_VALUE"}
               and check.observation_target.rpartition(".")[2] not in {"selected", field}]
    if indexes and case.restoration is not None:
        case.restoration.confirmations.append(pipeline.RestoreConfirmation(
            source_text="준비에서 바꾼 관제점 값을 준비 전 관찰값과 비교한다.", precondition_indexes=indexes))
        case.restore_steps = case.restoration.operation_steps + [c.source_text for c in case.restoration.confirmations]
        plan.restore_confirmations = case.restoration.confirmations
    return case, plan


class TemperatureSequencePage:
    """Controlled display after each click; test-only, never a product oracle."""
    def __init__(self, values):
        self.values = values
        self.clicks = []

    def temperature(self):
        return self.values[min(len(self.clicks), len(self.values) - 1)]

    def locator(self, selector):
        return SimpleNamespace(click=lambda: self.clicks.append(selector))


def permitted_then_blocked_fixture(field, initial, permitted, rejected):
    """A permitted transition followed by a lock-blocked command in the same TC."""
    case, plan = controller_lifecycle_fixture(field, initial, permitted)
    case.state_effect = pipeline.TcStateEffect.BLOCKED_CHANGE
    restore = plan.actions.pop()
    suffix = []
    if field != "locked":
        suffix += [("설정 변경 후 잠금을 선택한다.", "CLICK", "#det-lock-on-btn", None),
                   ("잠금 설정을 적용한다.", "APPLY_COMMANDS", ".btn-apply-cmd", None)]
    key = "fanSpeed" if field == "locked" else field
    selector = ("#det-temp-display" if key == "setTemp" else
                pipeline._MODE_SELECTOR[rejected] if key == "mode" else
                pipeline._CONTROLLER_BUTTONS[key][rejected])
    kind = "SET_TEMPERATURE" if key == "setTemp" else "SET_MODE" if key == "mode" else "CLICK"
    suffix += [(f"잠긴 상태에서 {key}의 {rejected} 변경을 시도한다.", kind, selector,
                rejected if kind != "CLICK" else None),
               ("잠긴 상태의 변경 명령을 적용한다.", "APPLY_COMMANDS", ".btn-apply-cmd", None)]
    first_results = list(case.expected_results)
    first_assertions = list(plan.assertions)
    for index, (source, action_type, selector, value) in enumerate(suffix):
        case.steps.append(source)
        plan.actions.append(AutomationAction(action_id=f"ACT-{100 + index:03}", phase="TEST",
            action_type=action_type, selector=selector, value=value, source_text=source))
    for result, assertion, confirmation in zip(first_results, first_assertions, case.restoration.confirmations):
        result_id = "ER-" + str(int(result.result_id.split("-")[1]) + 100).zfill(3)
        case.expected_results.append(result.model_copy(deep=True, update={
            "result_id": result_id, "verify_after_step": case.steps[-1]}))
        plan.assertions.append(assertion.model_copy(deep=True, update={
            "result_id": result_id, "after_action_id": plan.actions[-1].action_id}))
        confirmation.result_ids.append(result_id)
        confirmation.comparisons.append(confirmation.comparisons[0].model_copy(
            deep=True, update={"result_id": result_id}))
    plan.restore_confirmations = case.restoration.confirmations
    plan.actions.append(restore)
    if field == "mode":
        case.test_data.requested_mode = None
        case.test_data.requested_modes = [permitted, rejected]
    if field == "setTemp":
        case.test_data.requested_temperature_c = None
        case.test_data.requested_temperatures_c = [permitted, rejected]
    return case, plan


def agent3_plan() -> Agent3AutomationPlan:
    return Agent3AutomationPlan(
        tc_id="TC-CAND-003",
        target_device_id=1,
        summary="Prepare AUTO 18, request 17, then verify blocking evidence.",
        actions=[
            AutomationAction(action_id="ACT-001", phase="PRECONDITION", action_type="SELECT_DEVICE", selector="#device-card-1 .card-body-split", value=1, source_text="Select an allowed device at AUTO 18 degrees."),
            AutomationAction(action_id="ACT-002", phase="PRECONDITION", action_type="SET_MODE", selector="#det-mode-auto", value="AUTO", source_text="Select an allowed device at AUTO 18 degrees."),
            AutomationAction(action_id="ACT-003", phase="PRECONDITION", action_type="SET_TEMPERATURE", selector="#det-temp-display", value=18.0, source_text="Select an allowed device at AUTO 18 degrees."),
            AutomationAction(action_id="ACT-004", phase="PRECONDITION", action_type="APPLY_COMMANDS", selector=".btn-apply-cmd", source_text="Select an allowed device at AUTO 18 degrees."),
            AutomationAction(action_id="ACT-005", phase="TEST", action_type="SET_TEMPERATURE", selector="#det-temp-display", value=17.0, source_text="Request 17 degrees and apply the pending command."),
            AutomationAction(action_id="ACT-006", phase="TEST", action_type="APPLY_COMMANDS", selector=".btn-apply-cmd", source_text="Request 17 degrees and apply the pending command."),
        ],
        assertions=[
            AutomationAssertion(result_id="ER-005", observation_layer="UI", strategy="UI_TEMPERATURE", selector="#det-temp-display", expected_number=18.0),
            AutomationAssertion(result_id="ER-006", observation_layer="INTERNAL_STATE", strategy="INTERNAL_SET_TEMP", selector="window.__vccs.devices", expected_number=18.0),
            AutomationAssertion(result_id="ER-007", observation_layer="NOTIFICATION", strategy="TOAST_BLOCKING", selector="#global-toast"),
        ],
    )


def hvac_preparation_restoration_fixture():
    """Required prepared AUTO18 differs from the original observed HVAC state."""
    case, plan, observation = agent3_test_case(), agent3_plan(), agent3_observation()
    case.state_effect = pipeline.TcStateEffect.BLOCKED_CHANGE
    case.test_data.restore_observed_hvac_state = True
    case.restore_required = True
    case.preconditions = ["대상 장비의 mode는 AUTO이고 setTemp는 18이다."]
    case.expected_results = case.expected_results[:2]
    case.restore_steps = ["실행 직전 관찰한 모드와 설정 온도로 복원하고 적용한다."]
    plan.assertions = plan.assertions[:2]
    for action in plan.actions:
        if action.phase == AutomationPhase.PRECONDITION:
            action.source_text = case.preconditions[0]
    plan.actions.append(AutomationAction(action_id="ACT-007", phase="RESTORE",
        action_type="RESTORE_OBSERVED_HVAC", selector=".btn-apply-cmd", source_text=case.restore_steps[0]))
    plan.precondition_checks = [pipeline.PreconditionCheck(source_text=case.preconditions[0],
        read_kind="INTERNAL_VALUE", selector=f"window.__vccs.devices[0].{field}", expected_value=value)
        for field, value in [("mode", "AUTO"), ("setTemp", 18)]]
    for result, assertion, target in zip(case.expected_results, plan.assertions, ["온도 표시", "내부 setTemp"]):
        result.observation_target = target
        result.verify_after_step = case.steps[-1]
        assertion.after_action_id = "ACT-006"
        line = f"복원 후 {target}를 실행 전 상태와 비교해 일치하는지 확인한다."
        case.restore_steps.append(line)
        plan.restore_confirmations.append(pipeline.RestoreConfirmation(source_text=line,
            result_ids=[result.result_id], comparisons=[pipeline.RestoreComparison(
                result_id=result.result_id, source_excerpt=line, basis="OBSERVED_BASELINE")]))
    observation.harness_values = {"window.__vccs.devices[0].id": 1,
        "window.__vccs.devices[0].mode": "COOL", "window.__vccs.devices[0].setTemp": 24}
    return case, plan, observation

class Agent3FakeResponses:
    def __init__(self) -> None:
        self.kwargs = None

    def parse(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(id="resp_agent3", output_parsed=agent3_plan(), usage=SimpleNamespace(input_tokens=50, output_tokens=30, total_tokens=80))

def mixed_precondition_fixture(field, initial, requested, variant="mixed"):
    case, plan = controller_lifecycle_fixture(field, initial, requested)
    source = "대상 장비가 표시되어 있고 잠금 해제되어 있다."
    case.preconditions.append(source)
    plan.precondition_checks.append(pipeline.PreconditionCheck(source_text=source,
        read_kind="BASELINE_CONTEXT", selector="target_device_visible", expected_value=True))
    if variant != "missing":
        plan.precondition_checks.append(pipeline.PreconditionCheck(source_text=source,
            read_kind="BASELINE_CONTEXT" if variant == "baseline" else "INTERNAL_VALUE",
            selector="unlocked" if variant == "baseline" else
                "window.__vccs.devices[1].locked" if variant == "wrong_device" else
                "window.__vccs.devices[0].absent" if variant == "unknown_reader" else
                "window.__vccs.devices[0].locked",
            expected_value=True if variant == "baseline" else False))
    return case, plan


def controller_grouped_boundary_fixture(*, split=True, second_expected=21):
    case, plan = controller_lifecycle_fixture("setTemp", 24, 31)
    case.condition_execution = pipeline.ConditionExecution.SEQUENTIAL_TRANSITION
    case.grouping_reason = "상한 요청 뒤 정상 범위 요청을 순차 확인한다."
    case.test_data.requested_temperature_c = None
    case.test_data.requested_temperatures_c = [31, 21]
    first_apply = case.steps[-1]
    if not split:
        case.steps = ["온도를 31도로 요청하고 적용한다."]
        for action in plan.actions:
            if action.phase == AutomationPhase.TEST:
                action.source_text = case.steps[0]
        first_apply = case.steps[0]
    lower_steps = ["온도를 21도로 요청한다.", "정상 범위 요청을 적용한다."] if split else ["온도를 21도로 요청하고 적용한다."]
    case.steps += lower_steps
    for result, assertion in zip(case.expected_results, plan.assertions):
        result.statement = f"{result.observation_target} 값은 30이다."
        result.verify_after_step = first_apply
        assertion.expected_fields[0].expected_value = 30
    for i in range(2):
        result = case.expected_results[i].model_copy(deep=True)
        result.result_id = f"ER-{92+i:03}"
        result.statement = f"{result.observation_target} 값은 {second_expected}이다."
        result.verify_after_step = lower_steps[-1]
        case.expected_results.append(result)
        assertion = plan.assertions[i].model_copy(deep=True)
        assertion.result_id, assertion.after_action_id = result.result_id, "ACT-101"
        assertion.expected_fields[0].expected_value = second_expected
        plan.assertions.append(assertion)
        confirmation = case.restoration.confirmations[i]
        confirmation.result_ids.append(result.result_id)
        confirmation.comparisons.append(pipeline.RestoreComparison(result_id=result.result_id,
            source_excerpt=confirmation.source_text, basis="OBSERVED_BASELINE"))
    plan.restore_confirmations = [c.model_copy(deep=True) for c in case.restoration.confirmations]
    plan.actions[-1:-1] = [
        AutomationAction(action_id="ACT-100", phase="TEST", action_type="SET_TEMPERATURE",
            selector="#det-temp-display", value=21, source_text=lower_steps[0]),
        AutomationAction(action_id="ACT-101", phase="TEST", action_type="APPLY_COMMANDS",
            selector=".btn-apply-cmd", source_text=lower_steps[-1])]
    return case, plan


def split_boundary_fixture(*, split=True, request_value=31.0, expected_value=30.0):
    case, plan = grouped_agent3_case_and_plan()
    upper = case.steps[-1]
    plan.actions[-2].value = request_value
    plan.assertions[-1].expected_number = expected_value
    case.test_data.requested_temperatures_c[-1] = request_value
    if split:
        case.steps[-1:] = [f"Request {request_value} degrees.", "Apply the pending command."]
        plan.actions[-2].source_text, plan.actions[-1].source_text = case.steps[-2:]
        for result in case.expected_results:
            if result.verify_after_step == upper:
                result.verify_after_step = case.steps[-1]
    return case, plan


def grouped_agent3_case_and_plan() -> tuple[ProductTestCaseCandidate, Agent3AutomationPlan]:
    base_case = agent3_test_case()
    lower_step = base_case.steps[0]
    reset_step = "Reset AUTO temperature to 30 degrees for an independent upper-bound check."
    upper_step = "Request 31 degrees and apply the pending command."
    expected_results = [
        result.model_copy(update={"verify_after_step": lower_step})
        for result in base_case.expected_results
    ]
    expected_results.append(
        ExpectedResult(
            result_id="ER-008",
            statement="UI remains at 30 degrees.",
            observation_layer=ObservationLayer.UI,
            source_condition_ids=["COND-001"],
            verify_after_step=upper_step,
        )
    )
    test_case = base_case.model_copy(
        update={
            "test_data": base_case.test_data.model_copy(
                update={
                    "requested_temperature_c": None,
                    "requested_temperatures_c": [17.0, 30.0, 31.0],
                }
            ),
            "condition_execution": pipeline.ConditionExecution.INDEPENDENT_VARIANTS,
            "grouping_reason": "Both variants verify one AUTO temperature-range rule.",
            "intermediate_reset_steps": [reset_step],
            "steps": [lower_step, reset_step, upper_step],
            "expected_results": expected_results,
        }
    )
    base_plan = agent3_plan()
    anchored_assertions = [
        assertion.model_copy(update={"after_action_id": "ACT-006"})
        for assertion in base_plan.assertions
    ]
    anchored_assertions.append(
        AutomationAssertion(
            result_id="ER-008",
            observation_layer=ObservationLayer.UI,
            strategy=AssertionStrategy.UI_TEMPERATURE,
            selector="#det-temp-display",
            expected_number=30.0,
            after_action_id="ACT-010",
        )
    )
    plan = base_plan.model_copy(
        update={
            "actions": [
                *base_plan.actions,
                AutomationAction(
                    action_id="ACT-007",
                    phase=AutomationPhase.TEST,
                    action_type=AutomationActionType.SET_TEMPERATURE,
                    selector="#det-temp-display",
                    value=30.0,
                    source_text=reset_step,
                ),
                AutomationAction(
                    action_id="ACT-008",
                    phase=AutomationPhase.TEST,
                    action_type=AutomationActionType.APPLY_COMMANDS,
                    selector=".btn-apply-cmd",
                    source_text=reset_step,
                ),
                AutomationAction(
                    action_id="ACT-009",
                    phase=AutomationPhase.TEST,
                    action_type=AutomationActionType.SET_TEMPERATURE,
                    selector="#det-temp-display",
                    value=31.0,
                    source_text=upper_step,
                ),
                AutomationAction(
                    action_id="ACT-010",
                    phase=AutomationPhase.TEST,
                    action_type=AutomationActionType.APPLY_COMMANDS,
                    selector=".btn-apply-cmd",
                    source_text=upper_step,
                ),
            ],
            "assertions": anchored_assertions,
        }
    )
    return test_case, plan

def _checkpoint3(status: CheckStatus) -> pipeline.Checkpoint3Result:
    candidate_status = (
        pipeline.AutomationCandidateStatus.READY_FOR_EXECUTION
        if status == CheckStatus.PASS
        else pipeline.AutomationCandidateStatus.REVISION_REQUIRED
    )
    return pipeline.Checkpoint3Result(
        status=status,
        candidate_status=candidate_status,
        checks=[
            pipeline.CheckResult(
                rule_id="CP3-TEST",
                status=status,
                message="CLI exit-code test fixture.",
            )
        ],
    )

def _trial(outcome: TrialOutcome) -> pipeline.Agent3TrialResult:
    return pipeline.Agent3TrialResult(
        outcome=outcome,
        exit_code=0 if outcome == TrialOutcome.PASS else 1,
        duration_ms=1,
        stdout_file="trial-stdout.txt",
        stderr_file="trial-stderr.txt",
        screenshot_file="trial-final.png",
        trace_file="trial-trace.zip",
        evidence_sha256={
            "trial-stdout.txt": "a" * 64,
            "trial-stderr.txt": "b" * 64,
            "trial-final.png": "c" * 64,
            "trial-trace.zip": "d" * 64,
        },
        evidence_complete=True,
    )

def _pipeline_args(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(
        request=str(tmp_path / "request.json"),
        srs=str(REPO_ROOT / "docs" / "01_PRODUCT_SRS.md"),
        runs_root=str(tmp_path / "runs"),
        model="fake-model",
        tc_id="AUTO",
        target_html=str(tmp_path / "virtual-controller.html"),
        timeout=30,
    )

def _neutral_execution_result(
    test_id: str,
    source: pipeline.ExecutionSource,
    status: pipeline.NeutralExecutionStatus = pipeline.NeutralExecutionStatus.PASSED,
) -> pipeline.NeutralExecutionResult:
    if source == pipeline.ExecutionSource.NEW_AUTOMATION_CANDIDATE:
        source_outcome = {
            pipeline.NeutralExecutionStatus.PASSED: "PASS",
            pipeline.NeutralExecutionStatus.ASSERTION_FAILED: (
                "PRODUCT_MISMATCH_CANDIDATE"
            ),
            pipeline.NeutralExecutionStatus.EXECUTION_ERROR: "AUTOMATION_ERROR",
            pipeline.NeutralExecutionStatus.TIMEOUT: "TIMEOUT",
            pipeline.NeutralExecutionStatus.SKIPPED: "AUTOMATION_ERROR",
        }[status]
    else:
        source_outcome = {
            pipeline.NeutralExecutionStatus.PASSED: "PYTEST_PASSED",
            pipeline.NeutralExecutionStatus.ASSERTION_FAILED: "PYTEST_FAILED",
            pipeline.NeutralExecutionStatus.EXECUTION_ERROR: "PYTEST_ERROR",
            pipeline.NeutralExecutionStatus.TIMEOUT: "PYTEST_TIMEOUT",
            pipeline.NeutralExecutionStatus.SKIPPED: "PYTEST_SKIPPED",
        }[status]
    evidence_files = ["evidence/stdout.txt", "evidence/stderr.txt"]
    if source == pipeline.ExecutionSource.NEW_AUTOMATION_CANDIDATE:
        evidence_files.extend(["evidence/final.png", "evidence/trace.zip"])
    return pipeline.NeutralExecutionResult(
        test_id=test_id,
        source=source,
        requirement_ids=["REQ-ENV-001"] if test_id == "TC-ENV-000" else ["REQ-TEMP-001"],
        status=status,
        source_outcome=source_outcome,
        exit_code=(
            None
            if status == pipeline.NeutralExecutionStatus.TIMEOUT
            else 0
            if status in {
                pipeline.NeutralExecutionStatus.PASSED,
                pipeline.NeutralExecutionStatus.SKIPPED,
            }
            else 1
        ),
        duration_ms=1,
        test_file="test_controller.py",
        test_sha256="a" * 64,
        target_sha256="b" * 64,
        reused=source == pipeline.ExecutionSource.NEW_AUTOMATION_CANDIDATE,
        stdout_file="evidence/stdout.txt",
        stderr_file="evidence/stderr.txt",
        evidence_files=evidence_files,
        evidence_sha256={name: "c" * 64 for name in evidence_files},
        evidence_complete=True,
    )

def current_agent3_fields(artifact_dir, tc, plan, observation, ui_bindings=None):
    """Write current-contract Agent 3 records (value formats, scripted review) and return manifest fields."""
    artifact_dir.mkdir(parents=True, exist_ok=True)
    plan, record = pipeline_execution._prepare_agent3_plan(artifact_dir, 1, plan, observation, tc, ui_bindings)
    payload = pipeline_execution._agent3_grounding_input({}, plan, tc, observation)
    _write_json(artifact_dir / "agent3_grounding_review.json", fake_grounding_record(payload))
    contract = pipeline_execution._current_agent3_contract(tc)
    if contract["binding_contract"] is None:
        del contract["binding_contract"]
    return plan, {**contract, "plan_value_formats": [record],
                  "grounding_review_sha256": _sha256_file(artifact_dir / "agent3_grounding_review.json")}


def _build_candidate_execution_handoff(
    tmp_path: Path, monkeypatch
) -> tuple[Path, Path, str]:
    run_id = "RUN-20260816-010000-ABCDEF"
    run_dir = tmp_path / "runs" / run_id
    evidence_dir = run_dir / "evidence" / "TC-CAND-003"
    candidate_dir = run_dir / "candidates"
    evidence_dir.mkdir(parents=True)
    candidate_dir.mkdir()
    target = tmp_path / "virtual-controller.html"
    target.write_text("<!doctype html>", encoding="utf-8")
    tc = agent3_test_case()
    observation = agent3_observation()
    plan, contract_fields = current_agent3_fields(run_dir, tc, agent3_plan(), observation)
    code = compile_automation_candidate(run_id, tc, plan)
    checkpoint = evaluate_checkpoint3_plan(tc, plan, observation)
    checkpoint.checks.extend(evaluate_compiled_candidate(tc, code))
    agent2_manifest = {"agent2_design_sha256": "b" * 64}
    _write_json(run_dir / "agent2_manifest.json", {"run_id": run_id})
    _write_json(run_dir / "agent3_eligibility.json", {})
    _write_json(
        run_dir / "agent3_ui_observation.json",
        observation.model_dump(mode="json"),
    )
    _write_json(
        run_dir / "agent3_automation_plan.json", plan.model_dump(mode="json")
    )
    _write_json(
        run_dir / "checkpoint3.json",
        checkpoint.model_dump(mode="json"),
    )
    candidate = candidate_dir / "test_tc_cand_003.py"
    candidate.write_text(code, encoding="utf-8")
    (evidence_dir / "trial-stdout.txt").write_text("1 passed\n", encoding="utf-8")
    (evidence_dir / "trial-stderr.txt").write_text("", encoding="utf-8")
    (evidence_dir / "trial-final.png").write_bytes(b"png")
    (evidence_dir / "trial-trace.zip").write_bytes(b"zip")
    evidence_sha256 = {
        path.name: _sha256_file(path)
        for path in evidence_dir.iterdir()
        if path.is_file()
    }
    trial = _trial(TrialOutcome.PASS).model_copy(
        update={
            "exit_code": 0,
            "evidence_complete": True,
            "screenshot_file": "trial-final.png",
            "trace_file": "trial-trace.zip",
            "evidence_sha256": evidence_sha256,
        }
    )
    _write_json(run_dir / "agent3_trial.json", trial.model_dump(mode="json"))
    _write_json(
        run_dir / "agent3_manifest.json",
        {
            **contract_fields,
            "run_id": run_id,
            "stage": "AGENT_3_CP3_TRIAL",
            "status": "PASS",
            "tc_id": tc.tc_id,
            "source_agent2_manifest_sha256": _sha256_file(run_dir / "agent2_manifest.json"),
            "source_agent2_design_sha256": "b" * 64,
            "eligibility_sha256": _sha256_file(run_dir / "agent3_eligibility.json"),
            "ui_observation_sha256": _sha256_file(run_dir / "agent3_ui_observation.json"),
            "automation_plan_sha256": _sha256_file(run_dir / "agent3_automation_plan.json"),
            "checkpoint3_sha256": _sha256_file(run_dir / "checkpoint3.json"),
            "candidate_file": candidate.name,
            "candidate_sha256": _sha256_file(candidate),
            "trial_sha256": _sha256_file(run_dir / "agent3_trial.json"),
            "trial_evidence_sha256": evidence_sha256,
            "target_file": target.name,
            "target_sha256": _sha256_file(target),
            "project1_modified": False,
        },
    )
    monkeypatch.setattr(
        pipeline_execution,
        "_load_verified_agent2_run",
        lambda _run_dir, _run_id: (
            None,
            None,
            None,
            SimpleNamespace(test_cases=[tc]),
            None,
            agent2_manifest,
        ),
    )
    return run_dir, target, run_id

def _validation_execution_args(
    tmp_path: Path, run_id: str, target: Path, baseline: Path
) -> SimpleNamespace:
    return SimpleNamespace(
        run_id=run_id,
        runs_root=str(tmp_path / "runs"),
        target_html=str(target),
        baseline_tests=str(baseline),
        timeout=10,
    )

def _write_agent4_inputs(
    tmp_path: Path,
    *,
    include_candidate: bool = True,
    candidate_stdout: str | None = None,
    candidate_stderr: str | None = None,
    candidate_status: pipeline.NeutralExecutionStatus = pipeline.NeutralExecutionStatus.PASSED,
    precheck_status: pipeline.NeutralExecutionStatus = pipeline.NeutralExecutionStatus.PASSED,
    final_review_notes: list[str] | None = None,
    excluded_scope: list[str] | None = None,
    excluded_information_gaps: list[str] | None = None,
    automation_exclusions: list[pipeline.AutomationExclusion] | None = None,
    srs_revision_proposals: list[pipeline.SrsRevisionProposal] | None = None,
) -> tuple[Path, str]:
    run_id = "RUN-20260817-030000-ABCDEF"
    run_dir = tmp_path / "runs" / run_id
    run_dir.mkdir(parents=True)
    candidate = (
        _neutral_execution_result(
            "TC-CAND-003",
            pipeline.ExecutionSource.NEW_AUTOMATION_CANDIDATE,
            candidate_status,
        )
        if include_candidate
        else None
    )
    precheck = _neutral_execution_result(
        "TC-ENV-000", pipeline.ExecutionSource.ENVIRONMENT_PRECHECK, precheck_status
    )
    regressions = (
        [_neutral_execution_result("TC-TEMP-001", pipeline.ExecutionSource.EXISTING_REGRESSION)]
        if precheck_status == pipeline.NeutralExecutionStatus.PASSED
        else []
    )

    def materialize_evidence(
        result: pipeline.NeutralExecutionResult,
    ) -> pipeline.NeutralExecutionResult:
        if (
            result.source == pipeline.ExecutionSource.NEW_AUTOMATION_CANDIDATE
            and (candidate_stdout is not None or candidate_stderr is not None)
        ):
            # 별도 후보 로그가 환경·회귀 fixture의 공통 로그에 덮이지 않게 합니다.
            names = {name: f"evidence/{result.test_id}/{Path(name).name}" for name in result.evidence_files}
            result = result.model_copy(update={
                "stdout_file": names[result.stdout_file],
                "stderr_file": names[result.stderr_file],
                "evidence_files": list(names.values()),
            })
        hashes: dict[str, str] = {}
        for relative_name in result.evidence_files:
            evidence_file = run_dir / relative_name
            evidence_file.parent.mkdir(parents=True, exist_ok=True)
            content = f"evidence:{relative_name}\n"
            if result.source == pipeline.ExecutionSource.NEW_AUTOMATION_CANDIDATE:
                if relative_name == result.stdout_file and candidate_stdout is not None:
                    content = candidate_stdout
                elif relative_name == result.stderr_file and candidate_stderr is not None:
                    content = candidate_stderr
            evidence_file.write_text(content, encoding="utf-8")
            hashes[relative_name] = _sha256_file(evidence_file)
        return result.model_copy(update={"evidence_sha256": hashes})

    if candidate is not None:
        candidate = materialize_evidence(candidate)
    precheck = materialize_evidence(precheck)
    regressions = [materialize_evidence(result) for result in regressions]
    if candidate is not None:
        candidate_dir = run_dir / "candidates"
        candidate_dir.mkdir()
        candidate_file = candidate_dir / candidate.test_file
        candidate_file.write_text("def test_candidate():\n    pass\n", encoding="utf-8")
        candidate = candidate.model_copy(
            update={"test_sha256": _sha256_file(candidate_file)}
        )
    bundle = pipeline.ValidationExecutionBundle(
        run_id=run_id,
        status=(
            pipeline.ValidationStageStatus.COMPLETED
            if precheck_status == pipeline.NeutralExecutionStatus.PASSED
            else pipeline.ValidationStageStatus.BLOCKED
        ),
        candidate_result=candidate,
        environment_precheck=precheck,
        selected_regression_ids=["TC-TEMP-001"],
        regression_results=regressions,
        blocked_reason=(
            None
            if precheck_status == pipeline.NeutralExecutionStatus.PASSED
            else "ENVIRONMENT_PRECHECK_NOT_PASSED"
        ),
        excluded_scope=excluded_scope or [],
        excluded_information_gaps=excluded_information_gaps or [],
        final_review_notes=final_review_notes or [],
        srs_revision_proposals=srs_revision_proposals or [],
        automation_exclusions=automation_exclusions or [],
        created_at="2026-08-17T00:00:00+00:00",
    )
    execution_file = run_dir / "validation_execution.json"
    _write_json(execution_file, bundle.model_dump(mode="json"))
    if candidate is not None:
        _write_json(run_dir / "agent3_manifest.json", {"run_id": run_id})
        _write_json(run_dir / "agent3_trial.json", {"outcome": "PASS"})
    else:
        _write_json(
            run_dir / "agent3_run_summary.json",
            {
                "contract_version": "1.1",
                "run_id": run_id,
                "stage": "AGENT_3_RUN_SUMMARY",
                "status": "EXCLUDED" if automation_exclusions else "NOT_REQUIRED",
                "selected_tc_ids": [],
                "executed_tc_ids": [],
                "entries": [],
                "자동화_제외_TC": [
                    item.model_dump(mode="json")
                    for item in automation_exclusions or []
                ],
            },
        )
    _write_json(
        run_dir / "agent2_test_design.json",
        pipeline.Agent2TestDesign(
            request_id="CR-AGENT4-TEST",
            test_cases=[agent3_test_case()] if candidate is not None else [],
            existing_tc_comparison_completed=True,
            coverage_summary="Agent 4 사람 최종 검토 문서용 후보입니다.",
            srs_revision_proposals=srs_revision_proposals or [],
        ).model_dump(mode="json", by_alias=True),
    )
    validation_manifest = {
            "contract_version": "1.2",
            "run_id": run_id,
            "stage": "VALIDATION_EXECUTION",
            "status": bundle.status.value,
            "baseline_test_file": precheck.test_file,
            "baseline_test_sha256": precheck.test_sha256,
            "target_file": "virtual-controller.html",
            "target_sha256": precheck.target_sha256,
            "validation_execution_sha256": _sha256_file(execution_file),
            "project1_modified": False,
        }
    if candidate is not None:
        validation_manifest.update(
            {
                "source_agent3_manifest_sha256": _sha256_file(
                    run_dir / "agent3_manifest.json"
                ),
                "source_agent3_trial_sha256": _sha256_file(
                    run_dir / "agent3_trial.json"
                ),
                "candidate_reused": candidate.reused,
                "validation_candidate_sha256": candidate.test_sha256,
                "validation_candidate_trial_sha256": None,
            }
        )
    else:
        validation_manifest.update(
            {
                "source_agent3_run_summary_sha256": _sha256_file(
                    run_dir / "agent3_run_summary.json"
                ),
                "source_agent3_artifacts": [],
                "candidate_reused": None,
                "validation_candidate_sha256": None,
                "validation_candidate_trial_sha256": None,
            }
        )
    _write_json(run_dir / "validation_manifest.json", validation_manifest)
    return run_dir, run_id

@pytest.fixture
def saved_single_approval_run(tmp_path):
    """A real current-contract run (2026-10-20 fan request), extracted read-only from P2 evidence."""
    import zipfile
    archive = (REPO_ROOT.parent / "agent-evaluation-framework" / "evaluation-runs" / "live-20261020" / "runs"
               / "FLOW-20261020-121457-f4770f" / "trial-1" / "evidence.zip")
    if not archive.is_file():
        pytest.skip("Local real API evidence (P2 live-20261020) is not distributed")
    run_id = "RUN-20261020-121459-FBFCB1"
    root = tmp_path / "p1"
    with zipfile.ZipFile(archive) as bundle:
        for name in bundle.namelist():
            if name.endswith("/") or not name.startswith(("p1/runs/", "p1/approved_assets/", "p1/product_baseline/", "p1/docs/")):
                continue
            target = tmp_path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(bundle.read(name))
    return (root / "runs", root / "approved_assets", root / "product_baseline/virtual-controller.html",
            run_id, "TC-CAND-001", root / "docs/01_PRODUCT_SRS.md")


def build_approvable_ui_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Path, Path, Path, str, str, str]:
    # UI transaction unit fixture, not a full pipeline evidence fixture.
    # Source-chain rejection is tested separately without this stub.
    monkeypatch.setattr(pipeline_ui, "_verify_candidate_sources", lambda *_: None)
    runs_root = tmp_path / "runs"
    approved_root = tmp_path / "approved_assets"
    target_html = tmp_path / "virtual-controller.html"
    target_html.write_text("<!doctype html><title>V2 target</title>", encoding="utf-8")
    run_id = "RUN-20260829-140000-ABCDEF"
    tc_id = "TC-CAND-001"
    run_dir = runs_root / run_id
    candidate_dir = run_dir / "agent3_candidates" / tc_id
    candidate_file = candidate_dir / "candidates" / "test_tc_cand_001.py"
    candidate_file.parent.mkdir(parents=True)
    candidate_code = "def test_tc_cand_001():\n    assert True\n"
    candidate_file.write_text(candidate_code, encoding="utf-8")
    evidence_dir = candidate_dir / "evidence" / tc_id
    evidence_dir.mkdir(parents=True)
    evidence_files = []
    evidence_hashes = {}
    for name, content in (
        ("trial-stdout.txt", b"1 passed"),
        ("trial-stderr.txt", b""),
        ("trial-final.png", b"PNG"),
        ("trial-trace.zip", b"ZIP"),
    ):
        path = evidence_dir / name
        path.write_bytes(content)
        relative = path.relative_to(run_dir).as_posix()
        evidence_files.append(relative)
        evidence_hashes[relative] = _sha256_file(path)
    _write_json(
        run_dir / "agent2_test_design.json",
        {
            "test_cases": [
                {
                    "tc_id": tc_id,
                    "title": "검증된 풍량 변경",
                    "requirement_ids": ["REQ-FAN-001"],
                    "source_condition_ids": ["COND-001"],
                    "expected_results": [
                        {
                            "result_id": "ER-001",
                            "statement": "풍량 변경 결과가 화면에 표시된다.",
                        }
                    ],
                    "automation_candidate": True,
                }
            ]
        },
    )
    _write_json(
        run_dir / "agent3_run_summary.json",
        {
            "status": "PASS",
            "executed_tc_ids": [tc_id],
            "entries": [
                {"tc_id": tc_id, "status": "PASS", "checkpoint_status": "PASS"}
            ],
        },
    )
    candidate_sha256 = _sha256_file(candidate_file)
    _write_json(
        candidate_dir / "agent3_manifest.json",
        {
            "candidate_file": candidate_file.name,
            "candidate_sha256": candidate_sha256,
        },
    )
    _write_json(run_dir / "checkpoint4.json", {"status": "PASS"})
    _write_json(run_dir / "final_report.json", {"recommendation": "PASS"})
    _write_json(
        run_dir / "validation_execution.json",
        {
            "status": "COMPLETED",
            "candidate_results": [
                {
                    "test_id": tc_id,
                    "status": "PASSED",
                    "evidence_complete": True,
                    "test_file": candidate_file.relative_to(run_dir).as_posix(),
                    "test_sha256": candidate_sha256,
                    "target_sha256": _sha256_file(target_html),
                    "evidence_files": evidence_files,
                    "evidence_sha256": evidence_hashes,
                }
            ],
        },
    )
    return runs_root, approved_root, target_html, run_id, tc_id, candidate_code

def build_existing_srs_review_run(tmp_path, monkeypatch, *, target_content="<html>test</html>"):
    proposal = pipeline.SrsRevisionProposal(
        proposal_id="SRS-REV-001", requirement_id="REQ-TEMP-001",
        source_condition_ids=["COND-001"], current_acceptance_criteria="기존 기준",
        proposed_acceptance_criteria="변경 기준", reason="기존 TC로 검증한 조건의 문구 반영",
    )
    run_dir, run_id = _write_agent4_inputs(tmp_path, include_candidate=False, srs_revision_proposals=[proposal])
    target = tmp_path / "target.html"
    target.write_text(target_content, encoding="utf-8")
    srs = tmp_path / "srs.md"
    srs.write_text("| REQ-TEMP-001 | 온도 요구사항 | 기존 기준 |\n", encoding="utf-8")
    execution = pipeline.ValidationExecutionBundle.model_validate_json((run_dir / "validation_execution.json").read_text(encoding="utf-8"))
    execution = execution.model_copy(update={
        "environment_precheck": execution.environment_precheck.model_copy(update={"target_sha256": _sha256_file(target)}),
        "regression_results": [item.model_copy(update={"target_sha256": _sha256_file(target)}) for item in execution.regression_results],
    })
    _write_json(run_dir / "validation_execution.json", execution.model_dump(mode="json", by_alias=True))
    manifest = json.loads((run_dir / "validation_manifest.json").read_text(encoding="utf-8"))
    manifest.update(target_sha256=_sha256_file(target), validation_execution_sha256=_sha256_file(run_dir / "validation_execution.json"))
    _write_json(run_dir / "validation_manifest.json", manifest)
    design = pipeline.Agent2TestDesign.model_validate_json((run_dir / "agent2_test_design.json").read_text(encoding="utf-8"))
    design = design.model_copy(update={"related_existing_tests": [pipeline.ExistingTestSelection(
        tc_id="TC-TEMP-001", source_condition_ids=["COND-001"], selection_reason="기존 기준 검증",
    )]})
    _write_json(run_dir / "agent2_test_design.json", design.model_dump(mode="json", by_alias=True))
    # Stage 1/2 verification has dedicated integration tests; keep this fixture focused on approval.
    monkeypatch.setattr(pipeline, "_load_verified_agent2_run", lambda *_: (None, {}, None, design, None, {}))
    assert pipeline.run_agent4(SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))) == 0
    return run_dir, target, srs


def fake_grounding_record(payload, *, verdict="SUPPORTED", single_fact=True):
    """Scripted transport fixture, NOT a claim of actual semantic accuracy."""
    from qa_pipeline_grounding import _review_digest
    source = payload["source_documents"][0]
    return {"contract": "grounding-1.0", "stage": payload["stage"],
        "input_sha256": _review_digest(payload), "model": "scripted-review-not-live",
        "response_id": "fake-review", "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
        "review": {"items": [{"item_id": item["item_id"], "verdict": verdict,
            "single_fact": single_fact,
            "citations": [{"source_id": source["source_id"], "quote": source["text"]}],
            "reason": "Scripted fixture; semantic judgment supplied by the test, not inferred."}
            for item in payload["items"]]}}


def source_selected_review_record(payload, *, verdict="SUPPORTED"):
    """Scripted ID selection; never claims semantic correctness."""
    import qa_pipeline_grounding as grounding
    record = fake_grounding_record(payload, verdict=verdict)
    selection = grounding.GroundingSourceSelection(items=[
        grounding.ReviewSourceSelection(
            **{k: v for k, v in item.items() if k != "citations"},
            source_ids=[c["source_id"] for c in item["citations"]])
        for item in record["review"]["items"]])
    record["citation_binding_contract"] = "source-id-1.0"
    record["source_selection"] = selection.model_dump(mode="json")
    record["review"] = grounding.bind_review_sources(payload, selection).model_dump(mode="json")
    return record


@pytest.fixture(autouse=True)
def offline_grounding_transport(monkeypatch):
    """Existing CLI tests isolate generation/checkpoint behavior from reviewer API."""
    calls = []
    def review(payload):
        calls.append(payload)
        return fake_grounding_record(payload)
    monkeypatch.setattr(pipeline_execution, "OpenAIGroundingReviewer",
                        lambda **kwargs: SimpleNamespace(review=review))
    return calls


__all__ = [name for name in globals() if not name.startswith("__")]
