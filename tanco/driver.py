#!/bin/env python
"""
command-line driver for tanco client.
"""
import argparse
import asyncio
import cmd as cmdlib
import os
import pprint
import re
import shlex
import sqlite3
import subprocess
import sys
import webbrowser

import jwt as jwtlib
import websockets as w

from . import database as db
from . import model as m
from . import orgtest, runner
from .client import TancoClient
from .model import Config, TestDescription

class TancoDriver(cmdlib.Cmd):
    prompt = 'tanco> '
    completekey = ''

    def __init__(self):
        super().__init__()
        self.result = None    # for passing data between commands
        self.client = TancoClient()
        self.target = None    # target program
        self.cmdqueue = ['']
        self.end_cmd = ';'
        self.end_out = ''
        self.output = ''
        self.cli_args = None  # (arg string, argv) of a command that came from the command line

    def run_argv(self, argv: list[str]):
        """Run one command from an argument list, and keep the argument boundaries.

        The shell that started tanco has already split the arguments. A join and
        a second split would break an argument that contains a space or a quote.
        """
        line = ' '.join(argv)
        self.cli_args = (' '.join(argv[1:]).strip(), list(argv[1:]))
        try:
            return self.onecmd(line)
        finally:
            self.cli_args = None

    def tokens(self, arg: str, split=shlex.split) -> list[str]:
        """Split a command argument string into tokens.

        For a command from the command line, return the original arguments.
        For a command typed in the tanco shell, split the string.
        """
        if self.cli_args and self.cli_args[0] == arg.strip():
            return list(self.cli_args[1])
        return split(arg) if arg else []

    # -- global database state --------------------------------

    def do_login(self, _arg):
        """Login to the server"""
        if who := self.client.whoami():
            print(f"Already logged in to {self.client.url} as {who['username']}.")
            return
        sid = db.get_server_id(self.client.url)
        pre = self.client.get_pre_token()
        url = self.client.url + 'auth/login?pre=' + pre
        # Always print the URL so headless / remote users can open it manually.
        print('Open this URL to log in:')
        print(url)
        if not webbrowser.open(url):
            print('(No browser available; open the URL above in any browser.)')
        jwt = self.client.get_jwt(pre=pre)
        data = jwtlib.JWT().decode(jwt, do_verify=False)  # TODO: verify
        uid = db.uid_from_tokendata(sid, data['authid'], data['username'])
        db.commit('insert into tokens (uid, jwt) values (?, ?)', [uid, jwt])

    def do_whoami(self, _arg):
        """Show the current user"""
        try:
            who = self.client.whoami()
        except LookupError as e:
            print(e)
            return
        print(f"logged in as {who['username']}" if who else 'not logged in.')

    @staticmethod
    def do_delete(arg):
        """Delete a challenge"""
        if not arg:
            print('Usage: `delete <challenge name>`')
            return
        old = db.query('select id from challenges where name=?', [arg])
        if not old:
            print(f'Sorry. Challenge "{arg}" does not exist in the database.')
            return
        old = old[0]['id']
        tx = db.begin()
        tx.execute('delete from tests where chid=?', [old])
        # TODO: tx.execute('delete from progress where chid=?', [old])
        tx.execute('delete from challenges where id=?', [old])
        tx.commit()
        print(f'Challenge "{arg}" deleted.')

    @staticmethod
    def do_import(arg):
        """Import a challenge"""
        if not arg:
            print('usage: import <challenge.org>')
            return
        if os.path.exists(arg):
            c = orgtest.read_challenge(arg)
            if not (sids := db.query('select id from servers where url=?', [c.server])):
                print(f'Sorry, server "{c.server}" is not in the database.')
                return
            sid = sids[0]['id']
            if db.query('select * from challenges where sid=? and name=?', [sid, c.name]):
                print(f'Sorry, challenge "{c.name}" already exists in the database.')
                print(f'Use `tanco delete {c.name}` if you want to replace it.')
                return
            tx = db.begin()
            cur = tx.execute('insert into challenges (sid, name, title) values (?, ?, ?)',
                             [sid, c.name, c.title])
            chid = cur.lastrowid
            for (i, t) in enumerate(c.tests):
                tx.execute("""
                    insert into tests (chid, name, head, body, grp, ilines, olines)
                    values (?, ?, ?, ?, ?, ?, ?)
                    """, [chid, t.name, t.head, t.body, i,
                          '\n'.join(t.ilines), '\n'.join(t.olines)])
            tx.commit()
            print(f'Challenge "{c.name}" imported with {len(c.tests)} tests.')

    def do_migrate(self, arg):
        """Migrate an org file from v0.1 to v0.2 format"""
        parser = argparse.ArgumentParser(prog='migrate', description='Migrate org file to v0.2 format')
        parser.add_argument('--check', action='store_true', help='Preview changes without modifying file')
        parser.add_argument('file', nargs='?', help='Org file to migrate')

        try:
            args = parser.parse_args(self.tokens(arg))
        except SystemExit:
            return

        if not args.file:
            print('Usage: migrate [--check] <file.org>')
            return

        if not os.path.exists(args.file):
            print(f'Error: File "{args.file}" not found.')
            return

        # Read and analyze the file
        with open(args.file) as f:
            lines = f.readlines()

        # Check if already v0.2
        for line in lines:
            if line.startswith('#+tanco-format:'):
                version = line.split(':', 1)[1].strip()
                if version == '0.2':
                    print(f'{args.file} is already in v0.2 format.')
                    return
                break

        # Perform migration
        try:
            migrated_lines = _migrate_org_file(lines)
        except ValueError as e:
            print(f'Error: cannot migrate {args.file}: {e}')
            return

        # Count changes
        num_tests = sum(1 for line in migrated_lines if re.match(r'\*+\s+TEST\s+', line.strip()))
        num_name_removed = sum(1 for i, line in enumerate(lines)
                              if line.strip().startswith('#+name:') and
                              any(i+j < len(lines) and lines[i+j].strip().startswith('#+begin_src')
                                  for j in range(1, min(10, len(lines)-i))))
        num_title_removed = sum(1 for line in lines if line.strip().startswith('= '))
        num_desc_removed = sum(1 for line in lines if line.strip().startswith(': '))

        # Show summary
        has_todo = any(line.strip().lower().startswith('#+todo:') for line in lines)
        print(f'{"Would migrate" if args.check else "Migrating"}: {args.file}')
        print('Changes:')
        print('  - Add #+tanco-format: 0.2 directive')
        if not has_todo:
            print('  - Add #+todo: TODO | DONE TEST directive')
        print(f'  - Migrate {num_tests} tests')
        print(f'  - Remove {num_name_removed} #+name: directives')
        print('  - Remove TODO/DONE from test headlines')
        print(f'  - Remove {num_title_removed} = title lines')
        print(f'  - Remove {num_desc_removed} : description lines')
        print('  - Move description text to test bodies')
        print()

        if args.check:
            # Show preview
            print('Preview (first 50 lines):')
            print('='*70)
            for line in migrated_lines[:50]:
                print(line, end='')
            if len(migrated_lines) > 50:
                print(f'\n... and {len(migrated_lines) - 50} more lines')
            print('='*70)
        else:
            # Create backup
            backup_path = args.file + '.bak'
            with open(backup_path, 'w') as f:
                f.writelines(lines)
            print(f'Created backup: {backup_path}')

            # Write migrated file
            with open(args.file, 'w') as f:
                f.writelines(migrated_lines)
            print(f'Migration complete: {args.file}')
            print()
            print('Verify with: tanco run --tests ' + args.file)

    def do_challenges(self, _arg):
        """List challenges"""
        print(f'Listing challenges from {self.client.url}')
        print()
        self.result = self.client.list_challenges()
        for c in self.result:
            print(f' {c["name"]:16} : {c["title"]}')
        print()

    # -- local project config ---------------------------------

    def do_init(self, arg: str):
        """Create .tanco file in current directory (or in `--dir <dir>` / `-d <dir>`, created if missing)"""
        parser = argparse.ArgumentParser(prog='init', description='Start a challenge in a directory')
        parser.add_argument('challenge', nargs='?', default='', help='Name or number of the challenge')
        parser.add_argument('-d', '--dir', default='',
                            help='Directory to initialize (created if missing). Default: current directory')
        parser.add_argument('--local', action='store_true', help='Start a local challenge')
        try:
            args = parser.parse_args(self.tokens(arg))
        except SystemExit:  # Prevent argparse from exiting the Cmd loop
            return
        arg = '--local' if args.local else args.challenge

        if not (who := self.client.whoami()):
            print('Please login first.')
            return

        if args.dir:
            try:
                os.makedirs(args.dir, exist_ok=True)
            except OSError as e:
                print(f"Cannot create directory '{args.dir}': {e}")
                return
        cfg_path = os.path.join(args.dir, '.tanco')

        if os.path.exists(cfg_path):
            cfg = runner.load_config(cfg_path)
            if cfg.attempt:
                print('Already initialized.')
                print(f"Remove the 'attempt' field from {cfg_path} if you")
                print('really want to run `tanco init` again.')
                return
        else:
            cfg = Config()

        if arg:
            self.result = self.client.list_challenges()
        else:
            self.do_challenges('')
        while not arg:
            print('Enter the name or number of the challenge you want to work on.')
            arg = input('> ')
        if arg.isdigit():
            try:
                arg = self.result[int(arg)]['name']
            except IndexError:
                print(f'Sorry, challenge number {arg} not found.')
                return
        if arg == '--local':
            print('starting local challenge.')
        else:
            match = [c for c in self.result if c['name'] == arg]
            if not match:
                print(f"Sorry, challenge '{arg}' not found.")
                return
            c = match[0]
            sid = db.get_server_id(self.client.url)
            db.commit("""insert or ignore into challenges
                (sid, name, title) values (?, ?, ?)
                """, [sid, c['name'], c['title']])
            chid = db.query('select id from challenges where name=?', [c['name']])[0]['id']
            # now we have arg = a valid challenge name on the server,
            # so we have to initialize the attempt on both the remote
            # and local databases.
            code = self.client.attempt(arg)
            uid = who['id']
            db.commit("""
                insert into attempts (uid, chid, code) values (?, ?, ?)
                """, [uid, chid, code])
            cfg.attempt = code
        with open(cfg_path, 'w') as f:
            f.write(cfg.to_json())
        print(f'Project initialized in {os.path.abspath(args.dir or os.curdir)}')
        if args.dir:
            print(f'Run `cd {shlex.quote(args.dir)}` to enter the project directory.')
        print('Edit .tanco to configure how to run your project.')
        print('Then run `tanco check` to make sure tanco can run your program.')

    def do_check(self, arg):
        """Check that the target program runs."""
        runner.check(['tanco', *self.tokens(arg, lambda a: [x for x in a.split(' ') if x != ''])])

    def do_show(self, arg=None):
        """Show a description of the current test."""
        cfg = runner.load_config()
        if not cfg.attempt:
            print('No active attempt.')
            print('Use `tanco init` to start a new attempt.')
            return
        try:
            state = db.current_state(cfg.attempt)
        except IndexError:
            print('No active attempt.')
            print('Use `tanco init` to start a new attempt.')
            return
        if state == 'start':
            print('You have not started the challenge yet.')
            print('Use `tanco check` to make sure your program runs.')
            print('Use `tanco next` to fetch the first test.')
            return
        tests = db.get_next_tests(cfg.attempt, cfg.uid)
        self.result = (cfg.attempt, tests)
        if tests:
            if arg == '-n':
                print('You already have the next test. Calling `tanco show`:')
                print()
            t = TestDescription(**tests[0])
            print(f'#[{t.name}]: {t.head}')
            print()
            print(t.body)
            print()
            print("Use 'tanco test' to run the tests.")
        elif arg == '-n':
            pass
        else:
            print('All known tests have passed.')
            print('Use `tanco test` to check that they still pass.')
            print('Use `tanco next` to fetch the next test.')

    @staticmethod
    def do_version(_arg):
        """Print tanco version (by calling `pip show tanco`) """
        subprocess.run(['pip', 'show', 'tanco'])

    @staticmethod
    def do_status(_arg):
        """print information about the current attempt"""
        cfg = runner.load_config()
        if not cfg.attempt:
            print('No attempt in progress.')
            print('Use `tanco init` to start a new attempt.')
            return
        try:
            s = db.current_status(cfg.attempt)
            print('server:', s['server'])
            print('attempt:', cfg.attempt)
            print('challenge:', s['challenge'])
            print(f"state: {s['state']} {s['focus'] or ''}")
        except LookupError:
            print('attempt: ', cfg.attempt)
            print('attempt (or corresponding challenge) not found in database.')
            print('consider running `tanco recover`')

    def do_next(self, _arg):
        """Fetch the next test from the server."""
        # TODO:  double check that all tests pass and repo is clean

        cfg = runner.load_config()
        if not cfg.attempt:
            print('No active attempt.')
            print('Use `tanco init` to start a new attempt.')
            return
        try:
            state = db.current_state(cfg.attempt)
        except IndexError:
            print('No active attempt.')
            print('Use `tanco init` to start a new attempt.')
            return
        if state == 'done':
            print('You have already completed the challenge!')
            return
        elif state != 'start':
            # use `tanco show` to see if we already have the next test:
            self.do_show('-n')
            (_attempt, known_tests) = self.result
            if known_tests:
                return

        # -- fetch the next test from the server
        tests = self.client.get_next(cfg.attempt)
        if not tests:
            print('You have completed the challenge!')
            db.set_attempt_state(cfg.uid, cfg.attempt, m.Transition.Done)
            # TODO: do something when you win
            return
        try:
            chid = db.challenge_from_attempt(cfg.attempt).id
            tx = db.begin()
            for t in tests:
                tx.execute("""
                    insert into tests (chid, name, head, body, grp, ord, ilines, olines)
                    values (?, ?, ?, ?, ?, ?, ?, ?)
                    """, [chid, t['name'], t['head'], t['body'], t['grp'], t['ord'],
                          t['ilines'], t['olines']])
            tx.commit()
            # have to do this second, or it'll transition to 'done'!!
            db.set_attempt_state(cfg.uid, cfg.attempt, m.Transition.Next)
        except sqlite3.IntegrityError as e:
            # this should not actually happen (because the 'show' call worked)
            # but just in case:
            print(e)

        self.do_show()

    def do_spawn(self, _arg):
        """Spawn the target program as a persistent process"""
        self.target = runner.spawn(runner.load_config())

    def ensure_target(self):
        if not self.target:
            self.do_spawn('')

    def do_send(self, msg, suppress=False):
        """Send a message to the target program and print its output"""
        self.ensure_target()
        if msg.endswith(self.end_cmd): msg = msg[:-1]
        self.target.stdin.write(msg + f'\n{self.end_cmd}\n')
        self.target.stdin.flush()
        lines = []
        for line in self.target.stdout:
            line = line.rstrip()
            if line == self.end_out:
                break
            else:
                lines.append(line)
        self.output = '\n'.join(lines)
        if not suppress:
            print(self.output)

    async def ws_talk(self, ws: w.WebSocketCommonProtocol):
        """communicate with a websocket for 'share' and 'bind' commands"""
        self.ensure_target()

        async for msg in ws:
            assert isinstance(msg, str)
            if self.end_cmd in msg:
                await ws.send("WARNING: ';' in message, ignoring")
                continue
            print('RECV:', msg)
            tokens = shlex.split(msg)
            if tokens:
                match tokens[0]:
                    case 'send':
                        cmd = shlex.join(tokens[1:])
                        self.do_send(cmd, suppress=True)
                        res = self.output
                    case 'test':
                        self.do_test('')
                        res = 'ran `tanco test`'
                    case 'next':
                        self.do_next('')
                        res = 'ran `tanco next`'
                    case 'spawn':
                        self.do_spawn('')
                        res = 'ran `tanco spawn`'
                    case _: res = 'ERROR: unknown command'
            else:
                res = 'RECV: ' + msg
            print('res:', res)
            await ws.send(res)

    def do_share(self, _arg):
        """hand control of your working directory over to the tanco server"""
        code = runner.load_config().attempt

        async def share():
            url = self.client.url.replace('http', 'ws', 1) + f'a/{code}/share'
            print(f'connecting to {url}')
            ws = await w.connect(url)
            assert 'hello' == await ws.recv()
            print('connected!')
            await self.ws_talk(ws)

        asyncio.run(share())

    def do_bind(self, arg):
        """serve target program on a given port (default 1234)"""
        port = int(arg) if arg else 1234

        async def bind():
            async with w.serve(self.ws_talk, 'localhost', port):
                print('serving websocket on port', port)
                print('you can talk to it with:')
                print(f'python -m websockets ws://localhost:{port}/')
                await asyncio.Future()

        asyncio.run(bind())

    def do_test(self, arg):
        """Run the tests.
        Usage: test [-t / --tests ORG_FILE] [TEST_NAMES...]
        """
        parser = argparse.ArgumentParser(prog='test', description='Run tanco tests')
        parser.add_argument('-t', '--tests', help='Path to org file containing tests')
        parser.add_argument('test_names', nargs='*', help='Specific test names to run')

        try:
            args = parser.parse_args(self.tokens(arg))
        except SystemExit:
            return

        # Load config and override test_path if -t is provided
        cfg = runner.load_config()
        if args.tests:
            cfg.test_path = args.tests

        names = args.test_names or None
        _run_tests_with_error_handling(cfg, names)

    @staticmethod
    def do_q(_arg):
        """Exit the shell."""
        return True

    @staticmethod
    def do_EOF(_arg):
        """Exit when ^D pressed or EOF reached"""
        return True

    def do_run(self, arg):
        """Run tests from an org file or from the database
        Usage: run [-t / --tests ORG_FILE] [-c COMMAND] [-v / --verbose] [TEST_NAMES...] [-- PROGRAM_ARGS...]
        """
        parser = argparse.ArgumentParser(prog='run', description='Run tanco tests')
        parser.add_argument('-t', '--tests', help='Path to org file containing tests')
        parser.add_argument('-c', help="Run command via shell (e.g. -c 'python script.py')")
        parser.add_argument('-v', '--verbose', action='store_true', help='Print configuration before running tests')
        parser.add_argument('test_names', nargs='*', help='Specific test names to run')

        # Split on '--' to separate tanco args from program args
        tokens = self.tokens(arg)
        if '--' in tokens:
            sep = tokens.index('--')
            tanco_args = tokens[:sep]
            program_args = tokens[sep + 1:]
        else:
            tanco_args = tokens
            program_args = []

        try:
            args = parser.parse_args(tanco_args)
        except SystemExit: # Prevent argparse from exiting the Cmd loop
             return

        cfg = runner.load_config()

        if args.tests:
            cfg.test_path = args.tests
            cfg.attempt = None  # Don't use database when running from org file

        if args.c:
            cfg.use_shell = True
            cfg.program_args = ['-c', args.c]
        elif program_args:
            cfg.program_args = program_args
            cfg.use_shell = False
        elif not args.tests:
            # No program override; use .tanco defaults
            pass

        # Dump config if verbose flag is set
        if args.verbose:
            print('--- Tanco Configuration ---')
            pprint.pprint(cfg)
            print('---------------------------')

        names = args.test_names or None
        _run_tests_with_error_handling(cfg, names)


def _run_tests_with_error_handling(cfg, names=None):
    try:
        runner.run_tests(cfg, names)
    except runner.NoTestPlanError:
        runner.error(cfg, ['No challenge selected.',
                          'Use `tanco init`, `tanco test -t file.org`, or set TEST_PLAN environment variable.'])
    except runner.NoTestsFoundError as e:
        runner.error(cfg, [str(e),
                          '',
                          'For org files, tests should be defined using:',
                          '  ** TEST testname : title',
                          '  #+begin_src',
                          '  > input line',
                          '  expected output',
                          '  #+end_src'])
    except FileNotFoundError as e:
        runner.error(cfg, [f'Test file not found: {e.filename}',
                          '',
                          'Make sure the path is correct and the file exists.'])
    except runner.StopTesting:
        pass
    except Exception:
        runner.handle_unexpected_error(cfg)


def _sanitize_test_name(name):
    """Rewrite v0.1 names that are illegal in v0.2 (only [a-zA-Z0-9._-] allowed)."""
    # learntris-classic used nudge.< / nudge.> for left/right key tests
    replacements = {
        'nudge.<': 'nudge.left',
        'nudge.>': 'nudge.right',
    }
    if name in replacements:
        return replacements[name]
    if re.match(r'^[a-zA-Z0-9._\-]+$', name):
        return name
    table = str.maketrans({'<': 'lt', '>': 'gt', '/': '-', ' ': '-'})
    cleaned = name.translate(table)
    cleaned = re.sub(r'[^a-zA-Z0-9._\-]', '', cleaned)
    return cleaned or 'unnamed'


_VALID_TEST_NAME = re.compile(r'^[a-zA-Z0-9._\-]+$')


def _unique_test_name(name, used, reserved):
    """Give the v0.2 name for a v0.1 test name, and record it in `used`.

    A legal name stays as it is. A second test with the same legal name is an
    error, because a rename would hide a defect in the source file.
    An illegal name is sanitized. If the result is already in `used`, or is in
    `reserved` (the legal names of the file, which must keep their names), it
    gets a numeric suffix: name-2, name-3, ...
    """
    if _VALID_TEST_NAME.match(name):
        if name in used:
            raise ValueError(f'duplicate test name {name!r}')
        used.add(name)
        return name
    base = _sanitize_test_name(name)
    candidate = base
    n = 2
    while candidate in used or candidate in reserved:
        candidate = f'{base}-{n}'
        n += 1
    used.add(candidate)
    return candidate


def _migrate_org_file(lines):
    """Migrate org file lines from v0.1 to v0.2 format."""
    migrated = []
    i = 0
    format_added = False
    todo_added = False
    # Names that the migrated tests have so far, and the legal names of the
    # file. A sanitized name must not collide with one or the other.
    used_names = set()
    reserved_names = set()
    for ln in lines:
        if ln.strip().startswith('#+name:'):
            value = ln.strip().split(':', 1)[1].strip()
            if _VALID_TEST_NAME.match(value):
                reserved_names.add(value)

    while i < len(lines):
        line = lines[i]

        # Add format directive after #+title: or #+server:
        if not format_added and line.startswith(('#+title:', '#+server:')):
            migrated.append(line)
            i += 1
            migrated.append('#+tanco-format: 0.2\n')
            format_added = True
            continue

        # Handle top-level #+name: (challenge name, not test)
        if not format_added and line.startswith('#+name:'):
            # Check if next non-blank line is #+begin_src (would be a test)
            is_test = False
            for j in range(i+1, min(i+5, len(lines))):
                if lines[j].startswith('#+begin_src'):
                    is_test = True
                    break
                elif lines[j].strip() and not lines[j].strip() == '':
                    break
            if not is_test:
                # This is challenge name
                migrated.append('#+tanco-format: 0.2\n')
                migrated.append(line)
                format_added = True
                i += 1
                continue

        if not format_added and i == 0:
            migrated.append('#+tanco-format: 0.2\n')
            format_added = True

        # Add #+todo: when we hit the first headline
        if format_added and not todo_added and line.startswith('*'):
            has_todo = any(ln.strip().lower().startswith('#+todo:') for ln in lines)
            if not has_todo:
                migrated.append('#+todo: TODO | DONE TEST\n')
                migrated.append('\n')
            todo_added = True

        # Test headline: #+name: anywhere before the next headline
        if line.startswith('*'):
            test_name = None
            name_idx = None
            for j in range(i+1, len(lines)):
                if lines[j].startswith('*'):
                    break
                if lines[j].strip().startswith('#+name:'):
                    test_name = lines[j].strip().split(':', 1)[1].strip()
                    name_idx = j
                    break

            if test_name:
                match = re.match(r'^(\*+)\s*(?:TODO|DONE)?\s*(.*)$', line)
                stars = match.group(1) if match else '**'
                headline_text = match.group(2).strip() if match and match.group(2) else ''

                begin_idx = None
                for j in range(i+1, len(lines)):
                    if lines[j].startswith('*'):
                        break
                    if lines[j].startswith('#+begin_src'):
                        begin_idx = j
                        break

                if begin_idx is not None:
                    title = None
                    desc_lines = []
                    test_content = []

                    end_idx = begin_idx + 1
                    while end_idx < len(lines) and not lines[end_idx].startswith('#+end_src'):
                        stripped = lines[end_idx].strip()
                        if stripped.startswith('= '):
                            title = stripped[2:]
                        elif stripped == ':' or stripped.startswith(': '):
                            desc_lines.append(stripped[2:] if len(stripped) > 2 else '')
                        else:
                            test_content.append(lines[end_idx])
                        end_idx += 1

                    # Preserve prose between headline and #+begin_src (except #+name:)
                    pre_src = []
                    for j in range(i+1, begin_idx):
                        if j == name_idx:
                            continue
                        pre_src.append(lines[j])

                    if title and ':' in title:
                        final_title = title.split(':', 1)[1].strip()
                    else:
                        final_title = title if title else headline_text

                    safe_name = _unique_test_name(test_name, used_names, reserved_names)

                    if final_title:
                        migrated.append(f'{stars} TEST {safe_name} : {final_title}\n')
                    else:
                        migrated.append(f'{stars} TEST {safe_name}\n')

                    if safe_name != test_name:
                        migrated.append(f'# migrated from #+name: {test_name}\n')

                    for pre in pre_src:
                        migrated.append(pre)

                    migrated.append(lines[begin_idx])

                    for content_line in test_content:
                        migrated.append(content_line)

                    if end_idx < len(lines):
                        migrated.append(lines[end_idx])

                    if desc_lines:
                        migrated.append('\n')
                        for desc in desc_lines:
                            migrated.append(desc + '\n')

                    i = end_idx + 1
                    continue

        migrated.append(line)
        i += 1

    return migrated


def show_help():
    print('tanco command line client')
    print()
    print('usage: tanco [command]')
    print()
    print('available commands:')
    print()
    data = [(meth[3:], getattr(TancoDriver, meth).__doc__)
            for meth in dir(TancoDriver)
            if meth.startswith('do_')]
    data.append(['shell', 'Run an interactive shell'])
    for cmd, doc in data:
        if cmd in ('EOF', 'help', 'q'): continue
        print('  %-16s:  %s' % (cmd, doc))


def main():
    db.ensure_sdb()
    d = TancoDriver()
    if '-q' in sys.argv:
        sys.argv.remove('-q')
        d.prompt = ''
    if len(sys.argv) > 1:
        cmd = sys.argv[1]
        if cmd == 'shell': d.cmdloop()
        else: d.run_argv(sys.argv[1:])
    else: show_help()
    sys.stderr.close()   # suppress warning on timeout when self-testing


if __name__ == '__main__':
    main()
