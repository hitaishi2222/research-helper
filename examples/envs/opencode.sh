#!/bin/sh
# opencode (OpenCode CLI, same background server as the desktop app) — copy-paste
# ENV snippet. NOT executed by rh; the Orchestrator edits it with the user.
# The opencode-specific flags live ONLY here, in .rh/env.json, and in
# src/rh/harnesses.json (the init start template) — rh never hardcodes them.
#
# OpenCode has no --append-system-prompt flag, so the role file is inlined with
# {agent_file_contents}. The CLI shares its background service with the OpenCode
# desktop app: sessions started here appear in the app's session list too.
set -eu
PROVIDER="${RH_PROVIDER:-opencode}"
MODEL="${RH_MODEL:-<model>}"          # e.g. deepseek-v4.1-flash-free (add #variant for a model variant)
rh env set \
  agents.count=2 \
  agents.backend=tmux \
  agents.cli=opencode \
  agents.skills=research-helper \
  agents.shell=sh \
  agents.split=vertical \
  "agents.roles.orchestrator={\"provider\":\"$PROVIDER\",\"model\":\"$MODEL\"}" \
  "agents.commands.orchestrator=opencode mini --model {provider}/{model} --prompt \"{agent_file_contents} {prompt}\"" \
  "agents.commands.default=opencode run --model {provider}/{model} \"{agent_file_contents} {prompt}\"" \
  'agents.spawn=tmux new-window -n {agent_name} -c {root} {command}'
rh doctor
