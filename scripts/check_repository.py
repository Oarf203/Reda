"""Audit the file guide, Archify digests, Markdown links and UI assets."""
import argparse
from collections import Counter
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import posixpath
import re
import subprocess
import sys
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
INDEX = 'docs/FILES.md'
VENDOR_INDEX = 'docs/architecture/ARCHIFY-FILES.md'
ARCHIFY = 'third_party/archify/'
MANIFEST = ARCHIFY + 'UPSTREAM.json'
ROW = re.compile(r'^\| \[`([^`\n]+)`\]\(([^)\n]+)\) \| (\S[^\n]*) \|$', re.M)
LINK = re.compile(r'\]\(([^()\n]+)\)')
HEADING = re.compile(r'^#{1,6} +(.+?) *#*$', re.M)


def local_target(source, url):
    """Resolve against the source file using Git's case-sensitive slash paths."""
    ref = urlsplit(url)
    if ref.scheme or ref.netloc:
        return None
    path = unquote(ref.path)
    if path.startswith('/'):
        target = path.lstrip('/')
    elif path:
        target = posixpath.join(posixpath.dirname(source), path)
    else:
        target = source
    return posixpath.normpath(target), unquote(ref.fragment)


def markdown(text):
    """Keep this repository's ATX headings and inline links, ignoring code samples."""
    body = []
    fence = ''
    for line in text.splitlines():
        if fence:
            if line.strip().startswith(fence):
                fence = ''
        elif start := re.match(r'^ {0,3}(`{3,}|~{3,})', line):
            fence = start[1]
        else:
            body.append(line)
    body = '\n'.join(body)
    slugs = set(re.findall(r'<a\s+(?:id|name)=["\x27]([^"\x27]+)["\x27]', body, re.I))
    for title in HEADING.findall(body):
        title = re.sub(r'\[([^]]*)\]\([^)]+\)', r'\1', title)
        base = re.sub(r'[^\w -]', '', title.strip().lower()).replace(' ', '-')
        slug, count = base, 0
        while slug in slugs:
            count += 1
            slug = f'{base}-{count}'
        slugs.add(slug)
    return slugs, LINK.findall(re.sub(r'(`+)[^`\n]*?\1', '', body))


class AssetLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = []

    def handle_starttag(self, tag, attrs):
        key = {'script': 'src', 'img': 'src', 'link': 'href'}.get(tag)
        if key and (url := dict(attrs).get(key)):
            self.urls.append(url)


def audit(root, tracked):
    """Read working-tree bytes for paths in the Git index. Never access remote URLs."""
    # Report the missing prerequisites together, without cascading row errors.
    incomplete = f'{len(tracked)} tracked, inventory unavailable'
    errors = [f'missing file: {path}' for path in (INDEX, VENDOR_INDEX, MANIFEST)
              if not (root/path).is_file()]
    if errors:
        return incomplete, errors
    try:
        vendor = json.loads((root/MANIFEST).read_bytes())['files']
        if not isinstance(vendor, dict):
            raise ValueError('files must be a mapping')
        upstream = {ARCHIFY + name: entry['sha256'] for name, entry in vendor.items()}
    except (KeyError, ValueError, TypeError) as exc:
        return incomplete, [f'invalid manifest: {MANIFEST} ({exc})']
    rows = ROW.findall((root/INDEX).read_text(encoding='utf-8-sig'))
    counts = Counter(name for name, _, _ in rows)
    counts.update(upstream.keys())
    catalog = ROW.findall((root/VENDOR_INDEX).read_text(encoding='utf-8-sig'))
    listed = Counter(name for name, _, _ in catalog)
    for name in sorted(vendor.keys() | listed.keys()):
        if name not in vendor or listed[name] != 1:
            errors.append(f'upstream catalog mismatch: {name} ({listed[name]} rows)')
    for name, url, _ in catalog:
        if local_target(VENDOR_INDEX, url) != (ARCHIFY + name, ''):
            errors.append(f'wrong upstream link: {name} -> {url}')
    for path in sorted(tracked | counts.keys()):
        if not counts[path]:
            errors.append(f'missing entry: {path}')
        if counts[path] > 1:
            errors.append(f'duplicate entry: {path}')
        if path not in tracked:
            errors.append(f'untracked entry: {path}')
        elif not (root/path).is_file():
            errors.append(f'missing file: {path}')
        elif path in upstream and sha256((root/path).read_bytes()).hexdigest() != upstream[path]:
            errors.append(f'changed upstream file: {path}')
    for path, url, _ in rows:
        if local_target(INDEX, url) != (path, ''):
            errors.append(f'wrong index link: {path} -> {url}')

    directories = {'.'}
    anchors, links = {}, {}
    for path in sorted(tracked):
        parent = posixpath.dirname(path)
        while parent and parent not in directories:
            directories.add(parent)
            parent = posixpath.dirname(parent)
        if path in upstream or not (root/path).is_file():
            continue
        if path.endswith('.md'):
            anchors[path], links[path] = markdown((root/path).read_text(encoding='utf-8-sig'))
        elif path.startswith('ui/') and path.endswith('.html'):
            parser = AssetLinks()
            parser.feed((root/path).read_text(encoding='utf-8'))
            parser.close()
            links[path] = parser.urls
        elif path.startswith('ui/') and path.endswith('.css'):
            css = (root/path).read_text(encoding='utf-8')
            links[path] = re.findall(r'url\(\s*["\x27]?([^)"\x27\s]+)', css)

    assets = set()
    checked = 0
    for source, urls in links.items():
        for url in urls:
            target = local_target(source, url)
            if not target:
                continue
            path, anchor = target
            checked += 1
            if path not in tracked and path not in directories:
                errors.append(f'broken link: {source} -> {url}')
            elif anchor and path in anchors and anchor not in anchors[path]:
                errors.append(f'unknown heading: {source} -> {url}')
            if source.startswith('ui/') and source.endswith(('.html', '.css')):
                assets.add(path)
    for path in sorted(tracked - assets):
        if path.startswith('ui/') and path.endswith(('.js', '.css', '.svg')):
            errors.append(f'UI asset not referenced: {path}')
    summary = (f'{len(tracked)} tracked, {len(rows)} main entries, {len(catalog)} upstream entries, '
               f'{checked} local links, {len(assets)} UI assets')
    return summary, errors


def inventory(root, worktree=False):
    """Inspect pending moves without writing to the user's Git index."""
    def paths(*flags):
        raw = subprocess.check_output(['git', 'ls-files', '-z', *flags], cwd=root)
        return set(raw.decode('utf-8').split('\0')) - {''}

    if worktree:
        return paths('--cached', '--others', '--exclude-standard') - paths('--deleted')
    return paths('--cached')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worktree', action='store_true',
                        help='include untracked, non-ignored files and omit locally deleted paths')
    args = parser.parse_args()
    summary, errors = audit(ROOT, inventory(ROOT, args.worktree))
    if args.worktree:
        summary = summary.replace(' tracked,', ' worktree files,', 1)
    print(summary)
    for error in errors:
        print(error, file=sys.stderr)
    return int(bool(errors))


if __name__ == '__main__':
    sys.exit(main())
