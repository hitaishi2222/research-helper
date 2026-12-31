# Per-harness ENV snippets — the ONLY place harness flags live

`rh` never learns a flag name. Each file here is a copy-paste `rh env set`
snippet for one harness; the Orchestrator edits it with the user and runs it
once per project. `rh init` can also apply the same start template when the user
picks a harness (`src/rh/harnesses.json` — data, not code). Python contains zero
harness branches (ROADMAP principle 1).

| File | Harness | Notes |
|---|---|---|
| `pi.sh` | pi | `--append-system-prompt {agent_file}` (never `--system-prompt`); Pi discovers `~/.agents/skills` itself, so no `--skill` flag (it takes a path, not a name); the prompt is positional |
| `claude.sh` | claude | `--append-system-prompt-file {agent_file}` (appends to the harness default) |
| `codex.sh` | codex | `--system-prompt-file {agent_file}` |
| `opencode.sh` | opencode | no `--append-system-prompt` flag: inlines the role file with `{agent_file_contents}` into `--prompt` (`opencode mini` for the interactive orchestrator, `opencode run` for spawned roles); discovers `~/.agents/skills` itself; sessions share the background service with the desktop app |

To add a harness: copy one file, replace the binary + the system-prompt flag
with what that harness actually accepts, keep `{agent_file}` (or inline the role
file with `{agent_file_contents}` when the CLI has no such flag) and `{prompt}`
(or `{prompt_file}` only if the CLI really has such a flag), `{model}`,
`{thinking}`, and `{skills}`/`{skills:list}` only when the harness flag takes
skill names or paths. Nothing else changes. Note: pi's `--prompt-template` is
NOT a prompt — it registers a `/command` and sends no message.
