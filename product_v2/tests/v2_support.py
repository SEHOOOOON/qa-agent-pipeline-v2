# -*- coding: utf-8 -*-
"""새 기능 시험이 함께 쓰는 도구. 기대값은 여기 두지 않고 각 시험에 적는다."""
import os
import time
from pathlib import Path

import pytest
from playwright.sync_api import Page

# 일부러 망가뜨린 임시 사본에 같은 시험을 돌릴 때만 P1_V2_PAGE를 쓴다.
PAGE_PATH = Path(os.environ.get("P1_V2_PAGE") or Path(__file__).parent.parent / "virtual-controller.html")
URL = PAGE_PATH.resolve().as_uri()

CMD_MAX = 1700  # REQ-CMD-001: 1.5초 + 여유 0.2초
MODE_KO = {"COOL": "냉방", "HEAT": "난방", "FAN": "송풍", "DRY": "제습", "AUTO": "자동"}
FAN_KO = {"LOW": "약풍", "MED": "중풍", "HIGH": "강풍", "AUTO": "자동"}
STATE_CLASS = {"OPERATION": "state-run", "STOP": "state-stop", "ERROR": "state-error", "OFFLINE": "state-offline"}
DEFAULT = {"status": "STOP", "mode": "COOL", "setTemp": 24, "fanSpeed": "LOW", "locked": False, "errorCode": None}


class Screen:
    """화면을 누르고 읽는 도구. 제품 조작은 단추로 하고, 상황 만들기만 시험 도구 함수를 부른다."""

    def __init__(self, page: Page):
        self.page = page
        page.goto(URL, wait_until="load")
        self._ready()

    def _ready(self):
        self.page.wait_for_selector("#device-card-1")
        self.page.wait_for_function("() => window.__vccs && window.__vccs.v2 && !window.__v2.renderPending")
        # 안내는 다음 안내가 덮어쓰므로, 화면에 뜬 글을 차례로 모은다.
        self.page.evaluate("""() => {
            window.__toasts = [];
            const t = document.getElementById('global-toast');
            new MutationObserver(() => window.__toasts.push(t.innerText)).observe(t, {childList: true, characterData: true, subtree: true});
        }""")

    def reload(self):
        self.page.reload(wait_until="load")
        self._ready()

    def as_viewer(self):
        """보기 전용 권한이 주어진 상태를 만든다(역할 전환 단추는 제품 범위 밖)."""
        self.page.evaluate("() => localStorage.setItem('vccs_simulator_role', 'VIEWER')")
        self.reload()

    # ---- 고르기·적용 ----
    def select(self, *ids):
        """카드를 눌러 정확히 이 장비들만 고른다. 마지막에 누른 장비가 패널의 기준이다."""
        self.close_all()
        multi = self.page.locator("#chk-multi-select")
        if len(ids) == 1:
            if multi.is_checked():
                self.page.click("#btn-multi-select-trigger", position={"x": 60, "y": 12})
            self.page.click(f"#device-card-{ids[0]} .card-body-split")
        else:
            if not multi.is_checked():
                self.page.click("#btn-multi-select-trigger", position={"x": 60, "y": 12})
            for i in self.selected():
                self.page.click(f"#device-card-{i} .card-body-split")
            for i in ids:
                self.page.click(f"#device-card-{i} .card-body-split")
        assert self.selected() == list(ids)

    def selected(self):
        return self.page.evaluate("() => window.__vccs.selectedUnitIds.slice()")

    def edit(self, status=None, mode=None, temp_by=0, fan=None, locked=None):
        """제어 패널의 대기값만 바꾼다(적용은 따로)."""
        p = self.page
        if status:
            p.click("#det-power-on-btn" if status == "OPERATION" else "#det-power-off-btn")
        if mode:
            p.click(f"#det-mode-{mode.lower()}")
        for _ in range(abs(temp_by)):
            p.click("#det-temp-up-btn" if temp_by > 0 else "#det-temp-down-btn")
        if fan:
            p.click(f"#det-fan-{fan.lower()}")
        if locked is not None:
            p.click("#det-lock-on-btn" if locked else "#det-lock-off-btn")

    def apply(self):
        self.page.click(".btn-apply-cmd")

    def command(self, *ids, **edit):
        """고르고, 바꾸고, 적용한 뒤 끝날 때까지 기다린다."""
        self.select(*ids)
        self.edit(**edit)
        self.apply()
        self.settle()

    def settle(self, timeout=4000):
        self.page.wait_for_function(
            "() => window.__v2.processing.size === 0 && !window.__v2.renderPending", timeout=timeout)

    def wait_past_command(self):
        """막힌 명령은 기다릴 신호가 없으므로, 반영될 수 있는 가장 늦은 때를 지난 뒤 판정한다."""
        self.page.wait_for_timeout(CMD_MAX)
        self.settle()

    # ---- 읽기 ----
    def device(self, i):
        return self.page.evaluate(
            """i => { const d = window.__vccs.devices.find(x => x.id === i);
                return {status: d.status, mode: d.mode, setTemp: d.setTemp, fanSpeed: d.fanSpeed, locked: !!d.locked, errorCode: d.errorCode || null}; }""", i)

    def name(self, i):
        return f"IDU-{i - 1:02d}"

    def card(self, i):
        return self.page.locator(f"#device-card-{i}")

    def badges(self, i):
        return self.card(i).locator(".v2-badge").all_inner_texts()

    def panel(self):
        """제어 패널에 눌린 단추로 보이는 값."""
        return self.page.evaluate("""() => {
            const on = o => Object.keys(o).filter(k => document.getElementById(o[k]).classList.contains('active')).join();
            return {status: on({OPERATION: 'det-power-on-btn', STOP: 'det-power-off-btn'}),
                mode: on({COOL: 'det-mode-cool', HEAT: 'det-mode-heat', FAN: 'det-mode-fan', DRY: 'det-mode-dry', AUTO: 'det-mode-auto'}),
                fanSpeed: on({LOW: 'det-fan-low', MED: 'det-fan-med', HIGH: 'det-fan-high', AUTO: 'det-fan-auto'}),
                locked: document.getElementById('det-lock-on-btn').classList.contains('active'),
                temp: document.getElementById('det-temp-display').innerText.trim()}; }""")

    def expect_device(self, i, **changes):
        """내부 값과 카드를 각각 본다. 적지 않은 항목은 처음 값이어야 한다."""
        want = {**DEFAULT, **changes}
        got = self.device(i)
        assert got == want, f"{self.name(i)} 내부 값: 기대 {want}, 실제 {got}"
        card = self.page.evaluate("""i => { const c = document.getElementById('device-card-' + i);
            return {cls: [...c.classList], text: c.textContent.replace(/\\s+/g, ' '), set: c.querySelector('.card-set-temp').textContent.trim(),
                    mode: c.querySelector('.card-mode-text').textContent.trim(), fan: c.querySelector('.fan-speed-indicator').textContent.trim()}; }""", i)
        states = [c for c in card["cls"] if c.startswith("state-")]
        assert states == [STATE_CLASS[want["status"]]], f"{self.name(i)} 카드 상태: {states}"
        assert MODE_KO[want["mode"]] in card["mode"], f"{self.name(i)} 카드 모드: {card['mode']}"
        assert card["fan"] == FAN_KO[want["fanSpeed"]], f"{self.name(i)} 카드 풍량: {card['fan']}"
        assert card["set"] == ("---" if want["mode"] in ("FAN", "DRY") else f"{want['setTemp']}.0°C"), f"{self.name(i)} 카드 온도: {card['set']}"
        assert ("locked" in card["cls"]) == want["locked"], f"{self.name(i)} 카드 잠금 표시"
        if want["errorCode"]:
            assert want["errorCode"] in card["text"]

    def toasts(self):
        return self.page.evaluate("() => window.__toasts.slice()")

    def last_toast(self):
        t = self.toasts()
        return t[-1] if t else ""

    def clear_toasts(self):
        self.page.evaluate("() => { window.__toasts = []; }")

    def history(self, since=0, **match):
        """이력(오래된 것부터). since 번호 뒤의 것만, 종류·장비로 고를 수 있다."""
        rows = self.page.evaluate("() => window.__v2.history.map(h => ({...h}))")
        return [h for h in rows if h["n"] > since and all(h[k] == v for k, v in match.items())]

    def last_no(self):
        h = self.history()
        return h[-1]["n"] if h else 0

    # ---- 상황 만들기(시험 도구) ----
    def silent(self, i, on=True):
        self.page.evaluate("([on, i]) => v2SetFail(on, i)", [on, i])

    def reboot(self, i):
        self.page.evaluate("i => v2Reboot(i)", i)

    def wait_reboot(self):
        self.page.wait_for_function("() => window.__v2.rebooting.size === 0 && !window.__v2.renderPending", timeout=4000)

    def gateway(self, on):
        self.page.evaluate("on => setGatewayState(on)", on)

    def fault(self, i, code="CH05"):
        self.select(i)
        self.page.evaluate("c => injectSelectedError(c)", code)

    def clear_fault(self, i):
        self.select(i)
        self.page.evaluate("() => clearSelectedError()")

    def local_temp(self, i, delta):
        self.page.evaluate("([d, i]) => v2LocalTemp(d, i)", [delta, i])

    def local_power(self, i, on):
        self.page.evaluate("([on, i]) => v2LocalPower(on, i)", [on, i])

    # ---- 창·API ----
    def close_all(self):
        """열린 창이 있으면 닫는다(창이 열려 있으면 뒤쪽 메뉴와 카드를 누를 수 없다)."""
        for button in self.page.locator(".v2-modal:not([hidden]) button:text-is('닫기')").all():
            button.click()

    def open(self, name):
        if self.page.locator(f"#v2-{name}-modal").is_visible():
            return
        self.close_all()
        self.page.click(f"#v2-tab-{name}")
        self.page.wait_for_selector(f"#v2-{name}-modal:not([hidden])")

    def close(self, name):
        self.page.click(f"#v2-{name}-modal button:text-is('닫기')")

    def api(self, method, path, body=None, role=None):
        """페이지 안 API. (상태 번호, 본문)을 돌려준다."""
        r = self.page.evaluate(
            """async ([m, p, b, role]) => { const r = await fetch(p, {method: m, headers: role ? {'X-Role': role} : {}, body: b === null ? undefined : JSON.stringify(b)});
                return [r.status, await r.json()]; }""", [method, path, body, role])
        return r[0], r[1]

    def command_result(self, command_id):
        # 횟수로 세면 빠른 컴퓨터일수록 먼저 포기하므로 시간으로 기다린다. 1.7초 규칙은 각 시험이 durationMs로 본다.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            status, body = self.api("GET", f"/api/commands/{command_id}")
            assert status == 200
            if body["status"] != "PENDING":
                return body
            self.page.wait_for_timeout(50)
        raise AssertionError(f"명령 {command_id}이 끝나지 않음")

    def make_group(self, name, *ids):
        """그룹 화면에서 장비를 체크하고 이름을 적어 만든다."""
        self.open("group")
        for i in ids:
            self.page.check(f"#v2-group-devs input[value='{i}']")
        self.page.fill("#v2-group-name", name)
        self.page.click("#v2-group-save")
        self.close("group")

    def groups(self):
        return self.page.evaluate("() => Object.fromEntries(window.__v2.groups.map(g => [g.name, g.ids.slice()]))")

    # ---- 예약 ----
    def add_schedule(self, name="예약", days=(1,), time="08:01", target="ALL", devices=(), **action):
        """예약 창에서 만든다. action: power, mode, temp, fan, lock(화면 고르기 값 그대로)."""
        p = self.page
        self.open("schedule")
        for d in range(7):
            p.locator(f"#v2-sch-days input[value='{d}']").set_checked(d in days)
        p.fill("#v2-sch-name", name)
        p.fill("#v2-sch-time", time)
        p.select_option("#v2-sch-target", "DEV" if devices else target)
        if devices:
            for box in p.locator("#v2-sch-devs input").all():
                box.set_checked(int(box.get_attribute("value")) in devices)
        for key in ("power", "mode", "fan", "lock"):
            p.select_option(f"#v2-sch-{key}", action.get(key, ""))
        p.fill("#v2-sch-temp", str(action.get("temp", "")))
        p.click("#v2-sch-add")
        self.close("schedule")

    def schedules(self):
        return self.page.evaluate("() => JSON.parse(JSON.stringify(window.__v2.schedules))")

    def advance(self, minutes):
        self.page.evaluate("m => { v2Advance(m); }", minutes)
        self.settle()

    def set_clock(self, day, time):
        self.page.evaluate("""([d, t]) => { document.getElementById('v2-set-day').value = d;
            document.getElementById('v2-set-time').value = t; v2SetClock(); }""", [str(day), time])
        self.settle()


@pytest.fixture
def screen(page: Page):
    """빈 저장 상태에서 연 화면. 시험이 끝날 때 페이지 오류가 없었는지도 본다."""
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    yield Screen(page)
    assert not errors, f"페이지 오류: {errors}"
