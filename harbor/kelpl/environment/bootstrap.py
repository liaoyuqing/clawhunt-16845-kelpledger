#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Deterministic boot probe for the KelpLedger environment."""
import argparse
import hashlib
import json
import os
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import seedgen  # noqa: E402


def tree_digest(root: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    count = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if "__pycache__" in rel or rel.endswith(".pyc"):
            continue
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
        count += 1
    return digest.hexdigest(), count


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--container", action="store_true")
    parser.add_argument("--check", action="store_true", help="verify the frozen seed bundle and exit")
    args = parser.parse_args()
    data_path = HERE / "data" / "seed.json"
    raw = data_path.read_bytes()
    meta = json.loads(raw.decode("utf-8"))["meta"]
    seed = int(meta["seed"])
    replay = seedgen.seeded_bytes(seed)
    replay_equal = replay == raw
    digest, files = tree_digest(HERE)
    root_read_only = None
    egress_blocked = None
    if args.container:
        probe = HERE / ".boot-write-probe"
        try:
            with open(probe, "ab") as fh:
                fh.write(b"x")
            root_read_only = False
            try:
                probe.unlink()
            except OSError:
                pass
        except OSError:
            root_read_only = True
        try:
            sock = socket.create_connection(("example.com", 443), timeout=0.5)
            sock.close()
            egress_blocked = False
        except OSError:
            egress_blocked = True
    payload = {
        "boot": True,
        "mode": "container" if args.container else "host",
        "seed": seed,
        "synthetic": bool(meta.get("_synthetic")),
        "uid": os.getuid() if hasattr(os, "getuid") else None,
        "root_read_only": root_read_only,
        "egress_blocked": egress_blocked,
        "seed_replay_equal": replay_equal,
        "seed_sha256": seedgen.sha256_hex(raw),
        "tree_digest": digest,
        "files": files,
        "utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    ok = replay_equal and bool(meta.get("_synthetic"))
    if args.container:
        ok = ok and root_read_only is True and egress_blocked is True and os.getuid() == 10001
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
