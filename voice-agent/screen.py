"""Bot video for the voice agent: a status face plus an info card.

The face shows what the agent is doing (idle, listening, thinking, looking
something up, speaking). The card shows the latest real tool result: tickets,
a vault note, or a ticket waiting for the user's "yes". Because the card is
drawn only from tool results, never from the model's own words, it doubles as
the source of truth when the spoken answer is short (or wrong).

Rendered with Pillow on the CPU and sent as the bot's video track; the output
transport repeats the last image between updates.

With a HeyGen avatar (AVATAR=heygen in .env) the avatar's video replaces the
status face: it fills the screen, and when there is a fresh tool result the
avatar moves to the left column and the card is drawn beside it.
"""

import asyncio
import math
import re
import textwrap
import time

from loguru import logger
from PIL import Image, ImageDraw, ImageFont

from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    CancelFrame,
    EndFrame,
    Frame,
    FunctionCallsStartedFrame,
    OutputImageRawFrame,
    StartFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

WIDTH, HEIGHT = 960, 540

BG = (14, 17, 23)
PANEL = (24, 28, 37)
TEXT = (230, 233, 239)
MUTED = (148, 156, 170)
STATUS = {  # label, colour
    "idle": ("Ready", (100, 116, 139)),
    "listening": ("Listening", (34, 197, 94)),
    "thinking": ("Thinking", (245, 158, 11)),
    "looking": ("Looking it up", (59, 130, 246)),
    "speaking": ("Speaking", (168, 85, 247)),
}

_FONT_DIR = "/usr/share/fonts/truetype/dejavu/"


def _font(name: str, size: int):
    try:
        return ImageFont.truetype(_FONT_DIR + name, size)
    except OSError:
        return ImageFont.load_default(size=size)


F_TITLE = _font("DejaVuSans-Bold.ttf", 26)
F_BODY = _font("DejaVuSans.ttf", 19)
F_LABEL = _font("DejaVuSans-Bold.ttf", 22)
F_SMALL = _font("DejaVuSans.ttf", 15)
F_LOGO = _font("DejaVuSans-Bold.ttf", 54)

CARD_X, CARD_Y, CARD_W, CARD_H = 330, 30, 600, 480
WRAP = 52  # characters per card line at F_BODY
MAX_LINES = 17

# Avatar mode: how long a card stays up after a tool result, and where the
# avatar sits (a portrait crop of its video) while the card is showing.
CARD_SECS = 60
AV_X, AV_Y, AV_W, AV_H = 20, 30, 290, 430


def _plain(text: str) -> str:
    """Strip markdown so a note reads cleanly on screen."""
    text = re.sub(r"!\[\[[^\]]*\]\]", "", text)  # embedded images
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)  # links -> their text
    text = re.sub(r"\[\[([^\]|]+)(\|[^\]]+)?\]\]", r"\1", text)  # wiki links
    text = re.sub(r"[*_`]+", "", text)
    text = re.sub(r"^#+\s*", "", text, flags=re.M)
    return text


def _compact_status(line: str) -> str:
    """'  Status: in_progress  Priority: P4  Category: Scanning' -> '  in progress · P4 · Scanning'."""
    m = re.match(r"(\s*)Status:\s*(\S+)\s+Priority:\s*(\S+)(?:\s+Category:\s*(.+))?", line)
    if not m:
        return line
    parts = [m.group(2).replace("_", " "), m.group(3)] + ([m.group(4).strip()] if m.group(4) else [])
    return m.group(1) + " · ".join(parts)


class Screen:
    """What the video shows. Written by the tool wrappers and ScreenProcessor."""

    def __init__(self):
        self.status = "idle"
        self.title = "Hi, I'm Jarvis"
        self.lines = [
            "Ask me about IT tickets or anything in the team's vault.",
            "",
            "Try:",
            "  How many open P2 tickets are there?",
            "  What does the vault say about the Dymo printer?",
            "  Open a P3 printing ticket for the Delta Clinic front desk.",
        ]
        self.known_ticket_ids: set[str] = set()
        self.last_ticket_change = 0.0  # time a create/update actually ran
        self.card_time = 0.0  # when the card last changed (0 = still the welcome card)
        self._backdrop: tuple[float, Image.Image] | None = None  # avatar mode: (card_time, image)

    # ----- state -----
    def set_status(self, status: str):
        if status in STATUS:
            self.status = status

    def _set_card(self, title: str, body: str):
        lines: list[str] = []
        for raw in body.splitlines():
            raw = raw.rstrip()
            if not raw.strip():
                if lines and lines[-1] != "":
                    lines.append("")
                continue
            indent = "  " if raw.startswith(" ") else ""
            lines += textwrap.wrap(raw.strip(), WRAP, initial_indent=indent, subsequent_indent=indent) or [""]
        if len(lines) > MAX_LINES:
            lines = lines[: MAX_LINES - 1] + ["…"]
        self.title, self.lines = title[:44], lines
        self.card_time = time.time()

    def show_pending(self, function_name: str, args: dict):
        what = "Create this ticket?" if function_name == "create_ticket" else "Make this change?"
        body = "\n".join(f"{k.replace('_', ' ').capitalize()}: {v}" for k, v in args.items() if v not in (None, ""))
        self._set_card(what, body + "\n\nSay \"yes\" to go ahead.")

    def show_result(self, function_name: str, args: dict, text: str):
        self.known_ticket_ids.update(re.findall(r"(?:#|\bID:\s*)(\d+)", text))
        if function_name in ("create_ticket", "update_ticket"):
            if "successfully" in text:
                self.last_ticket_change = time.time()
            title = "Ticket created" if function_name == "create_ticket" else "Ticket updated"
            self._set_card(title, text.replace("Ticket updated successfully.", "").strip())
        elif function_name == "search_tickets":
            # Keep each ticket's title and status line; drop people and descriptions.
            keep = [_compact_status(l) for l in text.splitlines() if l.startswith("#") or "Status:" in l]
            count = re.search(r"(\d+) matching", text)
            title = f"Tickets ({count.group(1)})" if count else "Tickets"
            self._set_card(title, "\n".join(keep) or text)
        elif function_name == "get_ticket":
            m = re.search(r"#(\d+)", text)
            self._set_card(f"Ticket #{m.group(1)}" if m else "Ticket", text)
        elif function_name in ("search_vault", "read_note"):
            m = re.search(r"Best match: (.+)", text)
            path = m.group(1) if m else args.get("notePath", "Note")
            name = path.rsplit("/", 1)[-1].removesuffix(".md")
            body = text.split("--- note contents ---", 1)[-1].split("--- end of note ---", 1)[0]
            body = re.sub(r"\A\s*---.*?---\s*", "", body, flags=re.S)  # frontmatter
            self._set_card(name, _plain(body))
        else:
            self._set_card(function_name.replace("_", " ").capitalize(), text)

    # ----- drawing -----
    def render(self, now: float) -> bytes:
        img = Image.new("RGB", (WIDTH, HEIGHT), BG)
        d = ImageDraw.Draw(img)
        label, colour = STATUS[self.status]
        cx, cy = 160, 220

        # Face: a ring whose motion shows the status.
        if self.status == "idle":
            r = 92 + 3 * math.sin(now * 1.5)
            d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=colour, width=5)
        elif self.status == "listening":
            for i in range(3):
                r = 80 + ((now * 40 + i * 25) % 75)
                fade = max(0.0, 1 - (r - 80) / 75)
                c = tuple(int(BG[j] + (colour[j] - BG[j]) * fade) for j in range(3))
                d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=c, width=4)
            d.ellipse([cx - 80, cy - 80, cx + 80, cy + 80], outline=colour, width=6)
        elif self.status in ("thinking", "looking"):
            d.ellipse([cx - 92, cy - 92, cx + 92, cy + 92], outline=PANEL, width=8)
            start = (now * 300) % 360
            d.arc([cx - 92, cy - 92, cx + 92, cy + 92], start, start + 100, fill=colour, width=8)
        else:  # speaking: equaliser bars
            d.ellipse([cx - 92, cy - 92, cx + 92, cy + 92], outline=colour, width=5)
            for i in range(5):
                h = 18 + 40 * abs(math.sin(now * 7 + i * 1.3))
                x = cx - 48 + i * 24
                d.rounded_rectangle([x, cy - h, x + 14, cy + h], radius=6, fill=colour)
        if self.status != "speaking":
            d.text((cx, cy), "J", font=F_LOGO, fill=TEXT, anchor="mm")
        d.text((cx, cy + 135), label, font=F_LABEL, fill=colour, anchor="mm")
        d.text((cx, HEIGHT - 30), "JARVIS · Delta Health Center IT", font=F_SMALL, fill=MUTED, anchor="mm")
        self._draw_card(d)
        return img.tobytes()

    def _draw_card(self, d: ImageDraw.ImageDraw):
        """The latest real tool result."""
        d.rounded_rectangle([CARD_X, CARD_Y, CARD_X + CARD_W, CARD_Y + CARD_H], radius=16, fill=PANEL)
        d.text((CARD_X + 24, CARD_Y + 20), self.title, font=F_TITLE, fill=TEXT)
        y = CARD_Y + 70
        for line in self.lines:
            fill = TEXT if line.lstrip().startswith(("#", "Title", "Status")) else MUTED if line.startswith("  ") else TEXT
            d.text((CARD_X + 24, y), line, font=F_BODY, fill=fill)
            y += 23

    def render_avatar(self, frame: bytes, size: tuple[int, int], now: float) -> bytes:
        """Avatar mode: one HeyGen video frame plus the status, and the card if fresh."""
        avatar = Image.frombytes("RGB", size, frame)
        label, colour = STATUS[self.status]

        if self.card_time and now - self.card_time < CARD_SECS:
            # Card up: the static part is drawn once per card, then each frame
            # only pastes a portrait crop of the avatar into the left column.
            if not self._backdrop or self._backdrop[0] != self.card_time:
                bg = Image.new("RGB", (WIDTH, HEIGHT), BG)
                self._draw_card(ImageDraw.Draw(bg))
                self._backdrop = (self.card_time, bg)
            img = self._backdrop[1].copy()
            w, h = size
            crop_w = min(w, int(h * AV_W / AV_H))
            left = (w - crop_w) // 2
            img.paste(avatar.crop((left, 0, left + crop_w, h)).resize((AV_W, AV_H), Image.BILINEAR), (AV_X, AV_Y))
            d = ImageDraw.Draw(img)
            d.text((AV_X + AV_W // 2, AV_Y + AV_H + 25), label, font=F_LABEL, fill=colour, anchor="mm")
        else:
            # No card: the avatar fills the screen, with a small status pill.
            img = avatar if size == (WIDTH, HEIGHT) else avatar.resize((WIDTH, HEIGHT), Image.BILINEAR)
            d = ImageDraw.Draw(img)
            tw = int(d.textlength(label, font=F_SMALL))
            d.rounded_rectangle([16, HEIGHT - 44, 16 + tw + 36, HEIGHT - 16], radius=14, fill=PANEL)
            d.ellipse([28, HEIGHT - 35, 38, HEIGHT - 25], fill=colour)
            d.text((46, HEIGHT - 30), label, font=F_SMALL, fill=TEXT, anchor="lm")
        return img.tobytes()


class ScreenProcessor(FrameProcessor):
    """Sits just before transport.output(): follows the conversation's state and
    sends the rendered screen as video, ~6 times a second while animating.

    With a HeyGen avatar, avatar_live() says whether the avatar is in the room.
    While it is, nothing is drawn here: each avatar video frame coming from
    upstream is decorated with the status and card. Otherwise the status face
    is drawn as usual."""

    def __init__(self, screen: Screen, avatar_live=None, **kwargs):
        super().__init__(**kwargs)
        self._screen = screen
        self._avatar_live = avatar_live or (lambda: False)
        self._task: asyncio.Task | None = None

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if isinstance(frame, OutputImageRawFrame) and direction == FrameDirection.DOWNSTREAM and self._avatar_live():
            try:
                image = self._screen.render_avatar(frame.image, frame.size, time.time())
                frame = OutputImageRawFrame(image=image, size=(WIDTH, HEIGHT), format="RGB")
            except Exception as e:  # never lose the avatar over a drawing problem
                logger.warning(f"Avatar overlay failed: {e}")
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, (UserStartedSpeakingFrame, VADUserStartedSpeakingFrame)):
            self._screen.set_status("listening")
        elif isinstance(frame, (UserStoppedSpeakingFrame, VADUserStoppedSpeakingFrame)):
            if self._screen.status == "listening":
                self._screen.set_status("thinking")
        elif isinstance(frame, FunctionCallsStartedFrame):
            self._screen.set_status("looking")
        elif isinstance(frame, BotStartedSpeakingFrame):
            self._screen.set_status("speaking")
        elif isinstance(frame, BotStoppedSpeakingFrame):
            self._screen.set_status("idle")

        await self.push_frame(frame, direction)

        if isinstance(frame, StartFrame) and not self._task:
            self._task = self.create_task(self._draw_loop())
        elif isinstance(frame, (EndFrame, CancelFrame)) and self._task:
            await self.cancel_task(self._task)
            self._task = None

    async def _draw_loop(self):
        while True:
            if self._avatar_live():  # the avatar's own video is on screen
                await asyncio.sleep(0.5)
                continue
            image = self._screen.render(time.time())
            await self.push_frame(OutputImageRawFrame(image=image, size=(WIDTH, HEIGHT), format="RGB"))
            await asyncio.sleep(0.5 if self._screen.status == "idle" else 0.16)
