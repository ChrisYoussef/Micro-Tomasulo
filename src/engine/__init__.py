"""Engine loop, configuration, per-cycle stats, and the GUI-facing snapshot."""

from .config import Config
from .engine import TomasuloEngine
from .snapshot import Snapshot
from .stage_order import STAGE_ORDER, Stage
from .stats import InstructionRecord, StatsCollector


def create_engine(config: Config | None = None):
    """The simulator for ``config.architecture``: only one is active at a time."""
    config = config or Config()
    if config.architecture == "pipeline":
        from src.pipeline import RegularPipeline  # imported here: it imports this package

        return RegularPipeline(config)
    return TomasuloEngine(config)

__all__ = [
    "STAGE_ORDER",
    "Config",
    "InstructionRecord",
    "Snapshot",
    "Stage",
    "StatsCollector",
    "TomasuloEngine",
    "create_engine",
]
