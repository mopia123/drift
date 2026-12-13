# Drift

[![Tests](https://github.com/mopia123/drift/actions/workflows/tests.yml/badge.svg)](https://github.com/mopia123/drift/actions/workflows/tests.yml)

**What changed between the last green build and the first red one?**

Drift compares two GitHub Actions job logs on your machine. It shows when a hosted runner changed underneath the same OS label and which tool versions differed. It reads plain text with Python's standard library. No network requests or API keys are needed for analysis.

## Try it in 30 seconds

Use Python 3.9 or newer. The demo uses synthetic logs.

~~~sh
git clone https://github.com/mopia123/drift.git
cd drift
python3 drift.py --demo
~~~

~~~text
Drift | 2 changed | 1 incomplete | 5 fields
changed     node            20.19.0 -> 22.14.0
incomplete  npm             10.8.2 -> ?
same        python          3.12.8 -> 3.12.8
changed     runner.build    20260301.1.0 -> 20260308.1.0
same        runner.image    ubuntu-24.04 -> ubuntu-24.04
~~~

Here the OS label stayed the same while both the runner build and Node.js changed. Try reproducing the failure with the previous Node.js version. The second log did not report npm, so its installation status is unknown.

## Compare your own builds

Choose **the same job and matrix configuration** in two runs. Use each job's full UTF-8 text log, including the Set up job step. Unzip any downloaded archives first. Keep raw logs private and outside the repository.

If you use the [GitHub CLI](https://cli.github.com/manual/gh_run_view), replace the repository and example job IDs below. The job ID is the number after /job/ in the GitHub job URL.

~~~sh
gh run view -R OWNER/REPO --job 12345 --log > ../before.log
gh run view -R OWNER/REPO --job 67890 --log > ../after.log
python3 drift.py ../before.log ../after.log
~~~

| Option | Behaviour |
| --- | --- |
| `--json` | Emit each field's before and after values as arrays, or null for missing evidence. |
| `--check` | Exit 1 when a field was observed in both logs and its values differ. Missing evidence alone does not fail the check. |
| `--demo` | Use built-in examples instead of log files. |

By default a completed comparison exits 0. Invalid arguments, unreadable files and logs without recognised data exit 2.

## Improve coverage

Drift recognises the runner image, image build and runner agent, plus labelled versions of Node.js, npm, Yarn, pnpm, Python, Go, .NET SDK, Terraform and Git. Add a step after tool setup to record the tools your build uses. For example, on a Linux job that uses Node.js and Python, add the following under `steps`.

~~~yaml
- name: Record tool versions
  run: |
    echo "node: $(node --version)"
    echo "npm: $(npm --version)"
    python3 --version
~~~

## Limits and contributions

Drift compares observed version sets. It cannot determine which version actually ran a failing command, detect every installed tool or prove why a build failed. Always supply one job per file. The parser can reject mixed GitHub CLI job names but cannot reliably separate concatenated raw logs.

Run `python3 -B -m unittest -v` before submitting changes. To request a new format, open an issue with a minimal synthetic log excerpt and the output you expected. Please omit credentials, private paths and full build logs.

[MIT license](LICENSE)
