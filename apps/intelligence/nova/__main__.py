"""Module execution entry point for `python -m nova`."""

import sys

from nova.app.server import main

if __name__ == "__main__":
    sys.exit(main())
