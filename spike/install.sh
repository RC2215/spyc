#!/bin/bash
# Installs the spyc command and builds its Docker image, without sudo: install.sh [DIRECTORY]. The default is ~/.local.
# Run it again after git pull to update.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
prefix=$(realpath -m "${1:-$HOME/.local}")
data=$prefix/share/spyc-prototype
bin=$prefix/bin

fail() {
    echo "install.sh: $1" >&2
    exit 1
}

[[ $(uname -sm) == 'Linux x86_64' ]] || fail "SPyC runs on x86-64 Linux only, and this is $(uname -sm)"
if [[ -e $bin/spyc || -L $bin/spyc ]] && [[ $(readlink "$bin/spyc") != "$data/spyc" ]]; then
    fail "$bin/spyc already exists and is another program. Move it away first"
fi

if ! mkdir -p "$prefix/share" "$bin" 2> /dev/null || [[ ! -w $prefix/share || ! -w $bin ]]; then
    fail "cannot write to $prefix. Choose a directory that you can write to: $0 DIRECTORY"
fi

# A copy, so that the command still works after the clone moves to another branch.
rm -rf "$data"
mkdir -p "$data/image"
cp -R "$here"/{Dockerfile,build.sh,cpython,spyc,spyc_inside} "$data/image"
(cd "$data/image" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | cut -c1-12) > "$data/version"
cp "$here/spyc-host" "$data/spyc"
mkdir "$data/demo"
cp "$here"/{demo/guide.py,examples/getcwd.py} "$data/demo" # not in the image, so that a change here does not rebuild it
ln -sfn "$data/spyc" "$bin/spyc"

if [[ -e /.dockerenv || -e /run/.containerenv ]]; then
    echo 'This terminal is inside a container. SPyC works only where Docker sees the same files as the terminal, so if it'
    echo 'does not start here, install it on the machine itself.'
    echo
fi
"$data/spyc" --build || fail 'the image is not ready. Solve the problem above and run install.sh again'

echo "Installed $bin/spyc. Try: spyc --demo"
if [[ :$PATH: != *":$bin:"* ]]; then
    echo
    echo "$bin is not in your PATH. Run this line, and add it to ~/.bashrc or to your shell's own startup file:"
    echo "    export PATH=\"$bin:\$PATH\""
fi
if files=$(grep -ls '^\s*alias spyc=' ~/.bashrc ~/.bash_aliases ~/.zshrc); [[ $files ]]; then
    echo
    echo "The old spyc alias hides this command. Remove it from ${files//$'\n'/ and } and open a new terminal."
fi
