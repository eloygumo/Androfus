"""Allow running Androfus directly via `python3 -m androfus`."""

from androfus.main import main

if __name__ == "__main__":
    raise SystemExit(main())
