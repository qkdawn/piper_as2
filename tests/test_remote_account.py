import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from tests.as2_fixture import webrtc_imports

with webrtc_imports():
    import as2_config
    from as2_webrtc import remote


class AccountTests(IsolatedAsyncioTestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.env = Path(root.name)/".env"
        self.enterContext(patch.object(as2_config, "ENV_FILE", self.env))
        self.cloud = self.enterContext(patch.object(remote, "UnitreeCloud")).return_value
        self.cloud.list_devices.return_value = [Mock(series="AS2", sn="AS200001", alias="sim", online=True)]
        self.prepare = self.enterContext(patch.object(remote, "prepare", return_value=(
            "key", dict(realm="turn:example.org", user="user", passwd="temporary"))))
        self.exchange = self.enterContext(patch.object(remote, "exchange", return_value={"answer":"test"}))
        self.ws = AsyncMock()
        self.env.write_text("UNITREE_CLOUD_REGION=cn\nUNITREE_CLOUD_EMAIL=pilot@example.org\nUNITREE_CLOUD_PASSWORD=fake-only\n")
        self.data = dict(mode="STA-T", configured=True, progress=True)
        self.pick = {"serial":"AS200001"}
        self.sdp = {"sdp":"v=0\r\nm=application 9"}

    async def run_login(self):
        return await remote.negotiate(self.ws, self.data.copy(), lambda: None)

    async def test_configured_and_manual(self):
        self.assertEqual(as2_config.cloud_status(), dict(configured=True, region="cn", email="p***@example.org"))
        self.cloud.login_email.assert_not_called()
        self.ws.receive_json.side_effect = [self.pick,self.sdp]*2
        await self.run_login()
        self.cloud.login_email.assert_called_once_with("pilot@example.org","fake-only")
        self.assertNotIn("fake-only",str(self.ws.send_json.call_args_list))
        self.data = dict(mode="STA-T",region="global",email="other@example.org",password="temp")
        await self.run_login()
        self.cloud.login_email.assert_called_with("other@example.org","temp")
        self.assertEqual(as2_config.cloud_account()["password"],"fake-only")
        self.env.unlink()
        self.assertEqual(as2_config.cloud_status(),{"configured":False})

    async def test_devices(self):
        self.cloud.list_devices.return_value.append(Mock(series="A2", sn="AS200002",alias="sim2", online=True))
        self.ws.receive_json.side_effect = [{"serial":"AS200002"},self.sdp]
        await self.run_login()
        self.assertEqual(self.prepare.call_args.args[1],"AS200002")
        self.cloud.list_devices.return_value = []
        with self.assertRaisesRegex(remote.InputError,"没有绑定"):
            await self.run_login()

    async def test_deadlines(self):
        for target, label in [(self.cloud.login_email,"登录"),(self.cloud.list_devices,"设备列表"),
                              (self.prepare,"中继"),(self.exchange,"会话描述")]:
            self.ws.receive_json.side_effect = [self.pick,self.sdp]
            target.side_effect = asyncio.TimeoutError()
            with self.assertRaisesRegex(remote.InputError,label+".*超时"):
                await self.run_login()
            target.side_effect = None
        for replies,label in [([],"选择设备"),([self.pick],"ICE")]:
            self.ws.receive_json.side_effect = replies+[asyncio.TimeoutError()]
            with self.assertRaisesRegex(remote.InputError,label+".*超时"):
                await self.run_login()
