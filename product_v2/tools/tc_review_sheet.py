"""저장된 실행 기록에서 사람이 볼 TC 검수표를 만든다. AI를 부르지 않고 TC를 바꾸지 않는다.

사용: python product_v2/tools/tc_review_sheet.py
"""
from __future__ import annotations

import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
RUNS = [
    ("그룹", "그룹 켜기·끄기", "RUN-20261223-205500-A10001"),
    ("예약", "예약 입력 거부", "RUN-20261224-021500-E50005"),
    ("명령", "명령 처리(응답 없음)", "RUN-20261223-205500-C30003"),
    ("거르기", "상태 거르기", "RUN-20261224-021500-A10005"),
    ("이력", "이력 거르기", "RUN-20261224-031500-B20064"),
    ("현장", "현장 조작 차단", "RUN-20261224-015500-C30003"),
    ("풍량", "풍량", "RUN-20261224-015500-D40004"),
]
EXTRA_OFFICIAL = ["TC-V2-003", "TC-V2-004", "TC-V2-005", "TC-V2-006", "TC-V2-007"]
DEVICE = re.compile(r"^(internal\.|device\.(status|mode|fanSpeed|setTemp|locked)|devices\.unchanged_except)\b")
VIEW_ONLY = re.compile(r"^(filter|history)\.")
STORED = re.compile(r"^(schedule|group|api)\.")
RESULT = {"PASSED": "통과", "ASSERTION_FAILED": "불일치 후보"}


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def cell(text: object) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def readers(case: dict) -> list[str]:
    """본시험의 기대 결과가 읽는 항목 이름만 모은다(준비 단계의 확인은 뺀다)."""
    found: list[str] = []

    def walk(node: object) -> None:
        if isinstance(node, dict):
            if node.get("result_id") and node.get("target"):
                found.append(str(node["target"]))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(case.get("execution_spec") or {})
    return found


def priority(case: dict) -> str:
    names = readers(case)
    if not names:
        return "미정"
    operations = [o for o in case["execution_spec"].get("operations", []) if o["phase"] == "TEST"]
    if operations and all(VIEW_ONLY.match(str(o.get("target"))) for o in operations):
        return "낮음"
    if any(DEVICE.match(name) for name in names):
        return "높음"
    return "보통" if any(STORED.match(name) for name in names) else "낮음"


def srs_rows() -> dict[str, str]:
    """'ID·요구사항·인수 기준' 표만 읽는다. 같은 번호가 나오는 변경 요약표는 원문이 아니다."""
    rows, inside = {}, False
    for line in (HERE / "SRS_v2.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("| ID |"):
            inside = line.replace(" ", "") == "|ID|요구사항|인수기준|"
        elif not line.startswith("|"):
            inside = False
        match = inside and re.match(r"^\| (REQ-[A-Z]+-\d+) \|(.*)\|\s*$", line)
        if match:
            rows[match[1]] = " → ".join(part.strip() for part in match[2].split(" | ") if part.strip())
    return rows


def table_row(number: str, case: dict, result: str, official: str) -> str:
    shown = [e["statement"] for e in case["expected_results"] if e["observation_layer"] == "UI"]
    hidden = len(case["expected_results"]) - len(shown)
    if not shown:
        shown, hidden = [e["statement"] for e in case["expected_results"]], 0
    if len(shown) > 5:
        hidden, shown = hidden + len(shown) - 5, shown[:5]
    expected = "<br>".join(f"· {cell(text)}" for text in shown)
    if hidden:
        expected += f"<br>· 그 밖에 {hidden}개(아래 상세)"
    title = cell(case["title"]) + (f"<br>등록: `{official}`" if official else "")
    return f"| {number} | {priority(case)} | {title} | {expected} | {result} | |"


def detail(number: str, case: dict) -> list[str]:
    restore = case.get("restore_steps") or []
    lines = [f"<details><summary>{number} 상세 · {cell(case['title'])}</summary>", ""]
    for title, items in (("시작 상태", case["preconditions"]), ("누르는 순서", case["steps"])):
        lines += [f"**{title}**", "", *(f"{i}. {text}" for i, text in enumerate(items, 1)), ""]
    lines += ["**기대 결과 전부**", ""]
    lines += [f"- {'화면' if e['observation_layer'] == 'UI' else '내부값'}: {e['statement']}" for e in case["expected_results"]]
    note = f"끝나면 원래대로 되돌리고 확인합니다({len(restore)}줄)." if restore else "되돌리는 절차가 적혀 있지 않습니다."
    return [*lines, "", f"**복원**: {note}", "", f"근거 요구사항: {', '.join(case['requirement_ids'])}", "", "</details>", ""]


def section(title: str, cases: list[tuple[str, dict, str, str]], srs: dict[str, str]) -> list[str]:
    lines = [f"## {title}", "", "**요구사항 원문** (이 글과 맞는지 보시면 됩니다)", ""]
    for req in dict.fromkeys(r for _, case, _, _ in cases for r in case["requirement_ids"]):
        lines.append(f"- `{req}` {srs.get(req, '요구사항 문서의 표에서 찾지 못했습니다. 직접 확인이 필요합니다.')}")
    lines += ["", "| 번호 | 우선순위 초안 | 확인하는 것 | 기대 결과 | 시험 결과 | 맞음/틀림 |", "|---|---|---|---|---|---|"]
    lines += [table_row(*row) for row in cases] + [""]
    for number, case, _, _ in cases:
        lines += detail(number, case)
    return lines


def build() -> str:
    srs, official = srs_rows(), {}
    assets = {}
    for path in sorted((ROOT / "approved_assets/test_cases").glob("TC-*.json")):
        asset = load(path)
        assets[asset["official_tc_id"]] = asset
        official[(asset["source_run_id"], asset["source_tc_id"])] = asset["official_tc_id"]
    body, everything = [], []
    for short, title, run in RUNS:
        folder = HERE / "실행기록" / run
        results = {r["test_id"]: r["status"] for r in load(folder / "validation_execution.json")["candidate_results"]}
        cases = []
        for index, case in enumerate(load(folder / "agent2_test_design.json")["test_cases"], 1):
            tc_id = case["tc_id"]
            status = RESULT.get(results.get(tc_id), "사람 시험" if not case["automation_candidate"] else "확인 필요")
            cases.append((f"{short}-{index}", case, status, official.get((run, tc_id), "")))
        everything += cases
        body += section(f"{title} ({len(cases)}개)", cases, srs)
    extra = [(f"등록-{i}", assets[tc]["test_case"], "통과", tc) for i, tc in enumerate(EXTRA_OFFICIAL, 1)]
    everything += extra
    body += section(f"먼저 등록한 TC ({len(extra)}개)", extra, srs)
    count = {level: sum(priority(case) == level for _, case, _, _ in everything) for level in ("높음", "보통", "낮음", "미정")}
    head = [
        "# TC 검수표", "",
        f"AI가 만든 TC {len(everything)}개의 정답이 맞는지 사람이 확인하는 표입니다. **아직 사람이 확인하지 않았습니다.**", "",
        "## 보는 방법", "",
        "1. '높음'부터 봅니다.",
        "2. 요구사항 원문과 기대 결과를 견주어 봅니다.",
        "3. 틀린 것만 번호로 알려 주세요. 예: \"예약-7 틀림. 12자까지 되는데 13자로 적혀 있음\"", "",
        "시험 결과가 '통과'여도 정답이 틀렸을 수 있습니다. '통과'는 화면이 TC와 같다는 뜻일 뿐입니다.", "",
        "## 먼저 봐 주실 곳", "",
        "- **그룹-3~8, 현장**: 막는 시험은 값이 그대로인지만 보고 안내 글은 판정하지 않습니다. 2026-10-17에 확정한 규칙(B-1)을 따른 것이라 빠뜨린 것이 아닙니다.",
        "- **그룹-9·10**: 안내에 장비 이름이 있는지만 봅니다. '뺐다'는 뜻인지는 확인하지 않아 등록하지 않았습니다.",
        "- **이력**: 종류 이름이 목록 글 어딘가에 있는지만 보는 확인이 있습니다. 거르기가 맞는지는 '그 종류만 보임' 확인으로 봅니다.", "",
        "## 우선순위 초안", "",
        "| 우선순위 | 기준 | 개수 |", "|---|---|---|",
        f"| 높음 | 장비의 전원·모드·온도·풍량·잠금 값을 확인함. 틀리면 장비가 잘못 움직임 | {count['높음']} |",
        f"| 보통 | 저장되는 예약·그룹이나 API 답을 확인함 | {count['보통']} |",
        f"| 낮음 | 보기만 바꾸는 거르기·이력을 시험하거나 화면 표시만 확인함 | {count['낮음']} |",
        f"| 미정 | 사람 시험이라 프로그램이 읽는 항목이 없음 | {count['미정']} |", "",
        "프로그램이 TC가 읽는 항목만 보고 정한 초안입니다. 실제 업무의 중요도는 사람이 정합니다.", "",
        "이 파일은 `python product_v2/tools/tc_review_sheet.py`로 만들었습니다. 다시 만들면 직접 적은 표시가 지워집니다.", "",
    ]
    return "\n".join([*head, *body]).rstrip() + "\n"


if __name__ == "__main__":
    target = HERE / "TC_검수표.md"
    if target.exists() and re.search(r"\| *(맞음|틀림) *\|$", target.read_text(encoding="utf-8"), re.M):
        raise SystemExit("검수 표시가 이미 있어 덮어쓰지 않았습니다. 파일을 옮긴 뒤 다시 실행하세요.")
    target.write_text(build(), encoding="utf-8", newline="\n")
    print(f"만듦: {target.name}")
