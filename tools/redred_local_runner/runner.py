#!/usr/bin/env python3
"""Non-destructive, fail-closed runner for the REDRED 321-test local profile."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Iterable


ROOT = Path(__file__).resolve().parents[2]
RUNNER_REL = Path("tools/redred_local_runner/runner.py")
MANIFEST_REL = Path("tools/redred_local_runner/manifest.json")
EXPECTED_PROFILE_TOTAL = 321
HEX40 = re.compile(r"^[0-9a-f]{40}$")
TEST_COUNT = re.compile(rb"(?:^|\n)Ran ([0-9]+) tests? in [^\n]+")
PLACEHOLDERS = {"{python}", "{bash}", "{repo}", "{attempt}"}
FIXED_ENVIRONMENT = {
    "LANG": "C",
    "LC_ALL": "C",
    "TZ": "UTC",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONHASHSEED": "0",
    "PYTHONUTF8": "1",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_SYSTEM": "/dev/null",
    "GIT_NO_REPLACE_OBJECTS": "1",
    "GIT_OPTIONAL_LOCKS": "0",
}


class RunnerError(RuntimeError):
    pass


def canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="microseconds")


def exact_keys(value: Any, expected: Iterable[str], label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise RunnerError(f"{label} must be an object")
    expected_set = set(expected)
    if set(value) != expected_set:
        missing = sorted(expected_set - set(value))
        extra = sorted(set(value) - expected_set)
        raise RunnerError(f"{label} key mismatch missing={missing} extra={extra}")
    return value


def _strict_json(path: Path, label: str) -> tuple[dict[str, Any], bytes]:
    try:
        payload = path.read_bytes()
    except OSError as exc:
        raise RunnerError(f"cannot read {label}: {exc}") from exc

    def reject_duplicate(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise RunnerError(f"{label} has duplicate key {key!r}")
            result[key] = value
        return result

    try:
        parsed = json.loads(payload, object_pairs_hook=reject_duplicate,
                            parse_constant=lambda token: (_ for _ in ()).throw(
                                RunnerError(f"{label} has non-finite value {token}")))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RunnerError(f"invalid {label}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise RunnerError(f"{label} must be a JSON object")
    return parsed, payload


def load_manifest(repo: Path) -> tuple[dict[str, Any], bytes]:
    manifest, payload = _strict_json(repo / MANIFEST_REL, "runner manifest")
    exact_keys(manifest, {
        "schema", "profile", "expected_total_tests", "allowed_parent_environment",
        "required_git_objects", "suites",
    }, "runner manifest")
    if manifest["schema"] != "redred-local-runner-manifest-v1":
        raise RunnerError("unsupported runner manifest schema")
    if manifest["profile"] != "redred-related-local-321":
        raise RunnerError("unexpected runner profile")
    if manifest["expected_total_tests"] != EXPECTED_PROFILE_TOTAL:
        raise RunnerError(f"manifest total must be exactly {EXPECTED_PROFILE_TOTAL}")
    if manifest["allowed_parent_environment"] != ["PATH"]:
        raise RunnerError("only parent PATH may be inherited")

    objects = manifest["required_git_objects"]
    if not isinstance(objects, list) or not objects:
        raise RunnerError("required_git_objects must be a nonempty list")
    roles: set[str] = set()
    commits: set[str] = set()
    for index, raw in enumerate(objects):
        row = exact_keys(raw, {"role", "commit"}, f"required_git_objects[{index}]")
        role, commit = row["role"], row["commit"]
        if not isinstance(role, str) or not role or not re.fullmatch(r"[a-z0-9_]+", role):
            raise RunnerError(f"required_git_objects[{index}].role is invalid")
        if role in roles or commit in commits:
            raise RunnerError("required Git object roles and commits must be unique")
        if not isinstance(commit, str) or not HEX40.fullmatch(commit):
            raise RunnerError(f"required_git_objects[{index}].commit is invalid")
        roles.add(role)
        commits.add(commit)

    suites = manifest["suites"]
    if not isinstance(suites, list) or not suites:
        raise RunnerError("suites must be a nonempty list")
    suite_ids: set[str] = set()
    total = 0
    for index, raw in enumerate(suites):
        row = exact_keys(raw, {"id", "expected_tests", "timeout_seconds", "argv", "env"},
                         f"suites[{index}]")
        suite_id = row["id"]
        if (not isinstance(suite_id, str) or not re.fullmatch(r"[a-z0-9_]+", suite_id)
                or suite_id in suite_ids):
            raise RunnerError(f"suites[{index}].id is invalid or duplicated")
        suite_ids.add(suite_id)
        count = row["expected_tests"]
        timeout = row["timeout_seconds"]
        if not isinstance(count, int) or isinstance(count, bool) or count <= 0:
            raise RunnerError(f"suites[{index}].expected_tests must be positive")
        if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= 3600:
            raise RunnerError(f"suites[{index}].timeout_seconds is invalid")
        total += count
        argv = row["argv"]
        if not isinstance(argv, list) or not argv or not all(isinstance(arg, str) and arg for arg in argv):
            raise RunnerError(f"suites[{index}].argv must be a nonempty string list")
        for arg in argv:
            tokens = set(re.findall(r"\{[^{}]+\}", arg))
            if not tokens <= PLACEHOLDERS:
                raise RunnerError(f"suites[{index}].argv has unknown placeholder")
        env = row["env"]
        if not isinstance(env, dict):
            raise RunnerError(f"suites[{index}].env must be an object")
        for key, value in env.items():
            if not isinstance(key, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
                raise RunnerError(f"suites[{index}].env key is invalid")
            if not isinstance(value, str):
                raise RunnerError(f"suites[{index}].env value must be a string")
            tokens = set(re.findall(r"\{[^{}]+\}", value))
            if not tokens <= PLACEHOLDERS:
                raise RunnerError(f"suites[{index}].env has unknown placeholder")
    if total != EXPECTED_PROFILE_TOTAL:
        raise RunnerError(f"suite inventory sums to {total}, expected {EXPECTED_PROFILE_TOTAL}")
    return manifest, payload


def deterministic_environment(work_root: Path | None = None) -> dict[str, str]:
    environment = dict(FIXED_ENVIRONMENT)
    environment["PATH"] = os.environ.get("PATH", os.defpath)
    if work_root is None:
        environment["HOME"] = "/nonexistent/redred-local-runner"
        environment["TMPDIR"] = tempfile.gettempdir()
    else:
        home = work_root / "home"
        temporary = work_root / "tmp"
        home.mkdir(mode=0o700)
        temporary.mkdir(mode=0o700)
        environment["HOME"] = str(home)
        environment["TMPDIR"] = str(temporary)
    return environment


def _git(repo: Path, arguments: list[str], *, allowed: tuple[int, ...] = (0,),
         environment: dict[str, str] | None = None, timeout: int = 120) -> subprocess.CompletedProcess[bytes]:
    git = shutil.which("git", path=(environment or {}).get("PATH")) or "git"
    result = subprocess.run([git, *arguments], cwd=repo, env=environment or deterministic_environment(),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                            check=False)
    if result.returncode not in allowed:
        detail = result.stderr.decode("utf-8", "replace").strip()
        raise RunnerError(f"git {' '.join(arguments)} failed ({result.returncode}): {detail}")
    return result


def _resolve_git_path(repo: Path, raw: bytes) -> Path:
    value = Path(raw.decode("utf-8", "strict").strip())
    return value.resolve() if value.is_absolute() else (repo / value).resolve()


def tracked_status(repo: Path, environment: dict[str, str]) -> str:
    return _git(repo, ["status", "--porcelain=v1", "--untracked-files=no"],
                environment=environment).stdout.decode("utf-8", "replace")


def verify_git_hardening(repo: Path, environment: dict[str, str]) -> dict[str, Any]:
    replace_refs = _git(repo, ["for-each-ref", "--format=%(refname)", "refs/replace"],
                        environment=environment).stdout.decode().splitlines()
    if replace_refs:
        raise RunnerError(f"Git replacement refs are forbidden: {replace_refs}")
    git_dir = _resolve_git_path(repo, _git(repo, ["rev-parse", "--git-dir"],
                                           environment=environment).stdout)
    common_dir = _resolve_git_path(repo, _git(repo, ["rev-parse", "--git-common-dir"],
                                              environment=environment).stdout)
    checked: set[Path] = set()
    for root in (git_dir, common_dir):
        for relative in (Path("info/grafts"), Path("objects/info/alternates")):
            candidate = root / relative
            if candidate in checked:
                continue
            checked.add(candidate)
            if candidate.exists() and candidate.stat().st_size:
                raise RunnerError(f"Git graft/alternate file is forbidden: {candidate}")
    shallow = _git(repo, ["rev-parse", "--is-shallow-repository"],
                   environment=environment).stdout.strip()
    if shallow != b"false":
        raise RunnerError("shallow repositories are forbidden")
    promisor = _git(repo, ["config", "--local", "--get-regexp",
                           r"^(extensions\.partialClone|remote\..*\.promisor)$"],
                    allowed=(0, 1), environment=environment)
    if promisor.returncode == 0 and promisor.stdout.strip():
        raise RunnerError("partial/promisor repositories are forbidden")
    return {
        "replace_refs_present": False,
        "grafts_present": False,
        "alternates_present": False,
        "shallow": False,
        "partial_or_promisor": False,
        "git_no_replace_objects": environment.get("GIT_NO_REPLACE_OBJECTS") == "1",
        "global_and_system_config_disabled": (
            environment.get("GIT_CONFIG_NOSYSTEM") == "1"
            and environment.get("GIT_CONFIG_GLOBAL") == "/dev/null"
        ),
    }


def verify_repository(repo: Path, expected_commit: str,
                      environment: dict[str, str]) -> dict[str, Any]:
    if not HEX40.fullmatch(expected_commit):
        raise RunnerError("expected commit must be a full lowercase SHA-1")
    observed = _git(repo, ["rev-parse", "HEAD"], environment=environment).stdout.decode().strip()
    if observed != expected_commit:
        raise RunnerError(f"HEAD mismatch expected={expected_commit} observed={observed}")
    tree = _git(repo, ["rev-parse", "HEAD^{tree}"], environment=environment).stdout.decode().strip()
    status = tracked_status(repo, environment)
    if status:
        raise RunnerError(f"tracked worktree is not clean: {status!r}")
    return {
        "head": observed,
        "tree": tree,
        "tracked_clean": True,
        "hardening": verify_git_hardening(repo, environment),
    }


def verify_object_closure(repo: Path, manifest: dict[str, Any], expected_commit: str,
                          environment: dict[str, str]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for row in manifest["required_git_objects"]:
        commit = row["commit"]
        exists = _git(repo, ["cat-file", "-e", f"{commit}^{{commit}}"], allowed=(0, 1, 128),
                      environment=environment)
        if exists.returncode:
            raise RunnerError(f"required Git commit is unavailable: {row['role']}={commit}")
        ancestor = _git(repo, ["merge-base", "--is-ancestor", commit, expected_commit],
                        allowed=(0, 1), environment=environment)
        if ancestor.returncode:
            raise RunnerError(f"required Git commit is outside HEAD closure: {row['role']}={commit}")
        tree = _git(repo, ["rev-parse", f"{commit}^{{tree}}"],
                    environment=environment).stdout.decode().strip()
        result.append({"role": row["role"], "commit": commit, "tree": tree,
                       "available": True, "ancestor_of_head": True})
    return result


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def reserve_receipt(path: Path, repo: Path) -> int:
    if not path.is_absolute():
        raise RunnerError("receipt path must be absolute")
    parent = path.parent
    try:
        resolved_parent = parent.resolve(strict=True)
    except OSError as exc:
        raise RunnerError(f"receipt parent is unavailable: {exc}") from exc
    if resolved_parent != parent.absolute() or not resolved_parent.is_dir():
        raise RunnerError("receipt parent must be a real, nonsymlink directory")
    if _is_within(resolved_parent, repo.resolve()):
        raise RunnerError("receipt must be outside the repository")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        return os.open(path, flags, 0o600)
    except FileExistsError as exc:
        raise RunnerError(f"receipt already exists: {path}") from exc
    except OSError as exc:
        raise RunnerError(f"cannot reserve receipt: {exc}") from exc


def _expand(value: str, mapping: dict[str, str]) -> str:
    result = value
    for token, replacement in mapping.items():
        result = result.replace(token, replacement)
    if re.search(r"\{[^{}]+\}", result):
        raise RunnerError(f"unexpanded manifest placeholder in {value!r}")
    return result


def execute_suite(repo: Path, suite: dict[str, Any], base_environment: dict[str, str],
                  attempt_root: Path) -> dict[str, Any]:
    python = str(Path(sys.executable).resolve())
    bash = shutil.which("bash", path=base_environment["PATH"])
    if not bash:
        raise RunnerError("bash is unavailable in inherited PATH")
    mapping = {
        "{python}": python,
        "{bash}": str(Path(bash).resolve()),
        "{repo}": str(repo.resolve()),
        "{attempt}": str(attempt_root.resolve()),
    }
    argv = [_expand(arg, mapping) for arg in suite["argv"]]
    environment = dict(base_environment)
    for key, value in suite["env"].items():
        if key in environment:
            raise RunnerError(f"suite may not override fixed environment key {key}")
        environment[key] = _expand(value, mapping)
    started = time.monotonic_ns()
    timed_out = False
    try:
        completed = subprocess.run(argv, cwd=repo, env=environment, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, timeout=suite["timeout_seconds"],
                                   check=False)
        exit_code = completed.returncode
        stdout, stderr = completed.stdout, completed.stderr
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        exit_code = 124
        stdout = exc.stdout or b""
        stderr = exc.stderr or b""
    duration_ms = (time.monotonic_ns() - started) // 1_000_000
    matches = [int(value) for value in TEST_COUNT.findall(stdout + b"\n" + stderr)]
    count_exact = matches == [suite["expected_tests"]]
    status = "PASS" if exit_code == 0 and not timed_out and count_exact else "FAIL"
    return {
        "id": suite["id"],
        "argv": argv,
        "cwd": str(repo.resolve()),
        "environment_keys": sorted(environment),
        "environment_sha256": sha256(canonical(environment)),
        "expected_tests": suite["expected_tests"],
        "observed_test_count_markers": matches,
        "count_exact": count_exact,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "duration_ms": duration_ms,
        "stdout_size": len(stdout),
        "stdout_sha256": sha256(stdout),
        "stderr_size": len(stderr),
        "stderr_sha256": sha256(stderr),
        "status": status,
    }


def _write_receipt(descriptor: int, receipt: dict[str, Any]) -> None:
    unsigned = dict(receipt)
    unsigned.pop("receipt_sha256", None)
    receipt["receipt_sha256"] = sha256(canonical(unsigned))
    payload = json.dumps(receipt, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8") + b"\n"
    with os.fdopen(descriptor, "wb", closefd=True) as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())


def run_profile(repo: Path, expected_commit: str, receipt_path: Path) -> dict[str, Any]:
    repo = repo.resolve()
    descriptor = reserve_receipt(receipt_path, repo)
    receipt: dict[str, Any] = {
        "schema": "redred-local-run-receipt-v1",
        "profile": "redred-related-local-321",
        "started_utc": utc_now(),
        "finished_utc": None,
        "status": "FAIL",
        "error": None,
        "repository": {"expected_commit": expected_commit},
        "runner": {},
        "environment": {},
        "object_closure": [],
        "isolation": {},
        "suites": [],
        "totals": {"expected": EXPECTED_PROFILE_TOTAL, "observed": 0,
                   "suite_count_expected": 0, "suite_count_executed": 0},
        "claim_boundary": {
            "local_regressions_pass": False,
            "physical_or_release_evidence": False,
            "selection_authority": False,
            "release_authority": False,
        },
    }
    source_environment = deterministic_environment()
    try:
        manifest, manifest_payload = load_manifest(repo)
        source_state = verify_repository(repo, expected_commit, source_environment)
        receipt["repository"].update({"source_before": source_state})
        receipt["runner"] = {
            "path": str(RUNNER_REL),
            "sha256": sha256((repo / RUNNER_REL).read_bytes()),
            "manifest_path": str(MANIFEST_REL),
            "manifest_sha256": sha256(manifest_payload),
            "repository_writes": False,
            "network_used": False,
            "suite_shell_used": False,
        }
        receipt["environment"] = {
            "parent_keys_inherited": manifest["allowed_parent_environment"],
            "fixed_keys": sorted(FIXED_ENVIRONMENT),
            "source_environment_keys": sorted(source_environment),
            "source_environment_sha256": sha256(canonical(source_environment)),
        }
        receipt["object_closure"] = verify_object_closure(
            repo, manifest, expected_commit, source_environment)
        receipt["totals"]["suite_count_expected"] = len(manifest["suites"])

        with tempfile.TemporaryDirectory(prefix="redred-local-runner.") as temporary_name:
            work_root = Path(temporary_name)
            clone = work_root / "repo"
            attempt_root = work_root / "attempt"
            attempt_root.mkdir(mode=0o700)
            isolated_environment = deterministic_environment(work_root)
            git = shutil.which("git", path=isolated_environment["PATH"]) or "git"
            clone_run = subprocess.run(
                [git, "clone", "--local", "--no-hardlinks", "--no-checkout", str(repo), str(clone)],
                cwd=work_root, env=isolated_environment, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, timeout=180, check=False)
            receipt["isolation"] = {
                "mode": "LOCAL_NO_HARDLINK_TEMPORARY_CLONE",
                "clone_exit_code": clone_run.returncode,
                "clone_stdout_sha256": sha256(clone_run.stdout),
                "clone_stderr_sha256": sha256(clone_run.stderr),
                "source_path_recorded": False,
            }
            if clone_run.returncode:
                raise RunnerError("isolated local clone failed")
            _git(clone, ["checkout", "--detach", expected_commit],
                 environment=isolated_environment)
            clone_state = verify_repository(clone, expected_commit, isolated_environment)
            if (clone / MANIFEST_REL).read_bytes() != manifest_payload:
                raise RunnerError("isolated manifest bytes differ from source")
            if sha256((clone / RUNNER_REL).read_bytes()) != receipt["runner"]["sha256"]:
                raise RunnerError("isolated runner bytes differ from source")
            clone_closure = verify_object_closure(
                clone, manifest, expected_commit, isolated_environment)
            if clone_closure != receipt["object_closure"]:
                raise RunnerError("isolated Git object closure differs from source")
            receipt["repository"]["isolated_before"] = clone_state

            for suite in manifest["suites"]:
                row = execute_suite(clone, suite, isolated_environment, attempt_root)
                receipt["suites"].append(row)
                after_suite = verify_repository(clone, expected_commit, isolated_environment)
                row["tracked_clean_after"] = after_suite["tracked_clean"]
                if row["status"] != "PASS":
                    raise RunnerError(f"suite failed: {suite['id']}")

            isolated_after = verify_repository(clone, expected_commit, isolated_environment)
            receipt["repository"]["isolated_after"] = isolated_after

        source_after = verify_repository(repo, expected_commit, source_environment)
        receipt["repository"]["source_after"] = source_after
        observed = sum(row["observed_test_count_markers"][0] for row in receipt["suites"])
        receipt["totals"].update({
            "observed": observed,
            "suite_count_executed": len(receipt["suites"]),
        })
        if observed != EXPECTED_PROFILE_TOTAL:
            raise RunnerError(f"observed total {observed} is not {EXPECTED_PROFILE_TOTAL}")
        if len(receipt["suites"]) != len(manifest["suites"]):
            raise RunnerError("not every suite executed")
        receipt["status"] = "PASS"
        receipt["claim_boundary"]["local_regressions_pass"] = True
    except (RunnerError, OSError, subprocess.SubprocessError) as exc:
        receipt["error"] = f"{type(exc).__name__}: {exc}"
        try:
            receipt["repository"]["source_after"] = verify_repository(
                repo, expected_commit, source_environment)
        except Exception as after_exc:  # receipt must retain the secondary failure
            receipt["repository"]["source_after_error"] = (
                f"{type(after_exc).__name__}: {after_exc}")
    finally:
        receipt["totals"]["suite_count_executed"] = len(receipt["suites"])
        receipt["totals"]["observed"] = sum(
            row["observed_test_count_markers"][0]
            for row in receipt["suites"]
            if row["observed_test_count_markers"])
        receipt["finished_utc"] = utc_now()
        _write_receipt(descriptor, receipt)
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-commit", required=True)
    parser.add_argument("--receipt", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        result = run_profile(ROOT, args.expected_commit, args.receipt)
    except RunnerError as exc:
        print(f"REDRED_LOCAL_RUNNER_FAIL: {exc}", file=sys.stderr)
        return 2
    if result["status"] != "PASS":
        print(f"REDRED_LOCAL_RUNNER_FAIL receipt={args.receipt} error={result['error']}",
              file=sys.stderr)
        return 1
    print(f"REDRED_LOCAL_321_PASS receipt={args.receipt} sha256={result['receipt_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
