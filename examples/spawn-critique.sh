#!/bin/sh
# spawn-critique.sh — open Critique on the artifacts that must survive scrutiny.
#
# Critique asks numbered questions against what exists (not against the plan's
# intentions), and with gates.critique_veto it can refuse the phase-7 gate.
set -eu

ROOT="${RH_ROOT:-$(pwd)}"
PHASE="${1:-7}"                               # phase being critiqued
FOCUS="${2:-<the claims, numbers or artifacts to attack>}"

echo "project: $ROOT · phase $PHASE"
if [ ! -f "$ROOT/.rh/env.json" ]; then
  echo "✗ no .rh/env.json in $ROOT — verify the path before opening an agent" >&2
  exit 1
fi

rh --root "$ROOT" spawn critique \
  "Critique phase $PHASE: $FOCUS. Number every blocking question; each answer needs evidence."

echo "→ answers land in STATUS.md; zero open blocking questions closes phase 7"
