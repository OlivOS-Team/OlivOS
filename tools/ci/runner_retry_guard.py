'''识别因托管 runner 未分配而取消的 CI job，并在独立 guardian 中触发重试。'''

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


ACQUISITION_MARKER = 'not acquired by runner of type hosted'
ACQUISITION_ATTEMPTS_MARKER = 'after multiple attempts'
CONCURRENCY_CANCEL_MARKER = 'canceling since a higher priority waiting request'
MANUAL_CANCEL_MARKER = 'the run was canceled by'
TIMEOUT_CANCEL_MARKER = 'has exceeded the maximum execution time'
RETRYABLE_EVENTS = ('push', 'pull_request')
DEFAULT_MAX_ATTEMPTS = 10
JOB_PAGE_SIZE = 100

KIND_LABELS = {
    'acquisition_cancel': 'runner 未分配取消',
    'concurrency_cancel': '并发取消',
    'manual_cancel': '手动取消',
    'timeout': '执行超时',
    'failure': '真实失败',
    'cancelled_other': '其他取消',
    'pending': '尚未完成',
}


class GitHubApiError(Exception):
    def __init__(self, status, message, url=''):
        super().__init__(message)
        self.status = status
        self.message = message
        self.url = url

    def __str__(self):
        return 'GitHub API %s: %s' % (self.status, self.message)


class GitHubClient:
    '''最小 REST 客户端；所有请求都限定在 Actions/Checks/Contents 只读范围。'''

    def __init__(self, api_url, token):
        self.api_url = (api_url or 'https://api.github.com').rstrip('/')
        self.token = token or ''

    def _request(self, method, path, payload=None, allow_not_found=False):
        url = path if path.startswith(('http://', 'https://')) else self.api_url + path
        headers = {
            'Accept': 'application/vnd.github+json',
            'User-Agent': 'OlivOS-CI-Runner-Retry',
            'X-GitHub-Api-Version': '2022-11-28',
        }
        if self.token:
            headers['Authorization'] = 'Bearer ' + self.token
        data = None
        if payload is not None:
            data = json.dumps(payload).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = response.read().decode('utf-8')
                return response.status, json.loads(body) if body.strip() else None
        except urllib.error.HTTPError as exc:
            body = exc.read().decode('utf-8', errors='replace')
            message = body
            try:
                parsed = json.loads(body)
                if isinstance(parsed, dict):
                    message = parsed.get('message') or body
            except ValueError:
                pass
            if allow_not_found and exc.code == 404:
                return exc.code, None
            raise GitHubApiError(exc.code, str(message), url)

    def get_run(self, repo, run_id):
        _, data = self._request('GET', '/repos/%s/actions/runs/%s' % (repo, run_id))
        return data

    def get_jobs(self, repo, run_id, attempt):
        jobs = []
        page = 1
        while True:
            path = '/repos/%s/actions/runs/%s/attempts/%s/jobs?per_page=%d&page=%d' % (
                repo,
                run_id,
                attempt,
                JOB_PAGE_SIZE,
                page,
            )
            _, data = self._request('GET', path)
            batch = (data or {}).get('jobs') or []
            jobs.extend(batch)
            if len(batch) < JOB_PAGE_SIZE:
                break
            page += 1
        return jobs

    def get_annotations(self, job):
        url = job.get('check_run_url')
        if not url:
            return []
        _, data = self._request('GET', str(url).rstrip('/') + '/annotations')
        return data or []

    def get_commit_pulls(self, repo, sha):
        _, data = self._request('GET', '/repos/%s/commits/%s/pulls?per_page=100' % (repo, sha))
        return data or []

    def get_ref(self, repo, ref):
        encoded = urllib.parse.quote(ref, safe='/')
        status, data = self._request('GET', '/repos/%s/git/ref/%s' % (repo, encoded), allow_not_found=True)
        return data if status != 404 else None

    def get_tag(self, repo, sha):
        status, data = self._request('GET', '/repos/%s/git/tags/%s' % (repo, sha), allow_not_found=True)
        return data if status != 404 else None

    def rerun_job(self, repo, job_id):
        self._request('POST', '/repos/%s/actions/jobs/%s/rerun' % (repo, job_id), payload={})

    def rerun_failed_jobs(self, repo, run_id):
        self._request('POST', '/repos/%s/actions/runs/%s/rerun-failed-jobs' % (repo, run_id), payload={})


def _is_build_leaf(name):
    return name.startswith(('build-windows', 'build-linux', 'build-macos')) and name.endswith(' / build')


def is_leaf_job(stage, name):
    if not isinstance(name, str):
        return False
    if stage == 'lint':
        return name.startswith('lint / ')
    if stage == 'test':
        return name.startswith('test / Functional tests (')
    if stage == 'build':
        return _is_build_leaf(name)
    if stage == 'all':
        return (
            name.startswith('lint / ')
            or name.startswith('test / Functional tests (')
            or _is_build_leaf(name)
        )
    raise ValueError('unknown stage: %s' % stage)


def _annotation_messages(annotations):
    messages = []
    for annotation in annotations or []:
        if not isinstance(annotation, dict):
            continue
        message = annotation.get('message')
        if message:
            messages.append(str(message).lower())
    return messages


def matches_acquisition_failure(job, normalized_messages):
    if job.get('runner_id') != 0:
        return False
    if job.get('runner_name'):
        return False
    if job.get('steps'):
        return False
    return any(
        ACQUISITION_MARKER in message and ACQUISITION_ATTEMPTS_MARKER in message
        for message in normalized_messages
    )


def classify_failed_job(job, annotations):
    messages = _annotation_messages(annotations)
    if matches_acquisition_failure(job, messages):
        return 'acquisition_cancel'
    if any(CONCURRENCY_CANCEL_MARKER in message for message in messages):
        return 'concurrency_cancel'
    if any(MANUAL_CANCEL_MARKER in message for message in messages):
        return 'manual_cancel'
    if any(TIMEOUT_CANCEL_MARKER in message for message in messages):
        return 'timeout'
    if job.get('conclusion') == 'failure':
        return 'failure'
    if job.get('conclusion') == 'cancelled':
        return 'cancelled_other'
    return str(job.get('conclusion') or 'other')


def build_decision(stage, jobs, annotations_provider):
    entries = []
    candidates = []
    blockers = []
    pending = []
    ok_count = 0
    for job in jobs or []:
        name = job.get('name') or ''
        if not is_leaf_job(stage, name):
            continue
        status = job.get('status')
        conclusion = job.get('conclusion') or ''
        if status != 'completed':
            kind = 'pending'
        elif conclusion in ('success', 'skipped', 'neutral'):
            ok_count += 1
            continue
        else:
            annotations = annotations_provider(job)
            kind = classify_failed_job(job, annotations)
        entry = {
            'id': job.get('id'),
            'name': name,
            'conclusion': conclusion,
            'kind': kind,
        }
        entries.append(entry)
        if kind == 'pending':
            pending.append(entry)
        elif kind == 'acquisition_cancel':
            candidates.append(entry)
        else:
            blockers.append(entry)

    if pending:
        retryable = False
        reason = '存在尚未完成的叶子 job，暂不能判断'
    elif blockers:
        retryable = False
        reason = '存在非 runner 未分配取消的失败或取消 job'
    elif candidates:
        retryable = True
        reason = '该阶段所有失败/取消的叶子 job 均为 runner 未分配取消'
    else:
        retryable = False
        reason = '该阶段没有失败或取消的叶子 job'
    return {
        'stage': stage,
        'retryable': retryable,
        'reason': reason,
        'entries': entries,
        'candidates': candidates,
        'blockers': blockers,
        'pending': pending,
        'ok_count': ok_count,
    }


def _table_cell(value):
    text = ' '.join(str(value or '').split()).replace('|', '\\|')
    if len(text) > 160:
        text = text[:159] + '…'
    return text or '-'


def render_decision_summary(decision, heading):
    lines = [
        '### ' + heading,
        '',
        '- 阶段：`%s`' % decision.get('stage'),
        '- 判定：%s' % ('**可自动重试**' if decision.get('retryable') else '不自动重试'),
        '- 原因：%s' % decision.get('reason'),
    ]
    entries = decision.get('entries') or []
    if entries:
        lines.extend([
            '',
            '| Job | 结论 | 分类 |',
            '| --- | --- | --- |',
        ])
        for entry in entries:
            label = KIND_LABELS.get(entry.get('kind'), entry.get('kind'))
            lines.append(
                '| `%s` | %s | %s |' % (
                    _table_cell(entry.get('name')),
                    _table_cell(entry.get('conclusion')),
                    _table_cell(label),
                )
            )
    return '\n'.join(lines) + '\n'


def append_step_summary(text):
    path = os.environ.get('GITHUB_STEP_SUMMARY')
    if not path:
        return
    try:
        with open(path, 'a', encoding='utf-8') as summary_file:
            summary_file.write(text)
    except OSError:
        pass


def _write_outputs(decision):
    path = os.environ.get('GITHUB_OUTPUT')
    if not path:
        return
    try:
        with open(path, 'a', encoding='utf-8') as output_file:
            output_file.write('retryable=%s\n' % ('true' if decision.get('retryable') else 'false'))
            output_file.write('reason=%s\n' % str(decision.get('reason') or '').replace('\n', ' '))
    except OSError:
        pass


def observe_stage(api, repo, run_id, run_attempt, stage):
    jobs = api.get_jobs(repo, run_id, run_attempt)
    decision = build_decision(stage, jobs, api.get_annotations)
    summary = render_decision_summary(decision, 'Runner 未分配取消判断（%s）' % stage)
    print(summary)
    append_step_summary('\n' + summary)
    _write_outputs(decision)
    return decision


def check_run_freshness(api, repo, run):
    event = run.get('event')
    head_sha = run.get('head_sha') or ''
    if event == 'pull_request':
        pulls = api.get_commit_pulls(repo, head_sha)
        if not any(
            pr.get('state') == 'open' and ((pr.get('head') or {}).get('sha') == head_sha)
            for pr in pulls or []
        ):
            return False, 'PR 已关闭或 head 已更新'
        return True, ''
    if event == 'push':
        branch = run.get('head_branch') or ''
        if not branch:
            return False, 'push run 缺少 head_branch'
        ref = api.get_ref(repo, 'heads/' + branch)
        if ref is not None:
            ref_sha = (ref.get('object') or {}).get('sha')
            if ref_sha != head_sha:
                return False, '分支已前进到其他提交'
            return True, ''
        ref = api.get_ref(repo, 'tags/' + branch)
        if ref is None:
            return False, '分支或标签引用已不存在'
        target = ref.get('object') or {}
        ref_sha = target.get('sha')
        if target.get('type') == 'tag':
            tag = api.get_tag(repo, ref_sha) or {}
            ref_sha = (tag.get('object') or {}).get('sha')
        elif target.get('type') != 'commit':
            return False, '无法解析标签引用的提交'
        if ref_sha != head_sha:
            return False, '标签已指向其他提交'
        return True, ''
    return False, '事件 %s 不在自动重试范围内' % event


def plan_retry(api, repo, run_id, max_attempts=DEFAULT_MAX_ATTEMPTS):
    run = api.get_run(repo, run_id)
    attempt = int(run.get('run_attempt') or 1)
    planned = {
        'should_retry': False,
        'reason': '',
        'run_id': run_id,
        'run_attempt': attempt,
        'decision': None,
        'candidates': [],
    }
    if run.get('name') != 'Build' or run.get('path') != '.github/workflows/build.yml':
        planned['reason'] = '触发 workflow 不是 Build'
        return planned
    if run.get('conclusion') != 'failure':
        planned['reason'] = '源 run 结论不是 failure'
        return planned
    event = run.get('event')
    if event not in RETRYABLE_EVENTS:
        planned['reason'] = '事件 %s 不在自动重试范围内' % event
        return planned
    if attempt >= max(1, int(max_attempts)):
        planned['reason'] = '已达到最大自动重试次数（run_attempt=%s）' % attempt
        return planned
    fresh, fresh_reason = check_run_freshness(api, repo, run)
    if not fresh:
        planned['reason'] = fresh_reason
        return planned
    jobs = api.get_jobs(repo, run_id, attempt)
    decision = build_decision('all', jobs, api.get_annotations)
    planned['decision'] = decision
    planned['candidates'] = decision.get('candidates') or []
    if not decision.get('retryable'):
        planned['reason'] = decision.get('reason') or '不满足自动重试条件'
        return planned
    planned['should_retry'] = True
    planned['reason'] = decision.get('reason') or ''
    return planned


def execute_plan(api, repo, plan):
    if not plan.get('should_retry'):
        return {
            'performed': False,
            'reason': plan.get('reason') or '不满足自动重试条件',
            'candidates': [],
        }
    candidates = plan.get('candidates') or []
    if not candidates:
        return {'performed': False, 'reason': '没有可重试的候选 job', 'candidates': []}
    try:
        if len(candidates) == 1:
            job_id = candidates[0].get('id')
            api.rerun_job(repo, job_id)
            return {
                'performed': True,
                'method': 'job',
                'job_id': job_id,
                'reason': '通过 job rerun 重试未分配取消的 job 及其依赖',
                'candidates': candidates,
            }
        api.rerun_failed_jobs(repo, plan['run_id'])
        return {
            'performed': True,
            'method': 'failed_jobs',
            'reason': '通过 rerun-failed-jobs 重试全部失败/取消 job 及其依赖',
            'candidates': candidates,
        }
    except GitHubApiError as exc:
        if exc.status == 403 and 'already running' in str(exc).lower():
            return {
                'performed': False,
                'reason': 'workflow 已在运行，跳过并发重试：%s' % exc.message,
                'candidates': candidates,
            }
        raise


def execute_guardian(api, repo, run_id, max_attempts):
    plan = plan_retry(api, repo, run_id, max_attempts)
    result = execute_plan(api, repo, plan)
    lines = [
        '### Runner 未分配取消自动重试',
        '',
        '- 源 run：`%s`（attempt %s）' % (run_id, plan.get('run_attempt')),
    ]
    if result.get('performed'):
        lines.append('- 动作：已触发重试（%s）' % result.get('method'))
        lines.append('- 原因：%s' % result.get('reason'))
        for entry in result.get('candidates') or []:
            lines.append('- 目标 job：`%s`（%s）' % (entry.get('name'), entry.get('id')))
    else:
        lines.append('- 动作：未执行重试')
        lines.append('- 原因：%s' % result.get('reason'))
    summary = '\n'.join(lines) + '\n'
    print(summary)
    append_step_summary('\n' + summary)
    return plan, result


def _add_common_arguments(parser):
    parser.add_argument('--repo', default=None)
    parser.add_argument('--token', default=None)
    parser.add_argument('--api-url', default=None)


def main(argv=None):
    parser = argparse.ArgumentParser(description='OlivOS CI runner 未分配取消判断与自动重试')
    subparsers = parser.add_subparsers(dest='mode')
    observe = subparsers.add_parser('observe', help='只输出判断结果，不触发重试')
    _add_common_arguments(observe)
    observe.add_argument('--stage', choices=('lint', 'test', 'build', 'all'), required=True)
    observe.add_argument('--run-id', default=None)
    observe.add_argument('--run-attempt', default=None)
    execute = subparsers.add_parser('execute', help='在源 run 完成后判断并触发重试')
    _add_common_arguments(execute)
    execute.add_argument('--run-id', default=None)
    execute.add_argument('--max-attempts', type=int, default=None)
    args = parser.parse_args(argv)
    if not args.mode:
        parser.print_help()
        return 2

    repo = args.repo or os.environ.get('GITHUB_REPOSITORY') or ''
    token = args.token or os.environ.get('GITHUB_TOKEN') or ''
    api_url = args.api_url or os.environ.get('GITHUB_API_URL') or 'https://api.github.com'
    api = GitHubClient(api_url, token)

    if args.mode == 'observe':
        try:
            run_id = args.run_id or os.environ.get('GITHUB_RUN_ID')
            run_attempt = int(args.run_attempt or os.environ.get('GITHUB_RUN_ATTEMPT') or '1')
            if not repo or not run_id:
                raise RuntimeError('缺少 GITHUB_REPOSITORY 或 GITHUB_RUN_ID')
            observe_stage(api, repo, run_id, run_attempt, args.stage)
        except Exception as exc:
            message = 'Runner 重试判断失败：%s' % exc
            print('::warning::' + message)
            append_step_summary('\n### Runner 未分配取消判断\n\n- 判定：跳过（%s）\n' % message)
        return 0

    try:
        run_id = args.run_id or os.environ.get('SOURCE_RUN_ID')
        max_attempts = args.max_attempts or int(os.environ.get('CI_RETRY_MAX_ATTEMPTS') or DEFAULT_MAX_ATTEMPTS)
        if not repo or not run_id:
            raise RuntimeError('缺少 GITHUB_REPOSITORY 或源 run id')
        execute_guardian(api, repo, run_id, max_attempts)
        return 0
    except Exception as exc:
        message = 'Runner 未分配取消自动重试失败：%s' % exc
        print(message, file=sys.stderr)
        append_step_summary('\n### Runner 未分配取消自动重试\n\n- 动作：执行失败（%s）\n' % message)
        return 1


if __name__ == '__main__':
    sys.exit(main())
