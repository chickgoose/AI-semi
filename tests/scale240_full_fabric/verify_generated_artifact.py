#!/usr/bin/env python3
"""Fail closed unless a generated full-fabric artifact matches its manifest."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
from typing import Any, Dict, Iterable, Optional


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST = ROOT / "rtl" / "scale240" / "scale240_full_fabric_manifest.json"
EXPECTED_SCHEMA = "scale240.full_fabric_manifest.v1"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fail(message: str) -> None:
    raise ValueError(message)


def require_integer(mapping: Dict[str, Any], key: str) -> int:
    value = mapping.get(key)
    if not isinstance(value, int) or isinstance(value, bool):
        fail(f"manifest {key} must be an integer")
    return value


def verify_sources(entries: Any) -> None:
    if not isinstance(entries, list) or not entries:
        fail("manifest sources must be a non-empty list")
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict):
            fail("manifest source entry must be an object")
        relative_text = entry.get("path")
        expected_sha = entry.get("sha256")
        if not isinstance(relative_text, str) or not relative_text:
            fail("manifest source path must be a non-empty string")
        relative = Path(relative_text)
        if relative.is_absolute() or ".." in relative.parts:
            fail(f"manifest source path is not repository-relative: {relative_text}")
        if relative_text in seen:
            fail(f"duplicate manifest source path: {relative_text}")
        seen.add(relative_text)
        source_path = ROOT / relative
        if not source_path.is_file():
            fail(f"manifest source is missing: {relative_text}")
        actual_sha = sha256_bytes(source_path.read_bytes())
        if actual_sha != expected_sha:
            fail(
                f"source SHA-256 mismatch for {relative_text}: "
                f"expected {expected_sha}, got {actual_sha}"
            )


def verify_artifact(artifact_path: Path, manifest_path: Path) -> Dict[str, Any]:
    manifest_bytes = manifest_path.read_bytes()
    try:
        manifest = json.loads(manifest_bytes)
    except json.JSONDecodeError as error:
        fail(f"manifest JSON is invalid: {error}")
    if not isinstance(manifest, dict):
        fail("manifest root must be an object")
    canonical = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode("utf-8")
    if manifest_bytes != canonical:
        fail("manifest is not canonical sorted/indented JSON with terminal LF")
    if manifest.get("schema") != EXPECTED_SCHEMA:
        fail(f"unexpected manifest schema: {manifest.get('schema')!r}")

    artifact = manifest.get("generated_artifact")
    if not isinstance(artifact, dict):
        fail("manifest generated_artifact must be an object")
    if artifact.get("committed") is not False:
        fail("manifest must mark the generated artifact as uncommitted")
    if artifact_path.name != artifact.get("name"):
        fail(
            f"artifact name mismatch: expected {artifact.get('name')!r}, "
            f"got {artifact_path.name!r}"
        )
    generated = artifact_path.read_bytes()
    if not generated.endswith(b"\n") or b"\r" in generated:
        fail("generated artifact must use LF endings and a terminal newline")

    expected_sha = artifact.get("sha256")
    actual_sha = sha256_bytes(generated)
    if actual_sha != expected_sha:
        fail(f"artifact SHA-256 mismatch: expected {expected_sha}, got {actual_sha}")
    expected_bytes = require_integer(artifact, "bytes")
    if len(generated) != expected_bytes:
        fail(f"artifact byte count mismatch: expected {expected_bytes}, got {len(generated)}")
    expected_lines = require_integer(artifact, "lines")
    actual_lines = len(generated.splitlines())
    if actual_lines != expected_lines:
        fail(f"artifact line count mismatch: expected {expected_lines}, got {actual_lines}")

    verify_sources(manifest.get("sources"))
    return {
        "bytes": len(generated),
        "lines": actual_lines,
        "sha256": actual_sha,
    }


def main(argv: Optional[Iterable[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", required=True, type=Path)
    parser.add_argument("--manifest", default=DEFAULT_MANIFEST, type=Path)
    args = parser.parse_args(argv)
    try:
        receipt = verify_artifact(args.artifact, args.manifest)
    except (OSError, ValueError) as error:
        print(f"SCALE240_FULL_FABRIC_MANIFEST_FAIL {error}", file=sys.stderr)
        return 1
    print(
        "SCALE240_FULL_FABRIC_MANIFEST_PASS "
        f"sha256={receipt['sha256']} bytes={receipt['bytes']} lines={receipt['lines']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
