from math import isfinite

from unitree_webrtc_sdk.as2.sport.sport_client import AsyncSportClient as _Sport
from unitree_webrtc_sdk.rpc.client import make_blocking

from .sport_api import SPORT_API_ID_BACKFLIP, SPORT_API_ID_BODYPOSITION, SPORT_API_ID_FRONTFLIP


class AsyncSportClient(_Sport):
    """AS2 sport client. SDK2 registration alone does not establish firmware support."""

    def Init(self):
        super().Init()
        for api in (SPORT_API_ID_BODYPOSITION, SPORT_API_ID_FRONTFLIP, SPORT_API_ID_BACKFLIP):
            self._RegistApi(api, 0)

    async def BodyPosition(self, x: float, y: float, z: float, yaw: float) -> int:
        """Request a body pose (1009). A zero code does not confirm displacement."""
        pose = {"x": float(x), "y": float(y), "z": float(z), "yaw": float(yaw)}
        if not all(map(isfinite, pose.values())):
            raise ValueError("BodyPosition requires finite coordinates and yaw")
        return await self._CallCode(SPORT_API_ID_BODYPOSITION, pose)

    async def FrontFlip(self) -> int:
        """Request SDK2 front flip (1020). WebRTC support is unverified."""
        return await self._CallCode(SPORT_API_ID_FRONTFLIP)

    async def BackFlip(self) -> int:
        """Request SDK2 back flip (1021). WebRTC support is unverified."""
        return await self._CallCode(SPORT_API_ID_BACKFLIP)

    # Bind the coroutine directly. Calling another public method through self
    # would re-enter the blocking wrapper on the connection's event loop.
    Handshake = _Sport.HandShake
    SetAutoRecovery = _Sport.SetAutoRecover


SportClient = make_blocking(AsyncSportClient)
