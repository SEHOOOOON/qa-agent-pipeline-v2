"""Tests must follow the target Requirement's SRS, not only the words of the request.

2026-12-23 사용자 요청: 요청 하나에 TC가 1~2개만 나왔다. 저장된 실행을 보면 분석 단계가 대상
Requirement의 SRS 규칙을 인용하고도 '이번 시험 범위가 아님'으로 돌렸고(요청서는 빼라고 한 적이
없음), 설계 지침과 검토 기준도 같은 방향이었다. 이 모듈은 시험 범위를 정하는 글 하나를 분석·설계·
검토가 함께 쓰게 하고, SRS 문장이 조용히 빠지거나 규칙 여러 개가 한 TC에 몰리는 것을 코드로 찾는다.

The code checks presence and links only. Whether a rule is understood and tested
correctly stays with the grounding review; expected values come from the SRS text.
"""
from __future__ import annotations

import re

VERSION = "srs-scope-1.0"
EXCLUSION_PREFIX = "SRS 기준 제외:"

QA_SRS_SCOPE_RULES = f"""SRS 기준 시험 범위 규칙 v1 (2026-12-23 사용자 요청. 분석·설계·검토가 같은 글을 씁니다):
S-1 시험 범위는 두 부분입니다. ① 요청이 말한 변경·확인, ② 대상 Requirement(target_requirement_id)의 요구사항·인수 기준에 적힌 규칙. ②는 요청이 따로 말하지 않아도 이번 범위 안입니다. 기능을 바꾸거나 다시 확인할 때 그 기능의 다른 규칙이 깨질 수 있기 때문입니다.
S-2 ②에서 뺄 수 있는 것은 요청의 out_of_scope가 뺀 규칙, 이번 변경으로 더는 맞지 않는 옛 기준, 시험할 동작이 아닌 설명(날짜·답 번호·측정 기록)뿐입니다. '요청에 적혀 있지 않다'는 빼는 이유가 아닙니다.
S-3 한 문장에 규칙이 여러 개면 하나씩 나눕니다. 막는 사유가 나열됐으면 사유마다, 고를 수 있는 값이나 동작이 나열됐으면 값·동작마다입니다.
S-4 규칙 하나를 TC 하나로 확인합니다. 하나가 실패해도 나머지 결과를 볼 수 있어야 하기 때문입니다. 같은 조작 한 번으로 함께 판정되는 규칙(예: 그 조작으로 바뀌어야 할 값과 그대로여야 할 값)은 한 TC에 둡니다. 순서 자체가 요구인 규칙과 T-7(한 모드의 온도 경계는 한 TC)은 그 규칙을 따릅니다.
S-5 막는 규칙은 막히는 조건을 준비해 막히는지 확인하고, 허용 규칙은 실제로 되는지 확인합니다. 기대값은 요청과 SRS 글에서만 정하며, 글에 없는 값·문구를 만들지 않습니다. 준비·입력에 쓰는 값은 규칙을 만족하는 값으로 정해 준비 문장에 적습니다.
S-6 등록된 기존 TC가 그 규칙을 이미 그대로 확인하면 새로 만들지 않고 관련_기존_TC로 고릅니다.
S-7 대상이 아닌 Requirement(연관·보조 근거)는 요청이 실제로 닿는 부분만 확인합니다. SRS 전체 회귀로 넓히지 않습니다.
S-8 연결표에 조작이나 관찰이 없어 자동으로 시험할 수 없는 규칙도 버리지 않습니다. TC를 쓰고 automation_candidate=false와 이유를 적어 사람 시험으로 남깁니다.
S-9 여럿 중에서 골라내거나 나누는 규칙(조건에 맞는 것만 보임, 종류마다 셈)은 맞는 것과 맞지 않는 것을 함께 준비합니다. 맞지 않는 것은 SRS가 나열한 다른 종류마다 하나 이상 두고, 골라낸 결과에 없는지 확인합니다. 준비에 없는 종류는 잘못 섞여 나와도 알 수 없기 때문입니다. 함께 만들 수 없는 종류는 빼고 이유를 coverage_notes에 적습니다.
"""

QA_SRS_SCOPE_AGENT1_RULES = f"""S 규칙을 분석에서 지키는 방법:
- 대상 Requirement의 요구사항 문장과 인수 기준 문장을 처음부터 끝까지 확정 조건으로 옮깁니다. source_type=SRS이고 source_text에는 그 규칙이 적힌 원문 조각을 그대로 인용합니다. 규칙과 결과가 떨어져 있으면 '|'로 이어 인용합니다(예: '이름 12자 초과 | 거부 안내').
- 규칙 하나를 조건 하나로 쓰고 `변경_구분`은 `유지`로 적습니다. 요청의 변경 조건이 같은 내용을 이미 담았거나, 시험할 동작이 아닌 설명 문장이면 `보조_근거`로 인용합니다. 요청에 없다는 이유로 `보조_근거`로 내리거나 '이번 시험 범위가 아니다'라고 적지 않습니다.
- 요청의 out_of_scope가 뺀 규칙은 조건으로 만들지 않고 excluded_scope에 '{EXCLUSION_PREFIX} <SRS 원문 조각> | <out_of_scope 원문>'을 한 줄 더 적습니다. 문장의 일부만 빠졌으면 나머지는 조건으로 옮깁니다.
- 이 조건들은 시험할 기존 기준이지 정책 변경이 아닙니다. 이것 때문에 대상을 MODIFIED로 바꾸거나 질문을 만들지 않습니다.
"""

_META = re.compile(r"\*\*\([^)]*\)\*\*|\*\*")


def srs_rule_parts(requirement) -> list[str]:
    """Every sentence of the Requirement, cut at listed items. No meaning is inferred."""
    parts = []
    for text in (requirement.statement, requirement.acceptance_criteria):
        for sentence in re.split(r"(?<=[.。])\s+", _META.sub(" ", text)):
            parts += [part.strip(" .。") for part in re.split(r",\s+|\s+→\s+", sentence)]
    return list(dict.fromkeys(part for part in parts if len(re.sub(r"\W", "", part)) > 1))


def _key(text: str) -> str:
    return re.sub(r"\s+", "", _META.sub(" ", text)).casefold()


def srs_scope_check1(request, analysis, requirements):
    """CP1: no part of the target Requirement may disappear without a stated exclusion."""
    from qa_pipeline_contracts import CheckResult, CheckStatus, ConditionSource
    target = requirements.get(request.target_requirement_id)
    if target is None:
        return None
    quotes = [_key(piece).strip(".。") for condition in analysis.confirmed_conditions
              if condition.source_type == ConditionSource.SRS and request.target_requirement_id in condition.requirement_ids
              for piece in condition.source_text.split("|")]
    for line in analysis.excluded_scope:
        body = line.strip()
        if body.startswith(EXCLUSION_PREFIX):
            pieces = body[len(EXCLUSION_PREFIX):].split("|")
            if any(_key(item) == _key(pieces[-1]) for item in request.out_of_scope):
                quotes += [_key(piece).strip(".。") for piece in pieces[:-1]]
    quotes = [quote for quote in quotes if len(quote) > 1]
    missing = [part for part in srs_rule_parts(target)
               if not any(_key(part) in quote or quote in _key(part) for quote in quotes)]
    if missing:
        return CheckResult(rule_id="CP1-SRS-SCOPE", status=CheckStatus.FAIL,
                           message=f"대상 {request.target_requirement_id}의 SRS 글 중 확정 조건이나 요청 제외로 옮기지 않은 부분: "
                                   + " / ".join(missing))
    return CheckResult(rule_id="CP1-SRS-SCOPE", status=CheckStatus.PASS,
                       message=f"대상 {request.target_requirement_id}의 요구사항·인수 기준이 모두 확정 조건 또는 요청 제외로 옮겨졌습니다({VERSION}). 뜻이 맞는지는 근거 검토가 봅니다.")


def _target_srs_rules(request, analysis):
    from qa_pipeline_contracts import ConditionChangeRole, ConditionSource
    return [c.condition_id for c in analysis.confirmed_conditions
            if c.source_type == ConditionSource.SRS and request.target_requirement_id in c.requirement_ids
            and c.change_role != ConditionChangeRole.SUPPORTING]


def srs_scope_check2(request, analysis, design):
    """CP2: each kept SRS rule reaches a real check, and separable rules are not piled into one TC."""
    from qa_pipeline_contracts import CheckResult, CheckStatus, ConditionExecution
    rules = _target_srs_rules(request, analysis)
    if not rules:
        return None
    reused = {cid for item in design.related_existing_tests for cid in item.source_condition_ids}
    judged, piled = set(), []
    for tc in design.test_cases:
        after = {}
        if tc.execution_spec is not None:
            after = {check.result_id: check.after_action_id for check in tc.execution_spec.verifications}
        moments = {}
        for result in tc.expected_results:
            for cid in result.source_condition_ids:
                if cid in rules:
                    judged.add(cid)
                    moments.setdefault(cid, set()).add(after.get(result.result_id, result.verify_after_step))
        if tc.condition_execution != ConditionExecution.SEQUENTIAL_TRANSITION:
            pairs = [(a, b) for i, a in enumerate(moments) for b in list(moments)[i + 1:] if not moments[a] & moments[b]]
            if pairs:
                piled.append(f"{tc.tc_id}: " + ", ".join(f"{a}·{b}" for a, b in pairs))
    missing = [cid for cid in rules if cid not in judged | reused]
    problems = []
    if missing:
        problems.append("기대결과나 관련 기존 TC가 확인하지 않는 대상 SRS 규칙: " + ", ".join(missing))
    if piled:
        problems.append("서로 다른 조작에서 따로 판정하는 SRS 규칙이 한 TC에 있음(S-4, TC를 나눌 것) — " + "; ".join(piled))
    if problems:
        return CheckResult(rule_id="CP2-SRS-SCOPE", status=CheckStatus.FAIL, message=" / ".join(problems))
    return CheckResult(rule_id="CP2-SRS-SCOPE", status=CheckStatus.PASS,
                       message=f"대상 SRS 규칙 {len(rules)}개를 새 TC {len(design.test_cases)}개와 기존 TC {len(design.related_existing_tests)}개가 나눠 확인합니다({VERSION}).")
