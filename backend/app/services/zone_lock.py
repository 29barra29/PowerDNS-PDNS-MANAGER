"""Sperre je (Server, Zone) fuer "lesen, aendern, schreiben".

PowerDNS ersetzt immer ganze RRsets. Lesen zwei gleichzeitige Anfragen denselben Stand, ueberschreibt die zweite den
Wert der ersten – beide melden ``saved``. Die Sperre gilt im Prozess; das genuegt, weil das Panel mit genau einem
Prozess laeuft. Aenderungen am Panel vorbei (API, zweites Panel) sieht sie nicht.

Ein haengender Server darf die Zone nicht blockieren: haelt dieselbe Aenderung die Sperre ``LOCK_WAIT`` Sekunden lang,
wird ohne Sperre geschrieben. Eine lange Schlange allein genuegt dafuer nicht: solange sie vorrueckt, wird gewartet.

Nie zwei Sperren zugleich halten (zwei Anfragen mit verschiedenem Primary wuerden aufeinander warten): wer den Bestand
selbst liest und danach ``fanout.apply_rrsets`` aufruft, uebergibt dort die gehaltene Sperre als ``primary_lock``.
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator, Optional
from weakref import WeakValueDictionary

from app.services.rrsets import norm_name

logger = logging.getLogger(__name__)

LOCK_WAIT = 15.0  # Sekunden


class _ZoneLock(asyncio.Lock):
    """Sperre mit Frist: sie beginnt fuer alle Wartenden neu, sobald die Schlange vorrueckt."""

    def __init__(self) -> None:
        super().__init__()
        self._limits: set[asyncio.Timeout] = set()

    async def acquire_moving(self) -> bool:
        """``False``, wenn dieselbe Aenderung die Sperre ``LOCK_WAIT`` Sekunden lang nicht freigibt."""
        try:
            async with asyncio.timeout(LOCK_WAIT) as limit:
                self._limits.add(limit)
                try:
                    await self.acquire()
                finally:
                    self._limits.discard(limit)
        except TimeoutError:
            return False
        finally:
            limit = None  # sonst haelt eine abgebrochene Anfrage (Frist -> Task -> Traceback) die Sperre im Speicher
        deadline = asyncio.get_running_loop().time() + LOCK_WAIT
        for waiting in self._limits:
            if not waiting.expired():
                waiting.reschedule(deadline)
        return True


# Schwache Verweise: ohne Wartende verschwindet der Eintrag (kein Aufraeumen, kein Bezug zu einem alten Event-Loop)
_locks: "WeakValueDictionary[tuple[str, str], _ZoneLock]" = WeakValueDictionary()


class HeldLock:
    """Gehaltene Sperre; ``release`` gibt sie vor dem Ende des ``async with`` frei."""

    def __init__(self, lock: Optional[asyncio.Lock]):
        self._lock = lock

    def release(self) -> None:
        lock, self._lock = self._lock, None
        if lock is not None:
            lock.release()


@asynccontextmanager
async def zone_write_lock(server: str, zone_id: str) -> AsyncIterator[HeldLock]:
    key = (server, norm_name(zone_id))
    lock = _locks.get(key)
    if lock is None:
        lock = _locks[key] = _ZoneLock()
    if not await lock.acquire_moving():
        logger.warning("[%s] Zone %s seit %.0f s von derselben Aenderung belegt – schreibe ohne Sperre",
                       server, key[1], LOCK_WAIT)
        yield HeldLock(None)
        return
    held = HeldLock(lock)
    try:
        yield held
    finally:
        held.release()
