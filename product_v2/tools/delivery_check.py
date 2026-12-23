"""저장된 실행 하나를 실제 `external-report --send` 경로로 내 컴퓨터 안의 가짜 Slack·Notion에 보내 봅니다.

진짜 서비스로는 보내지 않습니다. 가짜 서버는 공개 문서의 제한(글자 수·칸 수·필수 머리말)을 넘으면 거절합니다.
같은 보고를 두 번 보내 Notion 행이 늘지 않고 갱신되는지도 봅니다. 채널·데이터베이스 권한은 확인하지 못합니다.

    python product_v2/tools/delivery_check.py --runs-root product_v2/실행기록 --run-id RUN-...
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import qa_pipeline_reporting as reporting  # noqa: E402

COLUMNS = {"TC-ID": "title", "테스트 제목": "rich_text", "실행 결과": "select", "결과 ": "rich_text", "구분": "select", "우선 순위": "select"}


class Fake:
    """Keeps what was sent; refuses what the real services document as invalid."""

    def __init__(self):
        self.slack, self.pages, self.blocks = [], {}, {}

    def slack_error(self, body):
        blocks = body.get("blocks", [])
        if not body.get("text") or not 0 < len(blocks) <= 50:
            return "invalid_blocks"
        for block in blocks:
            text = block.get("text", {}).get("text", "")
            limit = {"header": 150, "section": 3000}.get(block["type"])
            if limit and not 0 < len(text) <= limit:
                return "invalid_blocks"

    def text_error(self, value):
        if isinstance(value, dict):
            if len(value.get("content", "").encode("utf-16-le")) // 2 > 2000:
                return "rich_text over 2000"
            if "children" in value and len(value["children"]) > 100:
                return "children over 100"
            return next(filter(None, map(self.text_error, value.values())), None)
        if isinstance(value, list):
            return "array over 100" if len(value) > 100 else next(filter(None, map(self.text_error, value)), None)

    def notion(self, method, path, body, headers):
        if not headers.get("Authorization", "").startswith("Bearer ") or not headers.get("Notion-Version"):
            return 401, {"message": "missing headers"}
        error = self.text_error(body)
        for name, value in (body or {}).get("properties", {}).items():
            if COLUMNS.get(name) not in value or "," in value.get("select", {}).get("name", ""):
                error = f"property {name}"
        if error:
            return 400, {"message": error}
        parts = path.split("?")[0].strip("/").split("/")[1:]
        if parts[0] == "data_sources":
            key = body["filter"]["title"]["equals"]
            return 200, {"results": [{"id": self.pages[key]["id"]}] if key in self.pages else []}
        if parts[0] == "pages":
            key = body["properties"]["TC-ID"]["title"][0]["text"]["content"]
            page = self.pages.setdefault(key, {"id": f"page-{len(self.pages) + 1}", "saves": 0})
            page.update(properties=body["properties"], saves=page["saves"] + 1)
            return 200, {"id": page["id"]}
        owner = self.blocks.setdefault(parts[1], [])
        if method == "PATCH":
            for block in body["children"]:
                block = {**block, "id": f"block-{len(self.blocks) + 1}", "has_children": True}
                owner.append(block)
                self.blocks[block["id"]] = block["toggle"]["children"]
        return 200, {"results": owner, "has_more": False}


def serve(fake):
    class Handler(BaseHTTPRequestHandler):
        def handle_any(self):
            size = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(size)) if size else None
            if self.path == "/slack":
                error = fake.slack_error(body)
                fake.slack.append(body)
                status, answer = (400, {"error": error}) if error else (200, {})
            else:
                status, answer = fake.notion(self.command, self.path, body, self.headers)
            data = json.dumps(answer).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_PATCH = handle_any

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def deliver(run_dir, times=2):
    """Send a copy of one saved run `times` times and return what the fake services kept."""
    fake = Fake()
    server = serve(fake)
    base = f"http://127.0.0.1:{server.server_port}"
    real_request, saved = reporting._http_json_request, dict(os.environ)
    reporting._http_json_request = lambda method, url, payload, **kw: real_request(
        method, url.replace("https://api.notion.com", base), payload, **kw)
    os.environ.update(SLACK_WEBHOOK_URL=base + "/slack", NOTION_API_KEY="local-check", NOTION_DATA_SOURCE_ID="local-check",
                      no_proxy="127.0.0.1", NO_PROXY="127.0.0.1")
    try:
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder) / run_dir.name
            shutil.copytree(run_dir, copy)
            codes = [reporting.run_external_reporting(SimpleNamespace(runs_root=folder, run_id=run_dir.name, send=True)) for _ in range(times)]
            latest = max(copy.rglob("external_reporting.json"), key=lambda p: p.stat().st_mtime_ns)
            return codes, json.loads(latest.read_text(encoding="utf-8")), fake
    finally:
        reporting._http_json_request = real_request
        os.environ.clear()
        os.environ.update(saved)
        server.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs-root", required=True)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    codes, result, fake = deliver(Path(args.runs_root) / args.run_id)
    print("보내기 결과:", codes, "· Slack", result["slack"]["status"], "· Notion", result["notion"]["status"], result["notion"]["item_count"], "건")
    if not fake.slack:
        raise SystemExit("보내지 않았습니다: " + result["slack"]["detail"])
    print("Slack 글", len(fake.slack), "개 ·", len(fake.slack[-1]["blocks"]), "칸")
    for key, page in fake.pages.items():
        properties = page["properties"]
        print(" Notion 행", key.split(":")[1], "·", properties["실행 결과"]["select"]["name"], "· 저장", page["saves"], "번 · 상세", len(fake.blocks.get(page["id"], [])), "묶음")
    raise SystemExit(0 if not any(codes) and all(page["saves"] == len(codes) for page in fake.pages.values()) else 1)
