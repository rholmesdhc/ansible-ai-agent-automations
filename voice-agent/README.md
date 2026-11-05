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

**TicketClaimGuard** (in `bot.py`, between the LLM and TTS): the 7B model once announced "ticket number 41276" without calling any tool. Before each sentence is spoken it replaces a ticket number that no tool returned (and the user didn't say), or "ticket created" when nothing was created. If the bot says it will create or change a ticket but calls no tool, it is re-prompted once, with a system note, never a user message, so it can't count as the user's "yes".

Try: "How many open P2 tickets are there?", "What does the vault say about the Dymo printer?", "Open a P3 printing ticket: the Dymo at Delta Clinic front desk is offline."

On CPU, the first question in a session takes about 30 s (the model reads the tool descriptions once; a background warm-up starts during the greeting), and answers built from a long note or several tickets take 20–30 s. Short answers take 2–5 s.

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
