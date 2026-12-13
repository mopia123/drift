"""Conservative static matching for GitHub Actions job names. No expression evaluation."""
from itertools import product
import json
from pathlib import Path
import re
import subprocess


class Unavailable(Exception):
    """User-facing explanation without workflow contents, raw logs or signed URLs."""


def parse_workflow(source):
    if not isinstance(source, bytes) or len(source) > 1024 * 1024:
        raise Unavailable("Expected a workflow file up to 1 MiB.")
    try:
        # Keep the token and local Ruby startup options out of the parser process.
        result = subprocess.run(
            ["ruby", "--disable-gems", str(Path(__file__).with_name("workflow_yaml.rb"))],
            input=source, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=5, check=True, env={"PATH": "/usr/bin:/bin:/usr/local/bin", "LANG": "C.UTF-8"})
        data = json.loads(result.stdout)
    except FileNotFoundError:
        raise Unavailable("Install Ruby with Psych to inspect workflow YAML.") from None
    except (OSError, ValueError, subprocess.SubprocessError, RecursionError):
        raise Unavailable("Cannot verify workflow YAML. Check syntax, duplicate keys and aliases.") from None
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), dict) or not data["jobs"]:
        raise Unavailable("No job definitions available in the workflow.")
    return data["jobs"]


AXIS = re.compile(r"\$\{\{\s*matrix\.([a-zA-Z_][a-zA-Z0-9_-]*)\s*\}\}")
UNSUPPORTED = ("Cannot verify a dynamic or complex matrix. Use static lists with every "
               "axis in the name, or compare exported logs locally.")


def job_variants(job_id, job):
    if not isinstance(job, dict) or "uses" in job:
        raise Unavailable("Cannot verify reusable or indirect workflow jobs. Compare exported logs locally.")
    strategy = job.get("strategy", {})
    name = job.get("name", job_id)
    if not isinstance(strategy, dict) or not isinstance(name, str) or not name.strip():
        raise Unavailable(UNSUPPORTED)
    if "matrix" not in strategy:
        if "${{" in name:
            raise Unavailable("Cannot verify a dynamic job name.")
        yield name, (), True
        return

    matrix = strategy["matrix"]
    if not isinstance(matrix, dict) or not matrix or len(matrix) > 20:
        raise Unavailable(UNSUPPORTED)
    size = 1
    for axis, values in matrix.items():
        if (axis.lower() in ("include", "exclude") or not values or not isinstance(values, list)
                or not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_-]*", axis)
                or any(not isinstance(v, str) or not v.strip() or "${{" in v for v in values)):
            raise Unavailable(UNSUPPORTED)
        size *= len(values)
        if size > 256:
            raise Unavailable("Matrix exceeds 256 combinations.")
    references = set(AXIS.findall(name))
    if "${{" in AXIS.sub("", name) or not references.issubset(matrix):
        raise Unavailable(UNSUPPORTED)
    for combination in product(*matrix.values()):
        coords = dict(zip(matrix, combination))
        if "name" in job:
            display = AXIS.sub(lambda match: coords[match[1]], name)
            complete = references == matrix.keys()
        else:
            display = f"{job_id} ({', '.join(combination)})"
            complete = True
        yield display, tuple(sorted(coords.items())), complete


def identity(source, display_name):
    """Require one definition and one tuple, even if the API shows only one job."""
    found = None
    for job_id, job in parse_workflow(source).items():
        for display, coords, complete in job_variants(job_id, job):
            if display != display_name:
                continue
            if not complete:
                raise Unavailable("Job name omits a matrix axis. Include every axis or remove the custom name.")
            if found is not None:
                raise Unavailable("Ambiguous workflow job name. Give every matrix combination a unique name.")
            found = job_id, coords
    if found is None:
        raise Unavailable("Cannot map job name to its workflow definition. Include every matrix axis explicitly.")
    return found
