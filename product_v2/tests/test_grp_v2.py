# -*- coding: utf-8 -*-
"""그룹·거르기(REQ-GRP-001~008). 기대는 SRS_v2.md 9절에서만 정했다."""
import re

import pytest

from v2_support import screen  # noqa: F401

ALL = list(range(1, 17))


def visible_cards(screen):
    return [i for i in ALL if screen.card(i).is_visible()]


def board(screen):
    """현황판에 보이는 수. {열 이름: {상태 이름: 수}}"""
    return screen.page.evaluate("""() => {
        const t = document.querySelector('#v2-op table');
        const heads = [...t.querySelectorAll('thead th')].slice(1).map(x => x.innerText.trim());
        const out = Object.fromEntries(heads.map(h => [h, {}]));
        [...t.querySelectorAll('tbody tr:not(.v2-quick)')].forEach(r => { const c = [...r.children];
            c.slice(1).forEach((x, i) => { out[heads[i]][c[0].innerText.trim()] = Number(x.innerText); }); });
        return out; }""")


def group_on(screen, name, on=True):
    screen.open("status")
    screen.page.click(f"[data-quick='G:{name}:{'on' if on else 'off'}']")
    screen.settle()
    screen.close("status")


# ---------- REQ-GRP-001 ----------
def test_grp_001_card_shows_group(screen):
    """[TC-GRP-001-A] 그룹에 든 장비 카드에만 그룹 이름이 보인다"""
    screen.make_group("회의실", 1, 2)
    assert screen.groups() == {"회의실": [1, 2]}
    shown = [i for i in ALL if "회의실" in screen.card(i).inner_text()]
    assert shown == [1, 2]


def test_grp_001_rejects_device_in_other_group(screen):
    """[TC-GRP-001-B] 다른 그룹에 든 장비를 넣으면 거부하고 그룹은 그대로다"""
    screen.make_group("회의실", 1, 2)
    screen.clear_toasts()
    screen.make_group("로비", 2, 3)
    notice = screen.last_toast()
    assert "IDU-01" in notice and "회의실" in notice and "IDU-02" not in notice
    status, body = screen.api("POST", "/api/groups", {"name": "로비", "deviceIds": [2, 3]})
    assert (status, body["error"]["code"]) == (409, "IN_OTHER_GROUP")
    assert screen.groups() == {"회의실": [1, 2]}


# ---------- REQ-GRP-002 ----------
def test_grp_002_creates_from_checked(screen):
    """[TC-GRP-002-A] 체크한 장비로 만들고, 이름의 앞뒤 빈칸은 지운다"""
    screen.select(9)
    screen.make_group("  회의실 ", 1, 2, 3)
    assert screen.groups() == {"회의실": [1, 2, 3]}
    screen.open("group")
    row = screen.page.locator("#v2-group-list tr").inner_text()
    assert all(x in row for x in ("회의실", "IDU-00", "IDU-01", "IDU-02", "3대"))


def test_grp_002_creates_from_selected(screen):
    """[TC-GRP-002-B] 체크가 없으면 화면에서 선택한 장비로 만든다"""
    screen.select(5, 6)
    screen.make_group("가나다라마바사아자차카타")  # 12자
    assert screen.groups() == {"가나다라마바사아자차카타": [5, 6]}


@pytest.mark.parametrize("name, ids", [
    ("", [3]), ("   ", [3]), ("가나다라마바사아자차카타파", [3]), (" 회의실 ", [3]), ("로비", []),
], ids=["empty", "blank", "13chars", "same_after_trim", "no_device"])
def test_grp_002_rejects_bad_input(screen, name, ids):
    """[TC-GRP-002-C] 이름이 틀리거나 장비가 없으면 만들지 않고 안내한다"""
    screen.make_group("회의실", 1)
    if not ids:  # 체크도 선택도 없는 상태를 만든다
        screen.select(4, 5)
        screen.page.click("#device-card-4 .card-body-split")
        screen.page.click("#device-card-5 .card-body-split")
        assert screen.selected() == []
    screen.clear_toasts()
    screen.make_group(name, *ids)
    assert screen.last_toast() and "만들었습니다" not in screen.last_toast()
    assert screen.groups() == {"회의실": [1]}


# ---------- REQ-GRP-003 ----------
def test_grp_003_keeps_group_in_use(screen):
    """[TC-GRP-003-A] 켜진 예약에 쓰이는 그룹은 지우지 않는다"""
    screen.make_group("회의실", 1, 2)
    screen.add_schedule("아침", target="G:회의실", power="OPERATION")
    screen.open("group")
    screen.clear_toasts()
    screen.page.click("#v2-group-list button:text-is('삭제')")
    assert "회의실" in screen.last_toast() and "삭제할 수 없" in screen.last_toast()
    status, body = screen.api("DELETE", "/api/groups/회의실")
    assert (status, body["error"]["code"]) == (409, "IN_USE")
    assert screen.groups() == {"회의실": [1, 2]}


def test_grp_003_deletes_when_schedule_off(screen):
    """[TC-GRP-003-B] 꺼 둔 예약에만 쓰이면 지울 수 있고, 다시 켜면 '실행할 장비 없음'"""
    screen.make_group("회의실", 1, 2)
    screen.add_schedule("아침", time="08:01", target="G:회의실", power="OPERATION")
    screen.open("schedule")
    screen.page.uncheck("#v2-sch-list input")
    screen.close("schedule")
    screen.open("group")
    screen.page.click("#v2-group-list button:text-is('삭제')")
    screen.close("group")
    assert screen.groups() == {}
    since = screen.last_no()
    screen.advance(2)
    assert screen.history(since, type="예약") == []
    screen.set_clock(1, "08:00")
    screen.open("schedule")
    screen.page.check("#v2-sch-list input")
    since = screen.last_no()
    screen.advance(2)
    assert [("실행할 장비 없음" in h["detail"]) for h in screen.history(since, type="예약")] == [True]
    screen.expect_device(1)


# ---------- REQ-GRP-004 ----------
def test_grp_004_selects_exactly(screen):
    """[TC-GRP-004-A] 현황 칸을 누르면 그 칸의 장비만 선택된다"""
    screen.make_group("회의실", 1, 2, 3)
    screen.command(1, 2, 7, status="OPERATION")
    screen.select(9, 10)
    for cell, want in (("G:회의실:run", [1, 2]), ("G:회의실:stop", [3]), ("ALL:run", [1, 2, 7]), ("NG:run", [7])):
        screen.open("status")
        screen.page.click(f"[data-cell='{cell}']")
        screen.settle()
        assert sorted(screen.selected()) == want, cell
        assert [i for i in ALL if "selected" in screen.card(i).get_attribute("class").split()] == want, cell


def test_grp_004_empty_cell_keeps_selection(screen):
    """[TC-GRP-004-B] 0대인 칸은 누를 수 없고 선택도 그대로다"""
    screen.make_group("회의실", 1, 2)
    screen.select(9, 10)
    screen.open("status")
    cell = screen.page.locator("[data-cell='G:회의실:run']")
    assert cell.inner_text() == "0" and cell.is_disabled()
    cell.click(force=True)
    assert screen.selected() == [9, 10]


# ---------- REQ-GRP-005 ----------
def test_grp_005_group_on(screen):
    """[TC-GRP-005-A] 그룹 일괄 켜기·끄기는 그룹 장비의 전원만 바꾼다"""
    screen.command(1, mode="HEAT", fan="HIGH")
    screen.make_group("회의실", 1, 2)
    group_on(screen, "회의실")
    screen.expect_device(1, status="OPERATION", mode="HEAT", fanSpeed="HIGH")
    screen.expect_device(2, status="OPERATION")
    screen.expect_device(3)
    group_on(screen, "회의실", on=False)
    screen.expect_device(1, mode="HEAT", fanSpeed="HIGH")
    screen.expect_device(2)


def test_grp_005_follows_blocking_rules(screen):
    """[TC-GRP-005-B] 잠김·오류·응답 없음 장비는 그대로이고 전체 성공으로 안내하지 않는다"""
    screen.make_group("회의실", 1, 2, 3, 4)
    screen.command(1, locked=True)
    screen.fault(2)
    screen.silent(3)
    screen.clear_toasts()
    group_on(screen, "회의실")
    screen.wait_past_command()
    screen.expect_device(1, locked=True)
    screen.expect_device(2, status="ERROR", errorCode="CH05")
    screen.expect_device(3)
    screen.expect_device(4, status="OPERATION")
    notice = screen.last_toast()
    assert "2대 중 1대" in notice and "IDU-02" in notice and "차단" in notice


def test_grp_005_viewer_blocked(screen):
    """[TC-GRP-005-C] 보기 전용은 그룹을 만들거나 일괄로 켤 수 없다"""
    screen.make_group("회의실", 1, 2)
    screen.as_viewer()
    group_on(screen, "회의실")
    assert "권한" in screen.last_toast()
    screen.wait_past_command()
    screen.expect_device(1)
    screen.expect_device(2)
    screen.make_group("로비", 3)
    screen.open("group")
    screen.page.click("#v2-group-list button:text-is('삭제')")
    assert screen.groups() == {"회의실": [1, 2]}


def test_grp_005_does_not_send_unapplied_edits(screen):
    """[TC-GRP-005-D] 적용하지 않은 대기값은 그룹 일괄 켜기에 섞이지 않는다"""
    screen.make_group("회의실", 1, 2)
    screen.select(1, 2)
    screen.edit(mode="HEAT", temp_by=2)
    group_on(screen, "회의실")
    screen.wait_past_command()
    screen.expect_device(1, status="OPERATION")
    screen.expect_device(2, status="OPERATION")


# ---------- REQ-GRP-006 ----------
def building_off(screen, clicks=2, gap=0):
    button = screen.page.locator("[data-quick='ALL:off']")
    for n in range(clicks):
        if n:
            screen.page.wait_for_timeout(gap)
        button.click()


def turn_on(screen, *ids):
    screen.command(*ids, status="OPERATION")


def test_grp_006_two_clicks_turn_all_off(screen):
    """[TC-GRP-006-A] 3초 안에 두 번 누르면 잠긴 장비와 처리 중 장비까지 꺼진다"""
    turn_on(screen, 1, 2, 3)
    screen.command(1, locked=True)
    screen.fault(5)
    screen.select(3)
    screen.edit(mode="HEAT")
    screen.open("status")
    since = screen.last_no()
    # 모드 명령이 처리 중인 동안 건물 전체 끄기를 누른다.
    screen.page.evaluate("() => document.querySelector('.btn-apply-cmd').click()")
    building_off(screen, clicks=1)
    assert "한 번 더" in screen.last_toast()
    building_off(screen, clicks=1)
    assert 3 in screen.page.evaluate("() => [...window.__v2.processing]")
    screen.wait_past_command()
    screen.expect_device(1, locked=True)
    screen.expect_device(2)
    screen.expect_device(3)
    screen.expect_device(5, status="ERROR", errorCode="CH05")
    assert any("건물 전체 끄기로 취소됨" in h["detail"] for h in screen.history(since, device="IDU-02"))


@pytest.mark.parametrize("why", ["one_click", "too_late", "offline", "viewer"])
def test_grp_006_not_run(screen, why):
    """[TC-GRP-006-B] 한 번만 누르거나 3초가 지나거나 막힌 상태면 꺼지지 않는다"""
    turn_on(screen, 1)
    if why == "viewer":
        screen.as_viewer()
    screen.open("status")
    if why == "offline":
        screen.gateway(False)
    building_off(screen, clicks=1 if why == "one_click" else 2, gap=3300 if why == "too_late" else 0)
    screen.wait_past_command()
    if why == "offline":
        assert "통신" in screen.last_toast()
        assert not any("건물 전체 끄기(" in h["detail"] for h in screen.history())
    else:
        screen.expect_device(1, status="OPERATION")
    if why == "viewer":
        assert "권한" in screen.last_toast()


def test_grp_006_api_rules(screen):
    """[TC-GRP-006-C] API 건물 전체 끄기는 ALL·끄기만 받고 보기 전용은 403"""
    turn_on(screen, 1, 2)
    screen.command(1, locked=True)
    stop = {"status": "STOP"}
    for body in ({"deviceIds": [1], "set": stop, "emergency": True},
                 {"target": "ALL", "set": {"status": "OPERATION"}, "emergency": True},
                 {"target": "ALL", "set": {"status": "STOP", "mode": "HEAT"}, "emergency": True}):
        status, got = screen.api("POST", "/api/commands", body)
        assert (status, got["error"]["code"]) == (400, "BAD_REQUEST"), body
    good = {"target": "ALL", "set": stop, "emergency": True}
    status, got = screen.api("POST", "/api/commands", good, "VIEWER")
    assert (status, got["error"]["code"]) == (403, "FORBIDDEN")
    screen.wait_past_command()
    screen.expect_device(1, status="OPERATION", locked=True)
    status, got = screen.api("POST", "/api/commands", good)
    assert status == 202
    assert screen.command_result(got["commandId"])["status"] == "DONE"
    screen.settle()
    screen.expect_device(1, locked=True)
    screen.expect_device(2)


def test_grp_006_silent_device_reported(screen):
    """[TC-GRP-006-D] 응답 없는 장비는 꺼지지 않고 이름을 알린다"""
    turn_on(screen, 1, 2)
    screen.silent(2)
    screen.open("status")
    building_off(screen)
    screen.wait_past_command()
    screen.expect_device(1)
    screen.expect_device(2, status="OPERATION")
    assert "IDU-01" in screen.last_toast() and "응답" in screen.last_toast()


# ---------- REQ-GRP-007 ----------
@pytest.mark.parametrize("label, want", [
    ("운전", [1, 2]), ("정지", [i for i in ALL if i not in (1, 2, 4)]), ("에러", [4]), ("통신 불가", []),
    ("잠김", [2, 3]), ("처리 중", [5, 6]), ("응답 없음", [7]),
])
def test_grp_007_filter(screen, label, want):
    """[TC-GRP-007-A] 거르면 조건을 만족하는 장비만 보이고 알림에 상태와 대수가 있다"""
    screen.silent(7)
    screen.command(7, mode="HEAT")
    turn_on(screen, 1, 2)
    screen.command(2, 3, locked=True)
    screen.fault(4)
    options = screen.page.locator("#v2-state-filter option").all_inner_texts()
    option = next(o for o in options if o.startswith(label))
    # 처리 중(최소 0.3초)일 때 한 번에 보려고, 보내기와 거르기와 읽기를 페이지 안에서 이어서 한다.
    screen.select(5, 6)
    screen.edit(fan="HIGH")
    got = screen.page.evaluate("""option => {
        document.querySelector('.btn-apply-cmd').click();
        const s = document.getElementById('v2-state-filter'); s.value = [...s.options].find(o => o.text === option).value;
        s.dispatchEvent(new Event('change'));
        const cards = [...document.querySelectorAll('.ac-device-card')].filter(c => c.offsetParent).map(c => Number(c.id.split('-').pop()));
        const n = document.getElementById('v2-filter-note');
        return {cards, note: n.offsetParent ? n.innerText : ''}; }""", option)
    assert got["cards"] == want
    assert label in got["note"] and f"{len(want)}대" in got["note"]
    screen.settle()
    screen.page.click("#v2-filter-note button")
    assert visible_cards(screen) == ALL and not screen.page.locator("#v2-filter-note").is_visible()


def test_grp_007_shows_hidden_selected_count(screen):
    """[TC-GRP-007-B] 거르는 화면에서 선택했지만 안 보이는 장비 수가 보인다"""
    turn_on(screen, 1)
    screen.select(1, 2, 3)
    screen.page.select_option("#v2-state-filter", label=next(
        o for o in screen.page.locator("#v2-state-filter option").all_inner_texts() if o.startswith("운전")))
    screen.settle()
    assert visible_cards(screen) == [1]
    # 어느 자리에 적는지는 요구사항에 없으므로, 눈에 보이는 글 전체에서 찾는다.
    text = " ".join(screen.page.locator("body").inner_text().split())
    assert re.search(r"안 보이는\D{0,10}2대", text), "선택 중 안 보이는 장비 수가 화면에 없음"


def test_grp_007_offline_beats_error(screen):
    """[TC-GRP-007-C] 통신이 끊기면 고장 장비도 '통신 불가'로 거르고 '에러'에서 뺀다"""
    screen.fault(4)
    screen.gateway(False)
    screen.page.select_option("#v2-state-filter", label="통신 불가")
    screen.settle()
    assert visible_cards(screen) == ALL
    screen.page.select_option("#v2-state-filter", label="에러")
    screen.settle()
    assert visible_cards(screen) == []


# ---------- REQ-GRP-008 ----------
def count(screen, ids):
    ds = [screen.device(i) for i in ids]
    return {"운전": sum(d["status"] == "OPERATION" for d in ds), "정지": sum(d["status"] == "STOP" for d in ds),
            "통신 불가": sum(d["status"] == "OFFLINE" for d in ds), "에러": sum(d["status"] == "ERROR" for d in ds)}


def test_grp_008_board_counts(screen):
    """[TC-GRP-008-A] 현황판 수는 장비로 센 수와 같고, 그룹마다 + 그룹 밖 = 전체"""
    screen.make_group("회의실", 1, 2, 3)
    screen.make_group("로비", 4, 5)
    turn_on(screen, 1, 2, 4, 9)
    screen.fault(5)
    screen.settle()
    got = board(screen) if screen.open("status") is None else None
    assert got == {"전체": count(screen, ALL), "회의실": count(screen, [1, 2, 3]), "로비": count(screen, [4, 5]),
                   "그룹 밖": count(screen, range(6, 17))}
    assert got["전체"] == {"운전": 4, "정지": 11, "통신 불가": 0, "에러": 1}
    for state in got["전체"]:
        assert got["전체"][state] == got["회의실"][state] + got["로비"][state] + got["그룹 밖"][state]


def test_grp_008_offline_counts(screen):
    """[TC-GRP-008-B] 통신이 끊기면 고장 장비도 '통신 불가'로 센다(API도 같음)"""
    screen.make_group("회의실", 1, 2)
    screen.fault(1)
    screen.gateway(False)
    screen.open("status")
    screen.settle()
    got = board(screen)
    zero = {"운전": 0, "정지": 0, "에러": 0}
    assert got == {"전체": {**zero, "통신 불가": 16}, "회의실": {**zero, "통신 불가": 2}, "그룹 밖": {**zero, "통신 불가": 14}}
    _, body = screen.api("GET", "/api/status")
    assert body["counts"] == {"run": 0, "stop": 0, "off": 16, "err": 0}
    assert body["byGroup"]["회의실"] == {"run": 0, "stop": 0, "off": 2, "err": 0}
    assert body["ungrouped"] == {"run": 0, "stop": 0, "off": 14, "err": 0}


def test_grp_008_group_name_shown_as_typed(screen):
    """[TC-GRP-008-C] 그룹 이름은 현황판과 예약 목록에 적은 글자 그대로 보인다"""
    name = "<b>1층</b>"
    screen.make_group(name, 1, 2)
    screen.add_schedule("아침", target=f"G:{name}", power="OPERATION")
    screen.open("schedule")
    assert name in screen.page.locator("#v2-sch-list tr").inner_text()
    screen.open("status")
    assert name in board(screen)
    assert name in screen.page.locator("#v2-today").inner_text()
