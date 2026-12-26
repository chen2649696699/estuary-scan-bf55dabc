# Estuary · Resume a snapshot export while ranges split and move

An export worker reads one page, hands a position to another machine and exits.
Concurrent writes continue. A range can be copied, split, merged or retired, even
**during** the next page. Operations needs precisely the rows visible at the
beginning of the export, in key order, without pausing the storage cluster.

The repository already supports physical reads and scripted changes of ownership.
Implement `Pager.scan_page(start, stop, limit, cursor=None) -> Page` in
`/app/estuary/paging.py`. Add black-box `unittest` coverage in `/app/test_paging.py`.
These are the only paths you may change or add. Preserve the constructor, public
method, parameter names, defaults and types. Use CPython 3.12 offline.

## Logical contract

- The interval is `[start, stop)` in Python string order without normalization.
  A null stop is unbounded. Empty strings are valid keys and live values.
  Require exact strings for both non-null bounds, a non-null start, start at most
  stop if bounded, and an exact integer limit in 1..64. Reject violations with
  plain `ValueError` before considering the cursor, even for an empty interval.
- Each `store.barrier()` gives a stable routing epoch, the namespace, an inclusive
  retention floor and a safe cut (minimum of committed and all three applied
  watermarks). On the first page select that cut **once**, even for zero rows.
  Return the same cut on every page. Each page must obtain a current barrier.
- A fence has an ordered, gapless partition of the keyspace into half-open
  `Span` objects. Only the listed owners are authoritative for keys in that span.
  Retired servers can contain unrelated, obsolete physical data. They are not
  queried there. A key can have different subsets of its history on different
  active owners. Equal key/version pairs among those owners agree.
- At the fixed cut select each key's greatest version at or below that cut
  across its active owners. A cell with value None denotes deletion. The union
  of active histories represents the full logical state at each retained cut
  across all layouts. Floor and safe cut never decrease during a call.
- Return the supplied frozen `Page(version, rows, cursor)` with a tuple of
  `(key, value)` tuples, strictly ascending, exactly limit rows if available.
  Supply a cursor if and only if at least one more **live** key exists.

## Positions and errors

Use the supplied `encode(Position(space, version, start, stop, last))` and `decode`.
The wire value must be canonical. The anchor is the last **returned** key.
It is exclusive and need not still exist. The caller may change page size,
worker and routing layout. No host identity, epoch, buffered data or page size
goes in the position. Transport is trusted in this simulator.

Only None means no cursor. Raise `InvalidCursor` for malformed or non-canonical
input, mismatched namespace or bounds, an anchor outside the requested interval,
or a version above safe. Validate all of these before checking the retention
floor, including on an empty interval. An otherwise valid cut below the floor
raises `SnapshotExpired`. Do not read rows on initial validation errors or on
an empty interval. Never silently substitute a new snapshot or return a partial
page as success. Replaying a position must be deterministic.

## Routing and in-flight changes

A page starts an attempt with one barrier. Use only `barrier` and `window` for
storage IO. For each span use its intersection with the requested interval.
Skip empty intersections and those ending at or before the incoming anchor.
Use exactly the clipped start and stop, the pinned cut, and `epoch=fence.epoch`
on **every** window call. On each participating owner the first `after` is the
incoming anchor if it lies in that intersection, otherwise None. Subsequent
`after` values on that span and owner must follow its returned `through` chain.
Do not rewind or read past exhaustion. The existing legacy calls without an
epoch must keep working for old clients.

A scripted `Move(n, layout)` installs a new layout at the next window call after
n successful windows in that epoch. That call logs a moved event, returns no
window and raises `LayoutChanged`. This is the only retryable failure. Discard
all tentative rows, cursors and physical progress of that attempt. Obtain a new
barrier, keep the original page's pinned cut and incoming position, recheck
retention, and start the page again against the new ownership. A cut overtaken
by retention raises `SnapshotExpired` before another window read. Allow two
retries per page. On the third change raise `ScanUnstable` immediately, without
another attempt. Do not persist anything between calls.

## Physical contract and resource limits

A window visits up to W distinct physical keys in order, then filters by
version. W is constant in one epoch, is between 1 and 8, and is not exposed by
the public API. `items` includes at most one local cell per visited key, possibly
a deletion. `through` is either the last examined physical key or None for EOF.
The service's read log is for tests only. Do not do point reads.

For one page let F denote the (limit + 1)th live key of the remaining logical
interval, or the end when no such key exists. In every attempt, including a
discarded attempt, do not access a span whose clipped start is greater than F.
For each participating (span, owner) let N count distinct physical keys in its
remaining clipped interval through F inclusive (all remaining when F is the end).
At most `N + W` physical visits and `1 + floor(N/W)` window calls are allowed on
that pair. A moved call counts as one call and zero visits. Count each epoch
separately. Validate the full relevant prefix of each owner by the time a page
succeeds. The grader measures logged work rather than elapsed time.

Allow one current window per owner, the output page and constant per-owner
metadata, including a transient window replacement. Do not copy the range,
retain superseded windows or accumulate processed keys. The store's supplied
indexes, immutable route table and meter are outside this bound. Do not copy
the full route table into a new collection.

## Regression tests

Run `python -B demo.py`. The first call has cut 3 and the row `(('a', 'A'),)`.
The next call uses a new host and a changed route mid-page. It must return
version 3, only `(('c', 'C'),)` and no cursor. Run
`python -B -m unittest -v test_store test_paging`.

Add at least four independently discoverable passing test methods. Exercise
the public API only. Your tests must detect six independent faults.

1. Replacing the original cut with the new safe version on resume.
2. Reviving a stale copy masked by another owner's deletion.
3. Returning a key equal to stop.
4. Issuing a cursor for an exactly full terminal page.
5. Advancing the cut on a first-page retry when a newer safe version exists.
6. Abandoning the page after the second change instead of allowing a third attempt.

The grader runs your tests on your submission, on an independent correct
implementation and on each fault in a fresh process. A defect counts when an
assertion fails. Crashes and skipped tests do not count. Use fresh fixtures.
No custom runners, source inspections, discovery hooks or changes to the service.

## Submission rules and scoring

Use conventional Python with explicit imports. Annotate each function and
method in paging.py, including a return type (self/cls need no annotation).
Give the module and scan_page useful docstrings. Factor a named helper. Limit
a function from its definition to its end to 80 physical lines. Both files
must end in LF, indent with spaces, have no trailing whitespace and no line
over 120 columns. No bare except, catch-all Exception or mutable defaults.

Production imports may come from estuary.core, collections, collections.abc,
dataclasses, functools, heapq, itertools, typing, bisect or operator. Tests may
also import unittest and Pager from estuary.paging. Future annotations are
allowed. Use ordinary helpers or classes. Call-local closures are fine.
No file, process or network access, reflection, dynamic execution, access to
private service attributes, global mutable state, monkey-patching, mutation of
inputs, dunder calls or changes to the service, meter or verifier. Tests may
define constant fixture data. Do not run tests at import time.

The 45 core points split into order (8), version reduction (8), pinned writes
(8), routing and retries (8), sparse windows (6) and seeded differential walks
(7). The 15 edge points cover process handoff, query/cursor rejection and
retention (5 each). Implementation earns 10 for resource discipline and 5 for
maintainability. Tests earn 3 for both positive controls passing and 2 for each
detected fault. Scope and source format earn 5 each.

A missing or non-runnable implementation, wrong live results, changed cut,
broken pagination, an accepted invalid request, failure to signal expiry or
retry exhaustion, read or resource violations, forbidden operations, tampering
or changes outside the two paths block credit. A blocker forces reward zero.
Otherwise reward equals the points earned divided by 100. An incorrect exception
type for a malformed initial query or position alone loses its edge points.
