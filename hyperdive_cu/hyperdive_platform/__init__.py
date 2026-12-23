"""Select the native Windows backend before Qt starts. Linux keeps its existing drivers."""

import sys

if sys.platform == "win32":
    from .windows import Windows

    WIN = Windows()
else:
    WIN = None
