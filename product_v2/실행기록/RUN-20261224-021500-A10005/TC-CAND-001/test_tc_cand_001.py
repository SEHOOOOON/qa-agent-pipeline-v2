from __future__ import annotations

import json
import os
import re
from pathlib import Path
from time import monotonic

from playwright.sync_api import sync_playwright

# RUN_ID: RUN-20261224-021500-A10005
# SOURCE_TC: TC-CAND-001
RUN_ID = 'RUN-20261224-021500-A10005'
TC_ID = 'TC-CAND-001'
TARGET_URL = os.environ['QA_TARGET_URL']
EVIDENCE_DIR = Path(os.environ['QA_EVIDENCE_DIR'])

LIBRARY = "const V = window.__v2; const dev = id => window.__vccs.devices.find(d => d.id === Number(id)); const seen = e => !!e && getComputedStyle(e).visibility !== 'hidden' && e.getClientRects().length > 0; const text = s => { const e = document.querySelector(s); return seen(e) ? e.innerText.trim() : ''; }; const cell = (r, i) => r.cells[i] ? r.cells[i].innerText.trim() : null; const number = e => { const m = seen(e) ? e.innerText.match(/-?\\d+(?:\\.\\d+)?/) : null; return m ? Number(m[0]) : null; }; const same = (a, b) => JSON.stringify(a) === JSON.stringify(b); const control = id => { const d = dev(id); return {status: d.status, mode: d.mode, fanSpeed: d.fanSpeed, setTemp: d.setTemp, locked: !!d.locked}; }; const others = p => window.__vccs.devices.map(d => d.id).filter(id => !p.split(',').includes(String(id))); const pick = (o, has) => { const k = Object.keys(o).filter(x => has(o[x])); return k.length === 1 ? k[0] : null; }; const card = id => { const c = document.getElementById('device-card-' + id), k = x => c.classList.contains(x), t = s => c.querySelector(s).innerText.trim(), n = t('.card-set-temp').match(/-?\\d+(?:\\.\\d+)?/), lock = c.querySelector('.card-lock-indicator'); return {status: pick({OPERATION: 'state-run', STOP: 'state-stop', ERROR: 'state-error', OFFLINE: 'state-offline'}, k), mode: pick({COOL: '냉방', HEAT: '난방', FAN: '송풍', DRY: '제습', AUTO: '자동'}, x => t('.card-mode-text').endsWith(x)), fanSpeed: pick({LOW: '약풍', MED: '중풍', HIGH: '강풍', AUTO: '자동'}, x => t('.fan-speed-indicator').endsWith(x)), setTemp: n ? Number(n[0]) : null, locked: k('locked') === seen(lock) ? k('locked') : null}; }; const panel = () => { const on = s => document.querySelector(s).classList.contains('active'), n = document.querySelector('#det-temp-display').innerText.match(/-?\\d+(?:\\.\\d+)?/), lock = pick({yes: '#det-lock-on-btn', no: '#det-lock-off-btn'}, on); return {status: pick({OPERATION: '#det-power-on-btn', STOP: '#det-power-off-btn'}, on), mode: pick({COOL: '#det-mode-cool', HEAT: '#det-mode-heat', FAN: '#det-mode-fan', DRY: '#det-mode-dry', AUTO: '#det-mode-auto'}, on), fanSpeed: pick({LOW: '#det-fan-low', MED: '#det-fan-med', HIGH: '#det-fan-high', AUTO: '#det-fan-auto'}, on), setTemp: n ? Number(n[0]) : null, locked: lock === null ? null : lock === 'yes'}; };"
WINDOWS = {'status': {'open': '#v2-tab-status', 'opened': '#v2-status-modal:not([hidden])', 'close': "#v2-status-modal button:text-is('닫기')"}, 'group': {'open': '#v2-tab-group', 'opened': '#v2-group-modal:not([hidden])', 'close': "#v2-group-modal button:text-is('닫기')"}, 'schedule': {'open': '#v2-tab-schedule', 'opened': '#v2-schedule-modal:not([hidden])', 'close': "#v2-schedule-modal button:text-is('닫기')"}, 'history': {'open': '#v2-tab-history', 'opened': '#v2-history-modal:not([hidden])', 'close': "#v2-history-modal button:text-is('닫기')"}, 'api': {'open': '#v2-tab-api', 'opened': '#v2-api-modal:not([hidden])', 'close': "#v2-api-modal button:text-is('닫기')"}, 'testtools': {'open': '#tab-test-panel', 'opened': '#qa-drawer-panel.open', 'close': '#qa-drawer-panel .qa-drawer-close'}}
READY = "!!window.__v2 && !!window.__vccs && !window.__v2.renderPending && !!document.querySelector('#device-card-16')"
BUSY = 'window.__v2.processing.size > 0 || window.__v2.rebooting.size > 0 || !!window.__v2.renderPending'
NOTIFICATION = '#global-toast'
COMMAND = {'pending': 'V.processing.size > 0', 'shown': "window.__vccs.devices.map(d => d.id).filter(id => [...document.querySelectorAll('#device-card-' + id + ' .v2-badge')].some(e => seen(e) && e.innerText.trim() === '처리 중'))"}
REFERENCE = '({devices: Object.fromEntries(window.__vccs.devices.map(d => [d.id, control(d.id)])), cards: Object.fromEntries(window.__vccs.devices.map(d => [d.id, card(d.id)]))})'
SNAPSHOT = "({devices: window.__vccs.devices.map(d => ({...d})), selected: window.__vccs.selectedUnitIds.slice(), multiple: document.querySelector('#chk-multi-select').checked, role: currentUserRole, unit: currentTempUnit, gateway: window.__vccs.isGatewayOnline, groups: V.groups.map(g => ({...g})), schedules: V.schedules.map(s => ({...s})), history: V.history.map(h => ({...h})), day: V.day, clock: V.clock, no_response: [...V.noResp], fail: [...V.failIds], cards: window.__vccs.devices.map(d => card(d.id))})"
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
    # One question for all of them: a short state must not end while we ask.
    opened = page.evaluate('windows => Object.keys(windows).filter(name => document.querySelector(windows[name].opened))', WINDOWS)
    for other in opened:
        if other != name:
            page.locator(WINDOWS[other]['close']).click()
            page.wait_for_selector(WINDOWS[other]['opened'], state='detached')
    if name and name not in opened:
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


def _open_again(page, held=False):
    # Messages seen before the page was opened again stay in the record.
    seen = page.evaluate('() => window.__qaNotifications || []')
    page.reload(wait_until='commit')
    if held:
        page.clock.resume()
    page.wait_for_load_state('load')
    _ready(page)
    _watch_notifications(page)
    _watch_commands(page)
    page.evaluate('seen => { window.__qaNotifications.unshift(...seen); }', seen)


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


def _watch_state(page, expression):
    # Record the state at the moment the page receives the operation, not before it.
    page.evaluate("""() => {
        const read = () => { window.__qaStateDuring = !!(%s); };
        read();
        for (const type of ['click', 'input', 'change']) window.addEventListener(type, read, true);
    }""" % expression)


def _act(page, kind, selector, value=None, window=None, method=None, button=None, state=None, strict=False, timed=False,
         wait=True, during=None):
    _use_window(page, window)
    if not wait:
        # Hold the page's own timers until the next operation, so that a slow computer
        # cannot let the short state (0.3 s or more) end between the two operations.
        page.clock.pause_at(page.evaluate('() => Date.now()') + 1000)
    if during:
        _watch_state(page, during)
    if timed:
        _arm_command(page)
    target = page.locator(selector) if method not in ('saved_state', 'reload') else None
    if method == 'saved_state':
        # A starting state that the page keeps but offers no control for.
        # Let the page finish saving, change that one saved item and open the page again.
        _settle(page)
        page.wait_for_timeout(300)
        page.evaluate('([key, value]) => localStorage.setItem(key, value)', [state, str(value)])
        _open_again(page)
    elif method == 'reload':
        if during:
            in_state = page.evaluate('() => window.__qaStateDuring')
        else:
            page.wait_for_timeout(300)  # the page saves its state in small batches
        _open_again(page, held=bool(during))
    elif method == 'toggle_button':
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
    if during:
        if method != 'reload':
            in_state = page.evaluate('() => window.__qaStateDuring')
            page.clock.resume()
        if not in_state:
            # The state under test was gone: this run says nothing about the product.
            raise RuntimeError('STATE_ALREADY_FINISHED: the state under test ended before this operation')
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


RESTORABLE = {'ER-001': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '1', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-002': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '2', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-003': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '3', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-004': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '4', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-005': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '5', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-006': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '6', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-007': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '7', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-008': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '8', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-009': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '9', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-010': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '10', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-011': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '11', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-012': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '12', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-013': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '13', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-014': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '14', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-015': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '15', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-016': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '16', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-017': {'kind': 'READ', 'js': "text('#v2-filter-note')", 'param': None, 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-018': {'kind': 'READ', 'js': "(e => { if (!seen(e)) return null; const m = e.innerText.match(/\\((\\d+)대\\)/); return m ? Number(m[1]) : null; })(document.querySelector('#v2-filter-note'))", 'param': None, 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-019': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '1', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-020': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '2', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'ER-021': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '3', 'window': None, 'compare': 'EQUALS', 'only_class': None}}


def test_tc_cand_001():
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    mismatches, restore_problems = [], []
    original, completed, captured = None, False, False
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
            # ACT-001 PRECONDITION filter.state: 게이트웨이 통신이 이어져 있고 화면 권한이 관리자인 상태에서 시험한다. 장비 카드는 거르지 않은 상태로 둔다.
            _act(page, 'SELECT_OPTION', '#v2-state-filter', value='')
            # ACT-002 PRECONDITION selection.multiple: 복수 선택을 켜고 장비 1부터 16까지 모두 고른 뒤, 제어 패널에서 정지를 누르고 적용한다.
            _act(page, 'CHECK', '#chk-multi-select', method='toggle_button', button='#btn-multi-select-trigger')
            # ACT-003 PRECONDITION selection.include:1: 복수 선택을 켜고 장비 1부터 16까지 모두 고른 뒤, 제어 패널에서 정지를 누르고 적용한다.
            _act(page, 'CHECK', '#device-card-1 .card-body-split', method='toggle_state', state='window.__vccs.selectedUnitIds.includes(1)')
            # ACT-004 PRECONDITION selection.include:2: 복수 선택을 켜고 장비 1부터 16까지 모두 고른 뒤, 제어 패널에서 정지를 누르고 적용한다.
            _act(page, 'CHECK', '#device-card-2 .card-body-split', method='toggle_state', state='window.__vccs.selectedUnitIds.includes(2)')
            # ACT-005 PRECONDITION selection.include:3: 복수 선택을 켜고 장비 1부터 16까지 모두 고른 뒤, 제어 패널에서 정지를 누르고 적용한다.
            _act(page, 'CHECK', '#device-card-3 .card-body-split', method='toggle_state', state='window.__vccs.selectedUnitIds.includes(3)')
            # ACT-006 PRECONDITION selection.include:4: 복수 선택을 켜고 장비 1부터 16까지 모두 고른 뒤, 제어 패널에서 정지를 누르고 적용한다.
            _act(page, 'CHECK', '#device-card-4 .card-body-split', method='toggle_state', state='window.__vccs.selectedUnitIds.includes(4)')
            # ACT-007 PRECONDITION selection.include:5: 복수 선택을 켜고 장비 1부터 16까지 모두 고른 뒤, 제어 패널에서 정지를 누르고 적용한다.
            _act(page, 'CHECK', '#device-card-5 .card-body-split', method='toggle_state', state='window.__vccs.selectedUnitIds.includes(5)')
            # ACT-008 PRECONDITION selection.include:6: 복수 선택을 켜고 장비 1부터 16까지 모두 고른 뒤, 제어 패널에서 정지를 누르고 적용한다.
            _act(page, 'CHECK', '#device-card-6 .card-body-split', method='toggle_state', state='window.__vccs.selectedUnitIds.includes(6)')
            # ACT-009 PRECONDITION selection.include:7: 복수 선택을 켜고 장비 1부터 16까지 모두 고른 뒤, 제어 패널에서 정지를 누르고 적용한다.
            _act(page, 'CHECK', '#device-card-7 .card-body-split', method='toggle_state', state='window.__vccs.selectedUnitIds.includes(7)')
            # ACT-010 PRECONDITION selection.include:8: 복수 선택을 켜고 장비 1부터 16까지 모두 고른 뒤, 제어 패널에서 정지를 누르고 적용한다.
            _act(page, 'CHECK', '#device-card-8 .card-body-split', method='toggle_state', state='window.__vccs.selectedUnitIds.includes(8)')
            # ACT-011 PRECONDITION selection.include:9: 복수 선택을 켜고 장비 1부터 16까지 모두 고른 뒤, 제어 패널에서 정지를 누르고 적용한다.
            _act(page, 'CHECK', '#device-card-9 .card-body-split', method='toggle_state', state='window.__vccs.selectedUnitIds.includes(9)')
            # ACT-012 PRECONDITION selection.include:10: 복수 선택을 켜고 장비 1부터 16까지 모두 고른 뒤, 제어 패널에서 정지를 누르고 적용한다.
            _act(page, 'CHECK', '#device-card-10 .card-body-split', method='toggle_state', state='window.__vccs.selectedUnitIds.includes(10)')
            # ACT-013 PRECONDITION selection.include:11: 복수 선택을 켜고 장비 1부터 16까지 모두 고른 뒤, 제어 패널에서 정지를 누르고 적용한다.
            _act(page, 'CHECK', '#device-card-11 .card-body-split', method='toggle_state', state='window.__vccs.selectedUnitIds.includes(11)')
            # ACT-014 PRECONDITION selection.include:12: 복수 선택을 켜고 장비 1부터 16까지 모두 고른 뒤, 제어 패널에서 정지를 누르고 적용한다.
            _act(page, 'CHECK', '#device-card-12 .card-body-split', method='toggle_state', state='window.__vccs.selectedUnitIds.includes(12)')
            # ACT-015 PRECONDITION selection.include:13: 복수 선택을 켜고 장비 1부터 16까지 모두 고른 뒤, 제어 패널에서 정지를 누르고 적용한다.
            _act(page, 'CHECK', '#device-card-13 .card-body-split', method='toggle_state', state='window.__vccs.selectedUnitIds.includes(13)')
            # ACT-016 PRECONDITION selection.include:14: 복수 선택을 켜고 장비 1부터 16까지 모두 고른 뒤, 제어 패널에서 정지를 누르고 적용한다.
            _act(page, 'CHECK', '#device-card-14 .card-body-split', method='toggle_state', state='window.__vccs.selectedUnitIds.includes(14)')
            # ACT-017 PRECONDITION selection.include:15: 복수 선택을 켜고 장비 1부터 16까지 모두 고른 뒤, 제어 패널에서 정지를 누르고 적용한다.
            _act(page, 'CHECK', '#device-card-15 .card-body-split', method='toggle_state', state='window.__vccs.selectedUnitIds.includes(15)')
            # ACT-018 PRECONDITION selection.include:16: 복수 선택을 켜고 장비 1부터 16까지 모두 고른 뒤, 제어 패널에서 정지를 누르고 적용한다.
            _act(page, 'CHECK', '#device-card-16 .card-body-split', method='toggle_state', state='window.__vccs.selectedUnitIds.includes(16)')
            # ACT-019 PRECONDITION status.stop: 복수 선택을 켜고 장비 1부터 16까지 모두 고른 뒤, 제어 패널에서 정지를 누르고 적용한다.
            _act(page, 'CLICK', '#det-power-off-btn')
            # ACT-020 PRECONDITION command.apply: 복수 선택을 켜고 장비 1부터 16까지 모두 고른 뒤, 제어 패널에서 정지를 누르고 적용한다.
            _act(page, 'APPLY_COMMANDS', '.btn-apply-cmd')
            # ACT-021 PRECONDITION selection.single: 복수 선택을 끈다.
            _act(page, 'UNCHECK', '#chk-multi-select', method='toggle_button', button='#btn-multi-select-trigger')
            # ACT-022 PRECONDITION device.select:1: 장비 1(IDU-00)만 골라 제어 패널에서 운전을 누르고 적용한다.
            _act(page, 'SELECT_DEVICE', '#device-card-1 .card-body-split')
            # ACT-023 PRECONDITION status.operation: 장비 1(IDU-00)만 골라 제어 패널에서 운전을 누르고 적용한다.
            _act(page, 'CLICK', '#det-power-on-btn')
            # ACT-024 PRECONDITION command.apply: 장비 1(IDU-00)만 골라 제어 패널에서 운전을 누르고 적용한다.
            _act(page, 'APPLY_COMMANDS', '.btn-apply-cmd')
            # ACT-025 PRECONDITION device.select:4: 장비 4(IDU-03)만 골라 제어 패널에서 잠금을 누르고 적용한다. 장비 4는 정지 상태로 잠겨 있다.
            _act(page, 'SELECT_DEVICE', '#device-card-4 .card-body-split')
            # ACT-026 PRECONDITION locked.on: 장비 4(IDU-03)만 골라 제어 패널에서 잠금을 누르고 적용한다. 장비 4는 정지 상태로 잠겨 있다.
            _act(page, 'CLICK', '#det-lock-on-btn')
            # ACT-027 PRECONDITION command.apply: 장비 4(IDU-03)만 골라 제어 패널에서 잠금을 누르고 적용한다. 장비 4는 정지 상태로 잠겨 있다.
            _act(page, 'APPLY_COMMANDS', '.btn-apply-cmd')
            # ACT-028 PRECONDITION device.select:5: 장비 5(IDU-04)만 골라 시험 도구로 장비 5가 명령에 응답하지 않게 하고, 제어 패널에서 운전을 누르고 적용한다. 장비 5는 정지 그대로이고 카드에 '응답 없음'이 표시된다.
            _act(page, 'SELECT_DEVICE', '#device-card-5 .card-body-split')
            # ACT-029 PRECONDITION local.device: 장비 5(IDU-04)만 골라 시험 도구로 장비 5가 명령에 응답하지 않게 하고, 제어 패널에서 운전을 누르고 적용한다. 장비 5는 정지 그대로이고 카드에 '응답 없음'이 표시된다.
            _act(page, 'SELECT_OPTION', '#v2-local-dev', value='5', window='testtools')
            # ACT-030 PRECONDITION response.none: 장비 5(IDU-04)만 골라 시험 도구로 장비 5가 명령에 응답하지 않게 하고, 제어 패널에서 운전을 누르고 적용한다. 장비 5는 정지 그대로이고 카드에 '응답 없음'이 표시된다.
            _act(page, 'CLICK', '#qa-drawer-panel button[onclick="v2SetFail(true)"]', window='testtools')
            # ACT-031 PRECONDITION status.operation: 장비 5(IDU-04)만 골라 시험 도구로 장비 5가 명령에 응답하지 않게 하고, 제어 패널에서 운전을 누르고 적용한다. 장비 5는 정지 그대로이고 카드에 '응답 없음'이 표시된다.
            _act(page, 'CLICK', '#det-power-on-btn')
            # ACT-032 PRECONDITION command.apply: 장비 5(IDU-04)만 골라 시험 도구로 장비 5가 명령에 응답하지 않게 하고, 제어 패널에서 운전을 누르고 적용한다. 장비 5는 정지 그대로이고 카드에 '응답 없음'이 표시된다.
            _act(page, 'APPLY_COMMANDS', '.btn-apply-cmd')
            # ACT-033 PRECONDITION device.select:3: 장비 3(IDU-02)만 고르고 시험 도구로 CH05 오류를 넣는다.
            _act(page, 'SELECT_DEVICE', '#device-card-3 .card-body-split')
            # ACT-034 PRECONDITION fault.ch05: 장비 3(IDU-02)만 고르고 시험 도구로 CH05 오류를 넣는다.
            _act(page, 'CLICK', '#qa-drawer-panel button[onclick="injectSelectedError(\'CH05\')"]', window='testtools')
            # PRECONDITION: 게이트웨이 통신이 이어져 있고 화면 권한이 관리자인 상태에서 시험한다. 장비 카드는 거르지 않은 상태로 둔다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            # PRECONDITION: 시험 시작 때의 상태를 확인한다. 거르기 전에는 장비 카드 16개가 모두 보인다, 장비 2는 정지, 장비 1은 운전, 장비 3은 에러(CH05), 장비 4는 잠긴 정지, 장비 5는 '응답 없음'이 표시된 정지, 장비 6~16은 정지이다. 잠긴 장비는 장비 4뿐이고 '응답 없음' 표시는 장비 5에만 있다.
            _verify_preconditions(page, [{'reader': {'kind': 'READ', 'js': 'currentUserRole', 'param': None, 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'ADMIN'}, {'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '1', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '2', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '3', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '4', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '5', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '6', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '7', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '8', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '9', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '10', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '11', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '12', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '13', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '14', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '15', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '16', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '1', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OPERATION'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '2', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'STOP'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '3', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'ERROR'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '4', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'STOP'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '5', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'STOP'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '6', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'STOP'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '7', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'STOP'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '8', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'STOP'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '9', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'STOP'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '10', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'STOP'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '11', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'STOP'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '12', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'STOP'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '13', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'STOP'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '14', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'STOP'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '15', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'STOP'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '16', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'STOP'}, {'reader': {'kind': 'READ', 'js': "dev(param) ? (dev(param).errorCode || 'NONE') : null", 'param': '3', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'CH05'}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).locked : null', 'param': '1', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).locked : null', 'param': '2', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).locked : null', 'param': '3', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).locked : null', 'param': '4', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).locked : null', 'param': '5', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).locked : null', 'param': '6', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).locked : null', 'param': '7', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).locked : null', 'param': '8', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).locked : null', 'param': '9', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).locked : null', 'param': '10', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).locked : null', 'param': '11', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).locked : null', 'param': '12', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).locked : null', 'param': '13', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).locked : null', 'param': '14', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).locked : null', 'param': '15', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).locked : null', 'param': '16', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'reader': {'kind': 'READ', 'js': "[...document.querySelectorAll('#device-card-' + param + ' .v2-badge')].some(e => seen(e) && e.innerText.trim() === '응답 없음')", 'param': '1', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'reader': {'kind': 'READ', 'js': "[...document.querySelectorAll('#device-card-' + param + ' .v2-badge')].some(e => seen(e) && e.innerText.trim() === '응답 없음')", 'param': '2', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'reader': {'kind': 'READ', 'js': "[...document.querySelectorAll('#device-card-' + param + ' .v2-badge')].some(e => seen(e) && e.innerText.trim() === '응답 없음')", 'param': '3', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'reader': {'kind': 'READ', 'js': "[...document.querySelectorAll('#device-card-' + param + ' .v2-badge')].some(e => seen(e) && e.innerText.trim() === '응답 없음')", 'param': '4', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'reader': {'kind': 'READ', 'js': "[...document.querySelectorAll('#device-card-' + param + ' .v2-badge')].some(e => seen(e) && e.innerText.trim() === '응답 없음')", 'param': '5', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}], original['reference'])
            reference = _read(page, REFERENCE)
            # ACT-035 TEST filter.state: 장비 카드 거르기에서 상태 '운전'을 고른다.
            since = len(_notifications(page))
            _act(page, 'SELECT_OPTION', '#v2-state-filter', value='run', timed=True)
            # EXPECTED_RESULT: ER-001
            # EXPECTED_RESULT: ER-002
            # EXPECTED_RESULT: ER-003
            # EXPECTED_RESULT: ER-004
            # EXPECTED_RESULT: ER-005
            # EXPECTED_RESULT: ER-006
            # EXPECTED_RESULT: ER-007
            # EXPECTED_RESULT: ER-008
            # EXPECTED_RESULT: ER-009
            # EXPECTED_RESULT: ER-010
            # EXPECTED_RESULT: ER-011
            # EXPECTED_RESULT: ER-012
            # EXPECTED_RESULT: ER-013
            # EXPECTED_RESULT: ER-014
            # EXPECTED_RESULT: ER-015
            # EXPECTED_RESULT: ER-016
            # EXPECTED_RESULT: ER-017
            # EXPECTED_RESULT: ER-018
            # EXPECTED_RESULT: ER-019
            # EXPECTED_RESULT: ER-020
            # EXPECTED_RESULT: ER-021
            mismatches += _check(page, [{'assertion': {'result_id': 'ER-001', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:1', 'expected_number': None, 'expected_text': None, 'expected_value': True, 'expected_fields': [], 'after_action_id': 'ACT-035'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '1', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': True}, {'assertion': {'result_id': 'ER-002', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:2', 'expected_number': None, 'expected_text': None, 'expected_value': False, 'expected_fields': [], 'after_action_id': 'ACT-035'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '2', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'assertion': {'result_id': 'ER-003', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:3', 'expected_number': None, 'expected_text': None, 'expected_value': False, 'expected_fields': [], 'after_action_id': 'ACT-035'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '3', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'assertion': {'result_id': 'ER-004', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:4', 'expected_number': None, 'expected_text': None, 'expected_value': False, 'expected_fields': [], 'after_action_id': 'ACT-035'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '4', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'assertion': {'result_id': 'ER-005', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:5', 'expected_number': None, 'expected_text': None, 'expected_value': False, 'expected_fields': [], 'after_action_id': 'ACT-035'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '5', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'assertion': {'result_id': 'ER-006', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:6', 'expected_number': None, 'expected_text': None, 'expected_value': False, 'expected_fields': [], 'after_action_id': 'ACT-035'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '6', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'assertion': {'result_id': 'ER-007', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:7', 'expected_number': None, 'expected_text': None, 'expected_value': False, 'expected_fields': [], 'after_action_id': 'ACT-035'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '7', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'assertion': {'result_id': 'ER-008', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:8', 'expected_number': None, 'expected_text': None, 'expected_value': False, 'expected_fields': [], 'after_action_id': 'ACT-035'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '8', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'assertion': {'result_id': 'ER-009', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:9', 'expected_number': None, 'expected_text': None, 'expected_value': False, 'expected_fields': [], 'after_action_id': 'ACT-035'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '9', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'assertion': {'result_id': 'ER-010', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:10', 'expected_number': None, 'expected_text': None, 'expected_value': False, 'expected_fields': [], 'after_action_id': 'ACT-035'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '10', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'assertion': {'result_id': 'ER-011', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:11', 'expected_number': None, 'expected_text': None, 'expected_value': False, 'expected_fields': [], 'after_action_id': 'ACT-035'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '11', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'assertion': {'result_id': 'ER-012', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:12', 'expected_number': None, 'expected_text': None, 'expected_value': False, 'expected_fields': [], 'after_action_id': 'ACT-035'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '12', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'assertion': {'result_id': 'ER-013', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:13', 'expected_number': None, 'expected_text': None, 'expected_value': False, 'expected_fields': [], 'after_action_id': 'ACT-035'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '13', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'assertion': {'result_id': 'ER-014', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:14', 'expected_number': None, 'expected_text': None, 'expected_value': False, 'expected_fields': [], 'after_action_id': 'ACT-035'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '14', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'assertion': {'result_id': 'ER-015', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:15', 'expected_number': None, 'expected_text': None, 'expected_value': False, 'expected_fields': [], 'after_action_id': 'ACT-035'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '15', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'assertion': {'result_id': 'ER-016', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:card.visible:16', 'expected_number': None, 'expected_text': None, 'expected_value': False, 'expected_fields': [], 'after_action_id': 'ACT-035'}, 'reader': {'kind': 'READ', 'js': "seen(document.getElementById('device-card-' + param))", 'param': '16', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': False}, {'assertion': {'result_id': 'ER-017', 'observation_layer': 'UI', 'strategy': 'UI_TEXT_CONTAINS', 'selector': 'map:filter.note.text', 'expected_number': None, 'expected_text': "'운전' 장비만 보는 중", 'expected_value': None, 'expected_fields': [], 'after_action_id': 'ACT-035'}, 'reader': {'kind': 'READ', 'js': "text('#v2-filter-note')", 'param': None, 'window': None, 'compare': 'CONTAINS', 'only_class': None}, 'expected': "'운전' 장비만 보는 중"}, {'assertion': {'result_id': 'ER-018', 'observation_layer': 'UI', 'strategy': 'UI_VALUE_EQUALS', 'selector': 'map:filter.shown.count', 'expected_number': None, 'expected_text': None, 'expected_value': 1, 'expected_fields': [], 'after_action_id': 'ACT-035'}, 'reader': {'kind': 'READ', 'js': "(e => { if (!seen(e)) return null; const m = e.innerText.match(/\\((\\d+)대\\)/); return m ? Number(m[1]) : null; })(document.querySelector('#v2-filter-note'))", 'param': None, 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 1}, {'assertion': {'result_id': 'ER-019', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:device.status:1', 'expected_number': None, 'expected_text': None, 'expected_value': 'OPERATION', 'expected_fields': [], 'after_action_id': 'ACT-035'}, 'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '1', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'OPERATION'}, {'assertion': {'result_id': 'ER-020', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:device.status:2', 'expected_number': None, 'expected_text': None, 'expected_value': 'STOP', 'expected_fields': [], 'after_action_id': 'ACT-035'}, 'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '2', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'STOP'}, {'assertion': {'result_id': 'ER-021', 'observation_layer': 'INTERNAL_STATE', 'strategy': 'INTERNAL_VALUE_EQUALS', 'selector': 'map:device.status:3', 'expected_number': None, 'expected_text': None, 'expected_value': 'ERROR', 'expected_fields': [], 'after_action_id': 'ACT-035'}, 'reader': {'kind': 'READ', 'js': 'dev(param) ? dev(param).status : null', 'param': '3', 'window': None, 'compare': 'EQUALS', 'only_class': None}, 'expected': 'ERROR'}], reference, since, hold=True)
            page.screenshot(path=str(EVIDENCE_DIR / 'trial-final.png'), full_page=True)
            captured = True
            print('QA_ASSERTIONS_COMPLETE: ' + json.dumps({'version': 'assertion-observations-1.0', 'run_id': RUN_ID, 'tc_id': TC_ID}))
            assert not mismatches, 'PRODUCT_MISMATCH: ' + ' | '.join(mismatches)
            completed = True
        except Exception:
            if not captured:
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
                    # ACT-036 RESTORE page.restore: 준비 전에 기록한 화면 저장 상태로 되돌리고 화면을 새로 연다.
                    restore_problems = _restore_saved_state(page, original, RESTORABLE)
                    print('RESTORE_STATUS: ' + ('FAILED' if restore_problems else 'RESTORED'))
                    if not restore_problems:
                        print('RESTORE_CONFIRMATIONS_VERIFIED: ' + 'ER-001,ER-002,ER-003,ER-004,ER-005,ER-006,ER-007,ER-008,ER-009,ER-010,ER-011,ER-012,ER-013,ER-014,ER-015,ER-016,ER-017,ER-018,ER-019,ER-020,ER-021')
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
