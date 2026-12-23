"""qa_pipeline_v2 역할별 자동 회귀 테스트."""

from pipeline_test_support import *


@pytest.mark.parametrize("candidate_status,notice", [
    ("REVISION_REQUIRED", "검토 실패로 시험 미실행"),
    ("NOT_AUTOMATABLE", "자동화 제외로 시험 미실행"),
])
def test_external_reports_include_unexecuted_without_product_fail(tmp_path, monkeypatch, candidate_status, notice):
    exclusion = pipeline.AutomationExclusion(tc_id="TC-CAND-009",
        candidate_status=candidate_status, reason="선택 전 기록과 선택 후 기록의 순서 충돌")
    run, run_id = _write_agent4_inputs(tmp_path, automation_exclusions=[exclusion])
    assert pipeline.run_agent4(SimpleNamespace(run_id=run_id, runs_root=str(tmp_path/'runs'))) == 0
    report = pipeline.FinalReport.model_validate_json((run/'final_report.json').read_text(encoding='utf-8'))
    bundle = pipeline.ValidationExecutionBundle.model_validate_json((run/'validation_execution.json').read_text(encoding='utf-8'))
    records = pipeline_reporting._notion_report_records(bundle, report, run)
    assert len({r['tc_id'] for r in records}) == len(records)
    excluded = next(r for r in records if r['tc_id']=='TC-CAND-009')
    assert excluded['result']=='NOT_EXECUTED' and not excluded['evidence_complete']
    assert notice in excluded['execution_notice']
    assert pipeline_reporting._notion_status_name(excluded['result'])=='Review Needed'
    assert pipeline_reporting._notion_status_name('ASSERTION_FAILED')=='Fail'
    assert '제품 PASS/FAIL 판정 없음' in json.dumps(pipeline_reporting._notion_tc_blocks(excluded),ensure_ascii=False)
    monkeypatch.setattr(pipeline_reporting,'build_run_test_rows',lambda _: [dict(
        tc_id='TC-CAND-009',source='신규·수정 후보',title='난방',status='NOT_EXECUTED',
        expected_results=[],evidence_files=[])])
    slack = json.dumps(pipeline_reporting._slack_report_payload(report,run),ensure_ascii=False)
    assert ('검토 실패로 시험 미실행' in slack) == (candidate_status=='REVISION_REQUIRED')
    assert '기대결과 불일치' not in slack


@pytest.mark.parametrize('failed_destination', ['SLACK', 'NOTION'])
@pytest.mark.parametrize('failure', ['http', 'response_lost'])
def test_partial_delivery_failure_stays_separate_from_product_pass(tmp_path, monkeypatch, failed_destination, failure):
    """Transport fakes only: no real send, no automatic retry on uncertain receipt."""
    run_dir, run_id = _write_agent4_inputs(tmp_path)
    args = SimpleNamespace(run_id=run_id, runs_root=str(tmp_path/'runs'))
    assert pipeline.run_agent4(args) == 0
    before = (run_dir/'final_report.json').read_bytes()
    preview = (run_dir/'external_reporting.json').read_bytes()
    monkeypatch.setenv('SLACK_WEBHOOK_URL', 'https://hooks.slack.com/services/test-only')
    monkeypatch.setenv('NOTION_API_KEY', 'test-only-not-a-secret')
    monkeypatch.setenv('NOTION_DATA_SOURCE_ID', 'test-source')
    calls = []
    def fake_http(method, url, payload=None, **kwargs):
        dest = 'SLACK' if 'hooks.slack.com' in url else 'NOTION'
        calls.append((dest, method, url))
        if dest == failed_destination:
            if failure == 'response_lost':
                raise TimeoutError('Response lost; acceptance cannot be inferred')
            return 503, {}
        if url.endswith('/query'):
            return 200, {'results': []}
        if '/children' in url and method == 'GET':
            return 200, {'results': [], 'has_more': False}
        return 200, {'id': 'test-page'}
    monkeypatch.setattr(pipeline_reporting, '_http_json_request', fake_http)
    assert pipeline.run_external_reporting(SimpleNamespace(**vars(args), send=True)) == 3
    attempts = list((run_dir/'external_reporting_attempts').iterdir())
    assert len(attempts) == 1
    delivery = json.loads((attempts[0]/'external_reporting.json').read_text(encoding='utf-8'))
    for dest in ['SLACK', 'NOTION']:
        assert delivery[dest.lower()]['status'] == ('FAILED' if dest == failed_destination else 'SENT')
    assert len([call for call in calls if call[0] == failed_destination]) == 1
    assert (run_dir/'final_report.json').read_bytes() == before
    assert (run_dir/'external_reporting.json').read_bytes() == preview
    stage = pipeline_ui.summarize_run(tmp_path/'runs', run_id)['stages']['agent4']
    assert f"Slack: {delivery['slack']['status']} / Notion: {delivery['notion']['status']}" in stage['details']


@pytest.mark.parametrize("status", ["PASSED", "ASSERTION_FAILED", "NOT_EXECUTED"])
def test_slack_readable_terms_only_change_display(tmp_path, monkeypatch, status):
    import qa_pipeline_reporting as reporting
    run, run_id = _write_agent4_inputs(tmp_path)
    assert pipeline.run_agent4(SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))) == 0
    report = pipeline.FinalReport.model_validate_json((run / "final_report.json").read_text(encoding="utf-8"))
    row = {"source": "신규·수정 후보", "tc_id": "TC-CAND-001",
           "title": "OPERATION에서 STOP으로 변경", "status": status,
           "expected_results": ["적용 직후 내부 status는 STOP이다.",
                                "STOP으로 변경되지 않아야 한다. 24°C 유지.",
                                "CUSTOM_STOP 및 STOPPED는 원문 유지"],
           "evidence_files": []}
    before = json.dumps(row, ensure_ascii=False)
    monkeypatch.setattr(reporting, "build_run_test_rows", lambda _: [row])
    text = json.dumps(reporting._slack_report_payload(report, run), ensure_ascii=False)
    assert "운전에서 정지로 변경" in text
    assert "내부 전원 상태는 정지이다." in text
    assert "정지로 변경되지 않아야 한다. 24°C 유지." in text
    assert "CUSTOM_STOP 및 STOPPED는 원문 유지" in text
    assert ("위 기준 모두 통과" in text) == (status == "PASSED")
    assert "복원·확인 기록 있음" not in text
    assert json.dumps(row, ensure_ascii=False) == before


@pytest.mark.parametrize("count", [2, 5, 6, 12, 40])
def test_slack_report_shows_every_tc_and_puts_problems_first(tmp_path, monkeypatch, count):
    """With one or two TCs nothing was lost; from the ninth on, a failed TC used to disappear."""
    run, run_id = _write_agent4_inputs(tmp_path)
    assert pipeline.run_agent4(SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))) == 0
    report = pipeline.FinalReport.model_validate_json((run / "final_report.json").read_text(encoding="utf-8"))
    rows = [{"source": "신규·수정 후보", "tc_id": f"TC-CAND-{i:03d}", "title": f"규칙 {i} 확인 " + "가" * 60,
             "status": "ASSERTION_FAILED" if i == count else "PASSED", "evidence_files": [],
             "expected_results": [f"기준 {i}-{n} " + "나" * 80 for n in range(3)]} for i in range(1, count + 1)]
    monkeypatch.setattr(pipeline_reporting, "build_run_test_rows", lambda _: rows)
    blocks = pipeline_reporting._slack_report_payload(report, run)["blocks"]
    results = "\n".join(b["text"]["text"] for b in blocks if b.get("text", {}).get("text", "").startswith("*확인 결과"))
    assert all(f"TC-CAND-{i:03d} · " in results for i in range(1, count + 1))
    assert results.index(f"TC-CAND-{count:03d} · ❌ 기대결과 불일치") < results.index("✅ 통과")
    assert f"기준 {count}-2" in results  # the failed TC keeps its criteria
    assert len(blocks) <= 50 and all(len(b.get("text", {}).get("text", "")) <= 3000 for b in blocks)


@pytest.mark.parametrize("failed", [False, True])
def test_readable_slack_report_preserves_verdict_and_does_not_invent_restore(tmp_path, failed):
    run, run_id = _write_agent4_inputs(tmp_path, candidate_status=(
        pipeline.NeutralExecutionStatus.ASSERTION_FAILED if failed else pipeline.NeutralExecutionStatus.PASSED))
    assert pipeline.run_agent4(SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))) == 0
    payload = pipeline._read_json_payload(run / "slack_payload.json")
    text = json.dumps(payload, ensure_ascii=False)
    assert all(label in text for label in ("시험 내용", "확인 결과", "실행 요약", "다음 단계"))
    assert "원래 상태 복원·확인 기록 있음" not in text
    assert ("결과 검토 필요" if failed else "이번 시험 통과") in text
    assert "공식 승인이나 제품 전체 출시 판정이 아닙니다" in text
    assert len(payload["blocks"]) < 50
    assert all(len(b.get("text", {}).get("text", "")) <= 3000 for b in payload["blocks"])


@pytest.mark.parametrize("damaged", [False, True])
def test_human_review_uses_same_approved_snapshot_details_as_ui(tmp_path, damaged):
    run, run_id = _write_agent4_inputs(tmp_path, candidate_status=pipeline.NeutralExecutionStatus.ASSERTION_FAILED)
    assert pipeline.run_agent4(SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))) == 0
    _, snapshot = pipeline.load_approved_regression_catalog(REPO_ROOT / "approved_assets")
    entry = snapshot["approved_assets"][0]
    case = json.loads(entry["test_case_json"])["test_case"]
    if damaged:
        entry["test_case_json"] += " "
    _write_json(run / "approved_regression_catalog.json", snapshot)
    bundle = pipeline.ValidationExecutionBundle.model_validate_json((run / "validation_execution.json").read_text(encoding="utf-8"))
    report = pipeline.FinalReport.model_validate_json((run / "final_report.json").read_text(encoding="utf-8"))
    report.findings[0].test_id = entry["tc_id"]
    bundle.regression_results.append(bundle.candidate_result.model_copy(update={"test_id": entry["tc_id"], "source": pipeline.ExecutionSource.EXISTING_REGRESSION}))
    _write_json(run / "validation_execution.json", bundle.model_dump(mode="json", by_alias=True))
    design = pipeline.Agent2TestDesign.model_validate_json((run / "agent2_test_design.json").read_text(encoding="utf-8"))
    text = pipeline_reporting._human_review_markdown(run, bundle, report, design)
    row = next(r for r in pipeline_reporting.build_run_test_rows(run) if r["tc_id"] == entry["tc_id"])
    if damaged:
        assert row["steps"] == []
        assert case["steps"][0] not in text
    else:
        assert row["steps"] == case["steps"]
        assert case["title"] in text
        assert all(line in text for key in ("steps", "preconditions", "restore_steps") for line in case[key])
        assert all(er["statement"] in text for er in case["expected_results"])


def test_zero_findings_does_not_mean_no_human_approval(tmp_path):
    run, run_id = _write_agent4_inputs(tmp_path)
    assert pipeline.run_agent4(SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))) == 0
    text = (run / "사람_최종_검토.md").read_text(encoding="utf-8")
    assert "| 실행 결과 검토 항목 | 0건 |" in text
    assert "SRS 개정·TC 등록 승인이나 정보 부족이 모두 해결됐다는 뜻은 아닙니다" in text
    assert "현재 등록 상태는 승인 화면에서 확인" in text
    assert "사람이 판단할 항목" not in text


@pytest.mark.parametrize("mutation", ["single_only", "list_only", "equal", "status", "hash", "id", "multiple_conflict"])
def test_candidate_result_alias_never_overwrites_conflicting_evidence(tmp_path, mutation):
    run, _ = _write_agent4_inputs(tmp_path)
    data = json.loads((run / "validation_execution.json").read_text(encoding="utf-8"))
    if mutation == "single_only": data["candidate_results"] = []
    elif mutation == "list_only": data["candidate_result"] = None
    elif mutation == "status": data["candidate_results"][0]["status"] = "ASSERTION_FAILED"
    elif mutation == "hash": data["candidate_results"][0]["test_sha256"] = "f" * 64
    elif mutation == "id": data["candidate_results"][0]["test_id"] = "TC-CAND-999"
    elif mutation == "multiple_conflict":
        data["candidate_results"].append(dict(data["candidate_results"][0]))
        data["candidate_results"][0]["status"] = "ASSERTION_FAILED"
    if mutation in {"status", "hash", "id", "multiple_conflict"}:
        with pytest.raises(ValueError, match="candidate_result"):
            pipeline.ValidationExecutionBundle.model_validate(data)
    else:
        result = pipeline.ValidationExecutionBundle.model_validate(data)
        assert result.candidate_result == result.candidate_results[0]


@pytest.mark.parametrize('outcome,status,exit_code', [
    ('PASS', 'PASSED', 0), ('PRODUCT_MISMATCH_CANDIDATE', 'ASSERTION_FAILED', 1),
    ('AUTOMATION_ERROR', 'EXECUTION_ERROR', 1), ('ENVIRONMENT_ERROR', 'EXECUTION_ERROR', 1),
    ('TIMEOUT', 'TIMEOUT', None), ('PYTEST_SKIPPED', 'SKIPPED', 0),
])
def test_report_status_contract_accepts_valid_and_rejects_wrong_exit(tmp_path, outcome, status, exit_code):
    run, _ = _write_agent4_inputs(tmp_path)
    bundle = pipeline.ValidationExecutionBundle.model_validate_json((run / 'validation_execution.json').read_text(encoding='utf-8'))
    result = bundle.candidate_results[0].model_copy(update={
        'source_outcome': outcome, 'status': pipeline.NeutralExecutionStatus(status), 'exit_code': exit_code})
    assert not pipeline._agent4_status_contract_issues([result])
    result.exit_code = 0 if exit_code != 0 else 1
    assert pipeline._agent4_status_contract_issues([result])
    result.source_outcome = 'UNKNOWN'
    assert pipeline._agent4_status_contract_issues([result])


@pytest.mark.parametrize('mutation,expected', [
    ('empty', '설명할 증거'), ('missing_hash', 'SHA-256 목록'),
    ('stdout', 'stdout 또는 stderr'), ('parent', '폴더 밖'),
])
def test_report_evidence_failure_branches_are_not_dead(tmp_path, mutation, expected):
    run, _ = _write_agent4_inputs(tmp_path)
    bundle = pipeline.ValidationExecutionBundle.model_validate_json((run / 'validation_execution.json').read_text(encoding='utf-8'))
    result = bundle.candidate_results[0].model_copy(deep=True)
    if mutation == 'empty':
        result.status = pipeline.NeutralExecutionStatus.EXECUTION_ERROR
        result.evidence_files = []
        result.evidence_sha256 = {}
    elif mutation == 'missing_hash': result.evidence_sha256 = {}
    elif mutation == 'stdout': result.stdout_file = 'not-in-evidence.txt'
    else: result.evidence_files.append('../outside.txt')
    assert any(expected in issue for issue in pipeline._agent4_evidence_issues(run, [result]))


@pytest.mark.parametrize('mutation', ['baseline', 'container', 'entry', 'duplicate', 'unselected', 'hash'])
def test_regression_source_chain_rejects_corrupted_records(tmp_path, mutation):
    run, _ = _write_agent4_inputs(tmp_path)
    bundle = pipeline.ValidationExecutionBundle.model_validate_json((run / 'validation_execution.json').read_text(encoding='utf-8'))
    manifest = pipeline._read_json_payload(run / 'validation_manifest.json')
    assert pipeline._agent4_regression_source_chain_matches(run, bundle, manifest)
    if mutation == 'baseline': manifest['baseline_test_sha256'] = None
    elif mutation == 'container': manifest['approved_regression_assets'] = 'not-a-list'
    elif mutation == 'entry': manifest['approved_regression_assets'] = [None]
    elif mutation == 'duplicate': manifest['approved_regression_assets'] = [{'tc_id': 'TC-V2-001'}] * 2
    elif mutation == 'unselected': manifest['approved_regression_assets'] = [{'tc_id': 'TC-V2-999'}]
    else: bundle.regression_results[0].test_sha256 = '0' * 64
    assert pipeline._agent4_regression_source_chain_matches(run, bundle, manifest) is False

@pytest.mark.parametrize("status,label", [
    ("RESTORED", "시험 전 상태로 복원·비교 완료"), ("UNCHANGED", "상태 유지 확인"),
    ("NOT_REQUIRED", "조회 TC"), ("NOT_STARTED", "상태 변경 동작 전 중단"),
    ("FAILED", "해당 실행 환경 사용 종료"),
])
def test_verified_restoration_status_reaches_human_review(tmp_path, status, label):
    run_dir, _ = _write_agent4_inputs(tmp_path, candidate_stdout="RESTORE_STATUS: " + status + "\n")
    bundle = pipeline.ValidationExecutionBundle.model_validate_json((run_dir / "validation_execution.json").read_text(encoding="utf-8"))
    result = bundle.candidate_results[0]
    assert label in pipeline._human_review_observation(run_dir, result)
    if status == "FAILED":
        finding = pipeline._agent4_finding_for_result(result, 1,
            failure_observations=pipeline._execution_failure_observations(run_dir, result))
        assert finding.category == pipeline.Agent4FindingCategory.AUTOMATION_EXECUTION_ISSUE
    (run_dir / result.stdout_file).write_text("RESTORE_STATUS: RESTORED\nforged", encoding="utf-8")
    assert "복원 결과:" not in pipeline._human_review_observation(run_dir, result)


def test_notion_detail_preserves_saved_steps_results_and_restore(tmp_path):
    run_dir, run_id = _write_agent4_inputs(tmp_path)
    design = detailed_boundary_design()
    tc = design.test_cases[0].model_copy(update={"tc_id": "TC-CAND-003"})
    tc.restore_required = True
    tc.restore_steps = [
        "시험 뒤 대상 장비의 설정 온도를 초기값 18°C로 복원하고 적용한다.",
        "복원 후 내부 온도가 초기값 18°C로 돌아왔는지 확인한다.",
    ]
    _write_json(run_dir / "agent2_test_design.json", {"test_cases": [tc.model_dump(mode="json")]})
    _write_json(run_dir / "agent2_manifest.json", {})  # Renderer unit test, not verified CLI input.
    rows = pipeline_reporting.build_run_test_rows(run_dir)
    row = next(item for item in rows if item["tc_id"] == tc.tc_id)
    assert row["expected_result_details"][0]["result_id"] == tc.expected_results[0].result_id
    bundle = pipeline.ValidationExecutionBundle.model_validate_json((run_dir / "validation_execution.json").read_text(encoding="utf-8"))
    # Record rendering is separate from the CLI's upstream integrity gate.
    report = SimpleNamespace(findings=[], automation_exclusions=[], run_id=run_id, recommendation=pipeline.FinalRecommendation.HUMAN_REVIEW,
                             model_dump=lambda **kwargs: {})
    records = pipeline_reporting._notion_report_records(bundle, report, run_dir)
    record = next(item for item in records if item["tc_id"] == tc.tc_id)
    assert record["tc_detail"]["steps"] == tc.steps
    assert record["tc_detail"]["restore_steps"] == tc.restore_steps
    assert record["tc_detail"]["expected_result_details"] == row["expected_result_details"]
    assert len(records) == 3  # No independent publication of all Agent 2 drafts.
    blocks = pipeline_reporting._notion_tc_blocks(record)
    text = "\n".join(pipeline_reporting._notion_block_text(block) for block in blocks)
    assert "3-1." in text and "3-2." in text
    assert all(er.statement in text for er in tc.expected_results)
    assert all(step in text for step in tc.steps + tc.restore_steps)
    assert "공식 등록 승인" in text


def test_notion_detail_does_not_guess_legacy_or_ambiguous_timing():
    record = {"tc_detail": {"steps": ["적용", "적용"], "expected_result_details": [
        {"statement": "상태 확인", "verify_after_step": "적용"},
        {"statement": "과거 기대결과", "verify_after_step": None},
    ]}}
    text = "\n".join(pipeline_reporting._notion_block_text(block)
                     for block in pipeline_reporting._notion_tc_blocks(record))
    assert "단계 연결이 확인되지 않은 기대결과" in text
    assert "상태 확인" in text and "과거 기대결과" in text
    assert "1-1." not in text and "2-1." not in text
    assert "복원 절차가 기록되어 있지 않습니다" in text


def test_notion_detail_preserves_long_text_and_resumes_parts_without_duplicates(monkeypatch):
    long_text = "긴 기대결과😀" * 13000
    blocks = pipeline_reporting._notion_tc_blocks({"tc_detail": {"expected_results": [long_text]}})
    assert long_text in "".join(pipeline_reporting._notion_block_text(block) for block in blocks)
    assert all(len(pipeline_reporting._notion_block_text(block).encode("utf-16-le")) // 2 <= 1800 for block in blocks)
    children = {"page": [{"id": "human", "type": "paragraph", "paragraph": {
        "rich_text": [{"text": {"content": "사람 메모"}}]}}]}
    writes, gets = [], []
    fail_second = [True]

    def fake_http(method, url, payload, **kwargs):
        block_id = url.split("/blocks/")[1].split("/")[0]
        if method == "GET":
            assert payload is None
            gets.append(url)
            # Exercise pagination of page content, including unrelated human blocks.
            if block_id == "page" and "start_cursor" not in url:
                return 200, {"results": children[block_id][:1], "has_more": True, "next_cursor": "cursor 1"}
            result = children[block_id][1:] if block_id == "page" else children[block_id]
            return 200, {"results": result, "has_more": False}
        assert method == "PATCH" and block_id == "page"
        assert len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) < 400_000
        block = payload["children"][0]
        assert len(block["toggle"]["children"]) <= 40
        block_id = f"toggle-{len(writes)}"
        saved = {**block, "id": block_id, "has_children": True}
        children["page"].append(saved)
        children[block_id] = json.loads(json.dumps(block["toggle"]["children"]))
        writes.append(payload)
        if len(writes) == 2 and fail_second[0]:
            fail_second[0] = False
            raise TimeoutError("saved, but response unavailable")
        return 200, {}

    monkeypatch.setattr(pipeline_reporting, "_http_json_request", fake_http)
    with pytest.raises(TimeoutError):
        pipeline_reporting._sync_notion_tc_detail("page", blocks, {})
    pipeline_reporting._sync_notion_tc_detail("page", blocks, {})
    count = len(writes)
    pipeline_reporting._sync_notion_tc_detail("page", blocks, {})
    assert len(writes) == count > 1
    assert any("start_cursor=cursor+1" in url for url in gets)
    assert pipeline_reporting._notion_block_text(children["page"][0]) == "사람 메모"
    # A human edit inside an owned snapshot is preserved, not overwritten.
    children["toggle-0"][0]["paragraph"]["rich_text"][0]["text"]["content"] = "수동 수정"
    with pytest.raises(ValueError, match="편집"):
        pipeline_reporting._sync_notion_tc_detail("page", blocks, {})
    assert len(writes) == count


@pytest.mark.parametrize("body_status", [200, 403])
def test_notion_detail_upsert_counts_only_completed_bodies(monkeypatch, body_status):
    monkeypatch.setenv("NOTION_API_KEY", "test-only-not-a-secret")
    monkeypatch.setenv("NOTION_DATA_SOURCE_ID", "test-data-source")
    calls = []
    def fake_http(method, url, payload, **kwargs):
        calls.append((method, url, payload))
        if url.endswith("/query"):
            return 200, {"results": []}
        if method == "GET":
            return 200, {"results": [], "has_more": False}
        if "/blocks/" in url:
            return body_status, {}
        return 200, {"id": "page-new"}
    monkeypatch.setattr(pipeline_reporting, "_http_json_request", fake_http)
    record = {"run_id": "RUN-A", "tc_id": "TC-CAND-001", "result": "PASSED",
              "finding_category": "NONE", "recommendation": "HUMAN_REVIEW", "tc_detail": {}}
    result = pipeline_reporting._upsert_notion_reports([record])
    assert result.status == (pipeline.ExternalDeliveryStatus.SENT if body_status == 200 else pipeline.ExternalDeliveryStatus.FAILED)
    assert result.item_count == (1 if body_status == 200 else 0)
    assert any("/blocks/page-new/children" in url for _, url, _ in calls)


def test_notion_get_does_not_send_json_body(monkeypatch):
    requests = []
    class Response:
        status = 200
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self):
            return b'{}'
    def fake_open(request, timeout):
        requests.append(request)
        return Response()
    monkeypatch.setattr(pipeline_reporting.urllib.request, "urlopen", fake_open)
    assert pipeline_reporting._http_json_request("GET", "https://api.notion.com/v1/blocks/test/children", None) == (200, {})
    assert requests[0].data is None


def test_report_omits_unverified_legacy_design_from_notion_detail(tmp_path):
    run_dir, run_id = _write_agent4_inputs(tmp_path)
    args = SimpleNamespace(run_id=run_id, runs_root=str(run_dir.parent), send=False)
    assert pipeline.run_agent4(args) == 0
    payload = json.loads((run_dir / "notion_payload.json").read_text(encoding="utf-8"))
    assert all(record["tc_detail"] == {} for record in payload["records"])
    # An unknown manifest cannot opt a report into trusted detailed publication.
    _write_json(run_dir / "agent2_manifest.json", {})
    assert pipeline.run_external_reporting(args) == 2


def test_agent4_reports_precondition_failure_as_unexecuted_product_test(tmp_path):
    run_dir, run_id = _write_agent4_inputs(tmp_path,
        candidate_status=pipeline.NeutralExecutionStatus.EXECUTION_ERROR,
        candidate_stdout="E AssertionError: PRECONDITION_NOT_MET: check 1 expected=False actual=True\n")
    assert pipeline.run_agent4(SimpleNamespace(run_id=run_id, runs_root=str(run_dir.parent))) == 0
    report = pipeline.FinalReport.model_validate_json((run_dir / "final_report.json").read_text(encoding="utf-8"))
    assert report.recommendation == pipeline.FinalRecommendation.HOLD
    assert any("사전조건" in finding.rationale for finding in report.findings)
    assert all(finding.category != pipeline.Agent4FindingCategory.PRODUCT_MISMATCH_CANDIDATE for finding in report.findings)
    assert "사전조건 불충족·본 시험 미실행" in (run_dir / "사람_최종_검토.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("changed_file", ["validation_execution.json", "final_report.json"])
def test_report_consumers_reject_changed_sources(tmp_path, changed_file):
    run_dir, run_id = _write_agent4_inputs(tmp_path)
    args = SimpleNamespace(run_id=run_id, runs_root=str(run_dir.parent), send=False)
    assert pipeline.run_agent4(args) == 0
    payload = json.loads((run_dir / changed_file).read_text(encoding="utf-8"))
    if changed_file == "final_report.json":
        payload["total_results"] += 1
    else:
        payload["created_at"] = "2026-09-12T12:00:00Z"
    _write_json(run_dir / changed_file, payload)
    assert pipeline.run_external_reporting(args) == 2
    with pytest.raises(ValueError):
        pipeline.run_human_review_document(args)


def test_notion_preserves_separate_runs_and_retries_same_tc_without_reclassification(monkeypatch) -> None:
    monkeypatch.setenv("NOTION_API_KEY", "test-only-not-a-secret")
    monkeypatch.setenv("NOTION_DATA_SOURCE_ID", "test-data-source")
    pages, writes, queries = {}, [], []

    def fake_http(method, url, payload, **kwargs):
        if url.endswith("/query"):
            key = payload["filter"]["title"]["equals"]
            queries.append(key)
            return 200, {"results": [{"id": pages[key]}] if key in pages else []}
        key = payload["properties"]["TC-ID"]["title"][0]["text"]["content"]
        pages.setdefault(key, f"page-{len(pages) + 1}")
        writes.append((method, payload["properties"]))
        return 200, {"id": pages[key]}

    monkeypatch.setattr(pipeline_reporting, "_http_json_request", fake_http)
    record = {
        "run_id": "RUN-A", "tc_id": "TC-CAND-001", "result": "ASSERTION_FAILED",
        "finding_category": "PRODUCT_MISMATCH_CANDIDATE", "recommendation": "HUMAN_REVIEW",
        "test_category": "해피패스", "title": "정상 표시 검증", "priority": "미지정",
    }
    for run_id in ("RUN-A", "RUN-B", "RUN-A"):
        result = pipeline_reporting._upsert_notion_reports([{**record, "run_id": run_id}])
        assert result.status == pipeline.ExternalDeliveryStatus.SENT
    assert queries == ["RUN-A:TC-CAND-001", "RUN-B:TC-CAND-001", "RUN-A:TC-CAND-001"]
    assert [method for method, _ in writes] == ["POST", "POST", "PATCH"]
    assert len(pages) == 2
    assert all(props["구분"]["select"]["name"] == "해피패스" for _, props in writes)
    assert all("우선 순위" not in props for _, props in writes)


def test_agent4_writes_consistent_pass_report_without_rerunning_tests(tmp_path: Path) -> None:
    run_dir, run_id = _write_agent4_inputs(
        tmp_path,
        excluded_scope=["정확한 차단 안내 문구"],
        excluded_information_gaps=["정확한 안내 문구가 정의되지 않음"],
    )

    assert pipeline.run_agent4(
        SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))
    ) == 0

    analysis = pipeline.Agent4Analysis.model_validate_json(
        (run_dir / "agent4_analysis.json").read_text(encoding="utf-8")
    )
    checkpoint = pipeline.Checkpoint4Result.model_validate_json(
        (run_dir / "checkpoint4.json").read_text(encoding="utf-8")
    )
    report = pipeline.FinalReport.model_validate_json(
        (run_dir / "final_report.json").read_text(encoding="utf-8")
    )
    delivery = pipeline.ExternalReportingResult.model_validate_json(
        (run_dir / "external_reporting.json").read_text(encoding="utf-8")
    )
    assert checkpoint.status == pipeline.CheckStatus.PASS
    assert analysis.total_results == 3
    assert analysis.status_counts[pipeline.NeutralExecutionStatus.PASSED] == 3
    assert analysis.product_result_count == 2
    assert analysis.environment_result_count == 1
    assert analysis.pipeline_fixture_result_count == 0
    assert analysis.findings == []
    assert analysis.excluded_scope == ["정확한 차단 안내 문구"]
    assert analysis.excluded_information_gaps == ["정확한 안내 문구가 정의되지 않음"]
    assert report.recommendation == pipeline.FinalRecommendation.HUMAN_REVIEW
    assert report.total_results == analysis.total_results
    assert report.status_counts == analysis.status_counts
    assert report.product_result_count == 2
    assert report.environment_result_count == 1
    assert report.pipeline_fixture_result_count == 0
    assert report.excluded_scope == analysis.excluded_scope
    assert report.excluded_information_gaps == analysis.excluded_information_gaps
    assert delivery.mode == "DRY_RUN"
    assert delivery.allowed is True
    assert delivery.slack.status == pipeline.ExternalDeliveryStatus.PREVIEW
    assert delivery.notion.status == pipeline.ExternalDeliveryStatus.PREVIEW
    assert delivery.notion.item_count == 3
    assert (run_dir / "slack_payload.json").is_file()
    assert (run_dir / "notion_payload.json").is_file()
    raw_analysis = json.loads((run_dir / "agent4_analysis.json").read_text(encoding="utf-8"))
    raw_report = json.loads((run_dir / "final_report.json").read_text(encoding="utf-8"))
    assert "검토_항목" in raw_analysis
    assert "최종_확인_사항" in raw_analysis
    assert "제외_범위" in raw_analysis
    assert "제외된_정보_부족" in raw_analysis
    assert "검토_항목" in raw_report
    assert "최종_확인_사항" in raw_report
    assert "제외_범위" in raw_report
    assert "제외된_정보_부족" in raw_report

def test_agent4_accepts_approved_regression_automation_hash(tmp_path: Path) -> None:
    run_dir, run_id = _write_agent4_inputs(tmp_path)
    execution_file = run_dir / "validation_execution.json"
    bundle = pipeline.ValidationExecutionBundle.model_validate_json(
        execution_file.read_text(encoding="utf-8")
    )
    approved_hash = "a" * 64
    approved_result = bundle.regression_results[0].model_copy(
        update={
            "test_id": "TC-V2-001",
            "test_file": "automation/test_tc_v2_001.py",
            "test_sha256": approved_hash,
        }
    )
    bundle = bundle.model_copy(
        update={
            "selected_regression_ids": ["TC-V2-001"],
            "regression_results": [approved_result],
        }
    )
    _write_json(execution_file, bundle.model_dump(mode="json"))

    catalog_file = run_dir / "approved_regression_catalog.json"
    _write_json(
        catalog_file,
        {
            "contract_version": "1.0",
            "approved_assets": [
                {
                    "tc_id": "TC-V2-001",
                    "test_function": "test_tc_v2_001",
                    "requirement_ids": ["REQ-FAN-001"],
                    "covered_behaviors": ["승인된 풍량 변경 검증"],
                    "source": "APPROVED",
                    "test_case_file": "test_cases/TC-V2-001.json",
                    "test_case_sha256": "b" * 64,
                    "automation_file": "automation/test_tc_v2_001.py",
                    "automation_sha256": approved_hash,
                }
            ],
        },
    )
    manifest_file = run_dir / "validation_manifest.json"
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    manifest.update(
        {
            "approved_regression_catalog_sha256": _sha256_file(catalog_file),
            "approved_regression_assets": [
                {
                    "tc_id": "TC-V2-001",
                    "automation_file": "automation/test_tc_v2_001.py",
                    "automation_sha256": approved_hash,
                }
            ],
            "validation_execution_sha256": _sha256_file(execution_file),
        }
    )
    _write_json(manifest_file, manifest)

    assert pipeline.run_agent4(
        SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))
    ) == 0
    checkpoint = pipeline.Checkpoint4Result.model_validate_json(
        (run_dir / "checkpoint4.json").read_text(encoding="utf-8")
    )
    assert checkpoint.status == pipeline.CheckStatus.PASS
    assert checkpoint.checks[1].status == pipeline.CheckStatus.PASS

def test_agent4_rejects_approved_regression_without_catalog_hash(tmp_path: Path) -> None:
    run_dir, _ = _write_agent4_inputs(tmp_path)
    execution_file = run_dir / "validation_execution.json"
    bundle = pipeline.ValidationExecutionBundle.model_validate_json(
        execution_file.read_text(encoding="utf-8")
    )
    approved_hash = "a" * 64
    approved_result = bundle.regression_results[0].model_copy(
        update={
            "test_id": "TC-V2-001",
            "test_file": "automation/test_tc_v2_001.py",
            "test_sha256": approved_hash,
        }
    )
    bundle = bundle.model_copy(
        update={
            "selected_regression_ids": ["TC-V2-001"],
            "regression_results": [approved_result],
        }
    )
    manifest = json.loads(
        (run_dir / "validation_manifest.json").read_text(encoding="utf-8")
    )
    manifest["approved_regression_assets"] = [
        {
            "tc_id": "TC-V2-001",
            "automation_file": "automation/test_tc_v2_001.py",
            "automation_sha256": approved_hash,
        }
    ]

    assert (
        pipeline._agent4_regression_source_chain_matches(run_dir, bundle, manifest)
        is False
    )

def test_agent4_send_delivers_only_after_cp4_pass(
    tmp_path: Path, monkeypatch
) -> None:
    run_dir, run_id = _write_agent4_inputs(tmp_path)
    monkeypatch.setattr(
        pipeline_reporting,
        "_send_slack_report",
        lambda _payload: pipeline.ExternalDestinationResult(
            destination="SLACK",
            status=pipeline.ExternalDeliveryStatus.SENT,
            item_count=1,
            detail="sent",
        ),
    )
    monkeypatch.setattr(
        pipeline_reporting,
        "_upsert_notion_reports",
        lambda records: pipeline.ExternalDestinationResult(
            destination="NOTION",
            status=pipeline.ExternalDeliveryStatus.SENT,
            item_count=len(records),
            detail="upserted",
        ),
    )

    assert pipeline.run_agent4(
        SimpleNamespace(
            run_id=run_id,
            runs_root=str(tmp_path / "runs"),
            send=True,
        )
    ) == 0

    delivery = pipeline.ExternalReportingResult.model_validate_json(
        (run_dir / "external_reporting.json").read_text(encoding="utf-8")
    )
    assert delivery.mode == "SEND"
    assert delivery.slack.status == pipeline.ExternalDeliveryStatus.SENT
    assert delivery.notion.status == pipeline.ExternalDeliveryStatus.SENT
    assert delivery.notion.item_count == 3

def test_external_reporting_send_after_preview_preserves_first_evidence(
    tmp_path: Path, monkeypatch
) -> None:
    run_dir, run_id = _write_agent4_inputs(tmp_path)
    assert pipeline.run_agent4(
        SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))
    ) == 0
    first_report = run_dir / "external_reporting.json"
    first_bytes = first_report.read_bytes()
    first_hash = _sha256_file(first_report)
    monkeypatch.setattr(
        pipeline_reporting,
        "_send_slack_report",
        lambda _payload: pipeline.ExternalDestinationResult(
            destination="SLACK",
            status=pipeline.ExternalDeliveryStatus.SENT,
            item_count=1,
            detail="sent",
        ),
    )
    monkeypatch.setattr(
        pipeline_reporting,
        "_upsert_notion_reports",
        lambda records: pipeline.ExternalDestinationResult(
            destination="NOTION",
            status=pipeline.ExternalDeliveryStatus.SENT,
            item_count=len(records),
            detail="upserted",
        ),
    )

    assert pipeline.run_external_reporting(
        SimpleNamespace(
            run_id=run_id,
            runs_root=str(tmp_path / "runs"),
            send=True,
        )
    ) == 0

    assert first_report.read_bytes() == first_bytes
    attempts = list((run_dir / "external_reporting_attempts").iterdir())
    assert len(attempts) == 1
    sent = pipeline.ExternalReportingResult.model_validate_json(
        (attempts[0] / "external_reporting.json").read_text(encoding="utf-8")
    )
    assert sent.mode == "SEND"
    assert sent.previous_reporting_sha256 == first_hash
    assert sent.slack.status == pipeline.ExternalDeliveryStatus.SENT
    assert sent.notion.status == pipeline.ExternalDeliveryStatus.SENT

def test_agent4_verifies_multiple_agent3_source_artifacts(tmp_path: Path) -> None:
    run_dir = tmp_path / "RUN-20260817-025000-ABCDEF"
    run_dir.mkdir()
    candidate_results = []
    source_artifacts = []
    for tc_id in ("TC-CAND-003", "TC-CAND-004"):
        artifact_dir = run_dir / "agent3_candidates" / tc_id
        candidate_dir = artifact_dir / "candidates"
        candidate_dir.mkdir(parents=True)
        candidate_file = candidate_dir / f"test_{tc_id.lower().replace('-', '_')}.py"
        candidate_file.write_text("def test_candidate():\n    pass\n", encoding="utf-8")
        agent3_manifest = artifact_dir / "agent3_manifest.json"
        agent3_trial = artifact_dir / "agent3_trial.json"
        _write_json(agent3_manifest, {"run_id": run_dir.name, "tc_id": tc_id})
        _write_json(agent3_trial, {"outcome": "PASS"})
        result = _neutral_execution_result(
            tc_id, pipeline.ExecutionSource.NEW_AUTOMATION_CANDIDATE
        ).model_copy(
            update={
                "test_file": candidate_file.relative_to(run_dir).as_posix(),
                "test_sha256": _sha256_file(candidate_file),
            }
        )
        candidate_results.append(result)
        source_artifacts.append(
            {
                "tc_id": tc_id,
                "agent3_manifest_file": agent3_manifest.relative_to(run_dir).as_posix(),
                "agent3_manifest_sha256": _sha256_file(agent3_manifest),
                "agent3_trial_file": agent3_trial.relative_to(run_dir).as_posix(),
                "agent3_trial_sha256": _sha256_file(agent3_trial),
                "candidate_reused": True,
                "validation_candidate_sha256": result.test_sha256,
                "validation_candidate_trial_file": None,
                "validation_candidate_trial_sha256": None,
            }
        )
    summary_file = run_dir / "agent3_run_summary.json"
    _write_json(summary_file, {"run_id": run_dir.name, "status": "PASS"})
    precheck = _neutral_execution_result(
        "TC-ENV-000", pipeline.ExecutionSource.ENVIRONMENT_PRECHECK
    )
    bundle = pipeline.ValidationExecutionBundle(
        run_id=run_dir.name,
        status=pipeline.ValidationStageStatus.COMPLETED,
        candidate_results=candidate_results,
        environment_precheck=precheck,
        selected_regression_ids=[],
        regression_results=[],
        created_at="2026-08-17T00:00:00+00:00",
    )
    manifest = {
        "source_agent3_artifacts": source_artifacts,
        "source_agent3_run_summary_sha256": _sha256_file(summary_file),
    }

    assert pipeline._agent4_new_source_chain_matches(run_dir, bundle, manifest) is True
    valid_hash = source_artifacts[0]["agent3_trial_sha256"]
    source_artifacts[0]["agent3_trial_sha256"] = "f" * 64
    assert pipeline._agent4_new_source_chain_matches(run_dir, bundle, manifest) is False
    source_artifacts[0]["agent3_trial_sha256"] = valid_hash
    summary_file.unlink()
    manifest["source_agent3_run_summary_sha256"] = None
    assert pipeline._agent4_new_source_chain_matches(run_dir, bundle, manifest) is False

    # A single nested candidate is still a summary-based run, not a CLI root run.
    single_bundle = bundle.model_copy(update={"candidate_results": candidate_results[:1]})
    manifest["source_agent3_artifacts"] = source_artifacts[:1]
    assert pipeline._agent4_new_source_chain_matches(run_dir, single_bundle, manifest) is False
    item = source_artifacts[0]
    for name in ("agent3_manifest", "agent3_trial"):
        relative = item[f"{name}_file"]
        (run_dir / f"{name}.json").write_bytes((run_dir / relative).read_bytes())
        item[f"{name}_file"] = f"{name}.json"
        manifest[f"source_{name}_sha256"] = item[f"{name}_sha256"]
    assert pipeline._agent4_new_source_chain_matches(run_dir, single_bundle, manifest) is True
    (run_dir / "agent3_trial.json").write_text("{}", encoding="utf-8")
    assert pipeline._agent4_new_source_chain_matches(run_dir, single_bundle, manifest) is False

def test_agent4_reports_automation_exclusion_without_blocking_executed_results(
    tmp_path: Path,
) -> None:
    exclusion = pipeline.AutomationExclusion(
        tc_id="TC-CAND-009",
        candidate_status=pipeline.AutomationCandidateStatus.AUTOMATION_SUPPORT_EXTENSION_REQUIRED,
        reason="현재 UI 관찰 방법으로 실행할 수 없습니다.",
    )
    run_dir, run_id = _write_agent4_inputs(
        tmp_path, automation_exclusions=[exclusion]
    )

    assert pipeline.run_agent4(
        SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))
    ) == 0
    report = pipeline.FinalReport.model_validate_json(
        (run_dir / "final_report.json").read_text(encoding="utf-8")
    )
    assert report.recommendation == pipeline.FinalRecommendation.HUMAN_REVIEW
    assert report.findings == []
    assert report.automation_exclusions == [exclusion]
    assert "미확인 항목 있음" in (run_dir / "사람_최종_검토.md").read_text(encoding="utf-8")
    raw_report = json.loads((run_dir / "final_report.json").read_text(encoding="utf-8"))
    assert "자동화_제외_TC" in raw_report

def test_agent4_reports_all_excluded_candidates_for_human_review(
    tmp_path: Path,
) -> None:
    exclusion = pipeline.AutomationExclusion(
        tc_id="TC-CAND-009",
        candidate_status=pipeline.AutomationCandidateStatus.NOT_AUTOMATABLE,
        reason="현재 화면에서 필요한 관찰값을 확인할 수 없습니다.",
    )
    run_dir, run_id = _write_agent4_inputs(
        tmp_path,
        include_candidate=False,
        automation_exclusions=[exclusion],
    )

    assert pipeline.run_agent4(
        SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))
    ) == 0
    report = pipeline.FinalReport.model_validate_json(
        (run_dir / "final_report.json").read_text(encoding="utf-8")
    )

    assert report.recommendation == pipeline.FinalRecommendation.HUMAN_REVIEW
    assert report.automation_exclusions == [exclusion]
    assert report.total_results == 2

@pytest.mark.parametrize("fixture_only", [False, True])
def test_agent4_environment_only_is_not_product_pass(tmp_path, fixture_only):
    run_dir, run_id = _write_agent4_inputs(tmp_path, include_candidate=False)
    bundle = pipeline._read_json_payload(run_dir / "validation_execution.json")
    if fixture_only:
        bundle["regression_results"][0]["test_id"] = "TC-PIPE-001"
        bundle["selected_regression_ids"] = ["TC-PIPE-001"]
    else:
        bundle.update(selected_regression_ids=[], regression_results=[])
    _write_json(run_dir / "validation_execution.json", bundle)
    manifest = pipeline._read_json_payload(run_dir / "validation_manifest.json")
    manifest["validation_execution_sha256"] = _sha256_file(run_dir / "validation_execution.json")
    _write_json(run_dir / "validation_manifest.json", manifest)
    assert pipeline.run_agent4(SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))) == 0
    report = pipeline.FinalReport.model_validate_json((run_dir / "final_report.json").read_text(encoding="utf-8"))
    assert report.product_result_count == 0 and report.environment_result_count == 1
    assert report.recommendation == pipeline.FinalRecommendation.HOLD
    assert "제품 시험 결과 없음" in pipeline_reporting.verification_scope_summary(report.model_dump(mode="json"))
    for name in ("slack_payload.json", "notion_payload.json", "사람_최종_검토.md"):
        assert "제품 시험 결과 없음" in (run_dir / name).read_text(encoding="utf-8")
    assert any(f.category == pipeline.Agent4FindingCategory.INSUFFICIENT_EVIDENCE for f in report.findings)


@pytest.mark.parametrize("count,recommendation,expected", [
    (0, "HOLD", "제품 시험 결과 없음"), (2, "HOLD", "보류"),
    (2, "HUMAN_REVIEW", "사람 검토 필요"), (2, "PASS", "실행 대상 통과"),
    (None, "PASS", "제품 시험 범위 미확인"), (2, None, "최종 판정 미확인")])
def test_scope_summary_uses_final_recommendation(count, recommendation, expected):
    payload = dict(checkpoint_status="PASS", status_counts={"PASSED": 2})
    if count is not None:
        payload["product_result_count"] = count
    if recommendation is not None:
        payload["recommendation"] = recommendation
    assert expected in pipeline_reporting.verification_scope_summary(payload)


def test_agent4_passes_existing_only_execution_without_new_candidate(
    tmp_path: Path,
) -> None:
    run_dir, run_id = _write_agent4_inputs(tmp_path, include_candidate=False)

    assert pipeline.run_agent4(
        SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))
    ) == 0
    report = pipeline.FinalReport.model_validate_json(
        (run_dir / "final_report.json").read_text(encoding="utf-8")
    )

    assert report.recommendation == pipeline.FinalRecommendation.PASS
    assert report.automation_exclusions == []
    assert report.total_results == 2

def test_agent4_marks_assertion_failure_as_product_mismatch_candidate(tmp_path: Path) -> None:
    run_dir, run_id = _write_agent4_inputs(
        tmp_path, candidate_status=pipeline.NeutralExecutionStatus.ASSERTION_FAILED
    )

    assert pipeline.run_agent4(
        SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))
    ) == 0

    report = pipeline.FinalReport.model_validate_json(
        (run_dir / "final_report.json").read_text(encoding="utf-8")
    )
    assert report.recommendation == pipeline.FinalRecommendation.HUMAN_REVIEW
    assert report.findings[0].category == pipeline.Agent4FindingCategory.PRODUCT_MISMATCH_CANDIDATE
    assert "확정" in report.findings[0].rationale
    review_file = run_dir / "사람_최종_검토.md"
    review_manifest = json.loads(
        (run_dir / "사람_최종_검토_manifest.json").read_text(encoding="utf-8")
    )
    review_text = review_file.read_text(encoding="utf-8")
    assert "# 사람 최종 검토서" in review_text
    assert "제품 동작 불일치 후보" in review_text
    assert "UI remains at 18 degrees." in review_text
    assert "개별 판정이 확인되지 않습니다" in review_text
    assert "불일치가 기록되지 않아 해당 자동 검증은 통과" not in review_text
    assert "요구사항이 맞으며 제품 구현 수정이 필요함" in review_text
    assert "검토자: ____________________" in review_text
    assert "사람이 작성한 문서는 `--refresh`가 덮어쓰지 않습니다" in review_text
    assert review_manifest["document_sha256"] == _sha256_file(review_file)
    assert pipeline.run_human_review_document(
        SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))
    ) == 0

@pytest.mark.parametrize("combined", [False, True])
def test_agent4_reports_restore_failure_without_hiding_product_observation(tmp_path: Path, combined: bool) -> None:
    run_dir, run_id = _write_agent4_inputs(
        tmp_path,
        candidate_status=(pipeline.NeutralExecutionStatus.ASSERTION_FAILED if combined else pipeline.NeutralExecutionStatus.EXECUTION_ERROR),
        candidate_stdout="E   AssertionError: PRODUCT_MISMATCH: ER-005: observed=17 expected=18\n" if combined else "",
        candidate_stderr="RESTORE_MISMATCH: internal state was not restored\n",
    )
    assert pipeline.run_agent4(SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))) == 0
    report = pipeline.FinalReport.model_validate_json((run_dir / "final_report.json").read_text(encoding="utf-8"))
    assert report.checkpoint_status == pipeline.CheckStatus.PASS
    assert report.recommendation == pipeline.FinalRecommendation.HOLD
    assert report.total_results == 3
    assert len(report.findings) == 1  # 같은 TC의 두 관찰을 두 번 실행한 것으로 집계하지 않습니다.
    assert report.findings[0].category == pipeline.Agent4FindingCategory.AUTOMATION_EXECUTION_ISSUE
    assert "복원 실패" in report.findings[0].rationale
    review = (run_dir / "사람_최종_검토.md").read_text(encoding="utf-8")
    assert "복원 실패" in review and "internal state was not restored" in review
    if combined:
        assert "제품 불일치 관찰" in review and "observed=17 expected=18" in review
        assert "제품 기대값 불일치 관찰도 함께 보존" in report.findings[0].rationale
    notion = (run_dir / "notion_payload.json").read_text(encoding="utf-8")
    assert "AUTOMATION_EXECUTION_ISSUE" in notion


def test_agent4_ignores_restore_marker_in_source_code_and_unverified_logs(tmp_path: Path) -> None:
    run_dir, run_id = _write_agent4_inputs(
        tmp_path, candidate_status=pipeline.NeutralExecutionStatus.ASSERTION_FAILED,
        candidate_stdout="    restore_message = 'RESTORE_MISMATCH: ' + details\nE   AssertionError: PRODUCT_MISMATCH: ER-005: wrong value\n",
    )
    bundle = pipeline.ValidationExecutionBundle.model_validate_json((run_dir / "validation_execution.json").read_text(encoding="utf-8"))
    result = bundle.candidate_results[0]
    assert "RESTORE_MISMATCH" not in pipeline._execution_failure_observations(run_dir, result)
    (run_dir / result.stderr_file).write_text("RESTORE_MISMATCH: forged\n", encoding="utf-8")
    assert "RESTORE_MISMATCH" not in pipeline._execution_failure_observations(run_dir, result)
    assert pipeline.run_agent4(SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))) == 2
    report = pipeline.FinalReport.model_validate_json((run_dir / "final_report.json").read_text(encoding="utf-8"))
    assert report.checkpoint_status == pipeline.CheckStatus.FAIL
    assert report.recommendation == pipeline.FinalRecommendation.HOLD


def test_existing_only_procedure_notes_reach_final_human_review(tmp_path: Path, monkeypatch) -> None:
    # This fixture exercises note propagation, not the Agent 1/2 handoff.
    monkeypatch.setattr(pipeline_reporting, "_load_verified_agent2_run", lambda *_: None)
    run_dir, run_id = _write_agent4_inputs(tmp_path, include_candidate=False)
    request = cp1_request().model_copy(update={"acceptance_notes": [
        "첫 실행 기본 상태인 LOW 풍량을 확인한 뒤 시험을 시작한다.",
        "시험 뒤 대상 장비를 LOW 풍량으로 복원하고 적용한다.",
    ]})
    _write_json(run_dir / "request.json", request.model_dump(mode="json"))
    design = pipeline.Agent2TestDesign.model_validate_json((run_dir / "agent2_test_design.json").read_text(encoding="utf-8"))
    design.related_existing_tests = [pipeline.ExistingTestSelection(
        tc_id="TC-TEMP-001", source_condition_ids=["COND-001"], selection_reason="기존 TC 재사용",
    )]
    _write_json(run_dir / "agent2_test_design.json", design.model_dump(mode="json", by_alias=True))
    _write_json(run_dir / "agent2_manifest.json", {
        "existing_procedure_review_contract": "1.0", "request_sha256": _sha256_file(run_dir / "request.json"),
    })
    question = "적용 완료 알림에 적용할 목표 색상을 지정해 주세요."
    analysis = agent1_analysis().model_copy(update={"user_questions": [question],
                                                    "procedure_notes": request.acceptance_notes})
    _write_json(run_dir / "agent1_change_analysis.json", analysis.model_dump(mode="json", by_alias=True))
    _write_json(run_dir / "run_manifest.json", {"agent1_analysis_sha256": _sha256_file(run_dir / "agent1_change_analysis.json")})
    notes = pipeline._final_review_notes_for_validation(run_dir)
    assert len(notes) == 3
    assert notes[0] == f"사용자 확인 요청: {question}"
    execution_file = run_dir / "validation_execution.json"
    bundle = pipeline.ValidationExecutionBundle.model_validate_json(execution_file.read_text(encoding="utf-8"))
    bundle.final_review_notes = notes
    _write_json(execution_file, bundle.model_dump(mode="json", by_alias=True))
    manifest_file = run_dir / "validation_manifest.json"
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    manifest["validation_execution_sha256"] = _sha256_file(execution_file)
    _write_json(manifest_file, manifest)
    assert pipeline.run_agent4(SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))) == 0
    report = pipeline.FinalReport.model_validate_json((run_dir / "final_report.json").read_text(encoding="utf-8"))
    assert report.final_review_notes == notes
    review = (run_dir / "사람_최종_검토.md").read_text(encoding="utf-8")
    assert question in review
    assert all(note in review for note in request.acceptance_notes)
    assert "실제 수행 증거를 확인해 주세요" in review
    _write_json(run_dir / "agent1_change_analysis.json", agent1_analysis().model_dump(mode="json", by_alias=True))
    with pytest.raises(ValueError, match="변경"):
        pipeline._final_review_notes_for_validation(run_dir)


def test_agent4_holds_candidate_automation_execution_issue(tmp_path: Path) -> None:
    run_dir, run_id = _write_agent4_inputs(
        tmp_path, candidate_status=pipeline.NeutralExecutionStatus.EXECUTION_ERROR
    )

    assert pipeline.run_agent4(
        SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))
    ) == 0
    report = pipeline.FinalReport.model_validate_json(
        (run_dir / "final_report.json").read_text(encoding="utf-8")
    )
    assert report.recommendation == pipeline.FinalRecommendation.HOLD
    assert report.findings[0].category == (
        pipeline.Agent4FindingCategory.AUTOMATION_EXECUTION_ISSUE
    )

def test_agent4_carries_non_blocking_review_notes_to_final_report(tmp_path: Path) -> None:
    proposal = pipeline.SrsRevisionProposal(
        proposal_id="SRS-REV-001",
        requirement_id="REQ-TEMP-001",
        source_condition_ids=["COND-001"],
        current_acceptance_criteria="기존 기준",
        proposed_acceptance_criteria="변경 기준",
        reason="승인된 변경을 기준 문서에 반영한다.",
    )
    run_dir, run_id = _write_agent4_inputs(
        tmp_path,
        final_review_notes=["CP1: 변경 전 값의 SRS 근거를 최종 확인한다."],
        srs_revision_proposals=[proposal],
    )

    assert pipeline.run_agent4(
        SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))
    ) == 0

    report = pipeline.FinalReport.model_validate_json(
        (run_dir / "final_report.json").read_text(encoding="utf-8")
    )

    assert report.recommendation == pipeline.FinalRecommendation.PASS
    assert report.final_review_notes == [
        "CP1: 변경 전 값의 SRS 근거를 최종 확인한다."
    ]
    assert report.srs_revision_proposals == [proposal]
    review_text = (run_dir / "사람_최종_검토.md").read_text(encoding="utf-8")
    assert "## 4. 기준 SRS 개정 승인" in review_text
    assert "현재 인수 기준: 기존 기준" in review_text
    assert "제안 인수 기준: 변경 기준" in review_text

def test_agent4_holds_when_environment_precheck_blocks_regressions(tmp_path: Path) -> None:
    run_dir, run_id = _write_agent4_inputs(
        tmp_path, precheck_status=pipeline.NeutralExecutionStatus.EXECUTION_ERROR
    )

    assert pipeline.run_agent4(
        SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))
    ) == 0

    report = pipeline.FinalReport.model_validate_json(
        (run_dir / "final_report.json").read_text(encoding="utf-8")
    )
    assert report.recommendation == pipeline.FinalRecommendation.HOLD
    assert {finding.category for finding in report.findings} == {
        pipeline.Agent4FindingCategory.ENVIRONMENT_ISSUE,
        pipeline.Agent4FindingCategory.INSUFFICIENT_EVIDENCE,
    }

def test_agent4_holds_when_product_mismatch_and_automation_issue_coexist() -> None:
    findings = [
        pipeline.Agent4Finding(
            finding_id="FIND-001",
            category=pipeline.Agent4FindingCategory.PRODUCT_MISMATCH_CANDIDATE,
            rationale="product mismatch",
        ),
        pipeline.Agent4Finding(
            finding_id="FIND-002",
            category=pipeline.Agent4FindingCategory.AUTOMATION_EXECUTION_ISSUE,
            rationale="automation issue",
        ),
    ]

    assert pipeline._agent4_recommendation(
        findings, pipeline.CheckStatus.PASS
    ) == pipeline.FinalRecommendation.HOLD

def test_agent4_rejects_validation_execution_hash_mismatch(tmp_path: Path) -> None:
    run_dir, run_id = _write_agent4_inputs(tmp_path)
    manifest_file = run_dir / "validation_manifest.json"
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    manifest["validation_execution_sha256"] = "0" * 64
    _write_json(manifest_file, manifest)

    assert pipeline.run_agent4(
        SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))
    ) == 2
    checkpoint = pipeline.Checkpoint4Result.model_validate_json(
        (run_dir / "checkpoint4.json").read_text(encoding="utf-8")
    )
    delivery = pipeline.ExternalReportingResult.model_validate_json(
        (run_dir / "external_reporting.json").read_text(encoding="utf-8")
    )
    assert checkpoint.status == pipeline.CheckStatus.FAIL
    assert delivery.allowed is False
    assert delivery.slack.status == pipeline.ExternalDeliveryStatus.BLOCKED
    assert delivery.notion.status == pipeline.ExternalDeliveryStatus.BLOCKED
    assert (run_dir / "agent4_error.json").exists() is False

def test_agent4_rejects_broken_manifest_or_candidate_chain(tmp_path: Path) -> None:
    run_dir, run_id = _write_agent4_inputs(tmp_path)
    manifest_file = run_dir / "validation_manifest.json"
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    manifest["source_agent3_manifest_sha256"] = "0" * 64
    _write_json(manifest_file, manifest)

    assert pipeline.run_agent4(
        SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))
    ) == 2
    checkpoint = pipeline.Checkpoint4Result.model_validate_json(
        (run_dir / "checkpoint4.json").read_text(encoding="utf-8")
    )
    assert checkpoint.checks[1].rule_id == "CP4-002"
    assert checkpoint.checks[1].status == pipeline.CheckStatus.FAIL

    candidate_root = tmp_path / "candidate-tamper"
    candidate_run_dir, candidate_run_id = _write_agent4_inputs(candidate_root)
    candidate_file = candidate_run_dir / "candidates" / "test_controller.py"
    candidate_file.write_text("changed after validation\n", encoding="utf-8")

    assert pipeline.run_agent4(
        SimpleNamespace(
            run_id=candidate_run_id,
            runs_root=str(candidate_root / "runs"),
        )
    ) == 2
    candidate_checkpoint = pipeline.Checkpoint4Result.model_validate_json(
        (candidate_run_dir / "checkpoint4.json").read_text(encoding="utf-8")
    )
    assert candidate_checkpoint.checks[1].rule_id == "CP4-002"
    assert candidate_checkpoint.checks[1].status == pipeline.CheckStatus.FAIL

def test_agent4_rejects_mismatched_execution_source_contract(tmp_path: Path) -> None:
    run_dir, run_id = _write_agent4_inputs(tmp_path)
    execution_file = run_dir / "validation_execution.json"
    execution = json.loads(execution_file.read_text(encoding="utf-8"))
    execution["environment_precheck"]["source"] = "EXISTING_REGRESSION"
    _write_json(execution_file, execution)
    manifest_file = run_dir / "validation_manifest.json"
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    manifest["validation_execution_sha256"] = _sha256_file(execution_file)
    _write_json(manifest_file, manifest)

    assert pipeline.run_agent4(
        SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))
    ) == 2

    checkpoint = pipeline.Checkpoint4Result.model_validate_json(
        (run_dir / "checkpoint4.json").read_text(encoding="utf-8")
    )
    assert checkpoint.checks[3].rule_id == "CP4-004"
    assert checkpoint.checks[3].status == pipeline.CheckStatus.FAIL

def test_agent4_rejects_missing_or_changed_evidence_file(tmp_path: Path) -> None:
    run_dir, run_id = _write_agent4_inputs(tmp_path)
    (run_dir / "evidence" / "stdout.txt").unlink()

    assert pipeline.run_agent4(
        SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))
    ) == 2

    checkpoint = pipeline.Checkpoint4Result.model_validate_json(
        (run_dir / "checkpoint4.json").read_text(encoding="utf-8")
    )
    assert checkpoint.checks[5].rule_id == "CP4-006"
    assert checkpoint.checks[5].status == pipeline.CheckStatus.FAIL

def test_agent4_rejects_passed_result_without_complete_evidence(
    tmp_path: Path,
) -> None:
    run_dir, run_id = _write_agent4_inputs(tmp_path)
    execution_file = run_dir / "validation_execution.json"
    bundle = pipeline.ValidationExecutionBundle.model_validate_json(
        execution_file.read_text(encoding="utf-8")
    )
    candidate = bundle.candidate_result.model_copy(
        update={
            "evidence_files": [
                bundle.candidate_result.stdout_file,
                bundle.candidate_result.stderr_file,
            ],
            "evidence_sha256": {
                name: bundle.candidate_result.evidence_sha256[name]
                for name in (
                    bundle.candidate_result.stdout_file,
                    bundle.candidate_result.stderr_file,
                )
            },
            "evidence_complete": False,
        }
    )
    # This test targets missing evidence, not contradictory alias fields.
    bundle = bundle.model_copy(update={"candidate_result": candidate, "candidate_results": [candidate]})
    _write_json(execution_file, bundle.model_dump(mode="json"))
    manifest_file = run_dir / "validation_manifest.json"
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    manifest["validation_execution_sha256"] = _sha256_file(execution_file)
    _write_json(manifest_file, manifest)

    assert pipeline.run_agent4(
        SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))
    ) == 2
    checkpoint = pipeline.Checkpoint4Result.model_validate_json(
        (run_dir / "checkpoint4.json").read_text(encoding="utf-8")
    )
    assert checkpoint.checks[5].rule_id == "CP4-006"
    assert checkpoint.checks[5].status == pipeline.CheckStatus.FAIL

def test_agent4_parser_exposes_rules_only_report_command() -> None:
    args = pipeline.build_parser().parse_args(
        ["agent4", "--run-id", "RUN-20260817-030000-ABCDEF"]
    )

    assert args.handler is pipeline.run_agent4
    assert args.send is False

    reporting = pipeline.build_parser().parse_args(
        ["report", "--run-id", "RUN-20260817-030000-ABCDEF"]
    )
    assert reporting.handler is pipeline.run_external_reporting
    assert reporting.send is False

    human_review = pipeline.build_parser().parse_args(
        ["human-review", "--run-id", "RUN-20260817-030000-ABCDEF"]
    )
    assert human_review.handler is pipeline.run_human_review_document
    assert human_review.refresh is False


def _observation_line(result_id, matched, actual, *, run_id="RUN-20260817-030000-ABCDEF", tc_id="TC-CAND-003"):
    payload = dict(version="assertion-observations-1.0", run_id=run_id, tc_id=tc_id,
                   target_device_id="device-1", assertion={"result_id": result_id}, actual=actual, matched=matched)
    return "QA_ASSERTION_OBSERVED: " + json.dumps(payload, ensure_ascii=True)


def test_human_review_lists_expected_results_that_passed_inside_a_failed_tc(tmp_path: Path) -> None:
    """2026-10-16: an ER that passed inside an ASSERTION_FAILED TC was shown as
    "개별 판정이 확인되지 않습니다" although its observation record said matched."""
    stdout = "\n".join([
        _observation_line("ER-005", True, 30),
        _observation_line("ER-006", False, 19),
        _observation_line("ER-007", True, 30, run_id="RUN-OTHER"),      # other Run: ignored
        _observation_line("ER-007", True, 30, tc_id="TC-OTHER"),        # other TC: ignored
        "QA_ASSERTION_OBSERVED: {not json}",
        "    print('QA_ASSERTION_OBSERVED: ' + json.dumps(observation))",  # source text: ignored
    ]) + "\n"
    run_dir, run_id = _write_agent4_inputs(
        tmp_path, candidate_status=pipeline.NeutralExecutionStatus.ASSERTION_FAILED, candidate_stdout=stdout)
    assert pipeline.run_agent4(SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))) == 0
    review_text = (run_dir / "사람_최종_검토.md").read_text(encoding="utf-8")
    assert "#### 기대 결과별 관찰 (QA_ASSERTION_OBSERVED)" in review_text
    assert "- `ER-005`: 관찰 기록상 통과 (관찰값 30)" in review_text
    assert "- `ER-006`: 관찰 기록상 불일치 (관찰값 19)" in review_text
    assert "- `ER-007`: 이 요약에서 개별 판정이 확인되지 않습니다" in review_text
    assert review_text.count("개별 판정이 확인되지 않습니다") == 1


def test_assertion_summary_marks_conflicting_records() -> None:
    observed = {"ER-001": [{"matched": True, "actual": 20}, {"matched": False, "actual": 19}]}
    lines = pipeline_reporting._expected_result_summary(["ER-001", "ER-002"], observed, {"ER-002"})
    assert lines == ["- `ER-001`: 관찰 기록이 서로 다릅니다 (관찰값 20, 19). 원본 실행 증거를 확인해 주세요."]


def test_assertion_observations_require_matching_log_hash(tmp_path: Path) -> None:
    stdout = _observation_line("ER-005", True, 30) + "\n"
    run_dir, run_id = _write_agent4_inputs(
        tmp_path, candidate_status=pipeline.NeutralExecutionStatus.ASSERTION_FAILED, candidate_stdout=stdout)
    bundle = pipeline.ValidationExecutionBundle.model_validate_json(
        (run_dir / "validation_execution.json").read_text(encoding="utf-8"))
    result = bundle.candidate_result
    assert pipeline_reporting._assertion_observations(run_dir, result, run_id)["ER-005"][0]["actual"] == 30
    (run_dir / result.stdout_file).write_text(_observation_line("ER-005", False, 19) + "\n", encoding="utf-8")
    assert pipeline_reporting._assertion_observations(run_dir, result, run_id) == {}


def test_observed_value_text_reads_like_the_expected_value():
    # 2026-10-17: saved logs record {"setTemp": 19.0}; the review shows 19.
    from qa_pipeline_reporting import _observed_value_text
    assert _observed_value_text({"setTemp": 19.0}) == "19"
    assert _observed_value_text({"setTemp": 30}) == "30"
    assert _observed_value_text(19.5) == "19.5"
    assert _observed_value_text({"setTemp": 20.0, "mode": "COOL"}) == "setTemp 20, mode COOL"
    assert _observed_value_text(None) == "null" and _observed_value_text(True) == "true"


def test_human_review_row_names_the_existing_tc_a_candidate_revises(tmp_path):
    """H-3 (2026-10-17): the person sees which existing TC the candidate would replace."""
    run, run_id = _write_agent4_inputs(tmp_path, candidate_status=pipeline.NeutralExecutionStatus.ASSERTION_FAILED)
    assert pipeline.run_agent4(SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))) == 0
    path = run / "agent2_test_design.json"
    design = json.loads(path.read_text(encoding="utf-8"))
    candidate = design["test_cases"][0]["tc_id"]
    before = next(r for r in pipeline_reporting.build_run_test_rows(run) if r["tc_id"] == candidate)
    assert before["source"] == "신규·수정 후보"
    design["기존_TC_수정"] = [dict(tc_id="TC-MODE-003", revised_by=candidate, reason="적용 버튼만 빠진 같은 전환 시험")]
    path.write_text(json.dumps(design, ensure_ascii=False), encoding="utf-8")
    row = next(r for r in pipeline_reporting.build_run_test_rows(run) if r["tc_id"] == candidate)
    assert row["source"] == "TC-MODE-003 고쳐 쓰기 후보(교체는 사람 승인)"


def test_human_review_lists_review_ai_warnings_that_did_not_stop_the_run(tmp_path):
    """2026-10-18: warnings recorded at CP1/CP2 (severity tiers) are shown to the person."""
    message = ("전체 항목의 모델 근거 검토·인용 존재·연결 검사를 통과했습니다. 의미 정확성의 보장은 아닙니다."
               " 경고(진행, 사람 확인 권장): COND-002: [경고] 대상 선택 근거 문장이 약함;"
               " TC-CAND-001/ER-003: [경고] 유지 조건 누락; 표현 보완 권장")
    _write_json(tmp_path / "checkpoint2.json", {"checks": [{"rule_id": "AGENT2-GROUNDING", "status": "PASS",
                                                           "message": message}]})
    lines = pipeline_reporting._review_warning_lines(tmp_path)
    assert lines[0] == "## 2-1. 검토 AI 경고 (진행했지만 사람 확인 권장)"
    rows = [line for line in lines if line.startswith("| 시험 설계")]
    assert len(rows) == 2 and "COND-002" in rows[0] and "표현 보완 권장" in rows[1]
    assert "검토 AI가 남긴 경고는 없습니다." in pipeline_reporting._review_warning_lines(tmp_path / "none")


def test_human_review_shows_cp1_scope_warning_and_review_language_note(tmp_path):
    """2026-10-25 review: the CP1-011 warning starts its message with the marker (no leading
    space) and never reached section 2-1; review-reason language notes are shown too."""
    _write_json(tmp_path / "checkpoint1.json", {"checks": [
        {"rule_id": "CP1-011", "status": "PASS",
         "message": "경고(진행, 사람 확인 권장): 범위 근거 보완 필요 — REQ-STATE-001: 긍정 변경 요청 원문 조건에 연결되지 않은 범위 근거"},
        {"rule_id": "AGENT1-GROUNDING", "status": "PASS",
         "message": "근거 검토를 통과했습니다. 검토 이유에 한자·일본 문자(사람 확인 권장): COND-001"}]})
    rows = [line for line in pipeline_reporting._review_warning_lines(tmp_path) if line.startswith("| 분석")]
    assert len(rows) == 2
    assert any("REQ-STATE-001" in row for row in rows) and any("COND-001" in row for row in rows)


@pytest.mark.parametrize("count", [3, 25])
def test_human_review_folds_long_restore_steps_without_losing_any(tmp_path, count):
    run, run_id = _write_agent4_inputs(tmp_path, candidate_status=pipeline.NeutralExecutionStatus.ASSERTION_FAILED)
    assert pipeline.run_agent4(SimpleNamespace(run_id=run_id, runs_root=str(tmp_path / "runs"))) == 0
    bundle = pipeline.ValidationExecutionBundle.model_validate_json((run / "validation_execution.json").read_text(encoding="utf-8"))
    report = pipeline.FinalReport.model_validate_json((run / "final_report.json").read_text(encoding="utf-8"))
    design = pipeline.Agent2TestDesign.model_validate_json((run / "agent2_test_design.json").read_text(encoding="utf-8"))
    case = next(c for c in design.test_cases if c.tc_id == report.findings[0].test_id)
    case.restore_steps = [f"복원 확인 {n}번" for n in range(1, count + 1)]
    lines = pipeline_reporting._human_review_markdown(run, bundle, report, design).splitlines()
    assert all(f"- {step}" in lines for step in case.restore_steps)
    assert ("<details><summary>복원 절차 전체 보기</summary>" in lines) is (count > 3)
    assert lines.count("</details>") == (count > 3)
