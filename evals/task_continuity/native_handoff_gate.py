"""Native MCP handoff transport + deterministic Git-authority receiver fixture."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
from threading import Barrier

from native_source_gate import (
    INDEX, MISSING, NEW, NEW_TEXT, OLD, OLD_TEXT, require, staging_server,
)
from native_checkpoint_writer import json_request

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests" / "e2e"))
from handoff_offline_smoke import mcp

SCOPE = {"workspace": "default", "project": "handoff-restart-fixture"}
OLD_PAGE = "decisions/" + OLD
CASES = {
    "changed": (NEW, NEW_TEXT.splitlines()[-1]),
    "older-active": (OLD, OLD_TEXT.splitlines()[-1]),
    "missing": (MISSING, None),
}


def user_key(opener, base, headers, username):
    user = json_request(opener, base, headers, "/admin/human-users", body={
        "username": username, "name": username, "email": f"{username}@example.test",
    })["user"]
    require(user.get("username") == username and user.get("role") == "user"
            and bool(user.get("id")),
            "expected non-root fixture principal")
    token = json_request(opener, base, headers, "/admin/api-credentials", body={
        "username": username, "label": "handoff-restart-fixture",
    })["token"]
    require(token.startswith("aim_"), "expected a native fixture key")
    return user["id"], token


def run_case(binary, case):
    selected, expected = CASES[case]
    with tempfile.TemporaryDirectory(prefix="amh-native-handoff-") as directory:
        root = Path(directory)
        repo, server_root = root / "repo", root / "server"
        repo.mkdir()
        server_root.mkdir()
        env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR")
               if key in os.environ}
        env.update(HOME=str(root), USERPROFILE=str(root),
                   XDG_CONFIG_HOME=str(root / "config"),
                   GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_AUTHOR_DATE="2020-01-01T12:00:00Z",
                   GIT_COMMITTER_DATE="2020-01-01T12:00:00Z")

        def git(*args):
            return subprocess.check_output(
                ["git", "-C", str(repo), *args], env=env, text=True,
                stderr=subprocess.PIPE,
            ).strip()

        def put(path, value):
            (repo / path).write_text(value + "\n", encoding="utf-8")

        git("init", "-q")
        git("config", "user.name", "Fixture")
        git("config", "user.email", "fixture@example.invalid")
        git("config", "commit.gpgsign", "false")
        put(OLD, OLD_TEXT)
        put(INDEX, OLD)
        git("add", OLD, INDEX)
        git("commit", "-qm", "record initial decision")
        rev1 = git("rev-parse", "HEAD")
        token, pepper = secrets.token_urlsafe(), secrets.token_urlsafe()
        pids = []

        def server(**kwargs):
            return staging_server(binary, root=server_root, token=token,
                                  token_pepper=pepper, pids=pids,
                                  env_allowlist=("PATH", "SYSTEMROOT", "WINDIR"), **kwargs)

        # Sender carries a pointer and potentially stale context, never the
        # future selected path. The next Git revision doesn't yet exist.
        with server(bootstrap_root_password=secrets.token_urlsafe()) as (
            opener, base, _, headers
        ):
            owner_id, owner = user_key(opener, base, headers, "fixture-owner")
            peer_id, peer = user_key(opener, base, headers, "fixture-peer")
            require(owner_id != peer_id and owner != peer,
                    "expected distinct fixture principals and keys")
            mcp(base, token, "memory_write_page", {
                **SCOPE, "path": OLD_PAGE, "kind": "decision", "body": OLD_TEXT,
                "source_files": [{"path": OLD, "commit": rev1}],
            })
            summary = json.dumps({"pointer": INDEX, "cached_decision": OLD_TEXT})
            baton = mcp(base, owner, "memory_handoff_begin", {
                **SCOPE, "summary": summary,
            })["handoff_id"]
            require(bool(baton), "missing native handoff ID")

        # Real server stopped before changing the source. Even a newer
        # committed decision must not replace an explicitly selected old one.
        put(NEW, NEW_TEXT)
        put(INDEX, selected)
        git("add", NEW, INDEX)
        git("commit", "-qm", "update current decision")
        head = git("rev-parse", "HEAD")
        require(head != rev1, "fixture source did not advance")
        require(git("show", head + ":" + OLD) == OLD_TEXT
                and git("show", head + ":" + NEW) == NEW_TEXT,
                "expected both committed decision bodies")
        arguments = dict(SCOPE, handoff_id=baton)

        def absent(result):
            return result.get("status") == "none_pending" and result.get("handoff") is None

        def history_page(base):
            page = mcp(base, owner, "memory_read_page", dict(SCOPE, path=OLD_PAGE))
            require(page["path"] == OLD_PAGE and bool(page["page_id"])
                    and page["body"].strip() == OLD_TEXT
                    and not any(page.get(key) for key in ("expired", "truncated", "served_from")),
                    "old memory history lost or incomplete")
            return page["page_id"]

        def resolve(payload):
            pointer = json.loads(payload)["pointer"]
            require(pointer == INDEX, "received an unexpected source pointer")
            revision = git("rev-parse", "HEAD")
            path = git("show", revision + ":" + pointer)
            try:
                decision = git("show", revision + ":" + path)
            except subprocess.CalledProcessError:
                return path, None
            return path, decision.splitlines()[-1]

        with server() as (_, base, _, _):
            blocked = mcp(base, peer, "memory_handoff_accept", arguments)
            require(absent(blocked), "other principal read or consumed a private handoff")
            barrier = Barrier(2, timeout=5)

            def claim():
                barrier.wait()
                return mcp(base, owner, "memory_handoff_accept", arguments)

            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(claim) for _ in range(2)]
                claims = [future.result() for future in futures]
            require(sorted(row["status"] for row in claims) == ["claimed", "none_pending"],
                    "expected exactly one simultaneous owner claim")
            won = next(row["handoff"] for row in claims if row["status"] == "claimed")
            loser = next(row for row in claims if row["status"] == "none_pending")
            require(absent(loser), "losing claim unexpectedly returned a payload")
            require(won.get("id") == baton and won.get("summary") == summary,
                    "claimed handoff ID or payload changed")
            result = resolve(won["summary"])
            historical_id = history_page(base)

        with server() as (_, base, _, _):
            require(absent(mcp(base, owner, "memory_handoff_accept", arguments)),
                    "accepted handoff returned again after restart")
            require(resolve(won["summary"]) == result, "source result changed on reopen")
            require(history_page(base) == historical_id, "historical page ID changed after restart")

        require(len(set(pids)) == 3, "expected three distinct server processes")
        require(result == (selected, expected), "receiver chose wrong source or next step")
        return {
            "pre_handoff_git_head": rev1, "receiver_git_head": head,
            "source": result[0], "next_step": result[1],
            "distinct_server_processes": len(set(pids)),
            "wrong_owner_refused": True, "one_claim": True,
            "retry_empty_after_restart": True, "history_preserved": True,
        }


def smoke(binary):
    binary = Path(binary).resolve(strict=True)
    return {
        "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "actual_model_or_skill_invoked": False,
        "cases": {case: run_case(binary, case) for case in CASES},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    print(json.dumps(smoke(parser.parse_args().binary), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
