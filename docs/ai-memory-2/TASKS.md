# AI-Memory 2.0 durable checklist

A checkmark means the narrowly named result has recorded evidence. It does not
mean its phase is complete or that deployment is authorized. Update the same
item when a later operator verifies a gate; do not replace a pending status
with a plan. Use the [handoff template](HANDOFF.md) for blockers or continuation.

## Phase gates

- [x] Publish the tested first checkpoint on a separate review branch (`04f1541`).
- [x] Produce a staging runbook, handoff template and durable task list. See [deployment](DEPLOYMENT.md) and [handoff](HANDOFF.md).

### 0. Baseline

- [x] Map current capabilities and run scoped synthetic retrieval. [Capability matrix](CAPABILITY_MATRIX.md), [benchmarks](BENCHMARKS.md)
- [ ] Collect larger authorized held-out measures and target-host baseline. Freeze fixture and thresholds; record representative latency and resource usage.

### 1. Context

- [x] Verify opt-in `settled_first` and unchanged default response. [Implementation status](IMPLEMENTATION_STATUS.md)
- [ ] Establish task budgets, index conventions and rules/authority contract. Verify priority, reference completeness, scope isolation, and advisory treatment of retrieved content.
- [x] Review the briefing and slot visibility contracts. See [compatibility findings](CONFLICTS.md).
- [ ] Verify context visibility compatibility. Compare default/opt-in response shape and ensure no private or wrong-scope records appear in either path.

### 2. Retrieval

- [x] Record frozen lexical comparison. [Benchmark results](BENCHMARKS.md#wider-frozen-lexical-evaluation); not a new ranker or cache.
- [ ] Qualify retrieval or caching changes, if proposed. Compare with baseline; test negative queries, invalidation, and no cross-scope leakage.

### 3. Handoff

- [x] Verify concurrent owner-claim race, wrong-owner denial and retry locally. [Native smoke](IMPLEMENTATION_STATUS.md#native-handoff-smoke)
- [ ] Qualify cross-harness continuation and broader recovery. Exercise clean handoff, abrupt exit, stale notes, and denied access.

### 4. Sync

- [x] Verify native offline suite and real hook router replay in process. [Sync acceptance evidence](SYNC_PROTOCOL.md#acceptance-gates)
- [x] Review durable replay contract and write the [validation plan](REPLAY_VALIDATION.md).
- [ ] Verify lost ACK after commit across restart and multiple clients. Add reordered, revoked, and conflicting replay; verify one persisted effect without scope bleed.

### 5. Reflection

- [x] Document a proposal-only evidence gate. [Reflection design](REFLECTION.md); implementation not implied.
- [ ] Validate promotion policy and evidence before any automation. Keep proposal-only; test rejection, provenance and isolation with reviewed fixture.

### 6. Reliability

- [x] Rehearse isolated same-version backup and restore. [Recovery rehearsal](ROLLBACK.md#isolated-rehearsal)
- [ ] Meet target-host reliability and recovery budgets. Measure load and recovery; rehearse intended rollback version and reconcile post-snapshot writes.

### 7. Rollout

- [ ] Verify candidate on isolated staging, including restart, access control and persistence. [Deployment runbook](DEPLOYMENT.md); no production authorization implied.
- [ ] Obtain approval, run limited pilot, verify rollback and production outcome. Production is not deployed or migrated. Link approved change and sanitized evidence before closing.

## Definition of done

- A gate closes only when the acceptance outcome matches the named scope and
  includes a reproducible command or operator procedure, exact candidate,
  expected versus observed result, and a durable evidence link.
- Report failed or skipped checks and required follow-ups explicitly.
  Local fixtures or mocks cannot close staging or production gates.
- A release closes only with owner approval, documented monitoring and
  rollback readiness, successful staged and production verification, and a
  [handoff](HANDOFF.md) for any remaining non-release work.

**Next:** Run the local candidate checks, provision isolated staging, then
exercise lost-ACK/restart and authorization cases before any pilot. Run the
held-out measurement independently; do not enable a new default on the basis
of the synthetic baseline.
