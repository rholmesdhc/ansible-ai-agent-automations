# Jack manager mode: design

Status: steps 1–3 built (2026-12-08 to 2026-12-14); steps 4–6 not built. Designed 2026-12-07.

Built so far:
- Step 1: chat references saved in `data/teams-chats.json` (`teams-chats.ts`); approver commands "who can you message" and "send a test message to <name>".
- Step 2: "manager mode on/off" and "what mode are you in", per chat; switching mode resets that chat's agent history.
- Step 3 (`manager-requests.ts`): `draft_request`, `list_requests`, `update_request` tools, present only in manager-mode chats. **Change from the plan below:** there is no `send_request` tool. The agent can only stage a draft; the request is sent by code when an approver replies "yes" in the same chat ("no" discards; drafts expire after 30 minutes). Requests are stored in `data/requests.json` as R-0001, R-0002, … Task text that looks like patient data is refused in code.
- **Signature and tickets (changed 2026-12-14, "for now"):** every request is signed "Request from Davis Hayes, Jr" whichever approver said yes (override with `MANAGER_REQUEST_SIGNATURE` in Jack's .env); the real approver stays in `requests.json` and the log. Every request gets an IT ticket: on "yes", Jack opens it and assigns it to the person through the Ticketing subagent **before** sending, and the message includes the ticket number. If no ticket number comes back, nothing is sent and the draft stays staged; a retry reuses the same ticket.
- **Optional affected employee (2026-12-14):** `draft_request` takes `affected_employee` when a task is about one person. It is resolved at draft time with the Ticketing subagent's read-only `lookup_employee` (several or no matches → Jack asks), shown in the preview and the message, and set as `affected_employee_email` on the ticket. Left blank for tasks not about one person. The ticket's requester is still the ticketing service account. Code lives on Jack's VM (10.4.2.10, `~/second-brain-vault/JARVIS_Voice_Agent`), not in this repo.
- **Clinic site (2026-12-14):** setting the affected employee does *not* set the ticket's clinic site by itself (ticket #146 came out blank). The lookup now also returns the employee's site, and after assigning the technician Jack makes a separate `update_ticket(clinic_site_name=…)` call so a bad site name can't undo the assignment. If the directory has no site for the employee, **Mound Bayou** is used (`MANAGER_DEFAULT_CLINIC_SITE` overrides it). Tickets with no affected employee get no site. Note: `lookup_employee` matches one field at a time (first name, last name or email), so a full name finds nothing; the lookup prompt tells the subagent to search by last name and then match the first name.

## Goal

Today Jack only **replies** in Teams. Manager mode lets Roderick hand Jack a task for someone ("ask Jamari to replace the Leland printer by Friday"). Jack then:

1. drafts the request and shows it to Roderick
2. sends it in Teams once Roderick says yes
3. tracks it, sends reminders, and reports back when it is done or overdue

Out of scope for now: scheduled team check-ins, messaging people who have never chatted with Jack, and anything involving patient data.

## Decisions (made 2026-12-07)

| Question | Decision |
|---|---|
| What manager mode does | Delegate a task and follow up until done |
| Approval | Roderick approves each new request (exact text and recipient). Reminders on an approved task go out on their own, at most one per working day |
| Who Jack can message | Only chats Jack is already in: group chats that include him, and 1:1 chats with people who have messaged him before |
| Toggle | Per chat, owner only: "Jack, manager mode on/off" in that chat. Other chats stay in assistant mode |
| IT work | Also create a ticket assigned to the technician and track status from the ticket (decided 2026-12-07) |
| Reminders | At most one per working day, Mon–Fri 8–5 Central (decided 2026-12-07) |
| Done | The assignee saying "done" is enough; Roderick doesn't confirm (decided 2026-12-07) |
| Owners / approvers | Roderick **and** Davis Hayes Jr. (dhayes@) can each toggle manager mode and approve requests. A request is signed with whoever approved it, e.g. "Request from Davis Hayes Jr." (decided 2026-12-07) |
| Parts | Tickets get two new statuses, "Awaiting part on order" and "Part on-hand". The technician is emailed when a ticket goes from Awaiting part to Part on-hand (Teams message from Jack later). The SLA clock pauses while awaiting a part. Built in the ticketing system, not Jack |

## How it works

```
Roderick (manager-mode chat) ──"ask Jamari to …"──▶ Jack drafts ──preview──▶ Roderick: "yes"
                                                                               │
              Jamari's chat ◀──── request (proactive message) ────────────────┘
                   │  "done" / "need help" / no answer
                   ▼
           task store (status, due, reminders) ──▶ reminder timer (working hours)
                   │
                   └──▶ report to Roderick: done / overdue / blocked
```

### 1. Proactive messaging (needed by everything else)

- On every incoming Teams message, and when Jack is added to a group chat, save the chat's **conversation reference**: chat id, service URL, Jack's bot id, and the sender's Teams id, email and name. Store these in a file on the VM (`data/teams-chats.json`) so they survive restarts.
- To send, call `adapter.continueConversationAsync(TEAMS_BOT_APP_ID, reference, …)` from botbuilder 4.23, which is already installed.
- In a group chat, @mention the person using the Teams id saved from their earlier messages, falling back to `TeamsInfo.getPagedMembers`.
- If no chat with the person exists yet, Jack says so ("Jamari hasn't messaged me yet; ask him to say hi to Jack once") rather than failing silently.

### 2. Per-chat mode toggle

- The chat's mode is stored with its reference (`assistant` by default).
- Owner-only commands, handled in code before the agent sees the message: "manager mode on", "manager mode off", "what mode are you in". If anyone else tries, Jack replies that only Roderick can change it.
- Manager mode adds the delegation tools and a short instruction to the agent: you are coordinating work on Roderick's behalf, keep requests short, and never include patient information. Assistant mode stays exactly as it is today.

### 3. Delegation tools (manager-mode chats only)

| Tool | What it does |
|---|---|
| `draft_request` | Stages a request: recipient (resolved by email via the staff directory), task text, due date. Returns a preview. **Sends nothing** |
| `send_request` | Sends a staged request. Code-enforced: it only works on a turn where **Roderick** (by email) confirmed, with the same draft id, as with ticket confirmations in the voice agent |
| `list_requests` | Open, done and overdue requests, filterable by person |
| `update_request` | Mark done, cancelled or blocked, or change the due date (owner, or the assignee for their own task) |

Messages are signed with the approver's name, e.g. *"Request from Davis Hayes Jr.: …"*. "Owner" in this doc means Roderick or Davis.

### 4. Task store and follow-up

- Store requests in a file on the VM (`data/requests.json`, or SQLite if it grows). Each request has: id, assignee, chat, text, due, status, created, approved by, approved at, reminders sent, last reminder, and history.
- Statuses: `draft → sent → acknowledged → done`, plus `blocked`, `overdue` and `cancelled`.
- **Assignee replies:** in the assignee's chat, Jack sees their open requests. "Done", "on it" or "I need help" update the status. "Done" and "blocked" are reported to Roderick right away.
- **Reminder timer:** an in-process check every 15 minutes, working hours only (Mon–Fri, 8–5 Central):
  - at most one reminder per task per working day
  - the first reminder goes out the working day before the due date if the task isn't acknowledged
  - once a task is past due, it is marked **overdue** and Roderick is told once
- **Reports go to Roderick's 1:1 chat with Jack.** That chat's reference must be captured, so Roderick has to have messaged Jack 1:1 at least once.

### 5. Safety and audit

- Nothing goes out without Roderick's approval, except reminders on tasks he already approved, and those are rate-limited.
- Jack refuses requests that mention patients or clinical details, since his model is cloud-hosted.
- Every outbound message is logged with the request id, recipient and approval time (`Teams proactive sent: …`).
- An owner-only off switch, "manager mode off" in every chat, stops all reminders for tasks started from that chat. Open tasks stay listed, so nothing is lost.

## Open questions

None at the moment. Reports for a request go to the 1:1 chat of the owner who approved it.

## Build plan

1. Conversation-reference capture and a test command: "Jack, send a test message to Jamari", owner-only, with approval.
2. Per-chat mode toggle.
3. Draft and send with code-enforced approval; task store.
4. Assignee replies and status updates; reports to Roderick.
5. Reminder timer and overdue handling.
6. Try it out with Jamari and Davis for a week, then decide on phase 2: Adaptive Card buttons (Done / Need help), weekly digest, team check-ins.

Each step is a small change to Jack plus a restart (about 1 minute of downtime), with a backup taken first.

## Related

- Jack's scheduler subagent still targets Windows Task Scheduler, but Jack now runs on Linux. It isn't used here; the reminder timer runs inside Jack.
