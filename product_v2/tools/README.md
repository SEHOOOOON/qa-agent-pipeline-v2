# OpenAI 키 없이 Claude로 P1 돌리기

P1이 AI에게 보내는 질문을 이 컴퓨터 안에서 받아 파일로 저장합니다. Claude Code 작업자가 그 파일을 읽고 답을 씁니다. OpenAI에는 아무것도 보내지 않고, Claude 사용량을 씁니다.

## 쓰는 법

Claude Code에 "`product_v2/tools/README.md`대로 P1을 돌려 줘"라고 하면 됩니다. 혼자 도는 프로그램이 아니라 Claude Code 세션이 답을 써 줘야 합니다.

1. 중계 서버를 켭니다. `jsonschema`가 필요합니다.

```bash
python product_v2/tools/claude_bridge.py serve /tmp/bridge 8810
```

2. 다른 곳에서 P1을 돌립니다. 키 자리에는 진짜 키가 아닌 아무 글자나 넣습니다.

```bash
export OPENAI_API_KEY=local-bridge OPENAI_BASE_URL=http://127.0.0.1:8810/v1 NO_PROXY=127.0.0.1
```

```bash
python src/qa_pipeline_v2.py pipeline --request examples/change_request.representative-power.json --srs product_v2/SRS_v2.md --target-html product_v2/virtual-controller.html --model claude-code-bridge
```

3. `/tmp/bridge/001.request.json`이 생기면 **새 작업자**에게 그 파일만 읽고 `001.answer.json`을 쓰게 합니다. 다음 번호가 생기면 되풀이합니다. 한 번에 9분 30초까지 기다립니다.
4. 이어서 README의 `execute`, `agent4`를 실행합니다. 새 화면이면 `execute`에 `--baseline-tests product_baseline/tests/test_controller.py`를 붙입니다.

## 지킬 것

- 질문마다 새 작업자를 씁니다. 답을 쓴 작업자가 자기 답을 검토하면 안 됩니다.
- 작업자에게는 질문 파일만 보게 합니다. 정답, 다른 실행 기록, 저장소를 보여 주지 않습니다.
- `--model claude-code-bridge`를 빼면 기록에 OpenAI 모델 이름이 잘못 남습니다.
- 중계 서버는 답의 형식만 봅니다. 답을 고치거나 만들지 않습니다.

## 한계

- P1이 원래 쓰는 OpenAI 모델의 실력은 알 수 없습니다. 생성과 검토를 같은 회사의 모델이 합니다.
- 실제 토큰 수가 P1 기록에 남지 않습니다(빈칸).
- 작업자가 질문 파일만 봤는지는 지시로만 막습니다.

## 고장 난 화면에서 TC가 잡는지 보기

화면 사본을 일부러 고장 내고 같은 TC를 돌립니다. 고장 목록은 `product_v2/일부러_고장낸_화면.json`에 있습니다. 마지막 '고장마다' 줄이 고장 몇 개를 잡았는지입니다. 정상 화면에서 통과한 TC만 셉니다. AI를 부르지 않습니다.

```bash
python product_v2/tools/broken_screen_check.py --runs-root product_v2/실행기록 --run-id RUN-20261224-021500-E50005 --set 예약
```

## TC 검수표 만들기

저장된 실행 기록에서 사람이 볼 표(`product_v2/TC_검수표.md`)를 만듭니다. AI를 부르지 않습니다. 표에 '맞음'이나 '틀림'이 이미 적혀 있으면 덮어쓰지 않습니다.

```bash
python product_v2/tools/tc_review_sheet.py
```

## 공식 TC를 모두 다시 돌리기

등록한 회귀 TC 35개를 새 화면에서 돌립니다. GitHub에 코드를 올릴 때도 자동으로 돕니다. 하나라도 통과하지 못하면 실패로 끝납니다.

```bash
python product_v2/tools/official_regression.py
```
