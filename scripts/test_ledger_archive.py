"""Isolated archive safety tests; no production database access."""

import importlib.util
import sys
from types import SimpleNamespace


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
    storage[plan.destination] = {point}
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
