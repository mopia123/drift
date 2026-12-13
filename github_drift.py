"""Read-only comparison of completed github.com Actions jobs."""
import argparse
import base64
import binascii
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
from drift import compare, parse

from workflow_identity import identity, Unavailable


class LogRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme != "https":
            raise Unavailable("Expected an HTTPS log download.")
        return urllib.request.Request(newurl)  # Never forward API credentials.


class GitHub:
    def __init__(self, repo, token):
        if not re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+", repo):
            raise Unavailable("Set a valid owner/repository.")
        self.base = f"https://api.github.com/repos/{repo}"
        self.token = token
        self.client = urllib.request.build_opener(LogRedirect())

    def get(self, path, *, log=False, contents=False):
        prefix = "" if contents else "/actions"
        request = urllib.request.Request(self.base + prefix + path)
        request.add_unredirected_header("Authorization", "Bearer " + self.token)
        request.add_header("Accept", "application/vnd.github+json")
        try:
            with self.client.open(request, timeout=20) as response:
                limit = (16 if log else 8) * 1024 * 1024
                body = response.read(limit + 1)
                if len(body) > limit:
                    raise Unavailable("Response too large. Compare exported job logs locally.")
                if log:
                    return parse(body.decode("utf-8-sig", "replace").splitlines())
                return json.loads(body)
        except urllib.error.HTTPError as error:
            hint = {401: "Check token access.", 403: "Check actions: read and rate limits.",
                    404: "Check run access and log retention.", 410: "Job log expired."}
            raise Unavailable(f"GitHub HTTP {error.code}. " +
                              hint.get(error.code, "Try again later.")) from None
        except (OSError, ValueError):
            raise Unavailable("Could not read GitHub data. Check connectivity and log format.") from None

    def jobs(self, run):
        data = self.get(f"/runs/{run['id']}/attempts/{run['run_attempt']}/jobs?per_page=100")
        if data["total_count"] > len(data["jobs"]):
            raise Unavailable("More than 100 jobs. Select exported job logs locally.")
        return data["jobs"]

    def prior_jobs(self, run):
        """Use the all-attempts view when complete, otherwise fetch each attempt."""
        attempt = run["run_attempt"]
        if attempt == 1:
            return
        data = self.get(f"/runs/{run['id']}/jobs?filter=all&per_page=100")
        jobs = data["jobs"]
        if data["total_count"] != len(jobs) or any(
                j.get("run_attempt") not in range(1, attempt + 1) for j in jobs):
            for number in range(attempt - 1, 0, -1):
                yield self.jobs(dict(run, run_attempt=number))
            return
        for number in range(attempt - 1, 0, -1):
            yield [j for j in jobs if j["run_attempt"] == number]

    def workflow(self, run):
        path, sha = run.get("path"), run.get("head_sha")
        if (not isinstance(path, str) or not re.fullmatch(r"\.github/workflows/[^/\\]+\.ya?ml", path)
                or not isinstance(sha, str) or not re.fullmatch("[0-9a-fA-F]{40}", sha)):
            raise Unavailable("Cannot establish workflow path and commit for this run.")
        if run.get("event") == "pull_request_target":
            raise Unavailable("Cannot verify the base workflow from the pull request head.")
        try:
            file = self.get(f"/contents/{urllib.parse.quote(path)}?ref={sha}", contents=True)
        except Unavailable as error:
            raise Unavailable(f"Cannot read workflow at its commit. Check contents: read. {error}") from None
        if not isinstance(file, dict) or file.get("type") != "file" or file.get("encoding") != "base64":
            raise Unavailable("Workflow file unavailable at its commit.")
        try:
            return base64.b64decode(file["content"].replace("\n", ""), validate=True)
        except (KeyError, AttributeError, ValueError, binascii.Error):
            raise Unavailable("Unreadable workflow file.") from None

    def history(self, run):
        query = urllib.parse.urlencode(dict(branch=run["head_branch"], event=run["event"],
                                            status="success", per_page=100))
        return self.get(f"/workflows/{run['workflow_id']}/runs?{query}")["workflow_runs"]

    def log(self, job):
        return self.get(f"/jobs/{job['id']}/logs", log=True)


def compatible(old, now):
    return (old["conclusion"] == "success" and old["id"] != now["id"]
            and old["run_number"] < now["run_number"]
            and old["updated_at"] <= now["run_started_at"]
            and all(old[key] == now[key] for key in ("workflow_id", "head_branch", "event"))
            and (old.get("head_repository") or {}).get("id") == now["head_repository"]["id"])


def select(jobs, name):
    choices = [j for j in jobs if j["name"] == name] if name else [
        j for j in jobs if j["conclusion"] == "failure"]
    if len(choices) != 1 or sum(j["name"] == choices[0]["name"] for j in jobs) != 1:
        raise Unavailable("Specify one unique job name, including any matrix suffix.")
    if choices[0]["conclusion"] not in ("failure", "success"):
        raise Unavailable("Selected job must have completed with success or failure.")
    return choices[0]


def check_attempts(api, run, name):
    """Check prior attempts independently. A normal retry repeats a name once."""
    attempt = run["run_attempt"]
    if not 1 <= attempt <= 10:
        raise Unavailable("Cannot verify all attempts. Drift supports 1 to 10 attempts per run.")
    for jobs in api.prior_jobs(run):
        if not jobs:
            raise Unavailable("Earlier attempt has no job data. Cannot verify job identity.")
        if sum(job["name"] == name for job in jobs) > 1:
            raise Unavailable("Duplicate job name in an earlier attempt. "
                              "Include every matrix axis in the job name.")


def match(api, run_id, name):
    now = api.get(f"/runs/{run_id}")
    if now["status"] != "completed" or not now.get("head_branch"):
        raise Unavailable("Select a completed run with a known branch.")
    if not (now.get("head_repository") or {}).get("id"):
        raise Unavailable("Source repository unavailable.")
    current = select(api.jobs(now), name)
    check_attempts(api, now, current["name"])
    candidates = sorted((r for r in api.history(now) if compatible(r, now)),
                        key=lambda r: r["run_number"], reverse=True)
    for old in candidates[:10]:
        matches = [j for j in api.jobs(old) if j["name"] == current["name"]]
        if len(matches) > 1:
            raise Unavailable("Ambiguous baseline job. Include every matrix axis in the job name.")
        if matches and matches[0]["conclusion"] == "success":
            check_attempts(api, old, current["name"])
            selected = identity(api.workflow(now), current["name"])
            baseline = identity(api.workflow(old), matches[0]["name"])
            if selected != baseline:
                raise Unavailable("Job ID or matrix coordinates changed between runs. Refusing comparison.")
            return matches[0], current
    raise Unavailable("No matching earlier success within the search window. "
                      "Check the job name, branch, event and workflow history.")


def report(api, repo, run_id, name=""):
    before, after = match(api, run_id, name)
    data = compare(api.log(before), api.log(after))

    def link(job):
        return f"https://github.com/{repo}/actions/runs/{int(job['run_id'])}/job/{int(job['id'])}"

    def values(items):
        if not items:
            return "Not observed"
        return ", ".join(f"\x60{x}\x60" for x in items[:6]) + (" …" if len(items) > 6 else "")

    changed = [key for key, row in data.items() if row["status"] == "changed"]
    lines = ["## Drift · Environment comparison", "",
             f"[Earlier success]({link(before)}) → [Selected job]({link(after)})", "",
             "Matched the job ID and any static matrix values in both workflow definitions.", "",
             f"**{len(changed)} changed** across {len(data)} observed fields.", "",
             "| Field | Earlier | Selected | Evidence |", "| --- | --- | --- | --- |"]
    for field, row in data.items():
        lines.append(f"| {field} | {values(row['before'])} | {values(row['after'])} | {row['status']} |")
    lines += ["", "Missing evidence does not establish removal. Versions are reported by the jobs."]
    tools = [key for key in changed if not key.startswith("runner.")]
    if tools:
        lines.append(f"Try the previous {tools[0]} version on the same commit to isolate its effect.")
    elif changed:
        lines.append("Check the runner image release notes and compare the tools your build uses.")
    else:
        lines.append("No observed version change. Check dependencies, inputs and cache state.")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=os.getenv("GITHUB_REPOSITORY", ""))
    parser.add_argument("--run-id", default=os.getenv("DRIFT_RUN_ID", ""))
    parser.add_argument("--job", default=os.getenv("DRIFT_JOB", ""))
    args = parser.parse_args()
    token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN")
    if not token or not re.fullmatch("[1-9][0-9]{0,19}", args.run_id):
        parser.error("Provide GH_TOKEN or GITHUB_TOKEN and a numeric completed run ID.")
    try:
        text = report(GitHub(args.repo, token), args.repo, int(args.run_id), args.job)
        status = 0
    except Unavailable as error:
        text = f"## Drift · Comparison unavailable\n\n{error}"
        status = 2
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as output:
            print(text, file=output)
    print(text)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
