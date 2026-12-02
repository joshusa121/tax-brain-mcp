"""Publication guard: inspect every tracked file, including committed evidence."""
import json
from pathlib import Path
import uuid

from scripts.redact_evidence import HOME_PATTERN, UUID_PATTERN, Redactor, tracked_files


def test_tracked_files_have_no_home_paths_or_raw_uuids():
    root = Path(__file__).resolve().parents[1]
    violations = []
    for path in tracked_files(root):
        # No path exemptions: bytes decoded losslessly enough for ASCII patterns.
        text = path.read_bytes().decode('utf-8', errors='replace')
        counts = len(HOME_PATTERN.findall(text)), len(UUID_PATTERN.findall(text))
        if any(counts):
            violations.append((path.relative_to(root).as_posix(), counts))
    assert not violations, violations  # Counts and repository-relative paths only.


def test_redactor_preserves_json_values_and_identifier_correspondence(tmp_path):
    identifier = str(uuid.uuid4())
    user_path = 'C:' + '\\' + '\\'.join(['Users', 'example-user', 'file.json'])
    source = {'request': identifier, 'response': identifier, 'path': user_path,
              'nested': json.dumps({'id': identifier, 'path': user_path}),
              'tax': 213885000, 'evidence_count': 33, 'date': '2026-12-01',
              'sha256': 'a' * 64, 'isError': False}
    redactor = Redactor()
    output = tmp_path / 'evidence.json'
    redactor.dump(output, source)
    result = json.loads(output.read_text(encoding='utf-8'))
    assert result['request'] == result['response'] == 'session-01'
    assert json.loads(result['nested'])['id'] == result['request']
    assert result['path'].startswith('<HOME>')
    for key in ['tax', 'evidence_count', 'date', 'sha256', 'isError']:
        assert result[key] == source[key]
    assert redactor.document(output.read_text(encoding='utf-8'), '.json') == output.read_text(encoding='utf-8')


def test_jsonl_and_all_supported_home_path_forms():
    paths = ['C:' + '/Users/' + 'someone/x', '/c/' + 'Users/someone/x',
             '/home/' + 'someone/x', '/Users/' + 'someone/x']
    redactor = Redactor()
    source = '\n'.join(json.dumps({'path': p, 'value': 42}) for p in paths)
    rows = [json.loads(line) for line in redactor.document(source, '.jsonl').splitlines()]
    assert all(row == {'path': '<HOME>/x', 'value': 42} for row in rows)


def test_parallel_writers_keep_aliases_independent_of_arrival_order():
    first, second = str(uuid.uuid4()), str(uuid.uuid4())
    parent, proxy = Redactor(namespace='test-run'), Redactor(namespace='test-run')
    parent.text(first)
    proxy.text(second)
    assert parent.text(first) == proxy.text(first)
    assert parent.text(second) == proxy.text(second)
    assert parent.text(first) != Redactor(namespace='different-run').text(first)


def test_generic_cli_install_path_is_redacted_in_json():
    path = 'C:' + '\\' + '\\'.join(['Program Files', 'nodejs', 'node.exe'])
    result = json.loads(Redactor().document(json.dumps([path]), '.json'))
    assert result == ['<CLI_INSTALL>\\node.exe']
