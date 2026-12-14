import io
import os
import pathlib
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import MagicMock, patch

TESTS_PATH = pathlib.Path(__file__).parent
TANCO_SDB_PATH = TESTS_PATH / 'tanco.sdb'
os.environ['TANCO_SDB_PATH'] = str(TANCO_SDB_PATH)
TANCO_SERVER = 'fake://invalid url/'

import tanco.client  # noqa: E402
import tanco.database  # noqa: E402
import tanco.driver  # noqa: E402
import tanco.orgtest  # noqa: E402

class BasicTest(unittest.TestCase):
    def setUp(self) -> None:
        TANCO_SDB_PATH.unlink(missing_ok=True)
        tanco.database.ensure_sdb()
        with tanco.database.begin() as conn:
            cur = conn.execute('insert into servers (url, name, info) values (?, ?, ?)',
                    (TANCO_SERVER, 'fakeserver', 'fake'))
            sid = cur.lastrowid
            cur = conn.execute('insert into users (sid, authid, username) values (?, ?, ?)',
                    (sid, 'fakeauthid', 'fakeuser'))
            uid = cur.lastrowid
            conn.execute('insert into tokens (uid, jwt) values (?, ?)', (uid, 'fakejwt'))

    def tearDown(self) -> None:
        TANCO_SDB_PATH.unlink()

    def test_auth(self) -> None:
        client = tanco.client.TancoClient(TANCO_SERVER)
        assert client.whoami()['username'] == 'fakeuser'


class OrgTestParserTest(unittest.TestCase):

    def _parse_org(self, content):
        with tempfile.NamedTemporaryFile(mode='w', suffix='.org', delete=False) as f:
            f.write(content)
            f.flush()
            try:
                return tanco.orgtest.read_challenge(f.name)
            finally:
                os.unlink(f.name)

    def test_invalid_test_name_rejected(self):
        org = (
            '#+tanco-format: 0.2\n'
            '#+name: test-challenge\n'
            '** TEST foo.?? : this test name is bad\n'
            '#+begin_src\n'
            '> q\n'
            '#+end_src\n'
        )
        with self.assertRaises(ValueError, msg='should reject test name with invalid characters'):
            self._parse_org(org)

    def test_valid_test_names_accepted(self):
        org = (
            '#+tanco-format: 0.2\n'
            '#+name: test-challenge\n'
            '** TEST foo.bar-1 : a fine test\n'
            '#+begin_src\n'
            '> q\n'
            '#+end_src\n'
            '** TEST baz_2.A : another fine test\n'
            '#+begin_src\n'
            '> q\n'
            '#+end_src\n'
        )
        c = self._parse_org(org)
        self.assertEqual(len(c.tests), 2)
        self.assertEqual(c.tests[0].name, 'foo.bar-1')
        self.assertEqual(c.tests[1].name, 'baz_2.A')


def _v01(*names):
    """Make a v0.1 org file (as lines) with one test for each name."""
    out = ['#+title: sample\n', '#+name: sample\n', '\n']
    for n, name in enumerate(names):
        out += [f'** TODO test {n}\n', f'#+name: {name}\n', '#+begin_src\n',
                f'> {n}\n', f'out {n}\n', '#+end_src\n', '\n']
    return out


class MigrateNameTest(unittest.TestCase):
    """Migrated test names must stay unique, or the import loses tests."""

    def _migrate(self, *names):
        lines = tanco.driver._migrate_org_file(_v01(*names))
        with tempfile.NamedTemporaryFile(mode='w', suffix='.org', delete=False) as f:
            f.writelines(lines)
        try:
            challenge = tanco.orgtest.read_challenge(f.name)
        finally:
            os.unlink(f.name)
        return [t.name for t in challenge.tests]

    def test_illegal_name_collides_with_later_legal_name(self):
        # consecutive collision: the parser dropped the second test silently
        self.assertEqual(self._migrate('move/<', 'move-lt'), ['move-lt-2', 'move-lt'])

    def test_illegal_name_collides_with_earlier_legal_name(self):
        self.assertEqual(self._migrate('move-lt', 'other', 'move/<'), ['move-lt', 'other', 'move-lt-2'])

    def test_two_illegal_names_collide(self):
        self.assertEqual(self._migrate('a b', 'x', 'a/b'), ['a-b', 'x', 'a-b-2'])

    def test_suffixed_name_collides_with_legal_name(self):
        self.assertEqual(self._migrate('a b', 'a/b', 'a-b-2'), ['a-b', 'a-b-3', 'a-b-2'])

    def test_special_case_collides_with_legal_name(self):
        self.assertEqual(self._migrate('nudge.left', 'nudge.<', 'nudge.>'),
                         ['nudge.left', 'nudge.left-2', 'nudge.right'])

    def test_names_with_no_legal_characters(self):
        self.assertEqual(self._migrate('??', '!!'), ['unnamed', 'unnamed-2'])

    def test_duplicate_legal_name_rejected(self):
        with self.assertRaises(ValueError):
            tanco.driver._migrate_org_file(_v01('same', 'other', 'same'))

    def test_names_without_collision_unchanged(self):
        self.assertEqual(self._migrate('io.q', 'nudge.<', 'nudge.>'), ['io.q', 'nudge.left', 'nudge.right'])


class DriverNextTest(unittest.TestCase):
    """Regression: tanco next/show must not IndexError when no attempt is active."""

    def setUp(self) -> None:
        TANCO_SDB_PATH.unlink(missing_ok=True)
        tanco.database.ensure_sdb()
        with tanco.database.begin() as conn:
            cur = conn.execute(
                'insert into servers (url, name, info) values (?, ?, ?)',
                (TANCO_SERVER, 'fakeserver', 'fake'))
            sid = cur.lastrowid
            cur = conn.execute(
                'insert into users (sid, authid, username) values (?, ?, ?)',
                (sid, 'fakeauthid', 'fakeuser'))
            uid = cur.lastrowid
            conn.execute('insert into tokens (uid, jwt) values (?, ?)', (uid, 'fakejwt'))
        self._old_cwd = os.getcwd()

    def tearDown(self) -> None:
        os.chdir(self._old_cwd)
        TANCO_SDB_PATH.unlink(missing_ok=True)

    def _run_in_empty_project(self, method_name: str) -> str:
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            d = tanco.driver.TancoDriver()
            with redirect_stdout(buf):
                getattr(d, method_name)('')
            os.chdir(self._old_cwd)
        return buf.getvalue()

    def test_next_no_active_attempt_prints_friendly_message(self) -> None:
        out = self._run_in_empty_project('do_next')
        self.assertIn('No active attempt', out)
        self.assertIn('tanco init', out)

    def test_show_no_active_attempt_prints_friendly_message(self) -> None:
        out = self._run_in_empty_project('do_show')
        self.assertIn('No active attempt', out)
        self.assertIn('tanco init', out)

    def test_login_prints_oauth_url(self) -> None:
        d = tanco.driver.TancoDriver()
        d.client = MagicMock()
        d.client.whoami.return_value = None
        d.client.url = 'https://example.test/'
        d.client.get_pre_token.return_value = 'PRETOKEN'
        d.client.get_jwt.side_effect = RuntimeError('stop-after-print')

        buf = io.StringIO()
        with patch('tanco.driver.webbrowser.open', return_value=False) as open_mock, \
             patch('tanco.driver.db.get_server_id', return_value=1):
            with redirect_stdout(buf):
                try:
                    d.do_login('')
                except RuntimeError as e:
                    self.assertEqual(str(e), 'stop-after-print')

        out = buf.getvalue()
        self.assertIn('https://example.test/auth/login?pre=PRETOKEN', out)
        open_mock.assert_called_once_with('https://example.test/auth/login?pre=PRETOKEN')
