# -*- coding: utf-8 -*-
"""페이지 안 API(REQ-API-001~004). 기대는 SRS_v2.md 13절의 경로 표와 오류 이름표에서만 정했다."""
import pytest

from v2_support import DEFAULT, screen  # noqa: F401

SCHEDULE = {"name": "아침", "days": [1], "time": "09:00", "set": {"status": "OPERATION"}, "target": "ALL"}
STOP_ALL = {"target": "ALL", "set": {"status": "STOP"}, "emergency": True}


def error(result):
    """(상태 번호, 이름표). 오류 형식 {error: {code, message}}도 함께 본다."""
    status, body = result
    assert set(body) == {"error"} or "rejected" in body["error"], body
    assert isinstance(body["error"]["code"], str) and body["error"]["message"]
    return status, body["error"]["code"]


# ---------- REQ-API-001 ----------
def test_api_001_all_routes(screen):
    """[TC-API-001-A] 경로 표의 경로가 모두 표에 적은 방법으로 응답한다"""
    api = screen.api
    status, health = api("GET", "/api/health")
    assert status == 200 and health["devices"] == 16 and health["gateway"] == "ONLINE"
    assert api("POST", "/api/groups", {"name": "회의실", "deviceIds": [1, 2]})[0] == 201
    status, got = api("GET", "/api/groups")
    assert status == 200 and [(g["name"], g["ids"]) for g in got["items"]] == [("회의실", [1, 2])]
    assert api("PUT", "/api/groups/회의실", {"deviceIds": [2, 3]})[0] == 200
    assert screen.groups() == {"회의실": [2, 3]}
    ids = lambda q: [d["id"] for d in api("GET", f"/api/devices?{q}")[1]["items"]]  # noqa: E731
    assert ids("group=회의실") == [2, 3]
    assert ids("group=-") == [1, *range(4, 17)]
    assert ids("state=run") == [] and len(ids("state=stop")) == 16
    status, got = api("GET", "/api/devices/3")
    assert status == 200 and (got["id"], got["name"], got["group"]) == (3, "IDU-02", "회의실")
    status, got = api("PATCH", "/api/devices/3", {"mode": "HEAT"})
    assert status == 202 and api("GET", f"/api/commands/{got['commandId']}")[0] == 200
    assert api("POST", "/api/commands", {"target": "G:회의실", "set": {"fanSpeed": "HIGH"}})[0] == 202
    status, got = api("GET", "/api/status")
    assert status == 200 and set(got["byGroup"]) == {"회의실"} and "ungrouped" in got
    status, made = api("POST", "/api/schedules", SCHEDULE)
    assert status == 201
    status, got = api("GET", "/api/schedules")
    assert status == 200 and [s["name"] for s in got["items"]] == ["아침"]
    assert api("PATCH", f"/api/schedules/{made['no']}", {"enabled": False})[0] == 200
    assert api("DELETE", f"/api/schedules/{made['no']}")[0] == 200
    assert api("DELETE", "/api/groups/회의실")[0] == 200
    assert screen.groups() == {} and screen.schedules() == []
    screen.settle()
    status, got = api("GET", "/api/history?type=제어&device=IDU-02&limit=1")
    assert status == 200 and len(got["items"]) == 1 and got["items"][0]["device"] == "IDU-02"


@pytest.mark.parametrize("method, path, want", [
    ("GET", "/api/nothing", (404, "NOT_FOUND")), ("GET", "/api/devices/99", (404, "NOT_FOUND")),
    ("POST", "/api/devices", (405, "METHOD_NOT_ALLOWED")), ("DELETE", "/api/devices/1", (405, "METHOD_NOT_ALLOWED")),
    ("GET", "/api/commands", (405, "METHOD_NOT_ALLOWED")), ("PUT", "/api/schedules", (405, "METHOD_NOT_ALLOWED")),
    ("PUT", "/api/groups", (405, "METHOD_NOT_ALLOWED")),
    ("POST", "/api/health", (405, "METHOD_NOT_ALLOWED")), ("POST", "/api/status", (405, "METHOD_NOT_ALLOWED")),
    ("DELETE", "/api/history", (405, "METHOD_NOT_ALLOWED")),
])
def test_api_001_wrong_method(screen, method, path, want):
    """[TC-API-001-B] 없는 경로는 404, 그 경로에 안 되는 방법은 405"""
    assert error(screen.api(method, path)) == want


# ---------- REQ-API-002 ----------
def test_api_002_error_table(screen):
    """[TC-API-002-A] 거부할 때 상태 번호와 이름표가 오류 이름표와 같다"""
    api = lambda *a: error(screen.api(*a))  # noqa: E731
    for bad in ({"setTemp": 15}, {"setTemp": 31}, {"setTemp": 24.5}, {"setTemp": "24"}, {"mode": "WARM"}, {"locked": "yes"}, {}):
        assert api("PATCH", "/api/devices/1", bad) == (400, "BAD_REQUEST"), bad
    assert api("POST", "/api/commands", {"deviceIds": [1, 99], "set": {"mode": "HEAT"}}) == (400, "BAD_REQUEST")
    assert api("GET", "/api/devices?group=없음") == (400, "BAD_QUERY")
    assert api("GET", "/api/devices?state=없음") == (400, "BAD_QUERY")
    raw = screen.page.evaluate("async () => { const r = await fetch('/api/devices/1', {method: 'PATCH', body: '{mode'}); return [r.status, await r.json()]; }")
    assert error(raw) == (400, "BAD_JSON")
    for name in ("", "   ", "가나다라마바사아자차카타파"):
        assert api("POST", "/api/groups", {"name": name, "deviceIds": [1]}) == (400, "BAD_REQUEST"), name
        assert api("POST", "/api/schedules", {**SCHEDULE, "name": name}) == (400, "BAD_REQUEST"), name
    for change in ({"days": []}, {"days": [7]}, {"time": "9시"}, {"time": "24:00"}, {"set": {}}, {"set": {"setTemp": 24.5}}, {"target": "G:없음"}, {"deviceIds": []}):
        assert api("POST", "/api/schedules", {**SCHEDULE, **change}) == (400, "BAD_REQUEST"), change
    for method, path in (("GET", "/api/commands/CMD-9999"), ("PUT", "/api/groups/없음"), ("DELETE", "/api/groups/없음"),
                         ("DELETE", "/api/schedules/99"), ("PATCH", "/api/schedules/99")):
        assert api(method, path, None if method == "GET" else {"deviceIds": [1], "enabled": True}) == (404, "NOT_FOUND"), path
    assert screen.api("POST", "/api/groups", {"name": " 회의실 ", "deviceIds": [1]})[0] == 201
    assert api("POST", "/api/groups", {"name": "회의실", "deviceIds": [2]}) == (409, "DUPLICATE")
    assert api("POST", "/api/groups", {"name": "로비", "deviceIds": [1, 2]}) == (409, "IN_OTHER_GROUP")
    screen.fault(4)
    screen.command(5, locked=True)
    assert api("PATCH", "/api/devices/4", {"mode": "HEAT"}) == (409, "DEVICE_ERROR")
    assert api("PATCH", "/api/devices/5", {"mode": "HEAT"}) == (423, "LOCKED")
    assert api("POST", "/api/commands", {"deviceIds": [4, 5], "set": {"mode": "HEAT"}}) == (409, "NOTHING_ACCEPTED")
    screen.reboot(6)
    assert api("PATCH", "/api/devices/6", {"mode": "HEAT"}) == (409, "BUSY")
    screen.gateway(False)
    assert api("PATCH", "/api/devices/7", {"mode": "HEAT"}) == (503, "GATEWAY_OFFLINE")
    assert api("POST", "/api/commands", {"deviceIds": [7], "set": {"mode": "HEAT"}}) == (503, "GATEWAY_OFFLINE")
    assert screen.schedules() == [] and screen.groups() == {"회의실": [1]}
    assert screen.device(7) == {**DEFAULT, "status": "OFFLINE"}


@pytest.mark.parametrize("method, path, body", [
    ("PATCH", "/api/devices/1", {"setTemp": 99}), ("PATCH", "/api/devices/99", {"mode": "HEAT"}),
    ("POST", "/api/commands", {"set": {}}), ("POST", "/api/commands", {**STOP_ALL, "target": "G:없음"}),
    ("POST", "/api/groups", {"name": ""}), ("DELETE", "/api/groups/없음", None),
    ("POST", "/api/schedules", {}), ("DELETE", "/api/schedules/99", None),
], ids=["device_bad_value", "no_device", "command_bad_body", "emergency_bad_target", "group_bad_name", "no_group", "schedule_bad_body", "no_schedule"])
def test_api_002_viewer_first(screen, method, path, body):
    """[TC-API-002-B] 보기 전용의 쓰기는 다른 오류가 함께 있어도 403이 먼저다"""
    assert error(screen.api(method, path, body, "VIEWER")) == (403, "FORBIDDEN")


def test_api_002_viewer_first_bad_json(screen):
    """[TC-API-002-C] 보기 전용이면 본문이 JSON이 아니어도 403이 먼저다"""
    raw = screen.page.evaluate("async () => { const r = await fetch('/api/devices/1', {method: 'PATCH', headers: {'X-Role': 'VIEWER'}, body: '{mode'}); return [r.status, await r.json()]; }")
    assert error(raw) == (403, "FORBIDDEN")


@pytest.mark.parametrize("method, path, want", [
    ("DELETE", "/api/groups/%", (404, "NOT_FOUND")), ("GET", "/api/devices?state=constructor", (400, "BAD_QUERY")),
], ids=["broken_group_name", "state_not_in_list"])
def test_api_002_odd_address(screen, method, path, want):
    """[TC-API-002-H] 깨진 이름이나 없는 상태를 보내도 오류 이름표에 있는 답을 한다"""
    assert error(screen.api(method, path)) == want


def test_api_002_viewer_can_read(screen):
    """[TC-API-002-D] 보기 전용도 조회는 된다"""
    for path in ("/api/health", "/api/devices", "/api/devices/1", "/api/status", "/api/groups", "/api/schedules", "/api/history"):
        assert screen.api("GET", path, None, "VIEWER")[0] == 200, path


def test_api_002_reason_order(screen):
    """[TC-API-002-E] 사유가 겹치면 권한 → 통신 끊김 → 처리 중 → 고장 → 잠김 순서로 답한다"""
    screen.command(1, locked=True)
    screen.fault(1)
    call = lambda role=None: error(screen.api("PATCH", "/api/devices/1", {"mode": "HEAT"}, role))  # noqa: E731
    assert call() == (409, "DEVICE_ERROR")
    screen.reboot(1)
    assert call() == (409, "BUSY")
    screen.gateway(False)
    assert call() == (503, "GATEWAY_OFFLINE")
    assert call("VIEWER") == (403, "FORBIDDEN")


@pytest.mark.parametrize("path, body", [
    ("/api/devices/1", {"setTemp": 20}), ("/api/devices/1", {"setTemp": 20, "fanSpeed": "HIGH"}),
    ("/api/devices/2", {"mode": "FAN", "setTemp": 20}),
], ids=["already_fan", "fan_with_other", "to_fan"])
def test_api_002_same_rules_temp_in_fan(screen, path, body):
    """[TC-API-002-F] 화면처럼 송풍 장비의 설정 온도는 바뀌지 않는다"""
    screen.command(1, mode="FAN")
    screen.api("PATCH", path, body)
    screen.wait_past_command()
    i = int(path[-1])
    screen.expect_device(i, mode="FAN", setTemp=24, fanSpeed=body.get("fanSpeed", "LOW"))


def test_api_002_same_rules_unlock_only(screen):
    """[TC-API-002-G] 화면처럼 잠긴 장비에 해제+다른 항목을 보내면 잠금만 풀린다"""
    screen.command(1, locked=True)
    assert screen.api("PATCH", "/api/devices/1", {"locked": False, "mode": "HEAT"})[0] == 202
    screen.wait_past_command()
    screen.expect_device(1)


# ---------- REQ-API-003 ----------
def test_api_003_done_and_partial(screen):
    """[TC-API-003-A] 202와 명령 번호로 받고, 끝나면 DONE, 거부된 장비가 있으면 PARTIAL"""
    status, got = screen.api("PATCH", "/api/devices/1", {"mode": "HEAT", "setTemp": 26})
    assert status == 202 and got["commandId"]
    result = screen.command_result(got["commandId"])
    assert result["status"] == "DONE" and [d["result"] for d in result["devices"]] == ["DONE"]
    assert 300 <= result["devices"][0]["durationMs"] <= 1700
    screen.settle()
    screen.expect_device(1, mode="HEAT", setTemp=26)
    screen.command(2, locked=True)
    status, got = screen.api("POST", "/api/commands", {"deviceIds": [2, 3], "set": {"mode": "DRY"}})
    assert status == 202
    assert [(r["id"], r["code"]) for r in got["rejected"]] == [(2, "LOCKED")]
    assert screen.command_result(got["commandId"])["status"] == "PARTIAL"
    screen.settle()
    screen.expect_device(2, locked=True)
    screen.expect_device(3, mode="DRY")


def test_api_003_failed(screen):
    """[TC-API-003-B] 응답 없는 장비만이면 FAILED, 섞이면 PARTIAL이고 값과 맞는다"""
    screen.silent(1)
    _, got = screen.api("PATCH", "/api/devices/1", {"mode": "HEAT"})
    assert screen.command_result(got["commandId"])["status"] == "FAILED"
    _, got = screen.api("POST", "/api/commands", {"deviceIds": [1, 2], "set": {"mode": "HEAT"}})
    result = screen.command_result(got["commandId"])
    assert result["status"] == "PARTIAL" and {d["id"]: d["result"] for d in result["devices"]} == {1: "FAILED", 2: "DONE"}
    screen.settle()
    screen.expect_device(1)
    screen.expect_device(2, mode="HEAT")


# ---------- REQ-API-004 ----------
@pytest.mark.parametrize("unit", ["C", "F"])
def test_api_004_matches_screen(screen, unit):
    """[TC-API-004-A] API의 장비 값·현황 수·평균 온도가 화면과 같다"""
    screen.make_group("회의실", 1, 2)
    screen.command(1, status="OPERATION", mode="HEAT", temp_by=3)
    screen.page.evaluate("() => v2RoomTemp(1, 1)")  # 실내 온도 25 → 26°C
    if unit == "F":
        screen.page.click("#unit-f-btn")
    screen.settle()
    status, got = screen.api("GET", f"/api/devices?unit={unit}")
    assert status == 200 and got["count"] == 16
    for d in got["items"]:
        card = screen.card(d["id"])
        assert d["unit"] == unit
        shown = card.locator(".card-set-temp").inner_text()
        assert shown == (f"{d['setTemp']}.0°C" if unit == "C" else f"{d['setTemp']}°F")
    first = got["items"][0]
    assert (first["setTemp"], first["currentTemp"]) == ((27, 26) if unit == "C" else (81, 78.8))
    _, got = screen.api("GET", f"/api/status?unit={unit}")
    screen.open("status")
    for key, state in (("run", "run"), ("stop", "stop"), ("off", "off"), ("err", "err")):
        assert screen.page.locator(f"[data-cell='ALL:{state}']").inner_text() == str(got["counts"][key])
        assert screen.page.locator(f"[data-cell='G:회의실:{state}']").inner_text() == str(got["byGroup"]["회의실"][key])
    assert got["counts"]["run"] == 1 and got["unit"] == unit
    shown = float(screen.page.locator("#v2-env .big").inner_text().split("°")[0])
    assert got["avgCurrentTemp"] == shown, f"평균 실내 온도: API {got['avgCurrentTemp']}, 화면 {shown}"


def test_api_004_unit_rules(screen):
    """[TC-API-004-B] 다른 단위는 400 BAD_QUERY, 쓰기 온도는 화면이 °F여도 °C다"""
    for path in ("/api/devices", "/api/devices/1", "/api/status"):
        assert error(screen.api("GET", f"{path}?unit=K")) == (400, "BAD_QUERY"), path
    screen.page.click("#unit-f-btn")
    assert screen.api("PATCH", "/api/devices/1", {"setTemp": 20})[0] == 202
    screen.settle()
    assert screen.device(1)["setTemp"] == 20
    assert screen.api("GET", "/api/devices/1")[1]["setTemp"] == 20
    assert error(screen.api("PATCH", "/api/devices/1", {"setTemp": 68})) == (400, "BAD_REQUEST")
