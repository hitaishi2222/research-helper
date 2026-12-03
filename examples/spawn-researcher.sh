#!/bin/sh
# spawn-researcher.sh — hand ONE approved PLAN.md step to a fresh Researcher agent.
#
# Fill the <angle-bracket> values, then run it from the project root. `rh spawn`
# appends the role contract (owned artifacts, board tasks, model, skills) and opens
# the agent with the command written in .rh/env.json.
set -eu

ROOT="${RH_ROOT:-$(pwd)}"
STEP="<S07>"                        # plan step id (PLAN.md / `rh tasks`)
TASK="<one-line action>"            # what this agent must do right now
DELIVERABLE="<results/S07.csv>"     # where the evidence lands
VERIFY='<verify command from PLAN.md>'

echo "project: $ROOT"
if [ ! -f "$ROOT/.rh/env.json" ]; then
  echo "✗ no .rh/env.json in $ROOT — verify the path before opening an agent" >&2
  exit 1
fi

rh --root "$ROOT" spawn researcher \
  "PLAN.md step $STEP: $TASK. Deliverable: $DELIVERABLE. Verify: $VERIFY."

echo "→ record the spawn name in STATUS.md and close it when the step is verified (rule 13)"
