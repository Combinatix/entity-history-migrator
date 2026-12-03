"""Reusable, database- and Home Assistant-independent Entity ID navigation."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import NamedTuple


class PrefixLevel(NamedTuple):
    """A visible navigation level, or a leaf with individual Entity IDs."""

    prefix: str
    groups: dict[str, tuple[str, ...]]
    individuals: tuple[str, ...]
    individual_only: bool = False
    all_only: bool = False

    @property
    def count(self) -> int:
        return len(self.individuals) + sum(map(len, self.groups.values()))

    @property
    def label(self) -> str:
        scope = self.prefix.removesuffix(".") or "All domains"
        if self.all_only:
            return f"{scope} — Select All"
        return f"{scope} — Individual entities" if self.individual_only else scope


def _partition(
    prefix: str, entity_ids: tuple[str, ...],
) -> tuple[dict[str, tuple[str, ...]], tuple[str, ...]]:
    """Partition by the next complete underscore-delimited token."""
    buckets: dict[str, list[str]] = {}
    individuals: list[str] = []
    for entity_id in entity_ids:
        token, separator, suffix = entity_id[len(prefix):].partition("_")
        if not token or not separator or not suffix:
            individuals.append(entity_id)
        else:
            buckets.setdefault(prefix + token + "_", []).append(entity_id)

    groups: dict[str, tuple[str, ...]] = {}
    for key, members in buckets.items():
        if len(members) == 1:
            individuals.extend(members)
            continue
        # Collapse shared intermediate tokens; they do not split the group.
        while True:
            tails = [member[len(key):].partition("_") for member in members]
            token, separator, suffix = tails[0]
            if not token or not separator or not suffix:
                break
            if any(t != token or not sep or not rest for t, sep, rest in tails):
                break
            key += token + "_"
        groups[key] = tuple(members)
    return dict(sorted(groups.items())), tuple(sorted(individuals))


class EntityPrefixNavigator:
    """Keep visible navigation history, using a fresh set of IDs per view."""

    def __init__(self, domain: str | None) -> None:
        # None is the flat all-domains branch entered from the domain menu.
        self._path: list[tuple[str, str]] = [
            (domain + ".", "groups") if domain is not None else ("", "all")
        ]

    def level(self, entity_ids: Iterable[str]) -> PrefixLevel:
        prefix, mode = self._path[-1]
        members = tuple(sorted({item for item in entity_ids if item.startswith(prefix)}))
        if mode == "all":
            return PrefixLevel(prefix, {}, members, all_only=True)
        groups, individuals = _partition(prefix, members)
        if mode == "individual":
            return PrefixLevel(prefix, {}, individuals, True)

        # A sole group containing everything adds no useful navigation choice.
        # Skip that intermediate scope without adding an invisible Back level.
        while len(groups) == 1 and not individuals:
            prefix, members = next(iter(groups.items()))
            groups, individuals = _partition(prefix, members)
        return PrefixLevel(prefix, groups, individuals)

    def open_group(self, level: PrefixLevel, prefix: str) -> None:
        if prefix not in level.groups:
            raise ValueError("Unknown group")
        self._path.append((prefix, "groups"))

    def open_individuals(self, level: PrefixLevel) -> None:
        if not level.groups or not level.individuals:
            raise ValueError("No mixed-level individual branch")
        self._path.append((level.prefix, "individual"))

    def open_all(self, level: PrefixLevel) -> None:
        """Flatten the visible branch without adding hidden navigation levels."""
        if not level.groups:
            raise ValueError("Select All requires a grouped menu")
        self._path.append((level.prefix, "all"))

    def back(self) -> bool:
        """Pop one visible navigation level; False means return to domains."""
        if len(self._path) == 1:
            return False
        self._path.pop()
        return True


def entity_options(
    entity_ids: Iterable[str], record_counts: Mapping[str, int],
) -> list[dict[str, str]]:
    """Decorate labels only; never change the submitted physical Entity ID."""
    result = []
    for entity_id in entity_ids:
        count = record_counts.get(entity_id)
        display = f"{count:,}".replace(",", " ") if count is not None else "unknown"
        result.append({"value": entity_id, "label": f"{entity_id} ({display})"})
    return result
