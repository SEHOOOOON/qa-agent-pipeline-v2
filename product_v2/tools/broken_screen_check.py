"""TC가 문제를 정말 잡는지 봅니다: 화면 사본을 하나씩 고장 내고, 이미 만든 시험 코드를 그대로 돌립니다.

고장 목록과 '잡아야 하는 TC'는 돌리기 전에 `product_v2/일부러_고장낸_화면.json`에 적어 둡니다.
화면 원본은 바꾸지 않습니다. 잡아야 하는 TC는 불일치, 나머지는 통과여야 맞습니다.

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
    codes = {}
    for folder in sorted((run / "agent3_candidates").glob("TC-*")):
        found = [*folder.glob("candidates/*.py"), *folder.glob("*.py")]
        if found:
            codes[folder.name] = found[0]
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
    wrong = 0
    print("| 고장 | TC | 기대 | 실제 |\n|---|---|---|---|")
    for (_, fault, tc_id, _, _), outcome in zip(jobs, outcomes):
        expected = "PRODUCT_MISMATCH_CANDIDATE" if re.search(fault["잡아야 하는 TC 제목"], titles[tc_id]) else "PASS"
        wrong += outcome != expected
        if expected != "PASS" or outcome != expected:
            mark = "" if outcome == expected else " ← 기대와 다름"
            print(f"| {fault['고장']} | {tc_id} {titles[tc_id]} | {'불일치' if expected != 'PASS' else '통과'} | {outcome}{mark} |")
    print(f"\n고장 {len(faults)}개 × TC {len(codes)}개 = {len(jobs)}번, 기대와 다름 {wrong}번")
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
