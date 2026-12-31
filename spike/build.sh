#!/bin/bash
# Builds the CPython that SPyC looks into: build.sh DIRECTORY
# Needs gcc, make, python3 (3.11 or newer), curl and the development packages listed in the Dockerfile.
set -euo pipefail
version=3.15.3
home=$(mkdir -p "$1" && cd "$1" && pwd)
here=$(cd "$(dirname "$0")" && pwd)

if [[ -f $here/certificates.crt ]]; then
    export CURL_CA_BUNDLE=$here/certificates.crt
fi

mkdir -p "$home/cpython"
curl -fsSL "https://github.com/python/cpython/archive/refs/tags/v$version.tar.gz" |
    tar -xz --strip-components=1 -C "$home/cpython"
python3 "$here/cpython/prepare.py" "$home/cpython"

cd "$home/cpython"
echo 'Building CPython, a few minutes. The log is build.log'
{
    ./configure --prefix="$home/python" CFLAGS='-O0 -g3' LDFLAGS='-gz=zstd'
    make -j"$(nproc)"
    make install
} > "$home/build.log" 2>&1 || { tail -30 "$home/build.log"; exit 1; }
"$home/python/bin/python3.15" "$here/cpython/tables.py" "$home/cpython/spyc_tables.json"

# Only what spyc and spyc_inside read stays: the C files, the gdb helper, the tables and Lib, the installed library.
rm -rf Lib
find . ! -type d ! -name '*.[ch]' ! -name '*.inc' ! -name 'spyc_*.json' ! -path ./Tools/gdb/libpython.py -delete
ln -s ../python/lib/python3.15 Lib
rm -rf "$home"/python/lib/{libpython*.a,python3.15/{test,config-*/libpython*.a}}
echo "Done. Run: SPYC_HOME=$home $here/spyc SCRIPT"
