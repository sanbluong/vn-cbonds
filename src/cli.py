"""Command-line flags of the steps (read by src/steps only, never by src/transform)."""
import sys


def arg(name, default=None, cast=str, argv=None):
    """Value after a flag: arg('--asof') for '... --asof 2026-12-07'."""
    a = sys.argv[1:] if argv is None else argv
    return cast(a[a.index(name) + 1]) if name in a else default


def flag(name, argv=None):
    a = sys.argv[1:] if argv is None else argv
    return name in a


def ask_yes(question):
    """True when a person at the terminal types yes. Stops when nobody can: a tool, a pipe or a scheduled task never
    approves anything."""
    try:
        if sys.stdin.isatty() and sys.stdout.isatty():
            return input(f"\n{question} Type yes to go on: ").strip().lower() == "yes"
    except EOFError:
        pass
    sys.exit("approval needs a person at the terminal")
