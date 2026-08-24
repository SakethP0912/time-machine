#!/usr/bin/env python3
"""
Convenience launcher, so you can just run `python run.py`.

With no arguments it starts the web interface. With arguments it behaves
exactly like `python -m timemachine`.

    python run.py                                          # web interface
    python run.py "Katy, Texas" -b 2001-03-14 -y 2011      # one-off capsule
"""

import sys

from timemachine.__main__ import main

if __name__ == "__main__":
    # No arguments -> start the server, which is what most people want.
    raise SystemExit(main(sys.argv[1:] or ["--serve"]))
