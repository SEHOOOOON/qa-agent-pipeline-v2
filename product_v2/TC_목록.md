# 시험(TC) 목록

기존 시험과 새 시험을 섞지 않고 적었습니다. 기대값의 근거는 `요구사항_시험표.md`에 있습니다. 새 시험은 모두 2026-12-22(한국 시각)에 만들었습니다.

## 1. 한눈에

| 구분 | 시험 수 | 고치기 전 화면 | 고친 화면 |
|---|---|---|---|
| 기존(옛 화면에서 옮김) | 8 | 8 통과 | 8 통과 |
| 새로 만듦 | 168 | 139 통과, 29 실패 | 168 통과 |
| 합계 | 176 | 147 통과, 29 실패 | 176 통과 |

- 시험 수는 같은 시험을 값만 바꿔 돌린 것까지 센 수입니다. 많다고 품질이 보장되지는 않습니다.
- '고치기 전 실패'가 적힌 시험이 실제로 문제를 찾은 시험입니다.
- **추가** 표시는 첫 묶음 12가지를 고친 뒤, 의심점과 창 동작을 더 보려고 만든 13개입니다. 고치기 전 화면에서 5개가 실패했고, 8개는 처음부터 통과했습니다.

## 2. 기존 시험 8개

옛 화면의 시험 13개 중 옮긴 것입니다. 뺀 5개와 까닭은 `출처.md`에 있습니다. '기다림만 고침'은 옛 화면은 바로 바뀌고 새 화면은 0.3~1.5초 뒤에 바뀌어서 기다리는 부분만 고쳤다는 뜻입니다. 기대값은 그대로입니다.

| 번호 | 확인하는 것 | 시험 이름 | 바꾼 것 | 결과 |
|---|---|---|---|---|
| TC-ENV-000 | 사전 환경 검증 (Pre-check) · 테스트 실행 전 가상 환경 및 레지스터 로드 상태 검증 | `test_tc_env_000_pre_environment_check` | 그대로 | 통과 |
| TC-MODE-001 | 해피패스 · 장치 #1 선택 → HEAT 모드 적용 → QA 로그 및 장치 카드 동기화 단일 검증 | `test_tc_mode_001_heat_mode_and_temp_apply` | 그대로 | 통과 |
| TC-MODE-002 | Rule 2 예외 · 송풍(FAN) 모드 선택 시 설정온도 관제점 비활성화 검증 | `test_tc_mode_002_fan_mode_temp_disabled` | 그대로 | 통과 |
| TC-MODE-003 | Rule 2 양방향 · 제습(DRY) 비활성화 → 냉방(COOL) 복귀 시 설정온도 관제점 재활성화 | `test_tc_mode_003_dry_mode_then_cool_reactivation` | 그대로 | 통과 |
| TC-LOCK-001 | LOCK 전수 검사 · 16대 잠금 표시 + 중앙/현장 제어 차단 및 상태 불변 검증 | `test_tc_lock_001_all_devices_full_inspection` | 기다림만 고침 | 통과 |
| TC-ERR-001 | 결함 주입 · CH05 과열 에러 강제 주입 → 제어 명령 차단 로그 및 Toast 검증 | `test_tc_err_001_ch05_fault_injection_control_block` | 기다림만 고침 | 통과 |
| TC-INT-002 | 복수 선택 일괄 제어 · 3대 선택 → HEAT 일괄 적용 → 내부 상태(devices[].mode) 검증 | `test_tc_int_002_multi_select_batch_control` | 기다림만 고침 | 통과 |
| TC-TEMP-001 | 온도 경계값 방어 · 설정온도 30°C 상한 초과 시도 → Toast 경고 + 값 차단 검증 | `test_tc_temp_001_upper_limit_boundary` | 그대로 | 통과 |

## 3. 새 시험 168개

### 명령 처리 · 16개 · `tests/test_cmd_v2.py`

| 번호 | 확인하는 것 | 시험 이름 | 수 | 고치기 전 | 지금 |
|---|---|---|---|---|---|
| TC-CMD-001-A | 적용한 값은 0.3~1.5초 뒤에 바뀌고 그동안 '처리 중'이 보인다 | `test_cmd_001_applies_after_delay` | 1 | 통과 | 통과 |
| TC-CMD-001-B | 값만 고르고 적용하지 않으면 바뀌지 않는다 | `test_cmd_001_no_change_without_apply` | 1 | 통과 | 통과 |
| TC-CMD-002-A | 처리 중 장비만 빼고 나머지에 적용하며 뺀 이름을 알린다 | `test_cmd_002_skips_busy_device` | 1 | 통과 | 통과 |
| TC-CMD-002-B | 고른 장비가 모두 처리 중이면 적용하지 않는다(API는 409 BUSY) | `test_cmd_002_rejects_when_all_busy` | 1 | 통과 | 통과 |
| TC-CMD-002-C | 뺀 장비가 재부팅 중이면 '재부팅 중'으로 부른다 | `test_cmd_002_names_rebooting_device` | 2 | 통과 | 통과 |
| TC-CMD-003-A | 응답 없는 장비만 적용되지 않고 'N대 중 M대'와 이름을 알린다 | `test_cmd_003_only_silent_device_fails` | 1 | 통과 | 통과 |
| TC-CMD-003-B | 셈은 실제로 보낸 장비 수라 잠긴 장비를 넣지 않는다 | `test_cmd_003_count_excludes_blocked` | 1 | 통과 | 통과 |
| TC-CMD-004-A | '응답 없음'은 다음 성공·재부팅 끝·'정상으로'에 사라진다 | `test_cmd_004_mark_clears` | 3 | 통과 | 통과 |
| TC-CMD-004-B | '응답 없음'은 새로고침 뒤에도 남는다 | `test_cmd_004_mark_survives_reload` | 1 | 통과 | 통과 |
| TC-CMD-005-A | 처리 중에 오류가 나면 오류 상태와 코드를 지킨다 | `test_cmd_005_error_during_processing` | 1 | 통과 | 통과 |
| TC-CMD-005-B | 오류를 풀면 다음 명령은 정상으로 반영된다 | `test_cmd_005_applies_after_error_cleared` | 1 | 통과 | 통과 |
| TC-CMD-006-A | 보낸 직후 통신이 끊기면 하나도 바뀌지 않고 FAILED | `test_cmd_006_all_fail_when_offline` | 1 | 통과 | 통과 |
| TC-CMD-006-B | 일부가 반영된 뒤 끊기면 반영분은 남고 PARTIAL, 복구하면 정지 | `test_cmd_006_partial_when_cut_midway` | 1 | 통과 | 통과 |

### 그룹 · 36개 · `tests/test_grp_v2.py`

| 번호 | 확인하는 것 | 시험 이름 | 수 | 고치기 전 | 지금 |
|---|---|---|---|---|---|
| TC-GRP-001-A | 그룹에 든 장비 카드에만 그룹 이름이 보인다 | `test_grp_001_card_shows_group` | 1 | 통과 | 통과 |
| TC-GRP-001-B | 다른 그룹에 든 장비를 넣으면 거부하고 그룹은 그대로다 | `test_grp_001_rejects_device_in_other_group` | 1 | 통과 | 통과 |
| TC-GRP-002-A | 체크한 장비로 만들고, 이름의 앞뒤 빈칸은 지운다 | `test_grp_002_creates_from_checked` | 1 | 통과 | 통과 |
| TC-GRP-002-B | 체크가 없으면 화면에서 선택한 장비로 만든다 | `test_grp_002_creates_from_selected` | 1 | 통과 | 통과 |
| TC-GRP-002-C | 이름이 틀리거나 장비가 없으면 만들지 않고 안내한다 | `test_grp_002_rejects_bad_input` | 5 | 통과 | 통과 |
| TC-GRP-003-A | 켜진 예약에 쓰이는 그룹은 지우지 않는다 | `test_grp_003_keeps_group_in_use` | 1 | 통과 | 통과 |
| TC-GRP-003-B | 꺼 둔 예약에만 쓰이면 지울 수 있고, 다시 켜면 '실행할 장비 없음' | `test_grp_003_deletes_when_schedule_off` | 1 | 통과 | 통과 |
| TC-GRP-004-A | 현황 칸을 누르면 그 칸의 장비만 선택된다 | `test_grp_004_selects_exactly` | 1 | 통과 | 통과 |
| TC-GRP-004-B | 0대인 칸은 누를 수 없고 선택도 그대로다 | `test_grp_004_empty_cell_keeps_selection` | 1 | 통과 | 통과 |
| TC-GRP-005-A | 그룹 일괄 켜기·끄기는 그룹 장비의 전원만 바꾼다 | `test_grp_005_group_on` | 1 | 통과 | 통과 |
| TC-GRP-005-B | 잠김·오류·응답 없음 장비는 그대로이고 전체 성공으로 안내하지 않는다 | `test_grp_005_follows_blocking_rules` | 1 | 통과 | 통과 |
| TC-GRP-005-C | 보기 전용은 그룹을 만들거나 일괄로 켤 수 없다 | `test_grp_005_viewer_blocked` | 1 | 통과 | 통과 |
| TC-GRP-005-D | 적용하지 않은 대기값은 그룹 일괄 켜기에 섞이지 않는다 | `test_grp_005_does_not_send_unapplied_edits` | 1 | 1개 실패 | 통과 |
| TC-GRP-006-A | 3초 안에 두 번 누르면 잠긴 장비와 처리 중 장비까지 꺼진다 | `test_grp_006_two_clicks_turn_all_off` | 1 | 통과 | 통과 |
| TC-GRP-006-B | 한 번만 누르거나 3초가 지나거나 막힌 상태면 꺼지지 않는다 | `test_grp_006_not_run` | 4 | 통과 | 통과 |
| TC-GRP-006-C | API 건물 전체 끄기는 ALL·끄기만 받고 보기 전용은 403 | `test_grp_006_api_rules` | 1 | 통과 | 통과 |
| TC-GRP-006-D | 응답 없는 장비는 꺼지지 않고 이름을 알린다 | `test_grp_006_silent_device_reported` | 1 | 통과 | 통과 |
| TC-GRP-007-A | 거르면 조건을 만족하는 장비만 보이고 알림에 상태와 대수가 있다 | `test_grp_007_filter` | 7 | 통과 | 통과 |
| TC-GRP-007-B | 거르는 화면에서 선택했지만 안 보이는 장비 수가 보인다 | `test_grp_007_shows_hidden_selected_count` | 1 | 1개 실패 | 통과 |
| TC-GRP-007-C | 통신이 끊기면 고장 장비도 '통신 불가'로 거르고 '에러'에서 뺀다 | `test_grp_007_offline_beats_error` | 1 | 통과 | 통과 |
| TC-GRP-008-A | 현황판 수는 장비로 센 수와 같고, 그룹마다 + 그룹 밖 = 전체 | `test_grp_008_board_counts` | 1 | 통과 | 통과 |
| TC-GRP-008-B | 통신이 끊기면 고장 장비도 '통신 불가'로 센다(API도 같음) | `test_grp_008_offline_counts` | 1 | 통과 | 통과 |
| TC-GRP-008-C | 그룹 이름은 현황판과 예약 목록에 적은 글자 그대로 보인다 | `test_grp_008_group_name_shown_as_typed` | 1 | 1개 실패 | 통과 |

### 예약 · 38개 · `tests/test_sch_v2.py`

| 번호 | 확인하는 것 | 시험 이름 | 수 | 고치기 전 | 지금 |
|---|---|---|---|---|---|
| TC-SCH-001-A | 다섯 항목 예약이 목록·오늘의 예약에 보이고 새로고침 뒤에도 남아 실행된다 | `test_sch_001_full_schedule` | 1 | 통과 | 통과 |
| TC-SCH-001-B | 고른 항목만 바뀌고, 그룹을 대상으로 하면 그 그룹만 바뀐다 | `test_sch_001_only_chosen_item_changes` | 1 | 통과 | 통과 |
| TC-SCH-001-C | 오늘의 예약은 시계의 요일 기준이고 꺼 둔 예약은 '(꺼 둠)'으로 보인다 | `test_sch_001_today_shows_disabled` | 1 | 통과 | 통과 |
| TC-SCH-001-D | °F 화면에서는 °F로 넣고 보이며, 저장과 이력은 °C다 | `test_sch_001_fahrenheit` | 1 | 통과 | 통과 |
| TC-SCH-002-A | 입력이 틀리면 만들지 않고 안내한다 | `test_sch_002_rejects` | 9 | 통과 | 통과 |
| TC-SCH-002-B | '장비 고르기'인데 체크한 장비가 없으면 만들지 않는다 | `test_sch_002_rejects_no_device` | 1 | 통과 | 통과 |
| TC-SCH-002-C | 설정 온도 칸에 숫자가 아닌 글이 있으면 만들지 않는다 | `test_sch_002_rejects_temp_not_a_number` | 1 | 1개 실패 | 통과 |
| TC-SCH-002-D | 20개까지 되고 21번째는 거부한다(API는 409 LIMIT), 12자 이름은 된다 | `test_sch_002_limit_20` | 1 | 통과 | 통과 |
| TC-SCH-003-A | 같은 시각이면 목록에서 아래 예약이 이긴다 | `test_sch_003_lower_wins` | 2 | 통과 | 통과 |
| TC-SCH-003-B | 꺼 둔 아래 예약은 순서에 끼지 않는다 | `test_sch_003_disabled_not_counted` | 1 | 통과 | 통과 |
| TC-SCH-004-A | 잠김·오류·응답 없음·처리 중 장비는 그대로 두고 이력에 남긴다 | `test_sch_004_skips_blocked` | 1 | 통과 | 통과 |
| TC-SCH-004-B | 통신이 끊긴 동안은 '실행 못 함'이고 복구 뒤에도 실행되지 않는다 | `test_sch_004_offline` | 1 | 통과 | 통과 |
| TC-SCH-004-C | 잠긴 장비에 해제+다른 항목 예약이면 잠금만 풀린다 | `test_sch_004_unlock_only` | 1 | 통과 | 통과 |
| TC-SCH-004-D | 재부팅 중인 장비는 재부팅이 끝난 뒤 실행하고 적용으로 센다 | `test_sch_004_after_reboot` | 1 | 통과 | 통과 |
| TC-SCH-004-E | 재부팅이 끝났을 때 고장이면 건너뛰고 이력에 남긴다 | `test_sch_004_after_reboot_error` | 1 | 통과 | 통과 |
| TC-SCH-005-A | 08:00에서 +1분이면 08:01만 실행하고 08:00은 하지 않는다 | `test_sch_005_advance_excludes_start` | 1 | 통과 | 통과 |
| TC-SCH-005-B | 시각을 맞추면 사이의 예약은 빼고 맞춘 시각의 예약만 실행한다 | `test_sch_005_set_clock` | 1 | 통과 | 통과 |
| TC-SCH-005-C | 하루 이상 한꺼번에 돌리면 실행하지 않고, 하루 미만이면 실행한다 | `test_sch_005_full_day` | 3 | 통과 | 통과 |
| TC-SCH-006-A | 보기 전용은 예약을 만들거나 끄거나 지울 수 없다 | `test_sch_006_viewer` | 1 | 통과 | 통과 |
| TC-SCH-008-A | 끄면 실행 안 하고, 켜면 실행하고, 지우면 사라지며 셋 다 이력에 남는다 | `test_sch_008_toggle_and_delete` | 1 | 통과 | 통과 |
| TC-SCH-007-A | 송풍·제습이 되는 예약은 설정 온도를 바꾸지 않고 이력에 사유를 남긴다 | `test_sch_007_keeps_temp` | 3 | 통과 | 통과 |
| TC-SCH-007-B | 송풍 장비라도 냉방이 되는 예약이면 온도까지 바뀐다 | `test_sch_007_applies_when_mode_allows` | 1 | 통과 | 통과 |
| TC-SCH-009-A | 예약마다 이름과 적용·건너뜀 대수를 알리고, 값이 이미 같아도 적용으로 센다 | `test_sch_009_result_counts` | 1 | 통과 | 통과 |
| TC-SCH-009-B | 실행하지 못하면 까닭(대상 장비 없음, 통신 끊김)을 알린다 | `test_sch_009_not_run_reason` | 1 | 통과 | 통과 |
| TC-SCH-010-A | 자정을 넘으면 바뀐 요일의 예약을 실행한다 | `test_sch_010_midnight` | 1 | 통과 | 통과 |

### 페이지 안 API · 34개 · `tests/test_api_v2.py`

| 번호 | 확인하는 것 | 시험 이름 | 수 | 고치기 전 | 지금 |
|---|---|---|---|---|---|
| TC-API-001-A | 경로 표의 경로가 모두 표에 적은 방법으로 응답한다 | `test_api_001_all_routes` | 1 | 통과 | 통과 |
| TC-API-001-B | 없는 경로는 404, 그 경로에 안 되는 방법은 405 | `test_api_001_wrong_method` | 10 | 3개 실패 | 통과 |
| TC-API-002-A | 거부할 때 상태 번호와 이름표가 오류 이름표와 같다 | `test_api_002_error_table` | 1 | 통과 | 통과 |
| TC-API-002-B | 보기 전용의 쓰기는 다른 오류가 함께 있어도 403이 먼저다 | `test_api_002_viewer_first` | 8 | 4개 실패 | 통과 |
| TC-API-002-C | 보기 전용이면 본문이 JSON이 아니어도 403이 먼저다 | `test_api_002_viewer_first_bad_json` | 1 | 1개 실패 | 통과 |
| TC-API-002-H | 깨진 이름이나 없는 상태를 보내도 오류 이름표에 있는 답을 한다 **추가** | `test_api_002_odd_address` | 2 | 2개 실패 | 통과 |
| TC-API-002-D | 보기 전용도 조회는 된다 | `test_api_002_viewer_can_read` | 1 | 통과 | 통과 |
| TC-API-002-E | 사유가 겹치면 권한 → 통신 끊김 → 처리 중 → 고장 → 잠김 순서로 답한다 | `test_api_002_reason_order` | 1 | 통과 | 통과 |
| TC-API-002-F | 화면처럼 송풍 장비의 설정 온도는 바뀌지 않는다 | `test_api_002_same_rules_temp_in_fan` | 3 | 3개 실패 | 통과 |
| TC-API-002-G | 화면처럼 잠긴 장비에 해제+다른 항목을 보내면 잠금만 풀린다 | `test_api_002_same_rules_unlock_only` | 1 | 통과 | 통과 |
| TC-API-003-A | 202와 명령 번호로 받고, 끝나면 DONE, 거부된 장비가 있으면 PARTIAL | `test_api_003_done_and_partial` | 1 | 통과 | 통과 |
| TC-API-003-B | 응답 없는 장비만이면 FAILED, 섞이면 PARTIAL이고 값과 맞는다 | `test_api_003_failed` | 1 | 통과 | 통과 |
| TC-API-004-A | API의 장비 값·현황 수·평균 온도가 화면과 같다 | `test_api_004_matches_screen` | 2 | 1개 실패 | 통과 |
| TC-API-004-B | 다른 단위는 400 BAD_QUERY, 쓰기 온도는 화면이 °F여도 °C다 | `test_api_004_unit_rules` | 1 | 통과 | 통과 |

### 현장 조작·재부팅 · 22개 · `tests/test_local_v2.py`

| 번호 | 확인하는 것 | 시험 이름 | 수 | 고치기 전 | 지금 |
|---|---|---|---|---|---|
| TC-LOCAL-001-A | 현장 전원·온도 조작이 카드·패널·내부 값과 이력에 반영된다 | `test_local_001_reflected` | 1 | 통과 | 통과 |
| TC-LOCAL-001-B | 시험 패널의 벽면 리모컨 단추로 한 조작도 반영되고 이력 '현장'에 남는다 | `test_local_001_wall_buttons` | 1 | 1개 실패 | 통과 |
| TC-LOCAL-001-C | 현장 온도 조작도 30°C를 넘지 않는다 | `test_local_001_upper_limit` | 1 | 통과 | 통과 |
| TC-LOCAL-002-A | 잠김·오류·재부팅 중 장비는 현장 조작을 받지 않고 이력에 '무시'로 남긴다 | `test_local_002_ignored` | 6 | 3개 실패 | 통과 |
| TC-LOCAL-002-B | 통신이 끊긴 동안의 현장 조작은 값도 이력도 남지 않고 복구 뒤에도 반영되지 않는다 | `test_local_002_offline_unknown` | 1 | 통과 | 통과 |
| TC-LOCAL-003-A | 편집 중인 장비가 현장·예약으로 바뀌면 대기값 전부를 다시 불러오고 알린다 | `test_local_003_reloads` | 4 | 1개 실패 | 통과 |
| TC-LOCAL-003-B | 선택만 했거나 눌렀다 되돌렸으면 안내 없이 값만 다시 불러온다 | `test_local_003_no_notice` | 2 | 통과 | 통과 |
| TC-LOCAL-003-C | 실내 온도만 바뀌거나 다른 장비가 바뀌면 편집 값은 그대로다 | `test_local_003_room_temp_keeps_edit` | 1 | 통과 | 통과 |
| TC-LOCAL-004-A | 재부팅은 2.0~2.2초 걸리고 끝나면 앞 운전 상태로 돌아온다 | `test_local_004_returns_to_previous` | 2 | 통과 | 통과 |
| TC-LOCAL-004-B | 고장 장비는 재부팅 뒤에도 고장이고, 재부팅 중 명령은 409 BUSY | `test_local_004_error_kept` | 1 | 통과 | 통과 |
| TC-LOCAL-004-C | 끊긴 채 끝나면 통신 불가, 끝나기 전에 복구되면 앞 운전 상태가 이긴다 | `test_local_004_offline` | 2 | 통과 | 통과 |

### 이력 · 11개 · `tests/test_hist_v2.py`

| 번호 | 확인하는 것 | 시험 이름 | 수 | 고치기 전 | 지금 |
|---|---|---|---|---|---|
| TC-HIST-001-A | 제어·예약·알람·현장·통신·접속 일이 모두 이력 화면에 나타난다 | `test_hist_001_six_types` | 1 | 통과 | 통과 |
| TC-HIST-001-B | 대기값만 바꾸면 이력이 늘지 않는다 | `test_hist_001_nothing_without_event` | 1 | 통과 | 통과 |
| TC-HIST-001-C | 그룹을 만든 일과 지운 일이 모두 남는다 | `test_hist_001_group_changes` | 1 | 1개 실패 | 통과 |
| TC-HIST-002-A | 번호가 1씩 늘고 새로고침 뒤에도 같은 이력이 남는다 | `test_hist_002_numbers_and_reload` | 1 | 통과 | 통과 |
| TC-HIST-002-B | 500건을 넘으면 오래된 것부터 지우고 번호는 이어진다 | `test_hist_002_keeps_500` | 1 | 통과 | 통과 |
| TC-HIST-003-A | 종류·장비로 거르면 그 종류·장비만 보인다 | `test_hist_003_filters` | 1 | 통과 | 통과 |
| TC-HIST-003-B | 맞는 이력이 없으면 0건이다 | `test_hist_003_no_match` | 1 | 통과 | 통과 |
| TC-HIST-004-A | API로 한 일은 모두 이력에 '(API)'가 붙는다 | `test_hist_004_api_marked` | 1 | 1개 실패 | 통과 |
| TC-HIST-004-B | 화면 조작과 API로 만든 예약의 실행에는 '(API)'가 붙지 않는다 | `test_hist_004_screen_not_marked` | 1 | 통과 | 통과 |
| TC-HIST-001-D | 여러 대를 고른 채 오류가 나도 이력에는 오류가 난 장비가 남고 선택은 그대로다 **추가** | `test_hist_001_alarm_names_right_device` | 1 | 1개 실패 | 통과 |
| TC-HIST-001-E | 통신이 끊겨 오류가 생기지 않았으면 알람 이력도 없다 **추가** | `test_hist_001_no_alarm_without_error` | 1 | 1개 실패 | 통과 |

### 화면 갱신 · 2개 · `tests/test_ui_v2.py`

| 번호 | 확인하는 것 | 시험 이름 | 수 | 고치기 전 | 지금 |
|---|---|---|---|---|---|
| TC-UI-001-A | 값이 바뀌면 갱신 대기 표시가 켜졌다 꺼지고, 꺼진 뒤 카드가 내부 값과 같다 | `test_ui_001_refresh_after_change` | 1 | 통과 | 통과 |
| TC-UI-001-B | API로 예약을 끄거나 지우면 열려 있는 그룹 목록의 '예약에 쓰임'도 1초 안에 바뀐다 | `test_ui_001_lists_refresh_after_api_change` | 1 | 1개 실패 | 통과 |

### 창과 화면 폭 · 9개 · `tests/test_dialog_v2.py`

| 번호 | 확인하는 것 | 시험 이름 | 수 | 고치기 전 | 지금 |
|---|---|---|---|---|---|
| TC-DIALOG-001 | 창을 열면 초점이 창 안으로 가고, 닫기·ESC·바깥 누르기로 닫힌다 **추가** | `test_dialog_open_and_close` | 5 | 1개 실패 | 통과 |
| TC-DIALOG-002 | 그룹·예약·이력이 비어 있으면 비었다고 알린다 **추가** | `test_dialog_empty_messages` | 1 | 통과 | 통과 |
| TC-DIALOG-003 | 내용이 있는 창과 첫 화면의 단추가 화면 밖으로 나가거나 서로 겹치지 않는다 **추가** | `test_dialog_fits_width` | 3 | 통과 | 통과 |

## P1의 AI가 만들어 공식 등록한 회귀 TC (2026-12-23 사용자 승인)

저장소의 `approved_assets/`에 있습니다. 앞으로 비슷한 변경 요청이 오면 P1이 연관 TC로 골라 실행합니다.

| 공식 번호 | 확인하는 것 | 버그 화면 | 지금 화면 | 나온 실행 |
|---|---|---|---|---|
| TC-V2-003 | 보기 전용이면 API가 틀린 값·없는 장비여도 403, 조회는 200 | 불일치 | 통과 | `…A10003` |
| TC-V2-004 | 보기 전용으로 켜기를 보내면 거부하고 값이 그대로 | 통과 | 통과 | `…5E0002` |
| TC-V2-005 | 회의실 '켬'은 1.7초 안에 전원만 켬 | 불일치 | 통과 | `…6E0101` |
| TC-V2-006 | 예약 온도 칸의 '2-'를 막고 안내함 | 불일치 | 통과 | `…5C0003` |
| TC-V2-007 | 예약 온도 칸을 비우면 온도 없는 예약이 됨 | 통과 | 통과 | `…5C0003` |

- 004·007은 버그가 없던 동작을 지키는 시험이라 버그 화면에서도 통과합니다.
- `TC-V2-001`·`002`는 옛 화면 때 등록된 풍량 TC입니다. 바꾸지 않았습니다.

## P1의 AI가 만든 후보 TC (2026-12-22~23)

아래는 실행마다 나온 후보 전체입니다. 위에 없는 전원·온도·모드·풍량 후보는 **아직 공식 등록하지 않았습니다.**

1~3절의 시험은 작업자가 만든 것이고, 아래는 P1 실행에서 나온 것입니다. 사용자가 승인해야 공식 TC가 됩니다.

| 실행 | 후보 | 확인하는 것 | 결과 |
|---|---|---|---|
| 전원 요청 `…C1A0DE` | TC-CAND-001 | 정지 뒤 난방·27°C·중풍이 남는지 | 통과 |
| 온도 요청 `…C1A0DF` | TC-CAND-001 | 냉방 20·30°C 적용과 19·31°C 막힘 | 불일치 후보(19°C를 받아들임) |
| 온도 요청 `…C1A0DF` | TC-CAND-002 | 난방 16°C 적용 | 통과 |
| 그룹 요청 `…6E0101` | TC-CAND-001 | 회의실 '켬'은 1.7초 안에 전원만 켜고 냉방·24°C와 다른 장비 14대는 그대로인지 | 고치기 전 화면: 불일치 후보 / 고친 화면: 통과 |
| 예약 요청 `…5C0003` | TC-CAND-001 | 예약 온도 칸의 '2-'를 막고 안내하는지 | 고치기 전 화면: 불일치 후보 / 고친 화면: 통과 |
| 예약 요청 `…5C0003` | TC-CAND-002 | 온도 칸을 비우면 온도 없는 예약이 되는지 | 두 화면 모두 통과 |
| API 요청 `…A10003` | TC-CAND-001 | 보기 전용이면 틀린 값·없는 장비여도 403, 조회는 200인지 | 고치기 전 화면: 불일치 후보 / 고친 화면: 통과 |
| API 요청 `…5E0002` | TC-CAND-001 | 보기 전용으로 켜기를 보내면 거부하고 값이 그대로인지 | 통과 |
| 모드 요청 `…7A0011` | TC-CAND-001 | 냉방 26°C → 제습 → 냉방 뒤 온도 단추와 26°C | 통과 |
| 풍량 요청 `…7A0012` | TC-CAND-001 | 약풍 → 강풍이 카드·제어판·내부값에 나오는지 | 통과 |

- 그룹 요청은 10번 돌려 비슷한 후보가 10개 나왔습니다. 대표로 첫 번째만 적었습니다.
- 공식 등록 전에 확인용 사본에서 먼저 등록해 봤습니다. 그때 사본의 그룹 번호는 `TC-V2-004`였고, 공식 번호는 `TC-V2-005`입니다.
