"""Sperre je (Server, Zone) fuer "lesen, aendern, schreiben".

PowerDNS ersetzt immer ganze RRsets. Lesen zwei gleichzeitige Anfragen denselben Stand, ueberschreibt die zweite den
Wert der ersten – beide melden ``saved``. Die Sperre gilt im Prozess; das genuegt, weil das Panel mit genau einem
Prozess laeuft. Aenderungen am Panel vorbei (API, zweites Panel) sieht sie nicht.

Ein haengender Server darf die Zone nicht blockieren: nach ``LOCK_WAIT`` Sekunden wird ohne Sperre geschrieben.
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from weakref import WeakValueDictionary

from app.services.rrsets import norm_name

logger = logging.getLogger(__name__)

LOCK_WAIT = 15.0  # Sekunden

# Schwache Verweise: ohne Wartende verschwindet der Eintrag (kein Aufraeumen, kein Bezug zu einem alten Event-Loop)
_locks: "WeakValueDictionary[tuple[str, str], asyncio.Lock]" = WeakValueDictionary()


@asynccontextmanager
async def zone_write_lock(server: str, zone_id: str):
    key = (server, norm_name(zone_id))
    lock = _locks.get(key)
    if lock is None:
        lock = _locks[key] = asyncio.Lock()
    try:
        await asyncio.wait_for(lock.acquire(), LOCK_WAIT)
    except asyncio.TimeoutError:
        logger.warning("[%s] Zone %s seit %.0f s von einer anderen Aenderung belegt – schreibe ohne Sperre",
                       server, key[1], LOCK_WAIT)
        yield
        return
    try:
        yield
    finally:
        lock.release()
