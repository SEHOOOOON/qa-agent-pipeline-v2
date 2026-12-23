"""TC가 문제를 정말 잡는지 봅니다: 화면 사본을 하나씩 고장 내고, 이미 만든 시험 코드를 그대로 돌립니다.

고장 목록과 '잡아야 하는 TC'는 돌리기 전에 `product_v2/일부러_고장낸_화면.json`에 적어 둡니다.
화면 원본은 바꾸지 않습니다. 잡아야 하는 TC는 불일치, 나머지는 통과여야 맞습니다. 고장 때문에 준비를
마치지 못한 나머지 TC는 '실행 오류'(제품 판정 없음)로 따로 셉니다.

TC 제목은 만들 때마다 조금씩 달라 위 셈이 어긋날 수 있습니다. 그래서 마지막 줄에 '정상 화면에서 통과한 TC 가운데
하나라도 불일치가 난 고장'의 수도 적습니다. 정상 화면에서도 불일치인 TC는 고장을 잡은 것으로 세지 않습니다.

    python product_v2/tools/broken_screen_check.py --runs-root <폴더> --run-id RUN-... --set 현장
"""
import argparse
import json
import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import qa_pipeline_v2 as pipeline  # noqa: E402

SCREEN = ROOT / "product_v2/virtual-controller.html"
FAULTS = ROOT / "product_v2/일부러_고장낸_화면.json"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs-root", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--set", required=True)
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    run = args.runs_root / args.run_id
    faults = json.loads(FAULTS.read_text(encoding="utf-8"))[args.set]
    design = json.loads((run / "agent2_test_design.json").read_text(encoding="utf-8"))
    titles = {tc["tc_id"]: tc["title"] for tc in design.get("design", design)["test_cases"]}
    clean = {r["test_id"] for r in json.loads((run / "validation_execution.json").read_text(encoding="utf-8"))["candidate_results"]
             if r["status"] == "PASSED"}
    codes = {}
    # 저장소에 남긴 실행기록은 TC 폴더가 실행 폴더 바로 아래에 있다.
    for folder in sorted((run / "agent3_candidates" if (run / "agent3_candidates").is_dir() else run).glob("TC-*")):
        found = [*folder.glob("candidates/*.py"), *folder.glob("*.py")]
        if found:
            codes[folder.name] = found[0]
    if not codes:
        raise SystemExit(f"시험 코드가 있는 TC를 찾지 못했습니다: {args.run_id}")
    source = SCREEN.read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as temp:
        jobs = []
        for number, fault in enumerate(faults, 1):
            if source.count(fault["전"]) != 1:
                raise SystemExit(f"화면에서 고칠 곳이 하나로 정해지지 않습니다: {fault['고장']}")
            page = Path(temp) / str(number) / "virtual-controller.html"
            page.parent.mkdir()
            page.write_text(source.replace(fault["전"], fault["후"]), encoding="utf-8")
            jobs += [(number, fault, tc_id, code, page) for tc_id, code in codes.items()]

        def trial(job):
            number, _, tc_id, code, page = job
            return pipeline.run_candidate_trial(code, page, Path(temp) / f"{number}-{tc_id}", timeout_seconds=150).outcome.value

        with ThreadPoolExecutor(args.jobs) as pool:
            outcomes = list(pool.map(trial, jobs))
    caught = missed = false_alarm = no_verdict = 0
    print("| 고장 | TC | 기대 | 실제 |\n|---|---|---|---|")
    for (_, fault, tc_id, _, _), outcome in zip(jobs, outcomes):
        expected = "PRODUCT_MISMATCH_CANDIDATE" if re.search(fault["잡아야 하는 TC 제목"], titles[tc_id]) else "PASS"
        must_catch = expected != "PASS"
        caught += must_catch and outcome == expected
        missed += must_catch and outcome != expected
        no_verdict += not must_catch and outcome == "AUTOMATION_ERROR"
        false_alarm += not must_catch and outcome not in ("PASS", "AUTOMATION_ERROR")
        if expected != "PASS" or outcome != expected:
            mark = "" if outcome == expected else " (준비를 못 마침, 판정 없음)" if not must_catch and outcome == "AUTOMATION_ERROR" else " ← 기대와 다름"
            print(f"| {fault['고장']} | {tc_id} {titles[tc_id]} | {'불일치' if expected != 'PASS' else '통과'} | {outcome}{mark} |")
    print(f"\n고장 {len(faults)}개 × TC {len(codes)}개 = {len(jobs)}번: 잡음 {caught}, 놓침 {missed}, 잘못 잡음 {false_alarm}, 판정 없음 {no_verdict}")
    found = {}
    for (number, fault, tc_id, _, _), outcome in zip(jobs, outcomes):
        found.setdefault((number, fault["고장"]), []).extend([tc_id] if tc_id in clean and outcome == "PRODUCT_MISMATCH_CANDIDATE" else [])
    print(f"고장마다: {sum(map(bool, found.values()))}/{len(found)}개를 잡음"
          + "".join(f"\n- {name}: {', '.join(ids) or '못 잡음'}" for (_, name), ids in found.items()))
    return 1 if missed or false_alarm else 0


if __name__ == "__main__":
    raise SystemExit(main())
