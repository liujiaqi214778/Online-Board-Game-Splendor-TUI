#!/usr/bin/env python3
"""Convenience root script delegating to `client.__main__:main`."""

import sys
from client.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
