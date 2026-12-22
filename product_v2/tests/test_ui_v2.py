# -*- coding: utf-8 -*-
"""화면 갱신(REQ-UI-001). 기대는 SRS_v2.md 14절에서만 정했다. 판정은 1초, 실제 시간은 요구 0.2초와 견줘 적는다."""
from statistics import median

from v2_support import screen  # noqa: F401

JUDGE_MS = 1000


def test_ui_001_refresh_after_change(screen, record_property):
    """[TC-UI-001-A] 값이 바뀌면 갱신 대기 표시가 켜졌다 꺼지고, 꺼진 뒤 카드가 내부 값과 같다"""
    ids = list(range(1, 9))
    screen.select(*ids)
    screen.edit(mode="HEAT")
    got = screen.page.evaluate("""ids => new Promise(done => {
        const waits = {}, changed = {}; let pendingSeen = false;
        document.querySelector('.btn-apply-cmd').click();
        const iv = setInterval(() => {
            if (window.__v2.renderPending) pendingSeen = true;
            ids.forEach(i => { const d = window.__vccs.devices.find(x => x.id === i);
                if (d.mode === 'HEAT' && !changed[i]) changed[i] = performance.now();
                if (changed[i] && !waits[i] && document.querySelector(`#device-card-${i} .card-mode-text`).textContent.includes('난방')) waits[i] = performance.now() - changed[i] + 1; });
            if (Object.keys(waits).length === ids.length || performance.now() > 1e6) { clearInterval(iv); done({waits, pendingSeen}); }
        }, 2); })""", ids)
    slowest = max(got["waits"].values())
    middle = median(got["waits"].values())
    record_property("slowest_ms", round(slowest))
    print(f"화면 갱신: 가운데 값 {middle:.0f}ms(요구 200ms), 가장 늦은 값 {slowest:.0f}ms(판정 {JUDGE_MS}ms)")
    assert got["pendingSeen"], "갱신을 기다리는 동안의 표시가 없음"
    assert slowest <= JUDGE_MS
    # 다른 장비가 끝날 때 함께 그려지면 늦은 갱신이 1초 안으로 가려지므로, 가운데 값은 요구 0.2초로 본다.
    assert middle <= 200, f"화면 갱신 가운데 값 {middle:.0f}ms"
    screen.settle()
    for i in ids:
        screen.expect_device(i, mode="HEAT")


def test_ui_001_lists_refresh_after_api_change(screen):
    """[TC-UI-001-B] API로 예약을 끄거나 지우면 열려 있는 그룹 목록의 '예약에 쓰임'도 1초 안에 바뀐다"""
    screen.make_group("회의실", 1)
    screen.add_schedule("아침", target="G:회의실", power="OPERATION")
    no = screen.schedules()[0]["no"]
    screen.open("group")
    row = screen.page.locator("#v2-group-list tr")
    assert "예약에 쓰임" in row.inner_text()
    screen.api("PATCH", f"/api/schedules/{no}", {"enabled": False})
    screen.page.wait_for_timeout(JUDGE_MS)
    assert "꺼 둔 예약에만 쓰임" in row.inner_text()
    screen.api("DELETE", f"/api/schedules/{no}")
    screen.page.wait_for_timeout(JUDGE_MS)
    assert "쓰임" not in row.inner_text()
