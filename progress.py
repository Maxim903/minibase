"""
Avancement des traitements longs, affiché dans la console (barre de progression).

Les scripts écrivent sur stderr des lignes « ##progress {json} » : phase en cours, nombre traité
et total. run_action.py les intercepte (elles n'apparaissent pas dans le journal) et dépose
le dernier état dans le bucket, que la console lit pendant l'exécution.
Hors console, les lignes sont simplement ignorées par le lecteur.
"""
from __future__ import annotations

import json
import sys
import threading
import time
from typing import Iterable, Iterator, TypeVar

PREFIX = "##progress "
_lock = threading.Lock()
_last = 0.0
T = TypeVar("T")


def progress(phase: str, done: int | None = None, total: int | None = None, *,
             part: int | None = None, parts: int | None = None, force: bool = False, **extra) -> None:
    """Signale l'avancement. Limité à une ligne toutes les 2 s, sauf début/fin de phase ou force."""
    global _last
    with _lock:
        now = time.monotonic()
        edge = done in (None, 0) or (total is not None and done is not None and done >= total)
        if not (force or edge) and now - _last < 2:
            return
        _last = now
        state = {"phase": phase, "done": done, "total": total, **extra}
        if part:
            state.update(part=part, parts=parts)
        print(PREFIX + json.dumps(state, ensure_ascii=False), file=sys.stderr, flush=True)


class Counter:
    """Compteur partagé entre threads : tick() à chaque élément terminé."""

    def __init__(self, phase: str, total: int, **kw):
        self.phase, self.total, self.kw, self.done = phase, total, kw, 0
        self._lock = threading.Lock()
        progress(phase, 0, total, **kw)

    def tick(self, n: int = 1, **extra) -> None:
        with self._lock:
            self.done += n
            done = self.done
        progress(self.phase, done, self.total, **self.kw, **extra)


def track(items: Iterable[T], phase: str, total: int | None = None, **kw) -> Iterator[T]:
    """Parcourt items en signalant l'avancement."""
    items = list(items) if total is None else items
    total = len(items) if total is None else total
    progress(phase, 0, total, **kw)
    for i, it in enumerate(items, 1):
        yield it
        progress(phase, i, total, **kw)
