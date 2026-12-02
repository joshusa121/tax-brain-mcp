"""Redact evidence before publication/storage without changing numeric data.

One Redactor instance is one run: repeated identifiers share an alias across files.
Mappings remain in memory. JSON/JSONL are parsed recursively (including JSON inside
strings), so escaped paths stay valid JSON. Source hashes are never recalculated.
Runtime configuration files must not be redacted; only saved evidence copies are.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

SEP = r"[\\/]+"
HOME_PATTERN = re.compile(
    rf"(?i)(?:[a-z]:{SEP}Users{SEP}|/[a-z]/[U]sers/|/[h]ome/|/[U]sers/)[^\\/\s\"'<>`]+"
)
UUID_PATTERN = re.compile(r"(?i)\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b")
TOOL_ID_PATTERN = re.compile(r"\b(?:toolu_|call_)[A-Za-z0-9_-]{16,}\b")
# These prefixes describe path structure, never a particular user's name.
PATH_START = r"(?<![A-Za-z])(?:[A-Za-z]:[\\/]+|/[a-z]/|/[h]ome/|/[U]sers/)"
PATH_PART = r"[^\s\"'`<>\r\n]*?"
PATH_RULES = [
    (re.compile(r"(?i)[A-Z]:[\\/]+Program Files(?: \(x86\))?[\\/]+(?:nodejs|Git)(?=[\\/\s\"'`)]|$)"), "<CLI_INSTALL>"),
    (re.compile(r"(?<![A-Za-z])/(?:tmp|var/folders)(?=/)"), "<TEMP>"),
    (re.compile(PATH_START + PATH_PART + r"inheritance-tax-agent(?=[\\/\s\"'`)]|$)", re.I), "<ORIGINAL_REPO>"),
    (re.compile(PATH_START + PATH_PART + r"orca[\\/]+workspaces[\\/]+[^\\/\s\"'`<>]+[\\/]+[^\\/\s\"'`<>]+", re.I), "<WORKSPACE>"),
    (re.compile(PATH_START + PATH_PART + r"(?:AppData[\\/]+Local[\\/]+Temp|tmp)(?=[\\/\s\"'`)]|$)", re.I), "<TEMP>"),
    (re.compile(PATH_START + PATH_PART + r"AppData[\\/]+(?:Local[\\/]+Programs|Roaming[\\/]+npm)(?=[\\/\s\"'`)]|$)", re.I), "<CLI_INSTALL>"),
]


class Redactor:
    def __init__(self, *, workspace=None, original_repo=None, secrets=(), namespace=None):
        self.ids: dict[str, str] = {}
        self.namespace = namespace
        self.secrets = [s for s in (*secrets, os.environ.get('LAW_OC', '')) if s]
        roots = [(original_repo or os.environ.get('ORIGINAL_REPO'), '<ORIGINAL_REPO>'),
                 (workspace or Path(__file__).resolve().parents[1], '<WORKSPACE>'),
                 (tempfile.gettempdir(), '<TEMP>'), (Path.home(), '<HOME>')]
        self.roots = []
        for root, alias in roots:
            if root:
                parts = re.split(r'[\\/]+', str(root).rstrip('/\\'))
                self.roots.append((re.compile(SEP.join(map(re.escape, parts)) + r'(?=[\\/\s\"\'`)]|$)', re.I), alias))

    def _identifier(self, match):
        value = match[0].lower() if UUID_PATTERN.fullmatch(match[0]) else match[0]
        if value not in self.ids:
            # Parallel proxy/CLI writers share a random run namespace through
            # their environment. Alias assignment then does not depend on order.
            token = (hashlib.sha256((self.namespace + value).encode()).hexdigest()[:24]
                     if self.namespace is not None else f'{len(self.ids) + 1:02}')
            self.ids[value] = f'session-{token}'
        return self.ids[value]

    def text(self, value: str) -> str:
        # Redact nested serialized JSON without destroying its escaping.
        stripped = value.strip()
        if stripped.startswith(('{', '[')):
            try:
                obj = json.loads(value)
            except (ValueError, TypeError):
                pass
            else:
                changed = self.value(obj)
                if changed == obj:
                    return value
                return json.dumps(changed, ensure_ascii=False, indent=2 if '\n' in value else None) + ('\n' if value.endswith('\n') else '')
        for pattern, alias in PATH_RULES:
            value = pattern.sub(alias, value)
        for pattern, alias in self.roots:
            value = pattern.sub(alias, value)
        value = HOME_PATTERN.sub('<HOME>', value)
        value = UUID_PATTERN.sub(self._identifier, value)
        value = TOOL_ID_PATTERN.sub(self._identifier, value)
        for secret in self.secrets:
            value = value.replace(secret, '<REDACTED>')
        return value

    def value(self, value):
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, list):
            return [self.value(x) for x in value]
        if isinstance(value, dict):
            return {self.text(k): self.value(v) for k, v in value.items()}
        return value

    def document(self, text: str, suffix='') -> str:
        if suffix == '.json':
            original = json.loads(text)
            changed = self.value(original)
            return text if original == changed else json.dumps(changed, ensure_ascii=False, indent=2) + '\n'
        if suffix == '.jsonl':
            return ''.join(self.text(line) + '\n' for line in text.splitlines())
        return self.text(text)

    def write_text(self, path, text):
        path = Path(path)
        path.write_text(self.document(text, path.suffix), encoding='utf-8')

    def dump(self, path, value):
        Path(path).write_text(json.dumps(self.value(value), ensure_ascii=False, indent=2, default=str), encoding='utf-8')


def tracked_files(root):
    names = subprocess.check_output(['git', 'ls-files', '-z'], cwd=root).decode('utf-8').split('\0')
    return [Path(root) / name for name in names if name]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paths', nargs='*', default=['docs', 'scripts'])
    parser.add_argument('--original-repo', type=Path, default=os.environ.get('ORIGINAL_REPO'))
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    redactor = Redactor(original_repo=args.original_repo)
    changed = 0
    for path in sorted(tracked_files(root)):
        rel = path.relative_to(root)
        if not any(rel == Path(p) or Path(p) in rel.parents for p in args.paths):
            continue
        if path.name == '2026-12-01-prepublish-audit.md':
            continue  # Historical audit is append-only and already contains no raw paths/IDs.
        try:
            before = path.read_text(encoding='utf-8')
        except UnicodeError:
            continue
        after = redactor.document(before, path.suffix)
        if before != after:
            path.write_text(after, encoding='utf-8')
            changed += 1
    print(f'Redacted files: {changed}; identifier aliases: {len(redactor.ids)}')


if __name__ == '__main__':
    main()
