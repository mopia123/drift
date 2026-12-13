# Drift

[![Tests](https://github.com/mopia123/drift/actions/workflows/tests.yml/badge.svg)](https://github.com/mopia123/drift/actions/workflows/tests.yml)

**What changed between the last green build and the first red one?**

Drift compares runner images and tool versions from two GitHub Actions jobs. Install the read-only action to look up an earlier success automatically, or run the offline CLI on two text files. Both use the Python standard library.

## See a real comparison

We moved our tests from Ubuntu 26.04 to 24.04. Both jobs passed. Drift picked the earlier run and found four differences across six fields.

| Field | Earlier | Selected |
| --- | --- | --- |
| Runner image | ubuntu-26.04 | ubuntu-24.04 |
| Runner build | 20261129.15.1 | 20261129.29.1 |
| Node.js | 24.22.3 | 22.23.5 |
| Python | 3.14.4 | 3.12.3 |

[Open the live report](https://github.com/mopia123/drift/actions/runs/49117958668) · [Unchanged control run](https://github.com/mopia123/drift/actions/runs/49117833788)

Git and the runner agent stayed the same. A change is a lead to investigate. Reproduce the failure on the same commit with one version changed before attributing a cause.

## Automatic reports after CI failures

Save this as `.github/workflows/drift.yml` on the default branch. Replace `CI` with the exact name of the workflow you want to monitor. Choose a different name from the report workflow itself. No checkout or personal token is needed.

~~~yaml
name: Drift report
on:
  workflow_run:
    workflows: [CI]
    types: [completed]
permissions:
  actions: read
jobs:
  compare:
    if: github.event.workflow_run.conclusion == 'failure'
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: mopia123/drift@ae4edf8628f8c7e50b8ed0a44b93510efa2332e2
        with:
          run-id: ${{ github.event.workflow_run.id }}
~~~

Open **Actions → Drift report → Summary** after a failure. The action uses the repository token to read GitHub job logs. It writes selected version fields and job links to the summary. It does not execute log contents or send them to a separate analysis service. Treat reported versions as untrusted observations. Remove the workflow file to uninstall.

- **One failed job** — The action selects it automatically. For multiple failures set `job: 'test (linux)'` next to `run-id` using the exact, unique job display name including the matrix suffix. In a matrix, give each combination a distinct name such as `name: test (${{ matrix.os }}, py${{ matrix.python }})`. Drift stops if the selected name appears twice within any attempt of either run. It cannot verify values left out of the name.
- **Baseline** — Same workflow, branch, source repository, event and job name. Drift considers the latest attempt of the selected run and looks for a successful run that finished before it started. It checks up to ten eligible candidates from the first 100 successes. New branches may have no baseline.
- **Limits** — GitHub.com, Linux with Python 3.9+, up to 10 attempts per run, 100 jobs per attempt and 16 MiB per log. Expired logs, missing access or ambiguous jobs give an unavailable report and exit 2. Changes alone do not fail the comparison.

## Try it in 30 seconds

~~~sh
git clone https://github.com/mopia123/drift.git
cd drift
python3 drift.py --demo
~~~

The offline demo uses synthetic logs. With your own files, compare one complete job per file including the setup step. Unzip archives first. Keep raw logs private. Replace the example job IDs with the numbers after `/job/` in the job URLs.

~~~sh
gh run view -R OWNER/REPO --job 12345 --log > ../before.log
gh run view -R OWNER/REPO --job 67890 --log > ../after.log
python3 drift.py ../before.log ../after.log
~~~

Use `--json` for structured output or `--check` to exit 1 on a version difference. Missing data alone never triggers that flag. A completed comparison normally exits 0. Unreadable data and invalid arguments exit 2.

For automatic baseline lookup from a terminal, supply a completed **run** ID. With a trusted local shell and an authenticated GitHub CLI, for example:

~~~sh
GH_TOKEN="$(gh auth token)" python3 -I github_drift.py --repo mopia123/drift --run-id 49117942844 --job test
~~~

## Improve coverage

Drift recognises the runner image, build and agent, plus labelled Node.js, npm, Yarn, pnpm, Python, Go, .NET SDK, Terraform and Git versions. Only logged values are visible. A missing version does not prove a tool was removed. Multiple values are compared as sets. Record the tools you use after setup, for example:

~~~yaml
- name: Record tool versions
  run: |
    echo "node: $(node --version)"
    echo "npm: $(npm --version)"
    python3 --version
~~~

## Help test Drift

[Report a comparison](https://github.com/mopia123/drift/issues/new) with a short description of the job, whether the baseline was right and what the report missed. Use synthetic excerpts. Please omit raw logs, credentials and private paths.

Run `python3 -B -m unittest -v` before a pull request. Priorities are better matrix matching, clearer first-run guidance and version formats from real builds. Please include a minimal regression test with parser changes.

[MIT license](LICENSE)
