# CoC_Bot agent instructions

Follow the project engineering and branch rules in CLAUDE.md.


## Shared project memory (required)
- Repository: https://github.com/tiktok7daniel-stack/AI-Knowledge-Base (main). Local Windows mirror: C:/AI/AI-Knowledge-Base; Obsidian receives updates from that repository.
- At the beginning of each task read Home.md, Clash Farmer Workspace/START HERE.md, Current Status.md and the task-specific research/evidence. Check the actual project branch and version; historical notes may be stale. Never use memory as proof of current test results.
- Work one requested task at a time. Hardware testing is deferred until the user requests it. Preserve local changes and existing weights. Use screen-only methods and authorized isolated testing.
- On completion, record a dated handoff in the knowledge repository with exact commit, version, changed areas, actual test results, limitations and next task. Separate VERIFIED, REPORTED, NOT RUN and PROPOSED. Do not upload secrets, raw logs or personal data. Do not claim a memory update succeeded unless confirmed.
- When explicitly requested, use FreeLLMAPI for sanitized routine summaries/review only after a successful healthcheck and real request; retain difficult engineering and final verification in the primary assistant. Report failures honestly.
- Automated metadata collection is separate from semantic handoffs; never overwrite human research with generated metadata.
