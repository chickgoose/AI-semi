"""Test-only RLIMIT wrapper around the exact postprocess worker protocol."""

from __future__ import annotations

import os
from pathlib import Path
import resource
import sys


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from benchmarks.redred_mc_wtb_predictor_stage3 import (  # noqa: E402
    campaign_postprocess_child,
)


def main() -> int:
    if len(sys.argv) != 3:
        return 64
    slack = int(sys.argv[1])
    page = os.sysconf("SC_PAGE_SIZE")
    with open("/proc/self/statm", "r", encoding="ascii") as stream:
        current = int(stream.read().split()[0]) * page
    ceiling = current + slack
    resource.setrlimit(resource.RLIMIT_AS, (ceiling, ceiling))
    try:
        response = campaign_postprocess_child.run_request(
            sys.stdin.buffer.read(), sys.argv[2]
        )
        sys.stdout.buffer.write(response)
        sys.stdout.buffer.flush()
        return 0
    except BaseException:
        return 70


if __name__ == "__main__":
    raise SystemExit(main())
