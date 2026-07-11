from __future__ import annotations

from types import ModuleType

from .signalers import emacross, manual, momregime


SIGNALER_MODULES: dict[str, ModuleType] = {
    manual.KIND: manual,
    emacross.KIND: emacross,
    momregime.KIND: momregime,
}


def signaler_module(kind: str) -> ModuleType:
    try:
        return SIGNALER_MODULES[kind]
    except KeyError as exc:
        raise RuntimeError(f"unsupported signal_kind: {kind}") from exc
