"""Tiny OpenAI-compatible streaming stub for GPU-less development:  python scripts/mock_vllm.py  (port 8000)
It "answers" by summarising the DATA SNAPSHOT block it receives, so you can verify grounding end-to-end.
Replace with real vLLM:  vllm serve Qwen/Qwen2.5-7B-Instruct-AWQ --max-model-len 8192 --enable-prefix-caching"""
import json
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): ...

    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(json.dumps({"data": [{"id": "mock-model"}]}).encode())

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        sys_msg = body["messages"][0]["content"]
        snap = re.search(r"<data>\n(.*?)\n</data>", sys_msg, re.S)
        as_of = re.search(r"\(as of ([^;]+);", sys_msg)
        lines = [l for l in (snap.group(1).splitlines() if snap else []) if not l.startswith("BREADTH")]
        top = lines[:3]
        text = f"**Mock analysis** (as of {as_of.group(1) if as_of else '?'}):\n" + "\n".join(f"- {l}" for l in top)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for w in text.split(" "):
            chunk = {"choices": [{"delta": {"content": w + " "}}]}
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode()); self.wfile.flush(); time.sleep(0.01)
        self.wfile.write(b"data: [DONE]\n\n")


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8000), H).serve_forever()
