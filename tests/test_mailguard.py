import os
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import gws_mailguard as mg  # noqa: E402

HERB_WRAPPED = (
    "Hi Herb,\n"
    "\n"
    "Hope you and the family had a great Thanksgiving. It's been too long,\n"
    "and I'd love to reconnect and hear what's new with you.\n"
    "\n"
    "As for me, I started Ship Systems with my cofounder, Chris Crimi.\n"
    "We're an engineering firm of 10 senior onshore engineers, and we help\n"
    "businesses figure out where AI will make the biggest difference, then\n"
    "build it at a fixed price.\n"
    "\n"
    "Best,\n"
    "Nolan"
)


class UnwrapTests(unittest.TestCase):
    def test_rejoins_hard_wrapped_paragraph(self):
        out = mg.unwrap(HERB_WRAPPED)
        self.assertIn(
            "It's been too long, and I'd love to reconnect and hear what's new with you.",
            out,
        )
        self.assertIn(
            "Chris Crimi. We're an engineering firm of 10 senior onshore engineers, "
            "and we help businesses figure out where AI will make the biggest "
            "difference, then build it at a fixed price.",
            out,
        )

    def test_keeps_greeting_and_signoff_lines(self):
        out = mg.unwrap(HERB_WRAPPED)
        self.assertTrue(out.startswith("Hi Herb,\n\n"))
        self.assertTrue(out.endswith("Best,\nNolan"))

    def test_keeps_short_intentional_lines(self):
        body = "Here's where we are:\n750 Kearny St\nSan Francisco, CA 94108"
        self.assertEqual(mg.unwrap(body), body)

    def test_keeps_list_items_on_their_own_lines(self):
        body = (
            "These are the three things we need from your team before Friday's call:\n"
            "- the export of last quarter's invoices from the accounting system\n"
            "- access to the shared drive\n"
            "1. one\n"
            "2) two"
        )
        self.assertEqual(mg.unwrap(body), body)

    def test_leaves_single_line_paragraphs_alone(self):
        body = "Hi Grace,\n\nTotally understand. I'll reach out in January to find a time.\n\nBest,\nNolan"
        self.assertEqual(mg.unwrap(body), body)

    def test_handles_crlf(self):
        body = "Hi,\r\n\r\nThis is a long line that was wrapped by some tool at about sixty\r\ncharacters wide."
        self.assertEqual(
            mg.unwrap(body),
            "Hi,\n\nThis is a long line that was wrapped by some tool at about sixty characters wide.",
        )

    def test_known_limitation_two_long_intentional_lines_get_joined(self):
        # Documented limitation: two long lines in one paragraph with no blank
        # line between them look exactly like a wrapped paragraph, so they are
        # joined. Put a blank line between them to keep them apart.
        body = (
            "Monday works for the kickoff with the whole team and the client side.\n"
            "Tuesday works for the follow-up review once the first build is ready."
        )
        self.assertEqual(mg.unwrap(body), body.replace("\n", " "))


class ToHtmlTests(unittest.TestCase):
    def test_paragraphs_become_gmail_style_divs(self):
        html = mg.to_html("Hi Grace,\n\nSee you soon.\n\nBest,\nNolan")
        self.assertEqual(
            html,
            '<div dir="ltr"><div>Hi Grace,</div><div><br></div>'
            "<div>See you soon.</div><div><br></div>"
            "<div>Best,<br>Nolan</div></div>",
        )

    def test_escapes_html(self):
        html = mg.to_html("1 < 2 & \"quotes\" <script>")
        self.assertIn("1 &lt; 2 &amp; &quot;quotes&quot; &lt;script&gt;", html)

    def test_links_urls(self):
        html = mg.to_html("Deck: https://example.com/a?b=1&c=2.")
        self.assertIn(
            '<a href="https://example.com/a?b=1&amp;c=2">https://example.com/a?b=1&amp;c=2</a>.',
            html,
        )

    def test_collapses_extra_blank_lines(self):
        self.assertEqual(mg.to_html("a\n\n\n\nb"), mg.to_html("a\n\nb"))


class RewriteArgsTests(unittest.TestCase):
    def test_plain_send_becomes_html(self):
        args = ["gmail", "+send", "--to", "a@x.com", "--subject", "Hi", "--body", "Hello,\n\nThanks."]
        out = mg.rewrite_args(args)
        self.assertIn("--html", out)
        body = out[out.index("--body") + 1]
        self.assertTrue(body.startswith('<div dir="ltr">'))
        self.assertEqual(out[:6], args[:6])

    def test_body_equals_form(self):
        out = mg.rewrite_args(["gmail", "+reply-all", "--message-id", "1", "--body=Hi there"])
        self.assertIn("--html", out)
        self.assertTrue(any(a.startswith('--body=<div dir="ltr">') for a in out))

    def test_all_mail_write_helpers(self):
        for helper in ("+send", "+reply", "+reply-all", "+forward"):
            out = mg.rewrite_args(["gmail", helper, "--body", "x"])
            self.assertIn("--html", out, helper)

    def test_drafts_are_covered(self):
        out = mg.rewrite_args(["gmail", "+send", "--draft", "--body", "x"])
        self.assertIn("--html", out)
        self.assertIn("--draft", out)

    def test_explicit_html_left_alone(self):
        args = ["gmail", "+send", "--html", "--body", "<b>x</b>"]
        self.assertEqual(mg.rewrite_args(args), args)

    def test_non_mail_commands_left_alone(self):
        for args in (
            ["gmail", "+triage"],
            ["gmail", "+read", "--id", "1"],
            ["drive", "files", "list"],
            ["gmail", "users", "messages", "send", "--json", "{}"],
            [],
        ):
            self.assertEqual(mg.rewrite_args(args), args)

    def test_no_body_left_alone(self):
        args = ["gmail", "+forward", "--message-id", "1", "--to", "b@x.com"]
        self.assertEqual(mg.rewrite_args(args), args)

    def test_disabled_by_env(self):
        args = ["gmail", "+send", "--body", "x"]
        self.assertEqual(mg.rewrite_args(args, env={"GWS_MAILGUARD": "off"}), args)

    def test_does_not_mutate_input(self):
        args = ["gmail", "+send", "--body", "x"]
        mg.rewrite_args(args)
        self.assertEqual(args, ["gmail", "+send", "--body", "x"])


class FindRealGwsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _exe(self, d, name="gws"):
        d.mkdir(parents=True, exist_ok=True)
        p = d / name
        p.write_text("#!/bin/sh\n")
        p.chmod(p.stat().st_mode | stat.S_IEXEC)
        return p

    def test_skips_itself_and_finds_next(self):
        shim = self._exe(self.base / "shim")
        real = self._exe(self.base / "real")
        path = os.pathsep.join([str(shim.parent), str(real.parent)])
        self.assertEqual(mg.find_real_gws(str(shim), path, {}), str(real))

    def test_skips_symlink_to_itself(self):
        shim = self._exe(self.base / "shim")
        link_dir = self.base / "link"
        link_dir.mkdir()
        (link_dir / "gws").symlink_to(shim)
        real = self._exe(self.base / "real")
        path = os.pathsep.join([str(link_dir), str(shim.parent), str(real.parent)])
        self.assertEqual(mg.find_real_gws(str(link_dir / "gws"), path, {}), str(real))

    def test_env_override(self):
        shim = self._exe(self.base / "shim")
        real = self._exe(self.base / "elsewhere")
        self.assertEqual(
            mg.find_real_gws(str(shim), str(shim.parent), {"GWS_MAILGUARD_REAL": str(real)}),
            str(real),
        )

    def test_none_when_missing(self):
        shim = self._exe(self.base / "shim")
        self.assertIsNone(mg.find_real_gws(str(shim), str(shim.parent), {}))

    def test_falls_back_to_recorded_path_when_not_on_path(self):
        # Non-interactive shells often lack the dir gws lives in (~/.local/bin);
        # install.sh records the real gws next to the module for this case.
        shim = self._exe(self.base / "shim")
        real = self._exe(self.base / "hidden")
        record = self.base / "real-gws"
        record.write_text(str(real) + "\n")
        self.assertEqual(
            mg.find_real_gws(str(shim), str(shim.parent), {}, record_file=str(record)),
            str(real),
        )

    def test_path_wins_over_recorded_path(self):
        shim = self._exe(self.base / "shim")
        on_path = self._exe(self.base / "onpath")
        recorded = self._exe(self.base / "recorded")
        record = self.base / "real-gws"
        record.write_text(str(recorded))
        path = os.pathsep.join([str(shim.parent), str(on_path.parent)])
        self.assertEqual(
            mg.find_real_gws(str(shim), path, {}, record_file=str(record)), str(on_path)
        )

    def test_ignores_stale_or_self_recorded_path(self):
        shim = self._exe(self.base / "shim")
        record = self.base / "real-gws"
        record.write_text(str(self.base / "gone" / "gws"))
        self.assertIsNone(mg.find_real_gws(str(shim), "", {}, record_file=str(record)))
        record.write_text(str(shim))
        self.assertIsNone(mg.find_real_gws(str(shim), "", {}, record_file=str(record)))


class EndToEndTests(unittest.TestCase):
    """Runs bin/gws in front of a fake gws that prints the argv it received."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        real_dir = base / "real"
        real_dir.mkdir()
        fake = real_dir / "gws"
        fake.write_text(
            "#!" + sys.executable + "\n"
            + textwrap.dedent(
                """
                import json, sys
                print(json.dumps(sys.argv[1:]))
                sys.exit(7)
                """
            )
        )
        fake.chmod(0o755)
        self.env = dict(os.environ)
        self.env["PATH"] = os.pathsep.join([str(ROOT / "bin"), str(real_dir), self.env.get("PATH", "")])
        self.env.pop("GWS_MAILGUARD", None)
        self.env.pop("GWS_MAILGUARD_REAL", None)

    def tearDown(self):
        self.tmp.cleanup()

    def run_gws(self, *args):
        import json

        p = subprocess.run(
            ["gws", *args], env=self.env, capture_output=True, text=True, timeout=20
        )
        return p.returncode, json.loads(p.stdout), p.stderr

    def test_rewrites_and_passes_exit_code(self):
        code, argv, _ = self.run_gws("gmail", "+send", "--to", "a@x.com", "--body", HERB_WRAPPED)
        self.assertEqual(code, 7)
        self.assertIn("--html", argv)
        body = argv[argv.index("--body") + 1]
        self.assertIn("It's been too long, and I'd love to reconnect", body)

    def test_passthrough(self):
        code, argv, _ = self.run_gws("gmail", "+triage", "--max", "5")
        self.assertEqual(code, 7)
        self.assertEqual(argv, ["gmail", "+triage", "--max", "5"])

    def test_missing_real_gws_errors_clearly(self):
        env = dict(self.env)
        env["PATH"] = str(ROOT / "bin")
        p = subprocess.run(
            [sys.executable, str(ROOT / "bin" / "gws"), "gmail", "+triage"],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(p.returncode, 127)
        self.assertIn("could not find the real gws", p.stderr)


if __name__ == "__main__":
    unittest.main()
