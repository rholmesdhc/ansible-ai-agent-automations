# Streaming Voice Agent

Local, real-time voice loop on the Ollama VM (`qwen-omni-api`, 10.4.0.150), built on Pipecat 1.14.0:

```
browser mic ─WebRTC─▶ Silero VAD ─▶ Whisper (STT) ─▶ Ollama (LLM) ─▶ Kokoro (TTS) ─WebRTC─▶ speaker
                         └─ user starts talking → bot stops speaking (barge-in)
```

## Tools (Jack's ticketing and vault)

| Tool | Where it goes | Notes |
|---|---|---|
| `search_tickets`, `get_ticket`, `lookup_employee`, `list_clinic_sites` | Ticketing MCP on VM 103 (`https://mcp-uat.ticketing.dhc.org/mcp`, bearer key) | Same server and key as Jack. Searches return at most 5 tickets. |
| `create_ticket`, `update_ticket` | Same | **Needs a spoken yes.** Enforced in `bot.py` (`_confirm_first`): the first call never runs; only an identical call after the user speaks again does. |
| `search_vault`, `read_note` | Jack's vault MCP on 10.4.2.10, over SSH | **Read-only.** The key `~/.ssh/vault_mcp_ed25519` on this VM is locked in Jack's `authorized_keys` to start the vault server with `OBSIDIAN_READ_ONLY=1`, only from 10.4.0.150. It can't run anything else. |

If either server is unreachable the agent logs it and still talks, just without those tools.

**Bot video** ([screen.py](screen.py)): the client's Bot Video panel shows a status face (Ready / Listening / Thinking / Looking it up / Speaking) and a card with the latest *real* tool result: tickets, a vault note, or a ticket waiting for "yes". The card is drawn only from tool results, never from the model's words.

**HeyGen avatar (optional, off by default):** with `AVATAR=heygen`, `HEYGEN_API_KEY` and `HEYGEN_AVATAR_ID` in `.env`, a HeyGen **LiveAvatar** talking head replaces the status face. It fills the screen, and moves to a left column beside the card for 60 s after each tool result.
- Kokoro still makes the voice ("LITE" mode). HeyGen only receives the bot's spoken audio and returns lip-synced video. Pick a male avatar to match `am_liam`.
- **Privacy:** that audio (ticket details, names, vault text) goes to HeyGen's cloud. HeyGen offers a BAA only on Enterprise plans, for designated services. Get compliance sign-off before using it with anything beyond the IT pilot, and never with patient information.
- **Cost:** per-minute LiveAvatar credits. `HEYGEN_MAX_SECONDS` (default 900) caps each session, and the agent's idle timeout ends unused ones.
- Uses the LiveAvatar API (`api.liveavatar.com`); the older HeyGen Interactive Avatar API was retired in 2026. The key comes from the LiveAvatar dashboard.
- On this CPU-only VM, decoding the avatar video and re-encoding it for the browser uses about one or two more cores.

**TicketClaimGuard** (in `bot.py`, between the LLM and TTS): the 7B model once announced "ticket number 41276" without calling any tool. Before each sentence is spoken it replaces a ticket number that no tool returned (and the user didn't say), or "ticket created" when nothing was created. If the bot says it will create or change a ticket but calls no tool, it is re-prompted once, with a system note, never a user message, so it can't count as the user's "yes".

Try: "How many open P2 tickets are there?", "What does the vault say about the Dymo printer?", "Open a P3 printing ticket: the Dymo at Delta Clinic front desk is offline."

On CPU, the first question in a session takes about 30 s (the model reads the tool descriptions once; a background warm-up starts during the greeting), and answers built from a long note or several tickets take 20–30 s. Short answers take 2–5 s.

## Staff access: https://jarvis.dhc.org (IT pilot)

[provision_voice_access.yml](../provision_voice_access.yml) puts Caddy (HTTPS) and oauth2-proxy (Microsoft sign-in) in front of the agent. Only users or groups assigned to the Entra app can get in. Audio still flows directly between the browser and the VM. Works from domain PCs on the DHC network or VPN; phones and non-domain devices won't trust the internal certificate.

One-time setup, in order:

1. **DNS** (AD DNS, zone `dhc.org`): add `jarvis` → `10.4.0.150`.
   ```powershell
   Add-DnsServerResourceRecordA -ComputerName SVR-MB-ADC01 -ZoneName "dhc.org" -Name "jarvis" -IPv4Address 10.4.0.150
   ```
2. **Certificate** from the AD CA. The private key was generated on the VM (`~/voice-access/`) and never leaves it; only the request is here. From the repo folder on a domain PC:
   ```powershell
   certreq -submit -attrib "CertificateTemplate:WebServer" voice-agent\access\jarvis.dhc.org.csr voice-agent\access\jarvis.dhc.org.crt
   ```
   Choose **DHC-SVR-MB-PLAZA01-CA** when asked. If the request is held for approval, approve it on the CA, then `certreq -retrieve <RequestId> voice-agent\access\jarvis.dhc.org.crt`.
3. **Entra app** (Entra admin center):
   - App registrations → New registration: **Jarvis Voice (pilot)**, single tenant, Redirect URI (Web) `https://jarvis.dhc.org/oauth2/callback`.
   - Certificates & secrets → New client secret. Copy the **Value**; it's needed in step 5.
   - Enterprise applications → Jarvis Voice (pilot) → Properties → **Assignment required = Yes**. Then Users and groups → add the IT group.
   - Copy the **Application (client) ID** into `entra_client_id` in the playbook.
4. **Run** from WSL Ubuntu: `ansible-playbook -i inventory.ini provision_voice_access.yml -K`. The first run stops on purpose after creating `/etc/oauth2-proxy/secrets.env`.
5. **Client secret:** on the VM, `sudo nano /etc/oauth2-proxy/secrets.env` and replace `PASTE-CLIENT-SECRET-HERE` with the value from step 3. Run the playbook again.
6. Open **https://jarvis.dhc.org**, sign in, click Connect.

Who signed in, and when: `journalctl -u oauth2-proxy` on the VM. The client secret expires on the date chosen in step 3; renew it in Entra and repeat step 5.

**Capacity:** on CPU this VM handles 1–2 sessions at a time (each uses about 2.4 GB of RAM and most of the CPU). Open it to all staff after the GPU server.

## Deploy

From WSL Ubuntu, in the repo root:

```bash
ansible-playbook -i inventory.ini provision_voice_agent.yml -K   # -K: the VM's sudo password
```

The playbook also grows the VM's root filesystem into the ~49 GB the Ubuntu installer left unallocated.

## Use

Browsers only allow the microphone on `https://` or `localhost`, so the service listens on `127.0.0.1:7860` and you reach it through a tunnel:

```bash
ssh -N -L 7860:127.0.0.1:7860 rholmes@10.4.0.150
```

Then open http://localhost:7860/client and click Connect. The audio itself flows directly between the browser and the VM over UDP, which works on the LAN without a TURN server.

Logs: `journalctl -u voice-agent -f` on the VM.

## Settings

Edit `/home/rholmes/voice-agent/.env` on the VM, then `sudo systemctl restart voice-agent`. The playbook never overwrites an existing `.env`.

| Variable | Now (CPU only) | After L4 passthrough |
|---|---|---|
| `OLLAMA_MODEL` | `qwen2.5-voice` (qwen2.5:7b-instruct with a 16K context) | a stronger tool-calling model, e.g. gpt-oss-20b (see `model-eval/`) |
| `TICKETING_MCP_URL` / `TICKETING_MCP_API_KEY` | VM 103 UAT; key = the server's `MCP_API_KEY` | (unchanged) |
| `VAULT_MCP_SSH_HOST` / `VAULT_MCP_SSH_KEY` | `rholmes@10.4.2.10` / `~/.ssh/vault_mcp_ed25519` | (unchanged) |
| `WHISPER_MODEL` | `deepdml/faster-whisper-large-v3-turbo-ct2` | `large-v3` |
| `WHISPER_DEVICE` / `WHISPER_COMPUTE` | `cpu` / `int8` | `cuda` / `float16` |
| `KOKORO_VOICE` | `af_heart` | (unchanged) |

Expect about 2–4 s response latency on CPU, mostly LLM time-to-first-token; it should drop to about 1 s once the models are on the L4s.
