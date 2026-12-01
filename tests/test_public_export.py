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
    assert len(RESPONSE_FILES) == 32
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
    with pytest.raises(ExportError, match='32 responses'):
        export(root, out, 'Test', '1+test@users.noreply.github.com',
               law_oc='synthetic-local-value', old_emails=set())
    assert not out.exists()
