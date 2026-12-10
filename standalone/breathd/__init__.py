"""Breathing judge on ARI2 packets. The core is `Judge`: feed it [(host_ns, packet)], get one verdict dict every 5 s.
`python -m breathd` is one way to run it: UDP in, a local page, optional raw recording."""
import os

for _name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_name, "1")

from breathd.judge import Judge  # noqa: E402
from breathd.presence import Presence  # noqa: E402

__all__ = ["Judge", "Presence"]
