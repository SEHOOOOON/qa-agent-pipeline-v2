"""새 기능(그룹·예약·API·현장·이력) TC가 기능 연결표로 준비·시험·복원·판정까지 가는지 확인합니다."""

import json

import pytest

from pipeline_test_support import *
from qa_pipeline_agent3 import ControllerMapAgent3, compile_automation_candidate, evaluate_agent3_eligibility
from types import SimpleNamespace

from qa_pipeline_feature_map import *

V1 = REPO_ROOT / "product_baseline/virtual-controller.html"
V2 = REPO_ROOT / "product_v2/virtual-controller.html"
RESTORE, COMPARE = "준비 전 저장 상태로 되돌린다.", "장비·그룹·예약·이력이 준비 전과 같은지 확인한다."
COMPARE_START = "준비에서 확인한 나머지 시작 상태를 준비 전 관찰값과 비교한다."


def tc(prepare, starts, tests, checks, *, effect="STATE_CHANGE", path="CENTRAL"):
    """prepare/tests: (type, target, value). starts: (kind, target, expected).
    checks: (조작 번호, layer, strategy, target, expected)."""
    pre = [f"준비 {i}: {t} {v}" for i, (_, t, v) in enumerate(prepare, 1)]
    known = [f"시작 상태 {i}: {t}={v}" for i, (_, t, v) in enumerate(starts, 1)]
    steps = [f"시험 {i}: {t} {v}" for i, (_, t, v) in enumerate(tests, 1)]
    changes = effect != "READ_ONLY"
    phases = [("PRECONDITION", *op, text) for op, text in zip(prepare, pre)] + [("TEST", *op, text) for op, text in zip(tests, steps)]
    if changes:
        phases.append(("RESTORE", "RESTORE_SAVED_STATE", "page.restore", None, RESTORE))
    operations = [dict(action_id=f"ACT-{i:03d}", phase=p, action_type=k, target=t, value=v, source_text=s)
                  for i, (p, k, t, v, s) in enumerate(phases, 1)]
    results, verifications = [], []
    for i, (step, layer, strategy, target, expected) in enumerate(checks, 1):
        rid = f"ER-{i:03d}"
        results.append(dict(result_id=rid, statement=f"{target} 결과가 {expected}이다.", source_condition_ids=["COND-001"],
                            verify_after_step=steps[step - 1], observation_layer=layer, observation_target=target))
        verifications.append(dict(result_id=rid, observation_layer=layer, strategy=strategy, target=target,
            after_action_id=f"ACT-{len(prepare) + step:03d}",
            **({"expected_text": expected} if strategy == "UI_TEXT_CONTAINS" else {} if expected is None else {"expected_value": expected})))
    lasting = [r["result_id"] for r in results if r["observation_layer"] != "NOTIFICATION"]
    restoration = dict(operation_steps=[RESTORE] if changes else [], confirmations=[dict(source_text=COMPARE, result_ids=lasting,
        comparisons=[dict(result_id=r, source_excerpt=COMPARE, basis="OBSERVED_BASELINE") for r in lasting])] if changes else [], verify_when="AFTER_RESTORE")
    unread = [i for i, (_, target, _) in enumerate(starts) if target not in {c[3] for c in checks}]
    if changes and unread:
        restoration["confirmations"].append(dict(source_text=COMPARE_START, precondition_indexes=unread))
    return pipeline.ProductTestCaseCandidate(
        tc_id="TC-CAND-001", title="새 기능 시험", purpose="CHANGE_VALIDATION", test_type="NORMAL", requirement_ids=["REQ-GRP-005"],
        source_condition_ids=["COND-001"], control_path=path, target_role="PRIMARY_TEST_DEVICE",
        test_data={}, preconditions=pre + known or ["화면이 열려 있다."],
        steps=steps, expected_results=results, restore_required=changes, state_effect=effect,
        restore_steps=restoration["operation_steps"] + [c["source_text"] for c in restoration["confirmations"]], restoration=restoration, automation_candidate=True,
        automation_reason="기능 연결표에 있는 조작과 관찰입니다.",
        execution_spec=dict(binding_contract="product-map-1.0", operations=operations, verifications=verifications,
            precondition_verifications=[dict(source_text=s, read_kind=k, observation_target=t, expected_value=v)
                                        for (k, t, v), s in zip(starts, known)]))


def run(target, tmp_path, case):
    assert evaluate_agent3_eligibility(case).status.value == "ELIGIBLE"
    observation = inspect_product_ui(target, case)
    plan = ControllerMapAgent3().plan(case, observation, {}).plan
    code = compile_automation_candidate("RUN-LOCAL-MAP", case, plan)
    checks = [*pipeline.evaluate_checkpoint3_plan(case, plan, observation).checks, *pipeline.evaluate_compiled_candidate(case, code)]
    assert not [c.message for c in checks if c.status != CheckStatus.PASS]
    code_file = tmp_path / "test_candidate.py"
    code_file.write_text(code, encoding="utf-8")
    trial = pipeline.run_candidate_trial(code_file, target, tmp_path / "evidence", timeout_seconds=90)
    return trial.outcome, (tmp_path / "evidence" / trial.stdout_file).read_text(encoding="utf-8")


def broken(tmp_path, old, new):
    """고장 낸 화면 사본. old가 없으면 화면 끝에 new를 더합니다."""
    text = V2.read_text(encoding="utf-8")
    assert old is None or text.count(old) == 1
    page = tmp_path / "broken.html"
    page.write_text(text + new if old is None else text.replace(old, new), encoding="utf-8")
    return page


def group_case():
    return tc(
        [("CHECK", "group.member.check:1", None), ("CHECK", "group.member.check:2", None), ("FILL", "group.name", "회의실"),
         ("CLICK", "group.save", None), ("CHECK", "selection.multiple", None),
         ("CHECK", "selection.include:1", None), ("CHECK", "selection.include:2", None), ("UNCHECK", "selection.exclude:4", None),
         ("CLICK", "status.stop", None), ("SET_MODE", "mode.cool", "COOL"), ("SET_TEMPERATURE", "temperature.set", 24),
         ("APPLY_COMMANDS", "command.apply", None), ("SET_MODE", "mode.heat", "HEAT"), ("SET_TEMPERATURE", "temperature.set", 26)],
        [("INTERNAL_VALUE", "group.members:회의실", "1,2"), ("INTERNAL_VALUE", "device.status:1", "STOP"),
         ("INTERNAL_VALUE", "device.mode:2", "COOL"), ("UI_VALUE", "panel.mode", "HEAT"),
         ("INTERNAL_VALUE", "device.selected:4", False)],
        [("CLICK", "bulk.on:G:회의실", None)],
        [(1, layer, kind, target, value) for number in (1, 2)
         for field, value in (("status", "OPERATION"), ("mode", "COOL"), ("setTemp", 24))
         for layer, kind, target in (("UI", "UI_VALUE_EQUALS", f"card.{field}:{number}"),
                                     ("INTERNAL_STATE", "INTERNAL_VALUE_EQUALS", f"device.{field}:{number}"))]
        + [(1, "UI", "UI_VALUE_EQUALS", "cards.unchanged_except:1,2", True),
           (1, "INTERNAL_STATE", "INTERNAL_VALUE_EQUALS", "devices.unchanged_except:1,2", True),
           (1, "INTERNAL_STATE", "INTERNAL_VALUE_EQUALS", "command.finished_within:1700", True),
           (1, "UI", "UI_VALUE_EQUALS", "card.processing_shown:2", True)])


def schedule_case(text="2-"):
    return tc([], [("INTERNAL_VALUE", "schedule.count", 0)],
        [("CHECK", "schedule.day.check:1", None), ("FILL", "schedule.name", "아침"), ("FILL", "schedule.time", "07:00"),
         ("SELECT_OPTION", "schedule.power", "OPERATION"), ("FILL", "schedule.temperature", text), ("CLICK", "schedule.add", None)],
        [(6, "NOTIFICATION", "TOAST_VISIBLE", "notification.toast", None),
         (6, "UI", "UI_VALUE_EQUALS", "schedule.rows", 0), (6, "INTERNAL_STATE", "INTERNAL_VALUE_EQUALS", "schedule.count", 0)],
        effect="BLOCKED_CHANGE")


def api_case():
    return tc([], [],
        [("SELECT_OPTION", "api.method", "PATCH"), ("FILL", "api.path", "/api/devices/1"), ("SELECT_OPTION", "api.role", "VIEWER"),
         ("FILL", "api.body", '{"setTemp": 99}'), ("CLICK", "api.send", None)],
        [(5, "UI", "UI_VALUE_EQUALS", "api.status", 403), (5, "UI", "UI_VALUE_EQUALS", "api.error_code", "FORBIDDEN"),
         (5, "INTERNAL_STATE", "INTERNAL_VALUE_EQUALS", "devices.unchanged_except:none", True)],
        effect="BLOCKED_CHANGE", path="NOT_APPLICABLE")


def local_case():
    return tc([("SELECT_OPTION", "local.device", "3")], [], [("CLICK", "local.power.on", None), ("CLICK", "local.power.off", None)],
        [(2, "UI", "UI_VALUE_EQUALS", "card.status:3", "STOP"), (2, "INTERNAL_STATE", "INTERNAL_VALUE_EQUALS", "device.status:3", "STOP"),
         (2, "INTERNAL_STATE", "INTERNAL_VALUE_EQUALS", "history.contains:현장", True),
         (2, "UI", "UI_TEXT_CONTAINS", "history.list.text", "현장")], path="LOCAL")


def filter_case():
    return tc([], [("INTERNAL_VALUE", "device.locked:1", False)], [("SELECT_OPTION", "filter.state", "locked")],
              [(1, "UI", "UI_VALUE_EQUALS", "card.visible:1", False)], effect="READ_ONLY")


@pytest.mark.parametrize("case", [group_case, schedule_case, api_case, local_case, filter_case])
def test_new_functions_are_prepared_tested_and_restored(tmp_path, case):
    outcome, output = run(V2, tmp_path, case())
    assert outcome == TrialOutcome.PASS, output[-3000:]
    assert f"RESTORE_STATUS: {'NOT_REQUIRED' if case is filter_case else 'RESTORED'}" in output
    assert "COMMAND_SETTLE_TIMEOUT" not in output


# 켜기 1초 뒤 고르지 않은 장비 5가 한 번 바뀌는 고장
LATE = """<script>let once = 0; document.addEventListener('click', e => { if (e.target.closest('[data-quick]') && !once++)
  setTimeout(() => { window.__vccs.devices[4].fanSpeed = 'HIGH'; renderGrid(); }, 1000); }, true);</script>"""
# 화면을 다시 열면 장비 7의 온도가 달라지는 고장
FORGETS = """<script>window.addEventListener('load', () => { if (sessionStorage.opened) window.__vccs.devices[6].setTemp += 1;
  sessionStorage.opened = '1'; });</script>"""


@pytest.mark.parametrize("case, old, new, failed", [
    (group_case, "syncPanelFromSelectedDevice();   // 이미 같은 장비를 고른", "// 이미 같은 장비를 고른", "ER-003 ER-004 ER-005 ER-006 ER-009"),
    (group_case, None, LATE, "ER-013 ER-014"),
    (group_case, "const delay = 300 + ((j.id", "const delay = 1800 + ((j.id", "ER-015"),
    (group_case, "b.className = 'v2-badge'; b.textContent = '처리 중'; head.appendChild(b);", "", "ER-016"),
    (schedule_case, "if (document.getElementById('v2-sch-temp').validity.badInput)", "if (false)", "ER-002 ER-003"),
    (api_case, "if (method !== 'GET' && role === 'VIEWER') {", "if (false) {", "ER-001 ER-002"),
], ids=["pending_values_sent", "late_change_of_another_device", "command_takes_too_long", "processing_not_shown", "schedule_created_without_temperature", "permission_checked_late"])
def test_broken_page_is_reported_as_mismatch(tmp_path, case, old, new, failed):
    outcome, output = run(broken(tmp_path, old, new), tmp_path, case())
    assert outcome == TrialOutcome.PRODUCT_MISMATCH_CANDIDATE, output[-3000:]
    line = next(line for line in output.splitlines() if re.match(r"E\s.*PRODUCT_MISMATCH:", line))
    assert set(failed.split()) <= set(re.findall(r"ER-\d{3}", line))
    assert "RESTORE_STATUS: RESTORED" in output


def test_state_that_does_not_come_back_fails_the_trial(tmp_path):
    outcome, output = run(broken(tmp_path, None, FORGETS), tmp_path, api_case())
    assert outcome == TrialOutcome.AUTOMATION_ERROR
    assert "RESTORE_STATUS: FAILED" in output and "devices differs" in output


def viewer_case():
    return tc([("SELECT_OPTION", "session.role", "VIEWER")],
              [("INTERNAL_VALUE", "session.role", "VIEWER"), ("INTERNAL_VALUE", "device.status:1", "OPERATION")],
              [("CLICK", "device.select:1", None)], [(1, "INTERNAL_STATE", "INTERNAL_VALUE_EQUALS", "device.status:1", "OPERATION")],
              effect="BLOCKED_CHANGE")


@pytest.mark.parametrize("change, message", [
    ("missing", "(누락: session.role)"), ("twice", "정확히 한 번 연결"), ("has_er", "가리킬 수 있습니다")])
def test_start_state_without_an_er_needs_its_own_restore_check(change, message):
    """P2 IMP-021: 준비에서 바꾼 권한이 되돌아갔는지 TC에 적히지 않았다."""
    case = viewer_case()
    assert pipeline._structured_restoration_errors(case) == []
    if change == "missing":
        case.restoration.confirmations.pop()
        case.restore_steps.pop()
    else:
        case.restoration.confirmations[1].precondition_indexes = [0, 0] if change == "twice" else [0, 1]
    assert message in " ".join(pipeline._structured_restoration_errors(case))


def test_linked_start_state_is_read_again_after_restoration(tmp_path):
    outcome, output = run(V2, tmp_path, viewer_case())
    assert outcome == TrialOutcome.PASS and "RESTORE_STATUS: RESTORED" in output, output[-3000:]
    page = broken(tmp_path, None, """<script>window.addEventListener('load', () => {
      const n = Number(sessionStorage.opened || 0); sessionStorage.opened = n + 1; if (n) currentUserRole = 'VIEWER'; });</script>""")
    (tmp_path / "again").mkdir()
    outcome, output = run(page, tmp_path / "again", viewer_case())
    assert outcome == TrialOutcome.AUTOMATION_ERROR and "RESTORE_STATUS: FAILED" in output
    assert "PRE-001 baseline='ADMIN', actual='VIEWER'" in output, output[-3000:]


def test_missing_start_state_stops_before_the_test_action(tmp_path):
    case = schedule_case()
    case.execution_spec.precondition_verifications[0].expected_value = 1
    outcome, output = run(V2, tmp_path, case)
    assert outcome == TrialOutcome.AUTOMATION_ERROR and "PRECONDITION_NOT_MET" in output
    assert "QA_ASSERTION_OBSERVED" not in output.split("Captured stdout")[-1]


def test_page_without_the_new_functions_is_not_replaced_by_something_similar():
    with pytest.raises(pipeline.AutomationInterfaceUnavailable):
        inspect_product_ui(V1, api_case())


@pytest.mark.parametrize("change", [
    lambda s: setattr(s.operations[0], "target", "api.header"),                 # 없는 이름
    lambda s: setattr(s.operations[0], "target", "api.method:1"),               # 쓰지 않는 매개변수
    lambda s: setattr(s.operations[0], "value", "PUT"),                         # 고를 수 없는 값
    lambda s: setattr(s.operations[4], "value", 1),                             # 값을 쓰지 않는 조작
    lambda s: setattr(s.verifications[2], "target", "devices.unchanged_except:17"),
    lambda s: setattr(s.verifications[2], "target", "card.status:1"),           # 화면을 내부값으로 표시
    lambda s: setattr(s.operations[-1], "target", "api.send"),                  # 다른 조작을 복원으로 사용
])
def test_unknown_or_mixed_up_names_are_not_run(change):
    case = api_case()
    change(case.execution_spec)
    result = evaluate_agent3_eligibility(case)
    assert not result.model_call_allowed and result.missing_capabilities


def test_selector_text_cannot_enter_through_a_name():
    case = group_case()
    case.execution_spec.operations[14].target = "bulk.on:G:x'],body *['"
    assert not evaluate_agent3_eligibility(case).model_call_allowed


def test_plan_cannot_change_the_approved_expectation():
    case = api_case()
    plan = ControllerMapAgent3().plan(case, inspect_product_ui(V2, case), {}).plan
    plan.assertions[0].expected_value = 400
    with pytest.raises(pipeline.Agent3Error):
        compile_automation_candidate("RUN-LOCAL-MAP", case, plan)


def test_map_is_offered_only_for_new_functions_of_the_new_srs():
    new = pipeline.load_srs_requirements(REPO_ROOT / "product_v2/SRS_v2.md")
    old = pipeline.load_srs_requirements(REPO_ROOT / "docs/01_PRODUCT_SRS.md")
    assert product_map_applies("REQ-GRP-005", new) and product_map_applies("REQ-API-002", new)
    assert not product_map_applies("REQ-TEMP-001", new) and not product_map_applies("REQ-GRP-005", old)
    options = json.dumps(product_map_options(), ensure_ascii=False)
    assert "#v2" not in options and "querySelector" not in options


def test_unchanged_reference_and_restore_are_kept_to_their_own_step():
    case = group_case()
    case.execution_spec.precondition_verifications[0].observation_target = "devices.unchanged_except:none"
    assert product_spec_errors(case)
    case = filter_case()
    case.execution_spec.operations[0].target = "command.apply"
    assert "조회 TC에 상태 변경 조작" in pipeline.tc_execution_spec_errors(case)


def busy_case():
    """1번이 풍량 명령을 처리하는 동안 1·2번 그룹의 '켬'을 누른다."""
    return tc(
        [("CHECK", "group.member.check:1", None), ("CHECK", "group.member.check:2", None), ("FILL", "group.name", "회의실"),
         ("CLICK", "group.save", None), ("UNCHECK", "selection.single", None), ("CHECK", "selection.multiple", None),
         ("CHECK", "selection.include:1", None), ("UNCHECK", "selection.exclude:2", None), ("CLICK", "fanSpeed.high", None)],
        [("INTERNAL_VALUE", "device.status:1", "STOP"), ("INTERNAL_VALUE", "device.status:2", "STOP")],
        [("CLICK", "command.apply.no_wait", None), ("CLICK", "bulk.on:G:회의실", None)],
        [(2, "INTERNAL_STATE", "INTERNAL_VALUE_EQUALS", "device.status:1", "STOP"),
         (2, "INTERNAL_STATE", "INTERNAL_VALUE_EQUALS", "device.fanSpeed:1", "HIGH"),
         (2, "INTERNAL_STATE", "INTERNAL_VALUE_EQUALS", "device.status:2", "OPERATION"),
         (2, "UI", "UI_VALUE_EQUALS", "card.status:1", "STOP"), (2, "UI", "UI_VALUE_EQUALS", "card.status:2", "OPERATION")])


@pytest.mark.parametrize("old, new, expected", [
    (None, "", TrialOutcome.PASS),
    ("const busy = ids.filter(id => V2.processing.has(id) || V2.rebooting.has(id));", "const busy = [];", TrialOutcome.PRODUCT_MISMATCH_CANDIDATE),
    ("const delay = 300 + ((j.id * 7919 + seq * 104729) % 1200);", "const delay = 20;", TrialOutcome.PASS),
    ("        V2.processing.add(j.id);", "", TrialOutcome.AUTOMATION_ERROR),
], ids=["busy_device_left_out", "busy_device_not_left_out", "timer_held_between_the_two_operations", "state_never_seen"])
def test_operation_during_processing_is_judged_only_while_processing(tmp_path, old, new, expected):
    outcome, output = run(broken(tmp_path, old, new), tmp_path, busy_case())
    assert outcome == expected, output[-3000:]
    assert ("STATE_ALREADY_FINISHED" in output) == (expected == TrialOutcome.AUTOMATION_ERROR)
    assert "RESTORE_STATUS: RESTORED" in output


@pytest.mark.parametrize("old, new, expected", [
    (None, "", TrialOutcome.PASS),
    ("if (V2.rebooting.has(id)) { log('현장', id,", "if (false) { log('현장', id,", TrialOutcome.PRODUCT_MISMATCH_CANDIDATE),
], ids=["ignored_while_rebooting", "accepted_while_rebooting"])
def test_operation_during_reboot(tmp_path, old, new, expected):
    case = tc([("SELECT_OPTION", "local.device", "1")], [("INTERNAL_VALUE", "device.setTemp:1", 24)],
              [("CLICK", "device.reboot.no_wait", None), ("CLICK", "local.temperature.increase", None)],
              [(2, "INTERNAL_STATE", "INTERNAL_VALUE_EQUALS", "device.setTemp:1", 24)], effect="BLOCKED_CHANGE", path="LOCAL")
    outcome, output = run(broken(tmp_path, old, new), tmp_path, case)
    assert outcome == expected, output[-3000:]


def test_second_press_within_three_seconds_still_counts_during_reboot(tmp_path):
    """시계를 멈춰도 화면의 시각이 건너뛰지 않아, 3초 안에 두 번 누르는 '전체 끄기'가 실행된다"""
    case = tc([("SELECT_OPTION", "local.device", "1"), ("CLICK", "bulk.on:ALL", None)],
              [("INTERNAL_VALUE", "device.status:2", "OPERATION")],
              [("CLICK", "bulk.off:ALL", None), ("CLICK", "device.reboot.no_wait", None), ("CLICK", "bulk.off:ALL", None)],
              [(3, "INTERNAL_STATE", "INTERNAL_VALUE_EQUALS", "device.status:2", "STOP"),
               (3, "UI", "UI_VALUE_EQUALS", "card.status:2", "STOP")])
    outcome, output = run(broken(tmp_path, None, ""), tmp_path, case)
    assert outcome == TrialOutcome.PASS, output[-3000:]


def test_no_wait_needs_a_following_test_operation_and_no_check():
    from qa_pipeline_feature_map import product_spec_errors
    assert not product_spec_errors(busy_case())
    checked = busy_case()
    checked.execution_spec.verifications[0].after_action_id = checked.execution_spec.operations[-3].action_id
    assert any("연결하지 않습니다" in e for e in product_spec_errors(checked))
    last = busy_case()
    last.execution_spec.operations[-2].phase = "RESTORE"
    assert any("바로 다음에는" in e for e in product_spec_errors(last))


def test_error_code_shown_on_the_card_is_readable(tmp_path):
    case = tc([("UNCHECK", "selection.single", None), ("SELECT_DEVICE", "device.select:3", None)], [("UI_VALUE", "card.errorCode:3", "NONE")],
              [("CLICK", "fault.ch05", None)], [(1, "UI", "UI_VALUE_EQUALS", "card.errorCode:3", "CH05"),
                                                (1, "INTERNAL_STATE", "INTERNAL_VALUE_EQUALS", "device.errorCode:3", "CH05")])
    outcome, output = run(V2, tmp_path, case)
    assert outcome == TrialOutcome.PASS, output[-3000:]


@pytest.mark.parametrize("target, automatic, blocked", [
    ("REQ-GRP-005", False, False), ("REQ-GRP-005", True, True), ("REQ-TEMP-001", False, True)])
def test_only_a_rule_left_to_a_person_may_use_another_path(target, automatic, blocked):
    """S-8은 자동화할 수 없는 규칙도 TC로 남기라고 하는데 CP2-008이 API 경로를 막고 있었다."""
    design = cp2_valid_design()
    design.test_cases = [design.test_cases[0].model_copy(update={
        "control_path": ControlPath.NOT_APPLICABLE, "automation_candidate": automatic, "execution_spec": None})]
    request = cp1_request().model_copy(update={"target_requirement_id": target})
    result = evaluate_checkpoint2(request, cp1_valid_analysis(), design, pipeline.load_srs_requirements(REPO_ROOT / "product_v2/SRS_v2.md"))
    assert ("CENTRAL" in cp2_check(result, "CP2-008").message) == blocked


def rejected_schedule_case(time):
    return tc([], [("INTERNAL_VALUE", "schedule.count", 0)],
              [("FILL", "schedule.name", "아침"), ("CHECK", "schedule.day.check:1", None), ("FILL", "schedule.time", time),
               ("SELECT_OPTION", "schedule.power", "OPERATION"), ("CLICK", "schedule.add", None)],
              [(5, "NOTIFICATION", "TOAST_VISIBLE", "notification.toast.warning", None),
               (5, "INTERNAL_STATE", "INTERNAL_VALUE_EQUALS", "schedule.count", 0),
               (5, "UI", "UI_TEXT_CONTAINS", "schedule.list.text", "예약 없음")], effect="BLOCKED_CHANGE")


@pytest.mark.parametrize("old, new, expected", [
    (None, "", TrialOutcome.PASS),
    ("if (f.error) return showToast(f.error, true);", "if (f.error) return showToast('예약을 추가했습니다.');",
     TrialOutcome.PRODUCT_MISMATCH_CANDIDATE),
], ids=["rejected", "looks_successful_but_not_saved"])
def test_a_success_message_is_not_a_rejection(tmp_path, old, new, expected):
    page = V2 if old is None else tmp_path / "broken.html"
    if old is not None:
        text = V2.read_text(encoding="utf-8")
        assert old in text
        page.write_text(text.replace(old, new), encoding="utf-8")
    outcome, output = run(page, tmp_path, rejected_schedule_case(""))
    assert outcome == expected, output[-3000:]


def test_text_that_cannot_enter_the_field_is_returned_to_the_designer():
    from qa_pipeline_feature_map import product_spec_errors
    errors = product_spec_errors(rejected_schedule_case("9시"))
    assert len(errors) == 1 and "schedule.time" in errors[0] and "비운" in errors[0]
    assert not product_spec_errors(rejected_schedule_case("07:30"))


@pytest.mark.parametrize("hidden, expected", [(1, TrialOutcome.PASS), (11, TrialOutcome.PRODUCT_MISMATCH_CANDIDATE)])
def test_count_of_hidden_selected_devices_is_read_as_a_number(tmp_path, hidden, expected):
    """글자 '1'만 찾으면 '11대'나 '보는 중(1대)'도 통과한다."""
    case = tc([("CLICK", "bulk.off:ALL", None), ("CLICK", "bulk.off:ALL", None), ("SELECT_DEVICE", "device.select:3", None)],
              [("INTERNAL_VALUE", "device.status:3", "STOP")],
              [("SELECT_OPTION", "filter.state", "err")],
              [(1, "UI", "UI_VALUE_EQUALS", "filter.hidden_selected.count", hidden),
               (1, "UI", "UI_VALUE_EQUALS", "filter.shown.count", 0)])
    outcome, output = run(V2, tmp_path, case)
    assert outcome == expected, output[-3000:]


@pytest.mark.parametrize("old, new, expected", [
    (None, "", TrialOutcome.PASS),
    ("(!f || h.type === f) && (!dv || h.device === dv)", "(!f || h.type === f || h.type === '제어') && (!dv || h.device === dv)", TrialOutcome.PRODUCT_MISMATCH_CANDIDATE),
    ("(!f || h.type === f) && (!dv || h.device === dv)", "(!f || h.type === f)", TrialOutcome.PRODUCT_MISMATCH_CANDIDATE),
], ids=["filtered", "other_type_left", "other_device_left"])
def test_filtered_history_holds_only_that_type_and_device(tmp_path, old, new, expected):
    """그 글이 '들어 있다'만 보면 다른 종류가 섞여 있어도 통과한다."""
    case = tc([("CLICK", "bulk.on:ALL", None), ("UNCHECK", "selection.single", None), ("SELECT_DEVICE", "device.select:3", None), ("CLICK", "fault.ch05", None),
               ("SELECT_DEVICE", "device.select:5", None), ("CLICK", "fault.ch05", None)],
              [("INTERNAL_VALUE", "device.errorCode:3", "CH05"), ("INTERNAL_VALUE", "device.errorCode:5", "CH05")],
              [("SELECT_OPTION", "history.filter", "알람"), ("SELECT_OPTION", "history.device", "IDU-02")],
              [(2, "UI", "UI_VALUE_EQUALS", "history.list.types", "알람"), (2, "UI", "UI_VALUE_EQUALS", "history.list.devices", "IDU-02")])
    outcome, output = run(broken(tmp_path, old, new), tmp_path, case)
    assert outcome == expected, output[-3000:]


def test_every_choice_field_declares_the_choices_the_screen_offers():
    """고를 값이 연결표에 없으면 '1'처럼 화면에 없는 값을 시험을 돌릴 때까지 알지 못한다."""
    from playwright.sync_api import sync_playwright
    from qa_pipeline_feature_map import _value_error, product_map
    choices = {name: entry for name, entry in product_map()["actions"].items() if entry["type"] == "SELECT_OPTION"}
    assert all("values" in entry or "value_pattern" in entry for entry in choices.values())
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(V2.as_uri())
        shown = {name: page.eval_on_selector(entry["selector"], "e => [...e.options].map(o => o.value)") for name, entry in choices.items() if entry["selector"].startswith("#")}
        browser.close()
    for name, entry in ((name, choices[name]) for name in shown):
        assert all(_value_error(entry, value) is None for value in shown[name]), name
        if "values" in entry:
            assert sorted(entry["values"]) == sorted(shown[name]), name
    assert _value_error(choices["history.device"], "1") == "고를 수 없는 값"
    assert _value_error(choices["schedule.target"], "G:회의실") is None and _value_error(choices["schedule.target"], "2")


@pytest.mark.parametrize("text,found", [
    ("복원 도구(page.restore)는 화면 역할을 비교하지 않습니다.", None),
    ("page.restore로 되돌립니다.", None),
    ("page.restore()를 부릅니다.", "page."),
    ("page.restore.now를 부릅니다.", "page."),
    ("page.click('#on')을 부릅니다.", "page."),
    ("page.restore 뒤에 page.reload를 합니다.", "page."),
    ("playwright로 누릅니다.", "playwright"),
])
def test_connection_names_in_tc_prose_are_not_code(text, found):
    from qa_pipeline_agent2 import _implementation_code_in
    assert _implementation_code_in(text) == found


def viewer_case(role="VIEWER"):
    """제품 화면에 권한 단추가 없어, 화면이 저장해 둔 권한으로 시작합니다."""
    return tc([("SELECT_OPTION", "session.role", role)], [("INTERNAL_VALUE", "session.role", role), ("INTERNAL_VALUE", "group.count", 0)],
        [("CHECK", "group.member.check:1", None), ("FILL", "group.name", "회의실"), ("CLICK", "group.save", None)],
        [(3, "NOTIFICATION", "TOAST_VISIBLE", "notification.toast.warning", None),
         (3, "INTERNAL_STATE", "INTERNAL_VALUE_EQUALS", "group.count", 0)], effect="BLOCKED_CHANGE")


@pytest.mark.parametrize("role, screen, expected", [
    ("VIEWER", "정상", TrialOutcome.PASS),
    ("ADMIN", "정상", TrialOutcome.PRODUCT_MISMATCH_CANDIDATE),   # 권한이 있으면 저장되므로 기대와 달라야 함
    ("VIEWER", "권한을 안 보는 화면", TrialOutcome.PRODUCT_MISMATCH_CANDIDATE)])
def test_view_only_role_is_a_starting_state(tmp_path, role, screen, expected):
    page = V2
    if screen != "정상":
        page = tmp_path / "broken.html"
        page.write_text(V2.read_text(encoding="utf-8").replace("if (currentUserRole === 'VIEWER') return showToast('보기 전용 권한으로는 그룹을", "if (false) return showToast('보기 전용 권한으로는 그룹을"), encoding="utf-8")
    outcome, output = run(page, tmp_path, viewer_case(role))
    assert outcome == expected, output[-3000:]
    assert "RESTORE_STATUS: RESTORED" in output


def test_role_is_changed_only_in_preparation():
    case = tc([], [], [("SELECT_OPTION", "session.role", "VIEWER")],
              [(1, "INTERNAL_STATE", "INTERNAL_VALUE_EQUALS", "session.role", "VIEWER")])
    assert any("준비 단계에서만" in problem for problem in product_spec_errors(case))


def reload_case(during):
    """처리 중에 새로고침하면 명령이 취소되고, 처리가 끝난 뒤면 바뀐 값이 남습니다(SRS REQ-PERSIST-001)."""
    prepare = [("SELECT_DEVICE", "device.select:1", None), ("CLICK", "status.stop", None), ("APPLY_COMMANDS", "command.apply", None)]
    apply = ("CLICK", "command.apply.no_wait", None) if during else ("APPLY_COMMANDS", "command.apply", None)
    value = "STOP" if during else "OPERATION"
    return tc(prepare + [("CLICK", "status.operation", None)], [("INTERNAL_VALUE", "device.status:1", "STOP")],
              [apply, ("CLICK", "screen.reload", None)],
              [(2, "UI", "UI_VALUE_EQUALS", "card.status:1", value), (2, "INTERNAL_STATE", "INTERNAL_VALUE_EQUALS", "device.status:1", value)])


@pytest.mark.parametrize("during, old, expected", [
    (True, None, TrialOutcome.PASS), (False, None, TrialOutcome.PASS),
    (False, "localStorage.getItem('vccs_simulator_devices')", TrialOutcome.PRODUCT_MISMATCH_CANDIDATE)])  # 저장한 값을 읽지 않는 화면
def test_reload_keeps_finished_and_cancels_unfinished_commands(tmp_path, during, old, expected):
    page = V2
    if old:
        page = tmp_path / "broken.html"
        page.write_text(V2.read_text(encoding="utf-8").replace(old, "null"), encoding="utf-8")
    outcome, output = run(page, tmp_path, reload_case(during))
    assert outcome == expected, output[-3000:]


def test_unit_and_no_response_marks_are_readable(tmp_path):
    case = tc([("SELECT_DEVICE", "device.select:2", None), ("SELECT_OPTION", "local.device", "2"), ("CLICK", "response.none", None), ("CLICK", "status.operation", None)],
              [("INTERNAL_VALUE", "device.no_response:2", True), ("INTERNAL_VALUE", "session.temperature_unit", "C"), ("UI_VALUE", "panel.temperature.enabled", True)],
              [("APPLY_COMMANDS", "command.apply", None), ("CLICK", "unit.fahrenheit", None)],
              [(1, "UI", "UI_VALUE_EQUALS", "card.no_response_shown:2", True), (1, "INTERNAL_STATE", "INTERNAL_VALUE_EQUALS", "device.status:2", "STOP"),
               (2, "UI", "UI_VALUE_EQUALS", "card.setTemp:2", 75), (2, "INTERNAL_STATE", "INTERNAL_VALUE_EQUALS", "device.setTemp:2", 24)])
    outcome, output = run(V2, tmp_path, case)
    assert outcome == TrialOutcome.PASS, output[-3000:]


@pytest.mark.parametrize("target, offered", [("REQ-CMD-002", True), ("REQ-PERSIST-001", True), ("REQ-TEMP-002", True), ("REQ-TEMP-001", False), ("REQ-POWER-001", False)])
def test_new_command_rules_may_use_the_map_and_central_controls_keep_their_path(target, offered):
    assert product_map_applies(target, pipeline.load_srs_requirements(REPO_ROOT / "product_v2/SRS_v2.md")) is offered


@pytest.mark.parametrize("relation, affected, offered", [
    ("UPDATE_REQUIRED", "REQ-SCH-002", True), ("VERIFY", "REQ-API-002", True),
    ("NO_IMPACT", "REQ-SCH-002", False), ("VERIFY", "REQ-CONTROL-001", False)])
def test_central_change_gets_the_map_when_it_reaches_a_function_only_the_map_can_operate(relation, affected, offered):
    new = pipeline.load_srs_requirements(REPO_ROOT / "product_v2/SRS_v2.md")
    old = pipeline.load_srs_requirements(REPO_ROOT / "docs/01_PRODUCT_SRS.md")
    analysis = SimpleNamespace(requirement_effects=[SimpleNamespace(requirement_id=affected, relation=SimpleNamespace(value=relation))])
    reached = affected_requirement_ids(analysis)
    assert product_map_applies("REQ-TEMP-001", new, reached) is offered
    assert not product_map_applies("REQ-TEMP-001", old, reached)


def test_review_facts_explain_each_name_once_and_lose_nothing():
    cases = [group_case(), schedule_case(), busy_case(), group_case()]
    facts = product_interface_review_facts(cases)
    for case in cases:
        full = product_interface_facts(case)
        for kind, entries in (("actions", full["operations"]),
                              ("readers", [*full["verifications"], *full["precondition_verifications"]])):
            for entry in entries:
                assert facts[kind][entry["target"]] == {"meaning": entry["meaning"], "supported": entry["supported"]}
        for key in ("no_wait", "windows", "timing", "notification", "unchanged_reference", "applies_instead_of"):
            assert facts["common"][key] == full[key]
        assert facts["common"]["restoration"]["behavior"] == full["restoration"]["behavior"]
    # The same tests again must not make the evidence longer.
    assert product_interface_review_facts(cases * 5) == facts
    assert product_interface_review_facts([]) == {"common": {}, "actions": {}, "readers": {}}


def test_review_facts_still_show_an_unknown_name():
    case = group_case()
    case.execution_spec.operations[-1].target = "bulk.does_not_exist"
    facts = product_interface_review_facts([case])
    assert facts["actions"]["bulk.does_not_exist"] == {"meaning": None, "supported": False}


@pytest.mark.parametrize("case", [group_case, busy_case])
def test_code_review_gets_the_tc_once_and_can_still_point_at_one_step(case):
    case = case()
    observation = inspect_product_ui(V2, case)
    plan = ControllerMapAgent3().plan(case, observation, {}).plan
    payload = pipeline.build_grounding_input("AGENT3", None, {}, plan, test_case=case, observation=observation)
    texts = {d["source_id"]: d["text"] for d in payload["source_documents"]}
    saved = case.model_dump(mode="json")
    # Every operation and check is its own source, word for word.
    for key in ("operations", "verifications", "precondition_verifications"):
        for index, row in enumerate(saved["execution_spec"][key]):
            assert json.loads(texts[f"APPROVED_TC/execution_spec/{key}/{index}"]) == row
    for key in ("preconditions", "steps", "expected_results", "restore_steps"):
        assert [json.loads(texts[f"APPROVED_TC/{key}/{index}"]) for index in range(len(saved[key]))] == saved[key]
    assert json.loads(texts["APPROVED_TC/restore_required"]) is saved["restore_required"]
    # What each connected name means is still there, and nothing is sent a second time.
    for op in case.execution_spec.operations:
        assert json.loads(texts[f"PRODUCT_INTERFACE/actions/{op.target}"])["supported"] is True
    assert not {"approved_tc", "execution_interface", "precondition_context_bindings"} & set(payload["context"])
    assert payload["context"]["plan"] == plan.model_dump(mode="json")
