"""Strict UTF-8 behavior for nochange_preflight evidence and inputs."""
import os
import subprocess
import sys
from pathlib import Path


from sup import nochange_preflight as ncp


SCRIPT = Path(ncp.__file__).resolve()
INVALID = "'utf-8' codec can't decode byte 0xff in position 4: invalid start byte"


def _decode_error(callback, expected):
    try:
        callback()
    except UnicodeDecodeError as error:
        assert str(error) == expected
    else:
        raise AssertionError('invalid UTF-8 was accepted')


def _invalid(path):
    path.write_bytes(b'good\xffbad')
    _decode_error(lambda: ncp.read(path), INVALID)


def _cli(tmp_path, evidence, extra=()):
    return subprocess.run(
        [sys.executable, '-B', str(SCRIPT), 'scope', str(evidence), *extra],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'},
        check=False,
    )


def test_invalid_utf8_refuses(tmp_path):
    _invalid(tmp_path / 'evidence.txt')


def test_invalid_utf8_errors_replace_refuses(tmp_path):
    _invalid(tmp_path / 'evidence.txt')


def test_invalid_utf8_errors_ignore_refuses(tmp_path):
    _invalid(tmp_path / 'evidence.txt')


def test_valid_utf8_twin_is_accepted(tmp_path):
    path = tmp_path / 'valid.txt'
    path.write_bytes('good café'.encode('utf-8'))
    assert ncp.read(path) == 'good café'


def test_utf8_bom_text_is_preserved(tmp_path):
    path = tmp_path / 'bom.txt'
    path.write_bytes(b'\xef\xbb\xbftext')
    assert ncp.read(path) == '\ufefftext'


def test_empty_file_behavior_is_preserved(tmp_path):
    path = tmp_path / 'empty.txt'
    path.write_bytes(b'')
    assert ncp.read(path) == ''


def test_missing_path_behavior_is_preserved(tmp_path):
    assert ncp.read(tmp_path / 'missing.txt') == ''


def test_dangling_symlink_behavior_is_preserved(tmp_path):
    link = tmp_path / 'dangling'
    link.symlink_to(tmp_path / 'missing-target')
    assert ncp.read(link) == ''


def test_fifo_behavior_is_preserved(tmp_path):
    fifo = tmp_path / 'pipe'
    os.mkfifo(fifo)
    assert ncp.read(fifo) == ''


def test_existing_target_symlink_behavior_is_preserved(tmp_path):
    target = tmp_path / 'target.txt'
    target.write_text('target text', encoding='utf-8')
    link = tmp_path / 'link'
    link.symlink_to(target)
    assert ncp.read(link) == 'target text'


def test_baseline_plan_decode_refusal(tmp_path):
    log = tmp_path / 'full.log'
    log.write_bytes(b'good\xffbad')
    evidence = tmp_path / 'evidence.txt'
    evidence.write_text(f'Full log (read only the section you need): {log}\n', encoding='utf-8')
    _decode_error(lambda: ncp.baseline_plan(ncp.read(evidence)), INVALID)


def test_main_invalid_utf8_refusal(tmp_path):
    evidence = tmp_path / 'evidence.txt'
    evidence.write_bytes(b'good\xffbad')
    result = _cli(tmp_path, evidence)
    assert result.returncode == 1
    assert result.stderr.rstrip().endswith(f'UnicodeDecodeError: {INVALID}')

    evidence.write_text('valid evidence', encoding='utf-8')
    packet = tmp_path / 'packet.txt'
    packet.write_bytes(b'x' * 33 + b'\xff')
    result = _cli(tmp_path, evidence, ('--packet', str(packet)))
    assert result.returncode == 1
    assert result.stderr.rstrip().endswith(
        "UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff in position 33: invalid start byte"
    )

    packet.write_text('EXPECTED_FILES: ["sup/nochange_preflight.py"]\n', encoding='utf-8')
    guidance = tmp_path / 'guidance.txt'
    guidance.write_bytes(b'good\xffbad')
    result = _cli(tmp_path, evidence, ('--packet', str(packet), '--guidance', str(guidance)))
    assert result.returncode == 1
    assert result.stderr.rstrip().endswith(f'UnicodeDecodeError: {INVALID}')


def test_full_log_over_65536_bytes_is_read_completely(tmp_path):
    path = tmp_path / 'full.log'
    expected = 'x' * 173951
    path.write_text(expected, encoding='utf-8')
    assert len(ncp.read(path)) == len(expected)


def test_full_log_over_65536_bytes_is_not_refused(tmp_path):
    path = tmp_path / 'full.log'
    path.write_text('x' * 173951, encoding='utf-8')
    assert ncp.read(path).endswith('x')


def test_crlf_and_cr_normalization_is_preserved(tmp_path):
    path = tmp_path / 'newlines.txt'
    path.write_bytes(b'one\r\ntwo\rthree')
    assert ncp.read(path) == Path(path).read_text(encoding='utf-8')
    assert ncp.read(path) == 'one\ntwo\nthree'


def test_directory_behavior_is_preserved(tmp_path):
    directory = tmp_path / 'directory'
    directory.mkdir()
    assert ncp.read(directory) == ''
