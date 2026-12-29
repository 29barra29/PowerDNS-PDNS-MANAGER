"""Sperre je (Server, Zone) fuer "lesen, aendern, schreiben".

PowerDNS ersetzt immer ganze RRsets. Lesen zwei gleichzeitige Anfragen denselben Stand, ueberschreibt die zweite den
Wert der ersten – beide melden ``saved``. Die Sperre gilt im Prozess; das genuegt, weil das Panel mit genau einem
Prozess laeuft. Aenderungen am Panel vorbei (API, zweites Panel) sieht sie nicht.

Ein haengender Server darf die Zone nicht blockieren: nach ``LOCK_WAIT`` Sekunden wird ohne Sperre geschrieben.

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

# Schwache Verweise: ohne Wartende verschwindet der Eintrag (kein Aufraeumen, kein Bezug zu einem alten Event-Loop)
_locks: "WeakValueDictionary[tuple[str, str], asyncio.Lock]" = WeakValueDictionary()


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
        lock = _locks[key] = asyncio.Lock()
    try:
        await asyncio.wait_for(lock.acquire(), LOCK_WAIT)
    except asyncio.TimeoutError:
        logger.warning("[%s] Zone %s seit %.0f s von einer anderen Aenderung belegt – schreibe ohne Sperre",
                       server, key[1], LOCK_WAIT)
        yield HeldLock(None)
        return
    held = HeldLock(lock)
    try:
        yield held
    finally:
        held.release()
