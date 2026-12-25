from __future__ import annotations

import ast
import hashlib
import json
import re
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator, model_serializer
from qa_pipeline_io import *

__version__ = "0.3.0"

# ---------------------------------------------------------------------------
# 데이터 계약
# ---------------------------------------------------------------------------
NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
RequirementId = Annotated[str, StringConstraints(pattern=r"^REQ-[A-Z]+-\d{3}$")]

# Shared drafting vocabulary, not a semantic equivalence classifier. Keep the
# same source-relative time reference in CP2 and CP3; never normalize values,
# observation targets, negation, or the signed source text.
RESTORE_BASELINE_PATTERN = (
    r"(?:시험|실행)\s*(?:시작\s*)?(?:직전|전)|초기\s*상태|원래\s*상태|원상태"
    r"|\b(?:pre[- ]?test|baseline|initial\s+state|before\s+(?:the\s+)?test)\b"
)


def _has_restore_baseline(text: str) -> bool:
    return bool(re.search(RESTORE_BASELINE_PATTERN, text, re.I))


TC_OBSERVATION_BINDING_RULES = {
    "target": "observation_target에 실제 확인할 대상을 명시한다. 설명과 철자가 같아야 하는 것은 아니며, "
              "대상이 실제로 같은지 확인한다. 단어 일치는 대상 동일성의 증거가 아니다.",
    "source": "source_condition_ids와 출처 원문을 유지한다. 대상 연결을 맞추려고 기대값을 고치지 않는다.",
    "timing": "verify_after_step은 실제 판정할 steps 항목을 그대로 연결한다.",
    "restore": "복원 확인은 같은 observation_target마다 시험 전 관찰값 또는 해당 대상에서 증명한 초기값을 연결한다. "
               "다른 대상의 값·비교 기준을 빌리지 않는다.",
    "limits": "이름 유사도는 대상 동일성의 근거가 아니다. 대상·값·시점 연결이 불명확하면 보완 대상으로 남긴다.",
}


class StrictModel(BaseModel):
    # 저장 산출물은 한글 표시명을 쓰되, 이전 Run의 영문 키도 계속 읽습니다.
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class ChangeType(str, Enum):
    MODIFIED = "MODIFIED"


class AnalysisDecision(str, Enum):
    PROCEED = "PROCEED"
    PARTIAL_PROCEED = "PARTIAL_PROCEED"
    WAITING_FOR_USER = "WAITING_FOR_USER"
    BLOCKED = "BLOCKED"


class CheckStatus(str, Enum):
    PASS = "PASS"
    REVIEW = "REVIEW"
    FAIL = "FAIL"
    ERROR = "ERROR"


def _aggregate_check_status(statuses) -> CheckStatus:
    """Shared CP1/CP2 severity order; preserve ERROR even if producers omit it.

    Empty checks retain the historical PASS result. This helper only aggregates
    status: stage-specific handoff/approval decisions remain at their boundaries.
    """
    observed = set(statuses)
    return next((status for status in (CheckStatus.ERROR, CheckStatus.FAIL, CheckStatus.REVIEW)
                 if status in observed), CheckStatus.PASS)


class HandoffStatus(str, Enum):
    CONTINUE = "CONTINUE"
    PAUSE = "PAUSE"
    BLOCKED = "BLOCKED"


class ConditionSource(str, Enum):
    CHANGE_REQUEST = "CHANGE_REQUEST"
    SRS = "SRS"


class ConditionChangeRole(str, Enum):
    CHANGED = "변경"
    UNCHANGED = "유지"
    SUPPORTING = "보조_근거"


class RequirementRelation(str, Enum):
    MODIFIED = "MODIFIED"
    UPDATE_REQUIRED = "UPDATE_REQUIRED"
    VERIFY = "VERIFY"
    NO_IMPACT = "NO_IMPACT"


class ChangeRequest(StrictModel):
    request_id: NonEmptyStr
    change_type: ChangeType = ChangeType.MODIFIED
    target_requirement_id: RequirementId
    before_value: NonEmptyStr
    after_value: NonEmptyStr
    description: NonEmptyStr
    reason: NonEmptyStr | None = None
    acceptance_notes: list[NonEmptyStr] = Field(default_factory=list)
    out_of_scope: list[NonEmptyStr] = Field(default_factory=list)

    @model_validator(mode="after")
    def before_and_after_must_differ(self) -> "ChangeRequest":
        if self.before_value.casefold() == self.after_value.casefold():
            raise ValueError("before_value와 after_value는 달라야 합니다.")
        return self


class SrsRequirement(StrictModel):
    requirement_id: RequirementId
    statement: NonEmptyStr
    acceptance_criteria: NonEmptyStr
    related_requirement_ids: list[RequirementId] = Field(default_factory=list)


class ConfirmedCondition(StrictModel):
    condition_id: Annotated[str, StringConstraints(pattern=r"^COND-\d{3}$")]
    statement: NonEmptyStr
    source_type: ConditionSource
    source_text: NonEmptyStr
    requirement_ids: list[RequirementId] = Field(min_length=1)
    change_role: ConditionChangeRole | None = Field(
        default=None, alias="변경_구분"
    )

    @model_validator(mode="after")
    def infer_legacy_change_role(self) -> "ConfirmedCondition":
        """Read historical Runs conservatively while new Runs provide an explicit role."""

        if self.change_role is not None:
            return self
        if self.source_type == ConditionSource.SRS:
            self.change_role = ConditionChangeRole.SUPPORTING
        else:
            # Missing metadata must not hide a real change.  Treat it as changed
            # so CP2 asks for coverage instead of silently routing it to regression.
            self.change_role = ConditionChangeRole.CHANGED
        return self


class ScopeBasis(str, Enum):
    DIRECT_REQUEST = "DIRECT_REQUEST"
    CHANGE_DEPENDENCY = "CHANGE_DEPENDENCY"
    REQUEST_TRACE_ONLY = "REQUEST_TRACE_ONLY"


class RequirementScopeEvidence(StrictModel):
    basis: ScopeBasis
    # The host derives these; an empty list used to raise inside analyze() with no CP1
    # record or rewrite (2026-10-25 review). CP1-011 now reports it instead.
    request_condition_ids: list[NonEmptyStr]
    srs_source_text: NonEmptyStr


class RequirementEffect(StrictModel):
    requirement_id: RequirementId
    relation: RequirementRelation
    reason: NonEmptyStr
    # Historical analyses have no scope proof. Only versioned new Runs require it.
    scope_evidence: RequirementScopeEvidence | None = None


class Agent1Analysis(StrictModel):
    request_id: NonEmptyStr
    change_type: ChangeType
    target_requirement_id: RequirementId
    change_summary: NonEmptyStr
    before_condition: NonEmptyStr
    after_condition: NonEmptyStr
    confirmed_conditions: list[ConfirmedCondition] = Field(min_length=1)
    requirement_effects: list[RequirementEffect] = Field(min_length=1)
    excluded_scope: list[NonEmptyStr] = Field(default_factory=list)
    information_gaps: list[NonEmptyStr] = Field(default_factory=list)
    excluded_information_gaps: list[NonEmptyStr] = Field(
        default_factory=list, alias="제외된_정보_부족"
    )
    user_questions: list[NonEmptyStr] = Field(default_factory=list)
    # Explicit source routing replaces guessing preparation/restoration from verbs.
    # Missing in historical analyses; never inferred when loading old evidence.
    procedure_notes: list[NonEmptyStr] = Field(default_factory=list)
    decision: AnalysisDecision


class RequirementScopeDraft(StrictModel):
    """Model writes source evidence; request-condition IDs are derived by the host."""
    basis: ScopeBasis
    srs_source_text: NonEmptyStr


class RequirementEffectDraft(RequirementEffect):
    scope_evidence: RequirementScopeDraft | None = None


class Agent1AnalysisDraft(Agent1Analysis):
    requirement_effects: list[RequirementEffectDraft] = Field(min_length=1)


def bind_agent1_requirement_links(draft: Agent1AnalysisDraft) -> Agent1Analysis:
    """Invert the sole condition→Requirement map without inferring new links."""
    data = draft.model_dump(mode="json")
    for effect in data["requirement_effects"]:
        proof = effect.get("scope_evidence")
        if proof is not None:
            proof["request_condition_ids"] = [
                condition.condition_id for condition in draft.confirmed_conditions
                if condition.source_type == ConditionSource.CHANGE_REQUEST
                and effect["requirement_id"] in condition.requirement_ids
            ]
    return Agent1Analysis.model_validate(data)


def agent1_link_draft(analysis: Agent1Analysis) -> Agent1AnalysisDraft:
    """Project a stored contract for comparison, without changing stored evidence."""
    data = analysis.model_dump(mode="json")
    for effect in data["requirement_effects"]:
        if effect.get("scope_evidence") is not None:
            effect["scope_evidence"].pop("request_condition_ids", None)
    return Agent1AnalysisDraft.model_validate(data)


class CheckResult(StrictModel):
    rule_id: NonEmptyStr
    status: CheckStatus
    message: NonEmptyStr


class Checkpoint1Result(StrictModel):
    checkpoint: str = "CP1"
    status: CheckStatus
    handoff_status: HandoffStatus
    checks: list[CheckResult] = Field(min_length=1)
    final_review_notes: list[NonEmptyStr] = Field(
        default_factory=list, alias="최종_확인_사항"
    )



class TcPurpose(str, Enum):
    CHANGE_VALIDATION = "CHANGE_VALIDATION"
    RELATED_REGRESSION = "RELATED_REGRESSION"


class TcType(str, Enum):
    NORMAL = "NORMAL"
    BOUNDARY = "BOUNDARY"
    EXCEPTION = "EXCEPTION"
    STATE_CONSISTENCY = "STATE_CONSISTENCY"


class CommonQaCriterion(str, Enum):
    NORMAL_FLOW = "NORMAL_FLOW"
    EXCEPTION_HANDLING = "EXCEPTION_HANDLING"
    BOUNDARY_VALUE = "BOUNDARY_VALUE"
    RECOVERY_AND_RESET = "RECOVERY_AND_RESET"
    ACCESS_CONTROL = "ACCESS_CONTROL"
    USER_FEEDBACK = "USER_FEEDBACK"


class DomainQaCriterion(str, Enum):
    TARGET_DEVICE_ACCURACY = "TARGET_DEVICE_ACCURACY"
    MULTI_DEVICE_CONTROL = "MULTI_DEVICE_CONTROL"
    NON_TARGET_STATE_PRESERVATION = "NON_TARGET_STATE_PRESERVATION"
    UI_INTERNAL_STATE_CONSISTENCY = "UI_INTERNAL_STATE_CONSISTENCY"
    PARTIAL_FAILURE_ISOLATION = "PARTIAL_FAILURE_ISOLATION"


class DoubleAssertPolicy(str, Enum):
    REQUIRED = "REQUIRED"
    UI_ONLY = "UI_ONLY"
    INTERNAL_ONLY = "INTERNAL_ONLY"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class ObservationLayer(str, Enum):
    UI = "UI"
    INTERNAL_STATE = "INTERNAL_STATE"
    NOTIFICATION = "NOTIFICATION"


class ControlPath(str, Enum):
    CENTRAL = "CENTRAL"
    LOCAL = "LOCAL"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class ConditionExecution(str, Enum):
    """How related conditions inside one product TC are executed."""

    SINGLE_FLOW = "SINGLE_FLOW"
    INDEPENDENT_VARIANTS = "INDEPENDENT_VARIANTS"
    SEQUENTIAL_TRANSITION = "SEQUENTIAL_TRANSITION"


class TestData(StrictModel):
    initial_mode: NonEmptyStr | None = Field(default=None, description="운전 모드의 준비 완료 상태. 복원 기본값이나 풍량·전원·잠금 값이 아님.")
    requested_mode: NonEmptyStr | None = Field(default=None, description="본 시험에서 확인할 단일 운전 모드. 준비·복원 값이나 다른 관제점 값을 넣지 않음.")
    requested_modes: list[NonEmptyStr] = Field(default_factory=list, description="본 시험이 여러 운전 모드를 각각 확인할 때만 사용. 시작 상태와 목표 상태라는 이유로 묶지 않음.")
    initial_temperature_c: float | None = None
    requested_temperature_c: float | None = None
    requested_temperatures_c: list[float] = Field(default_factory=list)
    restore_observed_hvac_state: bool = Field(default=False, description="모드·온도 관찰 복원의 과거 호환 옵션. 일반 복원 사용 여부가 아님. 풍량·전원·잠금만 변경하면 false이고 restoration으로 복원합니다.")


class ExpectedResult(StrictModel):
    result_id: Annotated[str, StringConstraints(pattern=r"^ER-\d{3}$")]
    statement: NonEmptyStr
    observation_layer: ObservationLayer
    source_condition_ids: list[
        Annotated[str, StringConstraints(pattern=r"^COND-\d{3}$")]
    ] = Field(min_length=1)
    verify_after_step: NonEmptyStr | None = None
    # Human-readable observation location, not an executable selector. Legacy ERs
    # omit it; new candidate detail checks require an explicit location.
    observation_target: NonEmptyStr | None = None


class TcStateEffect(str, Enum):
    READ_ONLY = "READ_ONLY"
    STATE_CHANGE = "STATE_CHANGE"
    BLOCKED_CHANGE = "BLOCKED_CHANGE"


class RestoreComparisonBasis(str, Enum):
    OBSERVED_BASELINE = "OBSERVED_BASELINE"
    PROVED_INITIAL = "PROVED_INITIAL"


class RestoreComparison(StrictModel):
    result_id: Annotated[str, StringConstraints(pattern=r"^ER-\d{3}$")]
    source_excerpt: NonEmptyStr
    basis: RestoreComparisonBasis


class RestoreConfirmation(StrictModel):
    """Reference existing ER readers or preparation checks; never introduce a new selector or value."""
    source_text: NonEmptyStr
    result_ids: list[Annotated[str, StringConstraints(pattern=r"^ER-\d{3}$")]] = Field(default_factory=list)
    comparisons: list[RestoreComparison] = Field(default_factory=list)
    # 2026-10-24 IMP-015: a controller field changed only in preparation (mode in a
    # temperature TC) has no product ER, so its restore check links the preparation check.
    precondition_indexes: list[Annotated[int, Field(ge=0)]] = Field(
        default_factory=list,
        description="execution_spec.precondition_verifications 번호(0부터). 시험 ER이 없는 준비 확인의 복원 확인에만 사용.")

    @model_serializer(mode="wrap")
    def omit_empty_precondition_indexes(self, handler):
        # Historical artifacts keep their digests.
        result = handler(self)
        if not self.precondition_indexes:
            result.pop("precondition_indexes", None)
        return result


class RestoreVerificationTiming(str, Enum):
    AFTER_RESTORE = "AFTER_RESTORE"


class StructuredRestoration(StrictModel):
    """Executable restoration intent, separate from human-readable prose.

    operation_steps and confirmation source_text partition restore_steps.
    Readers come only from existing ER IDs; baseline is captured before preparation.
    """
    operation_steps: list[NonEmptyStr]
    confirmations: list[RestoreConfirmation]
    verify_when: RestoreVerificationTiming


class ProductTestCaseCandidate(StrictModel):
    tc_id: Annotated[str, StringConstraints(pattern=r"^TC-CAND-\d{3}$")]
    title: NonEmptyStr
    purpose: TcPurpose
    test_type: TcType
    requirement_ids: list[RequirementId] = Field(min_length=1)
    source_condition_ids: list[
        Annotated[str, StringConstraints(pattern=r"^COND-\d{3}$")]
    ] = Field(min_length=1)
    control_path: ControlPath
    target_role: NonEmptyStr
    test_data: TestData
    condition_execution: ConditionExecution = ConditionExecution.SINGLE_FLOW
    grouping_reason: NonEmptyStr | None = None
    intermediate_reset_steps: list[NonEmptyStr] = Field(default_factory=list)
    preconditions: list[NonEmptyStr] = Field(min_length=1)
    steps: list[NonEmptyStr] = Field(min_length=1)
    expected_results: list[ExpectedResult] = Field(min_length=1)
    common_qa_criteria: list[CommonQaCriterion] = Field(default_factory=list)
    domain_qa_criteria: list[DomainQaCriterion] = Field(default_factory=list)
    feature_requirement_ids: list[RequirementId] = Field(default_factory=list)
    independent_execution: bool = False
    independence_reason: NonEmptyStr | None = None
    double_assert_policy: DoubleAssertPolicy = DoubleAssertPolicy.NOT_APPLICABLE
    double_assert_reason: NonEmptyStr | None = None
    restore_required: bool
    # None preserves historical approved artifacts. New runs require a policy.
    state_effect: TcStateEffect | None = None
    restore_steps: list[NonEmptyStr] = Field(default_factory=list)
    # None is legacy only. New handoffs require this even for READ_ONLY (empty lists).
    restoration: StructuredRestoration | None = None
    automation_candidate: bool
    automation_reason: NonEmptyStr
    execution_spec: TcExecutionSpec | None = None

    @model_serializer(mode="wrap")
    def preserve_legacy_execution_payload(self, handler):
        payload = handler(self)
        # Do not change historical TC/review digests by injecting a null field.
        if self.execution_spec is None:
            payload.pop("execution_spec", None)
        return payload

    @model_validator(mode="after")
    def restore_contract_must_be_consistent(self) -> "ProductTestCaseCandidate":
        if self.restore_required and not self.restore_steps:
            raise ValueError("restore_required가 true이면 restore_steps가 필요합니다.")
        if not self.restore_required and self.restore_steps:
            raise ValueError("restore_required가 false이면 restore_steps는 비워야 합니다.")
        return self


def _structured_restoration_errors(tc: ProductTestCaseCandidate) -> list[str]:
    """Shared CP2/CP3 contract check; no free-text vocabulary recognition."""
    contract = tc.restoration
    if contract is None:
        return ["구조화 복원 계약 누락"]
    if contract.verify_when != RestoreVerificationTiming.AFTER_RESTORE:
        return ["복원 확인 시점은 복원 조작 이후여야 합니다"]
    if tc.state_effect is None or tc.restore_required != (tc.state_effect != TcStateEffect.READ_ONLY):
        return ["상태 변경 유형과 복원 필요 여부 불일치"]
    if not tc.restore_required:
        return (["조회 TC에는 복원 조작·확인을 넣을 수 없습니다"]
                if contract.operation_steps or contract.confirmations or tc.restore_steps else [])
    errors = []
    sources = [item.source_text for item in contract.confirmations]
    if len(set(tc.restore_steps)) != len(tc.restore_steps):
        errors.append(
            "복원 절차에 동일 문장이 중복되어 있습니다. 같은 대상·준비 전 관찰값을 확인하는 경우에만 "
            "하나의 confirmation에 관련 result_ids와 comparisons를 모두 연결하세요. "
            "다른 대상·기준의 확인이나 별도 조작은 합치지 말고 구분해서 작성하세요. "
            "ER 또는 비교 항목을 삭제하지 마세요."
        )
    if (not contract.operation_steps or not sources
            or contract.operation_steps + sources != tc.restore_steps):
        errors.append("복원 절차는 조작 목록 다음 확인 목록으로 빠짐없이 한 번씩 연결해야 합니다")
    results = {r.result_id: r for r in tc.expected_results}
    required = {r.result_id for r in tc.expected_results if r.observation_layer != ObservationLayer.NOTIFICATION}
    linked = []
    for confirmation in contract.confirmations:
        ids = confirmation.result_ids
        comparisons = confirmation.comparisons
        if len(ids) != len(set(ids)) or [c.result_id for c in comparisons] != ids:
            errors.append("복원 확인 대상의 ID 누락·중복 또는 비교 연결 불일치")
        linked.extend(ids)
        for comparison in comparisons:
            result = results.get(comparison.result_id)
            if result is None or result.observation_layer == ObservationLayer.NOTIFICATION or not result.observation_target:
                errors.append("복원 확인은 관찰 위치가 있는 기존 상태 ER만 참조할 수 있습니다")
            if comparison.basis != RestoreComparisonBasis.OBSERVED_BASELINE:
                errors.append("새 복원 비교는 준비 전 실제 관찰 상태를 기준으로 해야 합니다")
            if comparison.source_excerpt != confirmation.source_text:
                errors.append("설명 원문은 자르거나 재해석하지 않고 전체 문장을 연결해야 합니다")
    if not required or set(linked) != required or len(linked) != len(set(linked)):
        errors.append("상태 ER마다 복원 비교를 정확히 하나씩 연결해야 합니다")
    errors.extend(_preparation_restore_errors(tc))
    return errors


_RESTORABLE_CONTROLLER_FIELDS = {"status", "mode", "fanSpeed", "setTemp", "locked"}


def _preparation_restore_errors(tc: ProductTestCaseCandidate) -> list[str]:
    """IMP-015: every controller field confirmed in preparation without a product ER needs its own restore check."""
    confirmations = tc.restoration.confirmations
    if any(not c.result_ids and not c.precondition_indexes for c in confirmations):
        return ["복원 확인은 ER 또는 준비 확인을 하나 이상 참조해야 합니다"]
    spec = tc.execution_spec
    # Only the controller map names each check's field; older specs cannot tell which field has an ER.
    mapped = spec is not None and spec.binding_contract == "controller-map-1.0"
    checks = spec.precondition_verifications if mapped else []
    er_fields = {v.target.rpartition(".")[2] for v in spec.verifications if v.target} if mapped else set()
    required = {i for i, check in enumerate(checks)
                if check.read_kind in (PreconditionReadKind.CONTROLLER_UI_FIELD, PreconditionReadKind.INTERNAL_VALUE)
                and check.observation_target.rpartition(".")[2] in _RESTORABLE_CONTROLLER_FIELDS
                and check.observation_target.rpartition(".")[2] not in er_fields}
    if spec is not None and spec.binding_contract == "product-map-1.0":
        # P2 IMP-021: names here carry the device or group, so the whole name decides what no ER reads.
        er_targets = {v.target for v in spec.verifications}
        checks = spec.precondition_verifications
        required = {i for i, check in enumerate(checks) if check.observation_target not in er_targets}
    linked = [i for c in confirmations for i in c.precondition_indexes]
    errors = []
    if set(linked) - required:
        errors.append("복원 확인의 준비 확인 번호는 시험 ER이 없는 관제점의 준비 확인만 가리킬 수 있습니다")
    missing = sorted(required - set(linked))
    if missing or len(linked) != len(set(linked)):
        targets = ", ".join(checks[i].observation_target for i in missing)
        errors.append("준비에서 확인한 관제점(시험 ER 없음)마다 precondition_indexes로 복원 확인을 정확히 한 번 연결해야 합니다"
                      + (f" (누락: {targets})" if targets else ""))
    return errors


class ExistingTestSelection(StrictModel):
    """Existing human-authored TC selected for impacted regression, not regeneration."""

    tc_id: Annotated[str, StringConstraints(pattern=r"^TC-[A-Z0-9]+-\d{3}$")]
    source_condition_ids: list[
        Annotated[str, StringConstraints(pattern=r"^COND-\d{3}$")]
    ] = Field(min_length=1)
    selection_reason: NonEmptyStr


class ExistingTcRevision(StrictModel):
    """New candidate written as the revised version of a nearly identical existing TC.

    2026-10-17 사람 대조 H-3: 대상·조작이 거의 같고 일부 단계·확인만 빠진 기존 TC는
    새로 만들지 않고 고쳐 쓴다. 기존 TC는 사람이 공식 대체(supersession)를 승인하기 전까지
    그대로 남는다.
    """

    tc_id: Annotated[str, StringConstraints(pattern=r"^TC-[A-Z0-9]+-\d{3}$")]
    revised_by: Annotated[str, StringConstraints(pattern=r"^TC-CAND-\d{3}$")]
    reason: NonEmptyStr


class SrsRevisionProposal(StrictModel):
    """Agent 2 proposal that a person must approve before the baseline SRS changes."""

    proposal_id: Annotated[str, StringConstraints(pattern=r"^SRS-REV-\d{3}$")]
    requirement_id: RequirementId
    source_condition_ids: list[
        Annotated[str, StringConstraints(pattern=r"^COND-\d{3}$")]
    ] = Field(min_length=1)
    current_acceptance_criteria: NonEmptyStr
    proposed_acceptance_criteria: NonEmptyStr
    reason: NonEmptyStr


def _tc_requested_modes(test_case: ProductTestCaseCandidate) -> list[str]:
    values = [
        value
        for value in (
            test_case.test_data.requested_mode,
            *test_case.test_data.requested_modes,
        )
        if value is not None
    ]
    return list(dict.fromkeys(values))


def _tc_temperature_values(test_case: ProductTestCaseCandidate) -> list[float]:
    values = [
        float(value)
        for value in (
            test_case.test_data.initial_temperature_c,
            test_case.test_data.requested_temperature_c,
            *test_case.test_data.requested_temperatures_c,
        )
        if value is not None
    ]
    return list(dict.fromkeys(values))


def _is_grouped_test_case(test_case: ProductTestCaseCandidate) -> bool:
    return test_case.condition_execution != ConditionExecution.SINGLE_FLOW


class Agent2TestDesign(StrictModel):
    request_id: NonEmptyStr
    test_cases: list[ProductTestCaseCandidate] = Field(default_factory=list)
    existing_tc_comparison_completed: bool = False
    related_existing_tests: list[ExistingTestSelection] = Field(
        default_factory=list, alias="관련_기존_TC"
    )
    coverage_summary: NonEmptyStr
    coverage_notes: list[NonEmptyStr] = Field(default_factory=list)
    excluded_scope: list[NonEmptyStr] = Field(default_factory=list, alias="제외_범위")
    excluded_information_gaps: list[NonEmptyStr] = Field(
        default_factory=list, alias="제외된_정보_부족"
    )
    final_review_notes: list[NonEmptyStr] = Field(
        default_factory=list, alias="최종_확인_사항"
    )
    human_review_notes: list[NonEmptyStr] = Field(
        default_factory=list, alias="중단_확인_사항"
    )
    srs_revision_proposals: list[SrsRevisionProposal] = Field(
        default_factory=list, alias="SRS_개정_제안"
    )
    existing_tc_revisions: list[ExistingTcRevision] = Field(
        default_factory=list, alias="기존_TC_수정"
    )

    @model_serializer(mode="wrap")
    def omit_empty_revisions(self, handler):
        payload = handler(self)
        # Do not change historical design digests by injecting an empty list.
        if not self.existing_tc_revisions:
            payload.pop("기존_TC_수정", None)
            payload.pop("existing_tc_revisions", None)
        return payload


class Checkpoint2Result(StrictModel):
    checkpoint: str = "CP2"
    status: CheckStatus
    checks: list[CheckResult] = Field(min_length=1)

class AutomationPhase(str, Enum):
    PRECONDITION = "PRECONDITION"
    TEST = "TEST"
    RESTORE = "RESTORE"


class AutomationActionType(str, Enum):
    SELECT_DEVICE = "SELECT_DEVICE"
    SET_MODE = "SET_MODE"
    SET_TEMPERATURE = "SET_TEMPERATURE"
    APPLY_COMMANDS = "APPLY_COMMANDS"
    CLICK = "CLICK"
    FILL = "FILL"
    SELECT_OPTION = "SELECT_OPTION"
    CHECK = "CHECK"
    UNCHECK = "UNCHECK"
    RESTORE_OBSERVED_HVAC = "RESTORE_OBSERVED_HVAC"
    RESTORE_OBSERVED_CONTROLLER = "RESTORE_OBSERVED_CONTROLLER"
    RESTORE_SAVED_STATE = "RESTORE_SAVED_STATE"


class AssertionStrategy(str, Enum):
    UI_TEMPERATURE = "UI_TEMPERATURE"
    INTERNAL_SET_TEMP = "INTERNAL_SET_TEMP"
    INTERNAL_DEVICE_FIELDS_EQUALS = "INTERNAL_DEVICE_FIELDS_EQUALS"
    CONTROLLER_UI_FIELDS_EQUALS = "CONTROLLER_UI_FIELDS_EQUALS"
    TOAST_VISIBLE = "TOAST_VISIBLE"
    TOAST_BLOCKING = "TOAST_BLOCKING"
    CONTROLS_DISABLED = "CONTROLS_DISABLED"
    DISABLED_TEMPERATURE_TEXT = "DISABLED_TEMPERATURE_TEXT"
    UI_TEXT_CONTAINS = "UI_TEXT_CONTAINS"
    UI_VALUE_EQUALS = "UI_VALUE_EQUALS"
    UI_CHECKED_EQUALS = "UI_CHECKED_EQUALS"
    UI_ENABLED_EQUALS = "UI_ENABLED_EQUALS"
    INTERNAL_VALUE_EQUALS = "INTERNAL_VALUE_EQUALS"


FIXED_ASSERTION_TEXT = {AssertionStrategy.DISABLED_TEMPERATURE_TEXT: "---"}


def assertion_text_matches_contract(strategy: AssertionStrategy, value: str | None) -> bool:
    """Allow an omitted or identical fixed value; never ignore a conflicting value."""
    if strategy == AssertionStrategy.UI_TEXT_CONTAINS:
        return value is not None
    return value is None or (strategy in FIXED_ASSERTION_TEXT and value == FIXED_ASSERTION_TEXT[strategy])


class AutomationCandidateStatus(str, Enum):
    READY_FOR_EXECUTION = "READY_FOR_EXECUTION"
    PRODUCT_MISMATCH_DETECTED = "PRODUCT_MISMATCH_DETECTED"
    REVISION_REQUIRED = "REVISION_REQUIRED"
    TRIAL_FAILED = "TRIAL_FAILED"
    NOT_AUTOMATABLE = "NOT_AUTOMATABLE"
    AUTOMATION_SUPPORT_EXTENSION_REQUIRED = "AUTOMATION_SUPPORT_EXTENSION_REQUIRED"
    BLOCKED = "BLOCKED"


class Agent3EligibilityStatus(str, Enum):
    ELIGIBLE = "ELIGIBLE"
    DISCOVERY_REQUIRED = "DISCOVERY_REQUIRED"
    NOT_AUTOMATABLE = "NOT_AUTOMATABLE"


class Agent3EligibilityResult(StrictModel):
    tc_id: Annotated[str, StringConstraints(pattern=r"^TC-CAND-\d{3}$")]
    status: Agent3EligibilityStatus
    candidate_status: AutomationCandidateStatus | None = None
    required_capabilities: list[NonEmptyStr]
    missing_capabilities: list[NonEmptyStr]
    required_selectors: list[NonEmptyStr]
    required_harness_keys: list[NonEmptyStr]
    model_call_allowed: bool
    generic_discovery_required: bool = False
    extension_reasons: list[NonEmptyStr] = Field(default_factory=list)


class TrialOutcome(str, Enum):
    PASS = "PASS"
    PRODUCT_MISMATCH_CANDIDATE = "PRODUCT_MISMATCH_CANDIDATE"
    AUTOMATION_ERROR = "AUTOMATION_ERROR"
    ENVIRONMENT_ERROR = "ENVIRONMENT_ERROR"
    TIMEOUT = "TIMEOUT"


class ObservedUiElement(StrictModel):
    selector: NonEmptyStr
    tag: NonEmptyStr
    text: str = ""
    visible: bool
    enabled: bool
    action_hint: NonEmptyStr
    role: str | None = None
    input_type: str | None = None
    accessible_name: str | None = None
    value: str | None = None
    checked: bool | None = None
    match_count: int = Field(default=1, ge=0)


class UiObservation(StrictModel):
    target_file: NonEmptyStr
    target_sha256: NonEmptyStr
    page_title: NonEmptyStr
    elements: list[ObservedUiElement] = Field(min_length=1)
    harness_keys: list[NonEmptyStr] = Field(default_factory=list)
    harness_values: dict[NonEmptyStr, str | float | int | bool | None] = Field(
        default_factory=dict
    )
    device_state_fields: list[NonEmptyStr] = Field(default_factory=list)
    verified_execution_context: "VerifiedExecutionContext" = Field(
        default_factory=lambda: VerifiedExecutionContext()
    )
    generic_discovery: bool = False
    observed_at: NonEmptyStr
    observer: str = "python-playwright"


class VerifiedExecutionContext(StrictModel):
    clean_page_loaded: bool = False
    target_device_id: int = 1
    target_device_visible: bool = False
    device_state_available: bool = False
    error_free: bool | None = None
    online: bool | None = None
    unlocked: bool | None = None
    evidence: list[NonEmptyStr] = Field(default_factory=list)


class TcOperation(StrictModel):
    action_id: Annotated[str, StringConstraints(pattern=r"^ACT-\d{3}$")]
    phase: AutomationPhase
    action_type: AutomationActionType
    value: str | float | int | bool | None = None
    source_text: NonEmptyStr
    target: NonEmptyStr = Field(description="이 조작의 논리적 대상/선택값. DOM selector가 아님. 한 문장의 여러 조작도 각각 구분.")


class AutomationAction(StrictModel):
    # Keep historical field order: review source documents contain JSON strings.
    action_id: Annotated[str, StringConstraints(pattern=r"^ACT-\d{3}$")]
    phase: AutomationPhase
    action_type: AutomationActionType
    selector: NonEmptyStr
    value: str | float | int | bool | None = None
    source_text: NonEmptyStr


class DeviceFieldExpectation(StrictModel):
    field_name: NonEmptyStr
    expected_value: str | float | int | bool


class TcVerification(StrictModel):
    result_id: Annotated[str, StringConstraints(pattern=r"^ER-\d{3}$")]
    observation_layer: ObservationLayer
    strategy: AssertionStrategy
    expected_number: float | None = None
    expected_text: str | None = None
    expected_value: str | float | int | bool | None = None
    expected_fields: list[DeviceFieldExpectation] = Field(
        default_factory=list
    )
    after_action_id: Annotated[str, StringConstraints(pattern=r"^ACT-\d{3}$")] | None = None
    target: NonEmptyStr | None = Field(default=None, description="연결표의 논리적 관찰 항목. 화면/내부 위치를 구분하며 정답 값은 포함하지 않음.")

    @model_serializer(mode="wrap")
    def serialize_target(self, handler):
        result = handler(self)
        if self.target is None:
            result.pop("target", None)
        return result


class AutomationAssertion(StrictModel):
    result_id: Annotated[str, StringConstraints(pattern=r"^ER-\d{3}$")]
    observation_layer: ObservationLayer
    strategy: AssertionStrategy
    selector: NonEmptyStr
    expected_number: float | None = None
    expected_text: str | None = None
    expected_value: str | float | int | bool | None = None
    expected_fields: list[DeviceFieldExpectation] = Field(default_factory=list)
    after_action_id: Annotated[str, StringConstraints(pattern=r"^ACT-\d{3}$")] | None = None


class Agent3PlanningStatus(str, Enum):
    READY = "READY"
    AUTOMATION_SUPPORT_EXTENSION_REQUIRED = "AUTOMATION_SUPPORT_EXTENSION_REQUIRED"


class PreconditionReadKind(str, Enum):
    CONTROLLER_UI_FIELD = "CONTROLLER_UI_FIELD"
    UI_TEXT = "UI_TEXT"
    UI_VALUE = "UI_VALUE"
    UI_CHECKED = "UI_CHECKED"
    UI_ENABLED = "UI_ENABLED"
    INTERNAL_VALUE = "INTERNAL_VALUE"
    BASELINE_CONTEXT = "BASELINE_CONTEXT"


CONTROLLER_BASELINE_CAPTURE_SEQUENCE = (
    "SELECT_TARGET_AND_WAIT_FOR_SELECTED_ID", "CAPTURE_ORIGINAL_READERS",
    "PREPARE_AND_TEST", "RESTORE_AND_COMPARE_SAME_READERS",
)
CONTROLLER_BASELINE_CAPTURE_MEANING = (
    "BEFORE_SETUP means after the leading target-selection actions and their selectedUnitId waits, "
    "before the first non-selection action. The initial UI Inventory panel may show another device; "
    "it is not the captured baseline. This describes compiler order only, not a successful trial "
    "or permission to use another target/reader."
)
QA_CONTROLLER_BASELINE_GUIDANCE = """실행기의 원래값 기록 순서 (제품 기대결과가 아님):
지원되는 중앙제어 복원 경로는 대상 장비를 선택하고 selectedUnitId가 그 대상인지 확인한 뒤, 준비 조작을 시작하기 전에 해당 장비의 원래값을 기록합니다.
BEFORE_SETUP은 '대상 선택 완료 후 → 원래값 기록 → 첫 준비/시험 조작'입니다. 장비 선택 전 기록을 의미하지 않습니다.
초기 UI Inventory에서 보인 패널은 다른 장비일 수 있으며 복원 기준값으로 사용하지 않습니다. 복원은 같은 대상·같은 관찰 위치의 실제 기록값과 비교합니다.
이는 지원되는 전원·모드·풍량·온도·잠금 복원 기능의 순서 설명입니다. TC별 compiler_recovery_facts가 없는 경로나 다른 관찰 대상의 지원·성공을 보장하지 않습니다.
요청에 별도의 기록 순서가 명시되어 충돌한다면 요청이나 TC를 몰래 바꾸지 말고 충돌을 설명합니다. 임의 초기값·제품 기대결과·새 필수 검사를 추가하지 않습니다.
""" + CONTROLLER_BASELINE_CAPTURE_MEANING


QA_EXECUTION_CONTRACT = """Host execution contract (not a new product requirement):
restore_required and structured restoration define ordinary restoration. restore_observed_hvac_state is only the legacy mode/temperature compatibility option, NOT a master restoration switch. False is correct for fan/power/lock-only tests with valid restoration.
For state_effect TCs, the compiler saves original observations BEFORE setup, checks preconditions AFTER setup, then runs TEST. RESTORE_OBSERVED_CONTROLLER restores all changed controller fields through the UI. restore_confirmations link ER readers to their saved original values; selectors/reader implementations need not be repeated in each confirmation. Actual success still requires runtime evidence.
SELECT_DEVICE clicks the target card and waits for window.__vccs.selectedUnitId == plan.target_device_id. INTERNAL_DEVICE_FIELDS_EQUALS resolves devices by that same id, not by an unspecified array index.
CONTROLLER_UI_FIELDS_EQUALS reads the card DOM at #device-card-1, or panel DOM at .detail-panel. These are different locations and must match the TC observation target; neither substitutes for the other or for internal state. Values are decoded as status OPERATION/STOP, mode COOL/HEAT/FAN/DRY/AUTO, fanSpeed LOW/MED/HIGH/AUTO, locked boolean, setTemp number (unavailable display gives null). Use codes, not translated labels, for these decoded field readers.
Precondition CONTROLLER_UI_FIELD uses a virtual reader selector card.status/card.mode/card.fanSpeed/card.setTemp/card.locked or panel.status/panel.mode/panel.fanSpeed/panel.setTemp/panel.locked. It reads one of the same DOM fields. card.selected reads the target card's selected class (boolean), not internal state. These selectors are reader names, not arbitrary CSS or executable code; the corresponding #device-card-1 or .detail-panel must be observed uniquely. Read original capture instructions with the compiler's automatic pre-setup snapshot, not an invented fixed initial value. Every explicit prepared value still requires its own runtime check.
SRS changes and official TC registration require separate human approval. Checkpoint passage permits the next automatic stage only. Pipeline approval notes are workflow facts, not new product features, and do not mean approval has already occurred.
"""


QA_EXPECTATION_SCOPE_GUIDANCE = """차단·제한과 상태 유지의 범위를 구분합니다. 원문이 금지한 동작, 보존할 대상과 판정 시점만 기대결과에 연결합니다. 차단이라는 분류만으로 시험 시작 상태 전체 유지, 다른 관제점 불변, UI 선택 비활성이나 원래 값 복귀를 추가하지 않습니다. 반대로 원문에 명시된 유지·필수 검사도 생략하지 않습니다. 선택/입력 중 패널 값과 적용 후 장비 값은 서로 다른 관찰 대상이며, 연속 조작을 단일 입력으로 바꾸어 해석하지 않습니다. 화면 관찰은 조작 수단의 근거이지 제품 정답의 근거가 아닙니다. 근거가 모호하면 확인 사항으로 남기고 실제 관찰값에 맞춰 기대값을 바꾸지 않습니다.
"""


QA_DESIGN_REVIEW_GUIDANCE = """설계·검토 공통 기준 (시험 결과나 제품 요구사항을 대신하지 않음):
요청 원문과 SRS를 함께 대조합니다. AI의 조건 목록·분류·coverage_summary를 정답으로 삼지 않습니다. 요청한 변경·유지·금지 조건과 그 판정을 위해 필요한 조작·관찰은 모두 연결하며, 미검증이라고 적는 것으로 필수 누락을 면제하지 않습니다.
정책의 허용 범위를 변경하는 요청은 기존 경계 검사 원칙대로 변경 후 하한과 상한을 확인합니다. 단일 값/전환 시험에 등장한 기존 범위를 전체 범위 변경으로 해석하지 않습니다. 사용자가 시험 범위를 명시적으로 한정했다면 그 범위를 보존하고 확인한 부분만 보고합니다. 전체 범위 검증 요구와 제외가 충돌하면 임의로 어느 쪽을 지우지 않고 확인 사항으로 남깁니다.
화면·이력·안내의 글을 기대값으로 쓰려면 그 자리에 그 글이 나온다고 요청·SRS가 정했어야 합니다. 준비에 쓴 값(예: 넣은 오류 코드, 적은 이름)이 그 글에도 나오리라 짐작하지 않습니다. 정한 글이 없으면 종류·대상·개수처럼 원문이 정한 것만 확인합니다. 검토는 원문이 정하지 않은 글을 기대값으로 쓴 ER을 반려하되, 원문이 정한 글을 확인하는 ER은 그대로 필요합니다.
추가하면 유용하다는 이유만으로 요청 밖 검사를 필수로 확대하지 않습니다. 대상 Requirement의 SRS 규칙은 요청 밖이 아니라 이번 시험 범위입니다(SRS 기준 시험 범위 규칙 S-1~S-9). 반려할 때는 원문의 어떤 요구가 실제 조작·관찰·판정에서 빠지거나 달라졌는지 설명합니다. 같은 의미의 문장 분할·동의어·추가 관찰만으로 반려하지 않습니다. 검사 누락·잘못된 기대값·대상/시점 혼동·근거 없는 전체 완료 주장은 계속 반려합니다.
SRS 개정은 변경 부분만 수정하되 proposed_acceptance_criteria가 인수 기준 셀 전체를 교체한다는 점을 지킵니다. 현재 인수 기준의 의미를 출발점으로 바뀌는 대상·조건·값만 교체하고, 나머지 대상의 적용·차단·유지 기준은 완성 문장에 명시적으로 보존합니다. reason의 '나머지 동일' 설명이나 시험 TC 한 건을 전체 기준 대신 저장하지 않습니다. 개정안 글에 기존 기준을 보존하는 일과 무엇을 시험할지 정하는 일은 다르며, 시험 범위는 SRS 기준 시험 범위 규칙을 따릅니다. 요청에 없는 정책을 추정하거나 공식 SRS를 자동 변경하지 않습니다.
"""

QA_RANGE_CHANGE_RULES = """사람 판단 확정 규칙 v1 (2026-10-15, 허용 범위 변경 요청의 설계·검토 공통 기준):
아래 L·U는 현재 요청/SRS가 정한 바뀐 모드의 새 하한·상한을 뜻하는 표기입니다. 값을 이 문서에서 가져오지 말고 현재 요청/SRS에서 확인하세요. 요청이 시험 범위를 명시적으로 한정했다면 그 한정을 우선합니다.
T-1 범위가 바뀐 각 모드에서 새 하한 L 적용과 새 상한 U 적용을 각각 별도 ExpectedResult로 확인합니다. 한쪽 끝만 확인하거나 두 적용을 한 결과로 합치면 누락입니다.
T-2 범위가 바뀐 각 모드에서 L-1과 U+1이 적용되지 않는 차단 시험이 모두 필요합니다. 한쪽 차단만 있으면 누락입니다. 범위가 바뀌지 않은 모드의 경계 차단은 권장일 뿐 필수로 확대하지 않습니다.
T-5 모드 전환 시 기존 설정 온도가 새 모드의 범위 밖일 때의 동작(자동 조정·유지·차단 등)을 요청/SRS가 정하지 않았다면 기대값을 만들지 말고 확인 사항(질문)으로 남깁니다. 제품 관찰값을 정답으로 쓰지 않습니다.
T-7 한 모드의 경계 시험(L 적용·U 적용·L-1 차단·U+1 차단)은 한 TC에 모읍니다. 여러 모드를 한 TC에 섞지 않습니다.
T-8 차단 판정은 조작 뒤 값이 그대로인지(패널·카드·내부값)만으로 합니다. 요청에 없는 안내 문구·알림·색상·비활성화를 기대결과로 추가하지 않습니다.
C-3 적용 결과는 같은 조작 시점의 패널·카드·내부값 세 곳을 TC 기대결과에 직접 적습니다. 내부값 확인이 빠지면 누락입니다.
C-9 화면값과 내부값은 같은 대상 장비끼리 대조합니다. 다른 장비의 값으로 확인하면 수정 대상입니다.
이 규칙은 누락·추가를 판단하는 기준이며 제품 동작이나 실행 성공의 근거가 아닙니다.
"""

# 2026-10-17 사용자 확정(질문지 QUESTIONS-20261017). 온도 범위 규칙(위 v1)과 함께 쓰며,
# 새 Run의 review_severity_contract=1.0에서만 작성·검토 입력에 들어간다.
QA_CONFIRMED_RULES = """사람 판단 확정 규칙 v2 (2026-10-17, 기능별 설계·검토 공통 기준. 요청/SRS가 직접 다루는 기능에만 적용):
M-1 모드 변경은 적용 직후 패널·카드·내부 mode가 적용한 모드인지 확인합니다.
M-2 FAN·DRY 적용 후 온도 증가·감소 버튼 비활성과 패널 설정 온도 '---' 표시를 확인합니다.
M-3 FAN·DRY에서 COOL·HEAT·AUTO로 돌아오는 시험은 온도 버튼이 다시 활성인지 반드시 확인합니다.
M-4 모드 전환 시 설정 온도 처리를 요청/SRS가 정하지 않았다면 원래 설정 온도 유지를 기대값으로 봅니다. 원래 온도가 새 모드의 허용 범위 밖이면 T-5대로 확인 사항(질문)으로 남깁니다.
F-1 풍량 변경은 적용 직후 제어 패널 풍량 표시·장비 카드 라벨·내부 fanSpeed 코드 세 곳을 확인합니다(2026-10-18 사람 확정).
F-2 장비 카드 표시는 SRS의 사용자 라벨로 확인하며 내부 코드 글자를 화면 기대값으로 쓰지 않습니다.
F-3 표시 라벨을 바꾸는 요청은 화면 라벨과 내부 코드를 각각 따로 판정합니다.
B-1 잠금·오류·게이트웨이·권한 차단은 명령 뒤 관련 값이 그대로인지(패널·카드·내부값)만으로 판정합니다. 안내 문구·Toast 표시는 판정하지 않습니다.
B-4 선택하지 않은 장비·차단 장비가 그대로인지는 복수 장비가 요청 범위일 때만 확인합니다.
P-1 전원 변경은 적용 직후 패널·카드·내부 status 세 곳을 확인합니다.
P-2 오류 장비의 전원 변경 차단은 값 유지와 함께 ERROR 표시·오류 코드가 계속 보이는지 확인합니다.
대상 Requirement가 아닌 모드·기능의 경계·회귀 확인은 권장이며 필수로 확대하지 않습니다. 대상 Requirement에 적힌 규칙은 SRS 기준 시험 범위 규칙을 따릅니다(2026-12-23 사용자 요청).
이 규칙은 누락·추가를 판단하는 기준이며 제품 동작이나 실행 성공의 근거가 아닙니다.
"""

# 2026-10-20: Agent 1 sees the confirmed rules only so that its scope statements do not
# contradict them. The rules are applied by Agent 2; Agent 1 must not turn them into
# conditions without source text (CP1 still rejects unsupported conditions).
QA_AGENT1_RULES_NOTE = """아래 확정 규칙은 Agent 2가 시험을 설계할 때 적용하는 기준입니다(분석 단계 참고용):
- 이 규칙이 요구하는 확인(예: 적용 직후 패널·카드·내부값 세 곳)을 영향 분석·이유·범위 설명에서 '확인하지 않는다', '별도 검사로 추가하지 않는다'처럼 제외하지 않습니다.
- 규칙만을 근거로 confirmed_conditions를 새로 만들지 않습니다. 조건은 지금처럼 요청·SRS 원문에 근거합니다.
- 요청·SRS가 규칙과 다르게 명시하면 원문을 따르고, 충돌이 판단에 필요하면 정보 부족으로 남깁니다.
"""

# 2026-10-17 사람 대조 H-3. Kept apart from QA_CONFIRMED_RULES, whose exact text is
# bound into stored grounding inputs of earlier Runs.
QA_TC_REVISION_RULE = """기존 TC 고쳐 쓰기 (H-3, 2026-10-17 사람 확정):
기존 TC가 이번 요청과 대상 장비·모드 전환·조작 순서가 거의 같고 일부 단계(예: 적용 버튼)나 일부 확인(예: 내부값)만 빠졌다면 그 TC를 그대로 재사용(관련_기존_TC)하지도, 무관한 새 시험으로 따로 만들지도 않습니다.
빠진 단계·확인을 보완한 후보를 test_cases에 작성하고, 기존_TC_수정에 {tc_id: 기존 TC ID, revised_by: 그 후보 TC-CAND ID, reason: 같은 점과 고친 점}을 기록합니다. 같은 기존 TC를 관련_기존_TC에 함께 넣지 않습니다.
대상·목적·확인 범위가 실제로 다른 기존 TC는 고쳐 쓰기 대상이 아니며 coverage_notes에 미선택 이유만 남깁니다. 기존 TC 교체는 사람이 승인해야 하며 자동으로 대체됐다고 쓰지 않습니다.
"""

# 2026-10-25 (P2 IMP-018): the instructions never asked for Korean. A Chinese TC title,
# a Japanese independence_reason and a Chinese judge reason appeared in saved runs.
QA_LANGUAGE_RULE = """작성 언어 (2026-10-25):
사람이 읽는 모든 문장(분석·질문·TC 제목·준비·절차·기대결과·복원·이유·설명·SRS 개정안)은 한국어로 씁니다. 중국어·일본어·한자를 쓰지 않습니다.
제품 코드값(COOL·HIGH·setTemp 등)·ID·단위는 그대로 둘 수 있습니다. 요청·SRS·기존 TC 원문을 인용할 때는 원문 그대로 둡니다.
"""

# Kana, CJK ideographs (incl. compatibility, iteration mark, half-width kana). U+30FB and
# U+30FC are excluded: Korean text uses them as separators (2026-10-25 review). Same range as
# the P2 judge check.
_FOREIGN_SCRIPT_RUN = re.compile(
    r"[々぀-ヺヽ-ヿ㐀-䶿一-鿿豈-﫿ｦ-ﾟ]+")


def foreign_script_texts(value, sources=()) -> list[str]:
    """Paths of strings holding Han/Kana that are not quoted from the given source texts.

    Walks every string of a model dump, so newly added fields are covered too.
    """
    # A quote must match a source run exactly or be a 2+ character part of one; a single
    # character cut out of a quoted word (冷 from 冷房) is not a quote (2026-10-25).
    source_runs = _FOREIGN_SCRIPT_RUN.findall("\n".join(sources))
    exact = set(source_runs)

    def quoted(run):
        return run in exact or (len(run) >= 2 and any(run in source for source in source_runs))
    found = []

    def walk(item, path):
        if isinstance(item, dict):
            for key, child in item.items():
                walk(child, f"{path}.{key}" if path else str(key))
        elif isinstance(item, (list, tuple)):
            for index, child in enumerate(item):
                walk(child, f"{path}[{index}]")
        elif isinstance(item, str):
            # Show the offending characters; a 40-character prefix could hide them.
            unquoted = [run for run in _FOREIGN_SCRIPT_RUN.findall(item) if not quoted(run)]
            if unquoted:
                found.append(f"{path}: '{' '.join(unquoted)[:30]}' (문장 '{item[:30]}')")
    walk(value, "")
    return found


# 2026-10-17 사용자 결정: 치명만 멈추고 나머지는 기록 후 진행한다(저장 사례 8건 판정).
QA_REVIEW_SEVERITY_GUIDANCE = """반려 등급 (review_severity_contract 1.0):
UNSUPPORTED 판정의 reason은 반드시 [치명] 또는 [경고]로 시작합니다. 표시가 없으면 [치명]으로 처리됩니다.
[치명]은 다음 중 하나일 때만 씁니다.
(1) 준비·시험으로 바꾸는 값(화면값·내부값·모드 등)의 원래 상태 기록·복원·복원 확인이 빠져 시험 뒤 되돌렸는지 확인할 수 없음
(2) 결과를 해당 조작 직후가 아닌 시점에 판정하거나 여러 조작의 결과를 마지막에 몰아서 판정함
(3) 요청·확정 규칙이 요구하는 필수 시험·필수 확인·필수 질문이 빠짐
(4) 기대값이 요청/SRS와 다르거나 요청/SRS에 없는 제품 기대결과를 추가함
[경고]는 그 밖의 모든 지적에 씁니다: 표현·형식·근거 문장 위치, 대상 장비 선택처럼 시험 수행에 당연히 필요한 조작의 근거 부족, 관련·공통 SRS를 범위에 포함, 유지되는 조건·모드의 누락, 권장 확인 누락.
경고는 기록하고 다음 단계로 진행합니다. 판단이 불확실하면 UNCERTAIN을 사용합니다.
"""

QA_HUMAN_JUDGMENT_EXAMPLES = """사람의 판단을 반영한 참고 사례 v1 (2026-10-10):
아래는 대화에서 확인한 판단 원칙을 설명하는 개발용 예시입니다. 현재 요청의 정답·제품 SRS·실행 증거가 아닙니다. 예시의 값·대상·범위를 현재 TC에 복사하지 말고 현재 요청/SRS를 우선하세요. 전제가 다르거나 불명확하면 결론을 그대로 적용하지 않습니다. 인용 근거는 현재 입력의 REQUEST/SRS/실제 산출물에서 찾고 이 예시를 근거로 선택하지 마세요.
R01/R02/R05 — 전제: IDU-00의 냉방 범위는 20~30°C이고, 여기서는 하한 조작만 비교합니다. 감소 직후 패널20 유지 → 적용 → 같은 장비 카드20·내부20 확인은 허용합니다. 적용 뒤 카드/내부 확인 순서만 바뀌고 그 사이 조작이 없으면 의미는 같습니다(R01). 감소 전에 확인한 카드/내부20만으로 감소 후 적용 결과를 확인했다고 하면 수정이 필요합니다(R02). 하한20에서 감소 후19를 기대하는 것도 수정 대상입니다(R05). 이유: 패널의 선택값과 적용 후 장비값은 다르며 하한에서 더 내려가지 않아야 합니다. 이 좁은 예시가 실제 범위 변경 요청의 상한 검사를 면제하지는 않습니다.
R04/R06 — 전제: IDU-00을 난방17°C로 준비해16°C 적용 후 패널·카드·내부값을 확인하는 요청입니다. 적용 전 패널16을 추가로 확인해도 적용 후 필수 확인이 있으면 허용합니다(R04). IDU-00 화면과 IDU-01 내부값을 비교하면 수정 대상입니다(R06). 이유: 추가 관찰은 필수 관찰을 대신하지 않으며 같은 장비를 대조해야 합니다.
R07/R08 — 전제: 실제 시작은 운전·냉방24°C·약풍, 준비는 운전·난방27°C·중풍, 시험은 정지하면서 나머지 설정 유지입니다. 시험 후 준비 상태로만 되돌리면 복원 대상이 잘못됐습니다(R07). 준비를 시작하기 전에 기록한 원래 상태로 되돌리고 화면·내부값을 대조해야 합니다(R08). 이유: 시험 준비도 장비 상태를 바꾼 작업이므로 복원에 포함합니다. 고정된24°C가 아니라 실제 기록값이 복원 기준입니다.
R03은 사용자가 내부값 검사를 프로그램이 자동 보충한다고 이해했던 사례라 확정 예시에서 제외했습니다. 누락 허용의 근거로 쓰지 않습니다. 실제 자동 보장 범위는 별도로 제공되는 실행 계약으로만 판단하세요.
이 사례들은 이미 검토·공유된 참고 자료이며 독립 평가 정답지나 실제 AI 성공 기록이 아닙니다.
"""


QA_PRODUCT_VERDICT_CONTRACT = """Host product-verdict contract 1.0 (not product requirements):
Product outcomes are judged only by the approved TC assertions at their linked observation times. BLOCKED_CHANGE is a cleanup classification, not an implicit assertion that every observed field equals its state before TEST. Explicit retention requirements must still be represented and checked in TC assertions. Snapshot differences trigger restoration when needed; they do not independently add a product failure. Capture, restoration verification and environment retirement on restoration failure remain mandatory.
TEST actions attempt the approved operation independently of the expected output; PRECONDITION actions must establish the required setup. For the existing SET_TEMPERATURE button adapter, TEST stops attempting when the panel stops changing and the linked assertions judge the actual result. It does not silently change the expected value or declare success on reaching a different value. Setup and restore retain strict target attainment; missing UI/readers and non-settling operations remain technical errors.
"""


QA_TASK_BOUNDARIES = """Host task-boundary contract (not product expectations):
Interpret requested changes against their original sources, separating previous/negated values, new values, retained policies and explicit exclusions. A number occurring in prose is not necessarily a required new value. Cover every requested outcome and boundary without treating the old range as an additional new range. Unclear or conflicting requirements remain review/blocking matters.
Test context is part of the requirement: an explicitly named mode, power, lock or other starting condition belongs in preparation and its runtime checks. A same-context observation during the requested operation is not automatically a new feature; assess whether it confirms that requested context or invents an unrelated postcondition. Do not require a duplicate product ER solely to implement preparation or cleanup.
Target selection and applying the requested value are necessary procedures when supported by EXECUTION_CONTRACT. Concrete selectors still require Agent 3 UI inventory and target identity checks. Do not invent controls or success notifications.
For the supported five-control central adapter, RESTORE_OBSERVED_CONTROLLER captures the original controller snapshot BEFORE_SETUP and compares that snapshot AFTER_RESTORE independently of product ER IDs. It includes preparation changes. Existing ER restore comparisons remain mandatory and supplement, not replace, this host cleanup check. Describe restoring all prepared/changed controls in restoration.operation_steps; confirmations link only actual product ER readers. Do not add product ERs merely to name preparation-only recovery fields.
At Agent 2 this is an execution capability, not proof of a plan or successful restoration. At Agent 3, only compiler facts bound to the actual RESTORE-phase action establish planned automatic coverage. Missing action, unsupported control, missing requested state check or failed restoration is not excused by this contract. Runtime evidence is required for success.
Review each item for its own role. Report unrelated errors on their own items, not as failures of every otherwise-supported condition. Rewriting feedback is fallible: preserve source requirements and correct only supported issues, without adding product ERs to satisfy cleanup feedback.
"""


QA_REVIEW_RESPONSIBILITIES = """Execution/review responsibilities for new runs:
The host checks IDs, allowed readers/actions, target identity, typed plan values and actual execution. Review requirement meaning, observation targets, missing checks and unjustified additions, not the host reader implementation again.
For INTERNAL_VALUE device-index paths, the host checks the observed index's id against target_device_id AND emits a runtime id guard before reading; an index path with this guard is not an unbound device read. This does not prove that the TC chose the correct semantic target.
Preconditions may contain state facts, setup instructions and instructions to record original values. State facts require concrete runtime checks; setup instructions require corresponding actions and any stated post-setup checks. Pure recording instructions may use the host's listed automatic baseline captures. Capture or a setup action alone is not proof of a required initial state. Visibility does not prove a recorded value, mode, power or lock state. Do not invent a fixed initial value to represent a capture instruction. If the required target is not covered, reject; if unclear, request human review.
Agent 2 expected-result prose can mention the triggering input and observation time. Review the actual expected output against the original request/SRS; do not treat a triggering input as the expected output. Unsupported expected values and missing observations still fail review.
"""


class TcPreconditionVerification(StrictModel):
    source_text: NonEmptyStr
    read_kind: PreconditionReadKind
    expected_value: str | float | int | bool
    observation_target: NonEmptyStr = Field(description="확인할 화면 위치 또는 내부 필드의 의미. DOM selector가 아님.")


class PreconditionCheck(StrictModel):
    source_text: NonEmptyStr
    read_kind: PreconditionReadKind
    selector: NonEmptyStr
    expected_value: str | float | int | bool


class TcExecutionSpec(StrictModel):
    """Agent 2 owns operations/values/timing. No DOM selectors or Python."""
    operations: list[TcOperation]
    verifications: list[TcVerification]
    precondition_verifications: list[TcPreconditionVerification]
    binding_contract: Literal["controller-map-1.0", "product-map-1.0"] | None = None

    @model_serializer(mode="wrap")
    def serialize_binding_contract(self, handler):
        result = handler(self)
        if self.binding_contract is None:
            result.pop("binding_contract", None)
        return result


ProductTestCaseCandidate.model_rebuild()
Agent2TestDesign.model_rebuild()


class LiveTcVerification(TcVerification):
    target: NonEmptyStr


class LiveTcExecutionSpec(TcExecutionSpec):
    binding_contract: Literal["controller-map-1.0", "product-map-1.0"]
    verifications: list[LiveTcVerification]


class LiveProductTestCaseCandidate(ProductTestCaseCandidate):
    # New model output cannot silently fall back to legacy reinterpretation.
    execution_spec: LiveTcExecutionSpec | None

    @model_validator(mode="after")
    def automatic_candidate_requires_definition(self):
        if self.automation_candidate and self.execution_spec is None:
            raise ValueError("새 자동화 후보에는 TC 실행 정의가 필요합니다.")
        return self


class LiveAgent2TestDesign(Agent2TestDesign):
    test_cases: list[LiveProductTestCaseCandidate] = Field(default_factory=list)


class SrsRevisionDraft(StrictModel):
    """Model-authored change only; current text belongs to the frozen SRS."""
    proposal_id: Annotated[str, StringConstraints(pattern=r"^SRS-REV-\d{3}$")]
    requirement_id: RequirementId
    source_condition_ids: list[Annotated[str, StringConstraints(pattern=r"^COND-\d{3}$")]] = Field(min_length=1)
    proposed_acceptance_criteria: NonEmptyStr
    reason: NonEmptyStr


class Agent2TransportDesign(LiveAgent2TestDesign):
    srs_revision_proposals: list[SrsRevisionDraft] = Field(default_factory=list, alias="SRS_개정_제안")


def materialize_srs_revision_sources(draft, requirements):
    """Attach only original text. Never repair IDs or proposed semantics."""
    payload = draft.model_dump(mode="json", by_alias=True)
    attached = []
    for proposal in payload["SRS_개정_제안"]:
        key = proposal["requirement_id"]
        source = requirements.get(key)
        if source is None or source.requirement_id != key:
            raise ValueError("SRS 개정안의 Requirement ID가 고정 SRS에 없습니다: " + key)
        if "current_acceptance_criteria" in proposal:
            raise ValueError("새 모델 응답에 프로그램 소유 원문이 포함됐습니다.")
        proposal["current_acceptance_criteria"] = source.acceptance_criteria
        attached.append({"proposal_id": proposal["proposal_id"], "requirement_id": key,
                         "current_acceptance_criteria": source.acceptance_criteria,
                         "source": "FROZEN_SRS_PROGRAM_COPY"})
    return Agent2TestDesign.model_validate(payload), attached


class OperationBinding(StrictModel):
    action_id: Annotated[str, StringConstraints(pattern=r"^ACT-\d{3}$")]
    selector: NonEmptyStr


class VerificationBinding(StrictModel):
    result_id: Annotated[str, StringConstraints(pattern=r"^ER-\d{3}$")]
    selector: NonEmptyStr


class PreconditionBinding(StrictModel):
    verification_index: int = Field(ge=0)
    selector: NonEmptyStr


class Agent3UiBindings(StrictModel):
    """Only locations may be supplied by Agent 3; never expectation values."""
    planning_status: Agent3PlanningStatus
    operations: list[OperationBinding]
    verifications: list[VerificationBinding]
    preconditions: list[PreconditionBinding]
    extension_reasons: list[NonEmptyStr]
    technical_notes: list[NonEmptyStr]


def tc_execution_spec_errors(tc: ProductTestCaseCandidate) -> list[str]:
    """Validate references/shape, not Korean prose or product truth."""
    spec = tc.execution_spec
    if spec is None:
        return []
    errors = []
    operations = {op.action_id: op for op in spec.operations}
    results = {er.result_id: er for er in tc.expected_results}
    if len(operations) != len(spec.operations):
        errors.append("실행 조작 ID 중복")
    ids = [check.result_id for check in spec.verifications]
    if len(ids) != len(set(ids)) or set(ids) != set(results):
        errors.append("TC 기대결과와 실행 확인 항목의 누락·중복")
    phase_rank = {AutomationPhase.PRECONDITION: 0, AutomationPhase.TEST: 1, AutomationPhase.RESTORE: 2}
    ranks = [phase_rank[op.phase] for op in spec.operations]
    if ranks != sorted(ranks):
        errors.append("준비·시험·복원 조작 순서 불일치")
    for phase, sources in ((AutomationPhase.PRECONDITION, tc.preconditions),
                           (AutomationPhase.TEST, tc.steps),
                           (AutomationPhase.RESTORE, tc.restore_steps)):
        indices = []
        for op in spec.operations:
            if op.phase != phase:
                continue
            if op.source_text not in sources:
                errors.append(f"{op.action_id}: TC 원문 연결 누락")
            else:
                indices.append(sources.index(op.source_text))
        if indices != sorted(indices):
            errors.append(f"{phase.value}: TC 조작 순서 변경")
    for check in spec.verifications:
        er = results.get(check.result_id)
        anchor = operations.get(check.after_action_id)
        if er is None:
            continue
        if check.observation_layer != er.observation_layer:
            errors.append(f"{check.result_id}: 관찰 계층 변경")
        if er.verify_after_step not in tc.steps or anchor is None or anchor.phase != AutomationPhase.TEST:
            errors.append(f"{check.result_id}: 시험 시점 연결 누락")
            continue
        step_index = tc.steps.index(er.verify_after_step)
        preceding = [op for op in spec.operations if op.phase == AutomationPhase.TEST
                     and op.source_text in tc.steps and tc.steps.index(op.source_text) <= step_index]
        if not preceding or preceding[-1].action_id != check.after_action_id:
            errors.append(f"{check.result_id}: 확인 시점 이전의 마지막 조작과 불일치")
        numeric = check.strategy in {AssertionStrategy.UI_TEMPERATURE, AssertionStrategy.INTERNAL_SET_TEMP}
        fields = check.strategy in {AssertionStrategy.INTERNAL_DEVICE_FIELDS_EQUALS, AssertionStrategy.CONTROLLER_UI_FIELDS_EQUALS}
        scalar = check.strategy in {AssertionStrategy.UI_VALUE_EQUALS, AssertionStrategy.UI_CHECKED_EQUALS,
                                   AssertionStrategy.UI_ENABLED_EQUALS, AssertionStrategy.INTERNAL_VALUE_EQUALS}
        if ((check.expected_number is not None) != numeric
                or bool(check.expected_fields) != fields
                or not assertion_text_matches_contract(check.strategy, check.expected_text)
                or (check.expected_value is not None) != scalar):
            errors.append(f"{check.result_id}: 확인 방식과 기대값 자료형 불일치")
        if check.strategy in {AssertionStrategy.UI_CHECKED_EQUALS, AssertionStrategy.UI_ENABLED_EQUALS} and type(check.expected_value) is not bool:
            errors.append(f"{check.result_id}: 참/거짓 기대값 필요")
    implemented = {op.source_text for op in spec.operations if op.phase == AutomationPhase.TEST}
    observed = {er.verify_after_step for er in tc.expected_results}
    if any(step not in implemented | observed for step in tc.steps):
        errors.append("조작 또는 관찰에 연결되지 않은 시험 절차")
    if any(check.source_text not in tc.preconditions for check in spec.precondition_verifications):
        errors.append("사전조건 확인의 TC 원문 연결 누락")
    restore_ops = [op for op in spec.operations if op.phase == AutomationPhase.RESTORE]
    if not tc.restore_required and restore_ops:
        errors.append("조회 TC에 불필요한 복원 조작")
    restore_sources = [op.source_text for index, op in enumerate(restore_ops)
                       if index == 0 or op.source_text != restore_ops[index - 1].source_text]
    if tc.restoration is not None and restore_sources != tc.restoration.operation_steps:
        errors.append("TC 복원 조작과 실행 항목 불일치")
    if spec.binding_contract == "product-map-1.0":
        from qa_pipeline_feature_map import product_read_only_operation, product_spec_errors
        errors.extend(product_spec_errors(tc))
        read_only = product_read_only_operation
    else:
        read_only = lambda op: op.action_type == AutomationActionType.SELECT_DEVICE
    if tc.state_effect == TcStateEffect.READ_ONLY and not all(read_only(op) for op in spec.operations):
        errors.append("조회 TC에 상태 변경 조작")
    return errors


class Agent3AutomationPlan(StrictModel):
    tc_id: Annotated[str, StringConstraints(pattern=r"^TC-CAND-\d{3}$")]
    target_device_id: int = Field(ge=1, le=16)
    summary: NonEmptyStr
    planning_status: Agent3PlanningStatus = Agent3PlanningStatus.READY
    actions: list[AutomationAction] = Field(default_factory=list)
    assertions: list[AutomationAssertion] = Field(default_factory=list)
    precondition_checks: list[PreconditionCheck] = Field(default_factory=list)
    restore_confirmations: list[RestoreConfirmation] = Field(default_factory=list)
    extension_reasons: list[NonEmptyStr] = Field(default_factory=list)
    technical_notes: list[NonEmptyStr] = Field(default_factory=list)

    @model_validator(mode="after")
    def ready_plan_or_grounded_extension(self) -> "Agent3AutomationPlan":
        if self.planning_status == Agent3PlanningStatus.READY:
            if not self.actions or not self.assertions:
                raise ValueError("READY 자동화 계획에는 동작과 검증 조건이 필요합니다.")
            if self.extension_reasons:
                raise ValueError("READY 자동화 계획에는 지원 범위 확장 사유를 넣지 않습니다.")
        else:
            if self.actions or self.assertions or self.precondition_checks or self.restore_confirmations:
                raise ValueError("지원 범위 확장 요청에는 실행 동작이나 검증 조건을 넣지 않습니다.")
            if not self.extension_reasons:
                raise ValueError("지원 범위 확장 요청에는 구체적인 사유가 필요합니다.")
        return self


class Checkpoint3Result(StrictModel):
    checkpoint: str = "CP3"
    status: CheckStatus
    candidate_status: AutomationCandidateStatus
    checks: list[CheckResult] = Field(min_length=1)


class Agent3TrialResult(StrictModel):
    outcome: TrialOutcome
    exit_code: int | None
    duration_ms: int = Field(ge=0)
    stdout_file: NonEmptyStr
    stderr_file: NonEmptyStr
    screenshot_file: str | None = None
    trace_file: str | None = None
    evidence_sha256: dict[NonEmptyStr, NonEmptyStr] = Field(default_factory=dict)
    evidence_complete: bool


class ExecutionSource(str, Enum):
    NEW_AUTOMATION_CANDIDATE = "NEW_AUTOMATION_CANDIDATE"
    ENVIRONMENT_PRECHECK = "ENVIRONMENT_PRECHECK"
    EXISTING_REGRESSION = "EXISTING_REGRESSION"


class NeutralExecutionStatus(str, Enum):
    PASSED = "PASSED"
    ASSERTION_FAILED = "ASSERTION_FAILED"
    EXECUTION_ERROR = "EXECUTION_ERROR"
    TIMEOUT = "TIMEOUT"
    SKIPPED = "SKIPPED"


class ValidationStageStatus(str, Enum):
    COMPLETED = "COMPLETED"
    BLOCKED = "BLOCKED"


class Agent4FindingCategory(str, Enum):
    PRODUCT_MISMATCH_CANDIDATE = "PRODUCT_MISMATCH_CANDIDATE"
    AUTOMATION_EXECUTION_ISSUE = "AUTOMATION_EXECUTION_ISSUE"
    ENVIRONMENT_ISSUE = "ENVIRONMENT_ISSUE"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    NOT_EXECUTED = "NOT_EXECUTED"


class FinalRecommendation(str, Enum):
    PASS = "PASS"
    HOLD = "HOLD"
    HUMAN_REVIEW = "HUMAN_REVIEW"


class NeutralExecutionResult(StrictModel):
    test_id: NonEmptyStr
    source: ExecutionSource
    requirement_ids: list[RequirementId] = Field(default_factory=list)
    status: NeutralExecutionStatus
    source_outcome: NonEmptyStr
    exit_code: int | None
    duration_ms: int = Field(ge=0)
    test_file: NonEmptyStr
    test_sha256: NonEmptyStr
    target_sha256: NonEmptyStr
    reused: bool = False
    stdout_file: str | None = None
    stderr_file: str | None = None
    evidence_files: list[NonEmptyStr] = Field(default_factory=list)
    evidence_sha256: dict[str, NonEmptyStr] = Field(default_factory=dict)
    evidence_complete: bool
    exception_type: str | None = None
    raw_message: str | None = None


class ValidationExecutionBundle(StrictModel):
    contract_version: str = "1.3"
    run_id: NonEmptyStr
    stage: str = "VALIDATION_EXECUTION"
    status: ValidationStageStatus
    candidate_result: NeutralExecutionResult | None = None
    candidate_results: list[NeutralExecutionResult] = Field(default_factory=list)
    environment_precheck: NeutralExecutionResult
    selected_regression_ids: list[NonEmptyStr]
    regression_results: list[NeutralExecutionResult]
    blocked_reason: str | None = None
    excluded_scope: list[NonEmptyStr] = Field(default_factory=list, alias="제외_범위")
    excluded_information_gaps: list[NonEmptyStr] = Field(
        default_factory=list, alias="제외된_정보_부족"
    )
    final_review_notes: list[NonEmptyStr] = Field(
        default_factory=list, alias="최종_확인_사항"
    )
    srs_revision_proposals: list[SrsRevisionProposal] = Field(
        default_factory=list, alias="SRS_개정_제안"
    )
    automation_exclusions: list["AutomationExclusion"] = Field(
        default_factory=list, alias="자동화_제외_TC"
    )
    created_at: NonEmptyStr

    @model_validator(mode="after")
    def normalize_candidate_results(self) -> "ValidationExecutionBundle":
        if self.candidate_result is not None and not self.candidate_results:
            self.candidate_results = [self.candidate_result]
        elif self.candidate_result is None and self.candidate_results:
            self.candidate_result = self.candidate_results[0]
        elif (
            self.candidate_result is not None
            and self.candidate_results
            and self.candidate_results[0] != self.candidate_result
        ):
            raise ValueError("candidate_result와 candidate_results[0]이 다릅니다.")
        return self


class AutomationExclusion(StrictModel):
    tc_id: Annotated[str, StringConstraints(pattern=r"^TC-CAND-\d{3}$")]
    candidate_status: AutomationCandidateStatus
    reason: NonEmptyStr
    artifact_dir: str | None = None


class Agent4Finding(StrictModel):
    finding_id: Annotated[str, StringConstraints(pattern=r"^FIND-\d{3}$")]
    category: Agent4FindingCategory
    test_id: NonEmptyStr | None = None
    source: ExecutionSource | None = None
    requirement_ids: list[RequirementId] = Field(default_factory=list)
    status: NeutralExecutionStatus | None = None
    evidence_files: list[NonEmptyStr] = Field(default_factory=list)
    rationale: NonEmptyStr


class Agent4Analysis(StrictModel):
    contract_version: str = "1.3"
    run_id: NonEmptyStr
    stage: str = "AGENT_4_ANALYSIS"
    validation_execution_sha256: NonEmptyStr
    total_results: int = Field(ge=0)
    status_counts: dict[NeutralExecutionStatus, int]
    product_result_count: int = Field(ge=0)
    environment_result_count: int = Field(default=0, ge=0)
    pipeline_fixture_result_count: int = Field(ge=0)
    findings: list[Agent4Finding] = Field(default_factory=list, alias="검토_항목")
    excluded_scope: list[NonEmptyStr] = Field(default_factory=list, alias="제외_범위")
    excluded_information_gaps: list[NonEmptyStr] = Field(
        default_factory=list, alias="제외된_정보_부족"
    )
    final_review_notes: list[NonEmptyStr] = Field(
        default_factory=list, alias="최종_확인_사항"
    )
    srs_revision_proposals: list[SrsRevisionProposal] = Field(
        default_factory=list, alias="SRS_개정_제안"
    )
    automation_exclusions: list[AutomationExclusion] = Field(
        default_factory=list, alias="자동화_제외_TC"
    )
    recommendation: FinalRecommendation
    created_at: NonEmptyStr


class Checkpoint4Result(StrictModel):
    checkpoint: str = "CP4"
    status: CheckStatus
    handoff_status: HandoffStatus
    checks: list[CheckResult] = Field(min_length=1)


class FinalReport(StrictModel):
    contract_version: str = "1.3"
    run_id: NonEmptyStr
    stage: str = "FINAL_REPORT"
    analysis_sha256: NonEmptyStr
    checkpoint4_sha256: NonEmptyStr
    total_results: int = Field(ge=0)
    status_counts: dict[NeutralExecutionStatus, int]
    product_result_count: int = Field(default=0, ge=0)
    environment_result_count: int = Field(default=0, ge=0)
    pipeline_fixture_result_count: int = Field(default=0, ge=0)
    findings: list[Agent4Finding] = Field(default_factory=list, alias="검토_항목")
    excluded_scope: list[NonEmptyStr] = Field(default_factory=list, alias="제외_범위")
    excluded_information_gaps: list[NonEmptyStr] = Field(
        default_factory=list, alias="제외된_정보_부족"
    )
    final_review_notes: list[NonEmptyStr] = Field(
        default_factory=list, alias="최종_확인_사항"
    )
    srs_revision_proposals: list[SrsRevisionProposal] = Field(
        default_factory=list, alias="SRS_개정_제안"
    )
    automation_exclusions: list[AutomationExclusion] = Field(
        default_factory=list, alias="자동화_제외_TC"
    )
    recommendation: FinalRecommendation
    checkpoint_status: CheckStatus
    created_at: NonEmptyStr


class ExternalDeliveryStatus(str, Enum):
    PREVIEW = "PREVIEW"
    SENT = "SENT"
    SKIPPED = "SKIPPED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"


class ExternalDestinationResult(StrictModel):
    destination: NonEmptyStr
    status: ExternalDeliveryStatus
    item_count: int = Field(default=0, ge=0)
    detail: NonEmptyStr
    payload_file: str | None = None
    payload_sha256: str | None = None


class ExternalReportingResult(StrictModel):
    contract_version: str = "1.0"
    run_id: NonEmptyStr
    stage: str = "AGENT_4_EXTERNAL_REPORTING"
    mode: str
    final_report_sha256: NonEmptyStr
    checkpoint4_sha256: NonEmptyStr
    attempt_id: str | None = None
    previous_reporting_sha256: str | None = None
    allowed: bool
    slack: ExternalDestinationResult
    notion: ExternalDestinationResult
    created_at: NonEmptyStr


@dataclass(frozen=True)
class ExistingRegressionSpec:
    tc_id: str
    test_function: str
    requirement_ids: tuple[str, ...]
    covered_behaviors: tuple[str, ...]
    source: str = "BASELINE"
    test_case_file: str | None = None
    test_case_sha256: str | None = None
    automation_file: str | None = None
    automation_sha256: str | None = None

    # Whitelisted product-test specification, not code, paths or approval metadata.
    reuse_context_json: str | None = None
    recovery_contract: str | None = "native-recovery-1.0"


EXISTING_REGRESSION_CATALOG = (
    ExistingRegressionSpec(
        tc_id="TC-MODE-001",
        test_function="test_tc_mode_001_heat_mode_and_temp_apply",
        requirement_ids=("REQ-CONTROL-001", "REQ-MODE-001", "REQ-STATE-001"),
        covered_behaviors=(
            "단일 장비에 HEAT 모드를 중앙 관제 패널로 적용",
            "장비 카드의 난방 표시와 내부 mode=HEAT·setTemp=24.0 동기화",
        ),
    ),
    ExistingRegressionSpec(
        tc_id="TC-MODE-002",
        test_function="test_tc_mode_002_fan_mode_temp_disabled",
        requirement_ids=("REQ-MODE-002",),
        covered_behaviors=(
            "FAN 모드 선택 시 온도 올림·내림 버튼 비활성화",
            "설정 온도 표시 ---와 온도 영역 disabled 상태",
        ),
    ),
    ExistingRegressionSpec(
        tc_id="TC-MODE-003",
        test_function="test_tc_mode_003_dry_mode_then_cool_reactivation",
        requirement_ids=("REQ-MODE-001", "REQ-MODE-002"),
        covered_behaviors=(
            "DRY 모드의 온도 조작 비활성화와 --- 표시",
            "COOL 복귀 시 온도 조작 재활성화와 온도 표시 복원",
        ),
    ),
    ExistingRegressionSpec(
        tc_id="TC-LOCK-001",
        test_function="test_tc_lock_001_all_devices_full_inspection",
        requirement_ids=("REQ-LOCK-001",),
        covered_behaviors=(
            "전체 장비 locked=true 주입 후 잠금 표시 확인",
            "잠긴 장비의 중앙 관제 명령 차단과 기존 내부 상태 불변",
        ),
    ),
    ExistingRegressionSpec(
        tc_id="TC-ERR-001",
        test_function="test_tc_err_001_ch05_fault_injection_control_block",
        requirement_ids=("REQ-ERROR-001",),
        covered_behaviors=(
            "CH05 오류 주입 후 오류 카드·로그 표시",
            "오류 장비 제어 차단 Toast·로그와 내부 status=ERROR 유지",
        ),
    ),
    ExistingRegressionSpec(
        tc_id="TC-TEMP-001",
        test_function="test_tc_temp_001_upper_limit_boundary",
        requirement_ids=("REQ-TEMP-001",),
        covered_behaviors=(
            "설정 온도 30°C 상한 도달 허용",
            "30°C 초과 요청 차단과 범위 안내 Toast·화면 값 유지",
        ),
    ),
)


def _existing_regression_by_id(
    catalog: tuple[ExistingRegressionSpec, ...],
) -> dict[str, ExistingRegressionSpec]:
    by_id = {item.tc_id: item for item in catalog}
    if len(by_id) != len(catalog):
        raise ValueError("기존 TC 카탈로그에 중복 ID가 있습니다.")
    return by_id


def _catalog_snapshot_entry(spec: ExistingRegressionSpec) -> dict[str, Any]:
    return {
        "tc_id": spec.tc_id,
        "test_function": spec.test_function,
        "requirement_ids": list(spec.requirement_ids),
        "covered_behaviors": list(spec.covered_behaviors),
        "source": spec.source,
        "test_case_file": spec.test_case_file,
        "test_case_sha256": spec.test_case_sha256,
        "automation_file": spec.automation_file,
        "automation_sha256": spec.automation_sha256,
        **({"reuse_context_json": spec.reuse_context_json} if spec.reuse_context_json else {}),
    }


def _baseline_cases_from_snapshot(payload: dict[str, Any]) -> dict[str, dict]:
    """Only saved native-test detail; never backfill old Runs from today's file."""
    details = payload.get("baseline_details")
    if details is None:
        return {}
    if not isinstance(details, dict) or details.get("contract_version") != "baseline-details-1.0":
        raise ValueError("기본 TC 상세 명세 계약이 올바르지 않습니다.")
    cases = {}
    for row in details.get("cases", []):
        text = row["test_case_json"]
        if hashlib.sha256(text.encode("utf-8")).hexdigest() != row["test_case_sha256"]:
            raise ValueError("기본 TC 상세 명세 해시가 다릅니다.")
        case = json.loads(text)
        if case["tc_id"] != row["tc_id"] or row["tc_id"] in cases:
            raise ValueError("기본 TC 상세 명세 번호가 다르거나 중복됩니다.")
        cases[row["tc_id"]] = case
    if set(cases) != {s.tc_id for s in EXISTING_REGRESSION_CATALOG}:
        raise ValueError("기본 TC 상세 명세가 누락되거나 추가됐습니다.")
    return cases


def _baseline_detail_snapshot() -> dict:
    root = Path(__file__).resolve().parents[1]
    details = json.loads((root / "docs/basic_tc_details.json").read_text(encoding="utf-8"))
    if _sha256_file(root / "product_baseline/tests/test_controller.py") != details["source_sha256"]:
        raise ValueError("기본 시험 코드가 바뀌었습니다. 상세 TC 명세를 함께 검토하세요.")
    specs = {s.tc_id: s for s in EXISTING_REGRESSION_CATALOG}
    rows = []
    for authored in details["cases"]:
        case = {k: v for k, v in authored.items() if k != "checks"}
        spec = specs[case["tc_id"]]
        case.update(requirement_ids=list(spec.requirement_ids),
            execution_backend=details["execution_backend"],
            test_function=spec.test_function,
            restore_steps=[details["restoration_scope"]], restoration_note=details["restoration_scope"],
            restoration_status="RUNTIME_VERIFICATION_REQUIRED",
            restoration_contract="native-recovery-1.0",
            expected_results=[dict(result_id=f"ER-{i:03}", statement=statement)
                              for i, statement in enumerate(authored["checks"], 1)])
        text = json.dumps(case, ensure_ascii=False)
        rows.append(dict(tc_id=case["tc_id"], test_case_json=text,
                         test_case_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest()))
    snapshot = dict(contract_version=details["contract_version"], source_sha256=details["source_sha256"], cases=rows)
    _baseline_cases_from_snapshot({"baseline_details": snapshot})
    return snapshot


def _catalog_from_snapshot(payload: dict[str, Any]) -> tuple[ExistingRegressionSpec, ...]:
    entries = payload.get("approved_assets") or []
    if not isinstance(entries, list):
        raise ValueError("승인 TC 카탈로그 Snapshot 형식이 올바르지 않습니다.")
    approved: list[ExistingRegressionSpec] = []
    for item in entries:
        if not isinstance(item, dict) or item.get("source") != "APPROVED":
            raise ValueError("승인 TC 카탈로그 Snapshot 항목이 올바르지 않습니다.")
        approved.append(
            ExistingRegressionSpec(
                tc_id=str(item.get("tc_id") or ""),
                test_function=str(item.get("test_function") or ""),
                requirement_ids=tuple(item.get("requirement_ids") or []),
                covered_behaviors=tuple(item.get("covered_behaviors") or []),
                source="APPROVED",
                test_case_file=str(item.get("test_case_file") or ""),
                test_case_sha256=str(item.get("test_case_sha256") or ""),
                automation_file=str(item.get("automation_file") or ""),
                automation_sha256=str(item.get("automation_sha256") or ""),
                reuse_context_json=item.get("reuse_context_json"),
            )
        )
    retired = _retired_tc_ids(payload)
    details = _baseline_cases_from_snapshot(payload)
    baseline = tuple(replace(s, reuse_context_json=json.dumps(details[s.tc_id], ensure_ascii=False),
                            recovery_contract=details[s.tc_id].get("restoration_contract"))
                     if s.tc_id in details else replace(s, recovery_contract=None)
                     for s in EXISTING_REGRESSION_CATALOG)
    catalog = tuple(item for item in (*baseline, *approved)
                    if item.tc_id not in retired)
    _existing_regression_by_id(catalog)
    return catalog


def _retired_tc_ids(payload: dict[str, Any]) -> set[str]:
    """Explicit human replacement records; old snapshots without them stay unchanged."""
    rows = payload.get("supersessions", [])
    if not isinstance(rows, list):
        raise ValueError("TC 대체 기록 형식이 올바르지 않습니다.")
    ids: set[str] = set()
    for row in rows:
        if (not isinstance(row, dict) or not isinstance(row.get("tc_id"), str)
                or not isinstance(row.get("replaced_by"), str)
                or not row.get("reviewer") or not row.get("note")
                or row["tc_id"] == row["replaced_by"] or row["tc_id"] in ids):
            raise ValueError("TC 대체 기록이 불완전하거나 중복됩니다.")
        ids.add(row["tc_id"])
    return ids


def load_approved_regression_catalog(
    approved_assets_root: Path,
) -> tuple[tuple[ExistingRegressionSpec, ...], dict[str, Any]]:
    """Load and verify immutable human-approved TC and automation assets."""

    approved_assets_root = approved_assets_root.resolve()
    registry_file = approved_assets_root / "registry.json"
    if not registry_file.is_file():
        return (), {"contract_version": "1.0", "approved_assets": [], "baseline_details": _baseline_detail_snapshot()}
    registry = json.loads(registry_file.read_text(encoding="utf-8"))
    assets = registry.get("assets")
    if not isinstance(assets, list):
        raise ValueError("공식 자산 Registry의 assets 목록이 올바르지 않습니다.")
    retired = _retired_tc_ids(registry)
    known = {item.tc_id for item in EXISTING_REGRESSION_CATALOG} | {
        str(item.get("official_tc_id")) for item in assets if isinstance(item, dict)}
    for row in registry.get("supersessions", []):
        if row["tc_id"] not in known or row["replaced_by"] not in known:
            raise ValueError("TC 대체 기록의 대상이 등록 목록에 없습니다.")
    approved: list[ExistingRegressionSpec] = []
    snapshot_entries: list[dict[str, Any]] = []
    for asset in assets:
        if not isinstance(asset, dict):
            raise ValueError("공식 자산 Registry 항목이 JSON 객체가 아닙니다.")
        tc_id = str(asset.get("official_tc_id") or "")
        if not re.fullmatch(r"TC-V2-\d{3}", tc_id):
            raise ValueError(f"공식 TC ID 형식이 올바르지 않습니다: {tc_id}")
        resolved_files: dict[str, Path] = {}
        for key in ("test_case_file", "automation_file"):
            relative = str(asset.get(key) or "")
            candidate = (approved_assets_root / relative).resolve()
            try:
                candidate.relative_to(approved_assets_root)
            except ValueError as exc:
                raise ValueError(f"{tc_id}의 {key} 경로가 공식 자산 폴더 밖입니다.") from exc
            if not candidate.is_file():
                raise ValueError(f"{tc_id}의 {key} 파일을 찾을 수 없습니다.")
            expected_hash = str(asset.get(key.replace("_file", "_sha256")) or "")
            if _sha256_file(candidate) != expected_hash:
                raise ValueError(f"{tc_id}의 {key} SHA-256이 Registry와 다릅니다.")
            resolved_files[key] = candidate
        revision_relative = asset.get("srs_revision_file")
        if revision_relative:
            revision_file = (approved_assets_root / str(revision_relative)).resolve()
            try:
                revision_file.relative_to(approved_assets_root)
            except ValueError as exc:
                raise ValueError(f"{tc_id}의 SRS 개정 기록 경로가 자산 폴더 밖입니다.") from exc
            if (
                not revision_file.is_file()
                or _sha256_file(revision_file)
                != str(asset.get("srs_revision_sha256") or "")
            ):
                raise ValueError(f"{tc_id}의 SRS 개정 기록 SHA-256이 Registry와 다릅니다.")
        tc_payload = json.loads(resolved_files["test_case_file"].read_text(encoding="utf-8"))
        if tc_payload.get("official_tc_id") != tc_id:
            raise ValueError(f"{tc_id}의 TC 파일 ID가 Registry와 다릅니다.")
        test_case = tc_payload.get("test_case")
        if not isinstance(test_case, dict):
            raise ValueError(f"{tc_id}의 구조화 TC를 찾을 수 없습니다.")
        try:
            validated_test_case = ProductTestCaseCandidate.model_validate(test_case)
        except ValidationError as exc:
            raise ValueError(f"{tc_id}의 구조화 TC 계약이 올바르지 않습니다.") from exc
        requirement_ids = tuple(validated_test_case.requirement_ids)
        if list(requirement_ids) != list(asset.get("requirement_ids") or []):
            raise ValueError(f"{tc_id}의 Requirement 목록이 Registry와 다릅니다.")
        covered_behaviors = tuple(
            item.statement for item in validated_test_case.expected_results
        )
        if not covered_behaviors:
            raise ValueError(f"{tc_id}의 검증 동작을 찾을 수 없습니다.")
        syntax = ast.parse(
            resolved_files["automation_file"].read_text(encoding="utf-8")
        )
        test_functions = [
            node.name
            for node in syntax.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name.startswith("test_")
        ]
        if len(test_functions) != 1:
            raise ValueError(f"{tc_id} 자동화에는 test_ 함수가 정확히 한 개여야 합니다.")
        spec = ExistingRegressionSpec(
            tc_id=tc_id,
            test_function=test_functions[0],
            requirement_ids=requirement_ids,
            covered_behaviors=covered_behaviors,
            source="APPROVED",
            test_case_file=str(asset["test_case_file"]),
            test_case_sha256=str(asset["test_case_sha256"]),
            automation_file=str(asset["automation_file"]),
            automation_sha256=str(asset["automation_sha256"]),
            reuse_context_json=json.dumps(
                {
                    "control_path": validated_test_case.control_path,
                    "target_role": validated_test_case.target_role,
                    "test_data": validated_test_case.test_data.model_dump(mode="json"),
                    "preconditions": validated_test_case.preconditions,
                    "steps": validated_test_case.steps,
                    "condition_execution": validated_test_case.condition_execution,
                    "intermediate_reset_steps": validated_test_case.intermediate_reset_steps,
                    "expected_results": [
                        {
                            "statement": result.statement,
                            "observation_layer": result.observation_layer,
                            "verify_after_step": result.verify_after_step,
                            **({"observation_target": result.observation_target}
                               if result.observation_target is not None else {}),
                        }
                        for result in validated_test_case.expected_results
                    ],
                    "restore_required": validated_test_case.restore_required,
                    "restore_steps": validated_test_case.restore_steps,
                    "independent_execution": validated_test_case.independent_execution,
                    "independence_reason": validated_test_case.independence_reason,
                },
                ensure_ascii=False,
            ),
        )
        if tc_id not in retired:
            approved.append(spec)
            snapshot_entries.append({
                **_catalog_snapshot_entry(spec),
                # Preserve the verified source bytes as UTF-8 text for later reports.
                "test_case_json": resolved_files["test_case_file"].read_bytes().decode("utf-8"),
            })
    _existing_regression_by_id((*EXISTING_REGRESSION_CATALOG, *approved))
    return tuple(approved), {
        "contract_version": "1.0",
        "registry_sha256": _sha256_file(registry_file),
        "baseline_details": _baseline_detail_snapshot(),
        "approved_assets": snapshot_entries,
        "supersessions": registry.get("supersessions", []),
    }


def render_existing_regression_context(
    catalog: tuple[ExistingRegressionSpec, ...] = EXISTING_REGRESSION_CATALOG,
) -> str:
    """Render the allowlisted existing TC inventory without local file paths."""

    return "\n".join(
        "- "
        + item.tc_id
        + " | Requirement: "
        + ", ".join(item.requirement_ids)
        + " | 기존 자동화 함수: "
        + item.test_function
        + " | 검증 동작: "
        + " / ".join(item.covered_behaviors)
        + (
            "\n  기존 TC 명세 · 사전조건/절차/기대결과/판정 시점/복원:\n  "
            + item.reuse_context_json
            if item.reuse_context_json else ""
        )
        for item in catalog
    )

ENVIRONMENT_PRECHECK = ExistingRegressionSpec(
    tc_id="TC-ENV-000",
    test_function="test_tc_env_000_pre_environment_check",
    requirement_ids=("REQ-ENV-001",),
    covered_behaviors=("가상 중앙제어 화면의 기본 실행 환경 준비 상태",),
)


# ---------------------------------------------------------------------------
# Product SRS 로더
# ---------------------------------------------------------------------------
_REQUIREMENT_ROW = re.compile(
    r"^\|\s*(REQ-[A-Z]+-\d{3})\s*\|\s*(.*?)\s*\|\s*(.*?)\s*\|\s*$"
)
_REQUIREMENT_ID = re.compile(r"REQ-[A-Z]+-\d{3}")


def load_srs_requirements(path: Path) -> dict[str, SrsRequirement]:
    """Load requirement rows from the product SRS Markdown tables."""
    if not path.is_file():
        raise FileNotFoundError(f"SRS 파일을 찾을 수 없습니다: {path}")

    requirements: dict[str, SrsRequirement] = {}
    section_relations: list[str] = []
    reading_relations = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            section_relations = []
            reading_relations = False
            continue
        if line.startswith("### Relation with other Requirement"):
            section_relations = []
            reading_relations = True
            continue
        if reading_relations and line.startswith("- "):
            section_relations.extend(_REQUIREMENT_ID.findall(line))
            continue
        match = _REQUIREMENT_ROW.match(line)
        if not match:
            continue
        requirement_id, statement, acceptance_criteria = match.groups()
        if requirement_id in requirements:
            raise ValueError(f"중복 Requirement ID: {requirement_id}")
        requirements[requirement_id] = SrsRequirement(
            requirement_id=requirement_id,
            statement=statement,
            acceptance_criteria=acceptance_criteria,
            related_requirement_ids=sorted(
                item for item in set(section_relations) if item != requirement_id
            ),
        )

    if not requirements:
        raise ValueError(f"SRS에서 Requirement를 찾지 못했습니다: {path}")
    unknown_related = sorted(
        {
            related_id
            for requirement in requirements.values()
            for related_id in requirement.related_requirement_ids
            if related_id not in requirements
        }
    )
    if unknown_related:
        raise ValueError(
            "SRS 연관관계에 정의되지 않은 Requirement ID가 있습니다: "
            + ", ".join(unknown_related)
        )
    return requirements


def apply_srs_revision_proposals(
    srs_path: Path,
    proposals: list[SrsRevisionProposal],
    *,
    write: bool,
) -> dict[str, Any]:
    """Validate and optionally atomically apply human-approved acceptance criteria."""

    srs_path = srs_path.resolve()
    if not srs_path.is_file():
        raise ValueError("기준 SRS 파일을 찾을 수 없습니다.")
    before_sha256 = _sha256_file(srs_path)
    lines = srs_path.read_text(encoding="utf-8").splitlines()
    by_requirement = {item.requirement_id: item for item in proposals}
    if len(by_requirement) != len(proposals):
        raise ValueError("SRS 개정 제안에 중복 Requirement가 있습니다.")
    found: set[str] = set()
    changed: list[str] = []
    already_applied: list[str] = []
    for index, line in enumerate(lines):
        match = _REQUIREMENT_ROW.match(line)
        if match is None:
            continue
        requirement_id, statement, acceptance_criteria = (
            match.group(1), match.group(2).strip(), match.group(3).strip()
        )
        proposal = by_requirement.get(requirement_id)
        if proposal is None:
            continue
        found.add(requirement_id)
        if "|" in proposal.proposed_acceptance_criteria or "\n" in proposal.proposed_acceptance_criteria:
            raise ValueError(f"{requirement_id} 제안 문구에 Markdown 표 구분자를 사용할 수 없습니다.")
        if acceptance_criteria == proposal.proposed_acceptance_criteria:
            already_applied.append(requirement_id)
            continue
        if acceptance_criteria != proposal.current_acceptance_criteria:
            raise ValueError(
                f"{requirement_id} 현재 인수 기준이 Agent 2 제안의 기준 원문과 다릅니다."
            )
        lines[index] = (
            f"| {requirement_id} | {statement} | "
            f"{proposal.proposed_acceptance_criteria} |"
        )
        changed.append(requirement_id)
    missing = sorted(by_requirement.keys() - found)
    if missing:
        raise ValueError("기준 SRS에서 개정 대상 Requirement를 찾을 수 없습니다: " + ", ".join(missing))
    after_text = "\n".join(lines) + "\n"
    if write and changed:
        _write_text_atomic(srs_path, after_text)
    after_sha256 = _sha256_file(srs_path) if write else hashlib.sha256(
        after_text.encode("utf-8")
    ).hexdigest()
    return {
        "before_sha256": before_sha256,
        "after_sha256": after_sha256,
        "changed_requirement_ids": changed,
        "already_applied_requirement_ids": already_applied,
    }


def render_srs_context(requirements: dict[str, SrsRequirement]) -> str:
    """Render only the machine-verifiable requirement rows for the model."""
    rows = ["ID | 요구사항 | 인수 기준"]
    for requirement_id in sorted(requirements):
        item = requirements[requirement_id]
        rows.append(
            f"{item.requirement_id} | {item.statement} | {item.acceptance_criteria} | "
            "관련 요구사항: "
            + (", ".join(item.related_requirement_ids) or "없음")
        )
    return "\n".join(rows)

__all__ = ["__version__", *[name for name in globals() if not name.startswith("__")]]
