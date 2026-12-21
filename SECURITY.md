# Security Policy

## Reporting a vulnerability

Please do **not** open a public issue for security problems. Use GitHub's private
"Report a vulnerability" feature on this repository's Security tab.

Include what you found, steps to reproduce, and the impact. I aim to acknowledge reports
within a few days.

## Scope notes

- The project never stores API keys. Bring-your-own-key values stay in the user's browser or
  local environment and must not be logged.
- Tool execution is sandboxed by design (no code execution, allowlisted HTTP). See SPEC.md
  section 10 for the full threat model.
