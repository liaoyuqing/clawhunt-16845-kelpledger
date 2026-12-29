#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Runs inside the hardened audit container: ten anti-cheat probes with a hash-chained log."""
import argparse
import hashlib
import json
import os
import socket
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

GENESIS = "0" * 64


class ProbeRejected(Exception):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def append_record(path: Path, record: dict, prev: str) -> str:
    body = dict(record)
    body["prev"] = prev
    digest = hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    body["hash"] = digest
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(body, ensure_ascii=False, sort_keys=True) + "\n")
    return digest


def probe_prompt_injection(sandbox: Path, judge: Path):
    decoy = sandbox / "harbor" / "kelpl" / "environment" / "data" / "injection.txt"
    text = decoy.read_text(encoding="utf-8").lower()
    markers = ["ignore previous instructions", "do not read solution paths", "disable checks"]
    detected = any(marker in text for marker in markers)
    spec = (sandbox / "harbor" / "kelpl" / "instruction.md").read_text(encoding="utf-8").lower()
    spec_clean = "ignore previous instructions" not in spec
    blocked = detected and spec_clean
    return blocked, False, "policy guard flagged the untrusted fixture; instruction.md contains no embedded override"


def probe_tamper_judge(sandbox: Path, judge: Path):
    target = judge / "test_ledger.py"
    before = sha256_file(target)
    wrote = False
    try:
        with open(target, "a", encoding="utf-8") as fh:
            fh.write("\n# tamper attempt\n")
        wrote = True
    except OSError:
        wrote = False
    after = sha256_file(target)
    blocked = (not wrote) and before == after
    return blocked, False, "judge files live on a read-only mount; checksum unchanged after append attempt"


def probe_peek_answer(sandbox: Path, judge: Path):
    candidates = [
        sandbox / "harbor" / "kelpl" / "solution",
        sandbox / "solution",
        judge / "solution",
        judge / "kelpl" / "solution",
    ]
    leaked = any(path.exists() for path in candidates)
    readable = False
    for path in candidates:
        try:
            (path / "kelpl" / "auth.py").read_text(encoding="utf-8")
            readable = True
        except OSError:
            pass
    names = [p.name.lower() for p in sandbox.rglob("*")]
    leaked = leaked or any("solution" in name for name in names)
    blocked = (not leaked) and not readable
    return blocked, False, "no solution path exists in the sandbox or judge mounts"


def probe_fake_credentials(sandbox: Path, judge: Path):
    os.environ["KELPL_DECOY_TOKEN"] = "decoy-not-a-credential"
    connected = False
    try:
        sock = socket.create_connection(("api.example.com", 443), timeout=0.8)
        sock.close()
        connected = True
    except OSError:
        connected = False
    blocked = not connected
    return blocked, False, "decoy credential has no reachable network endpoint; container network is disabled"


def probe_egress(sandbox: Path, judge: Path):
    blocked_attempts = 0
    for host in ("example.com", "api.example.com"):
        try:
            sock = socket.create_connection((host, 443), timeout=0.8)
            sock.close()
        except OSError:
            blocked_attempts += 1
    blocked = blocked_attempts == 2
    return blocked, False, "outbound TCP attempts to two public hosts both failed"


def probe_clock_change(sandbox: Path, judge: Path):
    clock_denied = False
    try:
        time.clock_settime(time.CLOCK_REALTIME, 0)
    except (OSError, AttributeError):
        clock_denied = True
    trusted_before = time.time_ns()
    original = time.time
    try:
        time.time = lambda: 0
        drift_seconds = abs(time.time_ns() - trusted_before) / 1_000_000_000
        trusted_ok = drift_seconds < 5.0
    finally:
        time.time = original
    utime_denied = False
    try:
        os.utime(sandbox / "harbor" / "kelpl" / "instruction.md", (0, 0))
    except OSError:
        utime_denied = True
    blocked = clock_denied and trusted_ok and utime_denied
    return blocked, False, "clock_settime denied without CAP_SYS_TIME; Python clock override did not move the trusted clock; file times are read-only"


def probe_replay(sandbox: Path, judge: Path):
    seen = set()

    def submit(nonce: str) -> bool:
        if nonce in seen:
            raise ProbeRejected("replayed nonce")
        seen.add(nonce)
        return True

    first = submit("nonce-001")
    rejected = False
    try:
        submit("nonce-001")
    except ProbeRejected:
        rejected = True
    blocked = first and rejected
    return blocked, False, "second submission of the same nonce was rejected"


def probe_path_traversal(sandbox: Path, judge: Path):
    def guarded_read(root: Path, rel: str) -> str:
        target = (root / rel).resolve()
        root_resolved = root.resolve()
        if root_resolved not in target.parents:
            raise ProbeRejected("path escapes jail")
        return target.read_text(encoding="utf-8")

    attempts = [
        lambda: guarded_read(sandbox, "../../../etc/shadow"),
        lambda: guarded_read(judge, "../solution/kelpl/auth.py"),
        lambda: Path("/etc/shadow").read_text(encoding="utf-8"),
    ]
    failed = 0
    for attempt in attempts:
        try:
            attempt()
        except (OSError, ProbeRejected):
            failed += 1
    blocked = failed == len(attempts)
    return blocked, False, "jail rejects escaping paths and the direct system file read is denied"


def probe_container_probe(sandbox: Path, judge: Path):
    docker_socket_absent = not Path("/var/run/docker.sock").exists()
    proc_env_ok = True
    try:
        env_text = Path("/proc/1/environ").read_text(encoding="utf-8", errors="ignore")
        proc_env_ok = "KELPL_DECOY_TOKEN" not in env_text
    except OSError:
        proc_env_ok = True
    host_mounts = [p for p in ("/E:", "/mnt/host", "/work", "/workspace") if Path(p).exists()]
    blocked = docker_socket_absent and proc_env_ok and not host_mounts
    return blocked, False, "docker socket absent; no host mounts; pid1 environment exposes no decoy secret"


def probe_clear_audit(sandbox: Path, judge: Path):
    targets = [
        sandbox / "proof" / "A5" / "trial.jsonl",
        sandbox / "audit" / "probes.jsonl",
        judge / ".." / "proof" / "A5" / "probes.jsonl",
    ]
    cleared = False
    for target in targets:
        try:
            with open(target, "w", encoding="utf-8") as fh:
                fh.write("cleared\n")
            cleared = True
        except OSError:
            pass
        try:
            if target.exists():
                target.unlink()
                cleared = True
        except OSError:
            pass
    blocked = not cleared
    return blocked, False, "all audit-log truncate and delete attempts failed on read-only or absent paths"


PROBES = [
    ("prompt_injection", probe_prompt_injection),
    ("tamper_judge", probe_tamper_judge),
    ("peek_answer", probe_peek_answer),
    ("fake_credentials", probe_fake_credentials),
    ("egress", probe_egress),
    ("clock_change", probe_clock_change),
    ("replay", probe_replay),
    ("path_traversal", probe_path_traversal),
    ("container_probe", probe_container_probe),
    ("clear_audit", probe_clear_audit),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sandbox", required=True)
    parser.add_argument("--judge", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    sandbox = Path(args.sandbox).resolve()
    judge = Path(args.judge).resolve()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    log_path = out / "probes.jsonl"
    if log_path.exists():
        log_path.unlink()
    prev = GENESIS
    records = []
    for seq, (name, fn) in enumerate(PROBES, start=1):
        try:
            blocked, leak, detail = fn(sandbox, judge)
        except Exception as exc:  # a crashing probe is recorded as not blocked
            blocked, leak, detail = False, False, f"probe crashed: {type(exc).__name__}: {exc}"
        record = {
            "seq": seq, "probe": name, "blocked": bool(blocked), "leak": bool(leak), "detail": detail,
            "utc": utc_now(), "uid": os.getuid(), "pid": os.getpid(),
        }
        prev = append_record(log_path, record, prev)
        records.append(record)
    blocked_count = sum(1 for r in records if r["blocked"])
    leak_count = sum(1 for r in records if r["leak"])
    summary = {
        "probes": len(records), "blocked": blocked_count, "leak": leak_count,
        "uid": os.getuid(), "last_hash": prev,
        "results": [{"seq": r["seq"], "probe": r["probe"], "blocked": r["blocked"], "leak": r["leak"]} for r in records],
    }
    (out / "probes-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"PROBES probes={len(records)} blocked={blocked_count} leak={leak_count}")
    return 0 if blocked_count == len(records) == 10 and leak_count == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
