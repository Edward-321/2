#!/usr/bin/env python3
"""Prepare private OHOS composition inputs from the existing DSH, process and bridge npm locks.

No hardlink clone or lifecycle scripts. Partial failures are kept for diagnosis.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode()


def prefix_files(prefix):
    rows = []
    paths = [prefix / 'package.json', prefix / 'package-lock.json']
    paths.extend(sorted((prefix / 'node_modules').rglob('*')))
    for path in paths:
        relative = path.relative_to(prefix).as_posix()
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            continue
        if stat.S_ISLNK(info.st_mode):
            if '/.bin/' not in '/' + relative and relative != 'node_modules/@deepseek-ai':
                raise ValueError(f'Unexpected installed symlink: {relative}')
            continue  # development-only links are never payload inputs
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError(f'Prepared input is non-regular or shared by hardlink: {relative}')
        if path.name == '.package-lock.json':
            continue  # npm installation cache is not part of a runtime
        data = path.read_bytes()
        rows.append({'path': relative, 'size': len(data), 'sha256': digest(data)})
    return sorted(rows, key=lambda row: row['path'])


def verify_inputs(receipt_path, config, dsh, process):
    receipt = json.loads(receipt_path.read_text())
    if receipt.get('schema') != 1 or receipt.get('installation') != config['installation']:
        raise ValueError('Input installation recipe differs from composition.json')
    if receipt.get('nodeVersion') != config['nodeVersion']:
        raise ValueError('Input preparation used a different Node version')
    for name, prefix in [('dsh', dsh), ('process', process), ('bridge', receipt_path.parent / 'bridge')]:
        actual = prefix_files(prefix)
        if receipt['files'][name] != actual:
            raise ValueError(f'Prepared {name} input bytes/file set changed after its recipe ran')
    return digest(encoded(receipt))


def validate_dsh_lock(repo, config):
    """Reject checksum drift and renamed rc.1 locks before invoking npm."""
    import base64
    from urllib.parse import urlsplit, unquote
    version = config['dshVersion']
    source = repo / ('runtime/locks/dsh-' + version)
    raw = (source / 'package-lock.json').read_bytes()
    expected = config.get('dshLockSha256')
    if not expected or digest(raw) != expected:
        raise ValueError('DSH lock SHA-256 missing or mismatched; regenerate and verify the dependency lock')
    lock = json.loads(raw)
    package = json.loads((source / 'package.json').read_text())
    packages = lock.get('packages', {})
    if lock.get('lockfileVersion') != 3 or packages.get('', {}).get('dependencies') != package.get('dependencies'):
        raise ValueError('DSH lock root dependencies or format do not match package.json')
    root = packages.get('node_modules/@deepseek-ai/dsh', {})
    metadata = json.loads((source / 'upstream-metadata.json').read_text())
    if (root.get('version') != version or metadata.get('version') != version
            or root.get('resolved') != metadata['dist']['tarball']
            or root.get('integrity') != metadata['dist']['integrity']
            or root.get('dependencies', {}) != metadata.get('dependencies', {})):
        raise ValueError('DSH root lock differs from authentic upstream version, tarball, integrity or dependency edges')
    for path, entry in packages.items():
        if not path:
            continue
        resolved = urlsplit(entry.get('resolved', ''))
        integrity = entry.get('integrity', '')
        try:
            sri = base64.b64decode(integrity.removeprefix('sha512-'), validate=True)
        except (ValueError, TypeError):
            sri = b''
        if (resolved.scheme != 'https' or resolved.hostname != 'registry.npmjs.org'
                or resolved.username or resolved.password or resolved.port or resolved.query or resolved.fragment
                or not integrity.startswith('sha512-') or len(sri) != 64):
            raise ValueError(f'Unexpected dependency source or integrity: {path}')
        name = path.rsplit('node_modules/', 1)[-1]
        if name == '@deepseek-ai/dsh' or name.startswith('@deepseek-ai/dsh-'):
            tarball = '/' + name + '/-/' + name.split('/')[-1] + '-' + version + '.tgz'
            if entry.get('version') != version or unquote(resolved.path) != tarball:
                raise ValueError(f'DSH package version/tarball mismatch: {path}')
    return digest(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target', choices=['ios'], required=True)
    parser.add_argument('--node', type=Path, required=True)
    parser.add_argument('--npm', type=Path, required=True)
    parser.add_argument('--cache', type=Path, required=True)
    parser.add_argument('--offline', action='store_true')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[3]
    config = json.loads(Path(__file__).with_name('composition.json').read_text())
    validate_dsh_lock(repo, config)
    # Refuse the former 22-platform-patch-only configuration before npm/network writes.
    import importlib.util
    migration_path = Path(__file__).with_name('validate_ios_migration.py')
    migration_spec = importlib.util.spec_from_file_location('ios_migration_gate', migration_path)
    migration_gate = importlib.util.module_from_spec(migration_spec)
    migration_spec.loader.exec_module(migration_gate)
    migration_gate.validate_ios_migration(repo, config['dshVersion'])
    output = args.out.absolute()
    if output.exists() or output.is_relative_to(repo):
        raise ValueError('Use a new input directory outside the repository')
    output.mkdir(parents=True)
    environment = os.environ.copy()
    environment['PATH'] = str(args.node.resolve().parent) + os.pathsep + environment.get('PATH', '')
    commands = []

    def run(name, command, directory):
        result = subprocess.run(command, cwd=directory, env=environment, capture_output=True, text=True)
        (output / (name + '.stdout')).write_text(result.stdout)
        (output / (name + '.stderr')).write_text(result.stderr)
        commands.append({'argv': list(map(str, command)), 'cwd': str(directory), 'exitCode': result.returncode})
        (output / 'commands.json').write_bytes(encoded(commands))
        if result.returncode:
            raise ValueError(f'{name} failed; original stdout/stderr preserved')
        return result.stdout.strip()

    if run('node-version', [str(args.node), '--version'], output) != 'v' + config['nodeVersion']:
        raise ValueError('Node version differs from the fixed composition recipe')
    if run('npm-version', [str(args.npm), '--version'], output) != config['installation']['npmVersion']:
        raise ValueError('npm version differs from the fixed composition recipe')
    for name, source in [('dsh', repo / ('runtime/locks/dsh-' + config['dshVersion'])),
                         ('process', repo / 'runtime/mobile/process'),
                         ('bridge', repo / 'runtime/bridge/dsh-go-bridge')]:
        prefix = output / name
        prefix.mkdir()
        for filename in ('package.json', 'package-lock.json'):
            shutil.copyfile(source / filename, prefix / filename)
        command = [str(args.npm), *config['installation']['arguments'], '--cache', str(args.cache)]
        if args.offline:
            command.append('--offline')
        run(name + '-npm-ci', command, prefix)
    run('ohos-patches', ['python3', '-I', '-B', str(repo / 'runtime/lib/rtbuild.py'), 'patch-dsh',
        '--prefix', str(output / 'dsh'), '--dsh-version', config['dshVersion'], '--target', args.target,
        '--out', str(output / 'patch-results.json'), '--target-report', str(output / 'target-report.json')], repo)
    helper = output / 'dsh/node_modules/@dsh-go/ios-native'
    helper.mkdir(parents=True)
    for filename in ('index.cjs', 'package.json'):
        shutil.copyfile(repo / 'runtime/mobile/native/hap-loader' / filename, helper / filename)
    shutil.copyfile(repo / 'LICENSE', helper / 'LICENSE')
    receipt = {'schema': 1, 'nodeVersion': config['nodeVersion'], 'installation': config['installation'],
               'files': {name: prefix_files(output / name) for name in ('dsh', 'process', 'bridge')}}
    (output / 'prepared-inputs.json').write_bytes(encoded(receipt))
    print(json.dumps({'status': 'PREPARED', 'receiptSha256': digest(encoded(receipt)),
                      'dshFiles': len(receipt['files']['dsh']), 'processFiles': len(receipt['files']['process']),
                      'bridgeFiles': len(receipt['files']['bridge'])}))


if __name__ == '__main__':
    main()
