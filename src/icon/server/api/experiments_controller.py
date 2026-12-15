import logging
from dataclasses import asdict
from typing import TYPE_CHECKING, Any

import pydase

from icon.server.api.models.experiment_dict import (
    ExperimentDict,
)
from icon.server.api.parameters_controller import get_added_removed_and_updated_keys

if TYPE_CHECKING:
    from icon.server.web_server.socketio_emit_queue import EmitQueue


logger = logging.getLogger(__name__)


class ExperimentsController(pydase.DataService):
    """Controller for experiment metadata.

    Stores the current set of experiments and exposes them to the API.
    Updates are compared against the existing metadata and, if changes
    are detected, an update event is pushed to the Socket.IO emit queue.
    """

    def __init__(self, *, emit_queue: "EmitQueue") -> None:
        super().__init__()
        self._experiments: ExperimentDict = {}
        self.hardware_description: str = ""
        self._emit_queue = emit_queue

    def get_experiments(self) -> dict[str, dict[str, Any]]:
        """Return the current experiment metadata.

        Returns:
            Mapping of experiment IDs to their metadata.
        """
        return {key: vars(val) for key, val in self._experiments.items()}

    def get_metadata(self, experiment_id: str) -> dict[str, Any]:
        """Serve experiment metadata for experiment id `experiment_id`."""
        return vars(self._experiments[experiment_id])

    def _update_experiment_metadata(self, new_experiments: ExperimentDict) -> None:
        """Replace experiment metadata and emit an update event if changed.

        Compares the current and new metadata to detect added, removed, or updated
        experiments. If any changes are found, the new metadata is stored and an
        `"experiments.update"` event is placed in the Socket.IO emit queue.

        Args:
            new_experiments: Latest experiment metadata.
        """
        logger.debug("Updating experiment metadata...")

        added_exps, removes_exps, updated_exps = get_added_removed_and_updated_keys(
            new_dict=new_experiments, cached_dict=self._experiments
        )
        self._experiments = new_experiments

        if added_exps or removes_exps or updated_exps:
            self._emit_queue.put(
                {
                    "event": "experiments.update",
                    "data": {
                        name: asdict(data) for name, data in new_experiments.items()
                    },
                }
            )

    def get_hardware_description(self) -> str:
        """Return a json string describing the experiment setup."""
        return self.hardware_description
