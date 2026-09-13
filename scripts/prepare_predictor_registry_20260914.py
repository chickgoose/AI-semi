"""Recreate the already-locked NEW108 cohort; no candidate execution/scoring."""
import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from benchmarks.redred_mc_wtb_so3_axis_audit.selector import select_full_source


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dataset-dir', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit('Refusing to overwrite registry')
    started = time.monotonic()
    print('Reconstructing frozen NEW108; no predictor or scoring imported', flush=True)
    registry = select_full_source(args.dataset_dir)
    with args.output.open('x', encoding='ascii') as stream:
        json.dump(registry, stream, sort_keys=True, separators=(',', ':'), allow_nan=False)
        stream.write('\n')
    print(json.dumps({'registry_sha256': registry['registry_sha256'],
                      'windows': registry['window_count'],
                      'query_events': sum(len(w['query_event_ids']) for w in registry['windows']),
                      'elapsed_seconds': time.monotonic()-started}), flush=True)


if __name__ == '__main__':
    main()
