# -*- coding: utf-8 -*-
"""공식 등록한 회귀 TC를 새 화면에서 모두 다시 돌린다. 하나라도 통과하지 못하면 실패로 끝난다."""
import argparse
import hashlib
import json
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import qa_pipeline_v2 as q  # noqa: E402

ASSETS = ROOT / "approved_assets"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--page", type=Path, default=ROOT / "product_v2" / "virtual-controller.html")
    parser.add_argument("--only", nargs="*", help="돌릴 공식 TC 번호(생략하면 모두)")
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    registry = json.loads((ASSETS / "registry.json").read_text(encoding="utf-8"))
    files = {a["official_tc_id"]: a for a in registry["assets"]}
    chosen = args.only or sorted(files)
    unknown = [tc for tc in chosen if tc not in files]
    if unknown or not chosen:
        raise SystemExit(f"등록되지 않은 TC: {unknown or '없음(등록 목록이 비어 있음)'}")

    def trial(tc_id):
        path = ASSETS / files[tc_id]["automation_file"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != files[tc_id]["automation_sha256"]:
            return tc_id, "등록한 뒤 파일이 바뀜"
        return tc_id, q.run_candidate_trial(path.resolve(), args.page.resolve(), Path(folder) / tc_id, timeout_seconds=150).outcome.value

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(trial, chosen))
    failed = [r for r in results if r[1] != "PASS"]
    for tc_id, outcome in failed:
        print(f"- {tc_id}: {outcome}")
    print(f"공식 TC {len(results)}개 중 {len(results) - len(failed)}개 통과")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
