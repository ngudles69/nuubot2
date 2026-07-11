from __future__ import annotations


EXECUTOR_FAMILY_BY_KIND = {
    "grid": "grid",
    "gridbot-momentum": "grid",
    "gridbot-trend": "grid",
    "gridbot-meanreversion": "grid",
    "simgridbot": "grid",
    "pbot": "pbot",
    "simpbot": "pbot",
    "pyramidbot": "pyramidbot",
    "pyramidbot-hurst": "pyramidbot",
    "pyramidbot-momentum": "pyramidbot",
    "tradebot": "tradebot",
    "trailing-tradebot": "tradebot",
    "simtradebot": "tradebot",
}

EXECUTOR_KINDS = set(EXECUTOR_FAMILY_BY_KIND)
SIM_EXECUTOR_KINDS = {"simgridbot", "simtradebot", "simpbot"}


def executor_family(kind: str) -> str:
    try:
        return EXECUTOR_FAMILY_BY_KIND[kind]
    except KeyError as exc:
        raise RuntimeError(f"unsupported executor_kind: {kind}") from exc


def is_sim_executor(kind: str) -> bool:
    return kind in SIM_EXECUTOR_KINDS


def runner_kind(kind: str) -> str:
    return "sim" if is_sim_executor(kind) else "manual"


def primary_executor_name(kind: str) -> str:
    if kind == "grid":
        return "gridbot"
    if kind in EXECUTOR_KINDS:
        return kind
    return executor_family(kind)


def secondary_executor_name(kind: str) -> str:
    _ = kind
    return "bot2"


def supports_opp_executor(kind: str) -> bool:
    return executor_family(kind) == "grid"


def runtime_executor_family(kind: str, executor_name: str) -> str:
    if executor_name == "bot2":
        return "grid"
    return executor_family(kind)
