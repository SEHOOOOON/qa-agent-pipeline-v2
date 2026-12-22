"""늦게 바뀌는 제품 화면에서 만든 자동화가 기다리고, 몰래 바뀐 값을 놓치지 않는지 확인합니다."""

import pytest

from pipeline_test_support import *
from qa_pipeline_agent3 import ControllerMapAgent3, compile_automation_candidate, evaluate_agent3_eligibility

V1 = REPO_ROOT / "product_baseline/virtual-controller.html"
V2 = REPO_ROOT / "product_v2/virtual-controller.html"
# 잠긴 장비에 강풍을 적용하면 1초 뒤 한 번 몰래 바뀌는 고장(되돌리는 중에는 다시 일어나지 않음)
SILENT = """<script>let fired = false; document.addEventListener('click', e => { if (!e.target.closest('.btn-apply-cmd')) return;
  const d = window.__vccs.devices[0]; if (!fired && d.locked && pendingState.fanSpeed === 'HIGH')
    fired = !!setTimeout(() => { d.fanSpeed = 'HIGH'; renderGrid(); }, 1000); }, true);</script>"""


def run(target, tmp_path, *args, **kwargs):
    case, _ = mapped_tc_fixture(*args, **kwargs)
    eligibility = evaluate_agent3_eligibility(case)
    observation = inspect_target_ui(target, required_selectors=set(eligibility.required_selectors),
                                    required_harness_keys=set(eligibility.required_harness_keys))
    plan = ControllerMapAgent3().plan(case, observation, {}).plan
    code_file = tmp_path / "test_candidate.py"
    code_file.write_text(compile_automation_candidate("RUN-LOCAL-DELAY", case, plan), encoding="utf-8")
    trial = pipeline.run_candidate_trial(code_file, target, tmp_path / "evidence", timeout_seconds=90)
    return trial.outcome, (tmp_path / "evidence" / trial.stdout_file).read_text(encoding="utf-8")


@pytest.mark.parametrize("args, kwargs", [
    (("setTemp", 27, 21), {}), (("mode", "HEAT", "DRY"), {}), (("status", "OPERATION", "STOP"), {}),
    (("locked", False, True), {}), (("fanSpeed", "MED", "HIGH"), {"blocked": True}),
    (("setTemp", 29, 22), {"prepare": {"status": "OPERATION", "mode": "HEAT", "fanSpeed": "MED"}}),
], ids=["temperature", "mode", "power", "lock", "locked_device", "several_preparations"])
def test_delayed_commands_are_prepared_tested_and_restored(tmp_path, args, kwargs):
    outcome, output = run(V2, tmp_path, *args, **kwargs)
    assert outcome == TrialOutcome.PASS, output[-1500:]
    assert "RESTORE_STATUS: RESTORED" in output and "COMMAND_SETTLE_TIMEOUT" not in output


@pytest.mark.parametrize("page", [V1, V2], ids=["immediate", "delayed"])
def test_late_silent_change_is_not_passed(tmp_path, page):
    source = page.read_text(encoding="utf-8")
    index = source.rindex("</body>")
    target = tmp_path / "silent.html"
    target.write_text(source[:index] + SILENT + source[index:], encoding="utf-8")
    outcome, output = run(target, tmp_path, "fanSpeed", "LOW", "HIGH", blocked=True)
    assert outcome == TrialOutcome.PRODUCT_MISMATCH_CANDIDATE, output[-1500:]
    assert "'fanSpeed': 'HIGH'" in output and "RESTORE_STATUS: RESTORED" in output


def test_notification_is_seen_once_but_values_are_watched():
    code = compile_automation_candidate("RUN-LOCAL-DELAY", agent3_test_case(), agent3_plan())
    toast, value, hold = (code.index(text) for text in (
        "# EXPECTED_RESULT: ER-007", "# EXPECTED_RESULT: ER-005", "group_errors = _hold_observations(page, observe)"))
    assert toast < value < code.index("# EXPECTED_RESULT: ER-006") < hold
    assert code.count("group_errors = _hold_observations(page, observe)") == 1
