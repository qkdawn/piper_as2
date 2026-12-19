"""Public SDK imports for standalone scripts run from the repository or web/."""
from unitree_webrtc_sdk.as2.audio.audio_client import AsyncAudioClient, AudioClient

if __package__ == "web.as2_webrtc":
    from ..control.sport_client import AsyncSportClient, SportClient
else:
    from control.sport_client import AsyncSportClient, SportClient

__all__ = ["AsyncAudioClient", "AudioClient", "AsyncSportClient", "SportClient"]
