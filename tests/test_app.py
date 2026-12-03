"""Tests for `autodev.py app`, run as a subprocess the way the verifier runs it.

Run: python3 -m unittest tests.test_app -v   (from the repo root)

The "app" is a tiny server written with Python's standard library in a temp
dir, started by a throwaway run recipe: one that becomes ready, one that never
does, one that exits, one that ignores the stop signal, one that puts itself
in the background. No test starts a real framework.
"""

import fcntl
import hashlib
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "auto-dev" / "scripts"
AUTODEV = SCRIPTS / "autodev.py"

ENV = {
    **os.environ,
    "GIT_AUTHOR_NAME": "test", "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "test", "GIT_COMMITTER_EMAIL": "test@example.com",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
}

# The app: serves /health and /greet on a free port, and writes the port and
# its pid beside itself. Flags pick how it misbehaves.
SERVER = """\
import http.server, os, signal, sys, time
here = os.path.dirname(os.path.abspath(__file__))
flags = sys.argv[1:]
if "--exit" in flags:
    print("boom: the database is not reachable")
    sys.exit(3)
if "--daemon" in flags:  # leave the group the start command got, as a daemon does
    if os.fork():
        sys.exit(0)
    os.setsid()
    if os.fork():
        os._exit(0)
if "--ignore-term" in flags:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
open(os.path.join(here, "pid"), "w").write(str(os.getpid()))
if "--never-ready" in flags:
    print("starting, slowly", flush=True)
    time.sleep(300)

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"hello from the running app" if self.path == "/greet" else b"ok"
        self.send_response(200 if self.path in ("/health", "/greet") else 404)
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *args):
        pass

server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
open(os.path.join(here, "port"), "w").write(str(server.server_port))
print("listening", flush=True)
server.serve_forever()
"""

# The request tool: GET <path> from the app; exit 0 on a 200. `--shot` leaves a
# file in the condition's evidence folder; `--sleep <s>` waits first.
CLIENT = """\
import os, sys, time, urllib.request
here = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
if "--sleep" in args:
    time.sleep(float(args[args.index("--sleep") + 1]))
try:
    port = open(os.path.join(here, "port")).read().strip()
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{args[0]}", timeout=5) as r:
        print(r.status, r.read().decode())
except Exception as exc:
    print("no answer:", exc)
    sys.exit(1)
if "--shot" in args:
    open(os.path.join(os.environ["AUTO_DEV_EVIDENCE_DIR"], "shot.txt"), "w").write("seen")
"""

PLAN = """\
# Spec

## Conditions
1. The app greets a caller.
   - Example: Given the app is up, when /greet is requested, then it says hello.
   - Edge: none
   - Verify by: end-to-end
2. An overdue todo is flagged.
   - Example: Given a past due date, when listed, then it is flagged.
   - Edge: none
   - Verify by: unit
"""


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:  # a zombie nobody reaped is not running
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[-1].split()[0] != "Z"
    except OSError:
        return True


class AppCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.addCleanup(self.kill_app)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        (self.bin / "server.py").write_text(SERVER)
        (self.bin / "client.py").write_text(CLIENT)
        self.wt = self.tmp / "app"
        self.ad = self.wt / ".auto-dev"
        self.wt.mkdir()
        self.git("init", "-q", "-b", "main")
        self.write(".gitignore", "build/\n")
        self.write("src/app.ts", "export const greeting = 'hello';\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")
        self.write(".auto-dev/.gitignore", "*\n")
        self.write(".auto-dev/PLAN.md", PLAN)
        self.py = shlex.quote(sys.executable)
        self.client = f"{self.py} {shlex.quote(str(self.bin / 'client.py'))}"
        self.set_recipe(self.recipe())

    def recipe(self, *flags, **more):
        server = f"{self.py} {shlex.quote(str(self.bin / 'server.py'))}"
        return {"start": " ".join([server, *flags]), "ready": f"{self.client} /health",
                "ready_timeout": 20,
                "exercise": {"address": "http://127.0.0.1", "request": f"{self.client} <args>"},
                **more}

    def set_recipe(self, recipe, origin="draft"):
        settings = {"gate": [{"kind": "test", "command": "true", "report": "TEST.md"}]}
        if recipe is not None:
            settings["run_recipe"] = recipe
        (self.ad / "state.json").write_text(json.dumps({
            "schema": 6, "worktree": str(self.wt), "repo": {"base": "main"},
            "settings": settings}))
        origin_file = self.ad / "profile-origin.json"
        if origin:
            origin_file.write_text(json.dumps({"kind": origin}))
        elif origin_file.exists():
            origin_file.unlink()

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.wt), *args], env=ENV,
                              capture_output=True, text=True, check=True).stdout

    def write(self, rel, text):
        path = self.wt / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def app(self, *args):
        cut = args.index("--") if "--" in args else len(args)
        return subprocess.run([sys.executable, str(AUTODEV), "app", *args[:cut], "--dir",
                               str(self.ad), *args[cut:]], capture_output=True, text=True,
                              cwd=self.tmp, env=ENV, check=False)

    def up(self, *args):
        return self.app("up", "--grace", "1", *args)

    def pid(self):
        try:
            return int((self.bin / "pid").read_text())
        except (OSError, ValueError):
            return None

    def kill_app(self):
        """Whatever a test left running: the holder, then the app."""
        for read in (lambda: int(self.session()["pid"]), self.pid):
            try:
                os.kill(read(), signal.SIGKILL)
            except (OSError, ValueError, TypeError, KeyError):
                pass

    def gone(self, pid, seconds=10):
        deadline = time.monotonic() + seconds
        while alive(pid) and time.monotonic() < deadline:
            time.sleep(0.1)
        return not alive(pid)

    def transcript(self):
        path = self.ad / "evidence" / "running" / "transcript.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()]

    def session(self):
        return json.loads((self.ad / "evidence" / "running" / "session.json").read_text())

    def ended(self, seconds=20):
        deadline = time.monotonic() + seconds
        while self.session().get("state") != "ended" and time.monotonic() < deadline:
            time.sleep(0.1)
        return self.session()


@unittest.skipIf(os.name == "nt", "the throwaway apps use fork and POSIX signals")
class AppUpDoDownTest(AppCase):
    def test_up_do_down_writes_a_transcript_and_stops_the_app(self):
        tree = subprocess.run([sys.executable, str(SCRIPTS / "check-fresh.py"),
                               "--print-tree", str(self.wt)], capture_output=True,
                              text=True, check=True).stdout.strip()
        r = self.up()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("UP: the app is ready"), r.stdout)
        self.assertIn(f"  tree: {tree}", r.stdout)
        self.assertIn("  way: request: ", r.stdout)
        pid = self.pid()
        self.assertTrue(alive(pid))
        r = self.app("do", "--condition", "1", "--expect", "a hello in the body", "--",
                     "/greet")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("/greet` exited 0", r.stdout.splitlines()[0])
        self.assertIn("  expected: a hello in the body", r.stdout)
        self.assertIn("200 hello from the running app", r.stdout)
        # A command that exits non-zero still ran: what came back is recorded.
        r = self.app("do", "--condition", "C1", "--expect", "a 200", "--", "/nope")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("RAN: "), r.stdout)
        r = self.app("down")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("DOWN: "), r.stdout)
        self.assertTrue(self.gone(pid))
        entries = self.transcript()
        steps = [e["step"] for e in entries]
        self.assertEqual(steps, ["tree", "ready-before", "start", "ready", "exercise",
                                 "exercise", "stopped", "ready-after", "end"])
        self.assertTrue(all(e["tree"] == tree and e["session"] == "s1" and e["at"]
                            for e in entries))
        ran = entries[4]
        self.assertEqual((ran["condition"], ran["expected"], ran["via"], ran["exit"]),
                         ("P1", "a hello in the body", "request", 0))
        self.assertLessEqual(ran["expected_at"], ran["at"])
        self.assertIn("200 hello from the running app", ran["tail"])
        self.assertEqual(Path(ran["output"]).read_text().strip(),
                         "200 hello from the running app")
        self.assertEqual((entries[5]["condition"], entries[5]["exit"]), ("P1", 1))  # `C1` too
        self.assertEqual(entries[1]["exit"], 1)  # nothing answered before the start
        self.assertNotEqual(entries[7]["exit"], 0)  # and nothing answers after the stop
        self.assertEqual(entries[-1]["outcome"], "stopped")
        # Nothing the session wrote is visible to git.
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_up_twice_reports_the_same_app_and_do_needs_one_up(self):
        r = self.app("do", "--condition", "1", "--expect", "x", "--", "/greet")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("the app is not up", r.stderr)
        self.assertEqual(self.up().returncode, 0)
        pid = self.pid()
        again = self.up()
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertIn("  session: s1", again.stdout)
        self.assertEqual(self.pid(), pid)
        self.assertEqual(self.app("down").returncode, 0)
        r = self.app("do", "--condition", "1", "--expect", "x", "--", "/greet")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def test_an_app_left_up_on_other_code_is_stopped_before_a_new_one_starts(self):
        self.assertEqual(self.up().returncode, 0)
        first = self.pid()
        self.write("src/app.ts", "export const greeting = 'hi';\n")
        r = self.up()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("  session: s2", r.stdout)
        self.assertTrue(self.gone(first))
        # The stop of the old one never puts back the edit made since.
        self.assertIn("'hi'", (self.wt / "src" / "app.ts").read_text())
        self.assertEqual(self.app("down").returncode, 0)

    def test_do_refuses_what_no_condition_names_and_a_missing_expectation(self):
        self.assertEqual(self.up().returncode, 0)
        for args, said in ((("--condition", "9", "--expect", "x"), "is not a condition"),
                           (("--condition", "1"), "needs --condition <id> and --expect"),
                           (("--condition", "1", "--expect", "  "), "--expect"),
                           (("--condition", "1", "--expect", "x", "--via", "browser"),
                            "no `browser` way")):
            r = self.app("do", *args, "--", "/greet")
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            self.assertIn(said, r.stderr)
        self.assertEqual(self.app("down").returncode, 0)
        self.assertNotIn("exercise", [e["step"] for e in self.transcript()])

    def test_do_times_out_and_lists_the_files_a_command_leaves(self):
        self.assertEqual(self.up().returncode, 0)
        r = self.app("do", "--condition", "1", "--expect", "x", "--timeout", "1", "--",
                     "/greet", "--sleep", "30")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("TIMED_OUT: "), r.stdout)
        r = self.app("do", "--condition", "1", "--expect", "x", "--", "/greet", "--shot")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        shot = self.ad / "evidence" / "running" / "P1" / "shot.txt"
        self.assertIn(f"  files: {shot}", r.stdout)
        self.assertEqual(self.app("down").returncode, 0)
        ran = [e for e in self.transcript() if e["step"] == "exercise"]
        self.assertEqual([e["exit"] for e in ran], [None, 0])
        self.assertEqual(ran[1]["files"], [str(shot)])
        # Each listed file's hash, as the command left it: a file changed
        # since is not what was observed.
        self.assertEqual(ran[1]["hashes"],
                         {str(shot): hashlib.sha256(shot.read_bytes()).hexdigest()})

    def test_an_argument_is_one_quoted_word_never_shell_syntax(self):
        self.assertEqual(self.up().returncode, 0)
        r = self.app("do", "--condition", "1", "--expect", "x", "--",
                     "/greet; touch pwned")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertFalse((self.wt / "pwned").exists())
        self.assertEqual(self.app("down").returncode, 0)

    def test_a_recipe_with_nothing_to_start_runs_its_command_line(self):
        self.set_recipe({"seed": [f"{self.py} -c \"print('built')\""],
                         "exercise": {"cli": f"{self.py} -c 'import sys; "
                                             f"print(sys.argv[1:])' <args>"}})
        r = self.up()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("nothing to start", r.stdout)
        r = self.app("do", "--condition", "2", "--expect", "the flag", "--", "list",
                     "--overdue")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("['list', '--overdue']", r.stdout)
        self.assertEqual(self.app("down").returncode, 0)
        self.assertEqual([e["step"] for e in self.transcript()],
                         ["tree", "seed", "exercise", "end"])

    def test_run_is_up_do_down_in_one_call(self):
        r = self.app("run", "--grace", "1", "--condition", "1", "--expect", "hello", "--",
                     "/greet")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        tokens = [ln.split(":")[0] for ln in r.stdout.splitlines() if ln[:1].isupper()]
        self.assertEqual(tokens, ["UP", "RAN", "DOWN"])
        self.assertTrue(self.gone(self.pid()))
        # An unknown condition is refused before anything starts.
        (self.bin / "pid").unlink()
        r = self.app("run", "--condition", "7", "--expect", "x", "--", "/greet")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIsNone(self.pid())


class AppNoRecipeTest(AppCase):
    def test_no_recipe_is_not_run_and_never_a_pass(self):
        for recipe, origin, said in (
                (None, "draft", "the profile has no run recipe"),
                ("none", "saved", "turned off"),
                # Nothing records that the user confirmed the profile's commands.
                (self.recipe(), None, "does not record that its profile is one the user"),
                # The repo's .auto-dev.yml is nobody's confirmation.
                (self.recipe(), "override", "does not record that its profile is one")):
            self.set_recipe(recipe, origin)
            for action in (("up",), ("down",),
                           ("do", "--condition", "1", "--expect", "x")):
                r = self.app(*action)
                self.assertEqual(r.returncode, 6, r.stdout + r.stderr)
                self.assertTrue(r.stdout.startswith("NO_RECIPE: not run: "), r.stdout)
                if os.name != "nt":  # there every reason is "POSIX only"
                    self.assertIn(said, r.stdout)
        self.assertIsNone(self.pid())
        self.assertFalse((self.ad / "evidence" / "running").exists())


@unittest.skipIf(os.name == "nt", "the throwaway apps use fork and POSIX signals")
class AppNotRunTest(AppCase):
    def test_a_malformed_recipe_is_never_run(self):
        self.set_recipe({"start": "true", "exercise": {"cli": "true"}})  # no `ready`
        r = self.up()
        self.assertEqual(r.returncode, 6, r.stdout + r.stderr)
        self.assertIn("malformed", r.stdout)

    def test_a_start_command_that_exits_names_the_blocker(self):
        self.set_recipe(self.recipe("--exit"))
        r = self.up()
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("NOT_STARTED: the start command"), r.stdout)
        self.assertIn("exited 3 before the app was ready", r.stdout)
        self.assertIn("boom: the database is not reachable", r.stdout)
        end = self.transcript()[-1]
        self.assertEqual((end["step"], end["outcome"]), ("end", "not_started"))
        self.assertIn("boom: the database is not reachable", end["lines"])
        # `down` says the same again, and `do` has no app to use.
        self.assertEqual(self.app("down").returncode, 2)
        r = self.app("do", "--condition", "1", "--expect", "x", "--", "/greet")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def test_an_app_that_never_becomes_ready_is_stopped(self):
        self.set_recipe(self.recipe("--never-ready", ready_timeout=3))
        r = self.up()
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("NOT_STARTED: the app never became ready", r.stdout)
        self.assertIn("did not exit 0 within 3s", r.stdout)
        self.assertIn("starting, slowly", r.stdout)
        self.assertTrue(self.gone(self.pid()))

    def test_up_after_starting_reports_the_same_app_and_never_starts_a_second(self):
        self.set_recipe(self.recipe("--never-ready", ready_timeout=4))
        r = self.up("--wait", "1")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("STARTING: "), r.stdout)
        self.ended()
        # The holder gave up with nobody watching: the next `up` says so, and
        # starts nothing; only the one after that starts anew.
        r = self.up()
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("NOT_STARTED: the app never became ready", r.stdout)
        self.assertEqual(self.session()["id"], "s1")
        r = self.up("--wait", "1")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertEqual(self.session()["id"], "s2")
        self.ended()

    def test_a_readiness_check_that_already_passes_starts_and_stops_nothing(self):
        other = subprocess.Popen([sys.executable, str(self.bin / "server.py")],
                                 stdout=subprocess.DEVNULL)
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        deadline = time.monotonic() + 10
        while not (self.bin / "port").exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        self.set_recipe(self.recipe(stop=f"{self.py} -c \"open('stop-ran', 'w')\""))
        r = self.up()
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("already passes before the app is started", r.stdout)
        self.assertIsNone(other.poll())  # someone else's app is left alone
        self.assertFalse((self.wt / "stop-ran").exists())
        self.assertEqual([e["step"] for e in self.transcript()],
                         ["tree", "ready-before", "end"])

    def test_a_failing_seed_or_sign_in_command_is_not_started(self):
        bad = f"{self.py} -c \"import sys; print('no seed data'); sys.exit(4)\""
        self.set_recipe(self.recipe(seed=[bad]))
        r = self.up()
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("the seed command", r.stdout)
        self.assertIn("no seed data", r.stdout)
        self.assertIsNone(self.pid())
        self.set_recipe(self.recipe(sign_in=[bad]))
        r = self.up()
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("the sign-in command", r.stdout)
        self.assertTrue(self.gone(self.pid()))

    def test_it_refuses_while_a_run_on_the_old_code_is_going(self):
        records = self.ad / "tmp" / "run" / "records"
        records.mkdir(parents=True)
        going = {"pid": os.getpid(), "old_code": True, "started": time.time(),
                 "command": "npm test"}
        (records / "1.json").write_text(json.dumps(going))
        r = self.up()
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("a run on the old code is going", r.stderr)
        self.assertIsNone(self.pid())
        # One that has ended, or a run on the new code, holds nothing back.
        (records / "1.json").write_text(json.dumps({**going, "token": "PASSED"}))
        (records / "2.json").write_text(json.dumps({**going, "old_code": False}))
        self.assertEqual(self.up().returncode, 0)
        self.assertEqual(self.app("down").returncode, 0)

    def test_it_refuses_while_a_mutation_run_may_have_a_mutant_in_the_tree(self):
        evidence = self.ad / "evidence"
        evidence.mkdir()
        (evidence / "mutants.json.backup").mkdir()
        r = self.up()
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("never runs on a tree that may hold a mutant", r.stderr)
        self.assertIsNone(self.pid())


@unittest.skipIf(os.name == "nt", "the throwaway apps use fork and POSIX signals")
class AppStopTest(AppCase):
    def test_an_app_that_ignores_the_stop_signal_is_killed(self):
        self.set_recipe(self.recipe("--ignore-term"))
        self.assertEqual(self.up().returncode, 0)
        pid = self.pid()
        r = self.app("down")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ignored SIGTERM for 1s and was killed", r.stdout)
        self.assertTrue(self.gone(pid, 1))

    def test_an_app_that_leaves_its_process_group_is_a_loud_stop_failure(self):
        self.set_recipe(self.recipe("--daemon"))
        self.assertEqual(self.up().returncode, 0)
        pid = self.pid()
        r = self.app("down")
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("STOP_FAILED: the app could not be stopped"),
                        r.stdout)
        self.assertIn("still passes after the stop", r.stdout)
        self.assertTrue(alive(pid))
        self.assertEqual(self.transcript()[-1]["outcome"], "stop_failed")
        # The start command had returned and left its group empty: that group's
        # id may be another program's by now, so nothing is signalled.
        stopped = next(e for e in self.transcript() if e["step"] == "stopped")
        self.assertIn("never signalled", stopped["how"])
        # Nothing new is started over an app that may still be running.
        r = self.up()
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertIn("still passes", r.stdout)
        self.assertEqual(self.session()["id"], "s1")
        os.kill(pid, signal.SIGKILL)
        self.assertTrue(self.gone(pid))
        r = self.up()  # gone now: the failed stop is settled, and a new one starts
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.session()["id"], "s2")
        self.assertEqual(self.app("down").returncode, 5)  # this one is a daemon too

    def test_the_recipes_stop_command_stops_a_daemon(self):
        stop = (f"{self.py} -c \"import os, signal; os.kill(int(open("
                f"'{self.bin / 'pid'}').read()), signal.SIGTERM)\"")
        self.set_recipe(self.recipe("--daemon", stop=stop))
        self.assertEqual(self.up().returncode, 0)
        pid = self.pid()
        r = self.app("down")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(self.gone(pid, 1))
        self.assertIn("stop", [e["step"] for e in self.transcript()])

    def test_a_stop_command_s_sigint_reaches_the_app(self):
        # The recipe's commands get the default signals, whatever the holder
        # does with its own: an app started with SIGINT ignored would not stop.
        stop = (f"{self.py} -c \"import os, signal; os.kill(int(open("
                f"'{self.bin / 'pid'}').read()), signal.SIGINT)\"")
        # It ignores SIGTERM, so only the stop command's SIGINT ends it in time.
        self.set_recipe(self.recipe("--ignore-term", stop=stop))
        self.assertEqual(self.up("--grace", "30").returncode, 0)
        pid = self.pid()
        began = time.monotonic()
        r = self.app("down")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertLess(time.monotonic() - began, 20)  # not the 30 s to SIGKILL
        self.assertTrue(self.gone(pid, 1))

    def test_down_still_stopping_is_exit_4_then_down(self):
        self.set_recipe(self.recipe("--ignore-term"))
        self.assertEqual(self.app("up", "--grace", "6").returncode, 0)
        pid = self.pid()
        r = self.app("down", "--wait", "1")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("STOPPING: "), r.stdout)
        r = self.app("down")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(self.gone(pid, 1))

    def test_down_needs_no_usable_recipe(self):
        self.assertEqual(self.up().returncode, 0)
        pid = self.pid()
        (self.ad / "profile-origin.json").unlink()  # the recipe became unusable
        self.assertEqual(self.app("do", "--condition", "1", "--expect", "x").returncode, 6)
        r = self.app("down")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(self.gone(pid))

    def test_a_killed_holder_s_app_is_a_failed_stop_until_it_is_gone(self):
        self.assertEqual(self.up().returncode, 0)
        pid, holder, group = self.pid(), self.session()["pid"], self.session()["pgid"]
        os.kill(holder, signal.SIGKILL)
        self.assertTrue(self.gone(holder))
        self.assertTrue(alive(pid))  # nobody stopped the app
        r = self.app("do", "--condition", "1", "--expect", "x", "--", "/greet")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        r = self.app("down")
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("STOP_FAILED: the holder ended without "
                                            "stopping the app"), r.stdout)
        self.assertIn(f"Stop process group {group}", r.stdout)
        # It is recorded, with the group, where the ready gate reads it.
        session = self.session()
        self.assertEqual((session["outcome"], session["pgid"]), ("stop_failed", group))
        self.assertEqual(self.transcript()[-1]["outcome"], "stop_failed")
        for _ in range(2):  # and no `up` forgets it while the app runs on
            r = self.up()
            self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
            self.assertIn(f"process group {group} still has a live process", r.stdout)
            self.assertEqual(self.session()["id"], "s1")
        os.killpg(group, signal.SIGKILL)
        self.assertTrue(self.gone(pid))
        r = self.up()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("  session: s2", r.stdout)
        self.assertEqual(self.app("down").returncode, 0)

    def test_a_leftover_lock_naming_a_live_pid_is_no_holder(self):
        running = self.ad / "evidence" / "running"
        running.mkdir(parents=True)
        (running / "holder.lock").write_text(f"{os.getpid()}\n")  # alive, and not a holder
        (running / "session.json").write_text(json.dumps(
            {"id": "s1", "state": "up", "pid": os.getpid(), "tree": "0" * 40}))
        r = self.app("do", "--condition", "1", "--expect", "x", "--", "/greet")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("the app is not up", r.stderr)
        self.assertNotIn("exercise", [e["step"] for e in self.transcript()])
        r = self.app("down")
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)  # never STOPPING forever
        # Nothing answers and no group is recorded: the next `up` starts anew.
        r = self.up()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(alive(self.pid()))
        self.assertEqual(self.app("down").returncode, 0)

    def test_a_held_lock_is_a_live_holder_whatever_the_file_says(self):
        running = self.ad / "evidence" / "running"
        running.mkdir(parents=True)
        with open(running / "holder.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            (running / "session.json").write_text(json.dumps({"id": "s1", "state": "up"}))
            r = self.app("down", "--wait", "1")
            self.assertEqual(r.returncode, 4, r.stdout + r.stderr)

    def test_an_app_being_stopped_is_not_up(self):
        slow = f"{self.py} -c \"import time; time.sleep(6)\""
        self.set_recipe(self.recipe(stop=slow))
        self.assertEqual(self.up().returncode, 0)
        pid = self.pid()
        r = self.app("down", "--wait", "1")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        # The stop is under way: nothing runs against the app, and `up` neither
        # calls it ready nor starts a second one.
        r = self.app("do", "--condition", "1", "--expect", "x", "--", "/greet")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("the app is being stopped", r.stderr)
        r = self.up("--wait", "1")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("STOPPING: "), r.stdout)
        r = self.up()  # waits for the stop, and reports it
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("DOWN: "), r.stdout)
        self.assertTrue(self.gone(pid, 1))
        self.assertEqual(self.session()["id"], "s1")
        self.assertNotIn("exercise", [e["step"] for e in self.transcript()])

    def test_down_while_the_app_is_starting_ends_the_start_at_once(self):
        self.set_recipe(self.recipe("--never-ready", ready_timeout=60))
        self.assertEqual(self.up("--wait", "2").returncode, 4)
        pid = self.pid()
        began = time.monotonic()
        r = self.app("down")
        self.assertLess(time.monotonic() - began, 20)  # not the 60 s it would wait
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("NOT_STARTED: the app was stopped before it was ready: `app down` "
                      "asked", r.stdout)
        self.assertTrue(self.gone(pid, 1))

    def test_run_that_gives_up_leaves_nothing_starting(self):
        self.set_recipe(self.recipe("--never-ready", ready_timeout=60))
        r = self.app("run", "--grace", "1", "--wait", "2", "--condition", "1", "--expect",
                     "x", "--", "/greet")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(self.ended(15)["state"], "ended")  # not 60 s later
        self.assertTrue(self.gone(self.pid(), 5))

    def test_the_holder_stops_the_app_when_the_hold_time_passes(self):
        self.assertEqual(self.up("--hold", "5").returncode, 0)
        pid = self.pid()
        self.assertTrue(self.gone(pid, 15))
        deadline = time.monotonic() + 10
        while self.session().get("state") != "ended" and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertIn("the hold time (5s) passed", self.session()["message"])
        r = self.app("down")  # reports the stop that already happened
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_signal_to_the_holder_stops_the_app(self):
        self.assertEqual(self.up().returncode, 0)
        pid, holder = self.pid(), self.session()["pid"]
        os.kill(holder, signal.SIGTERM)
        self.assertTrue(self.gone(pid))
        self.assertTrue(self.gone(holder))
        self.assertEqual(self.session()["outcome"], "stopped")

    def test_the_app_stops_when_the_run_call_that_owns_it_dies(self):
        proc = subprocess.Popen(
            [sys.executable, str(AUTODEV), "app", "run", "--grace", "1", "--condition", "1",
             "--expect", "x", "--dir", str(self.ad), "--", "/greet", "--sleep", "8"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=self.tmp, env=ENV)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                if self.session().get("state") == "up":
                    break
            except (OSError, ValueError):
                pass
            time.sleep(0.1)
        pid = self.pid()
        self.assertTrue(alive(pid))
        proc.kill()
        proc.wait()
        self.assertTrue(self.gone(pid))
        deadline = time.monotonic() + 10
        while self.session().get("state") != "ended" and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertIn("the command that started it ended", self.session()["message"])


@unittest.skipIf(os.name == "nt", "the throwaway apps use fork and POSIX signals")
class AppTreeTest(AppCase):
    def dirty(self):
        code = ("open('src/app.ts', 'a').write('// generated\\n'); "
                "open('new.ts', 'w').write('x'); "
                "import os; os.makedirs('build', exist_ok=True); "
                "open('build/out.js', 'w').write('y')")
        return f"{self.py} -c \"{code}\""

    def test_down_puts_back_changed_files_and_never_deletes_a_new_one(self):
        self.write("src/kept.ts", "an uncommitted correction\n")
        self.set_recipe(self.recipe(seed=[self.dirty()]))
        self.assertEqual(self.up().returncode, 0)
        r = self.app("do", "--condition", "1", "--expect", "hello", "--", "/greet")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.app("down")
        self.assertEqual(r.returncode, 7, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("TREE_CHANGED: 2 file(s) changed while the app "
                                            "was up"), r.stdout)
        self.assertNotIn("the recipe's commands changed", r.stdout)
        backup = self.ad / "evidence" / "running" / "tree" / "s1"
        self.assertIn(f"  restored: src/app.ts (put back as `app up` found it; the changed "
                      f"version is in {backup}/)", r.stdout)
        self.assertIn("  appeared: new.ts (a new file, left in place", r.stdout)
        # The edit is undone and kept aside; the new file is never deleted; the
        # uncommitted file and the ignored build output are untouched.
        self.assertEqual((self.wt / "src" / "app.ts").read_text(),
                         "export const greeting = 'hello';\n")
        self.assertIn("// generated", (backup / "src" / "app.ts").read_text())
        self.assertTrue((self.wt / "new.ts").exists())
        self.assertEqual((self.wt / "src" / "kept.ts").read_text(),
                         "an uncommitted correction\n")
        self.assertTrue((self.wt / "build" / "out.js").exists())
        self.assertEqual(self.app("down").returncode, 7)  # said again, done once
        self.assertEqual(self.transcript()[-1]["step"], "restore")

    def test_down_records_each_new_file_with_its_session(self):
        self.set_recipe(self.recipe(seed=[self.dirty()]))
        self.assertEqual(self.up().returncode, 0)
        r = self.app("down")
        self.assertEqual(r.returncode, 7, r.stdout + r.stderr)
        record = self.ad / "app-appeared.json"
        self.assertIn(f"  appeared: new.ts (a new file, left in place and recorded in "
                      f"{record}", r.stdout)
        self.assertIn("`autodev.py commit` refuses while it is there", r.stdout)
        files = json.loads(record.read_text())["files"]
        self.assertEqual([(f["path"], f["session"]) for f in files], [("new.ts", "s1")])
        self.assertTrue(files[0]["content"])
        # Said again, recorded once; the file is still never deleted.
        self.assertEqual(self.app("down").returncode, 7)
        self.assertEqual(len(json.loads(record.read_text())["files"]), 1)
        self.assertTrue((self.wt / "new.ts").exists())
        # A later session finds it there: it is put back, not recorded again.
        self.assertEqual(self.up().returncode, 0)
        r = self.app("down")
        files = json.loads(record.read_text())["files"]
        self.assertEqual([(f["path"], f["session"]) for f in files], [("new.ts", "s1")])

    def test_a_clean_session_records_nothing(self):
        self.assertEqual(self.up().returncode, 0)
        self.assertEqual(self.app("down").returncode, 0)
        self.assertFalse((self.ad / "app-appeared.json").exists())

    def test_an_outside_edit_while_the_app_is_up_is_not_blamed_on_the_recipe(self):
        self.assertEqual(self.up().returncode, 0)
        # Someone else writes while the app is up: an edit and a new file.
        self.write("src/app.ts", "export const greeting = 'edited outside';\n")
        self.write("notes.ts", "someone's new file\n")
        self.write("src/app.ts.orig", "kept\n")
        (self.wt / "src" / "app.ts.orig").unlink()
        r = self.app("down")
        self.assertEqual(r.returncode, 7, r.stdout + r.stderr)
        self.assertIn("2 file(s) changed while the app was up", r.stdout)
        self.assertIn("When the recipe's commands did it", r.stdout)
        # The new file is left where it is, never deleted.
        self.assertEqual((self.wt / "notes.ts").read_text(), "someone's new file\n")
        self.assertIn("  appeared: notes.ts", r.stdout)
        # The edit is put back, and kept: nothing is lost.
        backup = self.ad / "evidence" / "running" / "tree" / "s1"
        self.assertEqual((backup / "src" / "app.ts").read_text(),
                         "export const greeting = 'edited outside';\n")
        self.assertIn("  restored: src/app.ts", r.stdout)

    def test_a_stop_nobody_watched_reports_the_change_and_puts_nothing_back(self):
        self.set_recipe(self.recipe(seed=[self.dirty()]))
        self.assertEqual(self.up("--hold", "5").returncode, 0)
        deadline = time.monotonic() + 20
        while self.session().get("state") != "ended" and time.monotonic() < deadline:
            time.sleep(0.1)
        r = self.app("down")
        self.assertEqual(r.returncode, 7, r.stdout + r.stderr)
        self.assertIn("not put back", r.stdout)
        # Something else may have written since: the files stay as they are.
        self.assertTrue((self.wt / "new.ts").exists())
        self.assertIn("// generated", (self.wt / "src" / "app.ts").read_text())

    def test_a_new_file_of_a_stop_nobody_watched_is_recorded_all_the_same(self):
        self.write("src/kept.ts", "an uncommitted correction\n")
        self.set_recipe(self.recipe(seed=[self.dirty()]))
        self.assertEqual(self.up("--hold", "5").returncode, 0)
        self.ended()
        r = self.app("down")
        self.assertEqual(r.returncode, 7, r.stdout + r.stderr)
        record = self.ad / "app-appeared.json"
        # Only the new file: not the edited tracked one, not the untracked
        # file that was there before `app up`, not the ignored build output.
        files = json.loads(record.read_text())["files"]
        self.assertEqual([(f["path"], f["session"]) for f in files], [("new.ts", "s1")])
        self.assertIn(f"  changed: new.ts (not put back: the app had stopped before this "
                      f"call, and something else may have written since; a new file, "
                      f"recorded in {record}", r.stdout)
        self.assertIn("  changed: src/app.ts (not put back: the app had stopped before "
                      "this call, and something else may have written since)", r.stdout)
        # Recording only marks it: nothing is deleted or put back.
        self.assertTrue((self.wt / "new.ts").exists())
        self.assertIn("// generated", (self.wt / "src" / "app.ts").read_text())

    def test_the_next_app_up_records_a_new_file_of_a_stop_nobody_reported(self):
        self.set_recipe(self.recipe(seed=[self.dirty()]))
        self.assertEqual(self.up("--hold", "5").returncode, 0)
        self.ended()
        r = self.up()  # reports the session that ended; starts nothing
        self.assertEqual(r.returncode, 7, r.stdout + r.stderr)
        files = json.loads((self.ad / "app-appeared.json").read_text())["files"]
        self.assertEqual([f["path"] for f in files], ["new.ts"])

    def test_writes_to_ignored_paths_and_the_run_dir_leave_the_tree_clean(self):
        seed = (f"{self.py} -c \"import os; os.makedirs('build', exist_ok=True); "
                "open('build/out.js', 'w').write('y'); "
                "open(os.path.join(os.environ['AUTO_DEV_RUN_DIR'], 'session'), 'w')"
                ".write('token')\"")
        self.set_recipe(self.recipe(seed=[seed]))
        self.assertEqual(self.up().returncode, 0)
        r = self.app("down")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.ad / "tmp" / "app" / "session").read_text(), "token")


class AppLockTest(unittest.TestCase):
    """The holder's lock, read in-process: what a subprocess can't arrange."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        self.addCleanup(sys.path.remove, str(SCRIPTS))
        from lib import app_run, output
        self.app_run, self.output = app_run, output
        self.ad = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.ad, ignore_errors=True)
        (self.ad / "evidence" / "running").mkdir(parents=True)

    @unittest.skipIf(os.name == "nt", "flock is POSIX")
    def test_two_probes_never_take_each_other_for_a_holder(self):
        lock = self.ad / "evidence" / "running" / "holder.lock"
        lock.write_text("")
        with open(lock) as probe:
            fcntl.flock(probe, fcntl.LOCK_SH)  # another probe, mid-check
            self.assertFalse(self.app_run.holder_alive(self.ad))
        with open(lock) as holder:
            fcntl.flock(holder, fcntl.LOCK_EX)
            self.assertTrue(self.app_run.holder_alive(self.ad))

    @unittest.skipIf(os.name == "nt", "flock is POSIX")
    def test_a_lock_that_cannot_be_taken_is_could_not_run_never_held(self):
        (self.ad / "evidence" / "running" / "holder.lock").write_text("")
        real = self.app_run.fcntl.flock

        def unsupported(_fd, _how):
            raise OSError(37, "No locks available")
        self.app_run.fcntl.flock = unsupported
        self.addCleanup(setattr, self.app_run.fcntl, "flock", real)
        for call in (lambda: self.app_run.holder_alive(self.ad),
                     lambda: self.app_run.start(self.ad, {"hold": 5, "grace": 1}, {})):
            with self.assertRaises(self.output.Fail) as raised:
                call()
            self.assertEqual(raised.exception.code, 2)
            self.assertIn("can't be locked", str(raised.exception))
        # Nothing was started, and no session was claimed.
        self.assertFalse((self.ad / "evidence" / "running" / "session.json").exists())
        self.assertFalse((self.ad / "evidence" / "running" / "s1").exists())


if __name__ == "__main__":
    unittest.main()
