# Jarvis phone line: design (build after the GPU server)

Status: design only, 2026-11-05. Build when the Dell R7725 is in service (quoted delivery Feb 2027). On today's CPU-only VM a caller would wait 10–30 s per answer.

## Goal

Phase 1: an **IT help line for staff**. A staff member calls, Jarvis looks up or opens a ticket, answers from the IT vault (for example the Dymo/Quanum guide), or hands the call to a person.

Phase 2, optional and separate: a **patient FAQ line** (hours, locations, directions, what to bring). It has no access to tickets, records or anything about the caller.

Not in scope: anything that reads or changes patient records, password resets by phone, or after-hours clinical triage.

## How calls reach Jarvis

DHC uses **Microsoft Teams Phone**. Keep the existing numbers and menus in Teams, and add a route to Jarvis:

```
caller ─▶ DHC number (Teams auto attendant / call queue)
            "press 2 for the IT assistant"
              └─▶ forward to the Jarvis number ─▶ voice provider ─(audio stream, WebSocket)─▶ Pipecat on the GPU server
                                                                   ◀── "transfer to a person" goes back to the IT call queue
```

Two candidate providers for the Jarvis number:

| | Azure Communication Services (ACS) | Twilio |
|---|---|---|
| Fit with Teams | Microsoft product; interop with Teams, same tenant and billing | Separate vendor; Teams forwards to it like any external number |
| HIPAA | Listed as in scope for Microsoft's BAA, which DHC likely already has for M365. **Confirm with compliance.** | BAA available only on qualifying plans and products. **Confirm the plan.** |
| Pipecat support | No built-in serializer found; would need a small custom adapter for ACS audio streaming | Built in (Twilio serializer + WebSocket transport); fastest to build |
| Recommendation | **Preferred** if the Microsoft BAA covers it: one vendor, one agreement | Fallback, or for a quick prototype |

Either way, the GPU server needs **one public endpoint** for the provider's audio WebSocket. Publish only that path, through a reverse proxy that checks the provider's request signature; nothing else is exposed. Ideally use a separate DMZ VM or Cloudflare Tunnel, not the server's own address.

## Phase 1 behaviour (staff IT line)

- **Who is calling:** match caller ID against staff phone numbers in Entra. Unknown callers can open a ticket ("a technician will call you back at …"), but can't hear ticket details.
- **What Jarvis can do:** search and read tickets for that caller, open tickets (with a spoken yes, as on the web), and read IT how-to notes. It can't update other people's tickets, can't reset passwords, and can't make write changes in the vault.
- **Handoff:** "talk to a person" at any time, or repeated failures, warm-transfers to the IT call queue in Teams.
- **Phone audio is 8 kHz,** so expect more mishearings than in the browser. The hotword list (Dymo, Quanum, NextGen, clinic names) matters more here.
- **Ticket source:** tickets opened by phone are marked "via phone (Jarvis)" with the caller's number.

## HIPAA checklist (phase 1, and required before any patient use)

- [ ] BAA covering the voice provider (Microsoft for ACS, or Twilio on a qualifying plan)
- [ ] Call recording **off** by default; transcripts stored only on-prem (GPU server) with a retention period set by compliance
- [ ] Callers told they are talking to an automated assistant, in the greeting
- [ ] Minimum necessary: phone-line tools are a subset of the web tools (above)
- [ ] Public endpoint: signature validation, rate limiting, TLS, logged and monitored
- [ ] Compliance officer sign-off before phase 2 (patients); phase 2 gets no tools that touch records

## Decisions still needed

1. ACS or Twilio: ask compliance whether DHC's Microsoft BAA covers Azure Communication Services.
2. Which Teams auto attendant or call queue gets the "press 2 for the IT assistant" option, and its hours.
3. Who owns the public endpoint (DMZ VM, or Cloudflare Tunnel, which is also planned for Jack's Teams bot).
4. Whether phase 2 (patients) is wanted at all.

## Build outline (when the GPU server is ready)

1. Move the voice agent to the GPU server, with a larger model (see `model-eval/`) and Whisper large-v3 on GPU.
2. Get a provider number (ACS or Twilio) and forward the Teams auto-attendant option to it.
3. Add a phone transport to `bot.py` (Twilio serializer, or an ACS adapter) with a phone-specific tool set and greeting.
4. Publish the audio endpoint (signature check), test with IT staff, then go live for staff.
