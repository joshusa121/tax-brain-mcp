"""Copy a clean tracked tree into a local, single-commit public export.

No remote is created or contacted. Secret values, historical emails and absolute
paths are never printed. LAW_OC is read only in memory from the environment or
LAW_MCP_CONFIG (default: the local Claude JSON configuration).
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.parse import quote, unquote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.redact_evidence import HOME_PATTERN, UUID_PATTERN

# Docs are opt-in: no raw client logs, historical audits or future files enter
# an export just because they were added to the private repository.
DOC_FILES = frozenset({
    'docs/law-mcp-usage.md',
    'docs/research/2026-12-01-open-law-mcp.md',
    'docs/verify/2026-12-01-clients-final.md',
    'docs/verify/2026-12-01-independent-rerun.md',
    'docs/verify/2026-12-01-law-recheck.md',
    'docs/verify/pending-review.md',
})
RESPONSE_FILES = frozenset(
    f'docs/verify/2026-12-01-clients-final/{client}-{example:02}-{tool}.json'
    for client in ('claude', 'codex') for example in range(1, 5)
    for tool in ('inheritance_intake', 'inheritance_review', 'inheritance_deadlines', 'inheritance_split_plans')
)
REPORT = 'docs/verify/PUBLISH-CHECK.md'
CATEGORIES = ('home_paths', 'raw_uuids', 'emails', 'law_oc', 'secret_patterns',
              'credential_filenames', 'private_repo_links', 'historical_author_emails', 'client_metadata')
# These are detection-rule names, not recorded client values. Matching examines
# mapping keys, so Python connection variables named session are not exceptions.
# No file or directory is exempted from the metadata gate.
METADATA_KEYS = frozenset(('total_cost_usd', 'usage', 'session_id', 'thread_id',
                          'duration_api_ms', 'service_tier', 'cost', 'cost_usd',
                          'session', 'duration', 'duration_ms', 'input_tokens',
                          'output_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens'))
METADATA_TEXT = re.compile(r'''["'](''' + '|'.join(METADATA_KEYS) + r''')["']\s*:''', re.I)
EMAIL_PATTERN = re.compile(r'(?<![\w.+%-])[A-Za-z0-9][A-Za-z0-9._%+-]*@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,}(?![\w.-])')
# RFC-reserved examples only, and only in prose documentation; never waive a
# historical author address even if it resembles an example.
EXAMPLE_EMAILS = {name + '@' + 'example.com' for name in ('user', 'you')}
PRIVATE_LINK = re.compile(r'(?:https?://)?github\.com/joshusa121/tax-brain-mcp(?:-dev)?/(?:pull|actions|commit)(?:/|\b)', re.I)
SECRET_PATTERNS = [
    re.compile(r'(?<![\w-])sk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}'),
    re.compile(r'\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})\b'),
    re.compile(r'\b(?:AKIA|ASIA)[A-Z0-9]{16}\b'),
    re.compile(r'\bAIza[0-9A-Za-z_-]{30,}\b'),
    re.compile(r'\bxox[baprs]-[A-Za-z0-9-]{20,}\b'),
    re.compile(r'\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b'),
    re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----'),
    re.compile(r'''(?i)\b(?:api[_-]?key|access[_-]?token|password|client[_-]?secret)\s*[=:]\s*["'](?!<|\$|example|test|placeholder)[A-Za-z0-9_+/-]{16,}["']'''),
]
CREDENTIAL_NAME = re.compile(r'(?i)(?:\.env(?:\..*)?|auth\.json|tokens?\.json|credentials(?:\..*)?|\.git-credentials|\.netrc|\.npmrc|\.pypirc|id_(?:rsa|dsa|ecdsa|ed25519)(?:\.pub)?|.*\.(?:pem|key|p12|pfx))')


class ExportError(Exception):
    """Only fixed, non-sensitive descriptions may be used in this exception."""


def git(root, *args, env=None):
    result = subprocess.run(['git', '-C', str(root), *args], capture_output=True, env=env)
    if result.returncode:
        raise ExportError('Git operation failed; no command output is disclosed')
    return result.stdout


def load_law_oc():
    if os.environ.get('LAW_OC'):
        return os.environ['LAW_OC']
    path = Path(os.environ.get('LAW_MCP_CONFIG', str(Path.home() / '.claude.json')))
    try:
        config = json.loads(path.read_text(encoding='utf-8'))
        values = {server.get('env', {}).get('LAW_OC')
                  for server in config.get('mcpServers', {}).values()}
        values.discard(None)
        values.discard('')
        if len(values) != 1:
            raise ExportError('Exactly one local LAW_OC value is required for the check')
        return values.pop()
    except (OSError, ValueError, TypeError, AttributeError):
        raise ExportError('Local LAW_OC could not be read; export stopped') from None


def tracked_names(root):
    return [name for name in git(root, 'ls-files', '-z').decode('utf-8').split('\0') if name]


def history_emails(root):
    # --all covers every locally fetched branch, not just the current branch.
    return set(git(root, 'log', '--all', '--format=%ae%n%ce').decode('utf-8').splitlines()) - {''}


def is_noreply(address):
    return address.lower().rsplit('@', 1)[-1] in {'noreply.github.com', 'users.noreply.github.com'}


def included(name):
    return (not name.startswith('docs/') or name.startswith('docs/examples/')
            or name in DOC_FILES or name in RESPONSE_FILES)


def metadata_count(value):
    if isinstance(value, dict):
        return sum(int(k.lower() in METADATA_KEYS) + metadata_count(v) for k, v in value.items())
    if isinstance(value, list):
        return sum(metadata_count(v) for v in value)
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (ValueError, TypeError):
            return len(METADATA_TEXT.findall(value.replace('\\"', '"')))
        return metadata_count(decoded) if decoded != value else 0
    return 0


def server_response(value):
    """Extract only the validated MCP envelope, never the client's wrapper.

Do not remove nested fields from a server result: unexpected metadata there is
an error for a reviewer, not permission to silently alter calculation evidence.
"""
    from tax_brain_mcp.envelope import EvidenceEnvelope
    fields = set(EvidenceEnvelope.model_fields)
    if isinstance(value, dict):
        if fields <= value.keys():
            if set(value) - fields - METADATA_KEYS:
                raise ExportError('Unexpected envelope fields; review server evidence')
            result = {key: value[key] for key in value if key in fields}
            EvidenceEnvelope.model_validate(result)
            if metadata_count(result):
                raise ExportError('Server envelope contains client metadata; export stopped')
            return result
        for key in ('structuredContent', 'response', 'result'):
            if key in value:
                return server_response(value[key])
        content = value.get('content', [])
        if len(content) == 1 and content[0].get('type') == 'text':
            return server_response(json.loads(content[0]['text']))
    raise ExportError('Final response is not a recognized server envelope')


def scan_files(root, names, *, law_oc, old_emails):
    counts = dict.fromkeys(CATEGORIES, 0)
    # Variants are built in memory only; binary files are scanned as bytes too.
    secret_variants = {law_oc, quote(law_oc, safe=''), json.dumps(law_oc)[1:-1]}
    for name in names:
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise ExportError('Export contains a symlink or a missing tracked file')
        raw = path.read_bytes()
        text = raw.decode('utf-8', errors='replace')
        counts['home_paths'] += len(HOME_PATTERN.findall(text))
        counts['raw_uuids'] += len(UUID_PATTERN.findall(text))
        counts['emails'] += sum(not is_noreply(address) and not (
            path.suffix == '.md' and address in EXAMPLE_EMAILS) for address in EMAIL_PATTERN.findall(text))
        counts['law_oc'] += sum(raw.count(v.encode()) for v in secret_variants if v)
        counts['secret_patterns'] += sum(len(pattern.findall(text)) for pattern in SECRET_PATTERNS)
        counts['credential_filenames'] += int(any(CREDENTIAL_NAME.fullmatch(part) for part in Path(name).parts))
        counts['private_repo_links'] += len(PRIVATE_LINK.findall(text))
        counts['historical_author_emails'] += sum(raw.count(email.encode()) for email in old_emails)
        counts['client_metadata'] += metadata_count(text)
    return counts


def markdown_targets(text):
    # Ignore fenced code examples; check inline/image, reference and HTML links.
    text = re.sub(r'(?ms)^```.*?^```[^\n]*', '', text)
    targets = re.findall(r'!?\[[^\]]*\]\(([^)]+)\)', text)
    targets += re.findall(r'(?m)^\s*\[[^\]]+\]:\s*(\S+)', text)
    targets += re.findall(r'''(?:href|src)=["']([^"']+)["']''', text, re.I)
    return [target.strip().split(' "', 1)[0].strip('<>').split('#', 1)[0] for target in targets]


def check_markdown_links(root, names):
    missing = 0
    for name in names:
        if not name.endswith('.md'):
            continue
        for target in markdown_targets((root / name).read_text(encoding='utf-8')):
            if not target or re.match(r'[a-zA-Z]+:|//', target):
                continue
            candidate = ((root if target.startswith('/') else (root / name).parent) / unquote(target.lstrip('/'))).resolve()
            if not candidate.is_relative_to(root.resolve()) or not candidate.exists():
                missing += 1
    return missing


def check_readme_links(root):
    return check_markdown_links(root, ['README.md'])


def inventory(root, names):
    groups = defaultdict(lambda: {'files': 0, 'bytes': 0})
    for name in names:
        parts = Path(name).parts
        group = parts[0] if len(parts) > 1 else '(root)'
        groups[group]['files'] += 1
        groups[group]['bytes'] += (root / name).stat().st_size
    return dict(sorted(groups.items()))


def export(root, out, author_name, author_email, *, law_oc, old_emails):
    root, out = root.resolve(), out.resolve()
    if out == root or out.is_relative_to(root) or root.is_relative_to(out):
        raise ExportError('Output must be outside the source repository')
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ExportError('Output already exists and is not empty; nothing changed')
    if not author_name.strip() or not EMAIL_PATTERN.fullmatch(author_email) or not is_noreply(author_email):
        raise ExportError('A name and a GitHub noreply author email are required')
    if git(root, 'status', '--porcelain', '--untracked-files=no').strip():
        raise ExportError('Commit tracked source changes before exporting')
    source = git(root, 'rev-parse', 'HEAD').decode().strip()
    tracked = tracked_names(root)
    names = [name for name in tracked if included(name)]
    excluded = sorted(set(tracked) - set(names))
    if not (DOC_FILES | RESPONSE_FILES) <= set(names):
        raise ExportError('Required public documents or final 32 responses are missing')
    for name in names:
        path = root / name
        if Path(name).is_absolute() or '..' in Path(name).parts or '.git' in Path(name).parts or path.is_symlink():
            raise ExportError('Unsafe tracked path; export stopped')
    out.mkdir(parents=True, exist_ok=True)
    for name in names:
        target = out / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if name in RESPONSE_FILES:
            original = json.loads((root / name).read_text(encoding='utf-8'))
            response = server_response(original)
            target.write_text(json.dumps(response, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        else:
            shutil.copyfile(root / name, target)
        # Preserve executable permissions on POSIX without copying Git metadata.
        shutil.copymode(root / name, target)
    counts = scan_files(out, names, law_oc=law_oc, old_emails=old_emails)
    missing = check_markdown_links(out, names)
    if any(counts.values()) or missing:
        print(json.dumps({'checks': counts, 'broken_markdown_links': missing, 'commit_created': False}))
        raise ExportError('Publication check failed; copied files remain without a commit')
    names = sorted(set(names) | {REPORT})
    report = ['# 공개본 점검', '', f'날짜: {date.today().isoformat()}',
              f'원본: 비공개 개발 저장소 기록(커밋 {source})', f'전체 파일 수: {len(names)}', '',
              '추적 파일만 복사했고 이 파일을 추가했다. 기존 Git 이력과 원격 설정은 포함하지 않는다.', '',
              '| 검사 | 건수 |', '|---|---:|']
    report += [f'| {name} | {count} |' for name, count in counts.items()]
    report += ['', f'포함된 Markdown 전체 상대 링크 오류: {missing}', '', '## 포함 문서', '']
    report += [f'- `{name}`' for name in names if name.startswith('docs/')]
    report += ['', f'docs 허용 목록 밖의 추적 파일 {len(excluded)}개는 비공개 개발 저장소에 보관한다.',
               '원시 클라이언트 기록과 내부 감사·개발 기록은 포함하지 않는다. 최종 응답 32개는 서버 봉투만 담는다.']
    report += ['', '이 검사는 알려진 패턴과 현재 로컬 LAW_OC·이전 작성자 이메일의 일치 검사다.',
               '알려지지 않은 비밀 형식이나 법률 판단의 정확성을 보증하지 않는다.', '']
    (out / REPORT).parent.mkdir(parents=True, exist_ok=True)
    (out / REPORT).write_text('\n'.join(report), encoding='utf-8')
    # Check the generated report too, before creating any Git commit.
    final = scan_files(out, names, law_oc=law_oc, old_emails=old_emails)
    if any(final.values()):
        print(json.dumps({'checks': final, 'commit_created': False}))
        raise ExportError('Generated report failed publication check; no commit created')
    env = {**os.environ, 'GIT_AUTHOR_NAME': author_name, 'GIT_COMMITTER_NAME': author_name,
           'GIT_AUTHOR_EMAIL': author_email, 'GIT_COMMITTER_EMAIL': author_email}
    # Do not inherit alternate Git directories, indexes, templates or extra config.
    for name in list(env):
        if name.startswith('GIT_') and name not in {'GIT_AUTHOR_NAME', 'GIT_COMMITTER_NAME',
                                                  'GIT_AUTHOR_EMAIL', 'GIT_COMMITTER_EMAIL'}:
            del env[name]
    git(out, '-c', 'init.templateDir=', 'init', '-b', 'main', env=env)
    # The output began empty and contains only copies plus REPORT. Avoid passing
    # a potentially huge filename list through Windows' command-line limit.
    git(out, '-c', 'core.autocrlf=false', 'add', '--all', '--force', env=env)
    git(out, '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=',
        '-c', 'user.name=' + author_name, '-c', 'user.email=' + author_email,
        'commit', '-m', 'tax-brain-mcp v0.1', env=env)
    commit = git(out, 'rev-parse', 'HEAD', env=env).decode().strip()
    result = {'source_commit': source, 'commit': commit, 'files': len(names),
              'top_level': inventory(out, names), 'checks': final,
              'broken_readme_links': check_readme_links(out), 'broken_markdown_links': missing,
              'docs_files': [name for name in names if name.startswith('docs/')], 'excluded_count': len(excluded),
              'author_email_is_noreply': True, 'commit_count': 1, 'remotes': 0}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--author-name', required=True)
    parser.add_argument('--author-email', required=True)
    args = parser.parse_args()
    try:
        export(ROOT, args.out, args.author_name, args.author_email,
               law_oc=load_law_oc(), old_emails=history_emails(ROOT))
    except ExportError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception as exc:
        # Never emit traceback, source paths, Git stderr or secret-bearing text.
        print('Export failed (' + type(exc).__name__ + '); inspect locally without logging secrets', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
