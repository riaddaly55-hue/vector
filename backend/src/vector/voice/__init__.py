"""Voice intelligence (Phase C Day 3): listening, recognition, the selected voice, and the
turn-taking that connects them to the Core Intelligence Engine.

Layering: ``vector.api`` -> ``vector.voice`` -> ``vector.core``. Voice never reasons on its own:
every recognised utterance becomes an ordinary :class:`vector.core.ChatCommand`, so Understanding,
routing, Guardian and verification apply exactly as they do to typed text.

Pieces, each behind a port (``vector.voice.ports``) so that local, cloud and hybrid implementations
can be swapped explicitly:

- audio framing and PCM (``audio``), pure Python;
- voice activity detection: Silero VAD on ONNX Runtime (``vad``) and the endpointer (``endpoint``);
- wake phrase (``wake``): a configurable phrase spotted locally;
- speech recognition: Whisper through faster-whisper (``stt``);
- speech synthesis: the selected voice, Supertonic 3 M3, on ONNX Runtime (``tts``);
- the conversation manager (``session``) with barge-in, and the service (``service``) that owns the
  models, the privacy state and the configuration.

The model libraries (numpy, onnxruntime, faster-whisper) are the optional ``voice`` extra and are
imported only by the adapters, at load time.
"""

from vector.voice.ports import (
    AudioChunk,
    Transcript,
    VoiceUnavailable,
)

__all__ = ["AudioChunk", "Transcript", "VoiceUnavailable"]
