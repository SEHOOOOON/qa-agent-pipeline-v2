# -*- coding: utf-8 -*-
"""장비 쪽 사건(REQ-LOCAL-001~004). 기대는 SRS_v2.md 12절에서만 정했다."""
import pytest

from v2_support import screen  # noqa: F401

NOTICE = "편집 중인 값을 다시 불러왔습니다"


def wall_power(screen, i):
    """시험 패널의 '물리 전원 토글'(지금 고른 장비 한 대의 벽면 리모컨)."""
    screen.select(i)
    screen.page.evaluate("() => document.querySelector(\"button[onclick='simulateLocalPower()']\").click()")


def wall_temp(screen, i):
    screen.select(i)
    screen.page.evaluate("() => document.querySelector(\"button[onclick='simulateLocalTemp(1)']\").click()")


# ---------- REQ-LOCAL-001 ----------
def test_local_001_reflected(screen):
    """[TC-LOCAL-001-A] 현장 전원·온도 조작이 카드·패널·내부 값과 이력에 반영된다"""
    screen.select(1)
    since = screen.last_no()
    screen.local_power(1, True)
    screen.local_temp(1, 1)
    screen.settle()
    screen.expect_device(1, status="OPERATION", setTemp=25)
    panel = screen.panel()
    assert panel["status"] == "OPERATION" and panel["temp"].startswith("25.0")
    assert len(screen.history(since, type="현장", device="IDU-00")) == 2
    screen.expect_device(2)


def test_local_001_wall_buttons(screen):
    """[TC-LOCAL-001-B] 시험 패널의 벽면 리모컨 단추로 한 조작도 반영되고 이력 '현장'에 남는다"""
    since = screen.last_no()
    wall_power(screen, 1)
    wall_temp(screen, 1)
    screen.settle()
    screen.expect_device(1, status="OPERATION", setTemp=25)
    assert screen.panel()["status"] == "OPERATION"
    assert len(screen.history(since, type="현장", device="IDU-00")) == 2


def test_local_001_upper_limit(screen):
    """[TC-LOCAL-001-C] 현장 온도 조작도 30°C를 넘지 않는다"""
    screen.command(1, temp_by=6)
    screen.local_temp(1, 1)
    screen.settle()
    screen.expect_device(1, setTemp=30)


# ---------- REQ-LOCAL-002 ----------
@pytest.mark.parametrize("tool", ["v2", "wall"])
@pytest.mark.parametrize("state", ["locked", "error", "rebooting"])
def test_local_002_ignored(screen, state, tool):
    """[TC-LOCAL-002-A] 잠김·오류·재부팅 중 장비는 현장 조작을 받지 않고 이력에 '무시'로 남긴다"""
    want = {}
    screen.select(1)
    if state == "locked":
        screen.command(1, locked=True)
        want = {"locked": True}
    elif state == "error":
        screen.fault(1)
        want = {"status": "ERROR", "errorCode": "CH05"}
    since = screen.last_no()
    if state == "rebooting":
        screen.reboot(1)
    if tool == "v2":
        screen.local_power(1, True)
        screen.local_temp(1, 1)
    else:
        wall_power(screen, 1)
        wall_temp(screen, 1)
    ignored = [h["detail"] for h in screen.history(since, type="현장", device="IDU-00") if "무시" in h["detail"]]
    screen.wait_reboot()
    screen.wait_past_command()
    screen.expect_device(1, **want)
    assert len(ignored) == 2, ignored


def test_local_002_offline_unknown(screen):
    """[TC-LOCAL-002-B] 통신이 끊긴 동안의 현장 조작은 값도 이력도 남지 않고 복구 뒤에도 반영되지 않는다"""
    screen.gateway(False)
    since = screen.last_no()
    screen.local_power(1, True)
    screen.local_temp(1, 1)
    assert screen.history(since) == []
    screen.expect_device(1, status="OFFLINE")
    screen.gateway(True)
    screen.wait_past_command()
    screen.expect_device(1)
    assert screen.history(since, type="현장") == []


# ---------- REQ-LOCAL-003 ----------
@pytest.mark.parametrize("how", ["single", "one_of_many", "schedule", "wall"])
def test_local_003_reloads(screen, how):
    """[TC-LOCAL-003-A] 편집 중인 장비가 현장·예약으로 바뀌면 대기값 전부를 다시 불러오고 알린다"""
    if how == "schedule":
        screen.add_schedule("아침", devices=[1], temp=20)
    screen.select(*([2, 3, 1] if how == "one_of_many" else [1]))
    screen.edit(mode="HEAT", fan="HIGH", locked=True)
    assert screen.panel()["mode"] == "HEAT"
    screen.clear_toasts()
    if how == "schedule":
        screen.advance(1)
    elif how == "one_of_many":
        screen.local_temp(2, 1)
    elif how == "wall":
        screen.page.evaluate("() => document.querySelector(\"button[onclick='simulateLocalTemp(1)']\").click()")
    else:
        screen.local_temp(1, 1)
    screen.settle()
    temp = {"single": 25, "wall": 25, "schedule": 20, "one_of_many": 24}[how]
    assert screen.panel() == {"status": "STOP", "mode": "COOL", "fanSpeed": "LOW", "locked": False, "temp": f"{temp}.0°C"}
    assert any(NOTICE in t for t in screen.toasts()), screen.toasts()
    # 다시 불러온 뒤 적용해도 버린 대기값이 나가지 않는다.
    screen.apply()
    screen.wait_past_command()
    screen.expect_device(1, setTemp=temp)


@pytest.mark.parametrize("how", ["only_selected", "put_back"])
def test_local_003_no_notice(screen, how):
    """[TC-LOCAL-003-B] 선택만 했거나 눌렀다 되돌렸으면 안내 없이 값만 다시 불러온다"""
    screen.select(1)
    if how == "put_back":
        screen.edit(mode="HEAT", temp_by=1)
        screen.edit(mode="COOL", temp_by=-1)
    screen.clear_toasts()
    screen.local_temp(1, 2)
    screen.settle()
    assert not any(NOTICE in t for t in screen.toasts())
    assert screen.panel()["temp"] == "26.0°C"


def test_local_003_room_temp_keeps_edit(screen):
    """[TC-LOCAL-003-C] 실내 온도만 바뀌거나 다른 장비가 바뀌면 편집 값은 그대로다"""
    screen.select(1)
    screen.edit(mode="HEAT")
    screen.clear_toasts()
    screen.page.evaluate("() => v2RoomTemp(1, 1)")
    screen.local_temp(2, 1)
    screen.settle()
    assert screen.panel()["mode"] == "HEAT"
    assert not any(NOTICE in t for t in screen.toasts())
    assert "26.0" in screen.card(1).locator(".card-cur-temp").inner_text()


# ---------- REQ-LOCAL-004 ----------
@pytest.mark.parametrize("status", ["OPERATION", "STOP"])
def test_local_004_returns_to_previous(screen, status):
    """[TC-LOCAL-004-A] 재부팅은 2.0~2.2초 걸리고 끝나면 앞 운전 상태로 돌아온다"""
    screen.command(1, mode="HEAT", temp_by=2, fan="HIGH", locked=True, **({"status": status} if status == "OPERATION" else {}))
    want = dict(status=status, mode="HEAT", setTemp=26, fanSpeed="HIGH", locked=True)
    took = screen.page.evaluate("""() => { const card = () => document.getElementById('device-card-1').textContent.includes('재부팅 중');
        window.__reb = {}; const t0 = performance.now(); v2Reboot(1);
        const iv = setInterval(() => { if (card()) window.__reb.shown = true; else if (window.__reb.shown) { window.__reb.took = performance.now() - t0; clearInterval(iv); } }, 5); }""")
    screen.settle()
    assert "재부팅 중" in screen.badges(1)
    screen.expect_device(1, **want)
    screen.open("status")
    assert screen.page.locator("[data-cell='ALL:run']").inner_text() == ("1" if status == "OPERATION" else "0")
    screen.wait_reboot()
    screen.page.wait_for_function("() => window.__reb.took")
    took = screen.page.evaluate("() => window.__reb.took")
    assert 1995 <= took <= 2300, f"재부팅에 {took}ms"
    screen.expect_device(1, **want)
    assert screen.badges(1) == []


def test_local_004_error_kept(screen):
    """[TC-LOCAL-004-B] 고장 장비는 재부팅 뒤에도 고장이고, 재부팅 중 명령은 409 BUSY"""
    screen.fault(1)
    screen.reboot(1)
    screen.reboot(2)
    status, body = screen.api("PATCH", "/api/devices/2", {"mode": "HEAT"})
    assert (status, body["error"]["code"]) == (409, "BUSY")
    screen.wait_reboot()
    screen.wait_past_command()
    screen.expect_device(1, status="ERROR", errorCode="CH05")
    screen.expect_device(2)


@pytest.mark.parametrize("back", [False, True], ids=["still_offline", "back_before_end"])
def test_local_004_offline(screen, back):
    """[TC-LOCAL-004-C] 끊긴 채 끝나면 통신 불가, 끝나기 전에 복구되면 앞 운전 상태가 이긴다"""
    screen.command(1, status="OPERATION")
    screen.reboot(1)
    screen.gateway(False)
    if back:
        screen.gateway(True)
    screen.wait_reboot()
    screen.expect_device(1, status="OPERATION" if back else "OFFLINE")
    screen.expect_device(2, status="STOP" if back else "OFFLINE")
