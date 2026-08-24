"""Agent package: the tool-use loop, its prompts, and its progress events."""

from .events import ProgressEvent
from .loop import TimeMachineAgent, generate_capsule

__all__ = ["TimeMachineAgent", "generate_capsule", "ProgressEvent"]
