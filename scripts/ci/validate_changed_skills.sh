#!/usr/bin/env bash
# validate_changed_skills.sh — run quick_validate on the skills this change touches.
#
# WHY ONLY THE TOUCHED ONES, AND WHY A RATCHET:
#   Two skills on main do not pass quick_validate today (one references files that are
#   deliberately gitignored, one has a stray frontmatter key). Gating the whole repo would
#   therefore fail every pull request for reasons its author did not cause — the fastest
#   way to teach people that a red check means nothing.
#
#   So this compares against the base: a skill is only reported as broken when it passed
#   BEFORE the change and fails after. Pre-existing breakage is printed as a known issue
#   and does not fail the run. That makes the check self-maintaining — no allow-list to go
#   stale — and it still blocks any newly introduced breakage.
#
# Run locally: scripts/ci/validate_changed_skills.sh [base-ref]     # base defaults to origin/main
# CI supplies --exact-base <commit> or --all if the event diff is unavailable.

set -uo pipefail

cd "$(dirname "$0")/../.." || exit 1

VALIDATOR="daymade-skill/skill-creator/scripts/quick_validate.py"

[ -f "$VALIDATOR" ] || { echo "FAIL: validator missing at $VALIDATOR"; exit 1; }

case "${1:-}" in
  --all)
    BASE=""
    BASE_REF=""
    ;;
  --exact-base)
    BASE_REF="${2:-}"
    if [[ ! "$BASE_REF" =~ ^[0-9a-f]{40}$ ]] || ! git cat-file -e "${BASE_REF}^{commit}"; then
      echo "FAIL: exact comparison requires an available base commit" >&2
      exit 1
    fi
    BASE="$BASE_REF"
    ;;
  *)
    BASE_REF="${1:-origin/main}"
    BASE="$(git merge-base "$BASE_REF" HEAD)" || { echo "FAIL: no merge base with $BASE_REF"; exit 1; }
    ;;
esac

# PREFLIGHT — prove the validator can actually run before trusting a single verdict.
#
# quick_validate exits 0 (valid), 1 (invalid), or 2 (it could not run at all, e.g. PyYAML
# missing). Without this check a missing dependency makes every skill fail identically, so
# the ratchet below sees "fails now, failed at base too", files every genuine regression as
# pre-existing, and exits 0. That is a gate reporting success exactly when it is broken —
# worse than no gate, because the green tick is now evidence of nothing. Caught by a test
# where a deliberately broken skill sailed through.
if ! python3 -c 'import yaml' >/dev/null 2>&1; then
  echo "FAIL: quick_validate needs PyYAML and it is not importable here."
  echo "      Install it (pip install pyyaml) — refusing to report a verdict the validator"
  echo "      cannot actually produce."
  exit 1
fi

# Walk up from each tracked entry or changed file to its nearest skill.
skill_dirs() {
  while IFS= read -r -d '' path; do
    while [[ "$path" == */* ]]; do
      path="${path%/*}"
      if [ -f "$path/SKILL.md" ]; then
        printf '%s\n' "$path"
        break
      fi
    done
  done | sort -u
}

if [ -n "$BASE" ]; then
  skills="$(git diff --no-renames --name-only -z "$BASE" HEAD -- | skill_dirs)" || exit 1
else
  echo "Validating all skill directories because no event baseline was verified."
  skills="$(git ls-files -z -- ':(glob)**/SKILL.md' | skill_dirs)" || exit 1
  if [ -z "$skills" ]; then
    echo "FAIL: full validation found no tracked skills" >&2
    exit 1
  fi
fi

if [ -z "$skills" ]; then
  # This OK must say WHAT IT LOOKED AT, for the same reason as the PREFLIGHT above: the
  # walk reads the COMMITTED diff ($BASE..HEAD), so staged-but-uncommitted edits are
  # invisible to it. "you genuinely touched no skill" and "you touched three skills and have
  # not committed them yet" then print the identical green line.
  #
  # Measured 2026-08-30: run locally right after `git add` on a change that edited three
  # skills, this printed "OK: this change touches no skill directory". Read as a pass, it
  # certifies work the run never examined.
  #
  # Deliberately NOT a failure for "zero touched skills" alone: on CI, and for any
  # genuinely skill-free commit, zero is the correct and common answer — failing there
  # would kill healthy input and teach people to skip the check.
  #
  # WHY the 2026-09-21 addition IS a failure: the note above named the vacuous case but
  # left it exit 0, and on 2026-09-20 that green was read as a verdict — a run that
  # examined 0 files was reported as "OK: 3 touched skill(s) validated" after the commit,
  # and before the commit as a bare "OK" while three SKILL.md files sat uncommitted.
  # So: fail only when the change touches a skill directory AND that edit is still
  # uncommitted — the one state where this OK certifies nothing. A genuinely skill-free
  # commit stays green, as does an uncommitted edit outside any skill.
  #
  # Reuses the same "walk up to the directory owning a SKILL.md" walk as above rather
  # than matching path fragments: a first attempt used a grep for `scripts/`, which
  # matched this very checker (it lives in scripts/ci/) and failed on a clean tree —
  # the same "my instrument matched my own text" defect twice in one session.
  examined="$(git diff --no-renames --name-only "$BASE" HEAD -- | wc -l | tr -d ' ')" || exit 1
  uncommitted_skills="$(
    git status --porcelain | awk '{print $NF}' | while IFS= read -r path; do
      dir="$(dirname "$path")"
      while [ "$dir" != "." ] && [ "$dir" != "/" ]; do
        [ -f "$dir/SKILL.md" ] && { echo "$dir"; break; }
        dir="$(dirname "$dir")"
      done
    done | sort -u
  )"
  if [ -n "$uncommitted_skills" ]; then
    echo "FAIL: skill files are edited but not committed, so this run examined $examined committed file(s) and cannot validate them:" >&2
    echo "$uncommitted_skills" | sed 's/^/         /' >&2
    echo "       Commit them and re-run. (An uncommitted change outside any skill is fine and stays green.)" >&2
    echo "       Rule: ~/.claude/references/evidence-discipline.md §四 — a newly written" >&2
    echo "       checker's first green run is not evidence of anything; name what it examined." >&2
    exit 1
  fi
  echo "OK: this change touches no skill directory"
  echo "    scope: the committed diff $BASE..HEAD ($examined file(s) examined)"
  uncommitted="$(git status --porcelain | wc -l | tr -d ' ')"
  if [ "$uncommitted" != "0" ]; then
    echo "    NOTE: $uncommitted uncommitted path(s) were NOT examined. If your skill edits are"
    echo "          still staged or unstaged, this OK says nothing about them — commit and re-run."
  fi
  exit 0
fi

# Returns 0 = valid, 1 = invalid. Any other code means the validator itself failed, which
# must never be silently read as "invalid" — that is what turns a broken instrument into a
# confident verdict.
validate() {
  python3 "$VALIDATOR" "$1" >/dev/null 2>&1
  local code=$?
  case "$code" in
    0|1) return "$code" ;;
    *)
      echo "FAIL: validator exited $code on '$1' — it could not run, so no verdict is possible."
      exit 1
      ;;
  esac
}

workdir="$(mktemp -d)"
trap 'rm -rf "$workdir"' EXIT

regressions=0
preexisting=0
checked=0

while IFS= read -r skill; do
  [ -n "$skill" ] || continue
  checked=$((checked + 1))

  if validate "$skill"; then
    echo "  ok        $skill"
    continue
  fi

  # It fails now. Did it also fail at the base? Then it is not this change's doing.
  base_copy="$workdir/$(echo "$skill" | tr '/' '_')"
  mkdir -p "$base_copy"
  if [ -n "$BASE" ] \
     && git archive "$BASE" "$skill" 2>/dev/null | tar -x -C "$base_copy" 2>/dev/null \
     && [ -f "$base_copy/$skill/SKILL.md" ] \
     && ! validate "$base_copy/$skill"; then
    echo "  known     $skill (already failing on $BASE_REF — not caused by this change)"
    preexisting=$((preexisting + 1))
    continue
  fi

  echo "  BROKEN    $skill"
  python3 "$VALIDATOR" "$skill" 2>&1 | sed 's/^/              /'
  regressions=$((regressions + 1))
done <<EOF
$skills
EOF

echo
if [ "$regressions" -gt 0 ]; then
  echo "FAIL: $regressions of $checked skill(s) failed validation"
  exit 1
fi

echo "OK: $checked skill(s) validated ($preexisting pre-existing issue(s) carried, not introduced here)"
