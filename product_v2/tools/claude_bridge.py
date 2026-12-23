"""P1의 모델 호출을 파일로 넘겨 Claude Code 작업자가 답하게 하는 로컬 중계.

serve DIR PORT : P1의 요청을 DIR/001.request.json으로 저장하고 DIR/001.answer.json을 기다립니다.
check DIR NNN  : 답이 P1이 요구한 형식에 맞는지 봅니다. 내용은 판단하지 않습니다.
답을 만들거나 고치지 않습니다. 127.0.0.1에서만 받습니다. 사용법은 README.md에 있습니다.
"""
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

WAIT_SECONDS = 1170  # 파이프라인의 모델 응답 제한(1200초)보다 짧게


def problems(request, answer):
    from jsonschema import Draft202012Validator
    return [f"{'/'.join(map(str, e.absolute_path))}: {e.message[:300]}"
            for e in Draft202012Validator(request["schema"]).iter_errors(answer)]


def serve(folder, port):
    folder.mkdir(parents=True, exist_ok=True)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, body):
            data = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            query = json.loads(self.rfile.read(int(self.headers["content-length"])))
            number = f"{len(list(folder.glob('*.request.json'))) + 1:03d}"
            request = {"format": query["text"]["format"]["name"], "schema": query["text"]["format"]["schema"],
                       "messages": query["input"]}
            part = folder / f"{number}.part"
            part.write_text(json.dumps(request, ensure_ascii=False, indent=1), encoding="utf-8")
            part.rename(folder / f"{number}.request.json")
            answer_file, deadline = folder / f"{number}.answer.json", time.monotonic() + WAIT_SECONDS
            while time.monotonic() < deadline:
                try:
                    answer = json.loads(answer_file.read_text(encoding="utf-8"))
                    if not problems(request, answer):
                        break
                except (FileNotFoundError, json.JSONDecodeError):
                    pass
                time.sleep(1)
            else:
                return self.reply(504, {"error": {"message": "no valid answer", "type": "bridge_timeout"}})
            text = json.dumps(answer, ensure_ascii=False)
            # 사용량은 알 수 없어 usage를 비웁니다. 0으로 적지 않습니다.
            self.reply(200, {"id": f"bridge_{number}", "object": "response", "created_at": 0, "model": query["model"],
                "status": "completed", "parallel_tool_calls": False, "tool_choice": "auto", "tools": [], "usage": None,
                "output": [{"type": "message", "id": f"msg_{number}", "role": "assistant", "status": "completed",
                            "content": [{"type": "output_text", "annotations": [], "text": text}]}]})

    HTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    command, folder = sys.argv[1], Path(sys.argv[2])
    if command == "serve":
        serve(folder, int(sys.argv[3]))
    else:
        load = lambda kind: json.loads((folder / f"{sys.argv[3]}.{kind}.json").read_text(encoding="utf-8"))
        found = problems(load("request"), load("answer"))
        print("\n".join(found[:20]) if found else "형식 맞음")
        sys.exit(bool(found))
