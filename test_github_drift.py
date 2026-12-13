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
        self.api.get.return_value = NOW
        self.api.history.return_value = [OLD]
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
        self.api.jobs.assert_called_with(OLD)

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
