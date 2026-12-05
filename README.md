# gws-mailguard

**Stops email sent through the [`gws`](https://github.com/googleworkspace/cli) CLI from arriving as choppy, hard-wrapped lines.**

`gws-mailguard` is a small shim that sits in front of the Google Workspace CLI. When you (or an AI agent) send or draft an email with `gws gmail +send`, `+reply`, `+reply-all` or `+forward`, it turns the plain-text body into simple HTML before `gws` sees it. Every other `gws` command passes through untouched.

No new commands to learn. No MCP server to run. Agents keep typing the same `gws` commands they already know, and the email comes out right.

---

## The problem

You get an AI agent (Claude Code, Codex, a script) to draft an email with `gws`, then schedule or send that draft from the Gmail web UI, by hand or with a browser agent. The recipient sees this:

```
Hope you and the family had a great Thanksgiving. It's been too long,
and I'd love to reconnect and hear what's new with you.

As for me, I started a company with my cofounder.
We're an engineering firm of 10 senior engineers, and we help
businesses figure out where AI will make the biggest difference, then
build it at a fixed price.
```

instead of this:

```
Hope you and the family had a great Thanksgiving. It's been too long, and I'd love to reconnect and hear what's new with you.

As for me, I started a company with my cofounder. We're an engineering firm of 10 senior engineers, and we help businesses figure out where AI will make the biggest difference, then build it at a fixed price.
```

On a wide screen the lines stop short at random places. On a phone they wrap again, so they look even worse.

### Why it happens to agents but not to people

1. `gws gmail +send` (without `--html`) creates a **plain-text-only** message (`Content-Type: text/plain`). That's fine on its own: the text stays exactly as written, one line per paragraph.
2. When the Gmail web UI opens a plain-text-only draft, it switches the composer into **Plain text mode** to match.
3. In Plain text mode, Gmail **hard-wraps the body at about 72 characters** when it sends or schedules the message. Those line breaks are real, and the recipient's mail app shows them.

When a person writes an email in Gmail, it starts as a normal formatted (HTML) message. Gmail never switches into Plain text mode and never rewraps it. Tools that send straight through the API without going through the web composer don't hit the problem either. The trap is the combination: an **API-created plain-text draft** that is then **sent or scheduled from the web UI**, which is the usual pattern for "draft it now, schedule it for 8am".

A second, smaller source of the same symptom: some tools and models hard-wrap text at ~72-80 characters when they write it into files or heredocs. `gws` sends that text exactly as written.

### What gws-mailguard does

For `gws gmail +send | +reply | +reply-all | +forward` with a `--body` and **no** `--html`:

1. **Rejoins hard-wrapped paragraphs** (see [How unwrapping works](#how-unwrapping-works)).
2. **Converts the body to Gmail-style HTML**: one `<div>` per paragraph, a blank line between paragraphs, `<br>` for intentional line breaks, links for `http(s)://` URLs, and HTML special characters escaped.
3. **Adds `--html`** and runs the real `gws`.

The draft is now a normal formatted message, so Gmail opens it in the normal composer and sends it as written. It looks the same as an email you typed yourself.

Everything else, including `+triage`, `+read`, Drive, Calendar, raw `users messages send`, and anything already passing `--html`, goes to the real `gws` unchanged. The shim `exec`s the real binary, so stdout, stderr, exit codes and stdin behave exactly as before.

---

## Install

Requirements: `python3` (3.9 or newer, standard library only) and the real `gws` CLI (`npm i -g @googleworkspace/cli`). Works on macOS and Linux.

```sh
git clone https://github.com/nolanmak/gws-mailguard.git
cd gws-mailguard
./install.sh
```

The installer:

- copies the shim to `~/.local/share/gws-mailguard` (override with `GWS_MAILGUARD_HOME`)
- adds a small marked block to your shell startup files that moves `~/.local/share/gws-mailguard/bin` to the **front** of `PATH`:
  - `~/.zshenv`, which every zsh reads, including the non-interactive shells agents run commands in
  - the end of `~/.zshrc`, so it still wins after tools like nvm add to `PATH`
  - the top **and** end of `~/.bashrc`, because many `.bashrc` files stop early for non-interactive shells such as `ssh host 'cmd'`
  - `~/.profile`, if it exists
- records where the real `gws` is (this shell's `PATH`, then your login shell's `PATH`, then `~/.local/bin` and the npm global bin), so the shim still finds it in shells with a short `PATH`
- checks that a new shell resolves `gws` to the shim and that the shim can run the real `gws`

Running it again is safe: it replaces its own blocks instead of adding more. To update, `git pull && ./install.sh`.

Check it:

```sh
command -v gws        # ~/.local/share/gws-mailguard/bin/gws
GWS_MAILGUARD_VERBOSE=1 gws gmail +send --dry-run --to you@example.com --subject test --body 'hi'
# gws-mailguard: sending the plain-text body as HTML
```

### Uninstall

```sh
./install.sh --uninstall
```

This removes the files and every marked block. Open a new shell afterwards.

### Several machines

Run the installer once per machine and user. For example, over ssh:

```sh
for h in laptop mini server; do
  ssh "$h" 'git clone -q https://github.com/nolanmak/gws-mailguard.git ~/gws-mailguard 2>/dev/null; cd ~/gws-mailguard && git pull -q && ./install.sh'
done
```

---

## Usage

Nothing changes. Use `gws` as usual:

```sh
gws gmail +send --to alice@example.com --subject 'Hello' --body 'Hi Alice,

Long paragraph written on one line, or hard-wrapped by some tool. Either way it arrives as one clean paragraph.

Best,
Bob'

gws gmail +reply-all --message-id 18f1a2b3c4d --body 'Sounds good, talk Monday.' --draft
```

If you need real HTML, pass `--html` yourself and the shim leaves the body alone.

### Settings

| Variable | Effect |
|---|---|
| `GWS_MAILGUARD=off` | Turn the shim off for this command (also `0`, `false`, `no`). Plain-text bodies go out as plain text. |
| `GWS_MAILGUARD_VERBOSE=1` | Print a line to stderr when a body is converted. |
| `GWS_MAILGUARD_REAL=/path/to/gws` | Use this `gws` binary instead of searching `PATH`. |
| `GWS_MAILGUARD_HOME` | Install location used by `install.sh` (default `~/.local/share/gws-mailguard`). |

Without `GWS_MAILGUARD_REAL`, the shim runs the first `gws` on `PATH` that isn't itself (symlinks to the shim are skipped too). If `PATH` has no `gws`, which is common over `ssh host 'cmd'` when `gws` lives in `~/.local/bin`, it falls back to the path `install.sh` recorded in `~/.local/share/gws-mailguard/real-gws`. If that also fails, it exits with code 127 and a clear message. Re-run `./install.sh` after moving or reinstalling `gws`.

---

## How unwrapping works

A line is joined to the line after it when **all** of these are true:

- both lines have text (a blank line always separates paragraphs)
- the first line is at least 50 characters long (wraps land at 70-80 characters, and intentional short lines don't come close)
- the first line doesn't end with `:`
- the first line isn't a greeting (`Hi Sam,`, `Hello team,`) or a sign-off (`Best,`, `Thanks,`, `Regards`)
- the second line isn't a list item (`- `, `* `, `• `, `1. `, `2) `)

So these keep their line breaks:

```
Best,
Nolan

Here's the address:
750 Main St
Springfield, IL 62701

Next steps:
- send the export
- book the review
```

### Known limitation

Two **long** lines in the same paragraph, with no blank line between them, look exactly like a wrapped paragraph and get joined:

```
Monday works for the kickoff with the whole team and the client side.
Tuesday works for the follow-up review once the first build is ready.
```

becomes one paragraph. Put a blank line between them, or make them list items, to keep them apart. A test pins this behavior so it can't change by accident.

### What the HTML looks like

```html
<div dir="ltr"><div>Hi Sam,</div><div><br></div><div>One paragraph.</div><div><br></div><div>Best,<br>Bob</div></div>
```

This is the same structure Gmail's own composer produces, so the message looks native in Gmail, Apple Mail, Outlook and phones. The message is sent as HTML only (that is how `gws --html` builds it). Every mainstream mail app shows it normally.

---

## FAQ

**Why a shim and not an MCP server or a new command?**
Agents already reach Gmail through `gws` in a shell, and a new tool only helps when an agent remembers to use it. A shim on `PATH` protects every caller (agents, scripts, you) with no change in habits.

**Does it touch reading mail, Drive, Calendar or anything else?**
No. Only the four Gmail write helpers listed above, and only when they have a plain `--body`.

**What about the raw API (`gws gmail users messages send --json ...`)?**
It's left alone. If you build raw MIME yourself, you decide the content type.

**I already sent hard-wrapped emails. Can this fix them?**
No. Sent mail can't be changed. This prevents the next one.

**Can I check a body by hand?**
From the repo folder, `python3 -c 'import gws_mailguard,sys; print(gws_mailguard.unwrap(sys.stdin.read()))' < body.txt` shows the rejoined text.

---

## Development

```sh
python3 -m unittest discover -s tests -v
```

- `gws_mailguard.py`: all logic (`unwrap`, `to_html`, `rewrite_args`, `find_real_gws`, `main`)
- `bin/gws`: the shim entry point
- `install.sh`: install, update and uninstall
- `tests/`: unit tests, end-to-end tests that run `bin/gws` in front of a fake `gws`, and installer tests against a throwaway `$HOME`

CI runs the tests on Ubuntu and macOS for every pull request, along with secret scanning and security scans. Changes go through pull requests; write the failing test first.

## License

MIT
