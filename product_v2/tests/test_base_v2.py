# -*- coding: utf-8 -*-
"""v1에서 이어받은 요구사항 가운데 시험이 비어 있던 것. 기대는 SRS_v2.md의 글에서만 정했다."""
import pytest

from v2_support import screen  # noqa: F401

KEYS = {"run": "OPERATION", "stop": "STOP", "error": "ERROR", "off": "OFFLINE"}


def overview(screen):
    return {k: int(screen.page.inner_text(f"#overview-{k}-cnt")) for k in KEYS}


def test_overview_001_counts(screen):
    """[TC-OVERVIEW-001-A] 요약 수가 실제 상태별 장비 수와 같고 합계는 장비 수다"""
    assert overview(screen) == {"run": 0, "stop": 16, "error": 0, "off": 0}
    screen.command(1, 2, status="OPERATION")
    screen.fault(3)
    assert overview(screen) == {"run": 2, "stop": 13, "error": 1, "off": 0}


@pytest.mark.parametrize("ids", [(7,), (2, 5, 9)], ids=["single", "multi"])
def test_persist_001_selection(screen, ids):
    """[TC-PERSIST-001-A] 새로고침 뒤에도 고른 장비와 복수 선택 상태가 같다"""
    screen.select(*ids)
    screen.reload()
    assert screen.selected() == list(ids)
    assert screen.page.locator("#chk-multi-select").is_checked() == (len(ids) > 1)
    shown = [i for i in range(1, 17) if "selected" in (screen.card(i).get_attribute("class") or "")]
    assert shown == sorted(ids)


def test_persist_001_gateway(screen):
    """[TC-PERSIST-001-B] 통신이 끊긴 채 새로고침하면 끊긴 상태가 그대로다"""
    screen.gateway(False)
    screen.reload()
    assert screen.page.evaluate("() => window.__vccs.isGatewayOnline") is False
    assert overview(screen)["off"] == 16
    for i in range(1, 17):
        screen.expect_device(i, status="OFFLINE")


def test_gateway_002_error_device_stays_error(screen):
    """[TC-GATEWAY-002-A] 통신을 복구하면 고장 장비는 ERROR, 운전하던 장비도 STOP이다"""
    screen.command(2, status="OPERATION")
    screen.fault(1)
    screen.gateway(False)
    screen.expect_device(2, status="OFFLINE")
    screen.gateway(True)
    screen.settle()
    screen.expect_device(1, status="ERROR", errorCode="CH05")
    for i in range(2, 17):
        screen.expect_device(i)


@pytest.mark.parametrize("edge, step", [(16, -1), (30, 1)], ids=["low", "high"])
def test_temp_001_panel_edges(screen, edge, step):
    """[TC-TEMP-001-A] 패널에서 16°C와 30°C는 적용되고, 한 칸 더 눌러도 값이 그대로다"""
    screen.select(1)
    screen.edit(temp_by=edge - 24)
    screen.edit(temp_by=step)
    assert screen.panel()["temp"] == f"{edge}.0°C"
    screen.apply()
    screen.settle()
    screen.expect_device(1, setTemp=edge)


@pytest.mark.parametrize("edge_f, edge_c, step", [(61, 16, -1), (86, 30, 1)], ids=["low", "high"])
def test_temp_001_panel_edges_in_fahrenheit(screen, edge_f, edge_c, step):
    """[TC-TEMP-001-B] °F 화면에서 계속 눌러도 61°F와 86°F에서 멈추고 내부는 16°C·30°C다"""
    screen.select(1)
    screen.page.click("#unit-f-btn")
    screen.edit(temp_by=20 * step)
    assert screen.panel()["temp"].replace(" ", "") == f"{edge_f}°F"
    screen.apply()
    screen.settle()
    assert screen.device(1)["setTemp"] == edge_c


def test_temp_002_panel_and_card_in_fahrenheit(screen):
    """[TC-TEMP-002-A] °F로 바꾸면 패널과 카드의 표시만 바뀌고 내부는 섭씨 그대로다"""
    screen.select(1)
    screen.page.click("#unit-f-btn")
    assert screen.panel()["temp"].replace(" ", "").startswith("75")  # 24°C = 75.2°F
    assert screen.card(1).locator(".card-set-temp").inner_text().strip().startswith("75")
    assert screen.device(1)["setTemp"] == 24
    screen.page.click("#unit-c-btn")
    assert screen.panel()["temp"] == "24.0°C"
    screen.expect_device(1)


@pytest.mark.parametrize("mode", ["HEAT", "FAN", "DRY", "AUTO"])
def test_mode_001_apply(screen, mode):
    """[TC-MODE-001-A] 고른 모드가 패널·카드·내부 값에 같게 적용된다"""
    screen.command(1, mode=mode)
    screen.expect_device(1, mode=mode)
    assert screen.panel()["mode"] == mode


def test_auth_001_panel_apply_blocked(screen):
    """[TC-AUTH-001-A] 보기 전용은 패널에서 적용해도 값이 그대로이고 안내가 나온다"""
    screen.as_viewer()
    screen.select(1)
    screen.edit(status="OPERATION", mode="HEAT")
    screen.apply()
    screen.wait_past_command()
    screen.expect_device(1)
    assert "권한" in screen.last_toast()
