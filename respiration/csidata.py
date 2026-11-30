"""Client of the csidata server (ksrv). Needs only the standard library and numpy.

    import csidata
    csidata.datasets(group="own", subject="doll", grade="good")   # list of dicts
    csidata.info("nist_breathesmart")                              # refs, streams, labels
    rec = csidata.load("20261118_150245_lab_doll", "ari2", stream="r1n2", start=600, end=900)
    rec.csi, rec.t_s, rec.aux["rssi"], rec.labels["recordings/.../markers.txt"]
    csidata.raw("recordings/20261118_150245_lab_doll/markers.txt")  # bytes

The server URL is $CSIDATA_URL or http://100.103.127.7:8002. Values are as the device stored them;
see the server README for what each field means.
"""

from __future__ import annotations

import io
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import urlopen

import numpy as np

URL = os.environ.get("CSIDATA_URL", "http://100.103.127.7:8002")
TIMEOUT_S = 3600


class BreathState(StrEnum):
    BREATHING = "breathing"
    APNEA = "apnea"
    ABSENT = "absent"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Segment:
    start_s: float
    end_s: float
    state: BreathState
    rate_bpm: float | None = None


@dataclass(frozen=True)
class Recording:
    """One stream of one recording. csi (T, n_rx, n_tx, n_sc) complex64; t_s seconds from the
    stream's first frame, in file order (not sorted); aux per-frame arrays; labels {path: text}."""

    dataset: str
    ref: str
    stream: str
    t_s: np.ndarray
    csi: np.ndarray
    truth: tuple[Segment, ...] = ()
    t0_unix: float | None = None
    center_mhz: float | None = None
    bandwidth_mhz: float | None = None
    aux: Mapping[str, np.ndarray] = field(default_factory=dict)
    meta: Mapping[str, object] = field(default_factory=dict)
    labels: Mapping[str, str] = field(default_factory=dict)
    report: Mapping[str, object] = field(default_factory=dict)


class ServerError(Exception):
    pass


def _get(path: str, query: dict | None = None) -> bytes:
    q = {k: v for k, v in (query or {}).items() if v is not None}
    url = URL + path + ("?" + urlencode(q) if q else "")
    try:
        with urlopen(url, timeout=TIMEOUT_S) as r:
            return r.read()
    except HTTPError as exc:
        body = exc.read().decode(errors="replace")
        try:
            body = json.loads(body)["error"]
        except (ValueError, KeyError):
            pass
        raise ServerError(f"{exc.code} {url}: {body}") from None


def _seg(*parts: str) -> str:
    return "/" + "/".join(quote(p, safe="") for p in parts)


def datasets(**filters) -> list[dict]:
    """Datasets with their classification. Filters: group, subject, grade, place, category."""
    return json.loads(_get("/datasets", filters))


def info(dataset: str) -> dict:
    return json.loads(_get(_seg("datasets", dataset)))


def files(dataset: str, ref: str) -> dict:
    return json.loads(_get(_seg("datasets", dataset, ref, "files")))


def load(dataset: str, ref: str, stream: str | None = None, start: float | None = None,
         end: float | None = None) -> Recording:
    """One stream of one ref; start/end in seconds from the stream's first frame (end exclusive).
    The first load of a long recording decodes it on the server, which can take minutes."""
    data = _get(_seg("datasets", dataset, ref), {"stream": stream, "start": start, "end": end})
    with np.load(io.BytesIO(data), allow_pickle=False) as z:
        d = json.loads(str(z["info_json"]))
        return Recording(
            dataset=d["dataset"], ref=d["ref"], stream=d["stream"], t_s=z["t_s"], csi=z["csi"],
            truth=tuple(Segment(s["start_s"], s["end_s"], BreathState(s["state"]), s["rate_bpm"]) for s in d["truth"]),
            t0_unix=d["t0_unix"], center_mhz=d["center_mhz"], bandwidth_mhz=d["bandwidth_mhz"],
            aux={k: z[f"aux__{k}"] for k in d["aux"]}, meta=d["meta"], labels=d["labels"], report=d["report"],
        )


def raw(path: str) -> bytes:
    """A file under /tank/wifi-csi as stored (path relative to it). A folder gives a JSON listing."""
    return _get("/raw/" + quote(path))
