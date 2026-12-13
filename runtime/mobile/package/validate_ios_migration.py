#!/usr/bin/env python3
"""Fail before npm if an iOS migration silently drops the source common chain.
Coverage is an explicit reviewed ledger, not inferred from ios-* filenames.
This static gate does not replace actual ordered patch application or tests.
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import re


def validate_ios_migration(repo, version):
    repo = Path(repo)
    directory = repo / 'runtime/patches'
    requirements = json.loads((directory / 'ios-common-requirements.json').read_text())
    coverage_path = directory / 'ios-common-coverage.json'
    coverage = json.loads(coverage_path.read_text())
    if requirements.get('schema') != 1 or coverage.get('schema') != 1 or coverage.get('dshVersion') != version:
        raise ValueError('iOS common migration ledger schema/version mismatch')
    required = requirements.get('patches', {})
    entries = coverage.get('patches', {})
    if not required or set(entries) != set(required):
        missing = sorted(set(required) - set(entries))
        extra = sorted(set(entries) - set(required))
        raise ValueError('iOS common migration coverage incomplete: missing=%d extra=%d; first missing=%s' %
                         (len(missing), len(extra), ', '.join(missing[:5])))
    spec = importlib.util.spec_from_file_location('ios_migration_rtbuild', repo / 'runtime/lib/rtbuild.py')
    rt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rt)
    pins = json.loads((directory / 'pins.json').read_text())
    try:
        selected, _ = rt.select_dsh_patches(pins, str(directory), 'ios')
    except SystemExit as error:
        raise ValueError(str(error)) from error
    selected = set(selected)
    for name, item in entries.items():
        if item.get('baselineSha256') != required[name] or not item.get('reason', '').strip():
            raise ValueError('iOS migration baseline/review missing for ' + name)
        if item.get('status') == 'applied':
            mapped = item.get('mappedPatches', [])
            if not mapped or any(p not in selected for p in mapped):
                raise ValueError('iOS common migration maps to an unselected patch: ' + name)
        elif item.get('status') in ('absorbed-upstream', 'retired-upstream'):
            # Explicitly bind review to an immutable, source-controlled test/evidence file.
            evidence = item.get('evidence', {})
            path = Path(evidence.get('path', ''))
            if path.is_absolute() or '..' in path.parts or not path.parts:
                raise ValueError('Unsafe iOS migration evidence path: ' + name)
            evidence_path = repo / path
            if (not evidence_path.is_file() or evidence_path.is_symlink()
                    or hashlib.sha256(evidence_path.read_bytes()).hexdigest() != evidence.get('sha256')):
                raise ValueError('iOS migration evidence missing or changed: ' + name)
        else:
            raise ValueError('Unreviewed iOS common migration: ' + name)
    chain = {}
    for name in rt.patch_names(str(directory)):
        if name not in selected:
            continue
        diff = rt.parse_unified_diff((directory / name).read_text())
        want = pins.get('patches', {}).get(name, {}).get(version)
        if not want or sorted(want) != sorted(path for path, _ in diff):
            raise ValueError('iOS migration missing exact version pins: ' + name)
        for path, hashes in want.items():
            before, after = hashes.get('before', ''), hashes.get('after', '')
            if not all(re.fullmatch('[0-9a-f]{64}', h) for h in (before, after)):
                raise ValueError('Invalid iOS migration SHA256: ' + name)
            if path in chain and chain[path] != before:
                raise ValueError('Broken iOS migration hash chain: ' + name + ' ' + path)
            chain[path] = after
    return {'baselineCommonPatches': len(required), 'selectedPatches': len(selected),
            'scope': 'static coverage and hash continuity only; runtime application/tests remain mandatory'}


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument('--version', default='0.2.2-rc.5')
    args = parser.parse_args()
    print(json.dumps(validate_ios_migration(args.repo, args.version), indent=2))
