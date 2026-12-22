# -*- coding: utf-8 -*-
"""이미 있는 창의 열고 닫기, 키보드 초점, 비어 있을 때 안내, 폭 1440·1280에서 겹침(작업 4).

요구사항에 정한 글이 없어, 화면에 이미 있는 동작이 다섯 창에서 똑같이 되는지만 본다.
"""
import pytest

from v2_support import screen  # noqa: F401

DIALOGS = ["status", "group", "schedule", "history", "api"]


@pytest.mark.parametrize("name", DIALOGS)
def test_dialog_open_and_close(screen, name):
    """[TC-DIALOG-001] 창을 열면 초점이 창 안으로 가고, 닫기·ESC·바깥 누르기로 닫힌다"""
    box = screen.page.locator(f"#v2-{name}-modal")
    ways = {"닫기": lambda: screen.close(name), "ESC": lambda: screen.page.keyboard.press("Escape"),
            "바깥": lambda: box.click(position={"x": 5, "y": 5})}
    for way, close in ways.items():
        screen.open(name)
        screen.page.wait_for_function("id => document.getElementById(id).contains(document.activeElement)", arg=f"v2-{name}-modal", timeout=2000)
        close()
        assert box.is_hidden(), way
        assert "v2-open" not in screen.page.locator(f"#v2-tab-{name}").get_attribute("class"), way


def test_dialog_empty_messages(screen):
    """[TC-DIALOG-002] 그룹·예약·이력이 비어 있으면 비었다고 알린다"""
    for name, place, text in (("group", "#v2-group-list", "그룹 없음"), ("schedule", "#v2-sch-list", "예약 없음"),
                              ("history", "#v2-hist-list", "이력 없음"), ("status", "#v2-today", "오늘 예약 없음")):
        screen.open(name)
        assert text in screen.page.locator(place).inner_text()


@pytest.mark.parametrize("width", [1600, 1440, 1280])
def test_dialog_fits_width(screen, width):
    """[TC-DIALOG-003] 내용이 있는 창과 첫 화면의 단추가 화면 밖으로 나가거나 서로 겹치지 않는다"""
    screen.page.set_viewport_size({"width": width, "height": 900})
    screen.make_group("가나다라마바사아자차카타", 1, 2, 3)
    screen.make_group("회의실", 4, 5)
    screen.add_schedule("가나다라마바사아자차카타", devices=[1, 2, 3], power="OPERATION", mode="HEAT", temp=27, fan="HIGH", lock="true")
    problems = {}
    for name in [None, *DIALOGS]:
        if name:
            screen.open(name)
        else:
            screen.close_all()
        got = screen.page.evaluate("""id => {
            const root = id ? document.querySelector('#' + id + ' .v2-box') : document.body;
            const rr = root.getBoundingClientRect(), bad = [];
            const right = id ? rr.right : innerWidth;
            if (rr.right > innerWidth + 1 || rr.left < -1) bad.push('창이 화면 밖');
            const shown = e => e.checkVisibility({opacityProperty: true, visibilityProperty: true});
            const parts = [...root.querySelectorAll('button, select, input, textarea')].filter(shown)
                .filter(e => id || !e.closest('.v2-modal, .qa-drawer')).map(e => [e, e.getBoundingClientRect()]).filter(x => x[1].width > 0);
            const label = e => e.id || e.innerText.trim() || e.className;
            parts.forEach(([e, r]) => { if (r.right > right + 1 && !e.closest('.v2-scroll')) bad.push('밖: ' + label(e)); });
            for (let i = 0; i < parts.length; i++) for (let j = i + 1; j < parts.length; j++) {
                const [a, x] = parts[i], [b, y] = parts[j]; if (a.contains(b) || b.contains(a)) continue;
                const w = Math.min(x.right, y.right) - Math.max(x.left, y.left), h = Math.min(x.bottom, y.bottom) - Math.max(x.top, y.top);
                if (w > 2 && h > 2) bad.push('겹침: ' + label(a) + ' / ' + label(b)); }
            return bad; }""", f"v2-{name}-modal" if name else None)
        if got:
            problems[name or "첫 화면"] = got
    assert not problems, problems
