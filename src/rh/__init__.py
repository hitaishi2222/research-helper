"""research-helper CLI — makes SKILL.md easy for AI agents to adopt.

Storage: everything lives under `.rh/` in a project root (or $RH_HOME /
$XDG_CONFIG_HOME/rh as a global default), except the cross-project knowledge
DB (`rh learn`) and the user's coding taste (`rh taste`) at
$XDG_CONFIG_HOME/rh-cli/knowledge.db. .rh/env.json is the single config file
(the SKILL.md config block), .rh/ENVIRONMENT.md holds the phase-2 environment
notes, .rh/tasks.json is the machine-readable task board, and the SKILL.md
artifacts (PROBLEM.md, PLAN.md, ...) live under .rh/ when the workspace is
initialized (projects keep papers/, src/, results/ and deliverable directories
at the root; workflow diagrams live under .rh/).
"""

__version__ = "0.3.2"
__all__ = ["__version__"]
