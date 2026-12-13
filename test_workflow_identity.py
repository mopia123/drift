import base64
import io
import json
import unittest
from unittest.mock import Mock, call

import github_drift as d
from test_github_drift import BASE, JOB, NOW, OLD, REPO

FULL = b"""
on: [push]
jobs:
  test:
    name: test (${{ matrix.os }}, py${{ matrix.python }})
    strategy:
      matrix:
        os: [linux, macos]
        python: ['3.12', '3.13']
    runs-on: ubuntu-latest
    steps:
      - run: echo ok
"""
OMITTED = FULL.replace(b", py${{ matrix.python }}", b"").replace(b"'3.12', ", b"")
PLAIN = b"jobs: {test: {name: 'test (linux)'}}"


class StaticNames(unittest.TestCase):
    def test_select_one_cartesian_combination(self):
        self.assertEqual(d.identity(FULL, "test (linux, py3.13)"),
                         ("test", (("os", "linux"), ("python", "3.13"))))

    def test_default_and_explicit_names(self):
        default = b"jobs: {test: {strategy: {matrix: {os: [linux]}}}}"
        self.assertEqual(d.identity(default, JOB["name"]), ("test", (("os", "linux"),)))
        self.assertEqual(d.identity(PLAIN, JOB["name"]), ("test", ()))
        self.assertEqual(d.identity(b"jobs: {test: {runs-on: linux}}", "test"), ("test", ()))

    def test_missing_axis_even_with_one_version(self):
        with self.assertRaisesRegex(d.Unavailable, "omits a matrix axis"):
            d.identity(OMITTED, JOB["name"])

    def test_dynamic_matrices_and_reusable_jobs(self):
        for matrix in ["${{ fromJSON(needs.setup.outputs.matrix) }}", "{include: [{os: linux}]}",
                       "{os: [linux], exclude: [{os: macos}]}", "{os: [foo, '${{ inputs.os }}']}",
                       "{os: [{name: linux}]}", "{os: []}"]:
            with self.subTest(matrix=matrix), self.assertRaises(d.Unavailable):
                d.identity(("jobs:\n  test:\n    strategy:\n      matrix: " + matrix).encode(), JOB["name"])
        with self.assertRaisesRegex(d.Unavailable, "reusable"):
            d.identity(b"jobs: {test: {uses: './.github/workflows/test.yml'}}", "test")

    def test_expression_is_never_evaluated(self):
        with self.assertRaises(d.Unavailable):
            d.identity(FULL.replace(b"matrix.os", b"format('{0}', matrix.os)"), JOB["name"])

    def test_duplicate_or_unknown_definition(self):
        for source in [b"jobs: {a: {name: test}, b: {name: test}}", b"jobs: {b: {name: other}}",
                       b"jobs: {test: {}, test: {}}", b"jobs: {test: &a {}, b: *a}",
                       b"jobs: {test: !ruby/object:Thing {}}", b"jobs: [", b"jobs: {test: {}}\n---\nx: y"]:
            with self.subTest(source=source), self.assertRaises(d.Unavailable):
                d.identity(source, "test")

    def test_ambiguous_rendering(self):
        source = b"""jobs:
  test:
    name: ${{ matrix.a }}${{ matrix.b }}
    strategy:
      matrix: {a: [a, ab], b: [bc, c]}
"""
        with self.assertRaisesRegex(d.Unavailable, "Ambiguous"):
            d.identity(source, "abc")


class RunChecks(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.api.get.return_value = dict(NOW, run_attempt=1)
        self.api.history.return_value = [dict(OLD, run_attempt=1)]
        self.api.jobs.side_effect = [[JOB], [BASE]]
        self.api.prior_jobs.return_value = []

    def test_changed_python_hidden_by_same_name(self):
        self.api.workflow.side_effect = [OMITTED, OMITTED.replace(b"3.13", b"3.12")]
        with self.assertRaisesRegex(d.Unavailable, "omits"):
            d.report(self.api, REPO, 9)
        self.api.log.assert_not_called()

    def test_baseline_omits_axis(self):
        self.api.workflow.side_effect = [PLAIN, OMITTED]
        with self.assertRaisesRegex(d.Unavailable, "omits"):
            d.report(self.api, REPO, 9)
        self.api.log.assert_not_called()

    def test_same_display_different_id(self):
        self.api.workflow.side_effect = [PLAIN, PLAIN.replace(b"test:", b"lint:")]
        with self.assertRaisesRegex(d.Unavailable, "Job ID"):
            d.report(self.api, REPO, 9)
        self.api.log.assert_not_called()

    def test_same_display_different_axes(self):
        source = b"jobs: {test: {strategy: {matrix: {os: [linux]}}}}"
        self.api.workflow.side_effect = [source, source.replace(b"os:", b"image:")]
        with self.assertRaisesRegex(d.Unavailable, "coordinates"):
            d.report(self.api, REPO, 9)
        self.api.log.assert_not_called()

    def test_full_tuple_changed_without_display_change(self):
        source = b"""jobs:
  test:
    name: test (${{ matrix.a }}${{ matrix.b }})
    strategy:
      matrix: {a: [lin], b: [ux]}
"""
        self.api.workflow.side_effect = [source, source.replace(b"[lin], b: [ux]", b"[li], b: [nux]")]
        with self.assertRaisesRegex(d.Unavailable, "coordinates"):
            d.report(self.api, REPO, 9)
        self.api.log.assert_not_called()

    def test_pinned_workflow_requests(self):
        api = d.GitHub(REPO, "placeholder")
        api.client = Mock()
        data = {"type": "file", "encoding": "base64", "content": base64.encodebytes(FULL).decode()}
        api.client.open.side_effect = [io.BytesIO(json.dumps(data).encode()) for _ in range(2)]
        for commit in ("a" * 40, "b" * 40):
            self.assertEqual(api.workflow(dict(NOW, path=".github/workflows/my ci.yml", head_sha=commit)), FULL)
            request = api.client.open.call_args.args[0]
            self.assertEqual(request.full_url, "https://api.github.com/repos/example/app/contents/"
                             ".github/workflows/my%20ci.yml?ref=" + commit)

    def test_unavailable_source(self):
        api = d.GitHub(REPO, "placeholder")
        api.get = Mock(side_effect=d.Unavailable("Access denied"))
        run = dict(NOW, path=".github/workflows/ci.yml", head_sha="b" * 40)
        for invalid in [NOW, dict(run, head_sha="main"), dict(run, path="../foo.yml"),
                        dict(run, event="pull_request_target")]:
            with self.assertRaises(d.Unavailable):
                api.workflow(invalid)
        api.get.assert_not_called()
        with self.assertRaisesRegex(d.Unavailable, "contents: read"):
            api.workflow(run)

    def test_combined_jobs_grouped_by_attempt(self):
        api = d.GitHub(REPO, "placeholder")
        jobs = [dict(JOB, run_attempt=n) for n in (1, 2)]
        api.get = Mock(return_value={"jobs": jobs, "total_count": 2})
        d.check_attempts(api, NOW, JOB["name"])
        api.get.assert_called_once_with("/runs/9/jobs?filter=all&per_page=100")
        jobs.append(dict(JOB, run_attempt=1))
        api.get.return_value["total_count"] = 3
        with self.assertRaisesRegex(d.Unavailable, "Duplicate"):
            d.check_attempts(api, NOW, JOB["name"])

    def test_incomplete_combined_page_fetches_attempts(self):
        api = d.GitHub(REPO, "placeholder")
        api.get = Mock(side_effect=[{"jobs": [JOB], "total_count": 101},
                                    {"jobs": [JOB, JOB], "total_count": 2}])
        with self.assertRaisesRegex(d.Unavailable, "Duplicate"):
            d.check_attempts(api, NOW, JOB["name"])
        self.assertEqual(api.get.call_args_list[-1], call("/runs/9/attempts/1/jobs?per_page=100"))
