#!/usr/bin/env bash
# Install (or uninstall) the gws-mailguard shim for the current user.
#
#   ./install.sh              install or update
#   ./install.sh --uninstall  remove the shim and the PATH lines
#
# Files go to $GWS_MAILGUARD_HOME (default ~/.local/share/gws-mailguard).
# A small marked block that puts its bin/ first on PATH is added to the shell
# startup files that exist or that the login shell uses. Running it again is safe.
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST="${GWS_MAILGUARD_HOME:-$HOME/.local/share/gws-mailguard}"
BEGIN="# >>> gws-mailguard >>>"
END="# <<< gws-mailguard <<<"

block() {
  cat <<EOF
$BEGIN
# Put the gws-mailguard shim first on PATH (https://github.com/nolanmak/gws-mailguard)
_gmg="$DEST/bin"
if [ -d "\$_gmg" ]; then
  PATH="\$_gmg:\$(printf '%s' ":\$PATH:" | sed -e "s#:\$_gmg:#:#g" -e 's#^:##' -e 's#:\$##')"
  export PATH
fi
unset _gmg
$END
EOF
}

strip_block() { # remove every marked block from a file, in place
  local f="$1"
  [ -f "$f" ] || return 0
  awk -v b="$BEGIN" -v e="$END" '$0==b{skip=1;next} $0==e{skip=0;next} !skip' "$f" > "$f.gmg.tmp"
  cat "$f.gmg.tmp" > "$f" && rm -f "$f.gmg.tmp"
}

append_block() { block >> "$1"; }

prepend_block() {
  local f="$1"
  { block; [ -f "$f" ] && cat "$f"; } > "$f.gmg.tmp"
  cat "$f.gmg.tmp" > "$f" && rm -f "$f.gmg.tmp"
}

rc_files() {
  # zsh: .zshenv runs for every zsh (scripts and agents too); .zshrc runs last
  # for interactive shells, after tools like nvm have edited PATH.
  echo "$HOME/.zshenv"
  echo "$HOME/.zshrc"
  # bash: .bashrc is read by interactive shells and by ssh commands; it often
  # returns early for non-interactive shells, so the block goes at the top
  # and again at the end. .profile covers bash login shells.
  echo "$HOME/.bashrc"
  echo "$HOME/.profile"
}

uninstall() {
  for f in $(rc_files); do strip_block "$f"; done
  rm -rf "$DEST"
  echo "gws-mailguard removed. Open a new shell to drop it from PATH."
}

install() {
  command -v python3 >/dev/null || { echo "gws-mailguard needs python3" >&2; exit 1; }
  mkdir -p "$DEST/bin"
  cp "$SRC/gws_mailguard.py" "$DEST/gws_mailguard.py"
  cp "$SRC/bin/gws" "$DEST/bin/gws"
  chmod 755 "$DEST/bin/gws"

  for f in $(rc_files); do strip_block "$f"; done
  touch "$HOME/.zshenv"
  append_block "$HOME/.zshenv"
  [ -f "$HOME/.zshrc" ] && append_block "$HOME/.zshrc"
  if [ -f "$HOME/.bashrc" ]; then
    prepend_block "$HOME/.bashrc"
    append_block "$HOME/.bashrc"
  fi
  [ -f "$HOME/.profile" ] && append_block "$HOME/.profile"

  echo "gws-mailguard installed to $DEST"
  # Check from a fresh shell that the shim wins and can find the real gws.
  local sh
  sh="$(basename "${SHELL:-bash}")"
  local found
  found="$("$sh" -ic 'command -v gws' 2>/dev/null | tail -1 || true)"
  echo "gws in a new $sh shell: ${found:-not found}"
  if [ "$found" != "$DEST/bin/gws" ]; then
    echo "warning: the shim is not first on PATH in a new $sh shell" >&2
  fi
  if ! GWS_MAILGUARD_VERBOSE=1 "$DEST/bin/gws" --version >/dev/null 2>&1; then
    echo "warning: the shim could not run the real gws (is @googleworkspace/cli installed?)" >&2
  fi
}

case "${1:-}" in
  --uninstall) uninstall ;;
  "") install ;;
  *) echo "usage: $0 [--uninstall]" >&2; exit 2 ;;
esac
