#!/bin/sh
# Installation sur macOS (expérimentale). Dans le Terminal : sh installer_mac.command
cd "$(dirname "$0")" || exit 1
PYTHONUTF8=1
export PYTHONUTF8
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 introuvable : installez-le depuis https://www.python.org/downloads/macos/"
  exit 1
fi
python3 installer.py
