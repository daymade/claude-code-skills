# Google Testing Standards Reference

Apply AAA test structure, isolation and coverage planning. Use the target
project's approved policy for release decisions; do not treat the illustrative
planning values below as universal requirements or attributed Google thresholds.

---

## AAA Pattern (Arrange-Act-Assert)

Every test should follow this structure:

### 1. Arrange (Setup)
```markdown
**Prerequisites**:
- System in known state
- Test data prepared
- Dependencies mocked/configured
```

### 2. Act (Execute)
```markdown
**Test Steps**:
1. Perform action
2. Trigger behavior
3. Execute operation
```

### 3. Assert (Verify)
```markdown
**Expected Result**:
✅ Verification criteria
✅ Observable outcomes
✅ System state validation
```

---

## Test Case Design Principles

### 1. Test Case ID Convention
```
TC-[CATEGORY]-[NUMBER]

Examples:
- TC-CLI-001 (CLI tests)
- TC-WEB-042 (Web tests)
- TC-API-103 (API tests)
- TC-SEC-007 (Security tests)
```

### 2. Priority Classification

**P0 (Blocker)** - Must fix before release
- Prevents core functionality
- Security vulnerabilities (SQL injection, XSS)
- Data corruption/loss
- System crashes

**P1 (Critical)** - Fix within 2 weeks
- Major feature broken with workaround
- Significant UX degradation
- Performance issues

**P2 (High)** - Fix within 4 weeks
- Minor feature issues
- Edge cases
- Non-critical bugs

**P3 (Medium)** - Fix when possible
- Cosmetic issues
- Rare edge cases
- Nice-to-have improvements

**P4 (Low)** - Optional
- Documentation typos
- Minor UI alignment

### 3. Test Types

**Unit Tests**:
- Test individual functions/methods
- No external dependencies
- Fast execution (<100ms)
- Select coverage using [coverage planning](#coverage-planning).

**Integration Tests**:
- Test component interactions
- Real dependencies (database, APIs)
- Moderate execution time
- Coverage: Critical user journeys

**E2E Tests**:
- Test complete user workflows
- Real browser/environment
- Slow execution
- Coverage: Happy paths + critical failures

**Security Tests**:
- OWASP Top 10 coverage
- Input validation
- Authentication/authorization
- Data protection

---

## Coverage Planning

For a shared interface or admission change, inventory its affected real consumers
and test doubles before selecting regressions. Exercise the real integration
boundaries as well as focused units; a mock accepting a new call does not show
that a production consumer preserves the contract. Reuse checks already green
on unchanged inputs; broaden only for a new change, failure or unresolved axis.

Treat the following values as illustrative planning examples. Adopt or replace
them through the target project's test strategy; keep the accepted values there
rather than copying them into reports or prompts. Passing a coverage target does
not establish that the assertions detect the required failure.

### Illustrative Code Coverage Targets
- ✅ **Statements**: ≥80%
- ✅ **Branches**: ≥75%
- ✅ **Functions**: ≥85%
- ✅ **Lines**: ≥80%

### Illustrative Test Distribution
- Unit Tests: 70%
- Integration Tests: 20%
- E2E Tests: 10%

---

## Test Isolation

Do not use production data in tests.

Use the repository's CI-pinned test environment and declared development
dependencies. A minimal production runtime missing a test-only client is not an
assertion failure; run that test in its intended environment rather than adding
development packages to a shared production service.

Update stale fixtures to the actual interface and success-result contract. A
unit fixture may isolate a gate when it already substitutes that boundary, but
retain a separate real integration consumer that exercises the gate. Do not
weaken production validation or replace the integration gate with a permissive
mock to restore a green suite. For operation-local configuration snapshots,
use [file persistence](file-persistence-cli-acceptance.md) for within-call,
next-call and exceptional-exit cases.

### Prove the negative fixture changed the target

When a rejection test corrupts a digest, version or required field, derive the bad
value from the current healthy fixture's selected field. Assert that the field
exists with its required healthy type/value, that exactly the intended target was
changed, and that the serialized value consumed by the production reader differs.
A replacement tied to a retired hash prefix can silently change nothing; a test
that then stays green has not exercised rejection.

For example, for a nonempty hexadecimal digest, change its first character to a
different valid hexadecimal character and assert the before/after values differ.
Retain the original healthy bytes as a separate control. Run both through the same
actual validator/consumer and require healthy acceptance plus the specified bad
input failure. Calibrate the test against the original faulty implementation, or
an isolated version with that specific check removed: the regression must detect
that defect while the healthy control still passes. Treat a mutation precondition
failure as a broken fixture, not as successful rejection by the product. Missing,
null and empty fields are separate negative cases when the contract distinguishes
them; do not disguise them as a digest mismatch.

### Mandatory Principles

1. **No Shared State**
   ```typescript
   ❌ BAD: Tests share global variables
   ✅ GOOD: Each test has independent data
   ```

2. **Fresh Data Per Test**
   ```typescript
   beforeEach(() => {
     database.seed(freshData);
   });
   ```

3. **Cleanup After Tests**
   ```typescript
   afterEach(() => {
     database.cleanup();
     mockServer.reset();
   });
   ```

### Parallel Test Fixtures and Concurrency Safety

When parallelizing test suites or caching heavy fixtures across tests:

1. **Use kernel-managed locks for concurrent test stubs.** When multiple parallel test processes append to a shared stub log, do not use a shell `mkdir` spinlock (a sibling terminated by `SIGTERM`/`SIGKILL` leaves the lock directory orphaned and deadlocks subsequent stubs) and do not assume a single shell `printf >>` write is atomic under contention. Guard logging when the log path is unset and acquire a kernel-released advisory lock directly on the log file — for example, `( flock 9; printf '%s\n' "$block" >&9 ) 9>>"$STUB_LOG"` on Linux or `lockf -k "$STUB_LOG" sh -c 'printf "%s\n" "$1" >> "$2"' _ "$block" "$STUB_LOG"` on macOS — so abrupt termination never leaves a stale lock.
2. **Separate signal-readiness synchronization from orphan-group supervision.** Under multi-worker CPU contention, tight wall-clock deadlines can expire before a spawned child installs its signal handler or writes its PID file. When testing that a live child/grandchild ignores `SIGTERM` until `SIGKILL`, wait for an atomic ready-marker written after `SIG_IGN` registration before starting the supervision deadline. Conversely, when testing that a supervisor cleans up a surviving grandchild after the parent exits naturally, attach supervision before the parent exits (waiting for grandchild readiness first can let the parent exit into a zombie and fail `os.getpgid` with `ESRCH`) and give the child comfortable natural startup headroom.
3. **Protect in-process cached fixture templates (`@cache` + `shutil.copytree`).** When cloning an immutable template directory (such as an initialized Git repo or release tree) into each test's temp directory, access class constants through the defining class name rather than `self` so non-inheriting suites that reuse `setUp = Base.setUp` do not raise `AttributeError`, and detect class/instance monkeypatches on CLI or command hooks so patched tests fall back to live initialization instead of cloning stale template state.
4. **Add fail-closed guards for split test modules and preserve cryptographic invariants.** When splitting a large module's `TestCase` subclasses across parallel execution buckets, add a reflection-based guard test that fails if any `TestCase` subclass in the module is omitted from the bucket list. When removing repeated password-hashing overhead from `setUp()`, precompute a valid module-level hash at a production-compliant cost (matching the production validator's minimum bcrypt rounds) rather than lowering rounds below the production invariant.

---

## Fail-Fast Validation

### Critical Security Pattern

```typescript
// ❌ BAD: Fallback to mock data
if (error) {
  return getMockData(); // WRONG - hides issues
}

// ✅ GOOD: Fail immediately
if (error || !data) {
  throw new Error(error?.message || 'Operation failed');
}
```

### Input Validation
```typescript
// Validate BEFORE any operations
function processSkillName(input: string): void {
  // Security checks first
  if (input.includes('..')) {
    throw new ValidationError('Path traversal detected');
  }

  if (input.startsWith('/')) {
    throw new ValidationError('Absolute paths not allowed');
  }

  // Then business logic
  return performOperation(input);
}
```

---

## Test Documentation Standards

### Test Case Template
```markdown
### TC-XXX-YYY: Descriptive Title

**Priority**: P0/P1/P2/P3/P4
**Type**: Unit/Integration/E2E/Security
**Estimated Time**: X minutes

**Prerequisites**:
- Specific, verifiable conditions

**Test Steps**:
1. Exact command or action
2. Specific input data
3. Verification step

**Expected Result**:
✅ Measurable outcome
✅ Specific verification criteria

**Pass/Fail Criteria**:
- ✅ PASS: All verification steps succeed
- ❌ FAIL: Any error or deviation

**Potential Bugs**:
- Known edge cases
- Security concerns
```

---

## Quality Gates

### Release Criteria

The QA engineer or executing agent must read the target project's authoritative
release policy before giving go/no-go. Bind each required user journey to its
test specification and observed result; use the bug log for actual severity and
the appropriate coverage/security evidence for those claims. Preserve approved
SLOs, exceptions and optional-failure tolerances instead of imposing this Skill's
own thresholds. If the policy or a required observation is unavailable, report
acceptance as unresolved; continue independent authorized work.

Decide required journeys individually. An aggregate pass rate, completed test
count, coverage score or green metrics report cannot override a failed required
journey. Do not declare optional or explicitly excepted failures release blockers
when the approved policy permits them. Retain the policy's decision owner for
unresolved exceptions; do not invent approval.

Treat the bundled metrics CLI as a report. Read its
[implementation](../scripts/calculate_metrics.py) for its built-in checks;
do not copy those values into another release table or treat exit 0 as approval.
Keep missing results unknown, rather than counting them as successful execution.

For a synthetic control, supply a project policy requiring first-use success
while allowing a cosmetic failure. A failed first-use case must prevent a pass
even when all other tests pass. With first-use passing and only that permitted
cosmetic failure, the same policy may pass; with first-use unobserved, acceptance
remains unresolved. Calibrate the decision against these distinct outcomes.

### Daily Checkpoints

**Morning Standup**:
- Yesterday's progress
- Today's plan
- Blockers

**End-of-Day**:
- Tests executed
- Pass rate
- Bugs filed
- Tomorrow's plan

### Weekly Review

**Friday Report**:
- Week summary
- Baseline comparison
- Quality gates status
- Next week plan

---

**References**:
- [Google Testing Blog](https://testing.googleblog.com/)
- [Google SWE Book - Testing](https://abseil.io/resources/swe-book)
- [Test Pyramid Concept](https://martinfowler.com/bliki/TestPyramid.html)
