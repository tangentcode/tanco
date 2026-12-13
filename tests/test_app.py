"""Tests for the web server (tanco.app). No network: they use the quart test client."""
import asyncio
import os
import pathlib
import tempfile
import unittest

import quart
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

KEY_FILE = 'tanco_auth_key.pem'


def load_app() -> quart.Quart:
    """Import tanco.app with a throwaway signing key.

    tanco.app reads tanco_auth_key.pem from the current directory at import time.
    """
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    )
    old_cwd = os.getcwd()
    with tempfile.TemporaryDirectory() as tmp:
        pathlib.Path(tmp, KEY_FILE).write_bytes(pem)
        os.chdir(tmp)
        try:
            import tanco.app  # noqa: PLC0415
        finally:
            os.chdir(old_cwd)
    return tanco.app.app


class PlatonicFormatTest(unittest.TestCase):
    app: quart.Quart

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = load_app()

    def _get(self, path: str) -> tuple[int, str]:
        async def go():
            res = await self.app.test_client().get(path)
            return res.status_code, await res.get_data(as_text=True)
        return asyncio.run(go())

    def test_bad_format_suffix_gives_400(self) -> None:
        # This path raised NameError (HTTP 500) before the fix.
        status, body = self._get('/c.xml')
        self.assertEqual(status, 400)
        self.assertEqual(body, "bad format type: '.xml'")
