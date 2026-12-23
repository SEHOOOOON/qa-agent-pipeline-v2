from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import urllib.error
import urllib.request
import urllib.parse
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from qa_pipeline_io import *
from qa_pipeline_contracts import *
from qa_pipeline_agent1 import *
from qa_pipeline_agent2 import *
from qa_pipeline_agent3 import *
from qa_pipeline_execution import *

def verification_scope_summary(payload: dict[str, Any]) -> str:
    """Describe recorded execution scope, not semantic coverage of every requirement."""
    if not payload:
        return "검증 범위: 아직 결과 없음"
    exclusions = payload.get("자동화_제외_TC") or payload.get("automation_exclusions") or []
    gaps = payload.get("제외된_정보_부족") or payload.get("excluded_information_gaps") or []
    if exclusions or gaps:
        return f"미확인 항목 있음: 자동화 제외 {len(exclusions)}건 · 정보 부족 {len(gaps)}건"
    if payload.get("checkpoint_status") != "PASS":
        return "검증 범위: 최종 증거 확인 미완료"
    product_count = payload.get("product_result_count")
    if type(product_count) is not int or product_count < 0:
        return "검증 범위: 제품 시험 범위 미확인"
    if product_count == 0:
        return "제품 시험 결과 없음 · 환경 점검만으로 제품 통과를 판단하지 않음"
    recommendation = payload.get("recommendation")
    if recommendation == "HOLD":
        return "최종 판정 보류 · 실패·미실행·증거 부족 등 개별 사유 확인 필요"
    if recommendation == "HUMAN_REVIEW":
        return "사람 검토 필요 · 개별 관찰 결과와 확인 사항 검토 필요"
    if recommendation != "PASS":
        return "검증 범위: 최종 판정 미확인"
    counts = payload.get("status_counts") or {}
    if any(value for key, value in counts.items() if key != "PASSED"):
        return "실행 결과에 실패·미실행 있음: 개별 결과 확인 필요"
    return "실행 대상 통과 · 기록된 자동화 제외·정보 부족 없음 (요구사항 전체 검증 보장은 아님)"


def _validation_results(bundle: ValidationExecutionBundle) -> list[NeutralExecutionResult]:
    return [*bundle.candidate_results, bundle.environment_precheck, *bundle.regression_results]


def _agent4_finding_for_result(
    result: NeutralExecutionResult, finding_number: int,
    *, failure_observations: dict[str, list[str]] | None = None,
) -> Agent4Finding | None:
    observations = failure_observations or {}
    precondition_failed = bool(observations.get("PRECONDITION_NOT_MET"))
    restore_failed = bool(observations.get("RESTORE_MISMATCH")) or "FAILED" in observations.get("RESTORE_STATUS", [])
    if result.status == NeutralExecutionStatus.PASSED and not restore_failed and not precondition_failed:
        return None
    if result.source == ExecutionSource.ENVIRONMENT_PRECHECK:
        category = Agent4FindingCategory.ENVIRONMENT_ISSUE
        rationale = "환경 사전 점검이 통과하지 않아 제품 회귀 결과를 신뢰할 수 없습니다."
    elif result.source_outcome == TrialOutcome.ENVIRONMENT_ERROR.value:
        category = Agent4FindingCategory.ENVIRONMENT_ISSUE
        rationale = "신규 후보 실행 환경 오류로 제품 결과를 판정할 수 없습니다."
    elif precondition_failed:
        category = Agent4FindingCategory.AUTOMATION_EXECUTION_ISSUE
        rationale = "사전조건의 실제 값이 맞지 않아 본 시험을 시작하지 않았습니다. 준비 상태와 자동화를 확인한 뒤 재실행해야 하며 제품 결함으로 판정하지 않습니다."
    elif restore_failed:
        category = Agent4FindingCategory.AUTOMATION_EXECUTION_ISSUE
        rationale = "증거 로그에서 복원 실패를 확인해 시험 결과를 보류합니다. 초기 상태 복구와 자동화 절차를 확인한 뒤 재실행해야 합니다."
        if observations.get("PRODUCT_MISMATCH"):
            rationale += " 제품 기대값 불일치 관찰도 함께 보존하며 제품 결함으로 확정하지 않습니다."
    elif result.status == NeutralExecutionStatus.ASSERTION_FAILED:
        category = Agent4FindingCategory.PRODUCT_MISMATCH_CANDIDATE
        rationale = "기대 결과와 관찰 결과가 달라 제품 불일치 후보로 분류합니다. 제품 결함 확정은 아닙니다."
    elif result.status in {
        NeutralExecutionStatus.EXECUTION_ERROR,
        NeutralExecutionStatus.TIMEOUT,
    }:
        category = Agent4FindingCategory.AUTOMATION_EXECUTION_ISSUE
        rationale = "실행 기술 오류 또는 시간 초과로 제품 결과를 판정할 수 없습니다."
    else:
        category = Agent4FindingCategory.NOT_EXECUTED
        rationale = "이 TC는 실행되지 않았으므로 제품 결과 근거가 부족합니다."
    return Agent4Finding(
        finding_id=f"FIND-{finding_number:03d}",
        category=category,
        test_id=result.test_id,
        source=result.source,
        requirement_ids=result.requirement_ids,
        status=result.status,
        evidence_files=result.evidence_files,
        rationale=rationale,
    )


def _agent4_recommendation(
    findings: list[Agent4Finding], checkpoint_status: CheckStatus
) -> FinalRecommendation:
    if checkpoint_status != CheckStatus.PASS:
        return FinalRecommendation.HOLD
    blocking_categories = {
        Agent4FindingCategory.AUTOMATION_EXECUTION_ISSUE,
        Agent4FindingCategory.ENVIRONMENT_ISSUE,
        Agent4FindingCategory.INSUFFICIENT_EVIDENCE,
        Agent4FindingCategory.NOT_EXECUTED,
    }
    if any(finding.category in blocking_categories for finding in findings):
        return FinalRecommendation.HOLD
    if any(
        finding.category == Agent4FindingCategory.PRODUCT_MISMATCH_CANDIDATE
        for finding in findings
    ):
        return FinalRecommendation.HUMAN_REVIEW
    return FinalRecommendation.PASS


def _agent4_evidence_issues(
    run_dir: Path, results: list[NeutralExecutionResult]
) -> list[str]:
    issues: list[str] = []
    for result in results:
        trusted_product_observation = result.status in {
            NeutralExecutionStatus.PASSED,
            NeutralExecutionStatus.ASSERTION_FAILED,
        }
        if trusted_product_observation and (
            not result.evidence_complete or not result.evidence_files
        ):
            issues.append(
                f"{result.test_id}: 제품 판정에 필요한 완전한 실행 증거가 없습니다"
            )
        elif not result.evidence_files:
            issues.append(f"{result.test_id}: 실행 상태를 설명할 증거가 없습니다")
        if (
            trusted_product_observation
            and result.source == ExecutionSource.NEW_AUTOMATION_CANDIDATE
        ):
            named_output = {result.stdout_file, result.stderr_file}
            candidate_evidence_complete = (
                None not in named_output
                and named_output <= set(result.evidence_files)
                and any(Path(name).suffix.casefold() == ".png" for name in result.evidence_files)
                and any(Path(name).suffix.casefold() == ".zip" for name in result.evidence_files)
            )
            if not candidate_evidence_complete:
                issues.append(
                    f"{result.test_id}: 신규 후보 제품 판정에 stdout·stderr·Screenshot·Trace가 모두 필요합니다"
                )
        if set(result.evidence_sha256) != set(result.evidence_files):
            issues.append(
                f"{result.test_id}: 증거 목록과 SHA-256 목록이 일치하지 않습니다"
            )
        for named_file in (result.stdout_file, result.stderr_file):
            if named_file is not None and named_file not in result.evidence_files:
                issues.append(
                    f"{result.test_id}: stdout 또는 stderr가 증거 목록에 없습니다"
                )
        for relative_name in result.evidence_files:
            relative_path = Path(relative_name)
            if relative_path.is_absolute() or ".." in relative_path.parts:
                issues.append(f"{result.test_id}: 증거 경로가 Run 폴더 밖을 가리킵니다")
                continue
            evidence_file = (run_dir / relative_path).resolve()
            try:
                evidence_file.relative_to(run_dir.resolve())
            except ValueError:
                issues.append(f"{result.test_id}: 증거 경로가 Run 폴더 밖을 가리킵니다")
                continue
            expected_hash = result.evidence_sha256.get(relative_name)
            if not evidence_file.is_file():
                issues.append(f"{result.test_id}: 증거 파일이 없습니다: {relative_name}")
            elif expected_hash is None or _sha256_file(evidence_file) != expected_hash:
                issues.append(f"{result.test_id}: 증거 SHA-256이 일치하지 않습니다: {relative_name}")
    return issues


def _agent4_status_contract_issues(
    results: list[NeutralExecutionResult],
) -> list[str]:
    expected_status = {
        TrialOutcome.PASS.value: NeutralExecutionStatus.PASSED,
        TrialOutcome.PRODUCT_MISMATCH_CANDIDATE.value: (
            NeutralExecutionStatus.ASSERTION_FAILED
        ),
        TrialOutcome.AUTOMATION_ERROR.value: NeutralExecutionStatus.EXECUTION_ERROR,
        TrialOutcome.ENVIRONMENT_ERROR.value: NeutralExecutionStatus.EXECUTION_ERROR,
        TrialOutcome.TIMEOUT.value: NeutralExecutionStatus.TIMEOUT,
        "PYTEST_PASSED": NeutralExecutionStatus.PASSED,
        "PYTEST_FAILED": NeutralExecutionStatus.ASSERTION_FAILED,
        "PYTEST_ERROR": NeutralExecutionStatus.EXECUTION_ERROR,
        "PYTEST_TIMEOUT": NeutralExecutionStatus.TIMEOUT,
        "PYTEST_SKIPPED": NeutralExecutionStatus.SKIPPED,
    }
    issues: list[str] = []
    for result in results:
        expected = expected_status.get(result.source_outcome)
        if expected is None or result.status != expected:
            issues.append(
                f"{result.test_id}: source_outcome과 중립 상태가 일치하지 않습니다"
            )
        if result.status in {
            NeutralExecutionStatus.PASSED,
            NeutralExecutionStatus.SKIPPED,
        } and result.exit_code != 0:
            issues.append(f"{result.test_id}: 통과 또는 건너뜀 종료 코드가 0이 아닙니다")
        if result.status in {
            NeutralExecutionStatus.ASSERTION_FAILED,
            NeutralExecutionStatus.EXECUTION_ERROR,
        } and result.exit_code in {None, 0}:
            issues.append(f"{result.test_id}: 실패 상태의 종료 코드가 유효하지 않습니다")
        if result.status == NeutralExecutionStatus.TIMEOUT and result.exit_code is not None:
            issues.append(f"{result.test_id}: 시간 초과 결과에 종료 코드가 기록됐습니다")
    return issues


def _agent4_candidate_artifact_matches(
    run_dir: Path, result: NeutralExecutionResult
) -> bool:
    try:
        candidate_file = _candidate_file_for_result(run_dir, result)
    except ValueError:
        return False
    return (
        candidate_file.is_file()
        and _sha256_file(candidate_file) == result.test_sha256
    )


def _safe_run_file(run_dir: Path, relative_name: Any) -> Path | None:
    if not isinstance(relative_name, str):
        return None
    relative = Path(relative_name)
    if relative.is_absolute() or ".." in relative.parts:
        return None
    path = (run_dir / relative).resolve()
    try:
        path.relative_to(run_dir.resolve())
    except ValueError:
        return None
    return path if path.is_file() else None


def _agent4_new_source_chain_matches(
    run_dir: Path,
    bundle: ValidationExecutionBundle,
    manifest: dict[str, Any],
) -> bool | None:
    raw_artifacts = manifest.get("source_agent3_artifacts")
    if not isinstance(raw_artifacts, list):
        return None
    artifacts = {
        item.get("tc_id"): item for item in raw_artifacts if isinstance(item, dict)
    }
    if len(artifacts) != len(raw_artifacts):
        return False
    if set(artifacts) != {item.test_id for item in bundle.candidate_results}:
        return False
    summary_hash = manifest.get("source_agent3_run_summary_sha256")
    summary_file = run_dir / "agent3_run_summary.json"
    if summary_hash is None and not summary_file.exists():
        # The public single-TC agent3 CLI writes root artifacts, not a run summary.
        # Do not accept a missing multi-candidate summary through this branch.
        if len(raw_artifacts) != 1:
            return False
        single = raw_artifacts[0]
        if (
            single.get("agent3_manifest_file") != "agent3_manifest.json"
            or single.get("agent3_trial_file") != "agent3_trial.json"
            or single.get("agent3_manifest_sha256") != manifest.get("source_agent3_manifest_sha256")
            or single.get("agent3_trial_sha256") != manifest.get("source_agent3_trial_sha256")
        ):
            return False
    elif (
        not isinstance(summary_hash, str)
        or not summary_file.is_file()
        or _sha256_file(summary_file) != summary_hash
    ):
        return False
    for result in bundle.candidate_results:
        item = artifacts[result.test_id]
        agent3_manifest = _safe_run_file(
            run_dir, item.get("agent3_manifest_file")
        )
        agent3_trial = _safe_run_file(run_dir, item.get("agent3_trial_file"))
        if (
            agent3_manifest is None
            or agent3_trial is None
            or _sha256_file(agent3_manifest) != item.get("agent3_manifest_sha256")
            or _sha256_file(agent3_trial) != item.get("agent3_trial_sha256")
            or item.get("candidate_reused") != result.reused
            or item.get("validation_candidate_sha256") != result.test_sha256
            or not _agent4_candidate_artifact_matches(run_dir, result)
        ):
            return False
        validation_trial = _safe_run_file(
            run_dir, item.get("validation_candidate_trial_file")
        )
        validation_trial_hash = item.get("validation_candidate_trial_sha256")
        if result.reused:
            if item.get("validation_candidate_trial_file") is not None or validation_trial_hash is not None:
                return False
        elif (
            validation_trial is None
            or not isinstance(validation_trial_hash, str)
            or _sha256_file(validation_trial) != validation_trial_hash
        ):
            return False
    return True


def _agent4_regression_source_chain_matches(
    run_dir: Path,
    bundle: ValidationExecutionBundle,
    manifest: dict[str, Any],
) -> bool:
    baseline_hash = manifest.get("baseline_test_sha256")
    if (
        not isinstance(baseline_hash, str)
        or bundle.environment_precheck.test_sha256 != baseline_hash
    ):
        return False

    raw_approved = manifest.get("approved_regression_assets", [])
    if not isinstance(raw_approved, list):
        return False
    approved_by_id: dict[str, dict[str, Any]] = {}
    for item in raw_approved:
        if not isinstance(item, dict) or not isinstance(item.get("tc_id"), str):
            return False
        tc_id = item["tc_id"]
        if tc_id in approved_by_id:
            return False
        approved_by_id[tc_id] = item

    regression_ids = {result.test_id for result in bundle.regression_results}
    if not set(approved_by_id).issubset(regression_ids):
        return False
    for result in bundle.regression_results:
        approved = approved_by_id.get(result.test_id)
        if approved is None:
            if result.test_sha256 != baseline_hash:
                return False
            continue
        if (
            approved.get("automation_file") != result.test_file
            or approved.get("automation_sha256") != result.test_sha256
        ):
            return False

    catalog_hash = manifest.get("approved_regression_catalog_sha256")
    if approved_by_id and not isinstance(catalog_hash, str):
        return False
    if catalog_hash is not None:
        catalog_file = run_dir / "approved_regression_catalog.json"
        if (
            not isinstance(catalog_hash, str)
            or not catalog_file.is_file()
            or _sha256_file(catalog_file) != catalog_hash
        ):
            return False
        try:
            snapshot_by_id = {
                item.tc_id: item
                for item in _catalog_from_snapshot(
                    _read_json_payload(catalog_file)
                )
                if item.source == "APPROVED"
            }
        except (TypeError, ValueError, ValidationError):
            return False
        for tc_id, approved in approved_by_id.items():
            snapshot = snapshot_by_id.get(tc_id)
            if (
                snapshot is None
                or snapshot.automation_file != approved.get("automation_file")
                or snapshot.automation_sha256
                != approved.get("automation_sha256")
            ):
                return False
    return True


_HUMAN_REVIEW_DOCUMENT = "사람_최종_검토.md"
_HUMAN_REVIEW_MANIFEST = "사람_최종_검토_manifest.json"


def _markdown_text(value: Any) -> str:
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()


def _execution_failure_observations(
    run_dir: Path, result: NeutralExecutionResult
) -> dict[str, list[str]]:
    """해시가 일치하는 로그의 실제 오류 행만 읽습니다(소스 코드·주석은 제외)."""
    observations: dict[str, list[str]] = {}
    for relative_name in (result.stdout_file, result.stderr_file):
        if not relative_name:
            continue
        candidate = (run_dir / relative_name).resolve()
        try:
            candidate.relative_to(run_dir.resolve())
        except ValueError:
            continue
        if (
            not candidate.is_file()
            or relative_name not in result.evidence_files
            or _sha256_file(candidate) != result.evidence_sha256.get(relative_name)
        ):
            continue
        text = candidate.read_text(encoding="utf-8", errors="replace")
        for marker, detail in re.findall(
            r"^[ \t]*(?:E[ \t]+)?(?:AssertionError:[ \t]*)?"
            r"(PRODUCT_MISMATCH|RESTORE_MISMATCH|PRECONDITION_NOT_MET|RESTORE_STATUS):[ \t]*([^\r\n]+)$",
            text,
            flags=re.MULTILINE,
        ):
            details = observations.setdefault(marker, [])
            if detail not in details:
                details.append(detail)
    return observations


def _assertion_observations(
    run_dir: Path, result: NeutralExecutionResult, run_id: str
) -> dict[str, list[dict[str, Any]]]:
    """ER별 QA_ASSERTION_OBSERVED 기록(해시가 일치하는 stdout, 같은 Run·TC만)."""
    observed: dict[str, list[dict[str, Any]]] = {}
    relative_name = result.stdout_file
    if not relative_name:
        return observed
    candidate = (run_dir / relative_name).resolve()
    try:
        candidate.relative_to(run_dir.resolve())
    except ValueError:
        return observed
    if (
        not candidate.is_file()
        or relative_name not in result.evidence_files
        or _sha256_file(candidate) != result.evidence_sha256.get(relative_name)
    ):
        return observed
    text = candidate.read_text(encoding="utf-8", errors="replace")
    for line in re.findall(r"^QA_ASSERTION_OBSERVED: (\{[^\r\n]*\})$", text, flags=re.MULTILINE):
        try:
            item = json.loads(line)
        except ValueError:
            continue
        assertion = item.get("assertion") if isinstance(item, dict) else None
        if (
            not isinstance(assertion, dict)
            or item.get("run_id") != run_id
            or item.get("tc_id") != result.test_id
            or not isinstance(item.get("matched"), bool)
            or not isinstance(assertion.get("result_id"), str)
        ):
            continue
        observed.setdefault(assertion["result_id"], []).append(item)
    return observed


def _observed_value_text(actual: Any) -> str:
    """사람이 읽는 관찰값 표기. 19.0과 19는 같은 값으로, 값 하나뿐인 기록은 값만 보입니다."""

    def plain(value: Any) -> str:
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            return str(value)
        return json.dumps(value, ensure_ascii=False)

    if isinstance(actual, dict) and actual:
        if len(actual) == 1:
            return plain(next(iter(actual.values())))
        return ", ".join(f"{key} {plain(value)}" for key, value in actual.items())
    return plain(actual)


def _expected_result_summary(
    expected_ids: list[str],
    observed: dict[str, list[dict[str, Any]]],
    mismatch_result_ids: set[str],
) -> list[str]:
    """실패한 TC 안에서 ER별 관찰 기록을 통과/불일치/미확인으로 나눕니다."""
    lines = []
    for result_id in expected_ids:
        records = observed.get(result_id, [])
        verdicts = {record["matched"] for record in records}
        actual = ", ".join(
            dict.fromkeys(_markdown_text(_observed_value_text(record.get("actual")))[:80] for record in records)
        )
        if verdicts == {True}:
            lines.append(f"- `{result_id}`: 관찰 기록상 통과 (관찰값 {actual})")
        elif verdicts == {False}:
            lines.append(f"- `{result_id}`: 관찰 기록상 불일치 (관찰값 {actual})")
        elif verdicts:
            lines.append(f"- `{result_id}`: 관찰 기록이 서로 다릅니다 (관찰값 {actual}). 원본 실행 증거를 확인해 주세요.")
        elif result_id not in mismatch_result_ids:
            lines.append(
                f"- `{result_id}`: 이 요약에서 개별 판정이 확인되지 않습니다. 원본 실행 증거를 확인해 주세요."
            )
    return lines


def _human_review_observation(
    run_dir: Path, result: NeutralExecutionResult | None
) -> str:
    if result is None:
        return "실행 결과 상세가 연결되지 않았습니다."
    observations = _execution_failure_observations(run_dir, result)
    parts = [
        f"{label}: {_markdown_text(' | '.join(observations[marker])[:2000])}"
        for marker, label in (("PRODUCT_MISMATCH", "제품 불일치 관찰"), ("RESTORE_MISMATCH", "복원 실패"), ("PRECONDITION_NOT_MET", "사전조건 불충족·본 시험 미실행"))
        if marker in observations
    ]
    restore_labels = {"RESTORED": "시험 전 상태로 복원·비교 완료", "UNCHANGED": "상태 유지 확인·복원 조작 생략",
                      "NOT_REQUIRED": "조회 TC·복원 불필요", "NOT_STARTED": "상태 변경 동작 전 중단",
                      "FAILED": "복원 실패·해당 실행 환경 사용 종료"}
    statuses = observations.get("RESTORE_STATUS", [])
    if statuses:
        # A later cleanup error wins over an earlier successful observation.
        selected = "FAILED" if "FAILED" in statuses else statuses[-1]
        if selected in restore_labels:
            if not parts:
                parts.append(_markdown_text(result.raw_message or result.source_outcome))
            parts.append("복원 결과: " + restore_labels[selected])
    if parts:
        return " / ".join(parts)
    return _markdown_text(result.raw_message or result.source_outcome)


REVIEW_WARNING_MARKER = " 경고(진행, 사람 확인 권장): "
REVIEW_LANGUAGE_MARKER = " 검토 이유에 한자·일본 문자(사람 확인 권장): "


def _review_warning_lines(run_dir: Path) -> list[str]:
    """Review-AI warnings that did not stop the Run (2026-10-17 tiers), shown to the person."""
    rows = []
    for name, stage in (("checkpoint1.json", "분석(Agent 1)"), ("checkpoint2.json", "시험 설계(Agent 2)")):
        try:
            checks = json.loads((run_dir / name).read_text(encoding="utf-8")).get("checks", [])
        except (OSError, ValueError, AttributeError):
            continue
        for check in checks:
            message = check.get("message") or "" if isinstance(check, dict) else ""
            # 2026-10-25 review: CP1-011 starts its message with the marker (no leading space),
            # so match the marker text itself. Review-reason language notes are shown as well.
            marker = REVIEW_WARNING_MARKER.strip() + " "
            language = message.split(REVIEW_LANGUAGE_MARKER, 1)
            if len(language) == 2:
                rows.append((stage, "검토 이유에 한자·일본 문자: " + language[1].strip()))
                message = language[0]
            if marker not in message:
                continue
            tail = message.split(marker, 1)[1].split(" 계약 인용 위치 보정(원본 응답 보존): ", 1)[0]
            rows += [(stage, item) for item in re.split(r"; (?=\S+: \[경고\])", tail) if item.strip()]
    lines = ["## 2-1. 검토 AI 경고 (진행했지만 사람 확인 권장)", ""]
    if not rows:
        return lines + ["검토 AI가 남긴 경고는 없습니다.", ""]
    lines += ["| 단계 | 경고 |", "|---|---|"]
    lines += [f"| {stage} | {_markdown_text(item)} |" for stage, item in rows]
    return lines + [""]


def _human_review_markdown(
    run_dir: Path,
    bundle: ValidationExecutionBundle,
    report: FinalReport,
    design: Agent2TestDesign | None,
) -> str:
    results_by_id = {
        result.test_id: result for result in _validation_results(bundle)
    }
    cases, existing_by_id = _run_test_case_catalog(
        run_dir, design.model_dump(mode="json") if design is not None else {}
    )
    category_labels = {
        Agent4FindingCategory.PRODUCT_MISMATCH_CANDIDATE: "제품 동작 불일치 후보",
        Agent4FindingCategory.AUTOMATION_EXECUTION_ISSUE: "자동화 실행 문제",
        Agent4FindingCategory.ENVIRONMENT_ISSUE: "실행 환경 문제",
        Agent4FindingCategory.INSUFFICIENT_EVIDENCE: "판정 근거 부족",
        Agent4FindingCategory.NOT_EXECUTED: "미실행",
    }
    lines = [
        "# 사람 최종 검토서",
        "",
        "> 이 문서는 자동 판정을 사람이 최종 확정하기 위한 양식입니다. `제품 동작 불일치 후보`는 제품 결함 확정이 아닙니다.",
        "> 아래 작성란을 사람이 채우면 Manifest의 문서 SHA-256과 달라지는 것이 정상입니다. Manifest 해시는 자동 생성 원본을 식별하며, 사람이 작성한 문서는 `--refresh`가 덮어쓰지 않습니다.",
        "",
        "## 1. 전체 결론 작성란",
        "",
        "- [ ] 변경 승인",
        "- [ ] 제품 수정 후 재검증",
        "- [ ] 요구사항 보완 후 새 Run 실행",
        "- [ ] 자동화 또는 환경 보완 후 재실행",
        "- [ ] 이번 변경 보류",
        "",
        "- 검토자: ____________________",
        "- 검토일: ____________________",
        "- 최종 결론과 근거: ____________________",
        "- 후속 조치 담당자·기한: ____________________",
        "",
        "## 2. 자동 실행 요약",
        "",
        "| 항목 | 결과 |",
        "|---|---|",
        f"| Run ID | `{_markdown_text(report.run_id)}` |",
        f"| Checkpoint 4 | `{report.checkpoint_status.value}` |",
        f"| 자동 권고 | `{report.recommendation.value}` |",
        f"| 검증 범위 | {_markdown_text(verification_scope_summary(report.model_dump(mode='json', by_alias=True)))} |",
        f"| 전체 실행 결과 | {report.total_results}건 |",
        f"| 제품 결과 | {report.product_result_count}건 |",
        f"| 환경 점검 | {report.environment_result_count}건 |",
        f"| 실행 결과 검토 항목 | {len(report.findings)}건 |",
        f"| SRS 개정 제안 | {len(report.srs_revision_proposals)}건 · 등록 여부와 별도로 원문 검토 |",
        f"| 추가 확인 사항 | {len(report.final_review_notes)}건 |",
        f"| 정보 부족으로 제외 | {len(report.excluded_information_gaps)}건 |",
        "| 공식 SRS·TC 승인 | 자동 실행 판정과 별개 · 현재 등록 상태는 승인 화면에서 확인 |",
        "",
        *_review_warning_lines(run_dir),
        "## 3. 항목별 사람 판정",
        "",
    ]
    if not report.findings:
        lines.extend(["실행 결과에서 별도로 분류된 검토 항목은 없습니다. SRS 개정·TC 등록 승인이나 정보 부족이 모두 해결됐다는 뜻은 아닙니다.", ""])
    for index, finding in enumerate(report.findings, start=1):
        result = results_by_id.get(finding.test_id or "")
        test_case = cases.get(finding.test_id or "")
        existing = existing_by_id.get(finding.test_id or "")
        requirements = finding.requirement_ids or (
            result.requirement_ids if result is not None else []
        )
        lines.extend(
            [
                f"### 3.{index} {category_labels[finding.category]} — `{_markdown_text(finding.finding_id)}`",
                "",
                "| 구분 | 내용 |",
                "|---|---|",
                f"| 관련 TC | `{_markdown_text(finding.test_id or '연결 없음')}` |",
                f"| TC 제목 | {_markdown_text(test_case.get('title', '제목 정보 없음') if test_case else existing.covered_behaviors[0] if existing and existing.covered_behaviors else '기존 회귀 또는 제목 정보 없음')} |",
                f"| 관련 Requirement | {', '.join(f'`{item}`' for item in requirements) or '없음'} |",
                f"| 실행 상태 | `{result.status.value if result is not None else finding.status.value if finding.status else '없음'}` |",
                f"| 자동 분류 근거 | {_markdown_text(finding.rationale)} |",
                "",
            ]
        )
        if test_case:
            for key, title in (("preconditions", "사전조건"), ("steps", "시험 절차"), ("restore_steps", "시험 후 복원")):
                lines.extend([f"#### {title}", ""])
                folded = key == "restore_steps" and len(test_case.get(key, [])) > 3
                if folded:
                    lines.extend([
                        f"시험이 끝나면 준비 전 상태로 되돌리고 확인합니다. 전체 {len(test_case[key])}줄은 아래를 펼치면 보입니다.",
                        "", "<details><summary>복원 절차 전체 보기</summary>", "",
                    ])
                lines.extend(f"- {_markdown_text(line)}" for line in test_case.get(key, []))
                if folded:
                    lines.extend(["", "</details>"])
                if not test_case.get(key):
                    lines.append("- 저장된 TC에 별도 항목이 없습니다.")
                lines.append("")
        lines.extend(["#### 기대 결과", ""])
        if test_case is not None:
            for expected in test_case.get("expected_results", []):
                timing = (
                    f" — 확인 시점: {_markdown_text(expected['verify_after_step'])}"
                    if expected.get("verify_after_step")
                    else ""
                )
                lines.append(
                    f"- `{expected['result_id']}` {_markdown_text(expected['statement'])}{timing}"
                )
        elif existing is not None:
            lines.extend(
                f"- {_markdown_text(behavior)}" for behavior in existing.covered_behaviors
            )
        else:
            lines.append("- 구조화된 기대 결과가 연결되지 않았습니다.")
        observation_detail = _human_review_observation(run_dir, result)
        lines.extend(
            [
                "",
                "#### 실제 관찰",
                "",
                f"- {observation_detail}",
            ]
        )
        if "enabled=True" in observation_detail:
            lines.append(
                "- `enabled=True`는 비활성화 기대와 달리 버튼이 실제로 활성 상태였음을 뜻합니다."
            )
        if (
            test_case is not None
            and result is not None
            and result.status == NeutralExecutionStatus.ASSERTION_FAILED
        ):
            mismatch_result_ids = set(re.findall(r"ER-\d{3}", observation_detail))
            observed = _assertion_observations(run_dir, result, report.run_id)
            if observed:
                lines.extend(["", "#### 기대 결과별 관찰 (QA_ASSERTION_OBSERVED)", ""])
            lines.extend(_expected_result_summary(
                [expected["result_id"] for expected in test_case.get("expected_results", [])],
                observed,
                mismatch_result_ids,
            ))
        lines.extend(["", "#### 실행 증거", ""])
        evidence_files = finding.evidence_files or (
            result.evidence_files if result is not None else []
        )
        if evidence_files:
            lines.extend(
                f"- [{_markdown_text(Path(item).name)}]({_markdown_text(item)})"
                for item in evidence_files
            )
        else:
            lines.append("- 연결된 증거 파일이 없습니다.")
        lines.extend(
            [
                "",
                "#### 사람 판정",
                "",
                "- [ ] 요구사항이 맞으며 제품 구현 수정이 필요함",
                "- [ ] 제품 동작이 맞으며 요구사항 수정 또는 명확화가 필요함",
                "- [ ] 자동화 계획·코드·Selector를 재검토해야 함",
                "- [ ] 실행 환경을 보완해 다시 실행해야 함",
                "- [ ] 현재 근거로 종결 가능함",
                "",
                "- 선택 근거: ____________________",
                "- 후속 조치: ____________________",
                "- 재검증 필요 여부·조건: ____________________",
                "",
            ]
        )
    lines.extend(["## 4. 기준 SRS 개정 승인", ""])
    if report.srs_revision_proposals:
        lines.extend(
            [
                "> 아래 문구는 Agent 2의 제안이며 자동으로 SRS에 반영되지 않습니다. 현재 문구와 제안 문구를 검토한 뒤 공식 자산 승인 화면에서 SRS 개정 포함 여부를 사람이 결정합니다.",
                "",
            ]
        )
        for proposal in report.srs_revision_proposals:
            lines.extend(
                [
                    f"### `{_markdown_text(proposal.proposal_id)}` · `{_markdown_text(proposal.requirement_id)}`",
                    "",
                    f"- 현재 인수 기준: {_markdown_text(proposal.current_acceptance_criteria)}",
                    f"- 제안 인수 기준: {_markdown_text(proposal.proposed_acceptance_criteria)}",
                    f"- 근거 Condition: {', '.join(f'`{item}`' for item in proposal.source_condition_ids)}",
                    f"- 개정 이유: {_markdown_text(proposal.reason)}",
                    "- [ ] 이 인수 기준 개정을 승인함",
                    "- 검토 메모: ____________________",
                    "",
                ]
            )
    else:
        lines.extend(["SRS 개정 제안이 없습니다.", ""])
    lines.extend(["## 5. 추가 확인 사항", ""])
    if report.final_review_notes:
        lines.extend(f"- {_markdown_text(item)}" for item in report.final_review_notes)
    else:
        lines.append("- 없음")
    lines.extend(["", "## 6. 실행에서 제외된 항목", ""])
    if report.excluded_information_gaps:
        lines.append("### 정보 부족으로 제외")
        lines.append("")
        lines.extend(
            f"- {_markdown_text(item)}" for item in report.excluded_information_gaps
        )
        lines.append("")
    if report.automation_exclusions:
        lines.append("### 자동화 지원 범위로 실행하지 못한 TC")
        lines.append("")
        lines.extend(
            f"- `{item.tc_id}` {_markdown_text(item.reason)}"
            for item in report.automation_exclusions
        )
        lines.append("")
    if not report.excluded_information_gaps and not report.automation_exclusions:
        lines.extend(["정보 부족 또는 자동화 한계로 제외된 TC가 없습니다.", ""])
    lines.extend(
        [
            "## 7. 범위 경계",
            "",
            *(f"- {_markdown_text(item)}" for item in report.excluded_scope),
            "",
            "## 8. 원본 무결성 참조",
            "",
            f"- `final_report.json` SHA-256: `{_sha256_file(run_dir / 'final_report.json')}`",
            f"- `validation_execution.json` SHA-256: `{_sha256_file(run_dir / 'validation_execution.json')}`",
            "",
        ]
    )
    return "\n".join(lines)


def _write_human_review_document(
    run_dir: Path,
    bundle: ValidationExecutionBundle,
    report: FinalReport,
    design: Agent2TestDesign | None,
    *,
    refresh: bool = False,
) -> tuple[Path, Path]:
    document_file = run_dir / _HUMAN_REVIEW_DOCUMENT
    manifest_file = run_dir / _HUMAN_REVIEW_MANIFEST
    document = _human_review_markdown(run_dir, bundle, report, design)
    document_changed = (
        document_file.exists()
        and document_file.read_text(encoding="utf-8") != document
    )
    if document_changed and not refresh:
        raise ValueError(
            "기존 사람 최종 검토 문서와 현재 생성 결과가 다릅니다. "
            "검증된 자동 생성 문서를 갱신하려면 --refresh를 사용하세요."
        )
    if document_changed and refresh:
        if not manifest_file.is_file():
            raise ValueError("기존 사람 최종 검토 문서의 Manifest가 없어 안전하게 갱신할 수 없습니다.")
        previous_manifest = _read_json_payload(manifest_file)
        if (
            previous_manifest.get("document_sha256") != _sha256_file(document_file)
            or previous_manifest.get("final_report_sha256")
            != _sha256_file(run_dir / "final_report.json")
        ):
            raise ValueError("기존 사람 최종 검토 문서 또는 원본 보고 해시가 달라 갱신을 차단했습니다.")
    if not document_file.exists() or document_changed:
        document_file.write_text(document, encoding="utf-8", newline="\n")
    manifest_payload = {
        "contract_version": "1.0",
        "run_id": report.run_id,
        "stage": "HUMAN_FINAL_REVIEW_DOCUMENT",
        "document_file": document_file.name,
        "document_sha256": _sha256_file(document_file),
        "final_report_sha256": _sha256_file(run_dir / "final_report.json"),
        "validation_execution_sha256": _sha256_file(
            run_dir / "validation_execution.json"
        ),
        "created_at": report.created_at,
    }
    if manifest_file.exists():
        existing_manifest = _read_json_payload(manifest_file)
        if existing_manifest != manifest_payload:
            if not refresh:
                raise ValueError("기존 사람 최종 검토 Manifest와 현재 검증 결과가 다릅니다.")
            _write_json(manifest_file, manifest_payload)
    else:
        _write_json(manifest_file, manifest_payload)
    return document_file, manifest_file


def _verify_final_report_sources(run_dir: Path, run_id: str) -> None:
    """Recheck immutable inputs before consuming an already-produced report."""
    report = _read_json_model(run_dir / "final_report.json", FinalReport)
    analysis = _read_json_model(run_dir / "agent4_analysis.json", Agent4Analysis)
    checkpoint = _read_json_model(run_dir / "checkpoint4.json", Checkpoint4Result)
    bundle = _read_json_model(run_dir / "validation_execution.json", ValidationExecutionBundle)
    manifest = _read_json_payload(run_dir / "validation_manifest.json")
    execution_hash = _sha256_file(run_dir / "validation_execution.json")
    if not (
        run_id == report.run_id == analysis.run_id == bundle.run_id == manifest.get("run_id")
        and report.analysis_sha256 == _sha256_file(run_dir / "agent4_analysis.json")
        and report.checkpoint4_sha256 == _sha256_file(run_dir / "checkpoint4.json")
        and analysis.validation_execution_sha256 == execution_hash == manifest.get("validation_execution_sha256")
        and report.checkpoint_status == checkpoint.status
    ):
        raise ValueError("최종 보고와 실행 원본의 무결성이 일치하지 않습니다.")
    for field in (set(FinalReport.model_fields) & set(Agent4Analysis.model_fields)) - {"created_at", "contract_version", "stage"}:
        if getattr(report, field) != getattr(analysis, field):
            raise ValueError(f"최종 보고가 Agent 4 분석과 다릅니다: {field}")
    summary_hash = manifest.get("source_agent3_run_summary_sha256")
    if summary_hash is not None:
        _verify_sha256(run_dir / "agent3_run_summary.json", summary_hash, "Agent 3 요약")
    if checkpoint.status == CheckStatus.PASS:
        if (_agent4_new_source_chain_matches(run_dir, bundle, manifest) is False
                or not _agent4_regression_source_chain_matches(run_dir, bundle, manifest)
                or _agent4_evidence_issues(run_dir, _validation_results(bundle))):
            raise ValueError("최종 보고의 후보·회귀·실행 증거 연결이 변경됐습니다.")
    agent2_manifest_file = run_dir / "agent2_manifest.json"
    if agent2_manifest_file.is_file() or (run_dir / "run_manifest.json").exists():
        _load_verified_agent2_run(run_dir, run_id)


def run_human_review_document(args: argparse.Namespace) -> int:
    """Create an idempotent, human-readable decision form from verified results."""
    run_dir = _resolve_run_dir(Path(args.runs_root), args.run_id)
    _verify_final_report_sources(run_dir, args.run_id)
    report = _read_json_model(run_dir / "final_report.json", FinalReport)
    checkpoint = _read_json_model(run_dir / "checkpoint4.json", Checkpoint4Result)
    analysis_file = run_dir / "agent4_analysis.json"
    if (
        report.run_id != args.run_id
        or report.analysis_sha256 != _sha256_file(analysis_file)
        or report.checkpoint4_sha256 != _sha256_file(run_dir / "checkpoint4.json")
        or checkpoint.status != report.checkpoint_status
    ):
        raise ValueError("Checkpoint 4 또는 최종 보고 무결성이 일치하지 않습니다.")
    bundle = _read_json_model(
        run_dir / "validation_execution.json", ValidationExecutionBundle
    )
    design_file = run_dir / "agent2_test_design.json"
    design = (
        _read_json_model(design_file, Agent2TestDesign)
        if design_file.is_file()
        else None
    )
    document_file, manifest_file = _write_human_review_document(
        run_dir,
        bundle,
        report,
        design,
        refresh=getattr(args, "refresh", False),
    )
    print(f"사람 최종 검토 문서: {document_file.relative_to(run_dir).as_posix()}")
    print(f"문서 무결성 증거: {manifest_file.relative_to(run_dir).as_posix()}")
    return 0


def _slack_report_payload(report: FinalReport, run_dir: Path | None = None) -> dict[str, Any]:
    """Readable summary; TC expectations are not fabricated observation values."""
    def safe(value):
        return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def readable(value):
        # Display only: preserve negation, numbers, timing and unknown terms.
        labels = {"OPERATION": "운전", "STOP": "정지"}
        text = re.sub(r"(?<![A-Za-z0-9_-])(OPERATION|STOP)(?![A-Za-z0-9_-])",
                      lambda match: labels[match.group()], str(value))
        return safe(text.replace("내부 status", "내부 전원 상태").replace("정지으로", "정지로"))

    verdict = {"PASS": "✅ 이번 시험 통과", "HUMAN_REVIEW": "⚠️ 결과 검토 필요",
               "HOLD": "⏸️ 시험 보류", "BLOCKED": "⛔ 진행 중단"}.get(report.recommendation.value, "결과 확인 필요")
    blocks = [{"type": "header", "text": {"type": "plain_text", "text": verdict}}]
    def section(title, body):
        # Slack allows 3,000 characters per section: continue in the next one, never drop a result.
        parts = [""]
        for line in body.split("\n"):
            line = line if len(line) <= 1000 else line[:950] + "… (전체 글은 최종 보고서)"
            if parts[-1] and len(parts[-1]) + len(line) > 2700:
                parts.append("")
            parts[-1] += ("\n" if parts[-1] else "") + line
        for number, part in enumerate(parts, 1):
            heading = title if number == 1 else f"{title} (이어서 {number})"
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*{heading}*\n{part}"}})

    rows = build_run_test_rows(run_dir) if run_dir else []
    products = [r for r in rows if r["source"] != "환경 점검" and not r["tc_id"].startswith("TC-PIPE-")]
    section("시험 내용", "\n".join("• " + readable(r["title"]) for r in products) or "제품 시험 상세는 최종 보고서를 확인하세요.")
    labels = {"PASSED": "✅ 통과", "ASSERTION_FAILED": "❌ 기대결과 불일치",
              "EXECUTION_ERROR": "🔧 실행 오류", "TIMEOUT": "⏱️ 시간 초과",
              "SKIPPED": "⏭️ 건너뜀", "NOT_EXECUTED": "⏸️ 미실행", "MANUAL_REVIEW": "👤 수동 확인"}
    # Results that need a person come first; with many TCs a pass takes one line.
    products.sort(key=lambda row: row["status"] == "PASSED")
    brief = len(products) > 3
    lines = []
    if brief:
        passed = sum(row["status"] == "PASSED" for row in products)
        lines.append(f"TC {len(products)}건 중 통과 {passed}건, 확인 필요 {len(products) - passed}건")
    for row in products:
        exclusion = next((e for e in report.automation_exclusions if e.tc_id == row["tc_id"]), None)
        review_failed = row["status"] == "NOT_EXECUTED" and exclusion is not None and exclusion.candidate_status.value == "REVISION_REQUIRED"
        label = "⏸️ 검토 실패로 시험 미실행 — 제품 PASS/FAIL 판정 없음" if review_failed else labels.get(row["status"], "확인 필요")
        if brief and row["status"] == "PASSED":
            lines.append(f"{safe(row['tc_id'])} · {label} · {readable(row['title'])[:120]} (기준 {len(row['expected_results'])}개)")
        else:
            lines.append(safe(row["tc_id"]) + " · " + label)
        if row["expected_results"] and not (brief and row["status"] == "PASSED"):
            lines.append("확인한 기준:" if row["status"] == "PASSED" else "확인할 기준:")
            lines.extend("  • " + readable(s) for s in row["expected_results"])
        if row["status"] != "PASSED":
            # Raw exception text may contain local paths; keep it in local evidence.
            reason = next((f.rationale for f in report.findings if f.test_id == row["tc_id"]), None)
            reason = reason or next((e.reason for e in report.automation_exclusions if e.tc_id == row["tc_id"]), None)
            lines.append("  • 사유: " + safe(reason or "최종 보고서의 실행 증거 확인 필요"))
        elif not brief:
            lines.append("  • 위 기준 모두 통과 · 상세 관찰값은 실행 기록 참고")
        # Only claim restoration when the saved execution log explicitly records it.
        logs = []
        if run_dir:
            for name in row["evidence_files"]:
                path = _safe_run_file(run_dir, name)
                if path and name.endswith("stdout.txt"):
                    logs.extend((run_dir / name).read_text(encoding="utf-8", errors="replace").splitlines())
        if "RESTORE_STATUS: FAILED" in logs:
            lines.append("  • ⚠️ 복원 실패 기록 — 후속 시험 전 확인 필요")
        elif "RESTORE_STATUS: RESTORED" in logs and any(s.startswith("RESTORE_CONFIRMATIONS_VERIFIED:") for s in logs):
            lines.append("  • ✅ 원래 상태 복원·확인 기록 있음")
    section("확인 결과", "\n".join(lines) or "제품 시험 결과 없음 — 환경 점검 통과와 구분합니다.")
    blocks.append({"type": "divider"})
    counts = report.status_counts
    section("실행 요약", f"제품 시험 결과 {report.product_result_count}건 · 환경 점검 {report.environment_result_count}건\n"
            + "전체 집계: " + " · ".join(f"{label} {counts.get(status, 0)}건" for status, label in
              [(NeutralExecutionStatus.PASSED, "통과"), (NeutralExecutionStatus.ASSERTION_FAILED, "불일치"),
               (NeutralExecutionStatus.EXECUTION_ERROR, "오류"), (NeutralExecutionStatus.TIMEOUT, "시간 초과"),
               (NeutralExecutionStatus.SKIPPED, "건너뜀")])
            + "\n" + safe(verification_scope_summary(report.model_dump(mode="json", by_alias=True))))
    issues = [f"• {safe(f.test_id or '실행 전체')}: {safe(f.rationale)}" for f in report.findings]
    issues += [f"• {safe(e.tc_id)} 미실행: {safe(e.reason)}" for e in report.automation_exclusions]
    data = report.model_dump(mode="json", by_alias=True)
    issues += ["• 정보 부족: " + safe(x) for x in data.get("제외된_정보_부족", [])]
    issues += ["• 추가 확인: " + safe(x) for x in data.get("최종_확인_사항", [])]
    if issues:
        section("확인이 필요한 내용", "\n".join(issues))
    next_step = ("결과를 검토하고 공식 TC 등록 여부를 결정하세요." if report.recommendation.value == "PASS"
                 else "위 사유와 실행 증거를 검토하고, 필요한 보완 또는 재시험을 결정하세요.")
    proposals = data.get("SRS_개정_제안", [])
    next_step += f"\nSRS 개정 제안 {len(proposals)}건 — 원문과 비교 후 별도로 승인하세요." if proposals else "\n이번 보고의 SRS 개정 제안은 없습니다."
    section("다음 단계", next_step + "\n자동 시험 결과는 공식 승인이나 제품 전체 출시 판정이 아닙니다.")
    blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "Run ID: " + safe(report.run_id)}]})
    return {"text": verdict + " · " + report.run_id, "blocks": blocks}
def _run_test_case_catalog(run_dir: Path, design: dict, *, approved_assets_root: Path = DEFAULT_APPROVED_ASSETS_ROOT):
    """Shared TC detail source for UI, Notion and the human review document."""
    cases = {item["tc_id"]: item for item in design.get("test_cases", [])}
    snapshot_path = run_dir / "approved_regression_catalog.json"
    snapshot = _read_json_payload(snapshot_path) if snapshot_path.is_file() else {}
    catalog = _catalog_from_snapshot(snapshot)
    cases.update(_baseline_cases_from_snapshot(snapshot))
    saved_cases = {item["tc_id"]: item.get("test_case_json") for item in snapshot.get("approved_assets", [])}
    specs = {item.tc_id: item for item in (*catalog, ENVIRONMENT_PRECHECK)}
    approved_root = approved_assets_root.resolve()
    for spec in catalog:
        if spec.source != "APPROVED" or not spec.test_case_file:
            continue
        saved = saved_cases.get(spec.tc_id)
        if isinstance(saved, str):
            if hashlib.sha256(saved.encode("utf-8")).hexdigest() == spec.test_case_sha256:
                cases[spec.tc_id] = json.loads(saved).get("test_case", {})
            continue  # Never replace a damaged snapshot with unrelated current data.
        path = (approved_root / spec.test_case_file).resolve()
        if (path.is_relative_to(approved_root.resolve()) and path.is_file()
                and _sha256_file(path) == spec.test_case_sha256):
            cases[spec.tc_id] = _read_json_payload(path).get("test_case", {})
    return cases, specs


def build_run_test_rows(run_dir: Path, *, approved_assets_root: Path = DEFAULT_APPROVED_ASSETS_ROOT) -> list[dict[str, Any]]:
    """저장된 Run의 설계·실행·분류를 합칩니다. 미실행을 통과로 추정하지 않습니다."""
    def read(name: str) -> dict[str, Any]:
        path = run_dir / name
        return _read_json_payload(path) if path.is_file() else {}

    design = read("agent2_test_design.json")
    bundle = read("validation_execution.json")
    report = read("final_report.json")
    summary = read("agent3_run_summary.json")
    cases, specs = _run_test_case_catalog(run_dir, design, approved_assets_root=approved_assets_root)
    results = {
        item["test_id"]: item for item in [
            *bundle.get("candidate_results", []),
            *([bundle["candidate_result"]] if not bundle.get("candidate_results") and bundle.get("candidate_result") else []),
            *([bundle["environment_precheck"]] if bundle.get("environment_precheck") else []),
            *bundle.get("regression_results", []),
        ]
    }
    exclusions = {
        item["tc_id"]: item for item in (
            bundle.get("자동화_제외_TC") or summary.get("자동화_제외_TC") or []
        )
    }
    findings = {item.get("test_id"): item for item in report.get("검토_항목", [])}
    labels = {
        "PRODUCT_MISMATCH_CANDIDATE": "제품 동작 불일치 후보",
        "AUTOMATION_EXECUTION_ISSUE": "자동화 실행 문제",
        "ENVIRONMENT_ISSUE": "실행 환경 문제",
        "INSUFFICIENT_EVIDENCE": "판정 근거 부족", "NOT_EXECUTED": "미실행",
    }
    types = {"NORMAL": "해피패스", "BOUNDARY": "엣지케이스", "EXCEPTION": "예외/결함", "STATE_CONSISTENCY": "상태 정합성"}
    selected = design.get("관련_기존_TC") or design.get("related_existing_tests") or []
    # H-3 (2026-10-17): candidates declared as the revision of an existing TC.
    revisions = {item["revised_by"]: item["tc_id"] for item in (
        design.get("기존_TC_수정") or design.get("existing_tc_revisions") or [])}
    ids = list(dict.fromkeys([
        *(["TC-ENV-000"] if "TC-ENV-000" in results else []),
        *[item["tc_id"] for item in design.get("test_cases", [])],
        *[item["tc_id"] for item in selected], *results, *exclusions,
    ]))
    rows = []
    for tc_id in ids:
        case, result, finding = cases.get(tc_id, {}), results.get(tc_id, {}), findings.get(tc_id, {})
        spec = specs.get(tc_id)
        excluded = exclusions.get(tc_id)
        manual = case.get("automation_candidate") is False and tc_id.startswith("TC-CAND-")
        status = result.get("status") or ("MANUAL_REVIEW" if manual else "NOT_EXECUTED")
        category = "사전 점검" if tc_id == "TC-ENV-000" else types.get(case.get("test_type"), "미분류")
        classification = labels.get(finding.get("category"), "")
        if not classification:
            classification = "정상 동작" if status == "PASSED" else "수동 확인 필요" if manual else "자동화 제외" if excluded else "분류 전" if result else "미실행"
        expected = [item["statement"] for item in case.get("expected_results", [])]
        if not expected and spec:
            expected = list(spec.covered_behaviors)
        rows.append({
            "tc_id": tc_id, "category": category,
            "title": case.get("title") or (spec.covered_behaviors[0] if spec and spec.covered_behaviors else tc_id),
            "status": status, "priority": case.get("priority") or "미지정",
            "classification": classification,
            "reason": (finding.get("rationale") or (excluded or {}).get("reason")
                       or (case.get("automation_reason") if manual else "") or result.get("raw_message") or ""),
            "preconditions": case.get("preconditions") or [], "steps": case.get("steps") or [],
            "expected_results": expected, "restore_steps": case.get("restore_steps") or [],
            "restoration_note": case.get("restoration_note"),
            "expected_result_details": [
                {key: item.get(key) for key in (
                    "result_id", "statement", "observation_layer", "observation_target", "verify_after_step"
                )}
                for item in case.get("expected_results", [])
            ],
            "requirement_ids": case.get("requirement_ids") or result.get("requirement_ids") or (list(spec.requirement_ids) if spec else []),
            "source": "환경 점검" if tc_id == "TC-ENV-000"
                      else f"{revisions[tc_id]} 고쳐 쓰기 후보(교체는 사람 승인)" if tc_id in revisions
                      else "신규·수정 후보" if tc_id.startswith("TC-CAND-") else "기존 TC",
            "executed_at": bundle.get("created_at") if result else None,
            "duration_ms": result.get("duration_ms"),
            "evidence_files": [name for name in result.get("evidence_files", []) if _safe_run_file(run_dir, name)],
        })
    return rows


def _notion_report_records(
    bundle: ValidationExecutionBundle, report: FinalReport, run_dir: Path | None = None
) -> list[dict[str, Any]]:
    findings_by_test = {
        item.test_id: item for item in report.findings if item.test_id is not None
    }
    rows = {item["tc_id"]: item for item in build_run_test_rows(run_dir)} if run_dir else {}
    records: list[dict[str, Any]] = []
    for result in _validation_results(bundle):
        finding = findings_by_test.get(result.test_id)
        records.append(
            {
                "run_id": report.run_id,
                "tc_id": result.test_id,
                "source": result.source.value,
                "requirement_ids": result.requirement_ids,
                "result": result.status.value,
                "finding_category": (
                    finding.category.value if finding is not None else "NONE"
                ),
                "recommendation": report.recommendation.value,
                "verification_scope_summary": verification_scope_summary(report.model_dump(mode="json", by_alias=True)),
                "evidence_complete": result.evidence_complete,
                "title": rows.get(result.test_id, {}).get("title", result.test_id),
                "test_category": rows.get(result.test_id, {}).get("category", "미분류"),
                "priority": rows.get(result.test_id, {}).get("priority", "미지정"),
                "tc_detail": {
                    key: rows.get(result.test_id, {}).get(key, []) for key in (
                        "preconditions", "steps", "expected_results", "expected_result_details", "restore_steps"
                    )
                } if run_dir and (run_dir / "agent2_manifest.json").is_file() else {},
            }
        )
    recorded_ids = {record["tc_id"] for record in records}
    for exclusion in report.automation_exclusions:
        if exclusion.tc_id in recorded_ids:
            continue  # Never overwrite an actual execution result with an exclusion.
        row = rows.get(exclusion.tc_id, {})
        review_failed = exclusion.candidate_status.value == "REVISION_REQUIRED"
        notice = "검토 실패로 시험 미실행 — 제품 PASS/FAIL 판정 없음" if review_failed else "자동화 제외로 시험 미실행 — 제품 PASS/FAIL 판정 없음"
        records.append({
            "run_id": report.run_id, "tc_id": exclusion.tc_id,
            "source": "AUTOMATION_EXCLUSION", "requirement_ids": [],
            "result": "NOT_EXECUTED", "finding_category": "NOT_EXECUTED",
            "recommendation": report.recommendation.value,
            "verification_scope_summary": verification_scope_summary(report.model_dump(mode="json", by_alias=True)),
            "execution_notice": notice, "reason": exclusion.reason,
            "evidence_complete": False, "title": row.get("title", exclusion.tc_id),
            "test_category": row.get("category", "미분류"), "priority": row.get("priority", "미지정"),
            "tc_detail": {key: row.get(key, []) for key in (
                "preconditions", "steps", "expected_results", "expected_result_details", "restore_steps")},
        })
        recorded_ids.add(exclusion.tc_id)
    return records


def _http_json_request(
    method: str,
    url: str,
    payload: dict[str, Any] | None,
    *,
    headers: dict[str, str] | None = None,
    timeout: int = 30,
) -> tuple[int, Any]:
    request_headers = {"Content-Type": "application/json", **(headers or {})}
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None,
        headers=request_headers,
        method=method,
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read().decode("utf-8", errors="replace")
        try:
            body: Any = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            body = raw
        return int(response.status), body


def _send_slack_report(payload: dict[str, Any]) -> ExternalDestinationResult:
    webhook_url = os.getenv("SLACK_WEBHOOK_URL", "").strip()
    if not webhook_url:
        return ExternalDestinationResult(
            destination="SLACK",
            status=ExternalDeliveryStatus.SKIPPED,
            detail="SLACK_WEBHOOK_URL 환경변수가 없어 전송하지 않았습니다.",
        )
    try:
        status, _ = _http_json_request("POST", webhook_url, payload, timeout=15)
        if not 200 <= status < 300:
            raise RuntimeError(f"HTTP {status}")
        return ExternalDestinationResult(
            destination="SLACK",
            status=ExternalDeliveryStatus.SENT,
            item_count=1,
            detail="검증된 최종 보고를 Slack으로 전송했습니다.",
        )
    except Exception as exc:
        return ExternalDestinationResult(
            destination="SLACK",
            status=ExternalDeliveryStatus.FAILED,
            detail=f"Slack 전송 실패: {type(exc).__name__}",
        )


def _notion_status_name(status: str) -> str:
    return {
        NeutralExecutionStatus.PASSED.value: "Pass",
        NeutralExecutionStatus.ASSERTION_FAILED.value: "Fail",
        NeutralExecutionStatus.EXECUTION_ERROR.value: "Blocker",
        NeutralExecutionStatus.TIMEOUT.value: "Blocker",
        NeutralExecutionStatus.SKIPPED.value: "Review Needed",
    }.get(status, "Review Needed")


def _notion_tc_blocks(record: dict[str, Any]) -> list[dict[str, Any]]:
    """Render saved design, never infer a missing observation point or actual result."""
    detail = record.get("tc_detail")
    if not isinstance(detail, dict):
        return []  # Historical summary-only caller.
    blocks: list[dict[str, Any]] = []

    def add(kind: str, text: str) -> None:
        # One short rich-text object per block; preserve long content in continuation blocks.
        # 900 code points also stay below 2,000 UTF-16 units for emoji-heavy text.
        for offset in range(0, len(text), 900):
            block_kind = kind if offset == 0 else "paragraph"
            blocks.append({"object": "block", "type": block_kind, block_kind: {
                "rich_text": [{"type": "text", "text": {"content": text[offset:offset + 900]}}]
            }})

    add("paragraph", "저장된 TC 설계입니다. 아래 기대결과는 실제 관찰값이 아닙니다. 실행 결과는 페이지 속성에서 확인하며, 통과가 공식 등록 승인을 뜻하지는 않습니다.")
    if record.get("execution_notice"):
        add("paragraph", record["execution_notice"])
        add("paragraph", "사유: " + str(record.get("reason") or "상세 검토 기록 확인 필요"))
    add("heading_3", "사전조건")
    for value in detail.get("preconditions") or ["상세 사전조건이 기록되어 있지 않습니다."]:
        add("bulleted_list_item", value)
    add("heading_3", "조작 순서 · 단계별 기대결과")
    steps = detail.get("steps") or []
    expected = detail.get("expected_result_details") or []
    matched: set[int] = set()
    normalize = lambda value: re.sub(r"\s+", "", value or "")
    normalized_steps = [normalize(step) for step in steps]
    for number, step in enumerate(steps, 1):
        add("paragraph", f"{number}. {step}")
        matches = [(index, item) for index, item in enumerate(expected)
                   if normalize(item.get("verify_after_step")) == normalize(step)
                   and normalized_steps.count(normalize(step)) == 1]
        for subnumber, (index, item) in enumerate(matches, 1):
            matched.add(index)
            target = item.get("observation_target")
            location = f"[{target}] " if target else ""
            add("bulleted_list_item", f"{number}-{subnumber}. {location}{item['statement']}")
    if not steps:
        add("paragraph", "상세 조작 순서가 기록되어 있지 않습니다.")
    unlinked = [item for index, item in enumerate(expected) if index not in matched]
    if unlinked or (not expected and detail.get("expected_results")):
        add("heading_3", "단계 연결이 확인되지 않은 기대결과")
        add("paragraph", "저장된 단계 연결이 없거나 일치하지 않아 특정 조작 뒤의 결과로 추정하지 않았습니다.")
        for item in unlinked:
            add("bulleted_list_item", item["statement"])
        if not expected:
            for statement in detail["expected_results"]:
                add("bulleted_list_item", statement)
    if not expected and not detail.get("expected_results"):
        add("paragraph", "기대결과 상세가 기록되어 있지 않습니다.")
    add("heading_3", "시험 후 복원")
    for number, step in enumerate(detail.get("restore_steps") or [], 1):
        add("paragraph", f"{number}. {step}")
    if not detail.get("restore_steps"):
        add("paragraph", "복원 절차가 기록되어 있지 않습니다. 복원이 불필요하거나 완료됐다고 추정하지 않습니다.")
    return blocks


def _notion_block_text(block: dict[str, Any]) -> str:
    return "".join(item.get("text", {}).get("content", item.get("plain_text", ""))
                   for item in block.get(block.get("type"), {}).get("rich_text", []))


def _notion_children(block_id: str, headers: dict[str, str]) -> list[dict[str, Any]]:
    children: list[dict[str, Any]] = []
    cursor = None
    seen = set()
    while True:
        query = urllib.parse.urlencode({"page_size": 100, **({"start_cursor": cursor} if cursor else {})})
        status, body = _http_json_request(
            "GET", f"https://api.notion.com/v1/blocks/{block_id}/children?{query}", None, headers=headers
        )
        if not 200 <= status < 300 or not isinstance(body, dict) or not isinstance(body.get("results"), list):
            raise RuntimeError("Notion 상세 조회 실패")
        children.extend(body["results"])
        if not body.get("has_more"):
            return children
        cursor = body.get("next_cursor")
        if not cursor or cursor in seen:
            raise RuntimeError("Notion 상세 조회 커서 오류")
        seen.add(cursor)


def _sync_notion_tc_detail(page_id: str, blocks: list[dict[str, Any]], headers: dict[str, str]) -> None:
    """Append immutable, bounded snapshots; resume missing parts without erasing notes."""
    if not blocks:
        return
    digest = hashlib.sha256(json.dumps(blocks, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    parts = [blocks[index:index + 40] for index in range(0, len(blocks), 40)]
    existing = _notion_children(page_id, headers)
    for number, part in enumerate(parts, 1):
        marker = f"상세 TC · 자동 기록 v1 · {number}/{len(parts)} · {digest}"
        found = [block for block in existing if block.get("type") == "toggle" and _notion_block_text(block) == marker]
        if found:
            if len(found) != 1:
                raise ValueError("Notion 상세 TC 중복 기록")
            saved = _notion_children(found[0]["id"], headers)
            signature = lambda items: [(item.get("type"), _notion_block_text(item), bool(item.get("has_children"))) for item in items]
            if signature(saved) != signature(part):
                raise ValueError("Notion 상세 TC가 편집되었습니다. 원문을 덮어쓰지 않습니다.")
            continue
        payload = {"children": [{"object": "block", "type": "toggle", "toggle": {
            "rich_text": [{"type": "text", "text": {"content": marker}}], "children": part
        }}]}
        if len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) > 400_000:
            raise ValueError("Notion 상세 TC 요청 크기 초과")
        status, _ = _http_json_request(
            "PATCH", f"https://api.notion.com/v1/blocks/{page_id}/children", payload, headers=headers
        )
        if not 200 <= status < 300:
            raise RuntimeError(f"Notion 상세 TC 추가 HTTP {status}")


def _upsert_notion_reports(
    records: list[dict[str, Any]],
) -> ExternalDestinationResult:
    notion_token = os.getenv("NOTION_API_KEY", "").strip()
    data_source_id = os.getenv("NOTION_DATA_SOURCE_ID", "").strip()
    if not notion_token or not data_source_id:
        return ExternalDestinationResult(
            destination="NOTION",
            status=ExternalDeliveryStatus.SKIPPED,
            detail="NOTION_API_KEY 또는 NOTION_DATA_SOURCE_ID 환경변수가 없어 전송하지 않았습니다.",
        )
    headers = {
        "Authorization": f"Bearer {notion_token}",
        "Notion-Version": "2026-03-11",
    }
    completed = 0
    try:
        for record in records:
            detail_blocks = _notion_tc_blocks(record)
            tc_id = str(record["tc_id"])
            execution_key = f"{record['run_id']}:{tc_id}"
            query_status, query_body = _http_json_request(
                "POST",
                f"https://api.notion.com/v1/data_sources/{data_source_id}/query",
                {
                    "filter": {
                        "property": "TC-ID",
                        "title": {"equals": execution_key},
                    },
                    "page_size": 1,
                },
                headers=headers,
            )
            if not 200 <= query_status < 300 or not isinstance(query_body, dict):
                raise RuntimeError(f"Notion query HTTP {query_status}")
            finding = str(record["finding_category"])
            category = record.get("test_category", "미분류")
            properties = {
                "TC-ID": {"title": [{"text": {"content": execution_key}}]},
                "테스트 제목": {
                    "rich_text": [{"text": {"content": str(record.get("title") or tc_id)[:2000]}}]
                },
                "실행 결과": {
                    "select": {"name": _notion_status_name(str(record["result"]))}
                },
                "결과 ": {
                    "rich_text": [
                        {
                            "text": {
                                "content": (
                                    (f"{record['execution_notice']} | 사유: {record.get('reason', '')} | " if record.get('execution_notice') else "") +
                                    f"Run {record['run_id']} | {record['result']} | "
                                    f"{finding} | {record['recommendation']} | {record.get('verification_scope_summary', '')}"
                                )[:2000]
                            }
                        }
                    ]
                },
                "구분": {"select": {"name": category}},
            }
            if record.get("priority") in {"P1", "P2", "P3"}:
                properties["우선 순위"] = {"select": {"name": record["priority"]}}
            results = query_body.get("results", [])
            if results:
                url = f"https://api.notion.com/v1/pages/{results[0]['id']}"
                method = "PATCH"
                payload = {"properties": properties}
            else:
                url = "https://api.notion.com/v1/pages"
                method = "POST"
                payload = {
                    "parent": {"type": "data_source_id", "data_source_id": data_source_id},
                    "properties": properties,
                }
            mutation_status, mutation_body = _http_json_request(
                method, url, payload, headers=headers
            )
            if not 200 <= mutation_status < 300:
                raise RuntimeError(f"Notion mutation HTTP {mutation_status}")
            if detail_blocks:
                page_id = results[0]["id"] if results else mutation_body["id"]
                _sync_notion_tc_detail(page_id, detail_blocks, headers)
            completed += 1
        return ExternalDestinationResult(
            destination="NOTION",
            status=ExternalDeliveryStatus.SENT,
            item_count=completed,
            detail=f"Run ID와 TC ID 기준으로 Notion {completed}건을 Upsert했습니다.",
        )
    except Exception as exc:
        return ExternalDestinationResult(
            destination="NOTION",
            status=ExternalDeliveryStatus.FAILED,
            item_count=completed,
            detail=f"Notion Upsert 실패: {type(exc).__name__}",
        )


def run_external_reporting(args: argparse.Namespace) -> int:
    """Preview or send a previously validated Agent 4 report."""

    run_dir = _resolve_run_dir(Path(args.runs_root), args.run_id)
    base_output_file = run_dir / "external_reporting.json"
    base_payload_files = (
        run_dir / "slack_payload.json",
        run_dir / "notion_payload.json",
    )
    if not base_output_file.exists() and any(
        path.exists() for path in base_payload_files
    ):
        raise ValueError("완료 결과가 없는 기존 외부 보고 Payload가 있어 덮어쓸 수 없습니다.")
    previous_reporting_sha256: str | None = None
    attempt_id: str | None = None
    if base_output_file.exists():
        previous = _read_json_model(base_output_file, ExternalReportingResult)
        if previous.run_id != args.run_id:
            raise ValueError("기존 외부 보고 Run ID가 요청과 다릅니다.")
        previous_reporting_sha256 = _sha256_file(base_output_file)
        attempt_id = (
            "ATTEMPT-"
            + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
            + "-"
            + uuid.uuid4().hex[:6].upper()
        )
        output_dir = run_dir / "external_reporting_attempts" / attempt_id
    else:
        output_dir = run_dir
    output_file = output_dir / "external_reporting.json"
    slack_payload_file = output_dir / "slack_payload.json"
    notion_payload_file = output_dir / "notion_payload.json"
    if output_dir != run_dir and output_dir.exists():
        raise ValueError("동일한 외부 보고 시도 폴더가 이미 존재합니다.")
    final_report_file = run_dir / "final_report.json"
    checkpoint_file = run_dir / "checkpoint4.json"
    analysis_file = run_dir / "agent4_analysis.json"
    execution_file = run_dir / "validation_execution.json"
    report = _read_json_model(final_report_file, FinalReport)
    checkpoint = _read_json_model(checkpoint_file, Checkpoint4Result)
    bundle = _read_json_model(execution_file, ValidationExecutionBundle)
    try:
        _verify_final_report_sources(run_dir, args.run_id)
        sources_verified = True
    except (ValueError, OSError):
        sources_verified = False
    allowed = (
        sources_verified
        and
        report.run_id == args.run_id == bundle.run_id
        and report.checkpoint_status == CheckStatus.PASS
        and checkpoint.status == CheckStatus.PASS
        and checkpoint.handoff_status == HandoffStatus.CONTINUE
        and report.analysis_sha256 == _sha256_file(analysis_file)
        and report.checkpoint4_sha256 == _sha256_file(checkpoint_file)
    )
    mode = "SEND" if getattr(args, "send", False) else "DRY_RUN"
    if not allowed:
        slack = ExternalDestinationResult(
            destination="SLACK",
            status=ExternalDeliveryStatus.BLOCKED,
            detail="Checkpoint 4 또는 최종 보고 무결성이 통과하지 않아 전송을 차단했습니다.",
        )
        notion = ExternalDestinationResult(
            destination="NOTION",
            status=ExternalDeliveryStatus.BLOCKED,
            detail="Checkpoint 4 또는 최종 보고 무결성이 통과하지 않아 전송을 차단했습니다.",
        )
    else:
        slack_payload = _slack_report_payload(report, run_dir)
        notion_records = _notion_report_records(bundle, report, run_dir)
        _write_json(slack_payload_file, slack_payload)
        _write_json(notion_payload_file, {"records": notion_records})
        if mode == "SEND":
            slack = _send_slack_report(slack_payload)
            notion = _upsert_notion_reports(notion_records)
        else:
            slack = ExternalDestinationResult(
                destination="SLACK",
                status=ExternalDeliveryStatus.PREVIEW,
                item_count=1,
                detail="Slack Payload를 생성했으며 외부 전송은 하지 않았습니다.",
            )
            notion = ExternalDestinationResult(
                destination="NOTION",
                status=ExternalDeliveryStatus.PREVIEW,
                item_count=len(notion_records),
                detail="Notion Upsert Payload를 생성했으며 외부 변경은 하지 않았습니다.",
            )
        slack = slack.model_copy(
            update={
                "payload_file": slack_payload_file.relative_to(run_dir).as_posix(),
                "payload_sha256": _sha256_file(slack_payload_file),
            }
        )
        notion = notion.model_copy(
            update={
                "payload_file": notion_payload_file.relative_to(run_dir).as_posix(),
                "payload_sha256": _sha256_file(notion_payload_file),
            }
        )
    result = ExternalReportingResult(
        run_id=args.run_id,
        mode=mode,
        final_report_sha256=_sha256_file(final_report_file),
        checkpoint4_sha256=_sha256_file(checkpoint_file),
        attempt_id=attempt_id,
        previous_reporting_sha256=previous_reporting_sha256,
        allowed=allowed,
        slack=slack,
        notion=notion,
        created_at=datetime.now(timezone.utc).isoformat(),
    )
    _write_json(output_file, result.model_dump(mode="json"))
    print(f"Slack 보고: {slack.status.value}")
    print(f"Notion 보고: {notion.status.value}")
    print(f"외부 보고 증거: {output_file.relative_to(run_dir).as_posix()}")
    if not allowed:
        return 2
    if ExternalDeliveryStatus.FAILED in {slack.status, notion.status}:
        return 3
    return 0


def run_agent4(args: argparse.Namespace) -> int:
    """Analyze one verified validation bundle without rerunning tests or calling a model."""
    run_dir = _resolve_run_dir(Path(args.runs_root), args.run_id)
    outputs = (
        run_dir / "agent4_analysis.json",
        run_dir / "checkpoint4.json",
        run_dir / "final_report.json",
        run_dir / _HUMAN_REVIEW_DOCUMENT,
        run_dir / _HUMAN_REVIEW_MANIFEST,
        run_dir / "agent4_error.json",
    )
    if any(path.exists() for path in outputs):
        raise ValueError("이 Run에는 이미 Agent 4 보고 산출물이 있습니다. 기존 증거를 덮어쓸 수 없습니다.")
    try:
        execution_file = run_dir / "validation_execution.json"
        bundle = _read_json_model(execution_file, ValidationExecutionBundle)
        manifest = _read_json_payload(run_dir / "validation_manifest.json")
        checks: list[CheckResult] = []
        manifest_hash = manifest.get("validation_execution_sha256")
        execution_hash_matches = (
            isinstance(manifest_hash, str)
            and manifest_hash == _sha256_file(execution_file)
        )
        source_agent3_manifest = run_dir / "agent3_manifest.json"
        source_agent3_trial = run_dir / "agent3_trial.json"
        common_source_chain_matches = (
            manifest.get("stage") == "VALIDATION_EXECUTION"
            and manifest.get("status") == bundle.status.value
            and manifest.get("project1_modified") is False
            and all(
                result.target_sha256 == manifest.get("target_sha256")
                for result in _validation_results(bundle)
            )
            and _agent4_regression_source_chain_matches(
                run_dir, bundle, manifest
            )
        )
        new_source_chain_matches = _agent4_new_source_chain_matches(
            run_dir, bundle, manifest
        )
        if new_source_chain_matches is None:
            source_chain_matches = (
                common_source_chain_matches
                and source_agent3_manifest.is_file()
                and source_agent3_trial.is_file()
                and manifest.get("source_agent3_manifest_sha256")
                == _sha256_file(source_agent3_manifest)
                and manifest.get("source_agent3_trial_sha256")
                == _sha256_file(source_agent3_trial)
                and manifest.get("candidate_reused") == bundle.candidate_result.reused
                and manifest.get("validation_candidate_sha256")
                == bundle.candidate_result.test_sha256
                and _agent4_candidate_artifact_matches(
                    run_dir, bundle.candidate_result
                )
            )
            validation_trial_hash = manifest.get("validation_candidate_trial_sha256")
            validation_trial_file = run_dir / "validation_candidate_trial.json"
            validation_trial_matches = (
                bundle.candidate_result.reused
                and validation_trial_hash is None
                and not validation_trial_file.exists()
                or not bundle.candidate_result.reused
                and isinstance(validation_trial_hash, str)
                and validation_trial_file.is_file()
                and validation_trial_hash == _sha256_file(validation_trial_file)
            )
        else:
            source_chain_matches = (
                common_source_chain_matches and new_source_chain_matches
            )
            validation_trial_matches = True
        hash_matches = (
            execution_hash_matches
            and source_chain_matches
            and validation_trial_matches
        )
        checks.append(
            CheckResult(
                rule_id="CP4-001",
                status=CheckStatus.PASS if bundle.run_id == args.run_id and manifest.get("run_id") == args.run_id else CheckStatus.FAIL,
                message="단일 Run ID가 실행 결과와 Manifest에 일치합니다."
                if bundle.run_id == args.run_id and manifest.get("run_id") == args.run_id
                else "실행 결과 또는 Manifest의 Run ID가 요청 Run ID와 다릅니다.",
            )
        )
        checks.append(
            CheckResult(
                rule_id="CP4-002",
                status=CheckStatus.PASS if hash_matches else CheckStatus.FAIL,
                message="검증 실행·Agent 3·후보·대상·기존 테스트 SHA-256 체인이 Manifest와 일치합니다."
                if hash_matches
                else "검증 실행 또는 이전 단계 SHA-256 체인이 Manifest와 일치하지 않습니다.",
            )
        )
        results = _validation_results(bundle)
        test_ids = [result.test_id for result in results]
        duplicate_ids = sorted({test_id for test_id in test_ids if test_ids.count(test_id) > 1})
        checks.append(
            CheckResult(
                rule_id="CP4-003",
                status=CheckStatus.PASS if not duplicate_ids else CheckStatus.FAIL,
                message="실행 결과에 중복 TC가 없습니다."
                if not duplicate_ids
                else f"실행 결과에 중복 TC가 있습니다: {', '.join(duplicate_ids)}",
            )
        )
        source_contract_ok = (
            all(
                result.source == ExecutionSource.NEW_AUTOMATION_CANDIDATE
                for result in bundle.candidate_results
            )
            and bundle.environment_precheck.source == ExecutionSource.ENVIRONMENT_PRECHECK
            and all(
                result.source == ExecutionSource.EXISTING_REGRESSION
                for result in bundle.regression_results
            )
        )
        status_contract_issues = _agent4_status_contract_issues(results)
        source_contract_issues = [] if source_contract_ok else [
            "후보·환경 사전 점검·기존 회귀의 출처가 계약과 다릅니다"
        ]
        source_contract_issues.extend(status_contract_issues)
        source_contract_ok = source_contract_ok and not status_contract_issues
        checks.append(
            CheckResult(
                rule_id="CP4-004",
                status=CheckStatus.PASS if source_contract_ok else CheckStatus.FAIL,
                message="후보·환경 사전 점검·기존 회귀의 출처·상태·종료 코드가 계약과 일치합니다."
                if source_contract_ok
                else (
                    "실행 결과 출처 또는 상태 계약이 일치하지 않습니다: "
                    + "; ".join(source_contract_issues)
                ),
            )
        )
        regression_ids = [result.test_id for result in bundle.regression_results]
        regression_execution_ok = (
            (
                bundle.status == ValidationStageStatus.COMPLETED
                and bundle.environment_precheck.status
                == NeutralExecutionStatus.PASSED
                and bundle.blocked_reason is None
                and regression_ids == bundle.selected_regression_ids
            )
            or (
                bundle.status == ValidationStageStatus.BLOCKED
                and bundle.environment_precheck.status
                != NeutralExecutionStatus.PASSED
                and not regression_ids
                and bundle.blocked_reason == "ENVIRONMENT_PRECHECK_NOT_PASSED"
            )
        )
        checks.append(
            CheckResult(
                rule_id="CP4-005",
                status=CheckStatus.PASS if regression_execution_ok else CheckStatus.FAIL,
                message="선택된 기존 회귀의 실행 수와 차단 상태가 실행 결과와 일치합니다."
                if regression_execution_ok
                else "선택된 기존 회귀의 실행 결과 또는 차단 상태가 일치하지 않습니다.",
            )
        )
        evidence_issues = _agent4_evidence_issues(run_dir, results)
        checks.append(
            CheckResult(
                rule_id="CP4-006",
                status=CheckStatus.PASS if not evidence_issues else CheckStatus.FAIL,
                message="실행 증거 파일의 경로·존재·SHA-256이 계약과 일치합니다."
                if not evidence_issues
                else f"실행 증거 검증 실패: {'; '.join(evidence_issues)}",
            )
        )
        environment_results = [
            result
            for result in results
            if result.source == ExecutionSource.ENVIRONMENT_PRECHECK
        ]
        fixture_results = [
            result
            for result in results
            if result.source != ExecutionSource.ENVIRONMENT_PRECHECK
            and result.test_id.startswith("TC-PIPE-")
        ]
        product_results = [
            result
            for result in results
            if result.source != ExecutionSource.ENVIRONMENT_PRECHECK
            and not result.test_id.startswith("TC-PIPE-")
        ]
        checks.append(
            CheckResult(
                rule_id="CP4-007",
                status=CheckStatus.PASS,
                message=(
                    "제품 TC와 파이프라인 고정 사례를 분리했습니다. "
                    f"제품 TC {len(product_results)}건, 환경 점검 {len(environment_results)}건, "
                    f"고정 사례 {len(fixture_results)}건입니다."
                ),
            )
        )
        checkpoint_status = (
            CheckStatus.PASS
            if all(check.status == CheckStatus.PASS for check in checks)
            else CheckStatus.FAIL
        )
        checkpoint = Checkpoint4Result(
            status=checkpoint_status,
            handoff_status=(HandoffStatus.CONTINUE if checkpoint_status == CheckStatus.PASS else HandoffStatus.BLOCKED),
            checks=checks,
        )
        findings: list[Agent4Finding] = []
        for result in results:
            finding = _agent4_finding_for_result(
                result, len(findings) + 1,
                failure_observations=_execution_failure_observations(run_dir, result),
            )
            if finding is not None:
                findings.append(finding)
        if bundle.status == ValidationStageStatus.BLOCKED:
            findings.append(
                Agent4Finding(
                    finding_id=f"FIND-{len(findings) + 1:03d}",
                    category=Agent4FindingCategory.INSUFFICIENT_EVIDENCE,
                    rationale="환경 사전 점검 차단으로 선택된 관련 회귀가 실행되지 않았습니다.",
                )
            )
        if not product_results:
            findings.append(
                Agent4Finding(
                    finding_id=f"FIND-{len(findings) + 1:03d}",
                    category=Agent4FindingCategory.INSUFFICIENT_EVIDENCE,
                    rationale="제품 TC 실행 결과가 없습니다. 환경 점검·파이프라인 고정 사례만으로 제품 시험 통과를 권고할 수 없습니다.",
                )
            )
        status_counts = {status: sum(result.status == status for result in results) for status in NeutralExecutionStatus}
        recommendation = _agent4_recommendation(findings, checkpoint_status)
        if (
            recommendation == FinalRecommendation.PASS
            and (bundle.automation_exclusions or bundle.excluded_information_gaps)
        ):
            recommendation = FinalRecommendation.HUMAN_REVIEW
        analysis = Agent4Analysis(
            run_id=args.run_id,
            validation_execution_sha256=_sha256_file(execution_file),
            total_results=len(results),
            status_counts=status_counts,
            product_result_count=len(product_results),
            environment_result_count=len(environment_results),
            pipeline_fixture_result_count=len(fixture_results),
            findings=findings,
            excluded_scope=bundle.excluded_scope,
            excluded_information_gaps=bundle.excluded_information_gaps,
            final_review_notes=bundle.final_review_notes,
            srs_revision_proposals=bundle.srs_revision_proposals,
            automation_exclusions=bundle.automation_exclusions,
            recommendation=recommendation,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        analysis_file = run_dir / "agent4_analysis.json"
        checkpoint_file = run_dir / "checkpoint4.json"
        _write_json(analysis_file, analysis.model_dump(mode="json", by_alias=True))
        _write_json(checkpoint_file, checkpoint.model_dump(mode="json", by_alias=True))
        report = FinalReport(
            run_id=args.run_id,
            analysis_sha256=_sha256_file(analysis_file),
            checkpoint4_sha256=_sha256_file(checkpoint_file),
            total_results=analysis.total_results,
            status_counts=analysis.status_counts,
            product_result_count=analysis.product_result_count,
            environment_result_count=analysis.environment_result_count,
            pipeline_fixture_result_count=analysis.pipeline_fixture_result_count,
            findings=analysis.findings,
            excluded_scope=analysis.excluded_scope,
            excluded_information_gaps=analysis.excluded_information_gaps,
            final_review_notes=analysis.final_review_notes,
            srs_revision_proposals=analysis.srs_revision_proposals,
            automation_exclusions=analysis.automation_exclusions,
            recommendation=analysis.recommendation,
            checkpoint_status=checkpoint.status,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        _write_json(run_dir / "final_report.json", report.model_dump(mode="json", by_alias=True))
        design_file = run_dir / "agent2_test_design.json"
        design = (
            _read_json_model(design_file, Agent2TestDesign)
            if design_file.is_file()
            else None
        )
        _write_human_review_document(run_dir, bundle, report, design)
    except Exception as exc:
        _write_json(
            run_dir / "agent4_error.json",
            {"run_id": args.run_id, "stage": "AGENT_4_ANALYSIS", "error_type": type(exc).__name__, "message": str(exc), "created_at": datetime.now(timezone.utc).isoformat()},
        )
        raise
    print(f"Run ID: {args.run_id}")
    print(f"Checkpoint 4: {checkpoint.status.value}")
    print(f"최종 권고: {report.recommendation.value}")
    print(f"검토 항목: {len(report.findings)}")
    print(f"사람 최종 검토 문서: {_HUMAN_REVIEW_DOCUMENT}")
    print(f"산출물 위치: {run_dir}")
    delivery_exit = run_external_reporting(
        argparse.Namespace(
            run_id=args.run_id,
            runs_root=args.runs_root,
            send=getattr(args, "send", False),
        )
    )
    return delivery_exit if checkpoint.status == CheckStatus.PASS else 2

__all__ = [name for name in globals() if not name.startswith("__")]
