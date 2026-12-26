"""Independent event-log oracle and physical-budget audit. No learner imports."""
import base64
import bisect
import json

from cases import cut, frame, schedule


def position(space, version, start, stop, last):
    fields = [space, version, start, stop, last]
    return "e1." + base64.urlsafe_b64encode(json.dumps(fields, separators=(",", ":")).encode()).decode()


def view(log, version, start, stop, after=None):
    # Replay a journal by commit order, not by merging sorted physical readers.
    live = {}
    for key, v, value in sorted(log, key=lambda item: item[1]):
        if v > version:
            break
        if key < start or (stop is not None and key >= stop) or (after is not None and key <= after):
            continue
        if value is None:
            live.pop(key, None)
        else:
            live[key] = value
    return [[k, live[k]] for k in sorted(live)]


def partitions(image):
    return image.get("spans", [["", None, [0, 1, 2]]])


def validate_image(image, logical, version):
    seen = {}
    physical = []
    assert image["floor"] <= version <= cut(image)
    for sid, lane in enumerate(image["history"]):
        for k, v, x in lane:
            if not any(sid in ids and lo <= k and (hi is None or k < hi) for lo, hi, ids in partitions(image)):
                continue
            assert (k, v) not in seen or seen[k, v] == x, "inconsistent replica"
            seen[k, v] = x
            physical.append([k, v, x])
    assert view(physical, version, "", None) == view(logical, version, "", None), "fixture drift"
    for _, target in image.get("changes", []):
        validate_image(target, logical, version)


def plan(trace):
    images, sizes = trace["images"], trace["sizes"]
    version = cut(images[0])
    start, stop = trace["start"], trace["stop"]
    for image in images:
        validate_image(image, trace["journal"], version)
    remaining = view(trace["journal"], version, start, stop)
    after = cursor = None
    for p in range(len(remaining) + 1):
        image = images[min(p, len(images) - 1)]
        limit = sizes[p % len(sizes)]
        rows, rest = remaining[:limit], remaining[limit:]
        frontier = rest[0][0] if rest else None
        tail = position(image["space"], version, start, stop, rows[-1][0]) if rest else None
        req = {"image": image, "args": [start, stop, limit, cursor]}
        expect = {"version": version, "rows": rows, "cursor": tail}
        yield dict(name=trace["name"], group=trace["group"], page=p, request=req,
                   expected=expect, frontier=frontier, after=after)
        if not rest or (trace["name"] == "wide-first-page" and p == 2):
            return
        after, cursor, remaining = rows[-1][0], tail, rest
    raise AssertionError("internal page planning failure")


def rejection_cases():
    image = frame([[["d", 3, "ok"]], [], []], safe=7, floor=3, space="X")
    args = ["b", "q", 4, None]

    def c(space="X", v=5, lo="b", hi="q", last="c"):
        return position(space, v, lo, hi, last)

    def rejected(label, vals, exc="InvalidCursor", group="reject"):
        return dict(name=label, group=group, page=0, request={"image": image, "args": vals},
                    expected={"exception": exc}, frontier=None, after=None)

    # Test invalid inputs in isolation as well as error precedence. A broken
    # token must not hide a missing check for bool, overflow, or an empty range.
    for suffix, token in (("alone", None), ("precedence", "bad")):
        for i, (lo, hi) in enumerate((("q", "b"), (0, "q"), ("b", 0), (None, None), (False, True))):
            yield rejected(f"bounds-{suffix}-{i}", [lo, hi, 1, token], "ValueError")
    for suffix, hi, token in (("alone", "q", None), ("precedence", "q", "bad"),
                              ("empty", "b", None), ("resumed", "q", c())):
        for i, n in enumerate((0, -1, 65, False, True, None, "3", 2.5)):
            yield rejected(f"limit-{suffix}-{i}", ["b", hi, n, token], "ValueError")
    malformed = ["", 0, False, "e1.", "e1.YQ==", "e1.e30=", "e2." + c()[3:],
                 c() + "\n", "e1.ß", c(v=-1), c(v=True), c(last=None), c(hi=3), c(space=1),
                 c(lo=None), c(v=5.0), c(last="a"), c(last="q"), c(last="zz"), c(space="Y"),
                 c(lo="a"), c(hi=None), c(hi="r"), c(v=8), c(space="other", v=1)]
    for i, token in enumerate(malformed):
        yield rejected(f"invalid-position-{i:02}", [*args[:3], token])
    for i, token in enumerate(("bad", "", c(lo="b", hi="b", last="b"), c(last="a", v=1), c(last="q", v=1))):
        hi = "b" if i < 3 else "q"
        yield rejected(f"precedence-{i}", ["b", hi, 2, token])
    for v in (0, 1, 2):
        yield rejected(f"expired-{v}", [*args[:3], c(v=v)], "SnapshotExpired", "retention")
    for v in (3, 4, 7):
        yield dict(name=f"retained-{v}", group="retention", page=0,
                   request={"image": image, "args": [*args[:3], c(v=v)]},
                   expected={"version": v, "rows": [["d", "ok"]], "cursor": None},
                   frontier=None, after="c")


def relocation_errors():
    history = [[["a", 1, "A"], ["z", 2, "Z"]], [["b", 2, "B"]], []]
    head = frame(history, safe=4, floor=1, width=1, space="cold")
    stable = frame(history, safe=6, floor=3, width=1, space="cold")
    expired = frame(history, safe=7, floor=5, width=2, space="cold")
    for suffix, moves, exc in [
        ("expire", [(1, expired)], "SnapshotExpired"),
        ("expire-second", [(0, stable), (1, expired)], "SnapshotExpired"),
        ("unstable", [(1, stable), (0, stable), (2, stable)], "ScanUnstable"),
        ("unstable-even-if-expired", [(0, stable), (1, stable), (1, expired)], "ScanUnstable"),
    ]:
        for last in (None, "a"):
            pos = None if last is None else position("cold", 4, "", None, last)
            req = dict(image=schedule(head, *moves), args=["", None, 8, pos])
            yield dict(name="route-" + suffix + ("-resume" if last else "-start"),
                       group="retention" if exc == "SnapshotExpired" else "migration",
                       page=0, request=req, expected={"exception": exc}, frontier=None, after=last,
                       pinned=4, aborts=len(moves))


def expected_chains(case, image):
    start, stop = case["request"]["args"][:2]
    anchor = case["after"]
    front = case["frontier"]
    for low, high, ids in partitions(image):
        lo = max(low, start)
        hi = min((x for x in (high, stop) if x is not None), default=None)
        if (hi is not None and (hi <= lo or anchor is not None and hi <= anchor)
                or front is not None and lo > front):
            continue
        after = anchor if anchor is not None and anchor >= lo else None
        for sid in ids:
            keys = sorted({k for k, _, _ in image["history"][sid] if lo <= k
                           and (hi is None or k < hi) and (after is None or k > after)})
            n = len(keys) if front is None else bisect.bisect_right(keys, front)
            yield (sid, lo, hi), (keys, n, after)


def epoch_audit(case, image, events, interrupted):
    """Check every (span, owner) chain, permitting prefixes only on discarded attempts."""
    version = case["expected"].get("version", case.get("pinned"))
    width = image["width"]
    required = dict(expected_chains(case, image))
    seen = {}
    for row in events:
        sid, at, lo, hi, after, examined, _, moved = row
        key = sid, lo, hi
        if type(sid) is not int or key not in required or at != version or type(at) is not int:
            return "owner-range-or-cut", row
        keys, n, initial = required[key]
        calls, visits = seen.get(key, (0, 0))
        if calls >= 1 + n // width or visits + examined > n + width:
            return f"budget-shard-{sid}", dict(shard=sid, start=lo, stop=hi, examined=visits + examined,
                                               cap=n + width, calls=calls + 1, call_cap=1 + n // width)
        offset = calls * width
        if calls and offset >= len(keys):
            return f"past-end-{sid}", row
        wanted = keys[offset - 1] if calls else initial
        if after != wanted or examined != (0 if moved else min(width, len(keys) - offset)):
            return f"window-chain-{sid}", {"wanted_after": wanted, "got": row}
        seen[key] = (calls + 1, visits + examined)
    if not interrupted:
        for key, (_, n, _) in required.items():
            if key not in seen:
                return f"missing-shard-{key[0]}", list(key)
            visits = seen[key][1]
            if visits < n:
                return f"unread-prefix-{key[0]}", {"visits": visits, "required": n}
    return None, None


def audit(case, out):
    req = case["request"]
    start, stop = req["args"][:2]
    reads = out.get("reads", [])
    if out.get("points", 0):
        return "point-read", None
    if start == stop or ("exception" in case["expected"] and "aborts" not in case):
        return ("read-on-rejection-or-empty" if reads else None), None
    if "exception" in out and "exception" not in case["expected"]:
        return "valid-request-raised", None
    image = req["image"]
    changes = image.get("changes", [])
    epoch = 0
    pending = []
    for event in reads:
        if type(event[6]) is not int or event[6] != epoch or epoch >= 3 or epoch == case.get("aborts"):
            return "routing-epoch", event
        trigger = epoch < len(changes) and len(pending) == changes[epoch][0]
        if trigger != event[7]:
            return "move-schedule", event
        pending.append(event)
        if trigger:
            issue, info = epoch_audit(case, image, pending, True)
            if issue:
                return issue, info
            image = changes[epoch][1]
            epoch += 1
            pending = []
    if "aborts" in case:
        return (None, None) if epoch == case["aborts"] and not pending else ("aborted-epoch", epoch)
    return epoch_audit(case, image, pending, False)
