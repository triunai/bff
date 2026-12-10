"""`bff glass`: Agent Glass detection (counts and states), the loopback-only url setting, the launch plan and the factory switch.

Nothing here runs a real Agent Glass: it is not installed on the machine that wrote these tests. Every launch is a mocked trusted_bin call.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bff import cli, glass, state, trusted_bin  # noqa: E402

GUARDED = "python3 /opt/agentglass/hooks/send_event.py --event-type Stop || exit 0"
UNGUARDED = "python3 /opt/agentglass/hooks/gate_event.py"
OTHER = "echo not related"


def settings(*commands, extra=None):
    doc = {"hooks": {"PreToolUse": [{"matcher": "", "hooks": [{"type": "command", "command": c} for c in commands]}]}}
    doc.update(extra or {})
    return json.dumps(doc)


class Fixture(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="bff glass ")
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name).resolve()
        self.home, self.repo = root / "home", root / "repo"
        (self.home / ".claude").mkdir(parents=True)
        (self.repo / ".claude").mkdir(parents=True)
        self.state_file = root / "state.json"

    def write(self, where, text):
        path = {"home": self.home / ".claude" / "settings.json", "repo": self.repo / ".claude" / "settings.json",
                "local": self.repo / ".claude" / "settings.local.json"}[where]
        path.write_text(text, encoding="utf-8")

    def command(self, argv):
        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "active_state_path", return_value=self.state_file), \
                mock.patch("bff.glass.active_state_path", return_value=self.state_file), \
                mock.patch("bff.glass.Path.home", return_value=self.home), \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = cli.main(argv)
        return code, stdout.getvalue(), stderr.getvalue()


class UrlTests(unittest.TestCase):
    def test_only_loopback_http_with_a_port_is_accepted(self):
        self.assertEqual(glass.valid_url("http://127.0.0.1:4000"), "http://127.0.0.1:4000")
        self.assertEqual(glass.valid_url("http://localhost:6180/"), "http://localhost:6180")
        for bad in ("https://127.0.0.1:4000", "http://127.0.0.1", "http://example.com:4000", "http://0.0.0.0:4000", "http://[::1]:4000",
                    "http://127.0.0.1:99999", "http://127.0.0.1:0", "http://user@127.0.0.1:4000", "http://127.0.0.1:4000/x",
                    "http://127.0.0.1:4000?a=1", "http://localhost.evil.com:4000", "ftp://localhost:4000", "localhost:4000", "",
                    "http://localhost" + "@evil.example:4000", "http://localhost:4000" + "@evil.example", "http://evil.example:4000" + "@localhost:4000", "http://localhost.:4000",
                    "http://127.0.0.1:04000", "http://127.0.0.1:+4000", "http://127.0.0.1:4000/#x", "http://[::ffff:127.0.0.1]:4000",
                    "http://127.0.0.2:4000", "http://127.1:4000", "http://localhostx:4000", "http://127.0.0.1:4000\\" + "@evil.example"):
            with self.assertRaises(ValueError, msg=bad):
                glass.valid_url(bad)


class DetectTests(Fixture):
    def detect(self, platform="darwin", which=None, exists=None):
        real = os.path.exists
        with mock.patch("bff.glass.os.path.exists", side_effect=exists or (lambda p: real(p) if str(p).startswith(str(self.home.parent)) else False)):
            return glass.detect(self.repo, home=self.home, platform=platform, which=which or (lambda name: None))

    def test_counts_only_agent_glass_hook_commands_and_guards(self):
        self.write("home", settings(GUARDED, UNGUARDED, OTHER))
        self.write("local", settings(GUARDED))
        info = self.detect()
        self.assertEqual(info["hooks"], {"files": 2, "commands": 3, "guarded": 2})
        self.assertEqual(info["state"], "hooks-only")
        self.assertIs(info["app"], False)

    def test_the_commands_agent_glass_install_hooks_writes_are_counted_whatever_the_checkout_path(self):
        # Shapes read from hooks/install_hooks.py in github.com/SirAllap/agentglass: POSIX `python3 "<dir>/send_event.py" --event-type <Event> || exit 0`,
        # Windows (hook shell "powershell") `try { & '<py>' '<dir>\\send_event.py' --event-type <Event> } catch {}; exit 0`.
        posix = 'python3 "/opt/tools/hooks/send_event.py" --event-type PreToolUse || exit 0'
        posix_chat = 'python3 "/opt/tools/hooks/send_event.py" --event-type Stop --add-chat || exit 0'
        windows = "try { & 'py' 'C:\\tools\\hooks\\send_event.py' --event-type PostToolUse } catch {}; exit 0"
        self.write("home", settings(posix, posix_chat, windows, UNGUARDED, OTHER, "python3 send_event.py", "python3 other.py --event-type Stop"))
        info = self.detect()
        self.assertEqual(info["hooks"], {"files": 1, "commands": 4, "guarded": 3})  # UNGUARDED counts through its path word

    def test_a_utf8_bom_in_settings_json_is_tolerated(self):
        (self.home / ".claude" / "settings.json").write_bytes(b"\xef\xbb\xbf" + settings(GUARDED).encode("utf-8"))
        info = self.detect()
        self.assertEqual(info["hooks"]["commands"], 1)
        self.assertEqual(info["state"], "hooks-only")

    def test_absent_needs_every_file_checked_and_the_app_check_conclusive(self):
        self.assertEqual(self.detect()["state"], "absent")
        self.write("repo", "{not json")
        self.assertEqual(self.detect()["state"], "unknown")

    def test_installed_when_the_app_exists(self):
        info = self.detect(exists=lambda p: str(p) == "/Applications/agentglass.app")
        self.assertEqual(info["state"], "installed")
        self.assertEqual(info["app_path"], "/Applications/agentglass.app")

    def test_off_macos_there_is_no_verified_app_location_so_the_answer_is_unknown_not_absent(self):
        for platform in ("linux", "win32"):
            info = self.detect(platform=platform)
            self.assertEqual((info["state"], info["app"]), ("unknown", None), platform)

    def test_an_agentglass_executable_in_a_trusted_directory_counts_as_the_app(self):
        info = self.detect(platform="linux", which=lambda name: "/usr/local/bin/agentglass" if name == "agentglass" else None)
        self.assertEqual((info["state"], info["app_path"]), ("installed", "/usr/local/bin/agentglass"))

    def test_env_and_other_keys_are_never_returned_and_the_result_holds_no_strings_from_the_files(self):
        self.write("home", settings(GUARDED, extra={"env": {"TOKEN": "sk-secret-value"}}))
        info = self.detect()
        self.assertNotIn("sk-secret-value", json.dumps(info))
        self.assertNotIn("agentglass/hooks", json.dumps(info))

    def test_an_oversized_file_is_unreadable_not_counted(self):
        self.write("home", settings(GUARDED) + " " * (glass.SETTINGS_MAX_BYTES + 10))
        info = self.detect()
        self.assertEqual(info["hooks"]["commands"], 0)
        self.assertEqual(info["state"], "unknown")

    def test_the_payload_store_is_never_opened(self):
        opened = []
        real_open = open

        def spy(path, *args, **kwargs):
            opened.append(str(path))
            return real_open(path, *args, **kwargs)

        self.write("home", settings(GUARDED))
        with mock.patch("bff.glass.open", spy, create=True):
            self.detect()
        self.assertTrue(opened)
        self.assertTrue(all(p.endswith(("settings.json", "settings.local.json")) for p in opened), opened)

    def test_hooks_must_sit_at_hooks_event_matcher_hooks_command(self):
        self.write("home", json.dumps({"hooks": {"Stop": [{"command": GUARDED}]}, "other": {"hooks": [{"hooks": [{"command": GUARDED}]}]}, "env": {"hooks": GUARDED}}))
        self.assertEqual(self.detect()["hooks"]["commands"], 0)


class ShowTests(Fixture):
    def info(self, state_name="absent", app=False, app_path=None):
        return {"state": state_name, "hooks": {"files": 0, "commands": 0, "guarded": 0}, "app": app, "app_path": app_path}

    def show(self, print_only=False, url="", info=None, platform="darwin"):
        out = io.StringIO()
        with mock.patch("bff.glass.detect", return_value=info or self.info()), \
                mock.patch("bff.glass.webbrowser.open", return_value=True) as browser, \
                mock.patch("bff.glass.trusted_bin.run", return_value=subprocess.CompletedProcess([], 0)) as run, \
                mock.patch("bff.glass.trusted_bin.popen") as popen:
            code = glass.show(print_only, self.repo, url, platform=platform, out=out)
        return code, out.getvalue(), browser, run, popen

    def test_a_configured_url_is_opened_in_the_browser(self):
        code, text, browser, run, popen = self.show(url="http://127.0.0.1:4000")
        self.assertEqual(code, 0)
        browser.assert_called_once_with("http://127.0.0.1:4000")
        run.assert_not_called()
        popen.assert_not_called()
        self.assertIn("not installed", text)

    def test_print_opens_nothing(self):
        code, text, browser, run, popen = self.show(print_only=True, url="http://localhost:4000")
        self.assertEqual(code, 0)
        self.assertIn("http://localhost:4000", text)
        for fake in (browser, run, popen):
            fake.assert_not_called()

    def test_a_bad_configured_url_is_refused_and_nothing_opens(self):
        with self.assertRaises(ValueError):
            self.show(url="http://evil.example:4000")

    def test_macos_app_is_opened_through_usr_bin_open(self):
        info = self.info("installed", True, "/Applications/agentglass.app")
        code, text, browser, run, popen = self.show(info=info)
        self.assertEqual(code, 0)
        run.assert_called_once_with(["/usr/bin/open", "/Applications/agentglass.app"], timeout=10, inherit=trusted_bin.TOOL_INHERIT)
        browser.assert_not_called()
        self.assertIn("installed", text)

    def test_print_shows_the_launch_argv_and_runs_nothing(self):
        info = self.info("installed", True, "/Applications/agentglass.app")
        code, text, browser, run, popen = self.show(print_only=True, info=info)
        self.assertEqual(code, 0)
        self.assertIn("/usr/bin/open /Applications/agentglass.app", text)
        run.assert_not_called()

    def test_a_found_executable_off_macos_is_started_detached_without_a_shell(self):
        info = self.info("installed", True, "/usr/local/bin/agentglass")
        code, _, _, run, popen = self.show(info=info, platform="linux")
        self.assertEqual(code, 0)
        self.assertEqual(popen.call_args[0][0], ["/usr/local/bin/agentglass"])
        self.assertTrue(popen.call_args[1]["start_new_session"])
        self.assertNotIn("shell", popen.call_args[1])
        run.assert_not_called()

    def test_windows_launch_is_detached_with_the_windows_environment(self):
        info = self.info("installed", True, "C:\\Tools\\agentglass.exe")
        _, _, _, _, popen = self.show(info=info, platform="win32")
        self.assertEqual(popen.call_args[1]["creationflags"], glass.DETACHED)
        self.assertIn("SystemRoot", popen.call_args[1]["inherit"])
        self.assertNotIn("start_new_session", popen.call_args[1])

    def test_missing_says_what_is_missing_and_where_to_get_it_and_exits_1(self):
        code, text, browser, run, popen = self.show()
        self.assertEqual(code, 1)
        self.assertIn("https://github.com/SirAllap/agentglass/releases", text)
        self.assertIn("bff config set glass.url", text)
        for fake in (browser, run, popen):
            fake.assert_not_called()

    def test_hooks_only_is_said_in_plain_words_with_counts(self):
        info = self.info("hooks-only")
        info["hooks"] = {"files": 2, "commands": 3, "guarded": 1}
        _, text, *_ = self.show(info=info)
        self.assertIn("hooks found but the app was not found", text)
        self.assertIn("3 hook commands in 2 files, 1 guarded", text)

    def test_a_failed_browser_open_is_an_error(self):
        out = io.StringIO()
        with mock.patch("bff.glass.detect", return_value=self.info()), mock.patch("bff.glass.webbrowser.open", return_value=False):
            with self.assertRaises(ValueError):
                glass.show(False, self.repo, "http://localhost:4000", out=out)


class CliTests(Fixture):
    def test_glass_print_with_nothing_set_up_reports_and_exits_1(self):
        code, stdout, _ = self.command(["glass", "--print", "--repo", str(self.repo)])
        self.assertEqual(code, 1)
        self.assertIn("Agent Glass:", stdout)
        self.assertIn("releases", stdout)

    def test_the_url_setting_validates_and_round_trips(self):
        code, stdout, _ = self.command(["config", "set", "glass.url", "http://127.0.0.1:4000"])
        self.assertEqual((code, stdout.strip()), (0, "glass.url = http://127.0.0.1:4000"))
        self.assertEqual(self.command(["config", "get", "glass.url"])[1].strip(), "http://127.0.0.1:4000")
        code, _, stderr = self.command(["config", "set", "glass.url", "http://example.com:4000"])
        self.assertEqual(code, 2)
        self.assertIn("loopback", stderr)
        self.assertEqual(self.command(["config", "get", "glass.url"])[1].strip(), "http://127.0.0.1:4000")
        self.assertEqual(self.command(["config", "set", "glass.url", ""])[0], 0)
        self.assertEqual(self.command(["config", "get", "glass.url"])[1].strip(), "")

    def test_glass_print_uses_the_configured_url(self):
        self.command(["config", "set", "glass.url", "http://localhost:4000"])
        code, stdout, _ = self.command(["glass", "--print", "--repo", str(self.repo)])
        self.assertEqual(code, 0)
        self.assertIn("http://localhost:4000", stdout)

    def test_factory_setting_is_listed_gettable_and_settable_and_off_by_default(self):
        code, stdout, _ = self.command(["config", "list"])
        self.assertIn("factory.enabled = false (default)", stdout)
        self.assertIn("glass.url", stdout)
        self.assertEqual(self.command(["config", "get", "factory.enabled"])[1].strip(), "false")
        self.assertEqual(self.command(["config", "set", "factory.enabled", "on"])[1].strip(), "factory.enabled = true")
        self.assertIs(state.factory_enabled(self.state_file), True)

    def test_osiris_factory_is_refused_when_off_and_runs_nothing(self):
        with mock.patch("bff.osiris_tui.run_tui") as run:
            code, stdout, stderr = self.command(["osiris", "factory", "--once"])
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertEqual(len(stderr.strip().splitlines()), 1)
        self.assertIn("Factory is disabled", stderr)
        self.assertIn("bff config set factory.enabled on", stderr)
        run.assert_not_called()

    def test_osiris_factory_runs_when_on_and_the_other_tui_apps_never_needed_it(self):
        self.command(["config", "set", "factory.enabled", "on"])
        with mock.patch("bff.osiris_tui.run_tui", return_value=0) as run:
            self.assertEqual(self.command(["osiris", "factory", "--once"])[0], 0)
        run.assert_called_once()
        self.command(["config", "set", "factory.enabled", "off"])
        with mock.patch("bff.osiris_tui.run_tui", return_value=0) as run:
            for app in ("worktrees", "procs"):
                self.assertEqual(self.command(["osiris", app])[0], 0)
        self.assertEqual(run.call_count, 2)

    def test_doctor_reports_agent_glass_and_never_offers_to_install_it(self):
        out = io.StringIO()
        from bff import doctor
        with mock.patch("bff.doctor.survey", return_value=[]), \
                mock.patch("bff.doctor.glass.detect", return_value={"state": "absent", "hooks": {"files": 0, "commands": 0, "guarded": 0}, "app": False, "app_path": None}):
            code = doctor.run_doctor(stdout=out, offline=True, stdin=io.StringIO())
        text = out.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("Agent Glass", text)
        self.assertIn("absent", text)
        self.assertIn("https://github.com/SirAllap/agentglass/releases", text)
        self.assertIn("nothing to install or upgrade", text)


if __name__ == "__main__":
    unittest.main()
