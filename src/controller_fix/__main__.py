"""Module entry point so ``python -m controller_fix`` works on Windows."""

from controller_fix.cli import main

if __name__ == "__main__":
    # Propagate the CLI exit code to the shell.
    raise SystemExit(main())
