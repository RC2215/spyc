#!/bin/bash
# Installs the spyc command for the current user, without sudo. Run it again after git pull to update.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
data=$HOME/.local/share/spyc-prototype
bin=$HOME/.local/bin

fail() {
    echo "install.sh: $1" >&2
    exit 1
}

[[ $(uname -sm) == 'Linux x86_64' ]] || fail "SPyC runs on x86-64 Linux only, and this is $(uname -sm)"
if [[ -e $bin/spyc || -L $bin/spyc ]] && [[ $(readlink "$bin/spyc") != "$data/spyc" ]]; then
    fail "$bin/spyc already exists and is another program. Move it away first"
fi

# A copy, so that the command still works after the clone moves to another branch.
rm -rf "$data"
mkdir -p "$data/image" "$bin"
cp -R "$here"/{Dockerfile,build.sh,cpython,spyc,spyc_inside} "$data/image"
(cd "$data/image" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | cut -c1-12) > "$data/version"
cp "$here/spyc-host" "$data/spyc"
ln -sfn "$data/spyc" "$bin/spyc"

echo "Installed $bin/spyc. Try: spyc $here/examples/getcwd.py"
echo 'The first run builds the Docker image, which takes a few minutes.'
if [[ :$PATH: != *":$bin:"* ]]; then
    echo
    echo "$bin is not in your PATH. Add this line to ~/.bashrc, or to your shell's own startup file, and open a new terminal:"
    echo '    export PATH="$HOME/.local/bin:$PATH"'
fi
if files=$(grep -ls '^\s*alias spyc=' ~/.bashrc ~/.bash_aliases ~/.zshrc); [[ $files ]]; then
    echo
    echo "The old spyc alias hides this command. Remove it from ${files//$'\n'/ and } and open a new terminal."
fi
