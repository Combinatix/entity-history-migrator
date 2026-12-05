"""Reusable, database- and Home Assistant-independent Entity ID navigation."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
import re
from typing import Any, NamedTuple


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
        # Display only; a wildcard never participates in actual ID selection.
        return f"{self.prefix}*"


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


class EntitySelectionFlow:
    """Shared navigation for Orphanic Repairs and Ignore List.

    Concrete HA flows supply the manager, IDs, rendering and action handlers;
    all menu snapshots and selection validation are owned per flow instance.
    """

    def _domain_counts(self, manager: Any) -> Counter[str]:
        return Counter(entity_id.split(".", 1)[0] for entity_id in self._nav_ids(manager))

    def _available_ids(self, manager: Any) -> list[str]:
        domain = getattr(self, "_selected_domain", None)
        return [
            entity_id for entity_id in self._nav_ids(manager)
            if domain is None or entity_id.split(".", 1)[0] == domain
        ]

    def _root_options(self, manager: Any) -> tuple[dict[str, str], Counter[str]]:
        self._clear_selection()
        counts = self._domain_counts(manager)
        options = {
            f"domain_{domain}": f"{domain} ({count})"
            for domain, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))
        }
        self._selected_domain = None
        self._root_snapshot = tuple(sorted(set(self._nav_ids(manager))))
        options["select_all"] = f"Select All ({len(self._root_snapshot)})"
        return options, counts

    def _clear_selection(self) -> None:
        self._selected_ids: list[str] | None = None
        self._leaf_snapshot: tuple[str, ...] = ()
        self._menu_level: PrefixLevel | None = None
        self._root_snapshot: tuple[str, ...] = ()
        self._group_options: dict[str, str] = {}

    def __getattr__(self, name: str) -> Any:
        """Route native dynamic menu steps without accepting unshown groups."""
        domain_prefix = "async_step_domain_"
        if name.startswith(domain_prefix):
            domain = name.removeprefix(domain_prefix)
            if not re.fullmatch(r"[a-z][a-z0-9_]*", domain):
                raise AttributeError(name)

            async def async_select_domain(
                user_input: dict[str, Any] | None = None,
            ) -> Any:
                manager = self._manager()
                if manager is None:
                    return self.async_abort(reason=self._nav_missing)
                if domain not in self._domain_counts(manager):
                    return await self._nav_root()
                self._selected_domain = domain
                self._navigator = EntityPrefixNavigator(domain)
                self._clear_selection()
                return await self._show_current()

            return async_select_domain

        key = name.removeprefix("async_step_")
        options = self.__dict__.get("_group_options", {})
        if name.startswith("async_step_group_") and key in options:
            prefix = options[key]

            async def async_select_group(
                user_input: dict[str, Any] | None = None,
            ) -> Any:
                manager = self._manager()
                if manager is None:
                    return self.async_abort(reason=self._nav_missing)
                level = self._navigator.level(self._available_ids(manager))
                if level != self._menu_level or prefix not in level.groups:
                    return self.async_abort(reason=self._nav_stale)
                self._navigator.open_group(level, prefix)
                self._clear_selection()
                return await self._show_current()

            return async_select_group
        raise AttributeError(name)

    async def _show_current(self) -> Any:
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason=self._nav_missing)
        available = self._available_ids(manager)
        level = self._navigator.level(available)
        while not level.count:
            self._clear_selection()
            if not self._navigator.back():
                return await self._nav_root()
            level = self._navigator.level(available)

        if not level.groups:
            return self._render_form(level, manager.record_counts)

        self._clear_selection()
        self._menu_level = level
        self._group_options = {
            f"group_{index}": prefix
            for index, prefix in enumerate(level.groups)
        }
        options = {
            key: f"{prefix} ({len(level.groups[prefix])})"
            for key, prefix in self._group_options.items()
        }
        if level.individuals:
            options["individual_entities"] = f"Individual entities ({len(level.individuals)})"
        options["select_all"] = f"Select All ({level.count})"
        options["back_level"] = "← Back"
        return self.async_show_menu(
            step_id=self._nav_group_step,
            menu_options=options,
            description_placeholders={
                "scope": level.label,
                "count": str(level.count),
            },
        )

    async def async_step_individual_entities(
        self, user_input: dict[str, Any] | None = None
    ) -> Any:
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason=self._nav_missing)
        level = self._navigator.level(self._available_ids(manager))
        if level != self._menu_level or not level.groups or not level.individuals:
            return self.async_abort(reason=self._nav_stale)
        self._navigator.open_individuals(level)
        self._clear_selection()
        return await self._show_current()

    async def async_step_select_all(
        self, user_input: dict[str, Any] | None = None
    ) -> Any:
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason=self._nav_missing)
        if self._menu_level is not None:
            level = self._navigator.level(self._available_ids(manager))
            if level != self._menu_level or not level.groups:
                return self.async_abort(reason=self._nav_stale)
            self._navigator.open_all(level)
        else:
            current = tuple(sorted(set(self._nav_ids(manager))))
            if not self._root_snapshot or current != self._root_snapshot:
                return self.async_abort(reason=self._nav_stale)
            self._selected_domain = None
            self._navigator = EntityPrefixNavigator(None)
        self._clear_selection()
        return await self._show_current()

    async def async_step_back_level(
        self, user_input: dict[str, Any] | None = None
    ) -> Any:
        self._clear_selection()
        if not self._navigator.back():
            return await self._nav_root()
        return await self._show_current()

    def _prepare_leaf(self, level: PrefixLevel) -> None:
        self._menu_level = None
        self._root_snapshot = ()
        self._group_options = {}
        self._leaf_snapshot = level.individuals
        # A new leaf starts fully selected; an explicitly empty selection is
        # distinct from a new leaf. Never select newly added IDs on Back.
        self._selected_ids = (
            list(level.individuals) if self._selected_ids is None else
            [item for item in self._selected_ids if item in level.individuals]
        )

    async def _submit_selection(
        self, user_input: dict[str, Any] | None = None
    ) -> Any:
        if user_input is None:
            return await self._show_current()
        # Back is navigation, not an operation; it accepts an empty selection.
        action = user_input.get("action")
        if action == "back":
            return await self.async_step_back_level()

        manager = self._manager()
        if manager is None:
            return self.async_abort(reason=self._nav_missing)
        level = self._navigator.level(self._available_ids(manager))
        if level.groups or not level.count:
            return self.async_abort(reason=self._nav_stale)

        selected = user_input.get("entity_ids", [])
        errors: dict[str, str] = {}
        if (
            not isinstance(selected, list)
            or not selected
            or not all(isinstance(item, str) for item in selected)
        ):
            errors["entity_ids"] = "invalid_selection"
        elif (
            not set(selected).issubset(self._leaf_snapshot)
            or not set(selected).issubset(level.individuals)
        ):
            return self.async_abort(reason=self._nav_stale)
        if action not in self._nav_actions:
            errors["action"] = "invalid_action"

        self._selected_ids = (
            sorted({item for item in selected
                    if isinstance(item, str) and item in self._leaf_snapshot
                    and item in level.individuals})
            if isinstance(selected, list) else []
        )
        if errors:
            return self._render_form(level, manager.record_counts, errors)

        return await self._apply_selection(manager, action)
