#!/usr/bin/env python3
"""Stage/check the queued RC1-F static helper in recovery; no phone I/O."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct

TREE = Path(__file__).resolve().parents[2]
F_SOURCE = '86439cb24cc649878a477112f4534209ea6f17c9'


def digest(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def validate(path):
    with path.open('rb') as f:
        raw = f.read(64)
        if len(raw) != 64 or raw[:6] != b'\x7fELF\x02\x01' or struct.unpack_from('<H', raw, 18)[0] != 183:
            raise ValueError('static AArch64 ELF64 helper required')
        offset = struct.unpack_from('<Q', raw, 32)[0]
        size, count = struct.unpack_from('<HH', raw, 54)
        if size != 56 or not 1 <= count <= 256:
            raise ValueError('invalid helper program headers')
        f.seek(offset); headers = f.read(size * count)
        if len(headers) != size * count or any(struct.unpack_from('<I', headers, i * size)[0] == 3 for i in range(count)):
            raise ValueError('helper must be static')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--helper', type=Path)
    p.add_argument('--receipt', type=Path)
    p.add_argument('--check', action='store_true')
    a = p.parse_args()
    dest = TREE / 'recovery/root/system/bin/a9-owner-lp'
    stamp = TREE / 'recovery/root/system/etc/a9-owner-lp.sha256'
    if a.check:
        validate(dest)
        if stamp.read_text() != digest(dest) + '\n':
            p.error('staged recovery helper differs')
        print('A9_OWNER_HELPER_READY'); return
    if a.helper is None or a.receipt is None:
        p.error('provide queued RC1-F --helper and --receipt')
    receipt = json.loads(a.receipt.read_text())
    validate(a.helper)
    if receipt.get('source_commit') != F_SOURCE or receipt.get('native_self_test') != 'PASS' or receipt.get('helper_sha256') != digest(a.helper):
        p.error('queued helper source/self-test/hash receipt differs')
    shutil.copyfile(a.helper, dest); dest.chmod(0o755)
    stamp.write_text(digest(dest) + '\n')
    print('A9_OWNER_HELPER_READY')


if __name__ == '__main__':
    main()
