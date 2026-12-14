"""Model-independent verification with finite or opt-in persistent execution."""
from .engine import Task, Conflict
from .adapters import Profile, PROFILES, agent
from .protocols import final_output
from .runner import run_persistent

__all__ = ["Task","Conflict","Profile","PROFILES","agent","final_output","run_persistent"]
__version__ = "0.6.0.dev1"
