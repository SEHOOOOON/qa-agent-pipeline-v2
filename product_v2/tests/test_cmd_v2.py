# -*- coding: utf-8 -*-
"""명령 처리(REQ-CMD-001~006). 기대는 SRS_v2.md 8절에서만 정했다."""
import pytest

from v2_support import screen  # noqa: F401


def busy_message(screen):
    return screen.page.locator("#v2-panel-note").inner_text()


def test_cmd_001_applies_after_delay(screen):
    """[TC-CMD-001-A] 적용한 값은 0.3~1.5초 뒤에 바뀌고 그동안 '처리 중'이 보인다"""
    screen.select(1)
    screen.edit(status="OPERATION", mode="HEAT")
    # 누른 때부터 값이 바뀐 때까지를 페이지 안에서 잰다(시험 프로그램이 느려도 영향이 없게).
    screen.page.evaluate("""() => { const d = window.__vccs.devices.find(x => x.id === 1);
        document.querySelector('.btn-apply-cmd').addEventListener('click', () => {
            const t0 = performance.now();
            window.__right = {status: d.status, mode: d.mode, card: document.getElementById('device-card-1').textContent};
            const iv = setInterval(() => { if (d.mode === 'HEAT') { window.__took = performance.now() - t0; clearInterval(iv); } }, 5);
        }); }""")
    screen.apply()
    right = screen.page.evaluate("() => window.__right")
    assert (right["status"], right["mode"]) == ("STOP", "COOL")
    assert "처리 중" in right["card"]
    screen.settle()
    took = screen.page.evaluate("() => window.__took")
    assert 295 <= took <= 1700, f"반영까지 {took}ms"
    screen.expect_device(1, status="OPERATION", mode="HEAT")
    assert screen.badges(1) == []
    screen.expect_device(2)


def test_cmd_001_no_change_without_apply(screen):
    """[TC-CMD-001-B] 값만 고르고 적용하지 않으면 바뀌지 않는다"""
    screen.select(1)
    screen.edit(status="OPERATION", mode="HEAT", temp_by=2)
    assert screen.badges(1) == []
    screen.wait_past_command()
    screen.expect_device(1)


def test_cmd_002_skips_busy_device(screen):
    """[TC-CMD-002-A] 처리 중 장비만 빼고 나머지에 적용하며 뺀 이름을 알린다"""
    screen.select(1)
    screen.edit(mode="HEAT")
    screen.apply()
    screen.select(1, 2)
    screen.edit(fan="HIGH")
    since = screen.last_no()
    screen.clear_toasts()
    screen.apply()
    notice = screen.toasts()[0]
    screen.wait_past_command()
    screen.expect_device(1, mode="HEAT")
    screen.expect_device(2, fanSpeed="HIGH")
    assert "IDU-00" in notice.split("처리 중이라", 1)[1]
    assert "IDU-01" not in notice.split("처리 중이라", 1)[1]
    assert any("처리 중이라 적용에서 뺌" in h["detail"] and "IDU-00" in h["detail"] for h in screen.history(since))


def test_cmd_002_rejects_when_all_busy(screen):
    """[TC-CMD-002-B] 고른 장비가 모두 처리 중이면 적용하지 않는다(API는 409 BUSY)"""
    screen.select(1, 2)
    screen.edit(mode="HEAT")
    screen.apply()
    screen.edit(fan="HIGH")
    screen.clear_toasts()
    screen.apply()
    notice = screen.toasts()[0]
    status, body = screen.api("PATCH", "/api/devices/1", {"fanSpeed": "HIGH"})
    assert (status, body["error"]["code"]) == (409, "BUSY")
    assert "IDU-00" in notice and "IDU-01" in notice and "처리 중" in notice
    screen.wait_past_command()
    screen.expect_device(1, mode="HEAT")
    screen.expect_device(2, mode="HEAT")


@pytest.mark.parametrize("only_rebooting", [False, True], ids=["mixed", "all"])
def test_cmd_002_names_rebooting_device(screen, only_rebooting):
    """[TC-CMD-002-C] 뺀 장비가 재부팅 중이면 '재부팅 중'으로 부른다"""
    screen.select(*([1] if only_rebooting else [1, 2]))
    screen.reboot(1)
    screen.settle()
    assert "재부팅 중 1대" in busy_message(screen)
    screen.edit(mode="HEAT")
    since = screen.last_no()
    screen.clear_toasts()
    screen.apply()
    notice = screen.toasts()[0]
    if only_rebooting:
        assert "재부팅 중인 장비라 적용할 수 없습니다" in notice
    else:
        assert "IDU-00" in notice.split("재부팅 중이라 뺀 장비:", 1)[1]
        assert "처리 중이라 뺀" not in notice
        assert any("재부팅 중이라 적용에서 뺌" in h["detail"] and "IDU-00" in h["detail"] for h in screen.history(since))
    screen.wait_past_command()
    screen.wait_reboot()
    screen.expect_device(1)
    screen.expect_device(2, **({} if only_rebooting else {"mode": "HEAT"}))


def test_cmd_003_only_silent_device_fails(screen):
    """[TC-CMD-003-A] 응답 없는 장비만 적용되지 않고 'N대 중 M대'와 이름을 알린다"""
    screen.silent(2)
    screen.command(1, 2, 3, mode="HEAT")
    screen.expect_device(1, mode="HEAT")
    screen.expect_device(2)
    screen.expect_device(3, mode="HEAT")
    notice = screen.last_toast()
    assert "3대 중 1대" in notice and "IDU-01" in notice
    assert "IDU-00" not in notice and "IDU-02" not in notice


def test_cmd_003_count_excludes_blocked(screen):
    """[TC-CMD-003-B] 셈은 실제로 보낸 장비 수라 잠긴 장비를 넣지 않는다"""
    screen.command(1, locked=True)
    screen.silent(2)
    screen.clear_toasts()
    screen.command(1, 2, 3, mode="HEAT")
    screen.expect_device(1, locked=True)
    screen.expect_device(2)
    screen.expect_device(3, mode="HEAT")
    notice = screen.last_toast()
    assert "2대 중 1대" in notice and "IDU-01" in notice
    assert not any("3대 적용 완료" in t for t in screen.toasts())


def make_no_response(screen):
    screen.silent(1)
    screen.command(1, mode="HEAT")
    screen.expect_device(1)
    assert screen.badges(1) == ["응답 없음"]


@pytest.mark.parametrize("how", ["next_success", "reboot", "tool_normal"])
def test_cmd_004_mark_clears(screen, how):
    """[TC-CMD-004-A] '응답 없음'은 다음 성공·재부팅 끝·'정상으로'에 사라진다"""
    make_no_response(screen)
    if how == "tool_normal":
        screen.silent(1, False)
        screen.settle()
        screen.expect_device(1)
    elif how == "reboot":
        screen.reboot(1)
        screen.wait_reboot()
        screen.expect_device(1)
    else:
        # '정상으로' 단추는 표시도 함께 지우므로, 응답만 되살려 '다음 성공'을 따로 본다.
        screen.page.evaluate("() => window.__v2.failIds.delete(1)")
        assert screen.badges(1) == ["응답 없음"]
        screen.command(1, mode="HEAT")
        screen.expect_device(1, mode="HEAT")
    assert screen.badges(1) == []


def test_cmd_004_mark_survives_reload(screen):
    """[TC-CMD-004-B] '응답 없음'은 새로고침 뒤에도 남는다"""
    make_no_response(screen)
    screen.reload()
    assert screen.badges(1) == ["응답 없음"]
    screen.expect_device(1)


def test_cmd_005_error_during_processing(screen):
    """[TC-CMD-005-A] 처리 중에 오류가 나면 오류 상태와 코드를 지킨다"""
    screen.select(1)
    screen.edit(status="OPERATION", mode="HEAT")
    since = screen.last_no()
    screen.apply()
    screen.page.evaluate("() => injectSelectedError('CH21')")
    assert screen.badges(1) == ["처리 중"], "오류를 넣기 전에 명령이 끝남"
    screen.wait_past_command()
    screen.expect_device(1, status="ERROR", errorCode="CH21")
    details = [h["detail"] for h in screen.history(since, type="제어", device="IDU-00")]
    assert any("오류 상태" in d and "적용되지 않음" in d for d in details), details
    assert not any("적용 완료" in t for t in screen.toasts())


def test_cmd_005_applies_after_error_cleared(screen):
    """[TC-CMD-005-B] 오류를 풀면 다음 명령은 정상으로 반영된다"""
    screen.fault(1)
    screen.clear_fault(1)
    screen.expect_device(1)
    screen.command(1, mode="HEAT")
    screen.expect_device(1, mode="HEAT")


def test_cmd_006_all_fail_when_offline(screen):
    """[TC-CMD-006-A] 보낸 직후 통신이 끊기면 하나도 바뀌지 않고 FAILED"""
    screen.select(3)
    screen.edit(mode="HEAT")
    # 화면 '적용'과 API 명령을 보내자마자 같은 순간에 통신을 끊는다.
    command_id = screen.page.evaluate("""async () => {
        document.querySelector('.btn-apply-cmd').click();
        const sent = fetch('/api/commands', {method: 'POST', body: JSON.stringify({deviceIds: [1, 2], set: {mode: 'HEAT'}})});
        const n = window.__v2.processing.size; setGatewayState(false);
        if (n !== 3) throw new Error('처리 중 장비가 3대가 아님: ' + n);
        return (await (await sent).json()).commandId; }""")
    result = screen.command_result(command_id)
    screen.wait_past_command()
    assert result["status"] == "FAILED"
    for i in (1, 2, 3):
        screen.expect_device(i, status="OFFLINE")
    assert any("적용되지 않았습니다" in t and "IDU-02" in t for t in screen.toasts())
    status, body = screen.api("PATCH", "/api/devices/4", {"mode": "HEAT"})
    assert (status, body["error"]["code"]) == (503, "GATEWAY_OFFLINE")


def test_cmd_006_partial_when_cut_midway(screen):
    """[TC-CMD-006-B] 일부가 반영된 뒤 끊기면 반영분은 남고 PARTIAL, 복구하면 정지"""
    ids = list(range(1, 9))
    # 첫 장비가 바뀐 바로 그때 통신을 끊는다.
    command_id = screen.page.evaluate("""async ids => {
        const r = await (await fetch('/api/commands', {method: 'POST', body: JSON.stringify({deviceIds: ids, set: {status: 'OPERATION', mode: 'HEAT', setTemp: 27, fanSpeed: 'HIGH'}})})).json();
        await new Promise(ok => { const iv = setInterval(() => { if (window.__vccs.devices.some(d => d.mode === 'HEAT')) { clearInterval(iv); setGatewayState(false); ok(); } }, 5); });
        return r.commandId; }""", ids)
    result = screen.command_result(command_id)
    screen.wait_past_command()
    done = [d["id"] for d in result["devices"] if d["result"] == "DONE"]
    assert result["status"] == "PARTIAL" and 0 < len(done) < len(ids)
    new = {"mode": "HEAT", "setTemp": 27, "fanSpeed": "HIGH"}
    for i in ids:
        screen.expect_device(i, status="OFFLINE", **(new if i in done else {}))
    screen.gateway(True)
    screen.wait_past_command()
    for i in ids:
        screen.expect_device(i, status="STOP", **(new if i in done else {}))
