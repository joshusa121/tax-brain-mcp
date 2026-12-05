import json
from pathlib import Path
import uuid

import pytest

from scripts.export_public import (
    DOC_FILES, RESPONSE_FILES, METADATA_KEYS, ExportError, check_readme_links,
    check_markdown_links, export, git, included, scan_files, server_response,
)
from tax_brain_mcp.server import inheritance_intake

ARCHIVED = ('docs/verify/2026-12-01-prepublish-audit.md',
            'docs/verify/2026-12-01-prepublish-recheck.md', 'docs/IMPLEMENTATION.md')


def scan(root, content, filename='sample.txt', *, key='synthetic-local-value', emails=()):
    path = root / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding='utf-8')
    return scan_files(root, [filename], law_oc=key, old_emails=emails)


@pytest.mark.parametrize('category,filename,content', [
    ('home_paths', 'sample.txt', '/'.join(['', 'home', 'person', 'file'])),
    ('raw_uuids', 'sample.txt', str(uuid.uuid4())),
    ('emails', 'sample.txt', 'person' + '@' + 'invalid.example'),
    ('law_oc', 'sample.txt', 'synthetic-local-value'),
    ('secret_patterns', 'sample.txt', 'sk-' + 'a' * 32),
    ('secret_patterns', 'sample.txt', '-----BEGIN ' + 'PRIVATE KEY-----'),
    ('credential_filenames', '.env', 'nothing'),
    ('private_repo_links', 'sample.txt', 'https://github.com/' + 'joshusa121/' + 'tax-brain-mcp/' + 'pull/1'),
])
def test_publication_gate_detects_each_forbidden_category(tmp_path, category, filename, content):
    assert scan(tmp_path, content, filename)[category] > 0


def test_historical_email_is_checked_even_if_noreply_or_document_example(tmp_path):
    for address in ['1+' + 'sample@users.noreply.github.com', 'user' + '@' + 'example.com']:
        result = scan(tmp_path, address, 'README.md', emails=[address])
        assert result['emails'] == 0
        assert result['historical_author_emails'] == 1


def test_email_exemptions_and_old_false_positive(tmp_path):
    assert not any(scan(tmp_path, '+@pytest.mark.parametrize').values())
    assert scan(tmp_path, 'user' + '@' + 'example.com', 'README.md')['emails'] == 0
    assert scan(tmp_path, 'user' + '@' + 'example.com', 'sample.txt')['emails'] == 1
    assert scan(tmp_path, 'attacker' + '@' + 'noreply.github.com.invalid')['emails'] == 1


def source_repo(tmp_path, content):
    root = tmp_path / 'source'
    root.mkdir()
    git(root, 'init', '-b', 'main')
    (root / 'README.md').write_text(content, encoding='utf-8')
    for name in ARCHIVED:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('private audit', encoding='utf-8')
    for name in DOC_FILES:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('# Public verification\n', encoding='utf-8')
    envelope = inheritance_intake({})
    for name in RESPONSE_FILES:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(envelope, ensure_ascii=False), encoding='utf-8')
    git(root, 'add', '.')
    git(root, '-c', 'user.name=Test', '-c', 'user.email=1+test@users.noreply.github.com',
        '-c', 'commit.gpgsign=false', 'commit', '-m', 'fixture')
    (root / 'untracked.txt').write_text('not exported', encoding='utf-8')
    return root


def test_failed_scan_never_creates_git_commit(tmp_path, capsys):
    root = source_repo(tmp_path, 'synthetic-local-value')
    out = tmp_path / 'public'
    with pytest.raises(ExportError, match='Publication check failed'):
        export(root, out, 'Test', '1+test@users.noreply.github.com',
               law_oc='synthetic-local-value', old_emails=set())
    assert not (out / '.git').exists()
    assert 'synthetic-local-value' not in capsys.readouterr().out


def test_single_root_commit_only_tracked_files_and_no_remote(tmp_path):
    root = source_repo(tmp_path, '# Public\n')
    out = tmp_path / 'public'
    result = export(root, out, 'Test', '1+test@users.noreply.github.com',
                    law_oc='synthetic-local-value', old_emails=set())
    assert result['files'] == 2 + len(DOC_FILES) + len(RESPONSE_FILES)
    assert git(out, 'rev-list', '--count', 'HEAD').strip() == b'1'
    assert git(out, 'remote').strip() == b''
    assert git(out, 'status', '--porcelain').strip() == b''
    assert not (out / 'untracked.txt').exists()
    assert not any((out / name).exists() for name in ARCHIVED)
    before = (out / 'README.md').read_bytes()
    with pytest.raises(ExportError, match='not empty'):
        export(root, out, 'Test', '1+test@users.noreply.github.com',
               law_oc='synthetic-local-value', old_emails=set())
    assert (out / 'README.md').read_bytes() == before


def test_readme_cannot_link_to_excluded_or_missing_file(tmp_path):
    root = source_repo(tmp_path, '[audit](docs/verify/2026-12-01-prepublish-audit.md)')
    out = tmp_path / 'public'
    with pytest.raises(ExportError, match='Publication check failed'):
        export(root, out, 'Test', '1+test@users.noreply.github.com',
               law_oc='synthetic-local-value', old_emails=set())
    assert check_readme_links(out) == 1
    assert not (out / '.git').exists()


@pytest.mark.parametrize('key', sorted(METADATA_KEYS))
def test_metadata_gate_checks_json_nested_json_and_plain_logs(tmp_path, key):
    record = {key: 0}
    for name, content in [('record.json', json.dumps(record)),
                          ('nested.json', json.dumps({'text': json.dumps(record)})),
                          ('record.txt', 'log: ' + json.dumps(record))]:
        assert scan(tmp_path, content, name)['client_metadata'] == 1


def test_docs_allowlist_never_includes_raw_logs_or_future_docs():
    assert len(RESPONSE_FILES) == 56
    assert included('docs/verify/v0.4-clients.md') and included('docs/verify/v0.4-gift.md')
    assert included('docs/verify/v0.4-clients/codex-02-gift_case_review.json')
    assert not included('docs/verify/v0.4-clients/codex-02-gift_case_review.attempt-1.stdout.txt')
    assert not included('docs/verify/v0.4-public-export.json')
    assert included('docs/verify/v0.3-clients.md')
    assert included('docs/verify/v0.3-insurance.md')
    assert not included('docs/verify/v0.3-clients/codex-01-employee_insurance_rules.attempt-1.stdout.txt')
    assert included('docs/verify/v0.2-independent.md')
    assert included('docs/verify/v0.2-clients.md')
    assert not included('docs/verify/v0.2-withholding.md')
    assert not included('docs/verify/v0.2-independent/external-hometax-A.txt')
    assert not included('docs/verify/v0.2-clients/claude-01-payroll_withholding_tax.attempt-1.stdout.txt')
    assert included('docs/examples/new.입력.json')
    assert included('tests/fixtures/snapshot.json')
    assert not included('docs/verify/future-report.md')
    stem = next(iter(RESPONSE_FILES)).removesuffix('.json')
    for suffix in ['.attempts.json', '.attempt-1.command.json', '.stdout.txt', '.rpc.jsonl', '.error.json']:
        assert not included(stem + suffix)


def test_server_projection_drops_wrapper_metadata_without_mutating_source():
    envelope = inheritance_intake({})
    key = sorted(METADATA_KEYS)[0]
    source = {'response': {'result': {'structuredContent': envelope}}, key: 12}
    before = json.dumps(source, sort_keys=True)
    assert server_response(source) == envelope
    assert json.dumps(source, sort_keys=True) == before
    assert server_response({**envelope, key: 12}) == envelope
    invalid = {**envelope, '결과': {key: 12}}
    with pytest.raises(ExportError, match='metadata'):
        server_response(invalid)


def test_all_included_markdown_links_are_a_gate(tmp_path):
    root = source_repo(tmp_path, '# Public')
    doc = root / 'docs/verify/pending-review.md'
    doc.write_text('[missing][old]\n\n[old]: ../IMPLEMENTATION.md\n', encoding='utf-8')
    git(root, 'add', '.')
    git(root, '-c', 'user.name=Test', '-c', 'user.email=1+test@users.noreply.github.com',
        '-c', 'commit.gpgsign=false', 'commit', '-m', 'broken reference')
    out = tmp_path / 'public'
    with pytest.raises(ExportError, match='Publication check failed'):
        export(root, out, 'Test', '1+test@users.noreply.github.com',
               law_oc='synthetic-local-value', old_emails=set())
    assert check_readme_links(out) == 0
    assert check_markdown_links(out, sorted(DOC_FILES)) == 1
    assert not (out / '.git').exists()


def test_missing_final_response_stops_before_copy(tmp_path):
    root = source_repo(tmp_path, '# Public')
    git(root, 'rm', next(iter(RESPONSE_FILES)))
    git(root, '-c', 'user.name=Test', '-c', 'user.email=1+test@users.noreply.github.com',
        '-c', 'commit.gpgsign=false', 'commit', '-m', 'missing response')
    out = tmp_path / 'public'
    with pytest.raises(ExportError, match='final server responses'):
        export(root, out, 'Test', '1+test@users.noreply.github.com',
               law_oc='synthetic-local-value', old_emails=set())
    assert not out.exists()


def public_clone(tmp_path, monkeypatch):
    from scripts import export_public as module
    out = tmp_path / 'public'
    out.mkdir()
    git(out, 'init', '-b', 'main')
    (out / 'README.md').write_text('old public readme\n', encoding='utf-8')
    (out / 'obsolete.txt').write_text('remove me\n', encoding='utf-8')
    (out / '.gitignore').write_text('cache/\nignored-new.txt\n', encoding='utf-8')
    git(out, 'add', '.')
    git(out, '-c', 'user.name=Original', '-c', 'user.email=1+original@users.noreply.github.com',
        '-c', 'commit.gpgsign=false', 'commit', '-m', 'first public commit')
    previous = git(out, 'rev-parse', 'HEAD').decode().strip()
    git(out, 'remote', 'add', 'origin', module.PUBLIC_ORIGINS[1])
    git(out, 'update-ref', 'refs/remotes/origin/main', previous)
    # Offline remote stands in for GitHub, while preflight still checks the real URL.
    remote = tmp_path / 'remote.git'
    git(tmp_path, 'clone', '--bare', str(out), str(remote))
    calls = []
    def fetch(target):
        calls.append(target)
        git(target, 'fetch', str(remote), 'main:refs/remotes/origin/main')
    monkeypatch.setattr(module, 'fetch_public', fetch)
    return out, previous, calls


def test_onto_keeps_history_origin_and_ignored_cache(tmp_path, monkeypatch):
    root = source_repo(tmp_path, '# Updated public\n')
    (root / '.gitignore').write_text('cache/\n', encoding='utf-8')
    git(root, 'add', '.')
    git(root, '-c', 'user.name=Test', '-c', 'user.email=1+test@users.noreply.github.com',
        '-c', 'commit.gpgsign=false', 'commit', '-m', 'preserve cache ignore')
    out, previous, calls = public_clone(tmp_path, monkeypatch)
    (out / 'cache').mkdir()
    (out / 'cache/keep').write_bytes(b'untouched')
    config = (out / '.git/config').read_bytes()
    result = export(root, out, 'Publisher', '2+publisher@users.noreply.github.com',
                    law_oc='synthetic-local-value', old_emails=set(), onto=True, message='second public commit')
    assert calls == [out]
    assert result['commit_count'] == 2 and result['previous_commit'] == previous
    assert git(out, 'rev-parse', 'HEAD^').decode().strip() == previous
    assert git(out, 'rev-parse', 'origin/main').decode().strip() == previous
    assert git(out, 'show', '-s', '--format=%an|%ae|%cn|%ce|%s', 'HEAD').decode().strip() == (
        'Publisher|2+publisher@users.noreply.github.com|Publisher|2+publisher@users.noreply.github.com|second public commit')
    assert (out / '.git/config').read_bytes() == config
    assert (out / 'cache/keep').read_bytes() == b'untouched'
    assert 'obsolete.txt' in result['changes']['deleted']
    assert 'README.md' in result['changes']['modified']
    assert 'docs/verify/PUBLISH-CHECK.md' in result['changes']['added']
    assert 'cache/keep' not in git(out, 'ls-files').decode()
    assert not any(result['checks'].values()) and result['broken_markdown_links'] == 0
    assert git(out, 'status', '--porcelain').strip() == b''
    report = (out / result['changes_report']).read_text(encoding='utf-8')
    for paths in result['changes'].values():
        assert all(name in report for name in paths)


@pytest.mark.parametrize('failure', ['secret', 'link', 'after_stage'])
def test_onto_failure_restores_all_files_and_index(tmp_path, monkeypatch, failure, capsys):
    from scripts import export_public as module
    root = source_repo(tmp_path, 'synthetic-local-value' if failure == 'secret' else
                       '[broken](absent.md)' if failure == 'link' else '# Public')
    # Exercise a newly copied path ignored by the original public .gitignore.
    (root / 'ignored-new.txt').write_text('new file', encoding='utf-8')
    git(root, 'add', '.')
    git(root, '-c', 'user.name=Test', '-c', 'user.email=1+test@users.noreply.github.com',
        '-c', 'commit.gpgsign=false', 'commit', '-m', 'new export file')
    out, previous, calls = public_clone(tmp_path, monkeypatch)
    before = {name: (out / name).read_bytes() for name in module.tracked_names(out)}
    original_check = module.publication_checks
    if failure == 'after_stage':
        count = 0
        def check(*args, **kwargs):
            nonlocal count
            count += 1
            if count == 3:
                raise ExportError('Publication check failed after staging')
            return original_check(*args, **kwargs)
        monkeypatch.setattr(module, 'publication_checks', check)
    with pytest.raises(ExportError, match='Publication check failed'):
        export(root, out, 'Publisher', '2+publisher@users.noreply.github.com',
               law_oc='synthetic-local-value', old_emails=set(), onto=True, message='must not commit')
    assert git(out, 'rev-parse', 'HEAD').decode().strip() == previous
    assert git(out, 'status', '--porcelain').strip() == b''
    assert {name: (out / name).read_bytes() for name in module.tracked_names(out)} == before
    assert not (out / 'ignored-new.txt').exists()
    assert not (out / 'docs').exists()
    assert 'synthetic-local-value' not in capsys.readouterr().out


@pytest.mark.parametrize('invalid', ['dirty', 'untracked', 'branch', 'origin', 'ahead', 'ignored_collision'])
def test_onto_preflight_rejects_without_worktree_changes(tmp_path, monkeypatch, invalid):
    root = source_repo(tmp_path, '# Updated')
    out, previous, calls = public_clone(tmp_path, monkeypatch)
    if invalid == 'dirty':
        (out / 'README.md').write_text('unsaved', encoding='utf-8')
    elif invalid == 'untracked':
        (out / 'user.txt').write_text('keep', encoding='utf-8')
    elif invalid == 'branch':
        git(out, 'checkout', '-b', 'other')
    elif invalid == 'origin':
        git(out, 'remote', 'set-url', 'origin', 'https://example.com/not-public.git')
    elif invalid == 'ahead':
        git(out, '-c', 'user.name=Test', '-c', 'user.email=1+test@users.noreply.github.com',
            '-c', 'commit.gpgsign=false', 'commit', '--allow-empty', '-m', 'local work')
    elif invalid == 'ignored_collision':
        (root / 'ignored-new.txt').write_text('export', encoding='utf-8')
        git(root, 'add', '.')
        git(root, '-c', 'user.name=Test', '-c', 'user.email=1+test@users.noreply.github.com',
            '-c', 'commit.gpgsign=false', 'commit', '-m', 'collision')
        (out / 'ignored-new.txt').write_text('keep ignored data', encoding='utf-8')
    before = {p.relative_to(out):p.read_bytes() for p in out.rglob('*') if p.is_file() and '.git' not in p.parts}
    head = git(out, 'rev-parse', 'HEAD')
    with pytest.raises(ExportError):
        export(root, out, 'Publisher', '2+publisher@users.noreply.github.com',
               law_oc='synthetic-local-value', old_emails=set(), onto=True, message='must not commit')
    after = {p.relative_to(out):p.read_bytes() for p in out.rglob('*') if p.is_file() and '.git' not in p.parts}
    assert before == after and git(out, 'rev-parse', 'HEAD') == head
    assert bool(calls) == (invalid == 'ahead')


def test_onto_new_ignore_rules_cannot_expose_user_cache(tmp_path, monkeypatch):
    root = source_repo(tmp_path, '# Public')
    out, previous, _ = public_clone(tmp_path, monkeypatch)
    (out / 'cache').mkdir()
    (out / 'cache/keep').write_bytes(b'private cache')
    with pytest.raises(ExportError, match='ignore rules'):
        export(root, out, 'Publisher', '2+publisher@users.noreply.github.com',
               law_oc='synthetic-local-value', old_emails=set(), onto=True, message='must not commit')
    assert (out / 'cache/keep').read_bytes() == b'private cache'
    assert git(out, 'rev-parse', 'HEAD').decode().strip() == previous
    assert git(out, 'status', '--porcelain').strip() == b''


def test_onto_fresh_fetch_behind_main_stops_before_copy(tmp_path, monkeypatch):
    from scripts import export_public as module
    root = source_repo(tmp_path, '# Updated')
    out, previous, _ = public_clone(tmp_path, monkeypatch)
    # Another commit exists, but main/HEAD remain at the original public commit.
    git(out, 'checkout', '-b', 'remote-update')
    git(out, '-c', 'user.name=Test', '-c', 'user.email=1+test@users.noreply.github.com',
        '-c', 'commit.gpgsign=false', 'commit', '--allow-empty', '-m', 'new upstream')
    newer = git(out, 'rev-parse', 'HEAD').decode().strip()
    git(out, 'checkout', 'main')
    monkeypatch.setattr(module, 'fetch_public', lambda target: git(target, 'update-ref', 'refs/remotes/origin/main', newer))
    with pytest.raises(ExportError, match='freshly fetched'):
        export(root, out, 'Publisher', '2+publisher@users.noreply.github.com',
               law_oc='synthetic-local-value', old_emails=set(), onto=True, message='must not commit')
    assert git(out, 'rev-parse', 'HEAD').decode().strip() == previous
    assert (out / 'obsolete.txt').exists() and not (out / 'docs').exists()
