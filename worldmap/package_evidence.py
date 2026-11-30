"""Seal this campaign's relative-path sources/results; optionally verify a seal.

Archives do not contain user unrelated files, datasets, secrets, or tool binaries.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import tarfile
from .tooling import sha256_file, write_json_exclusive

ROOT=Path(__file__).resolve().parents[1]
DIRECTORIES=('worldmap','rtl/worldmap','tests/worldmap','results/worldmap')

def selected():
    paths=set()
    for directory in DIRECTORIES:
        paths.update(p for p in (ROOT/directory).rglob('*') if p.is_file()
                     and '__pycache__' not in p.parts and p.suffix not in ('.pyc','.vvp','.gz'))
    paths.update((ROOT/'docs/research').glob('worldmap*'))
    return sorted(p for p in paths if p.is_file())

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',type=Path,required=True)
    parser.add_argument('--archive',type=Path)
    parser.add_argument('--verify',action='store_true')
    args=parser.parse_args()
    if args.verify:
        manifest=json.loads(args.manifest.read_text())
        errors=[]
        for name,digest in manifest['files'].items():
            path=ROOT/name
            if Path(name).is_absolute() or '..' in Path(name).parts:
                errors.append(name)
            elif not path.is_file() or sha256_file(path)!=digest:
                errors.append(name)
        print(json.dumps({'status':'FAIL' if errors else 'PASS','files':len(manifest['files']),'mismatches':errors}))
        return int(bool(errors))
    paths=[p for p in selected() if p.resolve()!=args.manifest.resolve()]
    manifest={'schema':'worldmap_relative_evidence_seal/v1',
              'files':{str(p.relative_to(ROOT)):sha256_file(p) for p in paths},
              'scope':'Local source+evidence snapshot, not a Git publication or PPA pass',
              'excluded':'tool binaries, full source datasets, pycache, compiled simulation images'}
    write_json_exclusive(args.manifest,manifest)
    if args.archive:
        with args.archive.open('xb') as stream, tarfile.open(fileobj=stream,mode='w:gz') as archive:
            for path in [*paths,args.manifest.resolve()]:
                archive.add(path,arcname=str(path.relative_to(ROOT)),recursive=False)
    print(json.dumps({'status':'SEALED','files':len(paths)}))
    return 0

if __name__=='__main__':
    raise SystemExit(main())
