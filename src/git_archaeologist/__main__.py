"""Module execution entry point for `python -m git_archaeologist`."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
