"""A local fake OpenAI-compatible server, for browser (e2e) tests only.

    python -m tests.fake_llm_server --port 8099

Answers POST /v1/chat/completions like a careful model would: for a resume it
quotes the resume, and for a job posting it lists only the skills the posting
really names, quoted from it (see tests/fake_llm.py). It lets the e2e tests
exercise the real backend HTTP client without any real AI service or key.
"""

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from tests.fake_llm import answer_for


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # health check for the test runner
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def do_POST(self):
        if not self.path.endswith("/chat/completions") or not self.headers.get("Authorization", "").startswith("Bearer "):
            self.send_response(404)
            self.end_headers()
            return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
        user_message = next(m["content"] for m in body["messages"] if m["role"] == "user")
        content = answer_for(user_message)
        response = {
            "model": "fake-llm",
            "choices": [{"message": {"role": "assistant", "content": json.dumps(content)}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": len(json.dumps(body)) // 4, "completion_tokens": len(json.dumps(content)) // 4},
        }
        data = json.dumps(response).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):  # keep test output quiet; never print resume text
        pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8099)
    args = parser.parse_args()
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
