"""Personal receipt PWA behind a local Tailscale Serve proxy."""
from datetime import datetime
import month_worker
import task_context
import hashlib
import json
import os
import re
import secrets
import sqlite3
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ["RECEIPT_ROOT"])
DROP = Path(os.environ["RECEIPT_INTAKE"])
HOST = os.environ["RECEIPT_HOST"]
OWNER = os.environ["RECEIPT_OWNER"]
TOKEN = secrets.token_urlsafe(32)
AI = threading.BoundedSemaphore(1)
LABELS = {"complete": "자동 작성 완료", "review": "내가 확인할 것", "missing": "자료 부족"}


def action_for(month, row):
    reason = row["reason"]
    if row["bucket"] == "complete":
        return ""
    if "카드내역 필요" in reason:
        return f"{month}에 이 영수증을 결제한 카드의 이용내역을 등록하세요."
    if "필수값 확인 필요" in reason:
        return "원본을 보고 다음 값을 보완하세요 · " + reason.partition(":")[2].strip()
    if "PDF 필요" in reason:
        return "해당 거래의 원본 PDF를 추가하세요."
    if "원본을 읽지 못함" in reason or "연결된 영수증 필요" in reason:
        return "해당 거래의 읽을 수 있는 영수증 사진 또는 PDF를 추가하세요."
    return "검토표에서 확인하세요 · " + reason


def report(month, digest):
    file = ROOT / "data/auto_drafts" / (month + ".json")
    draft = json.loads(file.read_text()) if file.exists() else {}
    state = {"month": month, "counts": draft.get("counts", {}), "at": draft.get("at"), "items": []}
    actions = []
    for row in draft.get("items", []):
        if digest and row["id"] != "receipt:" + digest:
            continue
        action = action_for(month, row)
        if action and action not in actions:
            actions.append(action)
        state["items"].append({"status": LABELS.get(row["bucket"], row["bucket"]), "reason": row["reason"]})
    if digest:
        with sqlite3.connect((ROOT / "data/collection.sqlite3").as_uri() + "?mode=ro", uri=True) as db:
            indexed = db.execute("SELECT 1 FROM origins WHERE sha256=? AND folder_month=?", (digest, month)).fetchone()
        state["stage"] = state["items"][0]["status"] if indexed and state["items"] else "접수됨 · 초안 대기" if indexed else "파일 저장됨 · 수집 대기"
    progress = month_worker.read(ROOT, month)
    state["pipeline"] = progress.get("stage")
    state["workbook_ready"] = bool(progress.get("ok") and month_worker.workbook(ROOT, month).is_file())
    state["actions"] = actions
    if not actions and not state["items"] and not digest:
        state["actions"] = ["이 달의 영수증 사진 또는 PDF를 올리세요."] if not uploads(month) else []
    state["finished"] = bool(state["workbook_ready"] and state["items"] and all(i["status"] == LABELS["complete"] for i in state["items"]))
    return state


def uploads(month):
    folder = DROP / month
    rows = []
    for path in folder.glob("*"):
        if not re.fullmatch(r"[0-9a-f]{64}\.(?:jpg|png|pdf)", path.name) or path.is_symlink() or not path.is_file():
            continue
        stamp = datetime.fromtimestamp(path.stat().st_mtime)
        rows.append((stamp, {"id": path.stem, "name": stamp.strftime("%m.%d %H:%M") + " · " + path.suffix[1:].upper()}))
    return [row for _, row in sorted(rows, key=lambda pair: pair[0], reverse=True)]


def store_upload(month, ext, data):
    signatures = {"jpg": data.startswith(b"\xff\xd8\xff"), "png": data.startswith(b"\x89PNG\r\n\x1a\n"), "pdf": data.startswith(b"%PDF-")}
    if not signatures.get(ext):
        raise ValueError("JPG, PNG 또는 PDF 파일을 선택하세요.")
    digest = hashlib.sha256(data).hexdigest()
    folder = DROP / month
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (digest + "." + ext)
    with tempfile.NamedTemporaryFile(dir=folder, prefix=".upload-") as tmp:
        tmp.write(data)
        tmp.flush()
        try:
            os.link(tmp.name, target)
        except FileExistsError:
            if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
                raise ValueError("기존 파일 검증 실패")
    return digest


def answer(question, state):
    if not AI.acquire(False):
        raise ValueError("AI가 답변 중입니다. 잠시 후 다시 시도하세요.")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            prompt = "한국어 영수증 정산 도우미. 제공된 월별 기록만 근거로 답하고 미확인 사항을 명시한다. 도구 호출이나 변경은 수행하지 않는다. " + json.dumps({"record": state, "question": question}, ensure_ascii=False)
            proc = subprocess.run(["codex", "exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only", "--disable", "shell_tool", "--disable", "apps", "-o", "answer.txt", "-"], cwd=tmp, input=prompt, text=True, capture_output=True, timeout=100)
            if proc.returncode:
                raise ValueError("AI 연결 실패 · Mac의 Codex 로그인 및 사용 한도를 확인하세요.")
            return (Path(tmp) / "answer.txt").read_text()
    finally:
        AI.release()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, data, mime="application/json", code=200):
        payload = json.dumps(data, ensure_ascii=False).encode() if mime == "application/json" else data
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(payload)

    def handle_request(self):
        if self.headers.get("Tailscale-User-Login") != OWNER or self.headers.get("Host") not in {HOST, HOST + ":443"}:
            return self.send({}, code=403)
        url = urlsplit(self.path)
        args = parse_qs(url.query)
        month = args.get("month", [""])[0]
        digest = args.get("id", [""])[0]
        if self.command == "GET":
            assets = {"/": ("index.html", "text/html; charset=utf-8"), "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"), "/sw.js": ("sw.js","application/javascript"), "/icon192.png": ("icon192.png","image/png"), "/icon512.png": ("icon512.png","image/png")}
            if url.path in assets:
                name,mime = assets[url.path]
                return self.send((HERE/name).read_bytes(), mime)
            if url.path == "/session":
                return self.send({"token":TOKEN})
        if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", month) or (digest and not re.fullmatch(r"[0-9a-f]{64}",digest)):
            raise ValueError("월 또는 영수증 번호를 확인하세요.")
        if self.command == "GET" and url.path == "/workbook" and month_worker.read(ROOT, month).get("ok"):
            return self.send(month_worker.workbook(ROOT,month).read_bytes(),"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        if self.command == "GET" and url.path == "/uploads":
            return self.send(uploads(month))
        if self.command == "GET" and url.path == "/status":
            state = report(month,digest)
            if state["finished"]:
                task_context.finish(ROOT, month, digest)
            state["history"] = task_context.history(ROOT, month, digest)
            return self.send(state)
        if self.command == "POST":
            if self.headers.get("Origin") != "https://" + HOST or not secrets.compare_digest(self.headers.get("X-Receipt-Token",""),TOKEN):
                return self.send({}, code=403)
            limit = 16*1024*1024 if url.path == "/upload" else 4096
            size = int(self.headers.get("Content-Length",0))
            if not 0 < size <= limit:
                raise ValueError("파일은 최대 16 MB, 질문은 최대 4 KB입니다.")
            self.connection.settimeout(120)
            data = self.rfile.read(size)
            if len(data) != size:
                raise ValueError("전송이 중단됐습니다.")
            if url.path == "/upload":
                return self.send({"id":store_upload(month,args.get("ext",[""])[0],data)})
            if url.path == "/finish":
                task_context.finish(ROOT, month, digest)
                return self.send({"finished": True})
            if url.path in {"/ask", "/summary"}:
                state = report(month, digest)
                question = data.decode()
                token = None
                if url.path == "/ask" and not state["finished"]:
                    state["recent_conversation"] = task_context.history(ROOT, month, digest)
                    token = task_context.begin(ROOT, month, digest, question)
                reply = answer(question, state)
                if token:
                    task_context.append(ROOT, *token, reply)
                return self.send({"answer": reply})
        self.send({},code=404)

    def do_GET(self):
        try:
            self.handle_request()
        except ValueError as exc:
            self.send({"error":str(exc)},code=400)
        except Exception:
            self.send({"error":"처리 실패 · 잠시 후 다시 확인하세요."},code=503)
    do_POST = do_GET


if __name__ == "__main__":
    def clean_contexts():
        while True:
            try:
                for month, receipt in task_context.active(ROOT):
                    if report(month, receipt)["finished"]:
                        task_context.finish(ROOT, month, receipt)
            except (ValueError, OSError, sqlite3.Error):
                pass
            threading.Event().wait(60)

    threading.Thread(target=clean_contexts, daemon=True).start()
    month_worker.start(ROOT, DROP)
    ThreadingHTTPServer(("127.0.0.1", 8793), Handler).serve_forever()
