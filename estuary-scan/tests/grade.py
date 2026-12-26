"""Deterministic parent process. Never put the learner directory on the grader path."""
import csv
import json
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cases
import policy
import spec

WEIGHTS = {
    "order": 8, "versions": 8, "pinned": 8, "migration": 8, "sparse": 6, "random": 7,
    "restart": 5, "reject": 5, "retention": 5, "reads": 10, "quality": 5,
    "controls": 3, "moving-cut": 2, "stale-after-delete": 2, "inclusive-stop": 2, "extra-page": 2,
    "retry-cut": 2, "retry-count": 2, "scope": 5, "format": 5,
}
FAULTS = ("moving-cut", "stale-after-delete", "inclusive-stop", "extra-page", "retry-cut", "retry-count")
GROUPS = tuple(WEIGHTS)[:9]
assert sum(WEIGHTS.values()) == 100


class WorkerError(Exception):
    pass


def child(root, mode, payload=None, variant="submission"):
    args = [sys.executable, "-I", "-S", "-B", str(HERE / "worker.py"), str(root), mode, variant]
    try:
        proc = subprocess.run(args, cwd=root, input=json.dumps(payload).encode(),
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=30 if mode == "lifetime" else (12 if mode == "calls" else 5))
        if proc.returncode or len(proc.stdout) > 12_000_000:
            raise WorkerError("process-or-output")
        return json.loads(proc.stdout)
    except (subprocess.TimeoutExpired, ValueError, OSError) as e:
        raise WorkerError(type(e).__name__) from e


def positive(data, minimum):
    return (data.get("run", 0) >= minimum and not any(data[key] for key in
            ("failed", "errors", "skipped", "unexpected", "expected")))


def killed(data, count):
    return (bool(data.get("failed")) and data["run"] == count and not any(
        data[k] for k in ("errors", "skipped", "unexpected", "expected")))


def student_tests(root, report, checks):
    results = report["unittest"] = {}
    for name in ("submission", "good", *FAULTS):
        try:
            results[name] = child(root, "tests", variant=name)
        except WorkerError as e:
            results[name] = {"unavailable": str(e)}
    checks["controls"] = all(positive(results[name], 4) for name in ("submission", "good"))
    if not checks["controls"]:
        return
    count = results["good"]["run"]
    for name in FAULTS:
        checks[name] = killed(results[name], count)
    # A unittest error never earns points. If a test could not reach its
    # assertion because the mutant raised ScanUnstable, try the same premature
    # exit with a partial result. The SAME test must then fail an assertion.
    first = results["retry-count"]
    signals = first.get("premature", [])
    if (signals and len(signals) == first["errors"] and first["run"] == count
            and not any(first[k] for k in ("skipped", "unexpected", "expected"))):
        # Another test may already have identified this precise defect by
        # assertion. A second legitimate retry signal must not cancel it.
        if first["failed"]:
            checks["retry-count"] = True
            return
        try:
            extra = child(root, "tests", variant="retry-partial")
        except WorkerError as e:
            extra = {"unavailable": str(e)}
        results["retry-partial"] = extra
        # unittest identifies subtests by adding a space and the subtest
        # description to the parent method id. The scan can precede the context.
        checks["retry-count"] = killed(extra, count) and any(
            failed == signal or failed.startswith(signal + " ")
            for signal in signals for failed in extra["failed"]
        )


def walk(root, variant):
    grouped = [list(spec.plan(t)) for t in cases.traces()]
    batch = [case for series in grouped for case in series if case["group"] != "restart"]
    batch.extend(spec.rejection_cases())
    batch.extend(spec.relocation_errors())
    responses = child(root, "calls", [case["request"] for case in batch], variant)
    if len(responses) != len(batch):
        raise WorkerError("response-count")
    yield from zip(batch, responses)
    for series in grouped:
        if series[0]["group"] != "restart":
            continue
        token = None
        for case in series:
            req = case["request"]
            # Forward the actual wire string to a new Python interpreter. When the
            # prior page is already wrong, resume with the specified token for diagnosis.
            expected_input = req["args"][-1]
            req["args"][-1] = token
            if token != expected_input:
                req["args"][-1] = expected_input
                case["recovered_chain"] = True
            # Replay uses the same Store. A scripted mid-page change would
            # consume the move queue and belongs in a separate migration case.
            assert not req["image"].get("changes")
            req["repeat"] = True
            (out,) = child(root, "calls", [req], variant)
            yield case, out
            token = out.get("cursor")


def measure(root, variant, report, checks, blocks):
    counts, failures, reasons = Counter(), Counter(), Counter()
    examples = {}
    rows = []
    totals = {"calls": 0, "keys": 0, "point_reads": 0, "violations": 0}
    for case, result in walk(root, variant):
        name, group, p = case["name"], case["group"], case["page"]
        counts[group] += 1
        replay = result.pop("replay_reads", None)
        problem, info = spec.audit(case, result)
        if replay is not None and not problem:
            again, more = spec.audit(case, {**result, "reads": replay})
            if again:
                problem, info = "repeat-" + again, more
                result["state_error"] = "cached-or-invalid-repeat"
        response = {k: v for k, v in result.items() if k not in {"reads", "points", "state_error"}}
        same = case["expected"] == response
        if not same or result.get("state_error"):
            failures[group] += 1
            wanted_error = case["expected"].get("exception")
            if not wanted_error:
                blocks.add("valid-page:" + group)
            elif "exception" not in response or response["exception"] in {"PageShape", "RowShape"}:
                blocks.add("silent-accept:" + group)
            elif wanted_error in {"SnapshotExpired", "ScanUnstable"}:
                blocks.add("missing-signal:" + wanted_error)
        if result.get("state_error"):
            blocks.add("state:" + result["state_error"])
        if problem:
            totals["violations"] += 1
            reasons[problem] += 1
            blocks.add("reads:" + problem)
        reads = result.get("reads", [])
        visits = sum(r[5] for r in reads)
        totals["keys"] += visits
        totals["calls"] += len(reads)
        totals["point_reads"] += result.get("points", 0)
        rows.append(dict(name=name, group=group, page=p, matches=same and not result.get("state_error"),
                         calls=len(reads), examined=visits, violation=problem or ""))
        if same and not problem and not result.get("state_error"):
            continue
        key = (group, problem or result.get("state_error") or "different-result")
        ex = dict(name=name, group=group, page=p, request=case["request"], expected=case["expected"],
                  actual=response, frontier=case["frontier"], after=case["after"], issue=key[1], detail=info,
                  calls=len(reads), visits=visits, first_reads=reads[:8])
        if key not in examples or size(ex) < size(examples[key]):
            examples[key] = ex
    for group in GROUPS:
        if counts[group] == 0:
            raise RuntimeError("missing fixture group")
        checks[group] = failures[group] == 0
    checks["reads"] = not totals["violations"]
    report["groups"] = {g: dict(run=counts[g], mismatch=failures[g]) for g in GROUPS}
    report["physical"] = {**totals, "by_reason": dict(reasons)}
    report["witnesses"] = sorted(examples.values(), key=size)[:6]
    return rows


def size(witness):
    return (sum(map(len, witness["request"]["image"]["history"])),
            len(json.dumps(witness["request"])), witness["name"], witness["page"])


def evaluate(source, variant="submission"):
    checks = dict.fromkeys(WEIGHTS, False)
    blocks = set()
    report = {}
    rows = []
    try:
        pre = policy.preflight(source)
        report["preflight"] = pre
        if pre["scope"]:
            blocks.add("scope")
        else:
            checks.update(scope=True, format=pre["format"], quality=not pre["quality"])
            if pre["policy"]:
                blocks.add("forbidden-operation")
            else:
                with tempfile.TemporaryDirectory(prefix="estuary-") as td:
                    root = Path(td)
                    for name in sorted(policy.ALLOWED):
                        if (source / name).is_file():
                            (root / name).parent.mkdir(parents=True, exist_ok=True)
                            shutil.copyfile(source / name, root / name)
                    report["legacy"] = child(root, "legacy")
                    if not positive(report["legacy"], 4):
                        blocks.add("legacy-api")
                    rows = measure(root, variant, report, checks, blocks)
                    try:
                        report["lifetime"] = child(root, "lifetime", variant=variant)
                    except WorkerError:
                        report["lifetime"] = {"ok": False, "reason": "could-not-scan"}
                    if not report["lifetime"]["ok"]:
                        checks["reads"] = False
                        blocks.add("lifetime-or-tail")
                    if pre["tests_present"]:
                        student_tests(root, report, checks)
    except (WorkerError, SyntaxError, ValueError, OSError, RecursionError) as e:
        blocks.add("non-runnable:" + type(e).__name__)
    points = {key: (value if checks[key] else 0) for key, value in WEIGHTS.items()}
    raw = sum(points.values())
    report.update(points=points, possible=WEIGHTS, raw_points=raw, blockers=sorted(blocks),
                  reward=0.0 if blocks else raw / 100)
    return report, rows


def save(dest, report, rows):
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "score.json").write_text(json.dumps(report, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    with (dest / "score.csv").open("w", newline="", encoding="utf-8") as f:
        table = csv.writer(f, lineterminator="\n")
        table.writerow(["criterion", "earned", "max"])
        for k, w in WEIGHTS.items():
            table.writerow([k, report["points"][k], w])
    with (dest / "pages.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, ["name", "group", "page", "matches", "calls", "examined", "violation"],
                                lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    (dest / "reward.txt").write_text(f"{report['reward']:.2f}\n", encoding="ascii")


if __name__ == "__main__":
    record, pages = evaluate(Path(sys.argv[1]).resolve())
    save(Path(sys.argv[2]).resolve(), record, pages)
    print(json.dumps({k: record[k] for k in ("raw_points", "blockers", "reward")}))
