"""Frozen event fixtures and seeded traces. Never import candidate code here."""
import json
import random
from pathlib import Path

BASE = Path(__file__).resolve().parent
SEED = 731_129


def frame(lanes, *, safe=9, floor=0, width=3, space="delta", applied=None, committed=None):
    """One physical image. Simulated clocks are integer commit sequence numbers."""
    return {
        "space": space,
        "floor": floor,
        "committed": safe if committed is None else committed,
        "applied": [safe] * 3 if applied is None else list(applied),
        "width": width,
        "history": [[list(c) for c in lane] for lane in lanes],
    }


def cut(image):
    return min([image["committed"], *image["applied"]])


def scan(name, group, frames, sizes=(1, 2, 3), start="", stop=None, log=None):
    """The logical journal is deliberately separate from the replica layouts."""
    first = frames[0]
    if log is None:
        log = [r for lane in first["history"] for r in lane]
    return dict(name=name, group=group, images=frames, sizes=list(sizes),
                start=start, stop=stop, journal=[list(r) for r in log])


def points():
    yield scan("no-data", "order", [frame([[], [], []], safe=0)])
    rows = [("", 1, ""), ("a", 2, "A"), ("aa", 3, "AA"), ("a\0", 3, "zero"),
            ("e\u0301", 2, "NFD"), ("\u00e9", 2, "NFC"), ("莓", 1, "berry"),
            ("🛶", 3, "boat"), ("z", 1, "last?"), ("\u0000", 1, "NUL")]
    for i, (lo, hi, size) in enumerate([
        ("", None, 1), ("", "", 3), ("a", "a\0", 1), ("b", "c", 6),
        ("aa", "\u00e9", 2), ("a", "🛶", 64), ("莓", None, 2),
        ("", None, 10), ("\0", "z", 2), ("z", "z", 1),
    ]):
        lanes = [rows[j::3] for j in range(3)]
        yield scan(f"boundary-{i:02}", "order", [frame(lanes, width=1 + i % 5)],
                   sizes=(size,), start=lo, stop=hi, log=rows)
    seq = [(f"{i:03d}", 4, str(i % 9)) for i in range(129)]
    for i, size in enumerate((1, 63, 64)):
        yield scan(f"cardinality-{size}", "order", [frame([seq[::2], [], seq[1::2]], width=i + 1)],
                   sizes=(size, 64), log=seq)
    yield scan("literal-falsey-keys", "order",
               [frame([[("", 2, "empty"), ("\x01", 2, "unit")], [], []], width=1)], sizes=(1,))


def versions():
    stale = [("bat", 1, "old"), ("eel", 1, "stale"), ("d", 5, "D"), ("y", 5, "Y")]
    newer = [("bat", 3, None), ("eel", 4, ""), ("d", 5, "D"), ("d", 9, "future")]
    third = [("eel", 3, None), ("d", 2, None), ("y", 6, None), ("a", 1, "A")]
    layouts = [[stale, newer, third], [third, stale, newer], [newer, third, stale]]
    for i, lanes in enumerate(layouts):
        yield scan(f"three-owners-{i}", "versions",
                   [frame(lanes, committed=8, applied=[9, 9, 6], width=i + 1)], (1,))
    yield scan("terminal-exact", "versions", [
        frame([[("a", 4, "a"), ("d", 6, "gone")], [("b", 4, "b")],
               [("d", 7, None), ("z", 9, None)]], width=1)
    ], (2,))
    yield scan("only-deletions", "versions", [
        frame([[("a", 2, None)], [("a", 1, "old")], [("b", 4, None)]], width=1)
    ])
    yield scan("resurrection", "versions", [
        frame([[("a", 7, None), ("a", 6, "pre")], [("a", 8, "restored")],
               [("a", 4, None), ("b", 5, "other")]], safe=8)
    ])
    yield scan("commit-is-lowest", "versions", [
        frame([[], [("a", 2, "ok"), ("a", 4, "wait")], [("z", 7, "hold")]],
              committed=2, applied=[5, 5, 7])
    ])
    yield scan("zero-cut", "versions", [
        frame([[("a", 1, "later")], [], []], committed=1, applied=[1, 1, 0], width=1)
    ])


def moving():
    box = json.loads((BASE / "events.json").read_text())
    images = box["images"]
    for size in range(1, 8):
        yield scan(f"export-cut-{size}", "pinned", images, (size, 1, 3, 2), log=box["journal"])
    for size in (1, 2, 3, 4):
        yield scan(f"retire-primary-{size}", "migration",
                   [images[0], images[2], images[1], images[3]], (size, 1, 2), log=box["journal"])
    yield scan("restart-handoff", "restart", images, (2, 1, 3, 2), log=box["journal"])
    yield scan("restart-subrange", "restart", images, (1, 2, 1), "bat", "ivy", box["journal"])
    yield scan("restart-with-empty-anchor", "restart", [
        frame([[("", 1, ""), ("b", 2, "B")], [("c", 3, "C")], []], safe=3, width=1),
        frame([[("c", 4, None)], [("b", 2, "B"), ("c", 3, "C")], [("", 1, "")]],
              safe=4, floor=3, width=2),
    ], (1, 2))


def sparse():
    # A future-only shard must not be eagerly exhausted just to obtain a head.
    for lane in range(3):
        lanes = [[], [], []]
        lanes[lane] = [(f"z{i:04d}", 9, "deferred") for i in range(768)]
        lanes[(lane + 1) % 3] = [("a", 1, "a"), ("b", 2, "b"), ("c", 3, "c")]
        applied = [4, 4, 4]
        applied[lane] = 9
        yield scan(f"future-tail-{lane}", "sparse",
                   [frame(lanes, committed=9, applied=applied, width=(1, 4, 8)[lane])], (1, 2))
    lanes = [[("a", 8, "soon"), ("b", 3, "B"), ("d", 3, "D")],
             [("c", 2, "C"), ("d", 4, None)], [("e", 1, "E")]]
    yield scan("empty-middle-not-eof", "sparse",
               [frame(lanes, committed=8, applied=[8, 4, 5], width=1)], (1,))
    yield scan("only-physical-future", "sparse", [
        frame([[(f"k{x}", 9, "future") for x in range(16)], [], []],
              committed=9, applied=[9, 9, 1], width=1)
    ])
    # Both an absent output and a full page at EOF require proving exhaustion.
    lanes = [[(f"{n:03}", 2, "data") for n in range(114)],
             [(f"{n:03}", 4, None) for n in range(1, 114)], []]
    yield scan("long-deleted-tail", "sparse", [frame(lanes, width=3)], (1,))
    lanes = [[(f"{i:04}", 1, f"v{i}") for i in range(s, 2048, 3)] for s in range(3)]
    yield scan("wide-first-page", "sparse", [frame(lanes, width=4)], (1, 4, 2))
    lanes = [[("a", 9, "new"), ("j", 9, "new"), ("k", 3, "B")],
             [("d", 2, "D"), ("e", 1, "E")],
             [(f"p{i:04d}", 9, "future") for i in range(200)]]
    yield scan("two-unknown-heads", "sparse", [
        frame(lanes, committed=9, applied=[9, 3, 9], width=1)
    ], (1,))


def generated(seed):
    rng = random.Random(seed)
    words = ["", "x", "x\0", "x\u0308", "粥", "🦀"]
    keys = sorted(set(words + [f"k{i:02d}" for i in range(rng.randint(11, 29))]))
    log = []
    for k in keys:
        for v in sorted(rng.sample(range(1, 13), rng.randint(1, 5))):
            val = rng.choice([None, "", f"{k}@v{v}", str(seed % 33)])
            log.append([k, v, val])
    # Move individual versions, keep older replicas, randomize shard order,
    # and append post-cut rows. The model under test sees only physical images.
    images = []
    for epoch, safe in enumerate((7, 9, 12, 12)):
        lanes = [[], [], []]
        for slot, row in enumerate(log):
            if row[1] > safe:
                continue
            home = (rng.randrange(3) + epoch) % 3
            lanes[home].append(row)
            if rng.random() < 0.48:
                lanes[(home + 1) % 3].append(row)
            if rng.random() < 0.19:
                lanes[(home + 2) % 3].append(row)
        for lane in lanes:
            rng.shuffle(lane)
        images.append(frame(lanes, safe=safe, floor=min(7, epoch * 3), width=rng.randint(1, 8)))
    start = rng.choice(["", "", "k00", "k04", "k07", "k02"])
    stop = rng.choice([None, None, "粥", "k15", "🦀"])
    return scan(f"seed-{seed}", "random", images, [1, rng.randint(1, 3), 7, 2], start, stop, log)


PLANS = (
    [("", None, [0, 1, 2])],
    [("", "bat", [2]), ("bat", "eel", [1, 0]), ("eel", "gum", [0, 2, 1]), ("gum", None, [1])],
    [("", "dog", [0, 2]), ("dog", None, [2, 1])],
    [("", "a", [0]), ("a", "ant", [1, 2]), ("ant", "car", [2]), ("car", "d", [0, 1]),
     ("d", "fox", [2]), ("fox", "ivy", [0, 2]), ("ivy", None, [1, 0])],
)


def routed(log, plan, safe, *, floor=1, width=1, space="fjord"):
    """Redistribute individual revisions and leave retired, unowned physical rows."""
    spans = PLANS[plan]
    lanes = [[], [], []]
    for index, record in enumerate(log):
        key, version, value = record
        if version > safe:
            continue
        ids = next(ids for lo, hi, ids in spans if lo <= key and (hi is None or key < hi))
        slot = (index + version + plan) % len(ids)
        lanes[ids[slot]].append(record)
        if len(ids) > 1 and index % 2 == 0:
            lanes[ids[slot - 1]].append(record)
    for lo, _, ids in spans:
        for lane in set(range(3)) - set(ids):
            lanes[lane].append([lo, safe, "retired-only"])
    image = frame(lanes, safe=safe, floor=floor, width=width, space=space)
    image["spans"] = spans
    return image


def schedule(image, *changes):
    return {**image, "changes": [[at, state] for at, state in changes]}


def repartition():
    box = json.loads((BASE / "events.json").read_text())
    log = box["journal"]
    a = {**box["images"][0], "width": 1}
    b = routed(log, 1, 6, floor=2, width=2)
    c = routed(log, 2, 7, floor=3, width=3)
    d = routed(log, 3, 8, floor=4, width=1)
    for i, (lo, hi) in enumerate((("", None), ("ant", "ivy"), ("bat", "fox"), ("b", "d"),
                                   ("car", "car"), ("aba", "h"), ("ivy", None), ("", "bat"))):
        yield scan(f"split-merge-{i}", "migration", [a, b, c, d], (1, 2, 1), lo, hi, log)
    for i, first in enumerate([schedule(a, (0, b)), schedule(a, (3, b)), schedule(a, (4, d)),
                               schedule(a, (1, b), (0, d)), schedule(a, (4, b), (3, c))]):
        yield scan(f"retry-first-{i}", "migration", [first, d], (3, 1, 4), log=log)
    second = schedule(b, (1, c), (2, d))
    yield scan("retry-middle", "migration", [a, second, d], (2, 4, 2), log=log)
    yield scan("retry-third-attempt", "migration", [schedule(a, (0, b), (0, c)), d], (1, 4), log=log)
    yield scan("restart-new-map", "restart", [a, d, b, c], (1, 1, 2, 1), "a", "ivy", log)
    # Reading the second span would hit a scheduled move. The first decides the page.
    small = routed(log, 2, 4, width=4)
    yield scan("future-route-not-needed", "sparse", [schedule(small, (2, d)), d], (1, 8), log=log)
    for i in range(12):
        trace = generated(SEED + 1000 + i)
        events = trace["journal"]
        frames = [routed(events, (i + t) % 4, safe, width=1 + (t * 3 + i) % 8,
                         floor=min(7, 1 + 2 * t), space="curlew") for t, safe in enumerate([7, 9, 12, 12])]
        frames[0] = schedule(frames[0], (i % 3, frames[1]), ((i + 1) % 4, frames[2]))
        yield scan(f"reroute-seed-{SEED + 1000 + i}", "random", frames, (1, 4, 2),
                   trace["start"], trace["stop"], events)


def traces():
    yield from points()
    yield from versions()
    yield from moving()
    yield from sparse()
    yield from repartition()
    for i in range(48):
        yield generated(SEED + i)
