# CLAUDE.md

@AGENTS.md

## Claude Code specifics

- Start every session by reading `TASKS.md` (current status and next steps) and the documents listed under
  "Source of truth" in AGENTS.md before changing code.
- Follow the development workflow and rules in AGENTS.md exactly; they are the persistent project
  instructions.
- Report actual command output for tests and builds. If something was not executed (for example GitHub
  Actions, live cloud integrations), say so explicitly.
- Before the context window fills up, update `TASKS.md` with: what is done, what is in progress (with file
  paths), decisions made, outstanding errors, and the exact next step.
- Do not stop or modify Docker containers that belong to other projects on this machine (for example the
  `agentops-*` and `finflow-*` stacks). NexusAI containers are prefixed `nexus-`.
