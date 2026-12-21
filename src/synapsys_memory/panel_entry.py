"""Select a desktop before loading any Linux integration."""
import sys


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if sys.platform.startswith("linux") and "--portable" not in args:
        from .admin_panel import main as linux
        return linux(args)
    from .native_panel import main as standalone
    return standalone(args)
