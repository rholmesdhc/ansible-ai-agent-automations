# Second Brain — Project Note Template

Reference for what to include when asking JARVIS to track a new project in the vault. Give it as much of this as you have — JARVIS will ask for anything critical that's missing (like status or a name).

## Fields

| Field | Notes |
|---|---|
| **Project name & location** | Defaults to the `Projects/` folder unless you specify a different location. |
| **Status** | e.g. `Active`, `In Progress`, `Delayed`, `On Hold`, `Completed`. |
| **Overview / description** | A short summary of what the project actually does. |
| **Owner / lead** | Usually you — worth confirming explicitly if someone else is driving it. |
| **Key dates** | Start date, and any major milestones with deadlines. |
| **Progress** | What's done, what's currently in flight, and any blockers or next steps. |
| **Technical / structural details** | Tech stack, architecture, or specific tools involved — especially relevant for something like the ticketing system. |
| **MOC linking** | Optional. JARVIS does **not** link a new project note into `MOC.md` automatically — say so explicitly if you want it discoverable from the main entry point. |

## Example prompt using this template

> Create a new project note for **[Name]** in Projects. Status: **Active**. It's [one-line description of what it does]. Owner: **[me / name]**. Started **[date]**, next milestone is **[milestone]** by **[date]**. Currently: [what's done] is finished, [what's in flight] is in progress, blocked on [blocker]. Stack: **[tech/tools]**. Go ahead and link it into MOC.md.

## Example note this produces

```markdown
# [Project Name]

**Status:** Active
**Owner:** Roderick R. Holmes
**Started:** 2026-08-06
**Next milestone:** [milestone] — due [date]

## Overview
[What the project does, in a sentence or two.]

## Progress
- Done: ...
- In flight: ...
- Blockers / next steps: ...

## Tech stack
- ...
```
