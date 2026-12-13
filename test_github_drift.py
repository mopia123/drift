import io
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError

import github_drift as d

REPO = "example/app"
NOW = dict(id=9, run_number=9, run_attempt=2, head_branch="main", event="push",
           workflow_id=7, head_repository={"id": 42}, status="completed",
           run_started_at="2026-03-02T10:00:00Z", conclusion="failure")
OLD = dict(NOW, id=8, run_number=8, conclusion="success", updated_at="2026-03-01T10:00:00Z")
JOB = dict(id=90, run_id=9, name="test (linux)", conclusion="failure")
BASE = dict(JOB, id=80, run_id=8, conclusion="success")


class GitHubTests(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.api.workflow.return_value = b"jobs: {test: {name: 'test (linux)'}}"
        self.api.prior_jobs.side_effect = lambda run: (
            self.api.jobs(dict(run, run_attempt=n)) for n in range(run["run_attempt"] - 1, 0, -1))
        self.api.get.return_value = dict(NOW, run_attempt=1)
        self.api.history.return_value = [dict(OLD, run_attempt=1)]
        self.api.jobs.side_effect = lambda run: [JOB if run["id"] == 9 else BASE]

    def test_comparison(self):
        self.api.log.side_effect = [d.parse(["node: 20.0.0", "python: 3.11.0", "PRIVATE=xyz"]),
                                    d.parse(["node: v22.1.0", "PRIVATE=abc"])]
        result = d.report(self.api, REPO, 9)
        for word in ["1 changed", "Not observed", "runs/8/job/80", "runs/9/job/90", "node"]:
            self.assertIn(word, result)
        self.assertNotIn("PRIVATE", result)

    def test_unchanged_control(self):
        self.api.log.return_value = {"node": ["20.0.0"]}
        self.assertIn("0 changed", d.report(self.api, REPO, 9))

    def test_wrong_baselines(self):
        for key, value in dict(id=9, event="schedule", run_number=10, workflow_id=2,
                               head_branch="other", head_repository={"id": 55},
                               updated_at="2026-03-03T00:00:00Z", conclusion="failure").items():
            with self.subTest(field=key):
                self.assertFalse(d.compatible(dict(OLD, **{key: value}), NOW))

    def test_duplicate_and_ambiguous_jobs(self):
        for jobs in [[], [JOB, JOB], [JOB, dict(JOB, name="test (windows)")]]:
            with self.assertRaises(d.Unavailable):
                d.select(jobs, "")
        self.assertEqual(d.select([JOB, dict(JOB, name="other")], JOB["name"]), JOB)

    def test_matrix_does_not_match(self):
        self.api.jobs.side_effect = [[JOB], [dict(BASE, name="test (windows)")]]
        with self.assertRaises(d.Unavailable):
            d.match(self.api, 9, "")

    def test_no_history(self):
        self.api.history.return_value = []
        with self.assertRaises(d.Unavailable):
            d.match(self.api, 9, "")

    def test_recent_first(self):
        self.api.history.return_value = [dict(OLD, id=4, run_number=4), OLD]
        d.match(self.api, 9, "")
        self.assertEqual(self.api.jobs.call_args_list[1].args[0], OLD)

    def test_attempt_specific_path(self):
        api = d.GitHub(REPO, "placeholder")
        api.get = Mock(return_value={"jobs": [JOB], "total_count": 1})
        self.assertEqual(api.jobs(NOW), [JOB])
        api.get.assert_called_once_with("/runs/9/attempts/2/jobs?per_page=100")

    def test_expired_and_forbidden(self):
        api = d.GitHub(REPO, "placeholder")
        for code in (403, 404, 410):
            api.client = Mock()
            api.client.open.side_effect = HTTPError("private", code, "", {}, None)
            with self.assertRaisesRegex(d.Unavailable, str(code)) as cm:
                api.log(JOB)
            self.assertNotIn("private", str(cm.exception))

    def test_redirect(self):
        redirect = d.LogRedirect()
        req = d.urllib.request.Request("https://api.github.com", headers={"Authorization": "x"})
        new = redirect.redirect_request(req, None, 302, "", {}, "https://example.org/data")
        self.assertIsNone(new.get_header("Authorization"))
        with self.assertRaises(d.Unavailable):
            redirect.redirect_request(req, None, 302, "", {}, "http://example.org")

    def test_job_log(self):
        api = d.GitHub(REPO, "placeholder")
        api.client = Mock()
        api.client.open.return_value = io.BytesIO(b"Python 3.14.4\nnode: v24.22.3\n")
        self.assertEqual(api.log(JOB), {"python": ["3.14.4"], "node": ["24.22.3"]})


class RerunTests(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.api.workflow.return_value = b"jobs: {test: {name: 'test (linux)'}}"
        self.api.prior_jobs.side_effect = lambda run: (
            self.api.jobs(dict(run, run_attempt=n)) for n in range(run["run_attempt"] - 1, 0, -1))
        self.api.get.return_value = NOW
        self.api.history.return_value = [OLD]
        self.api.log.return_value = {"python": ["3.12.0"]}
        self.attempts = {
            (9, 2): [JOB], (9, 1): [dict(JOB, id=91)],
            (8, 2): [BASE], (8, 1): [dict(BASE, id=81)],
        }
        self.api.jobs.side_effect = lambda r: self.attempts[r["id"], r["run_attempt"]]

    def test_partial_rerun_hides_duplicate_on_either_side(self):
        for run in (NOW, OLD):
            with self.subTest(run=run["id"]):
                # Two Python versions used the same name. Only one was rerun.
                first = self.attempts[run["id"], 1]
                first.append(dict(first[0], id=999, conclusion="failure"))
                try:
                    with self.assertRaisesRegex(d.Unavailable, "matrix"):
                        d.report(self.api, REPO, 9, JOB["name"])
                    self.api.log.assert_not_called()
                finally:
                    first.pop()

    def test_one_match_per_attempt_is_valid(self):
        self.assertEqual(d.match(self.api, 9, ""), (BASE, JOB))
        self.assertEqual(self.api.jobs.call_count, 4)

    def test_unrelated_duplicates_do_not_block(self):
        self.attempts[9, 1] = [dict(JOB, name="other"), dict(JOB, name="other", id=92)]
        self.assertEqual(d.match(self.api, 9, ""), (BASE, JOB))

    def test_duplicate_baseline_cannot_fall_back_to_older_run(self):
        self.attempts[8, 2].append(dict(BASE, id=82))
        self.api.history.return_value = [OLD, dict(OLD, id=7, run_number=7)]
        self.attempts[7, 2] = [dict(BASE, run_id=7)]
        with self.assertRaisesRegex(d.Unavailable, "matrix"):
            d.match(self.api, 9, "")

    def test_unavailable_attempt_stops_before_reading_logs(self):
        self.api.jobs.side_effect = [[JOB], d.Unavailable("Attempt unavailable")]
        with self.assertRaisesRegex(d.Unavailable, "Attempt unavailable"):
            d.report(self.api, REPO, 9)
        self.api.log.assert_not_called()

    def test_excessive_attempts_are_not_silently_truncated(self):
        self.api.get.return_value = dict(NOW, run_attempt=11)
        self.attempts[9, 11] = [JOB]
        with self.assertRaisesRegex(d.Unavailable, "attempts"):
            d.match(self.api, 9, "")

    def test_missing_attempt_data_stops_comparison(self):
        self.attempts[8, 1] = []
        with self.assertRaisesRegex(d.Unavailable, "no job data"):
            d.match(self.api, 9, "")

    def test_check_intermediate_attempt(self):
        self.api.get.return_value = dict(NOW, run_attempt=3)
        self.attempts[9, 3] = [dict(JOB, id=93)]
        self.attempts[9, 2].append(dict(JOB, id=92))
        with self.assertRaisesRegex(d.Unavailable, "matrix"):
            d.match(self.api, 9, "")
