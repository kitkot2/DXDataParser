"""Compatibility entry point for the original Data_to_parse and Output folders."""

import sys
from pathlib import Path

from dxdataparser import main


if __name__ == "__main__":
    project = Path(__file__).resolve().parent
    default_args = ["convert", str(project / "Data_to_parse"), "-o", str(project / "Output")]
    raise SystemExit(main(sys.argv[1:] or default_args))
