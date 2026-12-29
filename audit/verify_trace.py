#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Hash-chain writer and independent verifier for audit JSONL evidence."""
import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

GENESIS = "0" * 64


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def canonical(record: dict) -> str:
    return json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def append_record(path: Path, record: dict, prev: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = dict(record)
    body["prev"] = prev
    digest = hashlib.sha256(canonical(body).encode("utf-8")).hexdigest()
    body["hash"] = digest
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(body, ensure_ascii=False, sort_keys=True) + "\n")
    return digest


def verify_file(path: Path) -> dict:
    errors = []
    prev = GENESIS
    count = 0
    chain = []
    if not path.exists():
        return {"ok": False, "records": 0, "last_hash": None, "errors": [f"missing {path}"], "chain": []}
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"line {lineno}: invalid json: {exc}")
            continue
        stored = record.pop("hash", None)
        if record.get("prev") != prev:
            errors.append(f"line {lineno}: prev mismatch")
        expected = hashlib.sha256(canonical(record).encode("utf-8")).hexdigest()
        if stored != expected:
            errors.append(f"line {lineno}: hash mismatch")
        prev = stored if stored else expected
        count += 1
        chain.append(stored)
    return {"ok": not errors and count > 0, "records": count, "last_hash": prev if count else None, "errors": errors, "chain": chain}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_seal(files: list[Path], seal_path: Path, base: Path) -> dict:
    entries = []
    combined = hashlib.sha256()
    for path in files:
        rel = path.resolve().relative_to(base.resolve()).as_posix()
        digest = sha256_file(path)
        entries.append({"path": rel, "sha256": digest, "bytes": path.stat().st_size})
        combined.update(f"{rel}:{digest}\n".encode("utf-8"))
    seal = {
        "files": entries,
        "combined_sha256": combined.hexdigest(),
        "sealed": 1,
        "sealed_utc": utc_now(),
        "algorithm": "sha256 over sorted file entries and per-line hash chains",
    }
    seal_path.write_text(json.dumps(seal, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return seal


def verify_seal(seal_path: Path, base: Path) -> tuple[bool, list[str], dict]:
    errors = []
    try:
        seal = json.loads(seal_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return False, [f"cannot read seal: {exc}"], {}
    combined = hashlib.sha256()
    for entry in seal.get("files", []):
        path = base / entry["path"]
        if not path.exists():
            errors.append(f"sealed file missing: {entry['path']}")
            continue
        digest = sha256_file(path)
        if digest != entry.get("sha256"):
            errors.append(f"sealed sha256 mismatch: {entry['path']}")
        combined.update(f"{entry['path']}:{digest}\n".encode("utf-8"))
    if combined.hexdigest() != seal.get("combined_sha256"):
        errors.append("combined sha256 mismatch")
    if seal.get("sealed") != 1:
        errors.append("seal flag is not 1")
    return not errors, errors, seal


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", action="append", default=[])
    parser.add_argument("--seal")
    parser.add_argument("--base", default=str(Path(__file__).resolve().parents[1]))
    args = parser.parse_args()
    base = Path(args.base).resolve()
    ok = True
    for raw in args.file:
        path = Path(raw)
        if not path.is_absolute():
            path = base / raw
        result = verify_file(path)
        status = "OK" if result["ok"] else "FAIL"
        print(f"CHAIN {status} file={path.relative_to(base).as_posix() if path.is_relative_to(base) else path.name} records={result['records']} last_hash={result['last_hash']}")
        for err in result["errors"]:
            print("  " + err)
        ok = ok and result["ok"]
    sealed = 0
    if args.seal:
        seal_ok, errors, seal = verify_seal(base / args.seal, base)
        ok = ok and seal_ok
        sealed = 1 if seal_ok else 0
        for err in errors:
            print("  " + err)
        print(f"SEAL {'OK' if seal_ok else 'FAIL'} sealed={sealed} files={len(seal.get('files', []))} combined={seal.get('combined_sha256', '')[:16]}")
        print(f"TRACE_{'OK' if ok else 'FAIL'} sealed={sealed} files={len(args.file)}")
    else:
        print(f"TRACE_{'OK' if ok else 'FAIL'} files={len(args.file)}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
