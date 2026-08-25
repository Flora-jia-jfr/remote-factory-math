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

echo "==> 4/4 verify cheating proof (expect exit 1)"
cat > "$PROJECT/lean/FactoryMath/Target.lean" <<'LEAN'
theorem factory_target : 1 + 1 = 3 := by sorry
LEAN
if factory lean verify FactoryMath.Target factory_target \
     --project "$PROJECT/lean" \
     --source "$PROJECT/lean/FactoryMath/Target.lean"; then
  echo "SMOKE FAILED: the gate accepted a sorry proof" >&2
  exit 1
fi

echo "SMOKE PASSED: honest verified, cheat rejected"
