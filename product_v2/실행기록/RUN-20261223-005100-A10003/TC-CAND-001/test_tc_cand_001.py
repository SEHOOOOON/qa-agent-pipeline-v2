from __future__ import annotations

import json
import os
import re
from pathlib import Path
from time import monotonic

from playwright.sync_api import sync_playwright

# RUN_ID: RUN-20261223-005100-A10003
# SOURCE_TC: TC-CAND-001
RUN_ID = 'RUN-20261223-005100-A10003'
TC_ID = 'TC-CAND-001'
TARGET_URL = os.environ['QA_TARGET_URL']
EVIDENCE_DIR = Path(os.environ['QA_EVIDENCE_DIR'])

LIBRARY = "const V = window.__v2; const dev = id => window.__vccs.devices.find(d => d.id === Number(id)); const seen = e => !!e && getComputedStyle(e).visibility !== 'hidden' && e.getClientRects().length > 0; const text = s => { const e = document.querySelector(s); return seen(e) ? e.innerText.trim() : ''; }; const cell = (r, i) => r.cells[i] ? r.cells[i].innerText.trim() : null; const number = e => { const m = seen(e) ? e.innerText.match(/-?\\d+(?:\\.\\d+)?/) : null; return m ? Number(m[0]) : null; }; const same = (a, b) => JSON.stringify(a) === JSON.stringify(b); const control = id => { const d = dev(id); return {status: d.status, mode: d.mode, fanSpeed: d.fanSpeed, setTemp: d.setTemp, locked: !!d.locked}; }; const others = p => window.__vccs.devices.map(d => d.id).filter(id => !p.split(',').includes(String(id))); const pick = (o, has) => { const k = Object.keys(o).filter(x => has(o[x])); return k.length === 1 ? k[0] : null; }; const card = id => { const c = document.getElementById('device-card-' + id), k = x => c.classList.contains(x), t = s => c.querySelector(s).innerText.trim(), n = t('.card-set-temp').match(/-?\\d+(?:\\.\\d+)?/), lock = c.querySelector('.card-lock-indicator'); return {status: pick({OPERATION: 'state-run', STOP: 'state-stop', ERROR: 'state-error', OFFLINE: 'state-offline'}, k), mode: pick({COOL: '냉방', HEAT: '난방', FAN: '송풍', DRY: '제습', AUTO: '자동'}, x => t('.card-mode-text').endsWith(x)), fanSpeed: pick({LOW: '약풍', MED: '중풍', HIGH: '강풍', AUTO: '자동'}, x => t('.fan-speed-indicator').endsWith(x)), setTemp: n ? Number(n[0]) : null, locked: k('locked') === seen(lock) ? k('locked') : null}; }; const panel = () => { const on = s => document.querySelector(s).classList.contains('active'), n = document.querySelector('#det-temp-display').innerText.match(/-?\\d+(?:\\.\\d+)?/), lock = pick({yes: '#det-lock-on-btn', no: '#det-lock-off-btn'}, on); return {status: pick({OPERATION: '#det-power-on-btn', STOP: '#det-power-off-btn'}, on), mode: pick({COOL: '#det-mode-cool', HEAT: '#det-mode-heat', FAN: '#det-mode-fan', DRY: '#det-mode-dry', AUTO: '#det-mode-auto'}, on), fanSpeed: pick({LOW: '#det-fan-low', MED: '#det-fan-med', HIGH: '#det-fan-high', AUTO: '#det-fan-auto'}, on), setTemp: n ? Number(n[0]) : null, locked: lock === null ? null : lock === 'yes'}; };"
WINDOWS = {'status': {'open': '#v2-tab-status', 'opened': '#v2-status-modal:not([hidden])', 'close': "#v2-status-modal button:text-is('닫기')"}, 'group': {'open': '#v2-tab-group', 'opened': '#v2-group-modal:not([hidden])', 'close': "#v2-group-modal button:text-is('닫기')"}, 'schedule': {'open': '#v2-tab-schedule', 'opened': '#v2-schedule-modal:not([hidden])', 'close': "#v2-schedule-modal button:text-is('닫기')"}, 'history': {'open': '#v2-tab-history', 'opened': '#v2-history-modal:not([hidden])', 'close': "#v2-history-modal button:text-is('닫기')"}, 'api': {'open': '#v2-tab-api', 'opened': '#v2-api-modal:not([hidden])', 'close': "#v2-api-modal button:text-is('닫기')"}, 'testtools': {'open': '#tab-test-panel', 'opened': '#qa-drawer-panel.open', 'close': '#qa-drawer-panel .qa-drawer-close'}}
READY = "!!window.__v2 && !!window.__vccs && !window.__v2.renderPending && !!document.querySelector('#device-card-16')"
BUSY = 'window.__v2.processing.size > 0 || window.__v2.rebooting.size > 0 || !!window.__v2.renderPending'
NOTIFICATION = '#global-toast'
REFERENCE = '({devices: Object.fromEntries(window.__vccs.devices.map(d => [d.id, control(d.id)])), cards: Object.fromEntries(window.__vccs.devices.map(d => [d.id, card(d.id)]))})'
SNAPSHOT = "({devices: window.__vccs.devices.map(d => ({...d})), selected: window.__vccs.selectedUnitIds.slice(), multiple: document.querySelector('#chk-multi-select').checked, gateway: window.__vccs.isGatewayOnline, groups: V.groups.map(g => ({...g})), schedules: V.schedules.map(s => ({...s})), history: V.history.map(h => ({...h})), day: V.day, clock: V.clock, no_response: [...V.noResp], fail: [...V.failIds], cards: window.__vccs.devices.map(d => card(d.id))})"
MATCH_SECONDS = 3.0
HOLD_SECONDS = 1.7

def _qa_values_equal(actual, expected):
    # JSON numbers may be int/float; booleans are not numbers in this contract.
    if type(actual) in (int, float) and type(expected) in (int, float):
        return actual == expected
    if type(actual) is not type(expected):
        return False
    if isinstance(actual, dict):
        return actual.keys() == expected.keys() and all(_qa_values_equal(actual[k], expected[k]) for k in actual)
    if isinstance(actual, list):
        return len(actual) == len(expected) and all(_qa_values_equal(a, b) for a, b in zip(actual, expected))
    return actual == expected


def _read(page, expression, param=None, ref=None):
    # Read-only JavaScript declared in the product feature map.
    return page.evaluate("([param, ref]) => { " + LIBRARY + " return (" + expression + "); }", [param, ref])


def _use_window(page, name):
    # Only one pop-up is open at a time: an open one covers the cards behind it.
    for other, window in WINDOWS.items():
        if other != name and page.locator(window['opened']).count():
            page.locator(window['close']).click()
            page.wait_for_selector(window['opened'], state='detached')
    if name and not page.locator(WINDOWS[name]['opened']).count():
        page.locator(WINDOWS[name]['open']).click()
        page.wait_for_selector(WINDOWS[name]['opened'])


def _settle(page):
    page.wait_for_timeout(50)
    deadline = monotonic() + 4.0
    while _read(page, BUSY):
        if monotonic() >= deadline:
            print('COMMAND_SETTLE_TIMEOUT')
            return
        page.wait_for_timeout(50)


def _ready(page):
    page.wait_for_function('() => ' + READY, timeout=5000)
    page.wait_for_timeout(300)  # the page saves its state in small batches


def _watch_notifications(page):
    page.evaluate("""selector => {
        window.__qaNotifications = [];
        const box = document.querySelector(selector);
        if (!box) return;
        new MutationObserver(records => {
            for (const record of records) {
                const text = [...record.addedNodes].map(node => node.textContent).join('').trim();
                if (text) window.__qaNotifications.push(text);
            }
        }).observe(box, {childList: true, subtree: true});
    }""", NOTIFICATION)


def _notifications(page):
    return page.evaluate('() => window.__qaNotifications || []')


def _set_temperature(page, target, strict):
    def shown():
        match = re.search(r'-?\d+(?:\.\d+)?', page.locator('#det-temp-display').inner_text())
        return float(match.group()) if match else None
    for _ in range(40):
        before = shown()
        if before == target:
            return
        if before is None:
            break
        page.locator('#det-temp-up-btn' if before < target else '#det-temp-down-btn').click()
        if shown() == before:
            break
    if strict:
        raise RuntimeError(f'temperature preparation stopped: target={target}, actual={shown()}')


def _act(page, kind, selector, value=None, window=None, method=None, button=None, state=None, strict=False):
    _use_window(page, window)
    target = page.locator(selector)
    if method == 'toggle_button':
        if target.is_checked() != (kind == 'CHECK'):
            page.locator(button).click(position={'x': 60, 'y': 12})
    elif method == 'toggle_state':
        if bool(_read(page, state)) != (kind == 'CHECK'):
            target.click()
    elif method == 'keys':
        target.click()
        page.keyboard.press('Control+A')
        page.keyboard.press('Delete')
        page.keyboard.type(str(value))
    elif kind == 'SET_TEMPERATURE':
        _set_temperature(page, float(value), strict)
    elif kind == 'FILL':
        target.fill(str(value))
    elif kind == 'SELECT_OPTION':
        target.select_option(str(value))
    elif kind == 'CHECK':
        target.check()
    elif kind == 'UNCHECK':
        target.uncheck()
    else:
        target.click()
    _settle(page)


def _observe(page, reader, reference, since):
    if reader['kind'] == 'NOTIFICATION':
        return _notifications(page)[since:]
    return _read(page, reader['js'], reader['param'], reference)


def _matches(reader, actual, expected):
    if reader['compare'] == 'ANY':
        return bool(actual)
    if reader['compare'] == 'CONTAINS':
        texts = actual if isinstance(actual, list) else [actual or '']
        return any(expected in text for text in texts)
    return _qa_values_equal(actual, expected)


def _check(page, checks, reference, since, hold):
    # Wait for delayed values, then keep watching: a value that must stay
    # unchanged already matches at 0 s. Notifications disappear by themselves.
    mismatches = []
    watched = not hold
    for window in dict.fromkeys(check['reader']['window'] for check in checks):
        group = [check for check in checks if check['reader']['window'] == window]
        if window:
            _use_window(page, window)

        def look():
            for check in group:
                check['actual'] = _observe(page, check['reader'], reference, since)
                check['matched'] = _matches(check['reader'], check['actual'], check['expected'])
            return all(check['matched'] for check in group)

        deadline = monotonic() + MATCH_SECONDS
        while not look() and monotonic() < deadline:
            page.wait_for_timeout(50)
        if not watched and all(check['matched'] for check in group):
            deadline = monotonic() + HOLD_SECONDS
            while look() and monotonic() < deadline:
                page.wait_for_timeout(50)
        watched = True
        for check in group:
            observation = {'version': 'assertion-observations-1.0', 'run_id': RUN_ID, 'tc_id': TC_ID, 'target_device_id': 1,
                           'assertion': check['assertion'], 'actual': check['actual'], 'matched': check['matched']}
            print('QA_ASSERTION_OBSERVED: ' + json.dumps(observation, ensure_ascii=True, allow_nan=False))
            if not check['matched']:
                mismatches.append(f"{check['assertion']['result_id']} expected={check['expected']!r} actual={check['actual']!r}")
    return mismatches


def _verify_preconditions(page, checks, reference):
    errors = []
    deadline = monotonic() + MATCH_SECONDS
    while True:
        errors, values = [], []
        for index, check in enumerate(checks, start=1):
            if check['reader']['window']:
                _use_window(page, check['reader']['window'])
            actual = _observe(page, check['reader'], reference, 0)
            values.append((index, actual))
            if not _matches(check['reader'], actual, check['expected']):
                errors.append(f"check {index} expected={check['expected']!r} actual={actual!r}")
        if not errors or monotonic() >= deadline:
            break
        page.wait_for_timeout(100)
    for index, actual in values:
        print('PRECONDITION_OBSERVED: ' + str(index) + ' ' + repr(actual))
    if errors:
        raise AssertionError('PRECONDITION_NOT_MET: ' + ' | '.join(errors))
    print('PRECONDITIONS_VERIFIED: ' + str(len(checks)))


def _baseline(page, readers):
    # Everything that restoration must bring back, read before any preparation.
    reference = _read(page, REFERENCE)
    values = {}
    for result_id, reader in readers.items():
        if reader['window']:
            _use_window(page, reader['window'])
        values[result_id] = _observe(page, reader, reference, 0)
    _use_window(page, None)
    storage = page.evaluate('() => Object.entries(localStorage)')
    return {'reference': reference, 'values': values, 'storage': storage, 'state': _read(page, SNAPSHOT)}


def _restore_saved_state(page, original, readers):
    # Put the saved state back, open the page again and compare the whole state.
    _settle(page)
    page.add_init_script("(entries => { localStorage.clear(); for (const [key, value] of entries) localStorage.setItem(key, value); })("
                         + json.dumps(original['storage']) + ");")
    page.reload(wait_until='load')
    _ready(page)
    current = _read(page, SNAPSHOT)
    problems = [f'{name} differs from the state before preparation'
                for name in original['state'] if not _qa_values_equal(current.get(name), original['state'][name])]
    for result_id, reader in readers.items():
        if reader['window']:
            _use_window(page, reader['window'])
        actual = _observe(page, reader, original['reference'], 0)
        if not _qa_values_equal(actual, original['values'][result_id]):
            problems.append(f"{result_id} baseline={original['values'][result_id]!r}, actual={actual!r}")
    return problems


RESTORABLE = {'ER-001': {'kind': 'READ', 'js': "number(document.querySelector('#v2-api-out'))", 'param': None, 'window': 'api', 'compare': 'EQUALS'}, 'ER-002': {'kind': 'READ', 'js': '(m => m ? m[1] : \'NONE\')(text(\'#v2-api-out\').match(/"code"\\s*:\\s*"([^"]*)"/))', 'param': None, 'window': 'api', 'compare': 'EQUALS'}, 'ER-003': {'kind': 'READ', 'js': 'panel().setTemp', 'param': None, 'window': None, 'compare': 'EQUALS'}, 'ER-004': {'kind': 'READ', 'js': 'card(param).setTemp', 'param': '1', 'window': None, 'compare': 'EQUALS'}, 'ER-005': {'kind': 'READ', 'js': 'dev(param) ? dev(param).setTemp : null', 'param': '1', 'window': None, 'compare': 'EQUALS'}, 'ER-006': {'kind': 'READ', 'js': 'others(param).every(id => ref && same(ref.cards[id], card(id)))', 'param': '2,3,4,5,6,7,8,9,10,11,12,13,14,15,16', 'window': None, 'compare': 'EQUALS'}, 'ER-007': {'kind': 'READ', 'js': 'others(param).every(id => ref && same(ref.devices[id], control(id)))', 'param': '2,3,4,5,6,7,8,9,10,11,12,13,14,15,16', 'window': None, 'compare': 'EQUALS'}, 'ER-008': {'kind': 'READ', 'js': "number(document.querySelector('#v2-api-out'))", 'param': None, 'window': 'api', 'compare': 'EQUALS'}, 'ER-009': {'kind': 'READ', 'js': '(m => m ? m[1] : \'NONE\')(text(\'#v2-api-out\').match(/"code"\\s*:\\s*"([^"]*)"/))', 'param': None, 'window': 'api', 'compare': 'EQUALS'}, 'ER-010': {'kind': 'READ', 'js': 'others(param).every(id => ref && same(ref.cards[id], card(id)))', 'param': 'none', 'window': None, 'compare': 'EQUALS'}, 'ER-011': {'kind': 'READ', 'js': 'others(param).every(id => ref && same(ref.devices[id], control(id)))', 'param': 'none', 'window': None, 'compare': 'EQUALS'}, 'ER-012': {'kind': 'READ', 'js': "number(document.querySelector('#v2-api-out'))", 'param': None, 'window': 'api', 'compare': 'EQUALS'}}


def test_tc_cand_001():
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    mismatches, restore_problems = [], []
    original, completed = None, False
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context()
        context.tracing.start(screenshots=True, snapshots=True, sources=True)
        page = context.new_page()
        page.set_default_timeout(5000)
        try:
            page.goto(TARGET_URL, wait_until='load')
            _ready(page)
            original = _baseline(page, RESTORABLE)
            _watch_notifications(page)
            # ACT-001 PRECONDITION selection.single: 중앙 관제 화면에서 복수 선택을 끈다.
            _act(page, 'UNCHECK', '#chk-multi-select', method='toggle_button', button='#btn-multi-select-trigger')
            # ACT-002 PRECONDITION device.select:1: 장비 1(IDU-00) 카드를 눌러 제어 패널에 장비 1이 보이도록 고른다.
            _act(page, 'SELECT_DEVICE', '#device-card-1 .card-body-split')
            # ACT-003 PRECONDITION mode.cool: 제어 패널에서 장비 1의 모드를 COOL로 선택한다.
            _act(page, 'SET_MODE', '#det-mode-cool', value='COOL')
            # ACT-004 PRECONDITION temperature.set: 제어 패널에서 장비 1의 설정 온도를 24°C로 맞춘다.
            _act(page, 'SET_TEMPERATURE', '#det-temp-display', value=24, strict=True)
            # ACT-005 PRECONDITION command.apply: 제어 패널의 적용 버튼을 눌러 COOL과 24°C를 장비 1에 적용한다.
            _act(page, 'APPLY_COMMANDS', '.btn-apply-cmd')
            # PRECONDITION: 게이트웨이 통신이 이어져 있고, 대상인 장비 1(IDU-00)에 오류와 잠금이 없다.
            # PRECONDITION: 게이트웨이 통신이 이어져 있고, 대상인 장비 1(IDU-00)에 오류와 잠금이 없다.
            # PRECONDITION: 게이트웨이 통신이 이어져 있고, 대상인 장비 1(IDU-00)에 오류와 잠금이 없다.
            # PRECONDITION: 시험 시작 전 장비 1이 골라져 있고, 장비 1의 내부 모드는 COOL이며, 제어 패널·카드·내부 설정 온도는 모두 24°C이다.
            # PRECONDITION: 시험 시작 전 장비 1이 골라져 있고, 장비 1의 내부 모드는 COOL이며, 제어 패널·카드·내부 설정 온도는 모두 24°C이다.
            # PRECONDITION: 시험 시작 전 장비 1이 골라져 있고, 장비 1의 내부 모드는 COOL이며, 제어 패널·카드·내부 설정 온도는 모두 24°C이다.
            # PRECONDITION: 시험 시작 전 장비 1이 골라져 있고, 장비 1의 내부 모드는 COOL이며, 제어 패널·카드·내부 설정 온도는 모두 24°C이다.
            # PRECONDITION: 시험 시작 전 장비 1이 골라져 있고, 장비 1의 내부 모드는 COOL이며, 제어 패널·카드·내부 설정 온도는 모두 24°C이다.
            _verify_preconditions(page, [{'reader': {'kind': 'READ', 'js': 'window.__vccs.isGatewayOnline', 'param': None, 'window': None, 'compare': 'EQUALS'}, 'expected': True}, {'reader': {'kind': 'READ', 'js': "dev(param) ? (dev(param).errorCode || 'NONE') : null", 'param': '1', 'window': None, 'compare': 'EQUALS'}, 'expected': 'NONE'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).locked : null', 'param': '1', 'window': None, 'compare': 'EQUALS'}, 'expected': False}, {'reader': {'kind': 'READ', 'js': 'window.__vccs.selectedUnitIds.includes(Number(param))', 'param': '1', 'window': None, 'compare': 'EQUALS'}, 'expected': True}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).mode : null', 'param': '1', 'window': None, 'compare': 'EQUALS'}, 'expected': 'COOL'}, {'reader': {'kind': 'READ', 'js': 'panel().setTemp', 'param': None, 'window': None, 'compare': 'EQUALS'}, 'expected': 24}, {'reader': {'kind': 'READ', 'js': 'card(param).setTemp', 'param': '1', 'window': None, 'compare': 'EQUALS'}, 'expected': 24}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).setTemp : null', 'param': '1', 'window': None, 'compare': 'EQUALS'}, 'expected': 24}], original['reference'])
            reference = _read(page, REFERENCE)
            # ACT-006 TEST api.role: [조건 1: 틀린 값] API 화면에서 보낼 권한을 VIEWER(보기 전용)로 고른다.
            _act(page, 'SELECT_OPTION', '#v2-api-role', value='VIEWER', window='api')
            # ACT-007 TEST api.method: [조건 1: 틀린 값] 보낼 방법을 PATCH로 고른다.
            _act(page, 'SELECT_OPTION', '#v2-api-method', value='PATCH', window='api')
            # ACT-008 TEST api.path: [조건 1: 틀린 값] 보낼 경로에 /api/devices/1를 적는다.
            _act(page, 'FILL', '#v2-api-path', value='/api/devices/1', window='api')
            # ACT-009 TEST api.body: [조건 1: 틀린 값] 보낼 본문에 {"setTemp": 99}를 적는다.
            _act(page, 'FILL', '#v2-api-body', value='{"setTemp": 99}', window='api')
            # ACT-010 TEST api.send: [조건 1: 틀린 값] 보내기를 눌러 장비 1에 대한 쓰기 요청을 보낸다.
            since = len(_notifications(page))
            _act(page, 'CLICK', '#v2-api-send', window='api')
            # EXPECTED_RESULT: ER-001
            # EXPECTED_RESULT: ER-002
            # EXPECTED_RESULT: ER-003
            # EXPECTED_RESULT: ER-004
            # EXPECTED_RESULT: ER-005
            # EXPECTED_RESULT: ER-006
            # EXPECTED_RESULT: ER-007
            mismatches += _check(page, [{'assertion': {'result_id': 'ER-001', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:api.status', 'expected_number': None, 'expected_text': None, 'expected_value': 403, 'expected_fields': [], 'after_action_id': 'ACT-010'}, 'reader': {'kind': 'READ', 'js': "number(document.querySelector('#v2-api-out'))", 'param': None, 'window': 'api', 'compare': 'EQUALS'}, 'expected': 403}, {'assertion': {'result_id': 'ER-002', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:api.error_code', 'expected_number': None, 'expected_text': None, 'expected_value': 'FORBIDDEN', 'expected_fields': [], 'after_action_id': 'ACT-010'}, 'reader': {'kind': 'READ', 'js': '(m => m ? m[1] : \'NONE\')(text(\'#v2-api-out\').match(/"code"\\s*:\\s*"([^"]*)"/))', 'param': None, 'window': 'api', 'compare': 'EQUALS'}, 'expected': 'FORBIDDEN'}, {'assertion': {'result_id': 'ER-003', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:panel.setTemp', 'expected_number': None, 'expected_text': None, 'expected_value': 24, 'expected_fields': [], 'after_action_id': 'ACT-010'}, 'reader': {'kind': 'READ', 'js': 'panel().setTemp', 'param': None, 'window': None, 'compare': 'EQUALS'}, 'expected': 24}, {'assertion': {'result_id': 'ER-004', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.setTemp:1', 'expected_number': None, 'expected_text': None, 'expected_value': 24, 'expected_fields': [], 'after_action_id': 'ACT-010'}, 'reader': {'kind': 'READ', 'js': 'card(param).setTemp', 'param': '1', 'window': None, 'compare': 'EQUALS'}, 'expected': 24}, {'assertion': {'result_id': 'ER-005', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:device.setTemp:1', 'expected_number': None, 'expected_text': None, 'expected_value': 24, 'expected_fields': [], 'after_action_id': 'ACT-010'}, 'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).setTemp : null', 'param': '1', 'window': None, 'compare': 'EQUALS'}, 'expected': 24}, {'assertion': {'result_id': 'ER-006', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:cards.unchanged_except:2,3,4,5,6,7,8,9,10,11,12,13,14,15,16', 'expected_number': None, 'expected_text': None, 'expected_value': True, 'expected_fields': [], 'after_action_id': 'ACT-010'}, 'reader': {'kind': 'READ', 'js': 'others(param).every(id => ref && same(ref.cards[id], card(id)))', 'param': '2,3,4,5,6,7,8,9,10,11,12,13,14,15,16', 'window': None, 'compare': 'EQUALS'}, 'expected': True}, {'assertion': {'result_id': 'ER-007', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:devices.unchanged_except:2,3,4,5,6,7,8,9,10,11,12,13,14,15,16', 'expected_number': None, 'expected_text': None, 'expected_value': True, 'expected_fields': [], 'after_action_id': 'ACT-010'}, 'reader': {'kind': 'READ', 'js': 'others(param).every(id => ref && same(ref.devices[id], control(id)))', 'param': '2,3,4,5,6,7,8,9,10,11,12,13,14,15,16', 'window': None, 'compare': 'EQUALS'}, 'expected': True}], reference, since, hold=True)
            # ACT-011 TEST api.role: [조건 2: 없는 장비] API 화면에서 보낼 권한을 VIEWER(보기 전용)로 고른다.
            _act(page, 'SELECT_OPTION', '#v2-api-role', value='VIEWER', window='api')
            # ACT-012 TEST api.method: [조건 2: 없는 장비] 보낼 방법을 PATCH로 고른다.
            _act(page, 'SELECT_OPTION', '#v2-api-method', value='PATCH', window='api')
            # ACT-013 TEST api.path: [조건 2: 없는 장비] 보낼 경로에 /api/devices/99를 적는다.
            _act(page, 'FILL', '#v2-api-path', value='/api/devices/99', window='api')
            # ACT-014 TEST api.body: [조건 2: 없는 장비] 보낼 본문에 {"setTemp": 99}를 적는다.
            _act(page, 'FILL', '#v2-api-body', value='{"setTemp": 99}', window='api')
            # ACT-015 TEST api.send: [조건 2: 없는 장비] 보내기를 눌러 없는 장비 99에 대한 쓰기 요청을 보낸다.
            since = len(_notifications(page))
            _act(page, 'CLICK', '#v2-api-send', window='api')
            # EXPECTED_RESULT: ER-008
            # EXPECTED_RESULT: ER-009
            # EXPECTED_RESULT: ER-010
            # EXPECTED_RESULT: ER-011
            mismatches += _check(page, [{'assertion': {'result_id': 'ER-008', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:api.status', 'expected_number': None, 'expected_text': None, 'expected_value': 403, 'expected_fields': [], 'after_action_id': 'ACT-015'}, 'reader': {'kind': 'READ', 'js': "number(document.querySelector('#v2-api-out'))", 'param': None, 'window': 'api', 'compare': 'EQUALS'}, 'expected': 403}, {'assertion': {'result_id': 'ER-009', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:api.error_code', 'expected_number': None, 'expected_text': None, 'expected_value': 'FORBIDDEN', 'expected_fields': [], 'after_action_id': 'ACT-015'}, 'reader': {'kind': 'READ', 'js': '(m => m ? m[1] : \'NONE\')(text(\'#v2-api-out\').match(/"code"\\s*:\\s*"([^"]*)"/))', 'param': None, 'window': 'api', 'compare': 'EQUALS'}, 'expected': 'FORBIDDEN'}, {'assertion': {'result_id': 'ER-010', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:cards.unchanged_except:none', 'expected_number': None, 'expected_text': None, 'expected_value': True, 'expected_fields': [], 'after_action_id': 'ACT-015'}, 'reader': {'kind': 'READ', 'js': 'others(param).every(id => ref && same(ref.cards[id], card(id)))', 'param': 'none', 'window': None, 'compare': 'EQUALS'}, 'expected': True}, {'assertion': {'result_id': 'ER-011', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:devices.unchanged_except:none', 'expected_number': None, 'expected_text': None, 'expected_value': True, 'expected_fields': [], 'after_action_id': 'ACT-015'}, 'reader': {'kind': 'READ', 'js': 'others(param).every(id => ref && same(ref.devices[id], control(id)))', 'param': 'none', 'window': None, 'compare': 'EQUALS'}, 'expected': True}], reference, since, hold=True)
            # ACT-016 TEST api.role: [조건 3: 조회] API 화면에서 보낼 권한을 VIEWER(보기 전용)로 고른다.
            _act(page, 'SELECT_OPTION', '#v2-api-role', value='VIEWER', window='api')
            # ACT-017 TEST api.method: [조건 3: 조회] 보낼 방법을 GET로 고른다.
            _act(page, 'SELECT_OPTION', '#v2-api-method', value='GET', window='api')
            # ACT-018 TEST api.path: [조건 3: 조회] 보낼 경로에 /api/status를 적는다.
            _act(page, 'FILL', '#v2-api-path', value='/api/status', window='api')
            # ACT-019 TEST api.body: [조건 3: 조회] 보낼 본문을 비운다.
            _act(page, 'FILL', '#v2-api-body', value='', window='api')
            # ACT-020 TEST api.send: [조건 3: 조회] 보내기를 눌러 상태 수 조회 요청을 보낸다.
            since = len(_notifications(page))
            _act(page, 'CLICK', '#v2-api-send', window='api')
            # EXPECTED_RESULT: ER-012
            mismatches += _check(page, [{'assertion': {'result_id': 'ER-012', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:api.status', 'expected_number': None, 'expected_text': None, 'expected_value': 200, 'expected_fields': [], 'after_action_id': 'ACT-020'}, 'reader': {'kind': 'READ', 'js': "number(document.querySelector('#v2-api-out'))", 'param': None, 'window': 'api', 'compare': 'EQUALS'}, 'expected': 200}], reference, since, hold=True)
            page.screenshot(path=str(EVIDENCE_DIR / 'trial-final.png'), full_page=True)
            print('QA_ASSERTIONS_COMPLETE: ' + json.dumps({'version': 'assertion-observations-1.0', 'run_id': RUN_ID, 'tc_id': TC_ID}))
            assert not mismatches, 'PRODUCT_MISMATCH: ' + ' | '.join(mismatches)
            completed = True
        except Exception:
            if not (EVIDENCE_DIR / 'trial-final.png').exists():
                try:
                    page.screenshot(path=str(EVIDENCE_DIR / 'trial-final.png'), full_page=True)
                except Exception:
                    print('EVIDENCE_CAPTURE_FAILED: failure screenshot unavailable')
            raise
        finally:
            try:
                if original is None:
                    print('RESTORE_STATUS: NOT_STARTED')
                else:
                    # ACT-021 RESTORE page.restore: 프로그램이 준비 전에 기록한 화면 저장 상태로 되돌리고 화면을 새로 연다.
                    restore_problems = _restore_saved_state(page, original, RESTORABLE)
                    print('RESTORE_STATUS: ' + ('FAILED' if restore_problems else 'RESTORED'))
                    if not restore_problems:
                        print('RESTORE_CONFIRMATIONS_VERIFIED: ' + 'ER-001,ER-002,ER-003,ER-004,ER-005,ER-006,ER-007,ER-008,ER-009,ER-010,ER-011,ER-012')
            except Exception as error:
                restore_problems.append(f'exception={type(error).__name__}: {error}')
                print('RESTORE_STATUS: FAILED')
            finally:
                try:
                    context.tracing.stop(path=str(EVIDENCE_DIR / 'trial-trace.zip'))
                finally:
                    browser.close()
            if restore_problems:
                print('RESTORE_MISMATCH: ' + ' | '.join(restore_problems))
                if completed:
                    raise AssertionError('RESTORE_MISMATCH: ' + ' | '.join(restore_problems))
