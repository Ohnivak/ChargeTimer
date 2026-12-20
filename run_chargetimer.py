"""Entry point used for the packaged (PyInstaller) app."""
import sys
from chargetimer.ui import main

if __name__ == "__main__":
    sys.exit(main())
