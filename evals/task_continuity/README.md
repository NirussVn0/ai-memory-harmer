# Offline task continuity evaluation

This standard-library Python 3.10+ prototype restores one complete verified
snapshot for one explicitly identified (owner, scope, task). A snapshot
contains a build identifier, a complete list of unresolved flags, and one
concrete proposed next step bound to its revision. It produces text only.
It does not run actions, change task state, integrate with production, or
treat its proposed action as authorized.

The caller must already have authenticated the viewer, enforced access
control, verified checkpoint provenance, and supplied well-typed records. It must also provide a fresh authoritative
head (exact task IDs, revision, content token) from an independently
authenticated source, **not** derived from the retained history. The
prototype uses a SHA-256 token over a versioned, deterministic representation
of the task key and complete head snapshot. The token identifies content; it
does not authenticate the provider or show that the authority itself is current.
The `verified` bit represents that upstream attestation; it is not derived
from notes and does not verify a build or authenticate an owner. Full
snapshots are authoritative, so intentionally resolved flags can be dropped
by the verified writer in the next revision. The prototype requires
complete retained history from revision 1. A gap, fork, invalid verified
checkpoint, or absence of a verified record requests human review and does
not return an actionable checkpoint. Exact duplicate deliveries are
harmless. A contiguous but truncated history, an unrecognized authority,
or a head at the right revision with different content also requests human
review without proposing the stale action. Drafts and other task/owner/scope IDs are not eligible.

From repo root:

```sh
python3 -B -m unittest discover -s evals/task_continuity -v
```

In the frozen synthetic delayed-delivery scenario, both approaches receive
three exact-scope records: revision 1, revision 2, and a later delivery of
revision 1. Expected restored build is build-b, expected unresolved flag
is "Migration timing unverified.", and expected next step is to measure
the migration on a disposable database. The naive latest-received
comparator matches none of those three fields; structured continuity
matches all three for every permutation of input order. This is one
illustration of stale replay, not an estimate of typical accuracy, scale,
or latency. The tests also cover verified divergence, draft records,
missing history, and exact scope isolation.

A second synthetic case withholds the authoritative revision 3 while
retaining contiguous revisions 1 and 2. The recency comparator proposes
a stale action; structured continuity refuses to propose one until the
matching revision 3 arrives. Same-revision but different build, flags,
or action text is also rejected. These are offline fixtures, not a live
authenticated head service or evidence about concurrent updates.
