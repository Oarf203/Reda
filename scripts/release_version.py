"""Preview, set or verify a Reda milestone without creating a tag or a release."""
import argparse
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path.insert(0, str(ROOT))

from reda.core.version import version_for


# Only edit the matched value. In particular, never replace dependency versions
# in Cargo.lock or rewrite historical download links and checksums in README.
SOURCE = 'reda/core/version.py'
FIELDS = {
    SOURCE: r"^MILESTONE = '([^']+)'",
    'shell/Cargo.toml': r'^\[package\]\s+name = "reda-shell"\s+version = "([^"]+)"',
    'shell/Cargo.lock': r'^\[\[package\]\]\s+name = "reda-shell"\s+version = "([^"]+)"',
    'shell/tauri.conf.json': r'"version"\s*:\s*"([^"]+)"',
    'README.md': r'^\*\*源码版 ([^*\r\n]+)\*\*',
}


def plan(root=ROOT, milestone=None):
    """Read and validate every field before touching any of the files."""
    changes = {}
    for name, pattern in FIELDS.items():
        path = root / name
        original = path.read_bytes().decode('utf8')
        matches = list(re.finditer(pattern, original, re.MULTILINE))
        if len(matches) != 1:
            raise ValueError(f'{name} 需要唯一的 Reda 版本字段')
        match = matches[0]
        if name == SOURCE:
            if milestone is None:
                milestone = match[1]
            version = version_for(milestone)
            milestone = milestone.removesuffix('.0')
        desired = {SOURCE: milestone, 'README.md': f'v{version}（{milestone}）'}.get(name, version)
        if match[1] != desired:
            updated = original[:match.start(1)] + desired + original[match.end(1):]
            changes[path] = original.encode('utf8'), updated.encode('utf8')
    return milestone, version, changes


def checked_version(root=ROOT):
    milestone, version, changes = plan(root)
    if changes:
        files = ', '.join(path.relative_to(root).as_posix() for path in changes)
        raise ValueError(f'版本与 {milestone} / v{version} 不一致，涉及 {files}。'
                         f'请运行 python -B scripts/release_version.py --set {milestone}')
    return version


def _replace(path, data):
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
        try:
            tmp.write(data)
            tmp.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def set_milestone(milestone, root=ROOT):
    _, version, changes = plan(root, milestone)
    written = []
    try:
        for path, (original, updated) in changes.items():
            if path.read_bytes() != original:
                raise ValueError(f'{path.name} 在换版期间被修改，请重新核对')
            _replace(path, updated)
            written.append(path)
        checked_version(root)
    except (OSError, ValueError):
        for path in reversed(written):
            original, updated = changes[path]
            if path.read_bytes() == updated:
                _replace(path, original)
        raise
    return version


def main():
    parser = argparse.ArgumentParser(description='Reda 版本管理，默认检查当前版本')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--check', action='store_true', help='核对源码、桌面、Cargo 和 README')
    group.add_argument('--preview', metavar='AH.5', help='仅换算版本')
    group.add_argument('--set', metavar='AH.5', help='同步本地版本字段')
    args = parser.parse_args()
    try:
        if args.preview is not None:
            print(f'{args.preview} -> v{version_for(args.preview)}')
        elif args.set is not None:
            print(f'{args.set} -> v{set_milestone(args.set)}')
        else:
            print(f'Reda v{checked_version()}')
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
