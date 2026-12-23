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
RUNNER_LOST_MESSAGE = (
    'The hosted runner lost communication with the server. Anything in your workflow that terminates the runner '
    'process, starves it for CPU/Memory, or blocks its network access can cause this error.'
)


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
    def __init__(
        self,
        run=None,
        jobs=None,
        annotations=None,
        pulls=None,
        commit_pulls=None,
        refs=None,
        tags=None,
        rerun_error=None,
        merge_queue_info=None,
        enqueue_error=None,
        enqueue_result=None,
    ):
        self.run = run
        self.jobs = jobs or []
        self.annotations = annotations or {}
        self.pulls = pulls if pulls is not None else []
        self.commit_pulls = self.pulls if commit_pulls is None else commit_pulls
        self.refs = refs if refs is not None else {}
        self.tags = tags if tags is not None else {}
        self.rerun_error = rerun_error
        self.merge_queue_info = merge_queue_info
        self.enqueue_error = enqueue_error
        self.enqueue_result = enqueue_result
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
        return self.commit_pulls

    def get_pull_requests_for_head(self, repo, head_owner, head_branch):
        self.calls.append(('get_pull_requests_for_head', repo, head_owner, head_branch))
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

    def get_merge_queue_info(self, repo, pull_number):
        self.calls.append(('get_merge_queue_info', repo, pull_number))
        return self.merge_queue_info

    def enqueue_pull_request(self, pull_request_id, expected_head_oid, token):
        self.calls.append(('enqueue_pull_request', pull_request_id, expected_head_oid, token))
        if self.enqueue_error is not None:
            raise self.enqueue_error
        return self.enqueue_result or {'id': 'MQE_1', 'state': 'ENQUEUED', 'position': 1}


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


def test_hosted_runner_lost_communication_is_retryable():
    job = _job(
        158779159811,
        'test / Functional tests (macos-26-intel)',
        conclusion='failure',
        runner_id=1000032750,
        runner_name='GitHub Actions 1000032750',
        steps=[{'name': 'Set up job'}, {'name': 'Run actions/setup-python@v6'}],
    )
    annotations = [_annotation(RUNNER_LOST_MESSAGE)]
    assert runner_retry_guard.classify_failed_job(job, annotations) == 'runner_lost_communication'
    decision = runner_retry_guard.build_decision('test', [job], lambda _job: annotations)
    assert decision['retryable'] is True
    assert [entry['id'] for entry in decision['candidates']] == [158779159811]
    assert decision['blockers'] == []


def test_mixed_acquisition_and_lost_communication_are_retryable():
    cancelled = _job(158779159885, 'test / Functional tests (macos-latest)')
    failed = _job(
        158779159811,
        'test / Functional tests (macos-26-intel)',
        conclusion='failure',
        runner_id=1000032750,
        runner_name='GitHub Actions 1000032750',
        steps=[{'name': 'Set up job'}],
    )
    annotations = {158779159885: _acquisition_annotations(), 158779159811: [_annotation(RUNNER_LOST_MESSAGE)]}
    decision = runner_retry_guard.build_decision(
        'test',
        [cancelled, failed],
        lambda job: annotations[job['id']],
    )
    assert decision['retryable'] is True
    assert [entry['id'] for entry in decision['candidates']] == [158779159885, 158779159811]
    assert decision['blockers'] == []


def test_real_failure_blocks_retry_when_lost_communication_also_exists():
    lost = _job(
        158779159811,
        'test / Functional tests (macos-26-intel)',
        conclusion='failure',
        runner_id=1000032750,
        runner_name='GitHub Actions 1000032750',
        steps=[{'name': 'Set up job'}],
    )
    failed = _job(
        158779159812,
        'test / Functional tests (windows-latest)',
        conclusion='failure',
        runner_id=1000032751,
        runner_name='GitHub Actions 1000032751',
        steps=[{'name': 'Run tests'}],
    )
    annotations = {158779159811: [_annotation(RUNNER_LOST_MESSAGE)], 158779159812: [_annotation('Test failed')]}
    decision = runner_retry_guard.build_decision('test', [lost, failed], lambda job: annotations[job['id']])
    assert decision['retryable'] is False
    assert [entry['id'] for entry in decision['candidates']] == [158779159811]
    assert [entry['id'] for entry in decision['blockers']] == [158779159812]


def test_plan_retry_reruns_mixed_acquisition_and_lost_communication():
    cancelled = _job(158779159885, 'test / Functional tests (macos-latest)')
    lost = _job(
        158779159811,
        'test / Functional tests (macos-26-intel)',
        conclusion='failure',
        runner_id=1000032750,
        runner_name='GitHub Actions 1000032750',
        steps=[{'name': 'Set up job'}],
    )
    annotations = {158779159885: _acquisition_annotations(), 158779159811: [_annotation(RUNNER_LOST_MESSAGE)]}
    api = FakeAPI(
        run=_run(),
        jobs=[cancelled, lost],
        annotations=annotations,
        refs={'heads/main': {'object': {'sha': 'abc123'}}},
    )
    plan = runner_retry_guard.plan_retry(api, 'OlivOS-Team/OlivOS', 51388987220, 10)
    assert plan['should_retry'] is True
    assert plan['action'] == 'rerun'
    assert [entry['id'] for entry in plan['candidates']] == [158779159885, 158779159811]
    result = runner_retry_guard.execute_plan(api, 'OlivOS-Team/OlivOS', plan)
    assert result['performed'] is True
    assert result['method'] == 'failed_jobs'
    assert ('rerun_failed_jobs', 'OlivOS-Team/OlivOS', 51388987220) in api.calls


def test_execute_plan_single_lost_communication_uses_job_rerun():
    lost = _job(
        158779159811,
        'test / Functional tests (macos-26-intel)',
        conclusion='failure',
        runner_id=1000032750,
        runner_name='GitHub Actions 1000032750',
        steps=[{'name': 'Set up job'}],
    )
    api = FakeAPI(
        run=_run(),
        jobs=[lost],
        annotations={158779159811: [_annotation(RUNNER_LOST_MESSAGE)]},
        refs={'heads/main': {'object': {'sha': 'abc123'}}},
    )
    plan = runner_retry_guard.plan_retry(api, 'OlivOS-Team/OlivOS', 100, 10)
    result = runner_retry_guard.execute_plan(api, 'OlivOS-Team/OlivOS', plan)
    assert result['performed'] is True
    assert result['method'] == 'job'
    assert ('rerun_job', 'OlivOS-Team/OlivOS', 158779159811) in api.calls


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


MERGE_GROUP_BRANCH = 'gh-readonly-queue/main/pr-319-abcdef1234'
MERGE_GROUP_SHA = 'merge123'


def _removed_event(created_at, reason='failed_checks', before_oid=MERGE_GROUP_SHA):
    return {
        '__typename': 'RemovedFromMergeQueueEvent',
        'createdAt': created_at,
        'reason': reason,
        'beforeCommit': {'oid': before_oid},
        'actor': {'login': 'github-merge-queue'},
    }


def _added_event(created_at):
    return {
        '__typename': 'AddedToMergeQueueEvent',
        'createdAt': created_at,
        'actor': {'login': 'lunzhiPenxil'},
    }


def _merge_queue_info(
    nodes=None,
    state='OPEN',
    head_oid='prhead123',
    committed_date='2026-12-23T00:00:00Z',
    entry=None,
):
    if nodes is None:
        nodes = [_added_event('2026-12-23T01:00:00Z'), _removed_event('2026-12-23T01:15:00Z')]
    return {
        'id': 'PR_node_319',
        'number': 319,
        'state': state,
        'headRefOid': head_oid,
        'mergeQueueEntry': entry,
        'commits': {'nodes': [{'commit': {'oid': head_oid, 'committedDate': committed_date}}]},
        'timelineItems': {'nodes': nodes},
    }


def _merge_group_run(**overrides):
    data = _run(event='merge_group', head_branch=MERGE_GROUP_BRANCH, head_sha=MERGE_GROUP_SHA)
    data.update(overrides)
    return data


@pytest.mark.parametrize(
    ('head_branch', 'expected'),
    [
        (MERGE_GROUP_BRANCH, 319),
        ('gh-readonly-queue/main/pr-12-deadbeef', 12),
        ('gh-readonly-queue/release/1.0/pr-7-abcdef', 7),
        ('main', None),
        ('gh-readonly-queue/main/pr-x-abcdef', None),
        ('gh-readonly-queue/main/319-abcdef', None),
        (None, None),
    ],
)
def test_parse_merge_group_pr_number(head_branch, expected):
    assert runner_retry_guard.parse_merge_group_pr_number(head_branch) == expected


def test_plan_retry_merge_group_requeues_failed_checks_cancellation():
    job = _job(158475391042, 'test / Functional tests (macos-latest)')
    api = FakeAPI(
        run=_merge_group_run(),
        jobs=[job],
        annotations={158475391042: _acquisition_annotations()},
        merge_queue_info=_merge_queue_info(),
    )
    plan = runner_retry_guard.plan_retry(
        api,
        'OlivOS-Team/OlivOS',
        51300708016,
        max_attempts=10,
        enqueue_token='app-token',
    )
    assert plan['should_retry'] is True
    assert plan['action'] == 'enqueue_merge_queue'
    assert plan['pull_request']['number'] == 319
    assert plan['pull_request']['id'] == 'PR_node_319'
    assert plan['pull_request']['head_oid'] == 'prhead123'
    assert plan['pull_request']['failed_checks_count'] == 1
    assert [entry['id'] for entry in plan['candidates']] == [158475391042]


@pytest.mark.parametrize('reason', ['manual', 'merged', 'checks_timed_out', None, ''])
def test_plan_retry_merge_group_skips_non_failed_checks_removal(reason):
    job = _job(44, 'test / Functional tests (macos-latest)')
    api = FakeAPI(
        run=_merge_group_run(),
        jobs=[job],
        annotations={44: _acquisition_annotations()},
        merge_queue_info=_merge_queue_info(nodes=[
            _added_event('2026-12-23T01:00:00Z'),
            _removed_event('2026-12-23T01:15:00Z', reason=reason),
        ]),
    )
    plan = runner_retry_guard.plan_retry(
        api,
        'OlivOS-Team/OlivOS',
        1,
        max_attempts=10,
        enqueue_token='app-token',
    )
    assert plan['should_retry'] is False
    assert 'failed_checks' in plan['reason']
    assert not any(call[0] == 'get_jobs' for call in api.calls)


def test_plan_retry_merge_group_requires_removal_for_current_run_sha():
    job = _job(45, 'test / Functional tests (macos-latest)')
    api = FakeAPI(
        run=_merge_group_run(),
        jobs=[job],
        annotations={45: _acquisition_annotations()},
        merge_queue_info=_merge_queue_info(nodes=[
            _removed_event('2026-12-23T01:15:00Z', before_oid='othersha'),
        ]),
    )
    plan = runner_retry_guard.plan_retry(
        api,
        'OlivOS-Team/OlivOS',
        1,
        max_attempts=10,
        enqueue_token='app-token',
    )
    assert plan['should_retry'] is False
    assert '移出记录' in plan['reason']


@pytest.mark.parametrize(
    ('state', 'entry', 'expected_reason'),
    [
        ('CLOSED', None, 'OPEN'),
        ('OPEN', {'id': 'MQE_1'}, '已在合并队列中'),
    ],
)
def test_plan_retry_merge_group_skips_closed_or_already_queued(state, entry, expected_reason):
    job = _job(46, 'test / Functional tests (macos-latest)')
    api = FakeAPI(
        run=_merge_group_run(),
        jobs=[job],
        annotations={46: _acquisition_annotations()},
        merge_queue_info=_merge_queue_info(state=state, entry=entry),
    )
    plan = runner_retry_guard.plan_retry(
        api,
        'OlivOS-Team/OlivOS',
        1,
        max_attempts=10,
        enqueue_token='app-token',
    )
    assert plan['should_retry'] is False
    assert expected_reason in plan['reason']


def test_plan_retry_merge_group_skips_readded_or_head_updated():
    job = _job(47, 'test / Functional tests (macos-latest)')
    nodes = [
        _added_event('2026-12-23T01:00:00Z'),
        _removed_event('2026-12-23T01:15:00Z'),
        _added_event('2026-12-23T01:20:00Z'),
    ]
    api = FakeAPI(
        run=_merge_group_run(),
        jobs=[job],
        annotations={47: _acquisition_annotations()},
        merge_queue_info=_merge_queue_info(nodes=nodes),
    )
    plan = runner_retry_guard.plan_retry(
        api,
        'OlivOS-Team/OlivOS',
        1,
        max_attempts=10,
        enqueue_token='app-token',
    )
    assert plan['should_retry'] is False
    assert '重新加入' in plan['reason']

    api = FakeAPI(
        run=_merge_group_run(),
        jobs=[job],
        annotations={47: _acquisition_annotations()},
        merge_queue_info=_merge_queue_info(committed_date='2026-12-23T01:30:00Z'),
    )
    plan = runner_retry_guard.plan_retry(
        api,
        'OlivOS-Team/OlivOS',
        1,
        max_attempts=10,
        enqueue_token='app-token',
    )
    assert plan['should_retry'] is False
    assert 'head 在移出后已更新' in plan['reason']


def test_plan_retry_merge_group_enforces_failed_checks_attempt_limit():
    job = _job(48, 'test / Functional tests (macos-latest)')
    nodes = []
    for index in range(10):
        minute = '%02d' % (index + 1)
        reason = 'failed_checks'
        before_oid = MERGE_GROUP_SHA if index == 9 else 'othersha%s' % index
        nodes.append(_removed_event('2026-12-23T00:%s:00Z' % minute, reason=reason, before_oid=before_oid))
    api = FakeAPI(
        run=_merge_group_run(),
        jobs=[job],
        annotations={48: _acquisition_annotations()},
        merge_queue_info=_merge_queue_info(nodes=nodes),
    )
    plan = runner_retry_guard.plan_retry(
        api,
        'OlivOS-Team/OlivOS',
        1,
        max_attempts=10,
        enqueue_token='app-token',
    )
    assert plan['should_retry'] is False
    assert '上限' in plan['reason']

    api = FakeAPI(
        run=_merge_group_run(),
        jobs=[job],
        annotations={48: _acquisition_annotations()},
        merge_queue_info=_merge_queue_info(nodes=nodes[1:]),
    )
    plan = runner_retry_guard.plan_retry(
        api,
        'OlivOS-Team/OlivOS',
        1,
        max_attempts=10,
        enqueue_token='app-token',
    )
    assert plan['should_retry'] is True
    assert plan['pull_request']['failed_checks_count'] == 9


def test_plan_retry_merge_group_requires_app_token():
    job = _job(49, 'test / Functional tests (macos-latest)')
    api = FakeAPI(
        run=_merge_group_run(),
        jobs=[job],
        annotations={49: _acquisition_annotations()},
        merge_queue_info=_merge_queue_info(),
    )
    plan = runner_retry_guard.plan_retry(api, 'OlivOS-Team/OlivOS', 1, max_attempts=10)
    assert plan['should_retry'] is False
    assert 'GitHub App token' in plan['reason']


def test_plan_retry_merge_group_still_requires_acquisition_classification():
    failed = _job(52, 'test / Functional tests (macos-latest)', conclusion='failure', runner_id=123,
                  runner_name='GitHub Actions 123', steps=[{'name': 'Run tests'}])
    api = FakeAPI(
        run=_merge_group_run(),
        jobs=[failed],
        annotations={52: [_annotation('Test failed', 'failure')]},
        merge_queue_info=_merge_queue_info(),
    )
    plan = runner_retry_guard.plan_retry(
        api,
        'OlivOS-Team/OlivOS',
        1,
        max_attempts=10,
        enqueue_token='app-token',
    )
    assert plan['should_retry'] is False
    assert plan['decision']['blockers'][0]['id'] == 52


def test_execute_plan_merge_group_enqueues_pr_without_rerun():
    job = _job(53, 'test / Functional tests (macos-latest)')
    api = FakeAPI(
        run=_merge_group_run(),
        jobs=[job],
        annotations={53: _acquisition_annotations()},
        merge_queue_info=_merge_queue_info(),
    )
    plan = runner_retry_guard.plan_retry(
        api,
        'OlivOS-Team/OlivOS',
        51300708016,
        max_attempts=10,
        enqueue_token='app-token',
    )
    result = runner_retry_guard.execute_plan(api, 'OlivOS-Team/OlivOS', plan, enqueue_token='app-token')
    assert result['performed'] is True
    assert result['method'] == 'merge_queue_enqueue'
    assert ('enqueue_pull_request', 'PR_node_319', 'prhead123', 'app-token') in api.calls
    assert not any(call[0].startswith('rerun_') for call in api.calls)


def test_enqueue_pull_request_uses_graphql_mutation_and_app_token(monkeypatch):
    client = runner_retry_guard.GitHubClient('https://api.github.com', 'read-token')
    captured = {}

    def fake_graphql(query, variables=None, token=None):
        captured['query'] = query
        captured['variables'] = variables
        captured['token'] = token
        return {'enqueuePullRequest': {'mergeQueueEntry': {'id': 'MQE_1', 'state': 'ENQUEUED'}}}

    monkeypatch.setattr(client, 'graphql', fake_graphql)
    entry = client.enqueue_pull_request('PR_node_319', 'prhead123', 'app-token')
    assert entry['id'] == 'MQE_1'
    assert 'enqueuePullRequest' in captured['query']
    assert captured['variables'] == {'pullRequestId': 'PR_node_319', 'expectedHeadOid': 'prhead123'}
    assert captured['token'] == 'app-token'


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


def test_plan_retry_checks_fork_pull_request_by_head_branch():
    job = _job(42, 'test / Functional tests (macos-latest)')
    annotations = {42: _acquisition_annotations()}
    run = _run(event='pull_request', head_branch='feat/py310-315-dependency-support')
    run['head_repository'] = {
        'full_name': 'lunzhiPenxil/OlivOS',
        'owner': {'login': 'lunzhiPenxil'},
    }
    api = FakeAPI(
        run=run,
        jobs=[job],
        annotations=annotations,
        pulls=[{'number': 325, 'state': 'open', 'head': {'sha': 'abc123'}}],
        commit_pulls=[],
    )
    plan = runner_retry_guard.plan_retry(api, 'OlivOS-Team/OlivOS', 51416780591, 10)
    assert plan['should_retry'] is True
    assert (
        'get_pull_requests_for_head',
        'OlivOS-Team/OlivOS',
        'lunzhiPenxil',
        'feat/py310-315-dependency-support',
    ) in api.calls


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


def _clear_ci_env(monkeypatch):
    for name in (
        'GITHUB_REPOSITORY',
        'GITHUB_RUN_ID',
        'GITHUB_RUN_ATTEMPT',
        'GITHUB_TOKEN',
        'GITHUB_API_URL',
        'GITHUB_GRAPHQL_URL',
        'GITHUB_STEP_SUMMARY',
        'GITHUB_OUTPUT',
        'SOURCE_RUN_ID',
        'CI_RETRY_MAX_ATTEMPTS',
        'CI_RETRY_ENQUEUE_TOKEN',
    ):
        monkeypatch.delenv(name, raising=False)


def test_cli_observe_without_context_is_nonfatal(monkeypatch, capsys):
    _clear_ci_env(monkeypatch)
    assert runner_retry_guard.main(['observe', '--stage', 'lint', '--repo', '', '--run-id', '']) == 0
    assert 'Runner 重试判断失败' in capsys.readouterr().out


def test_cli_execute_without_context_returns_failure(monkeypatch, capsys):
    _clear_ci_env(monkeypatch)
    assert runner_retry_guard.main(['execute', '--repo', '', '--run-id', '']) == 1
    assert 'Runner 未分配取消自动重试失败' in capsys.readouterr().err
