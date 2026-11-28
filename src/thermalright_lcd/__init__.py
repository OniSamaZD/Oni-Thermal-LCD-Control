"""Offline Thermalright LCD analysis tools."""

import os as _os

# numpy's bundled OpenBLAS commits a work buffer for every logical CPU as soon as numpy is imported: ~480 MB of private
# memory on a 16-thread CPU (measured: 14 -> 521 MB private bytes for `import numpy`) that ONI never uses, because it
# does no BLAS-sized linear algebra. One BLAS thread changes no image result. A value set by the user is kept.
_os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

__version__ = "0.2.0-beta.1"
