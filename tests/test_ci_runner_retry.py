import importlib.util
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'tools' / 'ci' / 'runner_retry_guard.py'
SPEC = importlib.util.spec_from_file_location('runner_retry_guard', SCRIPT)
runner_retry_guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner_retry_guard)


ACQUISITION_MESSAGE = 'The job was not acquired by Runner of type hosted even after multiple attempts'
CAPACITY_NOTICE = 'Due to capacity constraints, jobs targeting macOS arm64 runners may experience longer queue times.'


def _job(job_id, name, status='completed', conclusion='cancelled', runner_id=0, runner_name='', steps=None):
    return {
        'id': job_id,
        'name': name,
        'status': status,
        'conclusion': conclusion,
        'runner_id': runner_id,
        'runner_name': runner_name,
        'steps': [] if steps is None else steps,
        'check_run_url': 'https://api.github.com/repos/OlivOS-Team/OlivOS/check-runs/%s' % job_id,
    }


def _annotation(message, level='failure'):
    return {'annotation_level': level, 'message': message}


def _acquisition_annotations():
    return [_annotation(ACQUISITION_MESSAGE), _annotation(CAPACITY_NOTICE, 'notice')]


class FakeAPI:
    def __init__(self, run=None, jobs=None, annotations=None, pulls=None, refs=None, tags=None, rerun_error=None):
        self.run = run
        self.jobs = jobs or []
        self.annotations = annotations or {}
        self.pulls = pulls if pulls is not None else []
        self.refs = refs if refs is not None else {}
        self.tags = tags if tags is not None else {}
        self.rerun_error = rerun_error
        self.calls = []

    def get_run(self, repo, run_id):
        self.calls.append(('get_run', repo, run_id))
        return self.run

    def get_jobs(self, repo, run_id, attempt):
        self.calls.append(('get_jobs', repo, run_id, attempt))
        return self.jobs

    def get_annotations(self, job):
        self.calls.append(('get_annotations', job.get('id')))
        return self.annotations.get(job.get('id'), [])

    def get_commit_pulls(self, repo, sha):
        self.calls.append(('get_commit_pulls', repo, sha))
        return self.pulls

    def get_ref(self, repo, ref):
        self.calls.append(('get_ref', repo, ref))
        return self.refs.get(ref)

    def get_tag(self, repo, sha):
        self.calls.append(('get_tag', repo, sha))
        return self.tags.get(sha)

    def rerun_job(self, repo, job_id):
        self.calls.append(('rerun_job', repo, job_id))
        if self.rerun_error is not None:
            raise self.rerun_error

    def rerun_failed_jobs(self, repo, run_id):
        self.calls.append(('rerun_failed_jobs', repo, run_id))
        if self.rerun_error is not None:
            raise self.rerun_error


def _run(**overrides):
    data = {
        'name': 'Build',
        'path': '.github/workflows/build.yml',
        'conclusion': 'failure',
        'event': 'push',
        'head_branch': 'main',
        'head_sha': 'abc123',
        'run_attempt': 1,
    }
    data.update(overrides)
    return data


@pytest.mark.parametrize(
    ('stage', 'name', 'expected'),
    [
        ('lint', 'lint / run-flake8-check', True),
        ('lint', 'all-lint-success', False),
        ('test', 'test / Functional tests (macos-latest)', True),
        ('test', 'test / Test and coverage summary', False),
        ('test', 'all-test-success', False),
        ('build', 'build-macos-publish (OlivOS-MacOS-arm64-cpy-3-11-release, true, macos-latest... / build', True),
        ('build', 'build-windows (OlivOS-Win64-cpy-3-11-release, true, windows-latest... / build', True),
        ('build', 'build-windows-publish', False),
        ('build', 'all-build-success', False),
        ('all', 'lint / run-flake8-check', True),
        ('all', 'test / Functional tests (ubuntu-latest)', True),
        ('all', 'build-linux (OlivOS-Linux64-cpy-3-11-pack, true... / build', True),
        ('all', 'all-ci-success', False),
    ],
)
def test_leaf_job_matching_by_stage(stage, name, expected):
    assert runner_retry_guard.is_leaf_job(stage, name) is expected


def test_acquisition_cancel_is_retryable():
    job = _job(158475391042, 'test / Functional tests (macos-latest)')
    decision = runner_retry_guard.build_decision(
        'test',
        [job],
        lambda _job: _acquisition_annotations(),
    )
    assert decision['retryable'] is True
    assert [entry['id'] for entry in decision['candidates']] == [158475391042]
    assert decision['blockers'] == []


def test_queue_concurrency_cancel_is_not_retryable():
    job = _job(156897641778, 'test / Functional tests (macos-latest)')
    annotations = [
        _annotation('Canceling since a higher priority waiting request for Build-refs/pull/315/merge exists'),
        _annotation(CAPACITY_NOTICE, 'notice'),
    ]
    decision = runner_retry_guard.build_decision('test', [job], lambda _job: annotations)
    assert decision['retryable'] is False
    assert decision['candidates'] == []
    assert decision['blockers'][0]['kind'] == 'concurrency_cancel'


@pytest.mark.parametrize(
    ('job', 'annotations', 'kind'),
    [
        (
            _job(1, 'test / Functional tests (windows-latest)', runner_id=1000032062,
                 runner_name='GitHub Actions 1000032062', steps=[{'name': 'Run tests'}]),
            [_annotation('The run was canceled by @lunzhiPenxil.'), _annotation('The operation was canceled.')],
            'manual_cancel',
        ),
        (
            _job(2, 'test / Functional tests (windows-latest)', runner_id=1000031101,
                 runner_name='GitHub Actions 1000031101', steps=[{'name': 'Run tests'}]),
            [_annotation('The job has exceeded the maximum execution time of 1h0m0s'),
             _annotation('The operation was canceled.')],
            'timeout',
        ),
        (
            _job(3, 'test / Functional tests (windows-latest)', conclusion='failure', runner_id=1000031101,
                 runner_name='GitHub Actions 1000031101', steps=[{'name': 'Run tests'}]),
            [],
            'failure',
        ),
        (
            _job(4, 'test / Functional tests (macos-latest)'),
            [],
            'cancelled_other',
        ),
    ],
)
def test_other_failed_jobs_are_not_classified_as_acquisition_cancel(job, annotations, kind):
    assert runner_retry_guard.classify_failed_job(job, annotations) == kind


def test_acquisition_annotation_requires_zero_runner_and_empty_steps():
    job = _job(5, 'test / Functional tests (macos-latest)', runner_id=123,
               runner_name='GitHub Actions 123', steps=[{'name': 'Run tests'}])
    assert runner_retry_guard.classify_failed_job(job, _acquisition_annotations()) == 'cancelled_other'


def test_genuine_failure_blocks_retry_when_acquisition_cancel_also_exists():
    cancelled = _job(10, 'test / Functional tests (macos-latest)')
    failed = _job(11, 'test / Functional tests (windows-latest)', conclusion='failure', runner_id=456,
                  runner_name='GitHub Actions 456', steps=[{'name': 'Run tests'}])
    annotations = {10: _acquisition_annotations(), 11: [_annotation('Test failed', 'failure')]}
    decision = runner_retry_guard.build_decision(
        'test',
        [cancelled, failed],
        lambda job: annotations[job['id']],
    )
    assert decision['retryable'] is False
    assert [entry['id'] for entry in decision['candidates']] == [10]
    assert [entry['id'] for entry in decision['blockers']] == [11]


def test_pending_leaf_job_prevents_retry():
    job = _job(20, 'test / Functional tests (macos-latest)', status='in_progress', conclusion=None)
    decision = runner_retry_guard.build_decision('test', [job], lambda _job: [])
    assert decision['retryable'] is False
    assert decision['pending'][0]['kind'] == 'pending'


def test_success_skipped_and_gate_jobs_are_ignored():
    jobs = [
        _job(30, 'test / Functional tests (ubuntu-latest)', conclusion='success', runner_id=1, steps=[{'name': 'x'}]),
        _job(31, 'test / Functional tests (windows-latest)', conclusion='skipped', runner_id=None, steps=[]),
        _job(32, 'all-test-success', conclusion='failure', runner_id=2, steps=[{'name': 'x'}]),
    ]
    decision = runner_retry_guard.build_decision('test', jobs, lambda _job: [])
    assert decision['retryable'] is False
    assert decision['entries'] == []
    assert decision['ok_count'] == 2


def test_multiple_acquisition_cancels_are_all_candidates():
    jobs = [
        _job(40, 'test / Functional tests (macos-latest)'),
        _job(41, 'test / Functional tests (macos-26-intel)'),
    ]
    decision = runner_retry_guard.build_decision('test', jobs, lambda _job: _acquisition_annotations())
    assert decision['retryable'] is True
    assert [entry['id'] for entry in decision['candidates']] == [40, 41]


def test_github_client_get_jobs_paginates_attempt_jobs(monkeypatch):
    client = runner_retry_guard.GitHubClient('https://api.github.com', '')
    calls = []

    def fake_request(method, path, payload=None, allow_not_found=False):
        calls.append((method, path))
        if path.endswith('&page=1'):
            return 200, {'jobs': [{'id': index} for index in range(100)]}
        return 200, {'jobs': [{'id': 100}]}

    monkeypatch.setattr(client, '_request', fake_request)
    jobs = client.get_jobs('OlivOS-Team/OlivOS', 51300708016, 2)
    assert len(jobs) == 101
    assert '/attempts/2/jobs' in calls[0][1]
    assert 'page=2' in calls[1][1]


def test_render_decision_summary_contains_verdict_and_job():
    decision = runner_retry_guard.build_decision(
        'test',
        [_job(158475391042, 'test / Functional tests (macos-latest)')],
        lambda _job: _acquisition_annotations(),
    )
    summary = runner_retry_guard.render_decision_summary(decision, '判断')
    assert '可自动重试' in summary
    assert 'test / Functional tests (macos-latest)' in summary
    assert 'runner 未分配取消' in summary


def test_plan_retry_skips_merge_group_without_querying_jobs():
    api = FakeAPI(run=_run(event='merge_group'))
    plan = runner_retry_guard.plan_retry(api, 'OlivOS-Team/OlivOS', 1, 2)
    assert plan['should_retry'] is False
    assert 'merge_group' in plan['reason']
    assert [call[0] for call in api.calls] == ['get_run']


def test_plan_retry_skips_non_failure_run():
    api = FakeAPI(run=_run(conclusion='success'))
    plan = runner_retry_guard.plan_retry(api, 'OlivOS-Team/OlivOS', 1, 2)
    assert plan['should_retry'] is False
    assert 'failure' in plan['reason']


def test_plan_retry_enforces_attempt_limit():
    api = FakeAPI(run=_run(run_attempt=2))
    plan = runner_retry_guard.plan_retry(api, 'OlivOS-Team/OlivOS', 1, 2)
    assert plan['should_retry'] is False
    assert '最大自动重试次数' in plan['reason']
    assert [call[0] for call in api.calls] == ['get_run']


def test_plan_retry_checks_pull_request_head():
    job = _job(42, 'test / Functional tests (macos-latest)')
    annotations = {42: _acquisition_annotations()}
    matching = FakeAPI(
        run=_run(event='pull_request', head_branch='feat/x'),
        jobs=[job],
        annotations=annotations,
        pulls=[{'number': 1, 'state': 'open', 'head': {'sha': 'abc123'}}],
        refs={'heads/main': {'object': {'sha': 'abc123'}}},
    )
    plan = runner_retry_guard.plan_retry(matching, 'OlivOS-Team/OlivOS', 1, 2)
    assert plan['should_retry'] is True

    superseded = FakeAPI(
        run=_run(event='pull_request', head_branch='feat/x'),
        jobs=[job],
        annotations=annotations,
        pulls=[{'number': 1, 'state': 'open', 'head': {'sha': 'newsha'}}],
    )
    plan = runner_retry_guard.plan_retry(superseded, 'OlivOS-Team/OlivOS', 1, 2)
    assert plan['should_retry'] is False
    assert 'PR' in plan['reason']


@pytest.mark.parametrize(
    ('refs', 'tags', 'expected'),
    [
        ({'heads/main': {'object': {'sha': 'abc123'}}}, {}, True),
        ({'heads/main': {'object': {'sha': 'newsha'}}}, {}, False),
        (
            {'tags/main': {'object': {'type': 'commit', 'sha': 'abc123'}}},
            {},
            True,
        ),
        (
            {'tags/main': {'object': {'type': 'tag', 'sha': 'tagobj'}}},
            {'tagobj': {'object': {'sha': 'abc123'}}},
            True,
        ),
        (
            {'tags/main': {'object': {'type': 'tag', 'sha': 'tagobj'}}},
            {'tagobj': {'object': {'sha': 'newsha'}}},
            False,
        ),
        ({}, {}, False),
    ],
)
def test_plan_retry_checks_push_ref_freshness(refs, tags, expected):
    job = _job(43, 'test / Functional tests (macos-latest)')
    annotations = {43: _acquisition_annotations()}
    api = FakeAPI(
        run=_run(),
        jobs=[job],
        annotations=annotations,
        refs=refs,
        tags=tags,
    )
    plan = runner_retry_guard.plan_retry(api, 'OlivOS-Team/OlivOS', 1, 2)
    assert plan['should_retry'] is expected


def test_execute_plan_single_candidate_uses_job_rerun():
    job = _job(158475391042, 'test / Functional tests (macos-latest)')
    api = FakeAPI(
        run=_run(),
        jobs=[job],
        annotations={158475391042: _acquisition_annotations()},
        refs={'heads/main': {'object': {'sha': 'abc123'}}},
    )
    plan = runner_retry_guard.plan_retry(api, 'OlivOS-Team/OlivOS', 51300708016, 2)
    result = runner_retry_guard.execute_plan(api, 'OlivOS-Team/OlivOS', plan)
    assert result['performed'] is True
    assert result['method'] == 'job'
    assert ('rerun_job', 'OlivOS-Team/OlivOS', 158475391042) in api.calls


def test_execute_plan_multiple_candidates_uses_rerun_failed_jobs():
    jobs = [
        _job(50, 'test / Functional tests (macos-latest)'),
        _job(51, 'test / Functional tests (macos-26-intel)'),
    ]
    api = FakeAPI(
        run=_run(),
        jobs=jobs,
        annotations={50: _acquisition_annotations(), 51: _acquisition_annotations()},
        refs={'heads/main': {'object': {'sha': 'abc123'}}},
    )
    plan = runner_retry_guard.plan_retry(api, 'OlivOS-Team/OlivOS', 100, 2)
    result = runner_retry_guard.execute_plan(api, 'OlivOS-Team/OlivOS', plan)
    assert result['performed'] is True
    assert result['method'] == 'failed_jobs'
    assert ('rerun_failed_jobs', 'OlivOS-Team/OlivOS', 100) in api.calls


def test_execute_plan_skips_when_not_retryable():
    api = FakeAPI(run=_run(conclusion='success'))
    plan = runner_retry_guard.plan_retry(api, 'OlivOS-Team/OlivOS', 100, 2)
    result = runner_retry_guard.execute_plan(api, 'OlivOS-Team/OlivOS', plan)
    assert result['performed'] is False
    assert not any(call[0].startswith('rerun_') for call in api.calls)


def test_execute_plan_treats_already_running_as_benign_skip():
    job = _job(60, 'test / Functional tests (macos-latest)')
    api = FakeAPI(
        run=_run(),
        jobs=[job],
        annotations={60: _acquisition_annotations()},
        refs={'heads/main': {'object': {'sha': 'abc123'}}},
        rerun_error=runner_retry_guard.GitHubApiError(403, 'This workflow is already running'),
    )
    plan = runner_retry_guard.plan_retry(api, 'OlivOS-Team/OlivOS', 100, 2)
    result = runner_retry_guard.execute_plan(api, 'OlivOS-Team/OlivOS', plan)
    assert result['performed'] is False
    assert 'already running' in result['reason'] or '已在运行' in result['reason']


def test_cli_observe_without_context_is_nonfatal(capsys):
    assert runner_retry_guard.main(['observe', '--stage', 'lint', '--repo', '', '--run-id', '']) == 0
    assert 'Runner 重试判断失败' in capsys.readouterr().out


def test_cli_execute_without_context_returns_failure(capsys):
    assert runner_retry_guard.main(['execute', '--repo', '', '--run-id', '']) == 1
    assert 'Runner 未分配取消自动重试失败' in capsys.readouterr().err
