# -*- coding: utf-8 -*-
"""예약 운전(REQ-SCH-001~010). 기대는 SRS_v2.md 10절에서만 정했다. 시험 시계는 월요일 08:00에서 시작한다."""
import pytest

from v2_support import screen  # noqa: F401

SUN, MON, TUE = 0, 1, 2


def row_texts(screen):
    screen.open("schedule")
    rows = [r.inner_text() for r in screen.page.locator("#v2-sch-list tr").all()]
    screen.close("schedule")
    return [r for r in rows if "예약 없음" not in r]


def today_texts(screen):
    screen.open("status")
    rows = screen.page.locator("#v2-today li").all_inner_texts()
    screen.close("status")
    return rows


def details(screen, since, **match):
    return [h["detail"] for h in screen.history(since, type="예약", **match)]


# ---------- REQ-SCH-001 ----------
def test_sch_001_full_schedule(screen):
    """[TC-SCH-001-A] 다섯 항목 예약이 목록·오늘의 예약에 보이고 새로고침 뒤에도 남아 실행된다"""
    screen.add_schedule("아침", days=[MON], time="08:01", devices=[1, 2],
                        power="OPERATION", mode="HEAT", temp=27, fan="HIGH", lock="true")

    def check():
        (row,), (today,) = row_texts(screen), today_texts(screen)
        for text in (row, today):
            assert "켜기 · 모드 난방 · 설정 27°C · 풍량 강풍 · 잠금" in text
            assert "IDU-00" in text and "IDU-01" in text and "아침" in text and "08:01" in text

    check()
    screen.reload()
    check()
    screen.expect_device(1)
    screen.advance(1)
    for i in (1, 2):
        screen.expect_device(i, status="OPERATION", mode="HEAT", setTemp=27, fanSpeed="HIGH", locked=True)
    screen.expect_device(3)


def test_sch_001_only_chosen_item_changes(screen):
    """[TC-SCH-001-B] 고른 항목만 바뀌고, 그룹을 대상으로 하면 그 그룹만 바뀐다"""
    screen.command(1, status="OPERATION", mode="HEAT", fan="MED")
    screen.make_group("회의실", 1)
    screen.add_schedule("온도만", target="G:회의실", temp=20)
    screen.advance(1)
    screen.expect_device(1, status="OPERATION", mode="HEAT", fanSpeed="MED", setTemp=20)
    screen.expect_device(2)


def test_sch_001_today_shows_disabled(screen):
    """[TC-SCH-001-C] 오늘의 예약은 시계의 요일 기준이고 꺼 둔 예약은 '(꺼 둠)'으로 보인다"""
    screen.add_schedule("오늘", days=[MON], power="STOP")
    screen.add_schedule("내일", days=[TUE], power="STOP")
    screen.open("schedule")
    screen.page.locator("#v2-sch-list input").first.uncheck()
    screen.close("schedule")
    (today,) = today_texts(screen)
    assert "오늘" in today and "(꺼 둠)" in today


def test_sch_001_fahrenheit(screen):
    """[TC-SCH-001-D] °F 화면에서는 °F로 넣고 보이며, 저장과 이력은 °C다"""
    screen.page.click("#unit-f-btn")
    since = screen.last_no()
    screen.add_schedule("화씨", temp=81)
    assert screen.schedules()[0]["set"] == {"setTemp": 27}
    assert "설정 81°F" in row_texts(screen)[0] and "설정 81°F" in today_texts(screen)[0]
    assert "설정 27°C" in details(screen, since)[0]
    screen.clear_toasts()
    screen.add_schedule("범위 밖", temp=87)
    assert len(screen.schedules()) == 1 and "61~86" in screen.last_toast()
    screen.advance(1)
    assert screen.device(1)["setTemp"] == 27


# ---------- REQ-SCH-002 ----------
@pytest.mark.parametrize("change", [
    {"days": []}, {"time": ""}, {"power": ""}, {"name": ""}, {"name": "   "}, {"name": "가나다라마바사아자차카타파"},
    {"temp": 15}, {"temp": 31}, {"temp": "24.5"},
], ids=["no_day", "no_time", "no_action", "no_name", "blank_name", "13chars", "15C", "31C", "24.5C"])
def test_sch_002_rejects(screen, change):
    """[TC-SCH-002-A] 입력이 틀리면 만들지 않고 안내한다"""
    screen.add_schedule(**{"name": "아침", "power": "OPERATION", **change})
    assert screen.last_toast() and "추가했습니다" not in screen.last_toast()
    assert screen.schedules() == [] and row_texts(screen) == []


def test_sch_002_rejects_no_device(screen):
    """[TC-SCH-002-B] '장비 고르기'인데 체크한 장비가 없으면 만들지 않는다"""
    screen.open("schedule")
    screen.page.check("#v2-sch-days input[value='1']")
    screen.page.fill("#v2-sch-name", "아침")
    screen.page.select_option("#v2-sch-power", "OPERATION")
    screen.page.select_option("#v2-sch-target", "DEV")
    screen.page.click("#v2-sch-add")
    assert "장비" in screen.last_toast()
    assert screen.schedules() == []


def test_sch_002_rejects_temp_not_a_number(screen):
    """[TC-SCH-002-C] 설정 온도 칸에 숫자가 아닌 글이 있으면 만들지 않는다"""
    screen.open("schedule")
    screen.page.check("#v2-sch-days input[value='1']")
    screen.page.fill("#v2-sch-name", "아침")
    screen.page.select_option("#v2-sch-power", "OPERATION")
    screen.page.click("#v2-sch-temp")
    screen.page.keyboard.type("2-")
    screen.page.click("#v2-sch-add")
    assert screen.schedules() == [], "틀린 온도를 버리고 예약을 만듦"
    assert "온도" in screen.last_toast()


def test_sch_002_limit_20(screen):
    """[TC-SCH-002-D] 20개까지 되고 21번째는 거부한다(API는 409 LIMIT), 12자 이름은 된다"""
    body = {"name": "예약", "days": [1], "time": "10:00", "set": {"status": "STOP"}, "target": "ALL"}
    for _ in range(19):
        assert screen.api("POST", "/api/schedules", body)[0] == 201
    screen.add_schedule(" 가나다라마바사아자차카타 ", power="STOP")
    assert len(screen.schedules()) == 20 and screen.schedules()[-1]["name"] == "가나다라마바사아자차카타"
    screen.clear_toasts()
    screen.add_schedule("넘침", power="STOP")
    assert "20" in screen.last_toast()
    status, got = screen.api("POST", "/api/schedules", body)
    assert (status, got["error"]["code"]) == (409, "LIMIT")
    assert len(row_texts(screen)) == 20


# ---------- REQ-SCH-003 ----------
@pytest.mark.parametrize("upper, lower", [("OPERATION", "STOP"), ("STOP", "OPERATION")], ids=["off_wins", "on_wins"])
def test_sch_003_lower_wins(screen, upper, lower):
    """[TC-SCH-003-A] 같은 시각이면 목록에서 아래 예약이 이긴다"""
    screen.add_schedule("위", power=upper)
    screen.add_schedule("아래", power=lower)
    assert ["위" in t for t in row_texts(screen)] == [True, False]
    screen.advance(1)
    screen.expect_device(1, status=lower)


def test_sch_003_disabled_not_counted(screen):
    """[TC-SCH-003-B] 꺼 둔 아래 예약은 순서에 끼지 않는다"""
    screen.add_schedule("위", power="OPERATION")
    screen.add_schedule("아래", power="STOP")
    screen.open("schedule")
    screen.page.locator("#v2-sch-list input").last.uncheck()
    screen.advance(1)
    screen.expect_device(1, status="OPERATION")


# ---------- REQ-SCH-004 ----------
def test_sch_004_skips_blocked(screen):
    """[TC-SCH-004-A] 잠김·오류·응답 없음·처리 중 장비는 그대로 두고 이력에 남긴다"""
    screen.command(1, locked=True)
    screen.fault(2)
    screen.silent(3)
    screen.add_schedule("아침", devices=[1, 2, 3, 4, 5], mode="HEAT")
    screen.select(4)
    screen.edit(fan="HIGH")
    since = screen.last_no()
    screen.clear_toasts()
    screen.page.evaluate("() => { document.querySelector('.btn-apply-cmd').click(); v2Advance(1); }")
    notice = next(t for t in screen.toasts() if "아침" in t)
    assert "1대 적용" in notice and "4대 건너뜀" in notice, notice
    screen.wait_past_command()
    screen.expect_device(1, locked=True)
    screen.expect_device(2, status="ERROR", errorCode="CH05")
    screen.expect_device(3)
    screen.expect_device(4, fanSpeed="HIGH")
    screen.expect_device(5, mode="HEAT")
    for name, why in (("IDU-00", "잠긴"), ("IDU-01", "오류"), ("IDU-02", "응답 없음"), ("IDU-03", "처리 중")):
        got = details(screen, since, device=name)
        assert len(got) == 1 and why in got[0], (name, got)
        assert "실행:" not in got[0]


def test_sch_004_offline(screen):
    """[TC-SCH-004-B] 통신이 끊긴 동안은 '실행 못 함'이고 복구 뒤에도 실행되지 않는다"""
    screen.add_schedule("아침", devices=[1], mode="HEAT")
    screen.gateway(False)
    since = screen.last_no()
    screen.advance(1)
    assert ["실행 못 함" in d for d in details(screen, since)] == [True]
    screen.gateway(True)
    screen.wait_past_command()
    screen.expect_device(1)


def test_sch_004_unlock_only(screen):
    """[TC-SCH-004-C] 잠긴 장비에 해제+다른 항목 예약이면 잠금만 풀린다"""
    screen.command(1, locked=True)
    screen.add_schedule("해제", devices=[1, 2], mode="HEAT", lock="false")
    since = screen.last_no()
    screen.advance(1)
    screen.expect_device(1)
    screen.expect_device(2, mode="HEAT")
    assert "잠금 해제만" in details(screen, since, device="IDU-00")[0]


def test_sch_004_after_reboot(screen):
    """[TC-SCH-004-D] 재부팅 중인 장비는 재부팅이 끝난 뒤 실행하고 적용으로 센다"""
    screen.add_schedule("아침", devices=[1], mode="HEAT")
    screen.reboot(1)
    screen.clear_toasts()
    screen.advance(1)
    screen.expect_device(1)
    assert "1대 적용" in screen.last_toast() and "건너뜀" not in screen.last_toast()
    screen.wait_reboot()
    screen.expect_device(1, mode="HEAT")


def test_sch_004_after_reboot_error(screen):
    """[TC-SCH-004-E] 재부팅이 끝났을 때 고장이면 건너뛰고 이력에 남긴다"""
    screen.add_schedule("아침", devices=[1], mode="HEAT")
    screen.reboot(1)
    screen.advance(1)
    screen.fault(1)
    since = screen.last_no()
    screen.wait_reboot()
    screen.expect_device(1, status="ERROR", errorCode="CH05")
    assert ["건너뜀" in d for d in details(screen, since)] == [True]


# ---------- REQ-SCH-005 ----------
def test_sch_005_advance_excludes_start(screen):
    """[TC-SCH-005-A] 08:00에서 +1분이면 08:01만 실행하고 08:00은 하지 않는다"""
    screen.add_schedule("출발", time="08:00", devices=[1], power="OPERATION")
    screen.add_schedule("도착", time="08:01", devices=[2], power="OPERATION")
    screen.add_schedule("나중", time="08:02", devices=[3], power="OPERATION")
    screen.advance(1)
    screen.expect_device(1)
    screen.expect_device(2, status="OPERATION")
    screen.expect_device(3)


def test_sch_005_set_clock(screen):
    """[TC-SCH-005-B] 시각을 맞추면 사이의 예약은 빼고 맞춘 시각의 예약만 실행한다"""
    screen.add_schedule("사이", time="08:30", devices=[1], power="OPERATION")
    screen.add_schedule("도착", time="09:00", devices=[2], power="OPERATION")
    since = screen.last_no()
    screen.set_clock(MON, "09:00")
    screen.wait_past_command()
    screen.expect_device(1)
    screen.expect_device(2, status="OPERATION")
    assert any("사이의 예약은 실행 안 함" in h["detail"] for h in screen.history(since))


@pytest.mark.parametrize("minutes, runs", [(1439, True), (1440, False), (1500, False)])
def test_sch_005_full_day(screen, minutes, runs):
    """[TC-SCH-005-C] 하루 이상 한꺼번에 돌리면 실행하지 않고, 하루 미만이면 실행한다"""
    screen.add_schedule("사이", days=[MON, TUE], time="08:30", devices=[1], power="OPERATION")
    since = screen.last_no()
    screen.advance(minutes)
    screen.wait_past_command()
    screen.expect_device(1, status="OPERATION" if runs else "STOP")
    assert any("사이의 예약은 실행 안 함" in h["detail"] for h in screen.history(since)) != runs


# ---------- REQ-SCH-006·008 ----------
def test_sch_006_viewer(screen):
    """[TC-SCH-006-A] 보기 전용은 예약을 만들거나 끄거나 지울 수 없다"""
    screen.add_schedule("아침", power="OPERATION")
    before = screen.schedules()
    screen.as_viewer()
    screen.add_schedule("저녁", power="STOP")
    assert "권한" in screen.last_toast()
    screen.open("schedule")
    box = screen.page.locator("#v2-sch-list input")
    screen.clear_toasts()
    box.click()
    assert "권한" in screen.last_toast() and box.is_checked()
    screen.clear_toasts()
    screen.page.click("#v2-sch-list button")
    assert "권한" in screen.last_toast()
    assert screen.schedules() == before and len(row_texts(screen)) == 1


def test_sch_008_toggle_and_delete(screen):
    """[TC-SCH-008-A] 끄면 실행 안 하고, 켜면 실행하고, 지우면 사라지며 셋 다 이력에 남는다"""
    screen.add_schedule("아침", power="OPERATION")
    since = screen.last_no()
    screen.open("schedule")
    box = screen.page.locator("#v2-sch-list input")
    box.uncheck()
    screen.advance(1)
    screen.expect_device(1)
    screen.set_clock(MON, "08:00")
    box.check()
    screen.advance(1)
    screen.expect_device(1, status="OPERATION")
    screen.page.click("#v2-sch-list button")
    assert screen.schedules() == []
    managed = [d for d in details(screen, since) if d.endswith(("켬", "끔", "삭제"))]
    assert [d.split()[-1] for d in managed] == ["끔", "켬", "삭제"]
    screen.command(1, status="STOP")
    screen.set_clock(MON, "08:00")
    screen.advance(1)
    screen.wait_past_command()
    screen.expect_device(1)


# ---------- REQ-SCH-007 ----------
@pytest.mark.parametrize("now, action", [
    ("COOL", {"mode": "FAN", "temp": 20}), ("COOL", {"mode": "DRY", "temp": 20}), ("FAN", {"temp": 20}),
], ids=["to_fan", "to_dry", "already_fan"])
def test_sch_007_keeps_temp(screen, now, action):
    """[TC-SCH-007-A] 송풍·제습이 되는 예약은 설정 온도를 바꾸지 않고 이력에 사유를 남긴다"""
    if now != "COOL":
        screen.command(1, mode=now)
    screen.add_schedule("아침", devices=[1], **action)
    since = screen.last_no()
    screen.advance(1)
    screen.expect_device(1, mode=action.get("mode", now), setTemp=24)
    assert "설정 온도는 적용 안 함" in details(screen, since, device="IDU-00")[0]


def test_sch_007_applies_when_mode_allows(screen):
    """[TC-SCH-007-B] 송풍 장비라도 냉방이 되는 예약이면 온도까지 바뀐다"""
    screen.command(1, mode="FAN")
    screen.add_schedule("아침", devices=[1], mode="COOL", temp=20)
    screen.advance(1)
    screen.expect_device(1, mode="COOL", setTemp=20)


# ---------- REQ-SCH-009 ----------
def test_sch_009_result_counts(screen):
    """[TC-SCH-009-A] 예약마다 이름과 적용·건너뜀 대수를 알리고, 값이 이미 같아도 적용으로 센다"""
    screen.command(1, locked=True)
    screen.command(2, status="OPERATION")
    screen.add_schedule("아침", devices=[1, 2, 3], power="OPERATION")
    screen.add_schedule("청소", devices=[4], mode="FAN")
    screen.clear_toasts()
    screen.advance(1)
    first, second = screen.last_toast().split(" / ")
    assert "아침" in first and "2대 적용" in first and "1대 건너뜀" in first
    assert "청소" in second and "1대 적용" in second and "건너뜀" not in second


def test_sch_009_not_run_reason(screen):
    """[TC-SCH-009-B] 실행하지 못하면 까닭(대상 장비 없음, 통신 끊김)을 알린다"""
    screen.make_group("회의실", 1)
    screen.add_schedule("아침", target="G:회의실", power="OPERATION")
    screen.open("schedule")
    box = screen.page.locator("#v2-sch-list input")
    box.uncheck()
    assert screen.api("DELETE", "/api/groups/회의실")[0] == 200
    box.check()
    screen.advance(1)
    assert "실행 못 함" in screen.last_toast() and "대상 장비 없음" in screen.last_toast()
    screen.close("schedule")
    screen.add_schedule("점심", time="08:03", power="OPERATION")
    screen.gateway(False)
    screen.advance(2)
    assert "실행 못 함" in screen.last_toast() and "통신 끊김" in screen.last_toast()


# ---------- REQ-SCH-010 ----------
def test_sch_010_midnight(screen):
    """[TC-SCH-010-A] 자정을 넘으면 바뀐 요일의 예약을 실행한다"""
    screen.set_clock(SUN, "23:55")
    screen.add_schedule("일 밤", days=[SUN], time="23:59", devices=[1], power="OPERATION")
    screen.add_schedule("월 자정", days=[MON], time="00:00", devices=[2], power="OPERATION")
    screen.add_schedule("일 자정", days=[SUN], time="00:00", devices=[3], power="OPERATION")
    screen.add_schedule("토 자정", days=[6], time="00:00", devices=[4], power="OPERATION")
    screen.advance(10)
    screen.wait_past_command()
    screen.expect_device(1, status="OPERATION")
    screen.expect_device(2, status="OPERATION")
    screen.expect_device(3)
    screen.expect_device(4)
