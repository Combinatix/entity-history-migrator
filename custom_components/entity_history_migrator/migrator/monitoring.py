"""Persistent monitoring sessions and conservative crash recovery watermark."""

from __future__ import annotations

import asyncio
from datetime import datetime
from uuid import uuid4

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from ..const import MONITORING_STORAGE_KEY, MONITORING_STORAGE_VERSION
from .timeline import EntityTimeline


class MonitoringCoverage:
    """The timeline holds session facts; only the small watermark is overwritten."""

    def __init__(self, hass: HomeAssistant, timeline: EntityTimeline, *, store=None):
        self.timeline = timeline
        self._store = store if store is not None else Store(
            hass, MONITORING_STORAGE_VERSION, MONITORING_STORAGE_KEY,
        )
        self._lock = asyncio.Lock()
        self.session_id: str | None = None
        self.started_at: str | None = None
        self.last_seen: str | None = None

    @staticmethod
    def _valid_timestamp(value) -> bool:
        try:
            return isinstance(value, str) and datetime.fromisoformat(value).utcoffset() is not None
        except (ValueError, TypeError):
            return False

    def invalidate(self) -> None:
        """Never advance coverage after an unrecorded or failed lifecycle event."""
        self.timeline.monitoring_healthy = False

    async def _save(self, session_id: str, timestamp: str, *, running: bool) -> None:
        await self._store.async_save({
            "session_id": session_id, "last_seen": timestamp, "running": running,
        })

    async def has_saved_state(self) -> bool:
        """Detect a stale watermark when the entire Timeline is missing."""
        return await self._store.async_load() is not None

    async def async_recover(self, now: str) -> str | None:
        """Close a crashed session only to its matching durable watermark."""
        async with self._lock:
            active = self.timeline.open_monitoring_session()
            if active is None:
                return None
            session_id = active["monitoring_session_id"]
            start = active["event_timestamp"]
            data = await self._store.async_load()
            watermark = self.timeline.last_session_fact(session_id, start)
            if isinstance(data, dict) and data.get("session_id") == session_id:
                candidate = data.get("last_seen")
                if self._valid_timestamp(candidate) and start <= candidate <= now:
                    watermark = max(watermark, candidate)
            if watermark > now:
                raise ValueError("Clock is earlier than a recorded monitoring fact")
            await self.timeline.async_monitoring_stop(session_id, watermark, recovered=True)
            await self._save(session_id, watermark, running=False)
            self.last_seen = watermark
            return watermark

    async def async_start(self, timestamp: str) -> str:
        async with self._lock:
            if self.session_id is not None:
                raise RuntimeError("Monitoring session already running")
            session_id = uuid4().hex
            await self.timeline.async_monitoring_start(session_id, timestamp)
            try:
                await self._save(session_id, timestamp, running=True)
            except BaseException:
                self.invalidate()
                raise
            self.session_id = session_id
            self.started_at = self.last_seen = timestamp
            return session_id

    async def async_checkpoint(self, timestamp: str, *, pending: bool) -> bool:
        """Advance only when all previously captured events were recorded."""
        async with self._lock:
            if (pending or not self.timeline.monitoring_healthy or self.session_id is None):
                return False
            if timestamp < self.last_seen:
                self.invalidate()
                raise ValueError("Monitoring clock moved backwards")
            try:
                await self._save(self.session_id, timestamp, running=True)
            except BaseException:
                self.invalidate()
                raise
            self.last_seen = timestamp
            return True

    async def async_stop(self, timestamp: str, *, clean: bool) -> str | None:
        async with self._lock:
            if self.session_id is None:
                return None
            session_id = self.session_id
            reliable = clean and self.timeline.monitoring_healthy
            watermark = max(self.last_seen, self.timeline.last_session_fact(session_id, self.started_at))
            if timestamp < watermark:
                reliable = False
            stop = timestamp if reliable else watermark
            if not reliable:
                self.invalidate()
            await self.timeline.async_monitoring_stop(session_id, stop, recovered=not reliable)
            self.session_id = None
            self.last_seen = stop
            await self._save(session_id, stop, running=False)
            return stop
