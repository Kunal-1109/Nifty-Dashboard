"""NIFTY Framework V4 - SMC-based decision-support engine for NIFTY intraday trading."""
from .config import DEFAULT, Config
from .engine import V4Engine

__all__ = ["Config", "DEFAULT", "V4Engine"]
__version__ = "4.0.0"
