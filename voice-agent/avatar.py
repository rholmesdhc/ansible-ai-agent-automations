"""HeyGen LiveAvatar that never leaves the bot speechless.

Pipecat's HeyGenVideoService swallows the TTS audio and plays the avatar's copy
instead. If the avatar never joins (bad key, plan limits) or leaves (the plan's
session limit), the bot would go silent. This subclass sends Kokoro's audio
straight on whenever the avatar isn't in the room; ScreenProcessor then shows
the status face instead of the avatar video.

Imported only when AVATAR=heygen, so the default setup doesn't need livekit.
"""

from loguru import logger

from pipecat.frames.frames import Frame, TTSAudioRawFrame, TTSStartedFrame
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.ai_service import AIService
from pipecat.services.heygen.video import HeyGenVideoService


class FallbackHeyGenVideoService(HeyGenVideoService):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.live = False  # True only while the avatar is in the room

    async def _on_participant_connected(self, participant_id: str):
        await super()._on_participant_connected(participant_id)
        self.live = True
        logger.info("HeyGen avatar is live")

    async def _on_participant_disconnected(self, participant_id: str):
        await super()._on_participant_disconnected(participant_id)
        if self.live:
            logger.warning("HeyGen avatar left (session limit or error); using Kokoro audio and the status face")
        self.live = False

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        if not self.live and isinstance(frame, (TTSAudioRawFrame, TTSStartedFrame)):
            # Skip HeyGen's handling (which would queue the audio for an avatar
            # that isn't there) but keep the base processor's bookkeeping.
            await AIService.process_frame(self, frame, direction)
            await self.push_frame(frame, direction)
            return
        await super().process_frame(frame, direction)
