"""Isolated archive safety tests; no production database access."""

import importlib.util
import sys
from types import SimpleNamespace
from unittest.mock import patch


def run_tests(component):
    path = component / "backends" / "ledger_archive.py"
    spec = importlib.util.spec_from_file_location("_ehm_archive_test", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    m = module
    tags = {tag: f"value_{tag}" for tag in m.TAGS}
    timestamp = 1796572800123456789
    point = m.LedgerPoint(timestamp, tuple(sorted(tags.items())), 42)
    assert m._rfc3339(timestamp).endswith(".123456789Z")
    source = m.SOURCE
    archive = source + "_archived_2026_12_06"
    storage = {source: {point}, archive: {point}}
    deletes = []
    writes = []
    fail_copy = False
    corrupt_copy = False

    class Client:
        def query_api(self):
            return self

        def query(self, query, org):
            import json
            import re
            name = json.loads(re.search(r'r\._measurement == ("[^"]+")', query).group(1))
            rows = [
                SimpleNamespace(values={
                    "_measurement": name, "_field": "record_count",
                    "_value": p.value, "_archive_ns": p.timestamp, **dict(p.tags),
                })
                for p in storage.get(name, ())
            ]
            return [SimpleNamespace(records=rows)]

        def write_api(self, **kwargs):
            return self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def write(self, **kwargs):
            assert kwargs["write_precision"] == "ns"
            if fail_copy:
                raise RuntimeError("Injected write failure")
            for p in kwargs["record"]:
                assert p.precision == "ns"
                writes.append(p)
                storage.setdefault(p.measurement, set()).add(m.LedgerPoint(
                    p.timestamp, tuple(sorted(p.tags.items())),
                    p.value + int(corrupt_copy),
                ))

        def delete_api(self):
            return self

        def delete(self, **kwargs):
            assert kwargs["predicate"] == f'_measurement="{source}"'
            assert kwargs["start"] == m._rfc3339(timestamp)
            assert kwargs["stop"] == m._rfc3339(timestamp + 1)
            deletes.append(kwargs)
            storage[source] = set()

        def close(self):
            pass

    backend = SimpleNamespace(
        settings={"bucket": "test", "organization": "test"},
        _new_client=Client,
    )
    plan = m.prepare_archive(backend, "2026_12_06")
    assert plan.destination == archive + "_1"
    assert plan.points == {point}
    assert not deletes
    try:
        m.finish_archive(backend, plan)
    except RuntimeError:
        pass
    else:
        raise AssertionError("Unverified archive authorized deletion")
    assert not deletes
    class FakePoint:
        def __init__(self, measurement):
            self.measurement = measurement
            self.tags = {}

        def tag(self, key, value):
            self.tags[key] = value

        def field(self, key, value):
            assert key == "record_count"
            self.value = value

        def time(self, timestamp, precision):
            self.timestamp = timestamp
            self.precision = precision

    with patch.dict(sys.modules, {
        "influxdb_client": SimpleNamespace(Point=FakePoint, WritePrecision=SimpleNamespace(NS="ns")),
        "influxdb_client.client.write_api": SimpleNamespace(SYNCHRONOUS=object()),
    }):
        fail_copy = True
        try:
            m.copy_archive(backend, plan)
        except RuntimeError:
            pass
        else:
            raise AssertionError("Copy failure not propagated")
        assert storage[source] == {point} and not deletes
        fail_copy = False
        corrupt_copy = True
        try:
            m.copy_archive(backend, plan)
        except RuntimeError:
            pass
        else:
            raise AssertionError("Corrupt copy accepted")
        assert storage[source] == {point} and not deletes
        # A partial archive is never overwritten, even if its schema differs.
        storage[plan.destination] = {m.LedgerPoint(timestamp, point.tags[:-1], 42)}
        plan = m.prepare_archive(backend, "2026_12_06")
        assert plan.destination == archive + "_2"
        corrupt_copy = False
        m.copy_archive(backend, plan)
        assert storage[plan.destination] == {point}
        assert storage[source] == {point} and not deletes
    storage[source] = {m.LedgerPoint(timestamp, point.tags, 43)}
    try:
        m.finish_archive(backend, plan)
    except RuntimeError:
        pass
    else:
        raise AssertionError("Changed source authorized deletion")
    assert not deletes
    storage[source] = {point}
    m.finish_archive(backend, plan)
    assert len(deletes) == 1
    assert storage[archive] == {point}
    assert storage[plan.destination] == {point}
    assert not storage[source]
    assert not m.prepare_archive(backend, "2026_12_06").points
    storage[source] = {m.LedgerPoint(timestamp, point.tags[:-1], 42)}
    try:
        m.prepare_archive(backend, "2026_12_06")
    except RuntimeError:
        pass
    else:
        raise AssertionError("Unknown schema accepted")
