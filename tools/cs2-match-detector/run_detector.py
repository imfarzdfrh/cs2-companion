"""Convenience entry point: python run_detector.py [args]"""

from detector.detector_loop import main

import sys

if __name__ == "__main__":
    sys.exit(main())
