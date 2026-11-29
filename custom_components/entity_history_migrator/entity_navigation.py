"""Reusable, database- and Home Assistant-independent Entity ID navigation."""

from __future__ import annotations

from collections.abc import Iterable
from typing import NamedTuple


class PrefixLevel(NamedTuple):
    """A visible navigation level, or a leaf with individual Entity IDs."""

    prefix: str
    groups: dict[str, tuple[str, ...]]
    individuals: tuple[str, ...]
    individual_only: bool = False

    @property
    def count(self) -> int:
        return len(self.individuals) + sum(map(len, self.groups.values()))

    @property
    def label(self) -> str:
        scope = self.prefix.removesuffix(".")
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

    def __init__(self, domain: str) -> None:
        self._path: list[tuple[str, bool]] = [(domain + ".", False)]

    def level(self, entity_ids: Iterable[str]) -> PrefixLevel:
        prefix, individual_only = self._path[-1]
        members = tuple(sorted({item for item in entity_ids if item.startswith(prefix)}))
        groups, individuals = _partition(prefix, members)
        if individual_only:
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
        self._path.append((prefix, False))

    def open_individuals(self, level: PrefixLevel) -> None:
        if not level.groups or not level.individuals:
            raise ValueError("No mixed-level individual branch")
        self._path.append((level.prefix, True))

    def back(self) -> bool:
        """Pop one visible navigation level; False means return to domains."""
        if len(self._path) == 1:
            return False
        self._path.pop()
        return True
