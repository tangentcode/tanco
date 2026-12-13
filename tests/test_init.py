"""Tests for `tanco init` and its `--dir` flag. No network: the client calls are stubbed."""
import contextlib
import io
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

import tanco.client
import tanco.database
import tanco.driver

TANCO_SERVER = 'fake://invalid url/'
CHALLENGES = [{'name': 'alpha', 'title': 'Alpha'}, {'name': 'beta', 'title': 'Beta'}]


class InitTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name).resolve()
        # a scratch database, so the tests never touch the real one
        patch = mock.patch.object(tanco.database, 'SDB_PATH', self.root / 'tanco.sdb')
        patch.start()
        self.addCleanup(patch.stop)
        with contextlib.redirect_stdout(io.StringIO()):
            tanco.database.ensure_sdb()
        self.cwd = self.root / 'cwd'
        self.cwd.mkdir()
        old_cwd = os.getcwd()
        self.addCleanup(os.chdir, old_cwd)
        os.chdir(self.cwd)
        self.login()
        self.driver = tanco.driver.TancoDriver()
        self.driver.client = tanco.client.TancoClient(TANCO_SERVER)
        self.driver.client.list_challenges = mock.Mock(return_value=CHALLENGES)  # type: ignore[method-assign]
        self.driver.client.attempt = mock.Mock(side_effect=['attempt-code', 'second-code'])  # type: ignore[method-assign]

    @staticmethod
    def login() -> None:
        with tanco.database.begin() as conn:
            cur = conn.execute('insert into servers (url, name, info) values (?, ?, ?)',
                    (TANCO_SERVER, 'fakeserver', 'fake'))
            cur = conn.execute('insert into users (sid, authid, username) values (?, ?, ?)',
                    (cur.lastrowid, 'fakeauthid', 'fakeuser'))
            conn.execute('insert into tokens (uid, jwt) values (?, ?)', (cur.lastrowid, 'fakejwt'))

    def init(self, arg: str) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.driver.onecmd('init ' + arg)
        return out.getvalue()

    @staticmethod
    def attempt_in(path: pathlib.Path) -> str:
        return json.loads((path / '.tanco').read_text()).get('attempt', '')

    def test_new_dir_is_created(self) -> None:
        target = self.root / 'a' / 'b' / 'proj'
        out = self.init(f'--dir {target} alpha')
        assert self.attempt_in(target) == 'attempt-code'
        assert not (self.cwd / '.tanco').exists()
        assert str(target) in out
        assert f'cd {target}' in out
        self.driver.client.attempt.assert_called_once_with('alpha')  # type: ignore[attr-defined]

    def test_short_flag_and_relative_dir(self) -> None:
        out = self.init('-d sub/proj 1')
        assert self.attempt_in(self.cwd / 'sub' / 'proj') == 'attempt-code'
        assert not (self.cwd / '.tanco').exists()
        assert str(self.cwd / 'sub' / 'proj') in out
        assert 'cd sub/proj' in out
        self.driver.client.attempt.assert_called_once_with('beta')  # type: ignore[attr-defined]

    def test_flag_after_challenge(self) -> None:
        self.init('alpha --dir=late')
        assert self.attempt_in(self.cwd / 'late') == 'attempt-code'
        assert not (self.cwd / '.tanco').exists()

    def test_existing_empty_dir(self) -> None:
        target = self.root / 'empty'
        target.mkdir()
        out = self.init(f'--dir {target} alpha')
        assert self.attempt_in(target) == 'attempt-code'
        assert str(target) in out

    def test_existing_initialized_dir_is_refused(self) -> None:
        target = self.root / 'used'
        self.init(f'--dir {target} alpha')
        before = (target / '.tanco').read_text()
        self.driver.client.attempt.reset_mock()  # type: ignore[attr-defined]
        out = self.init(f'--dir {target} beta')
        assert 'Already initialized.' in out
        assert (target / '.tanco').read_text() == before
        self.driver.client.attempt.assert_not_called()  # type: ignore[attr-defined]

    def test_initialized_cwd_is_refused(self) -> None:
        self.init('alpha')
        self.driver.client.attempt.reset_mock()  # type: ignore[attr-defined]
        out = self.init('beta')
        assert 'Already initialized.' in out
        self.driver.client.attempt.assert_not_called()  # type: ignore[attr-defined]

    def test_initialized_cwd_does_not_block_other_dir(self) -> None:
        self.init('alpha')
        out = self.init('--dir other beta')
        assert 'Already initialized.' not in out
        assert self.attempt_in(self.cwd / 'other') == 'second-code'
        assert self.attempt_in(self.cwd) == 'attempt-code'

    def test_no_flag_means_cwd(self) -> None:
        out = self.init('alpha')
        assert self.attempt_in(self.cwd) == 'attempt-code'
        assert [p.name for p in self.cwd.iterdir()] == ['.tanco']
        assert str(self.cwd) in out
        assert 'cd ' not in out

    def test_no_args_asks_for_challenge(self) -> None:
        with mock.patch('builtins.input', return_value='beta'):
            self.init('')
        assert self.attempt_in(self.cwd) == 'attempt-code'
        self.driver.client.attempt.assert_called_once_with('beta')  # type: ignore[attr-defined]

    def test_local_challenge_in_dir(self) -> None:
        self.init('--local -d loc')
        assert self.attempt_in(self.cwd / 'loc') == ''
        self.driver.client.attempt.assert_not_called()  # type: ignore[attr-defined]

    def test_dir_that_is_a_file_is_refused(self) -> None:
        (self.cwd / 'plain').write_text('x')
        out = self.init('--dir plain alpha')
        assert 'Cannot create directory' in out
        self.driver.client.attempt.assert_not_called()  # type: ignore[attr-defined]

    def test_not_logged_in_creates_nothing(self) -> None:
        tanco.database.commit('delete from tokens', [])
        out = self.init('--dir nope alpha')
        assert 'Please login first.' in out
        assert not (self.cwd / 'nope').exists()

    def main(self, *argv: str) -> str:
        """Run `tanco <argv>` through main(), as the command line does."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), \
                mock.patch('sys.argv', ['tanco', *argv]), \
                mock.patch.object(tanco.driver, 'TancoDriver', return_value=self.driver):
            tanco.driver.main()
        return out.getvalue()

    def test_main_keeps_dir_with_spaces(self) -> None:
        out = self.main('init', '--dir', 'my project', 'alpha')
        assert self.attempt_in(self.cwd / 'my project') == 'attempt-code'
        assert [p.name for p in self.cwd.iterdir()] == ['my project']
        assert "cd 'my project'" in out
        self.driver.client.attempt.assert_called_once_with('alpha')  # type: ignore[attr-defined]

    def test_main_dir_with_spaces_and_no_challenge(self) -> None:
        with mock.patch('builtins.input', return_value='beta'):
            self.main('init', '-d', 'my project')
        assert self.attempt_in(self.cwd / 'my project') == 'attempt-code'
        assert [p.name for p in self.cwd.iterdir()] == ['my project']
        self.driver.client.attempt.assert_called_once_with('beta')  # type: ignore[attr-defined]

    def test_main_keeps_quotes_and_backslashes_in_dir(self) -> None:
        name = "it's a \\ dir"
        self.main('init', '--dir', name, 'alpha')
        assert self.attempt_in(self.cwd / name) == 'attempt-code'

    def test_shell_splits_quoted_dir(self) -> None:
        self.init('--dir "my project" alpha')
        assert self.attempt_in(self.cwd / 'my project') == 'attempt-code'

    def test_main_run_keeps_shell_command_and_program_args(self) -> None:
        with mock.patch.object(tanco.driver, '_run_tests_with_error_handling') as run:
            self.main('run', '-t', 'my tests.org', '-c', 'python my_script.py', 'foo')
            cfg, names = run.call_args.args
            assert (cfg.test_path, cfg.program_args, names) == ('my tests.org', ['-c', 'python my_script.py'], ['foo'])
            self.main('run', '-t', 't.org', '--', './prog', 'a b', '')
            cfg, names = run.call_args.args
            assert (cfg.program_args, names) == (['./prog', 'a b', ''], None)

    def test_main_test_keeps_path_with_spaces(self) -> None:
        with mock.patch.object(tanco.driver, '_run_tests_with_error_handling') as run:
            self.main('test', '-t', 'my tests.org', 'foo')
            cfg, names = run.call_args.args
            assert (cfg.test_path, names) == ('my tests.org', ['foo'])

    def test_main_migrate_keeps_path_with_spaces(self) -> None:
        out = self.main('migrate', '--check', 'no such.org')
        assert 'no such.org' in out
        assert 'unrecognized arguments' not in out

    def test_main_check_keeps_program_args(self) -> None:
        with mock.patch.object(tanco.driver.runner, 'check') as check:
            self.main('check', './prog', 'a b')
            check.assert_called_once_with(['tanco', './prog', 'a b'])
            self.driver.onecmd('check ./prog  a b')
            check.assert_called_with(['tanco', './prog', 'a', 'b'])

    def test_cli_args_do_not_leak_to_later_commands(self) -> None:
        self.main('init', '--dir', 'my project', 'alpha')
        assert self.driver.cli_args is None
        assert self.driver.tokens('--dir "x y" alpha') == ['--dir', 'x y', 'alpha']

    def test_help_mentions_flag(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            tanco.driver.show_help()
        init_line = next(ln for ln in out.getvalue().splitlines() if ln.strip().startswith('init '))
        assert '--dir' in init_line
        assert '-d' in init_line
