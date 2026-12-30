"""Allow launching via `python -m ecrivez_librement`."""

from .main import main

if __name__ == "__main__":
    raise SystemExit(main())
