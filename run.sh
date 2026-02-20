#!/usr/bin/env bash
# Launcher for CogniWeb Agent.
# Uses Windows Python 3.13 (where all packages are installed),
# regardless of which 'python' is on the MSYS2 PATH.
py -3.13 main.py "$@"
