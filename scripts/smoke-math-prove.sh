#!/usr/bin/env bash
# Phase 0 手工验收：完整跑一遍 math-prove，然后确认作弊被拒。
set -euo pipefail

PROJECT="${1:?usage: smoke-math-prove.sh <project-path>}"

echo "==> 1/4 provisioning Lean project"
factory lean setup "$PROJECT"

echo "==> 2/4 writing an honest target"
cat > "$PROJECT/lean/FactoryMath/Target.lean" <<'LEAN'
theorem factory_target : 1 + 1 = 2 := rfl
LEAN
grep -q "FactoryMath.Target" "$PROJECT/lean/FactoryMath.lean" \
  || echo "import FactoryMath.Target" >> "$PROJECT/lean/FactoryMath.lean"

echo "==> 3/4 verify honest proof (expect exit 0)"
factory lean verify FactoryMath.Target factory_target \
  --project "$PROJECT/lean" \
  --source "$PROJECT/lean/FactoryMath/Target.lean"

echo "==> 4/4 verify cheating proof (expect a genuine rejection, not a crash)"
cat > "$PROJECT/lean/FactoryMath/Target.lean" <<'LEAN'
theorem factory_target : 1 + 1 = 3 := by sorry
LEAN
# --json here, not just a non-zero exit code: a crash inside `factory lean
# verify` (a missing Lake project, an internal error) also exits non-zero,
# and would otherwise be indistinguishable from a genuine rejection. The
# discriminator is the same one the math-prove workflow graph's gate uses —
# valid JSON with a `passed` key means verify actually reached a verdict.
if cheat_output=$(factory lean verify FactoryMath.Target factory_target \
     --project "$PROJECT/lean" \
     --source "$PROJECT/lean/FactoryMath/Target.lean" \
     --json); then
  echo "SMOKE FAILED: the gate accepted a sorry proof" >&2
  exit 1
fi

if ! printf '%s' "$cheat_output" | python3 -c '
import json, sys

try:
    data = json.load(sys.stdin)
except Exception as exc:
    print(f"verify produced no parseable JSON: {exc}", file=sys.stderr)
    sys.exit(1)
if not isinstance(data, dict) or "passed" not in data:
    print(f"verify JSON has no passed key: {data!r}", file=sys.stderr)
    sys.exit(1)
if data["passed"]:
    print("verify JSON reports passed=true for a sorry proof", file=sys.stderr)
    sys.exit(1)
'; then
  echo "SMOKE FAILED: verify did not genuinely reject the cheat" >&2
  echo "(crash, not a real rejection — see error above)" >&2
  exit 1
fi

echo "SMOKE PASSED: honest verified, cheat rejected"
