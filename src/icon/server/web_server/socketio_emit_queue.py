from __future__ import annotations

from multiprocessing import Queue
from typing import TYPE_CHECKING, Any, NotRequired, TypedDict


class EmitEvent(TypedDict):
    event: str
    data: Any
    room: NotRequired[str]


if TYPE_CHECKING:
    EmitQueue = Queue[EmitEvent]
else:
    # `Queue` is not subscriptable at runtime, but the alias is only used in
    # annotations, so the bare class suffices at runtime.
    EmitQueue = Queue
