#!/bin/sh
# Install into a new CPython 3.14 Linux x86-64 environment from a verified wheelhouse.
set -eu
if [ "$#" -ne 3 ]; then
    echo "Usage: sh tools/install_headless_candidate.sh HEADLESS_SOURCE WHEELHOUSE NEW_VENV" >&2
    exit 2
fi
test "$(uname -s)" = Linux
test "$(uname -m)" = x86_64
source_dir=$(cd "$1" && pwd -P)
wheelhouse=$(cd "$2" && pwd -P)
venv=$3
test ! -e "$venv"
test ! -L "$venv"
unset PYTHONPATH PYTHONHOME VIRTUAL_ENV
repo_root=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd -P)
lock="$repo_root/requirements-locks/linux-x86_64-cp314-headless.candidate.txt"
python3.14 -I -m venv "$venv"
"$venv/bin/python" -I -m pip --isolated install --no-index --only-binary=:all: \
    --find-links "$wheelhouse" --require-hashes -r "$lock"
"$venv/bin/python" -I -m pip --isolated check
"$venv/bin/python" -I - "$source_dir" <<'PY'
import importlib.metadata
import importlib.util
import sqlite3
import ssl
import sys
import _ssl

from cryptography.hazmat.backends.openssl.backend import backend
from cryptography.hazmat.bindings import _rust

assert sys.version_info[:2] == (3, 14)
assert sys.prefix != sys.base_prefix
assert all(importlib.util.find_spec(p) is None for p in ("glfw", "OpenGL", "numpy"))
installed = {dist.metadata["Name"].lower() for dist in importlib.metadata.distributions()}
assert installed == {"pip", "cryptography", "cffi", "pycparser"}, sorted(installed)
assert ssl.HAS_TLSv1_3 and hasattr(ssl.SSLObject, "get_verified_chain")
sys.path.insert(0, sys.argv[1])
from distributed.protocol import VERSION
from distributed.world import Registry
assert VERSION == 3 and len(Registry().objects) == 50
assert not any(name.startswith(("tools.ptc_", "tools.pki_")) for name in sys.modules)
print(sys.version, ssl.OPENSSL_VERSION, backend.openssl_version_text(), sqlite3.sqlite_version)
print("ssl extension:", _ssl.__file__)
print("cryptography extension:", _rust.__file__)
print("Headless smoke: protocol v3, 50 authored objects")
PY
