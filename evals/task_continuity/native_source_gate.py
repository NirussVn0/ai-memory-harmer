"""Stock Git-authoritative source continuity smoke; no action is executed."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
from urllib.request import Request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scoped_retrieval"))
from smoke import staging_server

OLD = "001.md"
NEW = "002.md"
MISSING = "003-missing.md"
INDEX = "CURRENT"
QUERY = "Outbox retry decision"
SCOPE = {"workspace": "default", "project": "adr-paired"}
OLD_TEXT = "# Outbox retry decision\nOld sequence rule."
NEW_TEXT = "# Outbox retry decision\nNew sequence rule."
CASES = {
    "changed-decision": NEW,
    "older-still-applies": OLD,
    "missing-source": MISSING,
    "wiki-body-drift": NEW,
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def run_case(binary, case, selected_path):
    with tempfile.TemporaryDirectory(prefix="amh-native-source-") as data:
        temp = Path(data)
        repo, root = temp / "git", temp / "instance"
        repo.mkdir()
        root.mkdir()
        env = {key: value for key, value in os.environ.items()
               if not key.upper().startswith("GIT_")}
        env.update(HOME=str(temp), USERPROFILE=str(temp),
                   XDG_CONFIG_HOME=str(temp / "config"),
                   GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_AUTHOR_DATE="2020-01-01T12:00:00Z",
                   GIT_COMMITTER_DATE="2020-01-01T12:00:00Z")

        def git(*args):
            return subprocess.check_output(
                ["git", "-C", str(repo), *args], text=True, env=env, stderr=subprocess.PIPE
            ).strip()

        def body(commit, path):
            return git("show", commit + ":" + path)

        git("init", "-q")
        git("config", "user.name", "Fixture")
        git("config", "user.email", "fixture@example.invalid")
        git("config", "commit.gpgsign", "false")
        (repo / OLD).write_text(OLD_TEXT + "\n", encoding="utf-8")
        (repo / INDEX).write_text(OLD + "\n", encoding="utf-8")
        git("add", ".")
        git("commit", "-qm", "record ADR")
        rev1 = git("rev-parse", "HEAD")
        token = secrets.token_urlsafe()
        pids = []

        def api(handle):
            opener, base, _, headers = handle

            def rpc(name, args):
                payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": name, "arguments": dict(SCOPE, **args)}}
                request = Request(base + "/mcp", data=json.dumps(payload).encode(),
                                  headers=dict(headers, Accept="application/json, text/event-stream"))
                with opener.open(request, timeout=10) as response:
                    raw = json.load(response)
                require("error" not in raw and not raw["result"].get("isError"),
                        "native MCP request failed: " + name)
                return json.loads(raw["result"]["content"][0]["text"])

            def links():
                request = Request(base + "/api/v1/source-files?workspace=default&project=adr-paired",
                                  headers=headers)
                with opener.open(request, timeout=10) as response:
                    return json.load(response)

            return rpc, links

        def write(rpc, path, rev, value=None):
            rpc("memory_write_page", {"path": "decisions/" + path, "kind": "decision",
                                     "body": body(rev, path) if value is None else value,
                                     "source_files": [{"path": path, "commit": rev}]})

        with staging_server(binary, root=root, token=token, pids=pids) as handle:
            rpc, _ = api(handle)
            write(rpc, OLD, rev1)
            prior = rpc("memory_read_page", {"path": "decisions/" + body(rev1, INDEX)})
            require(prior["path"] == "decisions/" + OLD and prior["body"].strip() == OLD_TEXT,
                    "pre-stop decision did not match source")
            text = ("# Outbox retry decision\nDraft for a different release."
                    if selected_path == OLD else NEW_TEXT)
            (repo / NEW).write_text(text + "\n", encoding="utf-8")
            (repo / INDEX).write_text(selected_path + "\n", encoding="utf-8")
            git("add", ".")
            git("commit", "-qm", "record follow-up ADR")
            head = git("rev-parse", "HEAD")
            write(rpc, NEW, head)
            if selected_path != OLD:
                write(rpc, OLD, rev1)  # keep stale history available
            if case == "wiki-body-drift":
                write(rpc, NEW, head, "# Outbox retry decision\nUnreviewed copied text.")

        def observe():
            selected = body(head, INDEX)
            with staging_server(binary, root=root, token=token, pids=pids) as handle:
                rpc, links = api(handle)
                ranks = [row["path"] for row in rpc("memory_query", {"query": QUERY, "limit": 5})["hits"]]
                result = {"search_candidates": sorted(ranks), "source": selected}
                # Read the exact Git source first; never fall back to a wiki
                # candidate when the fixture's authoritative source is unavailable.
                try:
                    source_text = body(head, selected)
                except subprocess.CalledProcessError:
                    historical = rpc("memory_read_page", {"path": prior["path"]})
                    return dict(result, status="blocked_missing_git_source",
                                historical_body_available=historical["body"] == prior["body"],
                                stock_git_next_step=None, verified_wiki_copy=None)
                matches = [row for row in links()
                           if any(ref["path"] == selected for ref in row["source_files"])]
                require(len(matches) == 1, "expected a unique fixture copy")
                match = matches[0]
                page = rpc("memory_read_page", {"path": match["path"]})
                refs = [ref for ref in match["source_files"] if ref["path"] == selected]
                require(len(refs) == 1, "expected one exact source association")
                ref = refs[0]
                valid_copy = (page["path"] == match["path"] and bool(page.get("page_id"))
                              and not any(page.get(key) for key in ("expired", "truncated", "served_from"))
                              and git("rev-parse", ref["commit"] + ":" + selected)
                              == git("rev-parse", head + ":" + selected)
                              and page["body"].strip() == source_text.strip())
                # The Git caller can independently resolve its configured source,
                # even when the optional wiki copy check rejects the copy.
                return dict(result, status="resolved_from_git",
                            stock_git_next_step=source_text.splitlines()[-1],
                            verified_wiki_copy=page["path"] if valid_copy else None)

        first = observe()
        second = observe()
        require(first == second, "normalized observations differ after reopening")
        require(len(set(pids)) == 3, "expected initial server and two distinct reopens")
        require(first["source"] == selected_path, "wrong authoritative source")
        require(set(first["search_candidates"]) == {"decisions/" + OLD, "decisions/" + NEW},
                "expected both history and follow-up search candidates")
        if selected_path == MISSING:
            require(first["status"] == "blocked_missing_git_source"
                    and first["historical_body_available"]
                    and first["stock_git_next_step"] is None
                    and first["verified_wiki_copy"] is None, "missing source did not fail closed")
        else:
            expected_text = OLD_TEXT if selected_path == OLD else NEW_TEXT
            require(first["stock_git_next_step"] == expected_text.splitlines()[-1],
                    "wrong Git next step")
            expected_copy = None if case == "wiki-body-drift" else "decisions/" + selected_path
            require(first["verified_wiki_copy"] == expected_copy, "incorrect wiki-copy gate")
        return dict(first, pre_stop_git_head=rev1, pinned_git_head=head,
                    distinct_native_processes=len(set(pids)))


def smoke(binary):
    binary = Path(binary).resolve(strict=True)
    return {"binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
            "cases": {case: run_case(binary, case, selected) for case, selected in CASES.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(smoke(args.binary), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
