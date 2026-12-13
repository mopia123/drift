# Same runner, different result. Three CI comparisons on Ubuntu

**13 December 2026** · [Replay the data](test_runner_cases.py) · [Drift v0.2.0](https://github.com/mopia123/drift/releases/tag/v0.2.0)

Two tinytap builds ran on the same Ubuntu image build with the same runner agent. One passed. The other stopped before tests started. A toolchain cache hit in the passing job hid a download that failed on a later cache miss.

While investigating [GitHub’s Ubuntu migration](https://blog.github.com/changelog/2026-09-17-ubuntu-26-generally-available-and-latest-migration/), I compared three pairs of public jobs. Only one pair crossed Ubuntu releases. The October tinytap jobs were already using 26.04.

| Project and job | Passing → failing | Image | Image build | Agent | Drift changes |
| --- | --- | --- | --- | --- | --- |
| tinytap · integration · main pushes | [#956](https://github.com/shinagawa-web/tinytap/actions/runs/38126804217/job/114432752746) → [#965](https://github.com/shinagawa-web/tinytap/actions/runs/38173638476/job/114571300243) | 26.04 | 20260927.149.1 | 2.337.0 | 0 of 3 |
| tinytap · integration · [PR #369](https://github.com/shinagawa-web/tinytap/pull/369) | [#990](https://github.com/shinagawa-web/tinytap/actions/runs/38698284598/job/116299978616) → [#993](https://github.com/shinagawa-web/tinytap/actions/runs/38714078616/job/116352363929) | 26.04 | 20260927.149.1 → 20261012.163.1 | 2.337.0 | 1 of 3 |
| Siege Utilities · test-postgis · merge groups | [42910994263](https://github.com/siege-analytics/siege_utilities/actions/runs/42910994263/job/130161293723) → [43046034176](https://github.com/siege-analytics/siege_utilities/actions/runs/43046034176/job/130610085975) | 24.04 → 26.04 | 20261101.360.1 → 20261101.186.1 | 2.338.2 | 2 of 3 |

A single value means it was identical in the pair. Each row uses the same repository, workflow, event type and job name. The commits differ. The two merge groups also have different candidate refs. These are manually selected historical comparisons, not controlled experiments or automatic baseline selections.

## 1. No runner change. Check the first step that took a different path.

[Issue #440](https://github.com/shinagawa-web/tinytap/issues/440) separates capture failures from jobs that exited 100 during setup. In the latter group, the interesting difference was visible in step 4.

- [#956 hit the BPF cache](https://github.com/shinagawa-web/tinytap/actions/runs/38126804217/job/114432752746#step:4:28) and went on to run tests.
- [#965 missed it](https://github.com/shinagawa-web/tinytap/actions/runs/38173638476/job/114571300243#step:4:28). The [action at that commit](https://github.com/shinagawa-web/tinytap/blob/87af2f21d270c887761a7db76b149b90ecf3d82e/.github/actions/setup-bpf-toolchain/action.yml#L36-L48) includes go.mod and go.sum in its cache key and invokes the LLVM 17 installer on a miss.
- [APT received HTTP 404](https://github.com/shinagawa-web/tinytap/actions/runs/38173638476/job/114571300243#step:4:261) for the llvm-toolchain-resolute-17 Release file. The same error appears in [#961](https://github.com/shinagawa-web/tinytap/actions/runs/38144569823/job/114485118054#step:4:261) and [#1007](https://github.com/shinagawa-web/tinytap/actions/runs/40703140054/job/122868032096#step:4:248), the latter on build 20261025.179.1.

This accounts for three observed setup failures. It does not explain the kernel-related capture failures. Before moving a job back to 26.04, exercise the toolchain installer once with its cache disabled. [Finding shared upstream](https://github.com/shinagawa-web/tinytap/issues/440#issuecomment-7676964126).

## 2. Same Ubuntu label, different image builds

On 15 October, two updates to the same PR ran the integration job about two hours apart. The first passed at 5691e82. The second failed at 2b53bbf [during tests, exit 2](https://github.com/shinagawa-web/tinytap/actions/runs/38714078616/job/116352363929#step:5:422). Among the three setup fields only the image build changed.

The [maintainer’s investigation](https://github.com/shinagawa-web/tinytap/issues/440) connected capture failures with kernel behavior. Drift’s three fields alone cannot identify a kernel change. For kernel-sensitive tests, record the kernel release alongside the image build and compare the same revision where feasible.

## 3. New Ubuntu release, failure before PostGIS tests

In [Siege Utilities #1892](https://github.com/siege-analytics/siege_utilities/issues/1892), maintainers documented an Ubuntu change and an archive timeout. I checked the two merge-group jobs they identified. The 24.04 job ran migrations and the live database tests. The 26.04 job missed its package cache. [The geospatial install](https://github.com/siege-analytics/siege_utilities/actions/runs/43046034176/job/130610085975#step:5:129) timed out twice with status 124, then the step exited 1. The tests never ran in that job.

A change in Ubuntu is a useful lead. The logs do not establish that Ubuntu caused the timeout or that a database assertion failed. Check package availability and cold-cache installation separately before diagnosing application code.

## Reproduce the comparisons

I read the agent version, image and build from each public job’s **Set up job** section. I restored the group markers for those fields and ran Drift offline. Cache behavior, HTTP responses and exit codes were checked separately in the linked steps. The [fixture](test_runner_cases.py) stores only the three transcribed values per job. It uses Drift’s parser and comparison code and checks all nine field statuses. The data is a transcription. You can check it against the source logs while GitHub retains them.

From this revision of the Drift repository, run the replay with Python 3.9+.

```sh
python3 -B test_runner_cases.py
```

For an independent check while logs are retained, use an authenticated GitHub CLI in a private working directory. Run the commands below from the root of your Drift checkout. The temporary directory is removed on exit.

```sh
(
  set -eu
  logs=$(mktemp -d)
  trap 'rm -f "$logs/before" "$logs/after"; rmdir "$logs"' EXIT
  compare_jobs() {
    gh run view -R "$1" --job "$2" --log > "$logs/before"
    gh run view -R "$1" --job "$3" --log > "$logs/after"
    python3 -B drift.py "$logs/before" "$logs/after"
  }
  compare_jobs shinagawa-web/tinytap 114432752746 114571300243
  compare_jobs shinagawa-web/tinytap 116299978616 116352363929
  compare_jobs siege-analytics/siege_utilities 130161293723 130610085975
)
```

Full logs may reveal additional tool versions. Compare the three runner fields above, not the overall field count. GitHub may require sign-in or expire the logs. The offline replay remains available after expiry.

These projects supplied public evidence. Neither is claimed as a Drift user. I used Codex to help investigate the runs, prepare this article and test the replay.
