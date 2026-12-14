"""Tests for the login page: the template and its control flow (login-flow.mjs)."""
import asyncio
import pathlib
import re
import shutil
import subprocess
import unittest

import quart

from tests.test_app import load_app

TESTS_PATH = pathlib.Path(__file__).parent


class LoginFlowScriptTest(unittest.TestCase):
    """Run the JavaScript tests for login-flow.mjs under node."""

    @unittest.skipUnless(shutil.which('node'), 'node is not installed')
    def test_login_flow_mjs(self) -> None:
        res = subprocess.run(
            ['node', str(TESTS_PATH / 'login_flow_test.mjs')],
            capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


class LoginTemplateTest(unittest.TestCase):
    app: quart.Quart

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = load_app()

    def _get(self, path: str) -> tuple[int, str]:
        async def go():
            res = await self.app.test_client().get(path)
            return res.status_code, await res.get_data(as_text=True)
        return asyncio.run(go())

    def _script(self, path: str) -> str:
        status, body = self._get(path)
        self.assertEqual(status, 200)
        self.assertIn('id="login-error"', body)
        found = re.search(r'<script type="module">(.*?)</script>', body, re.S)
        assert found
        return found.group(1)

    def _check_guarded(self, script: str) -> None:
        # The Firebase code must not be a static import, and the page must not
        # call it directly: a failure there would stop the script.
        self.assertNotRegex(script, r'import\s*\{[^}]*\}\s*from\s*"/static/login\.mjs"')
        self.assertIn('import("/static/login.mjs")', script)
        self.assertNotIn('processRedirectResult', script)
        self.assertNotIn('attemptLogin', script)
        # The click handler is set before the first await.
        self.assertLess(script.index('window.loginWith ='), script.index('await '))

    def test_login_page(self) -> None:
        script = self._script('/login')
        self._check_guarded(script)
        self.assertIn('await startLoginPage(auth, ui)', script)
        self.assertIn("'/login/success'", script)

    def test_auth_login_page_with_pre_token(self) -> None:
        script = self._script('/auth/login?pre=abc123')
        self._check_guarded(script)
        self.assertIn('await startLoginPage(auth, ui)', script)
        self.assertIn("'/auth/success'", script)

    def test_auth_login_page_without_pre_token(self) -> None:
        script = self._script('/auth/login')
        self._check_guarded(script)
        self.assertNotIn('startLoginPage(auth, ui)', script)
        self.assertIn('tanco login', script)

    def test_static_modules_are_served(self) -> None:
        for name in ('login-flow.mjs', 'login.mjs'):
            status, _ = self._get(f'/static/{name}')
            self.assertEqual(status, 200, name)


if __name__ == '__main__':
    unittest.main()
