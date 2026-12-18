"""Runtime access to the reviewed, public RetailIQ release. No database access."""
import gzip
import io
import json
import re
from collections import namedtuple
from functools import lru_cache

import analytics_contracts as ac

# Pin the reviewed release independently of the files it describes. Refresh only
# after reviewing a new builder output. Normalize Git text checkouts, never gzip.
RELEASE_SHA256 = "b40e831ff6b46d9ec248462905bfb373e473e59fd67cc35d5248c1e4840f8fdb"
INVENTORY = "inventory_snapshot"
STOCK_FIELDS = "warehouse_id product_id quantity_on_hand reorder_level calculated_stock_status".split()
FILES = {name: name + ".json.gz" for name in (*ac.SCHEMAS, INVENTORY)}


class AssetError(Exception):
    code = "snapshot_unavailable"

    def __init__(self):
        super().__init__("The requested analytical snapshot is missing or failed verification.")


def _read(filename, limit):
    path = ac.ASSETS / filename
    if path.is_symlink() or path.resolve().parent != ac.ASSETS.resolve() or path.stat().st_size > limit:
        raise AssetError()
    with path.open("rb") as stream:
        blob = stream.read(limit + 1)
    if len(blob) > limit:
        raise AssetError()
    return blob


def manifest():
    """Return a fresh metadata object, never a shared mutable manifest."""
    try:
        raw = _read("analytics_manifest.json", 65536).replace(b"\r\n", b"\n")
        if ac.digest(raw) != RELEASE_SHA256:
            raise AssetError()
        meta = json.loads(raw)
        ac.check(meta["version"] == ac.VERSION and meta["assets"].keys() == ac.SCHEMAS.keys(),
                 "Contract mismatch")
        for name, info in meta["assets"].items():
            columns = ac.SCHEMAS[name].split()
            ac.check(info["columns"] == columns and info["key"] == columns[:ac.KEYS[name]]
                     and info["sources"] == ac.SOURCES[name] and type(info["rows"]) is int
                     and info["rows"] > 0 and re.fullmatch("[0-9a-f]{64}", info["sha256"]),
                     "Invalid asset metadata")
        return meta
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError):
        raise AssetError() from None


def _stock(blob):
    with gzip.GzipFile(fileobj=io.BytesIO(blob)) as stream:
        raw = stream.read(ac.MAX_RAW + 1)
    ac.check(len(raw) <= ac.MAX_RAW, "Inventory size")
    payload = json.loads(raw)
    rows = payload["rows"]
    ac.check(payload["columns"] == STOCK_FIELDS and len(rows) == 250000, "Inventory shape")
    for i, (site, product, qty, level, status) in enumerate(rows):
        ac.check(site == f"W{i//10000+1:03d}" and product == f"P{i%10000+1:05d}"
                 and type(qty) is int and type(level) is int and min(qty, level) >= 0
                 and status == ("OUT_OF_STOCK" if qty == 0 else
                                "LOW_STOCK" if qty <= level else "IN_STOCK"), "Inventory mismatch")
    return rows


@lru_cache(maxsize=len(FILES))
def _decode(name, blob):
    # Cache immutable records only. Deduplicate repeated dimension labels locally.
    if name == INVENTORY:
        rows, fields = _stock(blob), STOCK_FIELDS
    else:
        rows = ac.decode(name, blob, manifest())
        fields = ac.SCHEMAS[name].split()
    record = namedtuple("SnapshotRow", fields)
    labels = {}
    for i, row in enumerate(rows):
        for j, value in enumerate(row):
            if isinstance(value, str):
                row[j] = labels.setdefault(value, value)
        rows[i] = record(*row)
    return tuple(rows)


def load(name):
    """Read a fixed asset ID. Recheck bytes even when decoded rows are cached."""
    if type(name) is not str or name not in FILES:
        raise AssetError()
    meta = manifest()
    try:
        blob = _read(FILES[name], ac.MAX_BYTES)
        expected = (meta["base_sha256"]["portal_assets/inventory_snapshot.json.gz"]
                    if name == INVENTORY else meta["assets"][name]["sha256"])
        if ac.digest(blob) != expected:
            raise AssetError()
        return _decode(name, blob)
    except (OSError, EOFError, ValueError, TypeError, LookupError, RuntimeError):
        raise AssetError() from None
