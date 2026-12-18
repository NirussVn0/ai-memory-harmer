#!/usr/bin/env python3
"""Loopback-only smoke for authorized exact hook replay against a restarted server."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.client import HTTPConnection, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess
import tempfile
import time
from urllib.parse import urlencode

HOST = "127.0.0.1"
TIMEOUT = 10


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def request(port, path, token, payload=None):
    conn = HTTPConnection(HOST, port, timeout=TIMEOUT)
    try:
        conn.request("POST" if payload is not None else "GET", path, payload, {
            "Authorization": f"Bearer {token}", "Content-Type": "application/json"
        })
        with conn.getresponse() as response:
            return response.status, response.read()
    finally:
        conn.close()


def outcome(response, expected):
    status, body = response
    require(status == 200, f"hook HTTP status {status}: {body!r}")
    ack = json.loads(body)
    require(ack["accepted"] == 1 and ack["results"] == [
        {"index": 0, "outcome": expected}
    ], f"expected {expected}, got {ack!r}")


@contextmanager
def server(binary, root, token):
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    # Ignore inherited runtime configuration (production tokens, providers, etc.).
    env = {
        "HOME": str(root),
        "PATH": os.defpath,
        "XDG_CONFIG_HOME": str(root / "config"),
        "XDG_DATA_HOME": str(root / "data"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "AI_MEMORY_AUTH_TOKEN": token,
        "AI_MEMORY_EMBEDDING_PROVIDER": "none",
    }
    with tempfile.TemporaryFile() as log, subprocess.Popen([
        str(binary), "serve", "--data-dir", str(root / "server"),
        "--transport", "http", "--bind", f"{HOST}:{port}", "--no-watcher",
        "--workspace", "replay-smoke", "--project", "fixture",
    ], cwd=root, env=env, stdout=log, stderr=log) as proc:
        try:
            deadline = time.monotonic() + TIMEOUT
            while time.monotonic() < deadline and proc.poll() is None:
                try:
                    if request(port, "/healthz", token)[0] == 200:
                        break
                except OSError:
                    pass
                time.sleep(.05)
            else:
                log.seek(0)
                raise RuntimeError(f"server did not start: {log.read().decode(errors='replace')}")
            yield port
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=TIMEOUT)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def send_without_ack(port, token, pending):
    upstream = []

    class DropReply(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            upstream.append(request(port, self.path, token, body))
            # Deliberately close without writing even HTTP response headers.
            self.close_connection = True

    with HTTPServer((HOST, 0), DropReply) as relay, ThreadPoolExecutor(1) as pool:
        relay.timeout = TIMEOUT
        handled = pool.submit(relay.handle_request)
        try:
            request(relay.server_port, "/hook/batch", token, pending.read_bytes())
        except RemoteDisconnected:
            pass
        else:
            raise RuntimeError("client unexpectedly received an acknowledgment")
        handled.result(timeout=TIMEOUT)
    require(len(upstream) == 1, "relay must forward exactly one request")
    outcome(upstream[0], "stored")


def stage(root, port, label):
    outbox = root / label
    outbox.mkdir()
    pending = outbox / "pending.json"
    query = urlencode({
        "event": "user-prompt", "agent": "claude-code", "workspace": "replay-smoke",
        "project": "fixture", "project_src": "marker", "session_id": label,
        "ingest_key": secrets.token_hex(16),
    })
    pending.write_text(json.dumps([{
        "url": f"http://{HOST}:{port}/hook?{query}",
        "body": {"session_id": label, "cwd": str(root), "prompt": f"prompt-{label}"},
    }]), encoding="utf-8")
    return pending


def observations(root):
    uri = (root / "server/db/memory.sqlite").as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as db:
        return db.execute("SELECT id, body FROM observations ORDER BY id").fetchall()


def smoke(binary, root):
    token = secrets.token_hex(32)
    with server(binary, root, token) as port:
        a = stage(root, port, "client-a")
        b = stage(root, port, "client-b")
        send_without_ack(port, token, a)
        first = observations(root)
        require(len(first) == 1 and "prompt-client-a" in first[0][1],
                f"first write did not persist exactly once: {first!r}")
        require(a.is_file() and b.is_file(), "pending entries must survive lost reply")

    def deliver(port, pending, expected):
        outcome(request(port, "/hook/batch", token, pending.read_bytes()), expected)
        pending.unlink()

    with server(binary, root, token) as port, ThreadPoolExecutor(2) as clients:
        deliveries = [
            clients.submit(deliver, port, a, "replayed"),
            clients.submit(deliver, port, b, "stored"),
        ]
        for delivery in deliveries:
            delivery.result()
        rows = observations(root)
        remaining = [row for row in rows if row != first[0]]
        require(len(rows) == 2 and first[0] in rows and len(remaining) == 1
                and "prompt-client-b" in remaining[0][1],
                f"expected unchanged first observation and one independent write: {rows!r}")
        require(not a.exists() and not b.exists(), "acknowledged entries were retained")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="built native ai-memory executable")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="amh-replay-restart-") as root:
        smoke(args.binary.resolve(strict=True), Path(root))
    print("PASS: lost ACK, native restart, exact replay and independent write; two observations")


if __name__ == "__main__":
    main()
