# -*- coding: utf-8 -*-
"""이벤트 이력(REQ-HIST-001~004). 기대는 SRS_v2.md 11절에서만 정했다."""
from v2_support import screen  # noqa: F401


def table(screen, kind="", device=""):
    """이력 창에 보이는 줄. [번호, 시각, 종류, 장비, 내용]"""
    screen.open("history")
    screen.page.select_option("#v2-hist-filter", label=kind or "전체")
    screen.page.select_option("#v2-hist-dev", label=device or "전체")
    rows = [[c.strip() for c in r.split("\t")] for r in screen.page.locator("#v2-hist-list tr").all_inner_texts()]
    return [r for r in rows if len(r) == 5]


def switch_role(screen, role):
    """역할 전환 단추가 화면에 없어 함수만 부른다(없는 단추 때문에 나는 오류는 이 시험과 무관해 여기서 삼킨다)."""
    screen.page.evaluate("r => { try { switchUserRole(r); } catch (e) { /* 단추 없음 */ } }", role)


def six_events(screen):
    screen.command(1, mode="HEAT")
    screen.add_schedule("아침", devices=[2], power="OPERATION")
    screen.fault(3)
    screen.local_temp(4, 1)
    screen.gateway(False)
    screen.gateway(True)
    switch_role(screen, "VIEWER")
    switch_role(screen, "ADMIN")


# ---------- REQ-HIST-001 ----------
def test_hist_001_six_types(screen):
    """[TC-HIST-001-A] 제어·예약·알람·현장·통신·접속 일이 모두 이력 화면에 나타난다"""
    six_events(screen)
    rows = table(screen)
    assert {r[2] for r in rows} == {"제어", "예약", "알람", "현장", "통신", "접속"}
    assert [r[3] for r in rows if r[2] == "알람"] == ["IDU-02"]
    assert [r[3] for r in rows if r[2] == "제어"] == ["IDU-00"]


def test_hist_001_nothing_without_event(screen):
    """[TC-HIST-001-B] 대기값만 바꾸면 이력이 늘지 않는다"""
    screen.select(1)
    since = screen.last_no()
    screen.edit(status="OPERATION", mode="HEAT")
    screen.wait_past_command()
    assert screen.history(since) == []


def test_hist_001_group_changes(screen):
    """[TC-HIST-001-C] 그룹을 만든 일과 지운 일이 모두 남는다"""
    since = screen.last_no()
    screen.make_group("회의실", 1)
    screen.open("group")
    screen.page.click("#v2-group-list button:text-is('삭제')")
    got = [h["detail"] for h in screen.history(since) if "회의실" in h["detail"]]
    assert len(got) == 2 and "만듦" in got[0] and "삭제" in got[1], got


# ---------- REQ-HIST-002 ----------
def test_hist_002_numbers_and_reload(screen):
    """[TC-HIST-002-A] 번호가 1씩 늘고 새로고침 뒤에도 같은 이력이 남는다"""
    six_events(screen)
    screen.settle()
    before = screen.history()
    numbers = [h["n"] for h in before]
    assert numbers == list(range(numbers[0], numbers[0] + len(numbers))) and len(numbers) >= 7
    screen.reload()
    assert screen.history() == before
    screen.local_temp(4, 1)
    assert screen.last_no() == numbers[-1] + 1


def test_hist_002_keeps_500(screen):
    """[TC-HIST-002-B] 500건을 넘으면 오래된 것부터 지우고 번호는 이어진다"""
    screen.page.evaluate("() => { for (let i = 0; i < 510; i++) v2LocalPower(i % 2 === 0, 1); }")
    numbers = [h["n"] for h in screen.history()]
    assert len(numbers) == 500 and numbers == list(range(numbers[-1] - 499, numbers[-1] + 1)) and numbers[-1] >= 510
    screen.reload()
    assert [h["n"] for h in screen.history()] == numbers
    status, got = screen.api("GET", "/api/history?limit=500")
    assert status == 200 and [h["n"] for h in got["items"]] == numbers[::-1]


# ---------- REQ-HIST-003 ----------
def test_hist_003_filters(screen):
    """[TC-HIST-003-A] 종류·장비로 거르면 그 종류·장비만 보인다"""
    six_events(screen)
    screen.local_temp(1, 1)
    everything = table(screen)
    for kind, device in (("현장", ""), ("", "IDU-00"), ("현장", "IDU-00")):
        got = table(screen, kind, device)
        want = [r for r in everything if (not kind or r[2] == kind) and (not device or r[3] == device)]
        assert got == want and want, (kind, device)
    assert {r[2] for r in table(screen, "", "IDU-00")} == {"제어", "현장"}


def test_hist_003_no_match(screen):
    """[TC-HIST-003-B] 맞는 이력이 없으면 0건이다"""
    screen.command(1, mode="HEAT")
    assert table(screen, "예약", "IDU-05") == []
    assert screen.page.locator("#v2-hist-count").inner_text() == "0건"


# ---------- REQ-HIST-004 ----------
def test_hist_004_api_marked(screen):
    """[TC-HIST-004-A] API로 한 일은 모두 이력에 '(API)'가 붙는다"""
    def done(method, path, body=None):
        since = screen.last_no()
        status, got = screen.api(method, path, body)
        assert status < 300
        screen.settle()
        rows = screen.history(since)
        assert rows and all(h["detail"].startswith("(API)") for h in rows), (method, path, [h["detail"] for h in rows])
        return got

    done("PATCH", "/api/devices/1", {"mode": "HEAT"})
    done("POST", "/api/commands", {"target": "ALL", "set": {"status": "STOP"}, "emergency": True})
    done("POST", "/api/groups", {"name": "회의실", "deviceIds": [1]})
    done("PUT", "/api/groups/회의실", {"deviceIds": [2]})
    done("DELETE", "/api/groups/회의실")
    made = done("POST", "/api/schedules", {"name": "아침", "days": [1], "time": "09:00", "set": {"status": "STOP"}, "target": "ALL"})
    done("PATCH", f"/api/schedules/{made['no']}", {"enabled": False})
    done("DELETE", f"/api/schedules/{made['no']}")


def test_hist_004_screen_not_marked(screen):
    """[TC-HIST-004-B] 화면 조작과 API로 만든 예약의 실행에는 '(API)'가 붙지 않는다"""
    six_events(screen)
    screen.make_group("회의실", 5)
    screen.open("schedule")
    screen.page.uncheck("#v2-sch-list input")
    screen.page.click("#v2-sch-list button")
    assert not [h for h in screen.history() if "(API)" in h["detail"]]
    screen.api("POST", "/api/schedules", {"name": "API 예약", "days": [1], "time": "08:01", "set": {"status": "OPERATION"}, "deviceIds": [6]})
    since = screen.last_no()
    screen.advance(1)
    rows = screen.history(since, type="예약", device="IDU-05")
    assert len(rows) == 1 and "실행" in rows[0]["detail"] and "(API)" not in rows[0]["detail"]


def test_hist_001_alarm_names_right_device(screen):
    """[TC-HIST-001-D] 여러 대를 고른 채 오류가 나도 이력에는 오류가 난 장비가 남고 선택은 그대로다"""
    screen.select(1, 2)
    for tool in ("injectSelectedError('CH05')", "clearSelectedError()"):
        since = screen.last_no()
        before = [screen.device(i)["errorCode"] for i in (1, 2)]
        screen.page.evaluate(f"() => {tool}")
        changed = [screen.name(i) for i, was in zip((1, 2), before) if screen.device(i)["errorCode"] != was]
        assert len(changed) == 1
        assert [h["device"] for h in screen.history(since, type="알람")] == changed
        assert screen.selected() == [1, 2]


def test_hist_001_no_alarm_without_error(screen):
    """[TC-HIST-001-E] 통신이 끊겨 오류가 생기지 않았으면 알람 이력도 없다"""
    screen.select(1)
    screen.gateway(False)
    screen.page.evaluate("() => injectSelectedError('CH05')")
    screen.gateway(True)
    screen.page.evaluate("() => clearSelectedError()")
    screen.expect_device(1)
    assert screen.history(type="알람") == []
