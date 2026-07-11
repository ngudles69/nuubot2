from __future__ import annotations

from dataclasses import dataclass, field
from types import ModuleType

from .config import ENTER_LONG, ENTER_SHORT, Event
from .executor_registry import executor_family


@dataclass(frozen=True, slots=True)
class SignalCapabilities:
    actions: frozenset[str] = field(default_factory=frozenset)
    fields: frozenset[str] = field(default_factory=frozenset)
    payload_paths: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True, slots=True)
class SignalRequirement:
    any_actions: frozenset[str] = field(default_factory=frozenset)
    actions: frozenset[str] = field(default_factory=frozenset)
    fields: frozenset[str] = field(default_factory=frozenset)
    payload_paths: frozenset[str] = field(default_factory=frozenset)


def capabilities(module: ModuleType) -> SignalCapabilities:
    raw = getattr(module, "CAPABILITIES", {})
    if not isinstance(raw, dict):
        return SignalCapabilities()
    signal_list = getattr(module, "SIGNAL_LIST", raw.get("signal_list", raw.get("actions", ())))
    return SignalCapabilities(
        actions=frozenset(str(value) for value in signal_list),
        fields=frozenset(str(value) for value in raw.get("fields", ())),
        payload_paths=frozenset(str(value) for value in raw.get("payload_paths", raw.get("payload_keys", ()))),
    )


def requirement_for_executor(executor_kind: str) -> SignalRequirement:
    family = executor_family(executor_kind)
    fields = {"atr"} if family in {"tradebot", "pyramidbot"} else set()
    payload_paths = set()
    if executor_kind == "pyramidbot-hurst":
        payload_paths.add("regimes.hurst.state")
    elif executor_kind == "pyramidbot-momentum":
        payload_paths.add("momentum.state")
    return SignalRequirement(any_actions=frozenset({ENTER_LONG, ENTER_SHORT}), fields=frozenset(fields), payload_paths=frozenset(payload_paths))


def check_signal_contract(executor_kind: str, signaler_kind: str, caps: SignalCapabilities) -> None:
    requirement = requirement_for_executor(executor_kind)
    missing_actions = requirement.any_actions and not (requirement.any_actions & caps.actions)
    missing_named_actions = set() if "*" in caps.actions else requirement.actions - caps.actions
    missing_fields = requirement.fields - caps.fields
    missing_payload = set() if "*" in caps.payload_paths else requirement.payload_paths - caps.payload_paths
    problems = []
    if missing_actions:
        actions = ", ".join(sorted(requirement.any_actions))
        problems.append(f"one of actions [{actions}]")
    if missing_named_actions:
        problems.append(f"actions [{', '.join(sorted(missing_named_actions))}]")
    if missing_fields:
        problems.append(f"fields [{', '.join(sorted(missing_fields))}]")
    if missing_payload:
        problems.append(f"payload paths [{', '.join(sorted(missing_payload))}]")
    if problems:
        needed = "; ".join(problems)
        raise RuntimeError(f"executor_kind {executor_kind} requires signaler {signaler_kind} to emit {needed}")


def payload_path_exists(payload: dict[str, object], path: str) -> bool:
    current: object = payload
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return False
        current = current[part]
    return current is not None and current != ""


def signal_missing_requirements(event: Event, requirement: SignalRequirement) -> list[str]:
    missing = []
    if "atr" in requirement.fields and event.atr <= 0:
        missing.append("atr")
    for path in requirement.payload_paths:
        if not payload_path_exists(event.payload, path):
            missing.append(f"payload:{path}")
    return missing
