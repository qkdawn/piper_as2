"""Preserve the published standalone audio client import."""
if __package__ == "web.as2_webrtc.audio":
    from ...communication.audio.audio_client import AsyncAudioClient, AudioClient
else:
    from communication.audio.audio_client import AsyncAudioClient, AudioClient

__all__ = ["AsyncAudioClient", "AudioClient"]
