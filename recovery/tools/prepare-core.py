#!/usr/bin/env python3
"""Apply/check the pinned A9 checkpoint patch in an owner's recovery checkout."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent.parent


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--recovery', type=Path, required=True)
    p.add_argument('--check', action='store_true')
    a = p.parse_args()
    pins = json.loads((HERE / 'core-patch.json').read_text())
    states = []
    for name, pair in pins['files'].items():
        data = (a.recovery / name).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        states.append('after' if digest == pair['after'] else 'before' if digest == pair['before'] else 'unknown')
    if set(states) == {'after'}:
        print('A9_CORE_PATCH_READY'); return
    if a.check or set(states) != {'before'}:
        p.error('checkpoint core patch missing or source differs; use the pinned recovery revision and apply prepare-core.py before building')
    patch = HERE / 'patches/0001-a9-commit-data-checkpoint.patch'
    for args in (['--check'], []):
        subprocess.run(['git', '-C', str(a.recovery), 'apply', *args, str(patch)], check=True)
    for name, pair in pins['files'].items():
        assert hashlib.sha256((a.recovery / name).read_bytes()).hexdigest() == pair['after']
    print('A9_CORE_PATCH_READY')


if __name__ == '__main__':
    main()
