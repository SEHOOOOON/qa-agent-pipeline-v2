from __future__ import annotations

import json
import os
import re
from pathlib import Path
from time import monotonic

from playwright.sync_api import sync_playwright

# RUN_ID: RUN-20261223-111500-AE0005
# SOURCE_TC: TC-CAND-004
RUN_ID = 'RUN-20261223-111500-AE0005'
TC_ID = 'TC-CAND-004'
TARGET_URL = os.environ['QA_TARGET_URL']
EVIDENCE_DIR = Path(os.environ['QA_EVIDENCE_DIR'])

LIBRARY = "const V = window.__v2; const dev = id => window.__vccs.devices.find(d => d.id === Number(id)); const seen = e => !!e && getComputedStyle(e).visibility !== 'hidden' && e.getClientRects().length > 0; const text = s => { const e = document.querySelector(s); return seen(e) ? e.innerText.trim() : ''; }; const cell = (r, i) => r.cells[i] ? r.cells[i].innerText.trim() : null; const number = e => { const m = seen(e) ? e.innerText.match(/-?\\d+(?:\\.\\d+)?/) : null; return m ? Number(m[0]) : null; }; const same = (a, b) => JSON.stringify(a) === JSON.stringify(b); const control = id => { const d = dev(id); return {status: d.status, mode: d.mode, fanSpeed: d.fanSpeed, setTemp: d.setTemp, locked: !!d.locked}; }; const others = p => window.__vccs.devices.map(d => d.id).filter(id => !p.split(',').includes(String(id))); const pick = (o, has) => { const k = Object.keys(o).filter(x => has(o[x])); return k.length === 1 ? k[0] : null; }; const card = id => { const c = document.getElementById('device-card-' + id), k = x => c.classList.contains(x), t = s => c.querySelector(s).innerText.trim(), n = t('.card-set-temp').match(/-?\\d+(?:\\.\\d+)?/), lock = c.querySelector('.card-lock-indicator'); return {status: pick({OPERATION: 'state-run', STOP: 'state-stop', ERROR: 'state-error', OFFLINE: 'state-offline'}, k), mode: pick({COOL: '냉방', HEAT: '난방', FAN: '송풍', DRY: '제습', AUTO: '자동'}, x => t('.card-mode-text').endsWith(x)), fanSpeed: pick({LOW: '약풍', MED: '중풍', HIGH: '강풍', AUTO: '자동'}, x => t('.fan-speed-indicator').endsWith(x)), setTemp: n ? Number(n[0]) : null, locked: k('locked') === seen(lock) ? k('locked') : null}; }; const panel = () => { const on = s => document.querySelector(s).classList.contains('active'), n = document.querySelector('#det-temp-display').innerText.match(/-?\\d+(?:\\.\\d+)?/), lock = pick({yes: '#det-lock-on-btn', no: '#det-lock-off-btn'}, on); return {status: pick({OPERATION: '#det-power-on-btn', STOP: '#det-power-off-btn'}, on), mode: pick({COOL: '#det-mode-cool', HEAT: '#det-mode-heat', FAN: '#det-mode-fan', DRY: '#det-mode-dry', AUTO: '#det-mode-auto'}, on), fanSpeed: pick({LOW: '#det-fan-low', MED: '#det-fan-med', HIGH: '#det-fan-high', AUTO: '#det-fan-auto'}, on), setTemp: n ? Number(n[0]) : null, locked: lock === null ? null : lock === 'yes'}; };"
WINDOWS = {'status': {'open': '#v2-tab-status', 'opened': '#v2-status-modal:not([hidden])', 'close': "#v2-status-modal button:text-is('닫기')"}, 'group': {'open': '#v2-tab-group', 'opened': '#v2-group-modal:not([hidden])', 'close': "#v2-group-modal button:text-is('닫기')"}, 'schedule': {'open': '#v2-tab-schedule', 'opened': '#v2-schedule-modal:not([hidden])', 'close': "#v2-schedule-modal button:text-is('닫기')"}, 'history': {'open': '#v2-tab-history', 'opened': '#v2-history-modal:not([hidden])', 'close': "#v2-history-modal button:text-is('닫기')"}, 'api': {'open': '#v2-tab-api', 'opened': '#v2-api-modal:not([hidden])', 'close': "#v2-api-modal button:text-is('닫기')"}, 'testtools': {'open': '#tab-test-panel', 'opened': '#qa-drawer-panel.open', 'close': '#qa-drawer-panel .qa-drawer-close'}}
READY = "!!window.__v2 && !!window.__vccs && !window.__v2.renderPending && !!document.querySelector('#device-card-16')"
BUSY = 'window.__v2.processing.size > 0 || window.__v2.rebooting.size > 0 || !!window.__v2.renderPending'
NOTIFICATION = '#global-toast'
COMMAND = {'pending': 'V.processing.size > 0', 'shown': "window.__vccs.devices.map(d => d.id).filter(id => [...document.querySelectorAll('#device-card-' + id + ' .v2-badge')].some(e => seen(e) && e.innerText.trim() === '처리 중'))"}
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
                if (text) window.__qaNotifications.push({text, classes: [...box.classList]});
            }
        }).observe(box, {childList: true, subtree: true});
    }""", NOTIFICATION)


def _notifications(page, only_class=None):
    # The style is read together with the text, before the next message replaces it.
    return [item['text'] if only_class is None or only_class in item['classes'] else None
            for item in page.evaluate('() => window.__qaNotifications || []')]


def _watch_commands(page):
    # Time the linked operation inside the page: from the click to the last
    # moment a command was still being processed. Short-lived marks are kept.
    page.evaluate("() => { " + LIBRARY + """
        window.__qaCommand = {armed: false, started: null, elapsed: 0, shown: []};
        const command = window.__qaCommand;
        document.addEventListener('click', () => {
            if (!command.armed) return;
            Object.assign(command, {armed: false, started: performance.now(), elapsed: 0, shown: []});
        }, true);
        setInterval(() => {
            if (command.started === null || !(""" + COMMAND['pending'] + """)) return;
            command.elapsed = performance.now() - command.started;
            command.shown = [...new Set([...command.shown, ...(""" + COMMAND['shown'] + """)])];
        }, 20);
    }""")


def _arm_command(page):
    page.evaluate('() => { window.__qaCommand.armed = true; }')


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


def _act(page, kind, selector, value=None, window=None, method=None, button=None, state=None, strict=False, timed=False,
         wait=True, during=None):
    _use_window(page, window)
    if during and not _read(page, during):
        # The state under test is gone: this run says nothing about the product.
        raise RuntimeError('STATE_ALREADY_FINISHED: the state under test ended before this operation')
    if timed:
        _arm_command(page)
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
    if wait:
        _settle(page)


def _observe(page, reader, reference, since):
    if reader['kind'] == 'NOTIFICATION':
        return [text for text in _notifications(page, reader['only_class'])[since:] if text is not None]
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


RESTORABLE = {'ER-059': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '1', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-060': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '2', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-061': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '3', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-062': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '4', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-063': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '5', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-064': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '6', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-065': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '7', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-066': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '8', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-067': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '9', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-068': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '10', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-069': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '11', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-070': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '12', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-071': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '13', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-072': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '14', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-073': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '15', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-074': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '16', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-075': {'kind': 'READ', 'js': "text('#v2-filter-note')", 'param': None, 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-076': {'kind': 'READ', 'js': "(e => { if (!seen(e)) return null; const m = e.innerText.match(/\\((\\d+)대\\)/); return m ? Number(m[1]) : null; })(document.querySelector('#v2-filter-note'))", 'param': None, 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-077': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '1', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-078': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '2', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-079': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '3', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-080': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '4', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-081': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '5', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-082': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '6', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-083': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '7', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-084': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '8', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-085': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '9', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-086': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '10', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-087': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '11', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-088': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '12', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-089': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '13', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-090': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '14', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-091': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '15', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-092': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '16', 'window': None, 'compare': 'EQUALS', 'only_class': None}}


def test_tc_cand_004():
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
            _watch_commands(page)
            # ACT-001 PRECONDITION filter.state: 장비 카드의 상태 거르기를 '모두'(거르지 않음)로 둔다.
            _act(page, 'SELECT_OPTION', '#v2-state-filter', value='')
            # ACT-002 PRECONDITION gateway.offline: 시험 도구로 게이트웨이 통신을 끊는다.
            _act(page, 'CLICK', '#qa-drawer-panel button[onclick="setGatewayState(false)"]', window='testtools')
            # PRECONDITION: 1번부터 16번까지 모든 장비에 오류 코드가 없다.
            # PRECONDITION: 1번부터 16번까지 모든 장비에 오류 코드가 없다.
            # PRECONDITION: 1번부터 16번까지 모든 장비에 오류 코드가 없다.
            # PRECONDITION: 1번부터 16번까지 모든 장비에 오류 코드가 없다.
            # PRECONDITION: 1번부터 16번까지 모든 장비에 오류 코드가 없다.
            # PRECONDITION: 1번부터 16번까지 모든 장비에 오류 코드가 없다.
            # PRECONDITION: 1번부터 16번까지 모든 장비에 오류 코드가 없다.
            # PRECONDITION: 1번부터 16번까지 모든 장비에 오류 코드가 없다.
            # PRECONDITION: 1번부터 16번까지 모든 장비에 오류 코드가 없다.
            # PRECONDITION: 1번부터 16번까지 모든 장비에 오류 코드가 없다.
            # PRECONDITION: 1번부터 16번까지 모든 장비에 오류 코드가 없다.
            # PRECONDITION: 1번부터 16번까지 모든 장비에 오류 코드가 없다.
            # PRECONDITION: 1번부터 16번까지 모든 장비에 오류 코드가 없다.
            # PRECONDITION: 1번부터 16번까지 모든 장비에 오류 코드가 없다.
            # PRECONDITION: 1번부터 16번까지 모든 장비에 오류 코드가 없다.
            # PRECONDITION: 1번부터 16번까지 모든 장비에 오류 코드가 없다.
            # PRECONDITION: 시험 시작 전 게이트웨이 통신은 끊겨 있고, 모든 장비의 내부 전원 상태는 통신 불가(OFFLINE)이다.
            # PRECONDITION: 시험 시작 전 게이트웨이 통신은 끊겨 있고, 모든 장비의 내부 전원 상태는 통신 불가(OFFLINE)이다.
            # PRECONDITION: 시험 시작 전 게이트웨이 통신은 끊겨 있고, 모든 장비의 내부 전원 상태는 통신 불가(OFFLINE)이다.
            # PRECONDITION: 시험 시작 전 게이트웨이 통신은 끊겨 있고, 모든 장비의 내부 전원 상태는 통신 불가(OFFLINE)이다.
            # PRECONDITION: 시험 시작 전 게이트웨이 통신은 끊겨 있고, 모든 장비의 내부 전원 상태는 통신 불가(OFFLINE)이다.
            # PRECONDITION: 시험 시작 전 게이트웨이 통신은 끊겨 있고, 모든 장비의 내부 전원 상태는 통신 불가(OFFLINE)이다.
            # PRECONDITION: 시험 시작 전 게이트웨이 통신은 끊겨 있고, 모든 장비의 내부 전원 상태는 통신 불가(OFFLINE)이다.
            # PRECONDITION: 시험 시작 전 게이트웨이 통신은 끊겨 있고, 모든 장비의 내부 전원 상태는 통신 불가(OFFLINE)이다.
            # PRECONDITION: 시험 시작 전 게이트웨이 통신은 끊겨 있고, 모든 장비의 내부 전원 상태는 통신 불가(OFFLINE)이다.
            # PRECONDITION: 시험 시작 전 게이트웨이 통신은 끊겨 있고, 모든 장비의 내부 전원 상태는 통신 불가(OFFLINE)이다.
            # PRECONDITION: 시험 시작 전 게이트웨이 통신은 끊겨 있고, 모든 장비의 내부 전원 상태는 통신 불가(OFFLINE)이다.
            # PRECONDITION: 시험 시작 전 게이트웨이 통신은 끊겨 있고, 모든 장비의 내부 전원 상태는 통신 불가(OFFLINE)이다.
            # PRECONDITION: 시험 시작 전 게이트웨이 통신은 끊겨 있고, 모든 장비의 내부 전원 상태는 통신 불가(OFFLINE)이다.
            # PRECONDITION: 시험 시작 전 게이트웨이 통신은 끊겨 있고, 모든 장비의 내부 전원 상태는 통신 불가(OFFLINE)이다.
            # PRECONDITION: 시험 시작 전 게이트웨이 통신은 끊겨 있고, 모든 장비의 내부 전원 상태는 통신 불가(OFFLINE)이다.
            # PRECONDITION: 시험 시작 전 게이트웨이 통신은 끊겨 있고, 모든 장비의 내부 전원 상태는 통신 불가(OFFLINE)이다.
            # PRECONDITION: 시험 시작 전 게이트웨이 통신은 끊겨 있고, 모든 장비의 내부 전원 상태는 통신 불가(OFFLINE)이다.
            _verify_preconditions(page, [{'reader': {'kind': 'READ', 'js': "dev(param) ? (dev(param).errorCode || 'NONE') : null", 'param': '1', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'NONE'}, {'reader': {'kind': 'READ', 'js': "dev(param) ? (dev(param).errorCode || 'NONE') : null", 'param': '2', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'NONE'}, {'reader': {'kind': 'READ', 'js': "dev(param) ? (dev(param).errorCode || 'NONE') : null", 'param': '3', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'NONE'}, {'reader': {'kind': 'READ', 'js': "dev(param) ? (dev(param).errorCode || 'NONE') : null", 'param': '4', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'NONE'}, {'reader': {'kind': 'READ', 'js': "dev(param) ? (dev(param).errorCode || 'NONE') : null", 'param': '5', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'NONE'}, {'reader': {'kind': 'READ', 'js': "dev(param) ? (dev(param).errorCode || 'NONE') : null", 'param': '6', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'NONE'}, {'reader': {'kind': 'READ', 'js': "dev(param) ? (dev(param).errorCode || 'NONE') : null", 'param': '7', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'NONE'}, {'reader': {'kind': 'READ', 'js': "dev(param) ? (dev(param).errorCode || 'NONE') : null", 'param': '8', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'NONE'}, {'reader': {'kind': 'READ', 'js': "dev(param) ? (dev(param).errorCode || 'NONE') : null", 'param': '9', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'NONE'}, {'reader': {'kind': 'READ', 'js': "dev(param) ? (dev(param).errorCode || 'NONE') : null", 'param': '10', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'NONE'}, {'reader': {'kind': 'READ', 'js': "dev(param) ? (dev(param).errorCode || 'NONE') : null", 'param': '11', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'NONE'}, {'reader': {'kind': 'READ', 'js': "dev(param) ? (dev(param).errorCode || 'NONE') : null", 'param': '12', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'NONE'}, {'reader': {'kind': 'READ', 'js': "dev(param) ? (dev(param).errorCode || 'NONE') : null", 'param': '13', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'NONE'}, {'reader': {'kind': 'READ', 'js': "dev(param) ? (dev(param).errorCode || 'NONE') : null", 'param': '14', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'NONE'}, {'reader': {'kind': 'READ', 'js': "dev(param) ? (dev(param).errorCode || 'NONE') : null", 'param': '15', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'NONE'}, {'reader': {'kind': 'READ', 'js': "dev(param) ? (dev(param).errorCode || 'NONE') : null", 'param': '16', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'NONE'}, {'reader': {'kind': 'READ', 'js': 'window.__vccs.isGatewayOnline', 'param': None, 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '1', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '2', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '3', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '4', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '5', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '6', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '7', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '8', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '9', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '10', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '11', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '12', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '13', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '14', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '15', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '16', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}], original['reference'])
            reference = _read(page, REFERENCE)
            # ACT-003 TEST filter.state: 장비 카드의 상태 거르기에서 '통신 불가'를 고른다.
            since = len(_notifications(page))
            _act(page, 'SELECT_OPTION', '#v2-state-filter', value='off', timed=True)
            # EXPECTED_RESULT: ER-059
            # EXPECTED_RESULT: ER-060
            # EXPECTED_RESULT: ER-061
            # EXPECTED_RESULT: ER-062
            # EXPECTED_RESULT: ER-063
            # EXPECTED_RESULT: ER-064
            # EXPECTED_RESULT: ER-065
            # EXPECTED_RESULT: ER-066
            # EXPECTED_RESULT: ER-067
            # EXPECTED_RESULT: ER-068
            # EXPECTED_RESULT: ER-069
            # EXPECTED_RESULT: ER-070
            # EXPECTED_RESULT: ER-071
            # EXPECTED_RESULT: ER-072
            # EXPECTED_RESULT: ER-073
            # EXPECTED_RESULT: ER-074
            # EXPECTED_RESULT: ER-075
            # EXPECTED_RESULT: ER-076
            # EXPECTED_RESULT: ER-077
            # EXPECTED_RESULT: ER-078
            # EXPECTED_RESULT: ER-079
            # EXPECTED_RESULT: ER-080
            # EXPECTED_RESULT: ER-081
            # EXPECTED_RESULT: ER-082
            # EXPECTED_RESULT: ER-083
            # EXPECTED_RESULT: ER-084
            # EXPECTED_RESULT: ER-085
            # EXPECTED_RESULT: ER-086
            # EXPECTED_RESULT: ER-087
            # EXPECTED_RESULT: ER-088
            # EXPECTED_RESULT: ER-089
            # EXPECTED_RESULT: ER-090
            # EXPECTED_RESULT: ER-091
            # EXPECTED_RESULT: ER-092
            mismatches += _check(page, [{'assertion': {'result_id': 'ER-059', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:1', 'expected_number': None, 'expected_text': None, 'expected_value': True, 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '1', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'assertion': {'result_id': 'ER-060', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:2', 'expected_number': None, 'expected_text': None, 'expected_value': True, 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '2', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'assertion': {'result_id': 'ER-061', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:3', 'expected_number': None, 'expected_text': None, 'expected_value': True, 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '3', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'assertion': {'result_id': 'ER-062', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:4', 'expected_number': None, 'expected_text': None, 'expected_value': True, 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '4', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'assertion': {'result_id': 'ER-063', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:5', 'expected_number': None, 'expected_text': None, 'expected_value': True, 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '5', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'assertion': {'result_id': 'ER-064', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:6', 'expected_number': None, 'expected_text': None, 'expected_value': True, 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '6', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'assertion': {'result_id': 'ER-065', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:7', 'expected_number': None, 'expected_text': None, 'expected_value': True, 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '7', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'assertion': {'result_id': 'ER-066', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:8', 'expected_number': None, 'expected_text': None, 'expected_value': True, 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '8', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'assertion': {'result_id': 'ER-067', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:9', 'expected_number': None, 'expected_text': None, 'expected_value': True, 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '9', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'assertion': {'result_id': 'ER-068', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:10', 'expected_number': None, 'expected_text': None, 'expected_value': True, 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '10', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'assertion': {'result_id': 'ER-069', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:11', 'expected_number': None, 'expected_text': None, 'expected_value': True, 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '11', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'assertion': {'result_id': 'ER-070', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:12', 'expected_number': None, 'expected_text': None, 'expected_value': True, 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '12', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'assertion': {'result_id': 'ER-071', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:13', 'expected_number': None, 'expected_text': None, 'expected_value': True, 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '13', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'assertion': {'result_id': 'ER-072', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:14', 'expected_number': None, 'expected_text': None, 'expected_value': True, 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '14', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'assertion': {'result_id': 'ER-073', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:15', 'expected_number': None, 'expected_text': None, 'expected_value': True, 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '15', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'assertion': {'result_id': 'ER-074', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:16', 'expected_number': None, 'expected_text': None, 'expected_value': True, 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '16', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'assertion': {'result_id': 'ER-075', 'observation_layer': 'UI', 'strategy': 'UI_TEXT_CONTAINS', 'selector': 'map:filter.note.text', 'expected_number': None, 'expected_text': "'통신 불가' 장비만 보는 중", 'expected_value': None, 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': "text('#v2-filter-note')", 'param': None, 'window': None, 'compare': 'CONTAINS', 'only_class': None}, 'expected': "'통신 불가' 장비만 보는 중"}, {'assertion': {'result_id': 'ER-076', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:filter.shown.count', 'expected_number': None, 'expected_text': None, 'expected_value': 16, 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': "(e => { if (!seen(e)) return null; const m = e.innerText.match(/\\((\\d+)대\\)/); return m ? Number(m[1]) : null; })(document.querySelector('#v2-filter-note'))", 'param': None, 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 16}, {'assertion': {'result_id': 'ER-077', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:device.status:1', 'expected_number': None, 'expected_text': None, 'expected_value': 'OFFLINE', 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '1', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'assertion': {'result_id': 'ER-078', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:device.status:2', 'expected_number': None, 'expected_text': None, 'expected_value': 'OFFLINE', 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '2', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'assertion': {'result_id': 'ER-079', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:device.status:3', 'expected_number': None, 'expected_text': None, 'expected_value': 'OFFLINE', 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '3', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'assertion': {'result_id': 'ER-080', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:device.status:4', 'expected_number': None, 'expected_text': None, 'expected_value': 'OFFLINE', 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '4', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'assertion': {'result_id': 'ER-081', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:device.status:5', 'expected_number': None, 'expected_text': None, 'expected_value': 'OFFLINE', 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '5', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'assertion': {'result_id': 'ER-082', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:device.status:6', 'expected_number': None, 'expected_text': None, 'expected_value': 'OFFLINE', 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '6', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'assertion': {'result_id': 'ER-083', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:device.status:7', 'expected_number': None, 'expected_text': None, 'expected_value': 'OFFLINE', 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '7', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'assertion': {'result_id': 'ER-084', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:device.status:8', 'expected_number': None, 'expected_text': None, 'expected_value': 'OFFLINE', 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '8', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'assertion': {'result_id': 'ER-085', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:device.status:9', 'expected_number': None, 'expected_text': None, 'expected_value': 'OFFLINE', 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '9', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'assertion': {'result_id': 'ER-086', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:device.status:10', 'expected_number': None, 'expected_text': None, 'expected_value': 'OFFLINE', 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '10', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'assertion': {'result_id': 'ER-087', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:device.status:11', 'expected_number': None, 'expected_text': None, 'expected_value': 'OFFLINE', 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '11', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'assertion': {'result_id': 'ER-088', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:device.status:12', 'expected_number': None, 'expected_text': None, 'expected_value': 'OFFLINE', 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '12', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'assertion': {'result_id': 'ER-089', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:device.status:13', 'expected_number': None, 'expected_text': None, 'expected_value': 'OFFLINE', 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '13', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'assertion': {'result_id': 'ER-090', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:device.status:14', 'expected_number': None, 'expected_text': None, 'expected_value': 'OFFLINE', 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '14', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'assertion': {'result_id': 'ER-091', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:device.status:15', 'expected_number': None, 'expected_text': None, 'expected_value': 'OFFLINE', 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '15', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}, {'assertion': {'result_id': 'ER-092', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:device.status:16', 'expected_number': None, 'expected_text': None, 'expected_value': 'OFFLINE', 'expected_fields': [], 'after_action_id': 'ACT-003'}, 'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '16', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OFFLINE'}], reference, since, hold=True)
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
                    # ACT-004 RESTORE page.restore: 준비 전에 기록한 화면 저장 상태로 되돌리고 화면을 새로 연다.
                    restore_problems = _restore_saved_state(page, original, RESTORABLE)
                    print('RESTORE_STATUS: ' + ('FAILED' if restore_problems else 'RESTORED'))
                    if not restore_problems:
                        print('RESTORE_CONFIRMATIONS_VERIFIED: ' + 'ER-059,ER-060,ER-061,ER-062,ER-063,ER-064,ER-065,ER-066,ER-067,ER-068,ER-069,ER-070,ER-071,ER-072,ER-073,ER-074,ER-075,ER-076,ER-077,ER-078,ER-079,ER-080,ER-081,ER-082,ER-083,ER-084,ER-085,ER-086,ER-087,ER-088,ER-089,ER-090,ER-091,ER-092')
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
