#!/usr/bin/env python3
"""Compare environment evidence in two GitHub Actions job logs."""

import argparse
import json
import re
from contextlib import ExitStack


ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
STAMP = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z\s+")
VERSION = r"v?\d+(?:\.\d+){1,4}(?:[-+][A-Za-z0-9.-]{1,48})?"
TOOLS = re.compile(
    rf"(node(?:\.js)?|npm|yarn|pnpm|python|go|dotnet|\.net sdk|terraform|git)"
    rf"(?: version)?(?:\s*[:=]\s*|\s+)({VERSION})", re.I
)
NAMES = {"node.js": "node", ".net sdk": "dotnet"}
DEMO = (
    "##[group]Runner Image\nImage: ubuntu-24.04\nVersion: 20260301.1.0\n"
    "##[endgroup]\nnode: v20.19.0\npython: 3.12.8\nnpm: 10.8.2",
    "##[group]Runner Image\nImage: ubuntu-24.04\nVersion: 20260308.1.0\n"
    "##[endgroup]\nnode: v22.14.0\npython: 3.12.8",
)


def parse(lines):
    """Keep distinct observed versions. Never copy arbitrary log lines to output."""
    found = {}
    job = None
    image_section = False

    def record(name, value):
        found.setdefault(name, set()).add(value)

    for raw in lines:
        line = ANSI.sub("", raw.lstrip("\ufeff")).rstrip()
        # gh run view --job ... --log prefixes each line with job and step.
        parts = line.split("\t", 2)
        if len(parts) == 3 and STAMP.match(parts[2]):
            if job is not None and parts[0] != job:
                raise ValueError("Multiple jobs in one file. Export one job per log.")
            job, _, line = parts
        line = STAMP.sub("", line).strip()
        if line.startswith(("##[group]", "##[endgroup]", "::group::", "::endgroup::")):
            image_section = line in ("##[group]Runner Image", "::group::Runner Image")
            continue
        if image_section:
            image = re.fullmatch(r"Image:\s*([a-zA-Z0-9_.-]{1,64})", line)
            build = re.fullmatch(r"Version:\s*(\d{8}(?:\.\d+){1,3})", line)
            if image:
                record("runner.image", image[1])
            if build:
                record("runner.build", build[1])
        runner = re.fullmatch(rf"Current runner version:\s*'({VERSION})'", line)
        if runner:
            record("runner.agent", runner[1])
        tool = TOOLS.fullmatch(line)
        if tool:
            name = tool[1].lower()
            record(NAMES.get(name, name), tool[2].lstrip("vV"))
    if not found:
        raise ValueError("No supported environment data. Include the full job setup log.")
    return {key: sorted(values) for key, values in found.items()}


def compare(before, after):
    result = {}
    for key in sorted(before.keys() | after.keys()):
        old, new = before.get(key), after.get(key)
        if old is None or new is None:
            status = "incomplete"
        elif old == new:
            status = "same"
        else:
            status = "changed"
        result[key] = {"before": old, "after": new, "status": status}
    return result


def display(report):
    changed = sum(row["status"] == "changed" for row in report.values())
    unknown = sum(row["status"] == "incomplete" for row in report.values())
    print(f"Drift | {changed} changed | {unknown} incomplete | {len(report)} fields")
    for field, row in report.items():
        old, new = (", ".join(row[k] or ["?"]) for k in ("before", "after"))
        print(f'{row["status"]:10}  {field:14}  {old} -> {new}')
    if unknown:
        print("? = not observed in this log. Installation status is unknown.")
    if changed:
        print("Check changed versions first. A difference alone cannot establish cause.")


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("logs", nargs="*", metavar="LOG", help="baseline then current job log")
    cli.add_argument("--demo", action="store_true", help="compare two synthetic jobs")
    cli.add_argument("--json", action="store_true", help="write machine-readable evidence")
    cli.add_argument("--check", action="store_true", help="exit 1 for observed differences")
    args = cli.parse_args(argv)
    if len(args.logs) != (0 if args.demo else 2):
        cli.error("provide two job log paths or use --demo")
    try:
        with ExitStack() as stack:
            sources = ([s.splitlines() for s in DEMO] if args.demo else
                       [stack.enter_context(open(p, encoding="utf-8-sig", errors="replace"))
                        for p in args.logs])
            report = compare(*(parse(source) for source in sources))
    except (OSError, ValueError) as error:
        cli.error(str(error))
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        display(report)
    return int(args.check and any(r["status"] == "changed" for r in report.values()))


if __name__ == "__main__":
    raise SystemExit(main())
