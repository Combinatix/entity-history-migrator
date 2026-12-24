"""Append-only Entity Registry lifecycle timeline."""

from __future__ import annotations

import asyncio
from typing import Literal, NotRequired, TypedDict
from uuid import uuid4

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from ..const import TIMELINE_STORAGE_KEY, TIMELINE_STORAGE_VERSION


class TimelineEvent(TypedDict, total=False):
    """One immutable observed Entity Registry lifecycle event."""

    id: str
    registry_entry_id: str
    event_type: Literal["baseline", "create", "rename", "delete", "restore", "monitoring_start", "monitoring_stop"]
    event_timestamp: str
    entity_id: str
    previous_entity_id: NotRequired[str]
    boundary_estimated: NotRequired[bool]
    monitoring_session_id: NotRequired[str]
    recovered: NotRequired[bool]
    # Derived context on detached snapshots only; never saved in entity rows.
    monitoring_windows: NotRequired[list[tuple[str, str | None]]]



class EntityTimeline:
    """Persistent append-only lifecycle facts keyed by stable registry ID.

    The Home Assistant Entity Registry is authoritative for the current state.
    This timeline retains observed lifecycle facts and initial observations.
    Estimated boundaries are observations, not proof of earlier ownership.
    """

    def __init__(self, hass: HomeAssistant, *, store=None) -> None:
        # Store injection is used only by isolated diagnostics.
        self._store = store if store is not None else Store[list[TimelineEvent]](
            hass,
            TIMELINE_STORAGE_VERSION,
            TIMELINE_STORAGE_KEY,
        )
        self.revision = object()  # In-memory snapshot identity for derived counts.
        self._events: list[TimelineEvent] = []
        self._by_id: dict[str, TimelineEvent] = {}
        self._by_registry: dict[str, list[TimelineEvent]] = {}
        self._lock = asyncio.Lock()
        self._monitoring_session: str | None = None
        self.monitoring_healthy = True
        self.monitoring_closing = False

    def _set_events(self, events: list[TimelineEvent]) -> None:
        self._events = sorted(events, key=lambda item: item["event_timestamp"])
        index: dict[str, list[TimelineEvent]] = {}
        for event in self._events:
            if "registry_entry_id" in event:
                index.setdefault(event["registry_entry_id"], []).append(event)
        self.revision = object()
        self._by_registry = index
        self._by_id = {event["id"]: event for events in index.values() for event in events}

    def event_by_id(self, event_id: str) -> TimelineEvent:
        """Return the persisted lifecycle fact for a Journal request."""
        return dict(self._by_id[event_id])

    def current_rename_revision(self, registry_entry_id: str) -> str | None:
        """A Delete or Restore invalidates the former rename even for the same alias."""
        events = self._by_registry.get(registry_entry_id)
        return events[-1]["id"] if events and events[-1]["event_type"] == "rename" else None

    async def _async_save_events_locked(self, events: list[TimelineEvent]) -> None:
        """Publish the new in-memory snapshot only after the save succeeds."""
        ordered = sorted(events, key=lambda item: item["event_timestamp"])
        await self._store.async_save(ordered)
        self._set_events(ordered)

    @staticmethod
    def _opening_event(
        registry_entry_id: str, entity_id: str, timestamp: str, event_type: str,
    ) -> TimelineEvent:
        return {
            "id": uuid4().hex,
            "registry_entry_id": registry_entry_id,
            "event_type": event_type,
            "event_timestamp": timestamp,
            "entity_id": entity_id,
        }

    async def async_append_baselines(
        self, identities: tuple[tuple[str, str], ...], timestamp: str,
    ) -> int:
        """Record previously unknown active identities with one store save."""
        async with self._lock:
            known = set(self._by_registry)
            added = []
            for registry_id, entity_id in identities:
                if registry_id in known:
                    continue
                known.add(registry_id)
                added.append(self._opening_event(registry_id, entity_id, timestamp, "baseline"))
            if added:
                await self._async_save_events_locked([*self._events, *added])
            return len(added)

    async def async_record_creation(
        self, registry_entry_id: str, entity_id: str, timestamp: str,
    ) -> TimelineEvent | None:
        """Classify a live create as a new identity, restore or duplicate."""
        async with self._lock:
            latest = self.latest_event(registry_entry_id)
            if latest is not None:
                if latest["event_type"] != "delete":
                    return None
                return await self._async_restore_locked(
                    latest, entity_id, timestamp, boundary_estimated=False,
                )
            event = self._opening_event(registry_entry_id, entity_id, timestamp, "create")
            self._tag_live_fact(event)
            await self._async_save_events_locked([*self._events, event])
            return dict(event)

    async def async_load(self) -> None:
        """Load only the clean-start lifecycle format; never normalize old facts."""
        raw = await self._store.async_load()
        if raw is None:
            raw = []
        if not isinstance(raw, list):
            raise ValueError("Invalid EHM Timeline; restore a matching backup")
        seen = set()
        identities = set()
        for event in raw:
            if not isinstance(event, dict):
                raise ValueError("Invalid EHM Timeline event")
            event_type = event.get("event_type")
            required = {"id", "event_type", "event_timestamp"}
            allowed = set(required)
            if event_type in {"monitoring_start", "monitoring_stop"}:
                required.add("monitoring_session_id")
                allowed.update({"monitoring_session_id", "recovered"})
            elif event_type in {"baseline", "create", "rename", "delete", "restore"}:
                required.update({"registry_entry_id", "entity_id"})
                if event_type in {"rename", "restore"}:
                    required.add("previous_entity_id")
                allowed.update(required | {"boundary_estimated", "monitoring_session_id"})
                registry_id = event.get("registry_entry_id")
                if registry_id not in identities:
                    if event_type not in {"baseline", "create"}:
                        raise ValueError("Timeline must begin with a Baseline or Create")
                    identities.add(registry_id)
            else:
                raise ValueError("Unknown Timeline event type; clean-start metadata required")
            if (not required <= event.keys() or not event.keys() <= allowed
                    or any(not isinstance(event[k], str) or not event[k] for k in required)
                    or event["id"] in seen):
                raise ValueError("Invalid or legacy Timeline; clean-start metadata required")
            seen.add(event["id"])
        self._set_events(raw)
        self.monitoring_windows()

    def monitoring_events(self) -> tuple[dict, ...]:
        """Global coverage events are not entity lifecycle events."""
        return tuple(dict(item) for item in self._events
                     if item["event_type"] in {"monitoring_start", "monitoring_stop"})

    def monitoring_windows(self) -> list[tuple[str, str | None]]:
        """Return ordered, non-overlapping half-open monitoring sessions."""
        windows = []
        active = None
        for event in self.monitoring_events():
            timestamp = event["event_timestamp"]
            session = event["monitoring_session_id"]
            if event["event_type"] == "monitoring_start":
                if active is not None or (windows and timestamp < windows[-1][1]):
                    raise ValueError("Overlapping monitoring sessions")
                active = (session, timestamp)
            else:
                if active is None or session != active[0] or timestamp < active[1]:
                    raise ValueError("Invalid monitoring stop")
                windows.append((active[1], timestamp))
                active = None
        if active is not None:
            windows.append((active[1], None))
        return windows

    def open_monitoring_session(self) -> dict | None:
        events = self.monitoring_events()
        if events and events[-1]["event_type"] == "monitoring_start":
            return events[-1]
        return None

    def last_session_fact(self, session_id: str, start: str) -> str:
        """Latest durably recorded live fact from a serialized listener."""
        return max((item["event_timestamp"] for item in self._events
                    if item.get("monitoring_session_id") == session_id
                    and "registry_entry_id" in item and not item.get("boundary_estimated")),
                   default=start)

    async def async_monitoring_start(self, session_id: str, timestamp: str) -> None:
        async with self._lock:
            windows = self.monitoring_windows()
            if windows and (windows[-1][1] is None or timestamp < windows[-1][1]):
                raise ValueError("Cannot start overlapping monitoring session")
            event = {"id": uuid4().hex, "event_type": "monitoring_start",
                     "event_timestamp": timestamp, "monitoring_session_id": session_id}
            await self._async_save_events_locked([*self._events, event])
            self._monitoring_session = session_id
            self.monitoring_healthy = True
            self.monitoring_closing = False

    async def async_monitoring_stop(self, session_id: str, timestamp: str, *, recovered: bool) -> None:
        async with self._lock:
            active = self.open_monitoring_session()
            if active is None or active["monitoring_session_id"] != session_id:
                raise ValueError("Monitoring session is not open")
            if timestamp < active["event_timestamp"] or timestamp < self.last_session_fact(
                session_id, active["event_timestamp"],
            ):
                raise ValueError("Monitoring stop precedes a recorded fact")
            event = {"id": uuid4().hex, "event_type": "monitoring_stop",
                     "event_timestamp": timestamp, "monitoring_session_id": session_id,
                     "recovered": recovered}
            await self._async_save_events_locked([*self._events, event])
            self._monitoring_session = None

    def _tag_live_fact(self, event: TimelineEvent) -> None:
        if self._monitoring_session is not None:
            if not self.monitoring_healthy:
                raise RuntimeError("Monitoring is unreliable; reload required")
            if not event.get("boundary_estimated"):
                active = self.open_monitoring_session()
                if active is None or event["event_timestamp"] < self.last_session_fact(
                    self._monitoring_session, active["event_timestamp"],
                ):
                    self.monitoring_healthy = False
                    raise ValueError("Lifecycle timestamp precedes a recorded monitoring fact")
                event["monitoring_session_id"] = self._monitoring_session

    async def async_append_rename(
        self,
        registry_entry_id: str,
        previous_entity_id: str,
        entity_id: str,
        event_timestamp: str,
        *,
        boundary_estimated: bool = False,
    ) -> TimelineEvent:
        """Append one rename fact without rewriting previous lifecycle facts."""
        event = self._opening_event(registry_entry_id, entity_id, event_timestamp, "rename")
        event["previous_entity_id"] = previous_entity_id
        if boundary_estimated:
            event["boundary_estimated"] = True
        return await self._async_append(event)

    async def async_append_delete(
        self,
        registry_entry_id: str,
        entity_id: str,
        event_timestamp: str,
        *,
        boundary_estimated: bool = False,
    ) -> TimelineEvent:
        """Append one deletion fact and close the current ownership interval."""
        event = self._opening_event(registry_entry_id, entity_id, event_timestamp, "delete")
        if boundary_estimated:
            event["boundary_estimated"] = True
        return await self._async_append(event)

    async def async_append_restore(
        self,
        registry_entry_id: str,
        entity_id: str,
        event_timestamp: str,
        *,
        boundary_estimated: bool = False,
    ) -> TimelineEvent | None:
        """Record restoration only when the same registry entry was deleted."""
        async with self._lock:
            latest = self.latest_event(registry_entry_id)
            if latest is None:
                return None
            if latest["event_type"] == "restore":
                return latest if latest["entity_id"] == entity_id else None
            if latest["event_type"] != "delete":
                return None
            return await self._async_restore_locked(
                latest, entity_id, event_timestamp, boundary_estimated=boundary_estimated,
            )

    async def _async_restore_locked(
        self, deletion: TimelineEvent, entity_id: str, timestamp: str, *,
        boundary_estimated: bool,
    ) -> TimelineEvent:
        event = self._opening_event(deletion["registry_entry_id"], entity_id, timestamp, "restore")
        event["previous_entity_id"] = deletion["entity_id"]
        if boundary_estimated:
            event["boundary_estimated"] = True
        self._tag_live_fact(event)
        await self._async_save_events_locked([*self._events, event])
        return dict(event)

    async def _async_append(self, event: TimelineEvent) -> TimelineEvent:
        async with self._lock:
            self._tag_live_fact(event)
            latest = self.latest_event(event["registry_entry_id"])
            if latest is not None and {k: v for k, v in latest.items() if k != "id"} == {
                k: v for k, v in event.items() if k != "id"
            }:
                return latest
            await self._async_save_events_locked([*self._events, event])
            return dict(event)

    def entries(self) -> tuple[TimelineEvent, ...]:
        """Return a detached snapshot of all lifecycle events."""
        return tuple(dict(item) for item in self._events if "registry_entry_id" in item)

    def counts(self) -> tuple[int, int]:
        lifecycle = len(self._by_id)
        return lifecycle, len(self._events) - lifecycle

    def latest_events(self) -> dict[str, TimelineEvent]:
        return {owner: dict(events[-1]) for owner, events in self._by_registry.items()}

    def event_ids(self, kinds: set[str], owner: str | None = None) -> set[str]:
        events = self._by_registry.get(owner, ()) if owner is not None else self._by_id.values()
        return {event["id"] for event in events if event["event_type"] in kinds}

    def grouped(self) -> dict[str, tuple[TimelineEvent, ...]]:
        """Return all lifecycle events grouped by stable registry entry ID."""
        return {key: tuple(map(dict, events)) for key, events in self._by_registry.items()}

    def latest_event(self, registry_entry_id: str) -> TimelineEvent | None:
        """Return the latest lifecycle fact for one registry entry."""
        events = self._by_registry.get(registry_entry_id, ())
        return dict(events[-1]) if events else None

    def restoration_for_deletion(self, deletion: TimelineEvent) -> TimelineEvent | None:
        """Find the restore paired with this exact deletion, not a later deletion."""
        if deletion["event_type"] != "delete":
            return None
        events = self._by_registry.get(deletion["registry_entry_id"], ())
        for index, event in enumerate(events[:-1]):
            if event["id"] == deletion["id"] and event["event_type"] == "delete":
                following = events[index + 1]
                if following["event_type"] == "restore":
                    return dict(following)
                break
        return None

    def rename_grouped(self) -> dict[str, tuple[TimelineEvent, ...]]:
        """Return historical rename events grouped by registry identity."""
        result: dict[str, tuple[TimelineEvent, ...]] = {}
        for registry_entry_id, events in self.grouped().items():
            renames = tuple(
                event for event in events if event["event_type"] == "rename"
            )
            if renames:
                result[registry_entry_id] = renames
        return result

    def lifecycle_events_through(
        self,
        registry_entry_id: str,
        timeline_event_id: str,
    ) -> tuple[TimelineEvent, ...]:
        """Return all lifecycle facts through one immutable lifecycle event."""
        lifecycle = self._by_registry.get(registry_entry_id, ())
        through: list[TimelineEvent] = []
        windows = self.monitoring_windows()
        for item in lifecycle:
            snapshot = dict(item)
            through.append(snapshot)
            if item["id"] == timeline_event_id:
                snapshot["monitoring_windows"] = windows
                return tuple(through)
        raise KeyError(
            f"Timeline event {timeline_event_id} was not found for "
            f"registry entry {registry_entry_id}"
        )

    def latest_rename_revision(self, registry_entry_id: str) -> str | None:
        """Return the latest rename event ID for one registry entry."""
        return next((event["id"] for event in reversed(self._by_registry.get(registry_entry_id, ()))
                     if event["event_type"] == "rename"), None)

    def deletion_events(self) -> tuple[TimelineEvent, ...]:
        """Return all recorded deletions in chronological order."""
        return tuple(
            dict(item) for item in self._events if item["event_type"] == "delete"
        )

    def current_alias_start(
        self,
        registry_entry_id: str,
        entity_id: str,
        fallback_start: str,
    ) -> str:
        """Return the start of the currently active ownership interval."""
        latest = self.latest_event(registry_entry_id)
        if latest and latest["event_type"] in {"baseline", "create", "rename", "restore"}:
            if latest["entity_id"] == entity_id:
                return latest["event_timestamp"]
        return fallback_start

    def known_entity_ids(self) -> set[str]:
        """Return every entity_id ever observed in the lifecycle timeline."""
        result: set[str] = set()
        for item in self._events:
            entity_id = item.get("entity_id")
            previous = item.get("previous_entity_id")
            if entity_id:
                result.add(entity_id)
            if previous:
                result.add(previous)
        return result

