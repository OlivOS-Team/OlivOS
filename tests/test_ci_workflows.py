import json
import re
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / '.github' / 'workflows'
ALL_TEST_OSES = [
    'ubuntu-latest',
    'ubuntu-24.04-arm',
    'windows-latest',
    'windows-11-arm',
    'macos-latest',
    'macos-26-intel',
]
PLATFORM_TEST_OSES = {
    'test-windows': ['windows-latest', 'windows-11-arm'],
    'test-linux': ['ubuntu-latest', 'ubuntu-24.04-arm'],
    'test-macos': ['macos-latest', 'macos-26-intel'],
}
PLATFORM_TEST_GATES = {
    'test-windows': 'all-test-windows-success',
    'test-linux': 'all-test-linux-success',
    'test-macos': 'all-test-macos-success',
}
PINNED_PYPI_PUBLISH = 'pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086'


def _read_workflow(name):
    return (WORKFLOW_DIR / name).read_text(encoding='utf-8')


def _read_action(name):
    return (WORKFLOW_DIR.parent / 'actions' / name / 'action.yml').read_text(encoding='utf-8')


def _job_blocks(text):
    jobs_text = text.split('\njobs:\n', 1)[1]
    blocks = {}
    current = None
    lines = []
    for line in jobs_text.splitlines():
        match = re.match(r'^  ([A-Za-z0-9_-]+):\s*$', line)
        if match:
            if current is not None:
                blocks[current] = '\n'.join(lines)
            current = match.group(1)
            lines = []
        elif current is not None:
            lines.append(line)
    if current is not None:
        blocks[current] = '\n'.join(lines)
    return blocks


def _job_needs(block):
    lines = block.splitlines()
    for index, line in enumerate(lines):
        match = re.match(r'^    needs:\s*(.*)$', line)
        if not match:
            continue
        value = match.group(1).strip()
        if value:
            return [value]
        needs = []
        for following in lines[index + 1:]:
            item = re.match(r'^      -\s*(\S+)\s*$', following)
            if item:
                needs.append(item.group(1))
            elif following.strip():
                break
        return needs
    return []


def _call_oses(block):
    match = re.search(r"^      oses:\s*'(.+)'\s*$", block, re.MULTILINE)
    assert match, '缺少 oses 输入: %s' % block[:120]
    return json.loads(match.group(1))


def test_build_gate_dependency_topology():
    blocks = _job_blocks(_read_workflow('build.yml'))
    assert _job_needs(blocks['all-lint-success']) == ['lint']
    assert _job_needs(blocks['all-test-success']) == [
        'all-test-windows-success',
        'all-test-linux-success',
        'all-test-macos-success',
        'test-summary',
    ]
    assert _job_needs(blocks['all-build-success']) == [
        'build-windows-publish',
        'build-windows',
        'build-linux-publish',
        'build-linux',
        'build-macos-publish',
        'build-macos',
    ]
    assert _job_needs(blocks['all-build-publish-success']) == [
        'build-windows-publish',
        'build-linux-publish',
        'build-macos-publish',
    ]
    assert _job_needs(blocks['all-ci-success']) == [
        'all-lint-success',
        'all-test-success',
        'all-build-success',
    ]
    assert _job_needs(blocks['release-draft']) == ['all-build-publish-success']


@pytest.mark.parametrize('job_id', sorted(PLATFORM_TEST_OSES))
def test_platform_test_jobs_run_their_runner_subset(job_id):
    blocks = _job_blocks(_read_workflow('build.yml'))
    block = blocks[job_id]
    assert _job_needs(block) == ['all-lint-success']
    assert 'uses: ./.github/workflows/test-platform.yml' in block
    assert _call_oses(block) == PLATFORM_TEST_OSES[job_id]


def test_platform_test_jobs_partition_all_runner_oses():
    blocks = _job_blocks(_read_workflow('build.yml'))
    seen = []
    for job_id in PLATFORM_TEST_OSES:
        seen.extend(_call_oses(blocks[job_id]))
    assert sorted(seen) == sorted(ALL_TEST_OSES)
    assert len(seen) == len(set(seen))


@pytest.mark.parametrize('platform_test,gate_id', sorted(PLATFORM_TEST_GATES.items()))
def test_platform_test_gates_wrap_their_platform_test(platform_test, gate_id):
    blocks = _job_blocks(_read_workflow('build.yml'))
    block = blocks[gate_id]
    assert _job_needs(block) == [platform_test]
    assert 'if: always()' in block
    assert "allow-skipped: 'false'" in block
    assert 'uses: ./.github/actions/verify-needs' in block
    assert 'detect-runner-retry' not in block


@pytest.mark.parametrize('job_id,expected_gate', [
    ('build-windows-publish', 'all-test-windows-success'),
    ('build-windows', 'all-test-windows-success'),
    ('build-linux-publish', 'all-test-linux-success'),
    ('build-linux', 'all-test-linux-success'),
    ('build-macos-publish', 'all-test-macos-success'),
    ('build-macos', 'all-test-macos-success'),
])
def test_build_jobs_wait_only_for_their_platform_test_gates(job_id, expected_gate):
    blocks = _job_blocks(_read_workflow('build.yml'))
    assert _job_needs(blocks[job_id]) == [expected_gate]


def test_test_gate_aggregates_platform_gates_and_summary():
    blocks = _job_blocks(_read_workflow('build.yml'))
    assert _job_needs(blocks['test-summary']) == ['test-windows', 'test-linux', 'test-macos']
    assert _job_needs(blocks['all-test-success']) == [
        'all-test-windows-success',
        'all-test-linux-success',
        'all-test-macos-success',
        'test-summary',
    ]
    assert 'test' not in blocks


def test_platform_test_workflow_defaults_to_all_platforms():
    text = _read_workflow('test-platform.yml')
    defaults = re.findall(r"^        default: '(\[[^\]]+\])'$", text, re.MULTILINE)
    assert defaults
    for value in defaults:
        assert json.loads(value) == ALL_TEST_OSES
    assert '${{ fromJSON(inputs.oses' in text


def test_reusable_test_workflow_runs_all_platforms_and_summary():
    text = _read_workflow('test.yml')
    assert 'uses: ./.github/workflows/test-platform.yml' in text
    assert 'name: Test and coverage summary' in text
    assert 'if: always()' in text
    assert 'run-summary' not in text


def test_ci_retry_patterns_match_platform_test_jobs():
    action_text = (ROOT / '.github' / 'actions' / 'detect-runner-retry' / 'action.yml').read_text(encoding='utf-8')
    test_pattern = re.search(r"test\) pattern='([^']+)'", action_text).group(1)
    all_pattern = re.search(r"all\) pattern='([^']+)'", action_text).group(1)
    merge_queue_text = _read_workflow('ci-retry-merge-queue.yml')
    merge_queue_pattern = re.search(r"job-include-pattern: '([^']+)'", merge_queue_text).group(1)

    for pattern in (test_pattern, all_pattern, merge_queue_pattern):
        for job_name in (
            'test-windows / Functional tests (windows-latest)',
            'test-linux / Functional tests (ubuntu-latest)',
            'test-macos / Functional tests (macos-26-intel)',
        ):
            assert re.search(pattern, job_name)
        assert not re.search(pattern, 'test / Functional tests (ubuntu-latest)')

    assert re.search(all_pattern, 'lint / run-flake8-check')
    assert re.search(all_pattern, 'build-windows-publish (OlivOS-Win64-cpy-3-11-release) / build')


def test_release_draft_marks_prerelease_tags():
    text = _read_workflow('build.yml')
    blocks = _job_blocks(text)
    release_draft = blocks['release-draft']
    assert 'uses: ncipollo/release-action@v1' in release_draft
    assert 'draft: true' in release_draft
    assert "prerelease: ${{ contains(github.ref_name, '-') }}" in release_draft


def test_build_workflow_publishes_pypi_after_publish_build_gate():
    text = _read_workflow('build.yml')
    assert "    tags:\n      - '*.*.*'\n      - '*.*.*-*.*'" in text
    blocks = _job_blocks(text)
    build_pypi = blocks['build-pypi']
    assert _job_needs(build_pypi) == ['all-build-publish-success']
    assert "if: github.ref_type == 'tag'" in build_pypi
    assert 'uses: actions/checkout@v5' in build_pypi
    assert 'uses: ./.github/actions/build-pypi-dist' in build_pypi
    assert 'target: pypi' in build_pypi
    assert 'tag: ${{ github.ref_name }}' in build_pypi
    assert 'id-token: write' not in build_pypi
    action = _read_action('build-pypi-dist')
    assert 'using: composite' in action
    assert 'actions/setup-python@v6' in action
    assert 'python tools/release/resolve_publish_version.py' in action
    assert '--target "$PUBLISH_TARGET"' in action
    assert '--tag "$PUBLISH_TAG"' in action
    assert 'python tools/build/embed_webui.py' in action
    assert action.index('python tools/build/embed_webui.py') < action.index('python -m build')
    assert 'python -m build' in action
    assert 'python -m twine check dist/*' in action
    assert 'actions/upload-artifact@v6' in action
    assert 'pypi-dist' in action
    assert 'id-token' not in action
    publish_pypi = blocks['publish-pypi']
    assert _job_needs(publish_pypi) == ['build-pypi']
    assert "if: github.ref_type == 'tag'" in publish_pypi
    assert 'environment: pypi' in publish_pypi
    assert 'id-token: write' in publish_pypi
    assert 'actions/download-artifact@v7' in publish_pypi
    assert 'uses: ' + PINNED_PYPI_PUBLISH in publish_pypi
    assert 'skip-existing: true' in publish_pypi
    assert 'repository-url' not in publish_pypi
    assert 'pypa/gh-action-pypi-publish@release/v1' not in text
    assert 'remorses/pypi' not in text
    assert 'OWNERPYPITOKEN' not in text


def test_testpypi_publish_workflow_is_manual_only():
    text = _read_workflow('testpypi-publish.yml')
    assert 'name: TestPyPI Publish' in text
    assert 'workflow_dispatch:' in text
    assert 'tags:' not in text
    assert 'branches:' not in text
    assert 'pypipublish' not in text


def test_testpypi_publish_workflow_uses_trusted_publishing():
    text = _read_workflow('testpypi-publish.yml')
    blocks = _job_blocks(text)
    assert _job_needs(blocks['tests']) == ['lint']
    assert _job_needs(blocks['build']) == ['tests']
    assert _job_needs(blocks['publish']) == ['build']
    build = blocks['build']
    assert 'uses: actions/checkout@v5' in build
    assert 'uses: ./.github/actions/build-pypi-dist' in build
    assert 'target: testpypi' in build
    assert "github.ref_type == 'tag' && github.ref_name || ''" in build
    assert 'id-token: write' not in build
    publish = blocks['publish']
    assert 'environment: pypi' in publish
    assert 'id-token: write' in publish
    assert 'actions/download-artifact@v7' in publish
    assert 'uses: ' + PINNED_PYPI_PUBLISH in publish
    assert 'repository-url: https://test.pypi.org/legacy/' in publish
    assert 'skip-existing' not in publish
    assert 'pypa/gh-action-pypi-publish@release/v1' not in text
    assert 'remorses/pypi' not in text
    assert 'OWNERPYPITOKEN' not in text
    assert 'setup_file' not in text
