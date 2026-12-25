"""Product feature map: test any declared screen function without scenario code.

The five central controls keep their dedicated adapter (controller-map-1.0).
Functions added to the product later (groups, schedules, API window, on-site
operation, history ...) are declared in ``qa_pipeline_feature_map.json`` as
data: how to press, how to read, which window must be open. This module is the
one generic binder, checker and compiler for every declared entry, so a new
product function needs a map entry, not a new branch here.

The map stores positions and readings only. Expected values stay in the TC and
come from the request/SRS.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from qa_pipeline_io import *
from qa_pipeline_contracts import *

PRODUCT_MAP_CONTRACT = "product-map-1.0"
_MAP_FILE = Path(__file__).with_name("qa_pipeline_feature_map.json")
_RESTORE_TARGET = "page.restore"
_TOAST_TARGET = "notification.toast"
# How long a delayed command may take and how long a matched value must stay.
_MATCH_SECONDS = 3.0
_HOLD_SECONDS = 1.7

_READER_STRATEGIES = {
    ("VALUE", "INTERNAL_STATE"): {AssertionStrategy.INTERNAL_VALUE_EQUALS},
    ("VALUE", "UI"): {AssertionStrategy.UI_VALUE_EQUALS},
    ("TEXT", "UI"): {AssertionStrategy.UI_TEXT_CONTAINS},
    ("TEXT", "NOTIFICATION"): {AssertionStrategy.UI_TEXT_CONTAINS},
    ("TOAST_VISIBLE", "NOTIFICATION"): {AssertionStrategy.TOAST_VISIBLE},
}
_PRECONDITION_KIND = {
    ("VALUE", "INTERNAL_STATE"): PreconditionReadKind.INTERNAL_VALUE,
    ("VALUE", "UI"): PreconditionReadKind.UI_VALUE,
    ("TEXT", "UI"): PreconditionReadKind.UI_TEXT,
}


@lru_cache(maxsize=1)
def product_map() -> dict[str, Any]:
    data = json.loads(_MAP_FILE.read_text(encoding="utf-8"))
    if data.get("contract") != PRODUCT_MAP_CONTRACT:
        raise ValueError("기능 연결표의 계약 이름이 다릅니다.")
    from qa_pipeline_agent3 import controller_connection_catalog
    actions = dict(data["actions"])
    # The control panel is one screen: reuse its positions instead of declaring them twice.
    for name, (kind, selector) in controller_connection_catalog()["actions"].items():
        if name not in {"device.select", "controller.restore"}:
            actions[name] = {"type": kind, "selector": selector, "window": None,
                             "meaning": "제어 패널 조작. 고른 장비 모두에 해당합니다."
                             + (" value에 모드 값을 씁니다." if kind == "SET_MODE" else "")}
    return {**data, "actions": actions}


def uses_product_map(test_case) -> bool:
    spec = getattr(test_case, "execution_spec", None)
    return spec is not None and spec.binding_contract == PRODUCT_MAP_CONTRACT


def affected_requirement_ids(analysis) -> list[str]:
    """Requirements Agent 1 says this change reaches."""
    return [item.requirement_id for item in analysis.requirement_effects if item.relation.value != "NO_IMPACT"]


def product_map_applies(target_requirement_id: str, requirements, affected=()) -> bool:
    """Offer the map only when the frozen SRS defines these functions and the change targets or reaches one.

    A change to a central control (e.g. the temperature range) can also reach schedules or the API,
    which only this map can operate.
    """
    rule = product_map()["applies_when"]
    ids = [str(key) for key in requirements]
    return (all(any(key.startswith(prefix) for key in ids) for prefix in rule["srs_has_all"])
            and (any(target_requirement_id.startswith(prefix) for prefix in rule["target"])
                 or any(str(key).startswith(prefix) for key in affected for prefix in rule["affected"])))


def product_map_options() -> dict[str, Any]:
    """Names, meanings and types for Agent 2. No selectors, paths or expected values."""
    data = product_map()

    def row(name, entry, kinds):
        result = {"사용법": name + (f":<{entry['param']}>" if entry.get("param") else ""), "뜻": entry["meaning"], **kinds}
        if entry.get("values") is not None:
            result["값"] = entry["values"]
        return result

    return {
        "매개변수": {name: rule["meaning"] for name, rule in data["parameters"].items()},
        "조작": [row(name, entry, {"action_type": entry["type"]}) for name, entry in data["actions"].items()],
        "관찰": [row(name, entry, {
            "observation_layer": entry["layer"],
            "strategy": sorted(kind.value for shape in entry["strategies"] for kind in _READER_STRATEGIES[(shape, entry["layer"])]),
            **({"준비 확인 read_kind": [_PRECONDITION_KIND[(shape, entry["layer"])].value for shape in entry["strategies"]]}
               if entry["layer"] != "NOTIFICATION" else {})}) for name, entry in data["readers"].items()],
    }


QA_PRODUCT_MAP_GUIDANCE = """이 요청은 다섯 관제점(전원·모드·풍량·온도·잠금) 밖의 화면 기능을 다룹니다. 새 기능을 조작하거나 관찰하는 TC는 아래 규칙으로 작성합니다. 이 절은 단일 장비·CENTRAL·controller-map-1.0만 쓰라는 일반 규칙보다 우선하지만, 근거·기대값·판정 시점·복원 규칙은 그대로입니다.
1. 새 기능 TC의 execution_spec.binding_contract는 product-map-1.0입니다. target·observation_target에는 [새 기능 연결표]의 이름을 그대로 쓰고, 매개변수가 있으면 콜론 뒤에 값을 붙입니다. 예: group.member.check:3, device.mode:3, bulk.on:G:회의실. 한 TC에서 다른 연결표의 이름(internal.mode, card.mode, controller.restore 등)을 섞지 않습니다. 다섯 관제점만 확인하는 TC는 지금처럼 controller-map-1.0을 씁니다.
2. control_path는 실제 조작 경로를 씁니다: 중앙 화면=CENTRAL, 현장 리모컨=LOCAL, API=NOT_APPLICABLE. 여러 장비를 다뤄도 되며, target_role은 PRIMARY_TEST_DEVICE로 두고 실제 장비 번호는 매개변수와 준비 문장에 적습니다. 요청이 장비를 정하지 않았으면 조건을 만족하는 번호를 정해 준비 문장에 적습니다.
3. 창은 프로그램이 알아서 열고 닫습니다. 창을 여는 조작은 연결표에 없으므로 TC 문장으로는 적어도 되지만 operations에 넣지 않습니다. 창을 여는 일만 적은 steps 문장은 만들지 말고 다음 조작 문장에 합칩니다.
4. 조작 하나에 operations 하나입니다. value는 FILL·SELECT_OPTION·SET_MODE·SET_TEMPERATURE에만 쓰고 나머지는 null입니다. SELECT_DEVICE도 value는 null이고 번호는 매개변수에 씁니다.
5. 관찰은 값 하나씩입니다. VALUE 계열은 expected_value(글·숫자·true/false), 글 관찰은 expected_text(포함), TOAST_VISIBLE은 기대값 없음입니다. '나머지 장비는 그대로'는 devices.unchanged_except(내부)와 cards.unchanged_except(화면)를 함께 쓰고 expected_value=true입니다. '그대로' 확인은 조작이 잘못 갔을 때 값이 달라지는 대상이 있어야 뜻이 있습니다. 이미 조작 결과와 같은 상태인 대상만 있으면 잘못 적용돼도 통과하므로, 그런 대상을 하나 이상 준비 조작으로 다른 상태에 두고 준비 확인을 합니다. 이 대상은 '나머지'에 그대로 남깁니다. 거르기나 범위처럼 대상을 가려내는 규칙은 들어가야 할 대상뿐 아니라, SRS가 다른 종류로 구분한 빠져야 할 대상도 종류마다 하나씩 준비해 빠졌는지 확인합니다. panel.*은 읽는 그때 골라져 있는 장비에 대한 표시입니다. 시험 조작이 고른 장비를 바꾸면(조작의 의미에 적혀 있음) 전에 고른 장비를 패널로 확인하지 않고 그 장비의 card.*·device.*로 확인합니다.
6. 상태를 바꾸거나 막는 TC는 화면과 내부값을 같은 조작 직후에 함께 확인합니다(double_assert_policy=REQUIRED). 프로그램은 명령이 끝나기를 기다렸다가 값을 읽고, 맞은 값이 1.7초 동안 유지되는지 더 봅니다. 따라서 기다리는 조작을 따로 쓰지 않습니다. '처리 중'이나 '재부팅 중'처럼 곧 끝나는 상태에서 하는 조작을 시험하려면 그 상태를 만드는 조작을 이름 끝이 .no_wait인 것(command.apply.no_wait, device.reboot.no_wait)으로 쓰고 바로 다음에 시험할 조작을 둡니다(둘 다 TEST). 두 조작 사이에 다른 조작이나 확인을 넣지 않습니다. 장비 고르기 같은 준비는 그 앞에 끝냅니다. .no_wait가 없는 조작은 모두 끝날 때까지 기다리므로 그 뒤의 조작은 '도중'이 아닙니다. 값 확인은 기한을 재지 않습니다. 요청이나 SRS가 '몇 초 안에'를 정했으면 command.finished_within을 별도 ER로 둡니다. '처리 중' 표시는 card.processing_shown으로 확인합니다. 도중에 시험할 조작이 새로고침이면 screen.reload를 둡니다. 그 밖에 잠깐 보였다 사라지는 상태는 관찰할 수 없으니 확인이 꼭 필요하면 최종_확인_사항에 적습니다.
7. 준비로 만들 것(그룹, 예약, 눌러만 둔 값, 보기 전용 권한)은 PRECONDITION 조작으로 만들고, 시작 상태는 precondition_verifications로 확인합니다. 준비 확인은 PRECONDITION 조작이 모두 끝난 뒤 한꺼번에 읽습니다. 그러므로 마지막 준비 조작 뒤에도 참인 것만 적고, 준비 도중에만 보이는 모습(예: 거르기 전 목록)은 적지 않습니다. 이 요구사항이 판정할 안내 문구도 준비 확인으로 쓰지 않습니다. 문구가 틀린 화면에서는 시험이 시작되지 못해 제품 판정이 남지 않으므로, 같은 준비를 장비 값이나 보이는 카드로 확인합니다. 준비 문장에 적은 장비 상태에는 준비 확인을 하나씩 둡니다. '오류가 없는 상태에서 시작한다'처럼 준비 조작으로 곧 바뀌어 나중에 확인할 수 없는 시작 상태는 적지 않습니다. 시험마다 화면은 새 저장 상태에서 시작합니다. 준비 확인의 observation_target은 관찰 이름, read_kind는 표에 적힌 것을 씁니다.
8. 복원은 page.restore(action_type=RESTORE_SAVED_STATE, value=null) 하나입니다. 프로그램이 준비 전 저장 상태로 되돌리고 화면을 새로 연 뒤 장비·그룹·예약·이력·시계·선택·사용 권한·온도 단위 전체를 비교하므로, 준비로 만든 것까지 함께 확인됩니다. restoration.confirmations에는 NOTIFICATION이 아닌 ER을 모두 한 번씩 연결합니다. 같은 observation_target의 ER이 없는 준비 확인(사용 권한, 그룹, 고른 장비, 응답 없음, ER이 없는 모드·온도 등)도 번호(0부터)를 모두 한 번씩 precondition_indexes로 연결합니다. 이 확인은 result_ids·comparisons를 비운 별도 confirmation으로 쓰고, 여러 번호를 한 문장에 묶어도 되지만 무엇을 준비 전 관찰값과 비교하는지 대상을 문장에 모두 적습니다. 연결한 번호는 프로그램이 준비 전과 복원 후에 같은 방법으로 읽어 비교합니다.
9. READ_ONLY는 고르기·거르기만 하는 TC입니다. API 요청을 보내는 TC는 조회 요청이라도 STATE_CHANGE 또는 BLOCKED_CHANGE로 분류합니다.
10. 연결표에 없는 조작이나 관찰은 비슷한 이름으로 바꾸지 말고 unsupported.<이름>으로 남깁니다.
"""


def _split_target(target: str | None) -> tuple[str, str | None]:
    name, separator, param = (target or "").partition(":")
    return name, param if separator else None


def _resolve(kind: str, target: str | None) -> tuple[dict[str, Any] | None, str | None, str | None]:
    """Exact lookup: no similar-name or prose fallback."""
    data = product_map()
    name, param = _split_target(target)
    entry = data[kind].get(name)
    if entry is None:
        return None, None, f"연결표에 없는 이름 ({target})"
    rule = entry.get("param")
    if (param is not None) != (rule is not None):
        return None, None, f"매개변수 유무가 다름 ({target})"
    if rule is not None and not re.fullmatch(data["parameters"][rule]["pattern"], param):
        return None, None, f"매개변수 값을 쓸 수 없음 ({target})"
    return entry, param, None


def _action_selector(entry, param) -> str:
    return entry["selector"].replace("{param}", param or "")


def _value_error(entry, value) -> str | None:
    kind = entry["type"]
    if kind == "SET_MODE":
        from qa_pipeline_agent3 import _MODE_SELECTOR
        return None if _MODE_SELECTOR.get(value) == entry["selector"] else "모드 값과 조작 이름이 다름"
    if kind == "SET_TEMPERATURE":
        return None if type(value) in (int, float) else "온도 숫자가 없음"
    if kind in {"FILL", "SELECT_OPTION"}:
        if value is None or type(value) is bool:
            return "넣을 값이 없음"
        if entry.get("values") is not None and str(value) not in entry["values"]:
            return "고를 수 없는 값"
        if not re.fullmatch(entry.get("value_pattern", ".*"), str(value), re.DOTALL):
            return "이 칸에 들어가지 않는 값"
        return None
    return None if value is None else "값을 쓰지 않는 조작"


def _reader_shape(entry, wanted, table) -> str | None:
    return next((shape for shape in entry["strategies"]
                 if wanted in (table.get((shape, entry["layer"])) or ())), None)


def resolve_product_bindings(tc, observation=None) -> Agent3UiBindings:
    """Bind every TC target through the declared map; any gap stops the whole TC."""
    spec = tc.execution_spec
    reasons, operations, verifications, preconditions = [], [], [], []
    observed = {item.selector for item in observation.elements if item.match_count == 1} if observation is not None else None
    for op in spec.operations:
        entry, param, problem = _resolve("actions", op.target)
        if entry is not None:
            problem = ("조작 종류가 다름" if op.action_type.value != entry["type"] else _value_error(entry, op.value))
            selector = _action_selector(entry, param)
            if problem is None and observed is not None and not entry.get("dynamic") and selector not in observed:
                problem = "실제 화면에 없음"
        if problem:
            reasons.append(f"{op.action_id}: 조작 연결 미지원 - {problem} ({op.target})")
        else:
            operations.append(OperationBinding(action_id=op.action_id, selector=selector))
    for check in spec.verifications:
        entry, param, problem = _resolve("readers", check.target)
        if entry is not None:
            if check.observation_layer.value != entry["layer"]:
                problem = "화면·내부값 구분이 다름"
            elif _reader_shape(entry, check.strategy, _READER_STRATEGIES) is None:
                problem = "확인 방식이 다름"
        if problem:
            reasons.append(f"{check.result_id}: 관찰 연결 미지원 - {problem} ({check.target})")
        else:
            verifications.append(VerificationBinding(result_id=check.result_id, selector="map:" + check.target))
    for index, check in enumerate(spec.precondition_verifications):
        entry, param, problem = _resolve("readers", check.observation_target)
        if entry is not None and check.read_kind not in {
                _PRECONDITION_KIND.get((shape, entry["layer"])) for shape in entry["strategies"]}:
            problem = "읽는 방식이 다름"
        if problem:
            reasons.append(f"사전조건 {index}: 연결 미지원 - {problem} ({check.observation_target})")
        else:
            preconditions.append(PreconditionBinding(verification_index=index, selector="map:" + check.observation_target))
    if reasons:
        return Agent3UiBindings(planning_status="AUTOMATION_SUPPORT_EXTENSION_REQUIRED", operations=[],
            verifications=[], preconditions=[], extension_reasons=reasons, technical_notes=[])
    return Agent3UiBindings(planning_status="READY", operations=operations, verifications=verifications,
        preconditions=preconditions, extension_reasons=[], technical_notes=[])


def product_read_only_operation(op) -> bool:
    entry, _, problem = _resolve("actions", op.target)
    return problem is None and bool(entry.get("read_only"))


def product_spec_errors(tc) -> list[str]:
    """Rules of this contract that the shared TC reference check does not know."""
    errors = []
    restores = [op for op in tc.execution_spec.operations if op.phase == AutomationPhase.RESTORE]
    if tc.restore_required and (len(restores) != 1 or restores[0].target != _RESTORE_TARGET):
        errors.append(f"복원 조작은 {_RESTORE_TARGET} 하나여야 합니다")
    if any(op.target == _RESTORE_TARGET and op.phase != AutomationPhase.RESTORE for op in tc.execution_spec.operations):
        errors.append(f"{_RESTORE_TARGET}는 복원 단계에서만 씁니다")
    operations = tc.execution_spec.operations
    for op in operations:
        entry = _resolve("actions", op.target)[0]
        if entry is not None and entry.get("preparation_only") and op.phase != AutomationPhase.PRECONDITION:
            errors.append(f"{op.target}은 시작 상태를 만드는 준비 단계에서만 씁니다")
        if entry is not None and entry.get("value_pattern") and (problem := _value_error(entry, op.value)):
            errors.append(f"{op.action_id}: {problem} ({op.target}={op.value!r}). {entry['meaning']}")
    for op, following in zip(operations, [*operations[1:], None]):
        if not (_resolve("actions", op.target)[0] or {}).get("no_wait"):
            continue
        if op.phase != AutomationPhase.TEST or following is None or following.phase != AutomationPhase.TEST:
            errors.append(f"{op.target} 바로 다음에는 그 상태 도중에 할 시험 조작이 있어야 합니다")
        if any(check.after_action_id == op.action_id for check in tc.execution_spec.verifications):
            errors.append(f"{op.target}에는 확인을 연결하지 않습니다. 다음 조작에 연결합니다")
    for check in tc.execution_spec.precondition_verifications:
        name, _ = _split_target(check.observation_target)
        if name.endswith(".unchanged_except"):
            errors.append("'나머지 장비는 그대로'는 시험 조작 뒤에만 확인할 수 있습니다")
    return errors


def evaluate_product_eligibility(tc) -> Agent3EligibilityResult:
    bindings = resolve_product_bindings(tc)
    reasons = [*product_spec_errors(tc), *bindings.extension_reasons]
    if not tc.automation_candidate:
        reasons.append(tc.automation_reason)
    return Agent3EligibilityResult(tc_id=tc.tc_id,
        status=Agent3EligibilityStatus.NOT_AUTOMATABLE if reasons else Agent3EligibilityStatus.ELIGIBLE,
        candidate_status=AutomationCandidateStatus.AUTOMATION_SUPPORT_EXTENSION_REQUIRED if reasons else None,
        required_capabilities=["PRODUCT_MAP_1"], missing_capabilities=reasons,
        required_selectors=sorted({b.selector for b in bindings.operations}), required_harness_keys=["devices"],
        model_call_allowed=not reasons, extension_reasons=reasons)


def evaluate_product_checkpoint3(tc, plan, observation) -> Checkpoint3Result:
    """CP3 for map-bound TCs. Value/order/position preservation (CP3-014) already ran."""
    checks = []

    def add(rule_id, problems, message):
        checks.append(CheckResult(rule_id=rule_id, status=CheckStatus.FAIL if problems else CheckStatus.PASS,
                                  message=" / ".join(problems) if problems else message))

    if plan.planning_status == Agent3PlanningStatus.AUTOMATION_SUPPORT_EXTENSION_REQUIRED:
        return Checkpoint3Result(status=CheckStatus.REVIEW,
            candidate_status=AutomationCandidateStatus.AUTOMATION_SUPPORT_EXTENSION_REQUIRED,
            checks=[CheckResult(rule_id="CP3-000", status=CheckStatus.REVIEW,
                message="기능 연결표 또는 실제 화면에 없는 항목이 있어 지원 범위 확장이 필요합니다: " + " / ".join(plan.extension_reasons))])
    add("CP3-001", [] if plan.tc_id == tc.tc_id else ["승인된 TC와 계획의 ID가 다릅니다."], "승인된 TC ID를 유지합니다.")
    bindings = resolve_product_bindings(tc, observation)
    add("CP3-002", list(bindings.extension_reasons), "모든 조작·관찰 이름이 기능 연결표와 실제 화면에 있습니다.")
    expected = [item.result_id for item in tc.expected_results]
    mapped = [item.result_id for item in plan.assertions]
    add("CP3-003", [] if sorted(expected) == sorted(mapped) else ["기대결과와 확인이 하나씩 연결되지 않았습니다."],
        "기대결과마다 확인이 하나씩 있습니다.")
    add("CP3-006A", [] if any(a.phase == AutomationPhase.TEST for a in plan.actions) else ["시험 조작이 없습니다."],
        "준비·시험·복원 조작이 승인된 순서대로 있습니다.")
    restore_errors = [*product_spec_errors(tc), *(_structured_restoration_errors(tc) if tc.restoration is not None else [])]
    if tc.state_effect is None or tc.restore_required != (tc.state_effect != TcStateEffect.READ_ONLY):
        restore_errors.append("상태 변경 유형과 복원 필요 여부가 다릅니다.")
    if tc.state_effect == TcStateEffect.BLOCKED_CHANGE and not any(
            a.observation_layer == ObservationLayer.INTERNAL_STATE for a in plan.assertions):
        restore_errors.append("차단 시험에는 대상의 내부 상태 확인이 필요합니다.")
    add("CP3-006C", restore_errors, "준비 전 저장 상태로 되돌리고 전체 상태를 비교하는 계획입니다.")
    failed = any(check.status == CheckStatus.FAIL for check in checks)
    return Checkpoint3Result(status=CheckStatus.FAIL if failed else CheckStatus.PASS,
        candidate_status=AutomationCandidateStatus.REVISION_REQUIRED if failed else AutomationCandidateStatus.READY_FOR_EXECUTION,
        checks=checks)


# --- Actual screen observation -------------------------------------------------

def inspect_product_ui(target_html: Path, tc) -> UiObservation:
    """Open the real page read-only and confirm that every static position exists once."""
    from qa_pipeline_agent3 import Agent3Error, AutomationInterfaceUnavailable, _observed_action_hint
    target = target_html.resolve()
    if not target.is_file() or target.suffix.casefold() != ".html":
        raise Agent3Error("--target-html must point to an existing local HTML file.")
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, sync_playwright
    data, wanted = product_map(), {}
    for op in tc.execution_spec.operations:
        entry, param, problem = _resolve("actions", op.target)
        if problem is None and not entry.get("dynamic"):
            wanted.setdefault(_action_selector(entry, param), entry)
    elements, missing, shown = [], [], None
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_context().new_page()
            page.goto(target.as_uri(), wait_until="load")
            try:
                page.wait_for_function("() => " + data["ready"], timeout=5000)
            except PlaywrightTimeoutError:
                raise AutomationInterfaceUnavailable("이 화면에는 새 기능 연결표가 쓰는 내부 읽기 창구(window.__v2)가 없습니다.") from None
            for selector, entry in sorted(wanted.items(), key=lambda item: item[1]["window"] or ""):
                locator = page.locator(selector)
                count = locator.count()
                if count != 1:
                    missing.append(f"{selector} ({count}개)")
                    continue
                if entry["window"] != shown:
                    if shown:
                        page.locator(data["windows"][shown]["close"]).click()
                    shown = entry["window"]
                    page.locator(data["windows"][shown]["open"]).click()
                meta = locator.evaluate("""el => ({tag: el.tagName.toLowerCase(), role: el.getAttribute('role'),
                    input_type: el.tagName.toLowerCase() === 'input' ? el.type : null, has_click_handler: typeof el.onclick === 'function'})""")
                elements.append(ObservedUiElement(selector=selector, match_count=count, tag=meta["tag"],
                    text=(locator.inner_text() or "").strip()[:300], visible=locator.is_visible(), enabled=locator.is_enabled(),
                    action_hint=_observed_action_hint(**meta), role=meta["role"], input_type=meta["input_type"]))
            title = page.title()
        finally:
            browser.close()
    if missing:
        raise AutomationInterfaceUnavailable("실제 화면에서 하나로 정해지지 않는 위치: " + ", ".join(missing))
    return UiObservation(target_file=target.name, target_sha256=_sha256_file(target), page_title=title,
        elements=elements, harness_keys=["devices"], observed_at=datetime.now(timezone.utc).isoformat())


# --- Facts for reviewers (what the program will do, never a result) -------------

def product_interface_facts(tc) -> dict[str, Any]:
    def described(kind, target):
        entry, _, problem = _resolve(kind, target)
        return {"target": target, "meaning": entry["meaning"] if entry else None, "supported": problem is None}
    spec = tc.execution_spec
    return {
        "contract": PRODUCT_MAP_CONTRACT, "trial_success_proved": False,
        "applies_instead_of": "이 TC에는 단일 장비·다섯 관제점용 실행 설명 대신 아래 설명이 적용됩니다. control_path는 실제 조작 경로(중앙/현장/API=NOT_APPLICABLE)입니다.",
        "operations": [{"action_id": op.action_id, "phase": op.phase.value, "value": op.value, **described("actions", op.target)} for op in spec.operations],
        "verifications": [{"result_id": v.result_id, "observation_layer": v.observation_layer.value, "after_action_id": v.after_action_id,
                           **described("readers", v.target)} for v in spec.verifications],
        "precondition_verifications": [{"index": i, "source_text": c.source_text, "expected_value": c.expected_value,
                                        **described("readers", c.observation_target)} for i, c in enumerate(spec.precondition_verifications)],
        "no_wait": ".no_wait 조작 뒤에는 기다리지 않고 다음 조작을 누릅니다. 두 조작 사이에는 화면의 시계(타이머)를 멈춰 컴퓨터가 느려도 그 상태가 먼저 끝나지 않게 하고, 두 번째 조작 직후 다시 흐르게 합니다. 화면이 두 번째 조작을 받는 순간에 처리 중·재부팅 중이었는지 기록하며, 아니었으면 제품 판정 없이 실행 오류로 멈춥니다.",
        "windows": "필요한 창은 프로그램이 조작·관찰 직전에 열고, 다른 창은 닫습니다. TC에 창 조작이 없어도 빠진 것이 아닙니다.",
        "timing": f"조작마다(no_wait 제외) 명령 처리가 끝나기를 기다립니다. 확인은 최대 {_MATCH_SECONDS}초까지 기대값과 맞기를 기다린 뒤, "
                  f"상태를 바꾸는 TC는 {_HOLD_SECONDS}초 동안 값이 유지되는지 더 봅니다. 늦게 바뀌는 값(0.3~1.5초)도 이 안에서 잡습니다. "
                  "값 확인만으로는 기한을 판정하지 않습니다. 기한은 command.finished_within 확인이 화면 안에서 누른 순간부터 잰 시간으로 판정합니다.",
        "notification": "연결한 조작 뒤에 뜬 안내를 모두 모아 봅니다. 3초 뒤 사라지거나 다음 안내가 덮어도 놓치지 않습니다. "
                        "notification.toast.warning은 경고 모양으로 뜬 안내만 세므로 성공 안내로는 통과하지 않습니다.",
        "unchanged_reference": "'나머지 장비는 그대로'의 기준은 준비를 마치고 첫 시험 조작을 하기 직전의 값입니다.",
        "restoration": {"planned": tc.restore_required, "capture_timing": "BEFORE_SETUP", "comparison_timing": "AFTER_RESTORE",
            "behavior": "준비 전 화면 저장 상태를 기록하고, 시험 뒤(준비나 시험이 실패해도) 그 저장 상태로 되돌려 화면을 새로 엽니다. "
                        "장비 전체 값·카드 표시·그룹·예약·이력·시험 시계·선택·통신 상태·사용 권한·온도 단위를 준비 전 기록과 비교하고, 연결된 ER 관찰값과 연결된 준비 확인 값도 각각 비교합니다. "
                        "준비로 만든 그룹·예약·대기값도 이 비교에 들어갑니다. 다르면 시험은 실패합니다."},
    }


def product_interface_review_facts(cases) -> dict[str, Any]:
    """Interface evidence for reviewing many TCs at once.

    The TCs already carry their operations, values and timing. Here each connected
    name is explained once, however many TCs use it.
    """
    common: dict[str, Any] = {}
    names: dict[str, dict[str, Any]] = {"actions": {}, "readers": {}}
    for tc in cases:
        facts = product_interface_facts(tc)
        for kind, keys in (("actions", ("operations",)), ("readers", ("verifications", "precondition_verifications"))):
            for key in keys:
                for entry in facts.pop(key):
                    names[kind][entry["target"]] = {"meaning": entry["meaning"], "supported": entry["supported"]}
        facts["restoration"] = {k: v for k, v in facts["restoration"].items() if k != "planned"}
        common = facts
    if common:
        common["how_to_read"] = ("TC의 execution_spec에 적힌 target·observation_target의 뜻은 PRODUCT_INTERFACE/actions(조작)와 "
                                 "PRODUCT_INTERFACE/readers(확인)에 이름별로 한 번씩 있습니다. supported가 false면 연결표에 없는 이름입니다. "
                                 "복원 여부는 TC의 restore_required를 봅니다.")
    return {"common": common, **names}


# --- Compiler -------------------------------------------------------------------

_RUNTIME = '''
def _read(page, expression, param=None, ref=None):
    # Read-only JavaScript declared in the product feature map.
    return page.evaluate("([param, ref]) => { " + LIBRARY + " return (" + expression + "); }", [param, ref])


def _use_window(page, name):
    # Only one pop-up is open at a time: an open one covers the cards behind it.
    # One question for all of them: a short state must not end while we ask.
    opened = page.evaluate('windows => Object.keys(windows).filter(name => document.querySelector(windows[name].opened))', WINDOWS)
    for other in opened:
        if other != name:
            page.locator(WINDOWS[other]['close']).click()
            page.wait_for_selector(WINDOWS[other]['opened'], state='detached')
    if name and name not in opened:
        page.locator(WINDOWS[name]['open']).click()
        page.wait_for_selector(WINDOWS[name]['opened'])


def _settle(page):
    page.wait_for_timeout(50)
    deadline = monotonic() + 4.0
    while _read(page, BUSY):
        if monotonic() >= deadline:
            print('COMMAND_SETTLE_TIMEOUT')
            return
        page.wait_for_timeout(50)


def _ready(page):
    page.wait_for_function('() => ' + READY, timeout=5000)
    page.wait_for_timeout(300)  # the page saves its state in small batches


def _watch_notifications(page):
    page.evaluate("""selector => {
        window.__qaNotifications = [];
        const box = document.querySelector(selector);
        if (!box) return;
        new MutationObserver(records => {
            for (const record of records) {
                const text = [...record.addedNodes].map(node => node.textContent).join('').trim();
                if (text) window.__qaNotifications.push({text, classes: [...box.classList]});
            }
        }).observe(box, {childList: true, subtree: true});
    }""", NOTIFICATION)


def _notifications(page, only_class=None):
    # The style is read together with the text, before the next message replaces it.
    return [item['text'] if only_class is None or only_class in item['classes'] else None
            for item in page.evaluate('() => window.__qaNotifications || []')]


def _watch_commands(page):
    # Time the linked operation inside the page: from the click to the last
    # moment a command was still being processed. Short-lived marks are kept.
    page.evaluate("() => { " + LIBRARY + """
        window.__qaCommand = {armed: false, started: null, elapsed: 0, shown: []};
        const command = window.__qaCommand;
        document.addEventListener('click', () => {
            if (!command.armed) return;
            Object.assign(command, {armed: false, started: performance.now(), elapsed: 0, shown: []});
        }, true);
        setInterval(() => {
            if (command.started === null || !(""" + COMMAND['pending'] + """)) return;
            command.elapsed = performance.now() - command.started;
            command.shown = [...new Set([...command.shown, ...(""" + COMMAND['shown'] + """)])];
        }, 20);
    }""")


def _open_again(page, held=False):
    # Messages seen before the page was opened again stay in the record.
    seen = page.evaluate('() => window.__qaNotifications || []')
    page.reload(wait_until='commit')
    if held:
        page.clock.resume()
    page.wait_for_load_state('load')
    _ready(page)
    _watch_notifications(page)
    _watch_commands(page)
    page.evaluate('seen => { window.__qaNotifications.unshift(...seen); }', seen)


def _arm_command(page):
    page.evaluate('() => { window.__qaCommand.armed = true; }')


def _set_temperature(page, target, strict):
    def shown():
        match = re.search(r'-?\\d+(?:\\.\\d+)?', page.locator('#det-temp-display').inner_text())
        return float(match.group()) if match else None
    for _ in range(40):
        before = shown()
        if before == target:
            return
        if before is None:
            break
        page.locator('#det-temp-up-btn' if before < target else '#det-temp-down-btn').click()
        if shown() == before:
            break
    if strict:
        raise RuntimeError(f'temperature preparation stopped: target={target}, actual={shown()}')


def _watch_state(page, expression):
    # Record the state at the moment the page receives the operation, not before it.
    page.evaluate("""() => {
        const read = () => { window.__qaStateDuring = !!(%s); };
        read();
        for (const type of ['click', 'input', 'change']) window.addEventListener(type, read, true);
    }""" % expression)


def _act(page, kind, selector, value=None, window=None, method=None, button=None, state=None, strict=False, timed=False,
         wait=True, during=None):
    _use_window(page, window)
    if not wait:
        # Hold the page's own timers until the next operation, so that a slow computer
        # cannot let the short state (0.3 s or more) end between the two operations.
        page.clock.pause_at(page.evaluate('() => Date.now()') / 1000 + 1)  # seconds, not milliseconds
    if during:
        _watch_state(page, during)
    if timed:
        _arm_command(page)
    target = page.locator(selector) if method not in ('saved_state', 'reload') else None
    if method == 'saved_state':
        # A starting state that the page keeps but offers no control for.
        # Let the page finish saving, change that one saved item and open the page again.
        _settle(page)
        page.wait_for_timeout(300)
        page.evaluate('([key, value]) => localStorage.setItem(key, value)', [state, str(value)])
        _open_again(page)
    elif method == 'reload':
        if during:
            in_state = page.evaluate('() => window.__qaStateDuring')
        else:
            page.wait_for_timeout(300)  # the page saves its state in small batches
        _open_again(page, held=bool(during))
    elif method == 'toggle_button':
        if target.is_checked() != (kind == 'CHECK'):
            page.locator(button).click(position={'x': 60, 'y': 12})
    elif method == 'toggle_state':
        if bool(_read(page, state)) != (kind == 'CHECK'):
            target.click()
    elif method == 'keys':
        target.click()
        page.keyboard.press('Control+A')
        page.keyboard.press('Delete')
        page.keyboard.type(str(value))
    elif kind == 'SET_TEMPERATURE':
        _set_temperature(page, float(value), strict)
    elif kind == 'FILL':
        target.fill(str(value))
    elif kind == 'SELECT_OPTION':
        target.select_option(str(value))
    elif kind == 'CHECK':
        target.check()
    elif kind == 'UNCHECK':
        target.uncheck()
    else:
        target.click()
    if during:
        if method != 'reload':
            in_state = page.evaluate('() => window.__qaStateDuring')
            page.clock.resume()
        if not in_state:
            # The state under test was gone: this run says nothing about the product.
            raise RuntimeError('STATE_ALREADY_FINISHED: the state under test ended before this operation')
    if wait:
        _settle(page)


def _observe(page, reader, reference, since):
    if reader['kind'] == 'NOTIFICATION':
        return [text for text in _notifications(page, reader['only_class'])[since:] if text is not None]
    return _read(page, reader['js'], reader['param'], reference)


def _matches(reader, actual, expected):
    if reader['compare'] == 'ANY':
        return bool(actual)
    if reader['compare'] == 'CONTAINS':
        texts = actual if isinstance(actual, list) else [actual or '']
        return any(expected in text for text in texts)
    return _qa_values_equal(actual, expected)


def _check(page, checks, reference, since, hold):
    # Wait for delayed values, then keep watching: a value that must stay
    # unchanged already matches at 0 s. Notifications disappear by themselves.
    mismatches = []
    watched = not hold
    for window in dict.fromkeys(check['reader']['window'] for check in checks):
        group = [check for check in checks if check['reader']['window'] == window]
        if window:
            _use_window(page, window)

        def look():
            for check in group:
                check['actual'] = _observe(page, check['reader'], reference, since)
                check['matched'] = _matches(check['reader'], check['actual'], check['expected'])
            return all(check['matched'] for check in group)

        deadline = monotonic() + MATCH_SECONDS
        while not look() and monotonic() < deadline:
            page.wait_for_timeout(50)
        if not watched and all(check['matched'] for check in group):
            deadline = monotonic() + HOLD_SECONDS
            while look() and monotonic() < deadline:
                page.wait_for_timeout(50)
        watched = True
        for check in group:
            observation = {'version': 'assertion-observations-1.0', 'run_id': RUN_ID, 'tc_id': TC_ID, 'target_device_id': 1,
                           'assertion': check['assertion'], 'actual': check['actual'], 'matched': check['matched']}
            print('QA_ASSERTION_OBSERVED: ' + json.dumps(observation, ensure_ascii=True, allow_nan=False))
            if not check['matched']:
                mismatches.append(f"{check['assertion']['result_id']} expected={check['expected']!r} actual={check['actual']!r}")
    return mismatches


def _verify_preconditions(page, checks, reference):
    errors = []
    deadline = monotonic() + MATCH_SECONDS
    while True:
        errors, values = [], []
        for index, check in enumerate(checks, start=1):
            if check['reader']['window']:
                _use_window(page, check['reader']['window'])
            actual = _observe(page, check['reader'], reference, 0)
            values.append((index, actual))
            if not _matches(check['reader'], actual, check['expected']):
                errors.append(f"check {index} expected={check['expected']!r} actual={actual!r}")
        if not errors or monotonic() >= deadline:
            break
        page.wait_for_timeout(100)
    for index, actual in values:
        print('PRECONDITION_OBSERVED: ' + str(index) + ' ' + repr(actual))
    if errors:
        raise AssertionError('PRECONDITION_NOT_MET: ' + ' | '.join(errors))
    print('PRECONDITIONS_VERIFIED: ' + str(len(checks)))


def _baseline(page, readers):
    # Everything that restoration must bring back, read before any preparation.
    reference = _read(page, REFERENCE)
    values = {}
    for result_id, reader in readers.items():
        if reader['window']:
            _use_window(page, reader['window'])
        values[result_id] = _observe(page, reader, reference, 0)
    _use_window(page, None)
    storage = page.evaluate('() => Object.entries(localStorage)')
    return {'reference': reference, 'values': values, 'storage': storage, 'state': _read(page, SNAPSHOT)}


def _restore_saved_state(page, original, readers):
    # Put the saved state back, open the page again and compare the whole state.
    _settle(page)
    page.add_init_script("(entries => { localStorage.clear(); for (const [key, value] of entries) localStorage.setItem(key, value); })("
                         + json.dumps(original['storage']) + ");")
    page.reload(wait_until='load')
    _ready(page)
    current = _read(page, SNAPSHOT)
    problems = [f'{name} differs from the state before preparation'
                for name in original['state'] if not _qa_values_equal(current.get(name), original['state'][name])]
    for result_id, reader in readers.items():
        if reader['window']:
            _use_window(page, reader['window'])
        actual = _observe(page, reader, original['reference'], 0)
        if not _qa_values_equal(actual, original['values'][result_id]):
            problems.append(f"{result_id} baseline={original['values'][result_id]!r}, actual={actual!r}")
    return problems

'''


def _runtime_source() -> str:
    from qa_pipeline_agent3 import _TYPED_VALUE_COMPARISON_HELPER
    data = product_map()
    constants = {"LIBRARY": " ".join(data["library"]), "WINDOWS": data["windows"], "READY": data["ready"], "BUSY": data["busy"],
                 "NOTIFICATION": data["notification"], "COMMAND": data["command"], "REFERENCE": data["reference"], "SNAPSHOT": data["snapshot"],
                 "MATCH_SECONDS": _MATCH_SECONDS, "HOLD_SECONDS": _HOLD_SECONDS}
    return "\n".join(f"{name} = {value!r}" for name, value in constants.items()) + "\n" + _TYPED_VALUE_COMPARISON_HELPER + _RUNTIME


def _reader_literal(target, compare) -> dict[str, Any]:
    entry, param, problem = _resolve("readers", target)
    if problem:
        raise ValueError(problem)
    return {"kind": "NOTIFICATION" if entry["layer"] == "NOTIFICATION" else "READ", "js": entry["js"],
            "param": param, "window": entry["window"], "compare": compare, "only_class": entry.get("only_class")}


def compile_product_candidate(run_id: str, tc, plan) -> str:
    """Emit the approved operations and checks as one standalone test file."""
    from qa_pipeline_agent3 import Agent3Error, _safe_comment, tc_plan_handoff_errors
    problems = [*tc_plan_handoff_errors(tc, plan), *product_spec_errors(tc)]
    if problems or plan.planning_status != Agent3PlanningStatus.READY:
        raise Agent3Error("TC 실행 정의 인계 오류: " + " / ".join(problems or ["실행할 수 없는 계획"]))
    spec = tc.execution_spec
    by_action: dict[str, list[dict[str, Any]]] = {}
    assertions = {a.result_id: a for a in plan.assertions}
    for check in spec.verifications:
        compare, expected = {
            AssertionStrategy.TOAST_VISIBLE: ("ANY", None),
            AssertionStrategy.UI_TEXT_CONTAINS: ("CONTAINS", check.expected_text),
        }.get(check.strategy, ("EQUALS", check.expected_value))
        by_action.setdefault(check.after_action_id, []).append({
            "assertion": assertions[check.result_id].model_dump(mode="json"),
            "reader": _reader_literal(check.target, compare), "expected": expected})
    restorable = {check.result_id: _reader_literal(check.target, "EQUALS") for check in spec.verifications
                  if check.observation_layer != ObservationLayer.NOTIFICATION}
    preconditions = [{"reader": _reader_literal(c.observation_target, "CONTAINS" if c.read_kind == PreconditionReadKind.UI_TEXT else "EQUALS"),
                      "expected": c.expected_value} for c in spec.precondition_verifications]
    # A preparation check linked to a restore check is read before preparation and after restoration, like an ER.
    linked_checks = sorted({i for c in plan.restore_confirmations for i in c.precondition_indexes})
    restorable.update({f"PRE-{i + 1:03d}": _reader_literal(spec.precondition_verifications[i].observation_target, "EQUALS")
                       for i in linked_checks})
    hold = tc.state_effect != TcStateEffect.READ_ONLY
    pad = "            "
    test_name = f"test_{tc.tc_id.lower().replace('-', '_')}"
    held = any(_resolve("actions", op.target)[0].get("no_wait") for op in spec.operations)
    lines = ["from __future__ import annotations", "", "import json", "import os", "import re", "from pathlib import Path",
             "from time import monotonic", "", "from playwright.sync_api import sync_playwright", "",
             f"# RUN_ID: {run_id}", f"# SOURCE_TC: {tc.tc_id}", f"RUN_ID = {run_id!r}", f"TC_ID = {tc.tc_id!r}",
             "TARGET_URL = os.environ['QA_TARGET_URL']", "EVIDENCE_DIR = Path(os.environ['QA_EVIDENCE_DIR'])", "",
             *_runtime_source().splitlines(), "",
             f"RESTORABLE = {restorable!r}", "", "",
             f"def {test_name}():",
             "    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)",
             "    mismatches, restore_problems = [], []",
             "    original, completed, captured = None, False, False",
             "    with sync_playwright() as playwright:",
             "        browser = playwright.chromium.launch(headless=True)",
             "        context = browser.new_context()",
             "        context.tracing.start(screenshots=True, snapshots=True, sources=True)",
             "        page = context.new_page()",
             "        page.set_default_timeout(5000)",
             "        try:",
             *([f"{pad}page.clock.install()"] if held else []),
             f"{pad}page.goto(TARGET_URL, wait_until='load')",
             f"{pad}_ready(page)",
             f"{pad}original = _baseline(page, RESTORABLE)",
             f"{pad}_watch_notifications(page)",
             f"{pad}_watch_commands(page)"]
    testing, during = False, None

    def start_test():
        for check, source in zip(preconditions, spec.precondition_verifications):
            lines.append(f"{pad}# PRECONDITION: {_safe_comment(source.source_text)}")
        if preconditions:
            lines.append(f"{pad}_verify_preconditions(page, {preconditions!r}, original['reference'])")
        lines.append(f"{pad}reference = _read(page, REFERENCE)")

    for op in spec.operations:
        if op.phase == AutomationPhase.RESTORE:
            continue
        if op.phase == AutomationPhase.TEST and not testing:
            testing = True
            start_test()
        entry, param, _ = _resolve("actions", op.target)
        arguments = {"value": op.value, "window": entry["window"], "method": entry.get("method"), "button": entry.get("button"),
                     "state": entry["state"].replace("{param}", param or "") if entry.get("state") else None}
        extra = "".join(f", {name}={value!r}" for name, value in arguments.items() if value is not None)
        if op.phase == AutomationPhase.PRECONDITION and entry["type"] == "SET_TEMPERATURE":
            extra += ", strict=True"
        lines.append(f"{pad}# {op.action_id} {op.phase.value} {_safe_comment(op.target)}: {_safe_comment(op.source_text)}")
        checks = by_action.get(op.action_id)
        if checks:
            lines.append(f"{pad}since = len(_notifications(page))")
            extra += ", timed=True"
        if during:
            extra += f", during={during!r}"
        during = entry.get("no_wait")
        if during:
            extra += ", wait=False"
        lines.append(f"{pad}_act(page, {entry['type']!r}, {_action_selector(entry, param)!r}{extra})")
        if checks:
            lines.extend(f"{pad}# EXPECTED_RESULT: {check['assertion']['result_id']}" for check in checks)
            lines.append(f"{pad}mismatches += _check(page, {checks!r}, reference, since, hold={hold})")
    lines += [f"{pad}page.screenshot(path=str(EVIDENCE_DIR / 'trial-final.png'), full_page=True)",
              f"{pad}captured = True",
              f"{pad}print('QA_ASSERTIONS_COMPLETE: ' + json.dumps({{'version': 'assertion-observations-1.0', 'run_id': RUN_ID, 'tc_id': TC_ID}}))",
              f"{pad}assert not mismatches, 'PRODUCT_MISMATCH: ' + ' | '.join(mismatches)",
              f"{pad}completed = True",
              "        except Exception:",
              f"{pad}if not captured:",
              f"{pad}    try:",
              f"{pad}        page.screenshot(path=str(EVIDENCE_DIR / 'trial-final.png'), full_page=True)",
              f"{pad}    except Exception:",
              f"{pad}        print('EVIDENCE_CAPTURE_FAILED: failure screenshot unavailable')",
              f"{pad}raise",
              "        finally:",
              f"{pad}try:"]
    if tc.restore_required:
        restore = next(op for op in spec.operations if op.phase == AutomationPhase.RESTORE)
        linked = ",".join(sorted({rid for c in plan.restore_confirmations for rid in c.result_ids}))
        lines += [f"{pad}    if original is None:",
                  f"{pad}        print('RESTORE_STATUS: NOT_STARTED')",
                  f"{pad}    else:",
                  f"{pad}        # {restore.action_id} RESTORE {restore.target}: {_safe_comment(restore.source_text)}",
                  f"{pad}        restore_problems = _restore_saved_state(page, original, RESTORABLE)",
                  f"{pad}        print('RESTORE_STATUS: ' + ('FAILED' if restore_problems else 'RESTORED'))",
                  f"{pad}        if not restore_problems:",
                  f"{pad}            print('RESTORE_CONFIRMATIONS_VERIFIED: ' + {linked!r})",
                  f"{pad}except Exception as error:",
                  f"{pad}    restore_problems.append(f'exception={{type(error).__name__}}: {{error}}')",
                  f"{pad}    print('RESTORE_STATUS: FAILED')"]
    else:
        lines += [f"{pad}    print('RESTORE_STATUS: NOT_REQUIRED')"]
    lines += [f"{pad}finally:",
              f"{pad}    try:",
              f"{pad}        context.tracing.stop(path=str(EVIDENCE_DIR / 'trial-trace.zip'))",
              f"{pad}    finally:",
              f"{pad}        browser.close()",
              f"{pad}if restore_problems:",
              f"{pad}    print('RESTORE_MISMATCH: ' + ' | '.join(restore_problems))",
              f"{pad}    if completed:",
              f"{pad}        raise AssertionError('RESTORE_MISMATCH: ' + ' | '.join(restore_problems))",
              ""]
    return "\n".join(lines)


__all__ = [name for name in globals() if not name.startswith("__")]
