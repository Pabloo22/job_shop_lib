"""Home of the `DisjunctiveGraphUpdater` class."""

from job_shop_lib import ScheduledOperation
from job_shop_lib.graphs import EdgeType, Node
from job_shop_lib.graphs.graph_updaters import (
    ResidualGraphUpdater,
)
from job_shop_lib.exceptions import ValidationError


class DisjunctiveGraphUpdater(ResidualGraphUpdater):
    """Updates the graph based on the completed operations.

    This observer updates the graph by removing the completed
    operation, machine and job nodes from the graph. It subscribes to the
    :class:`~job_shop_lib.dispatching.feature_observers.IsCompletedObserver`
    to determine which operations, machines and jobs have been completed.

    After an operation is dispatched, one of two disjunctive arcs that
    connected it with the previous operation is dropped. Similarly, the
    disjunctive arcs associated with the previous scheduled operation are
    removed.

    Attributes:
        remove_completed_machine_nodes:
            If ``True``, removes completed machine nodes from the graph.
        remove_completed_job_nodes:
            If ``True``, removes completed job nodes from the graph.

    Args:
        dispatcher:
            The dispatcher instance to observe.
        job_shop_graph:
            The job shop graph to update.
        subscribe:
            If ``True``, automatically subscribes the observer to the
            dispatcher. Defaults to ``True``.
        remove_completed_machine_nodes:
            If ``True``, removes completed machine nodes from the graph.
            Defaults to ``True``.
        remove_completed_job_nodes:
            If ``True``, removes completed job nodes from the graph.
            Defaults to ``True``.
    """

    def update(self, scheduled_operation: ScheduledOperation) -> None:
        """Updates the disjunctive graph.

        After an operation is dispatched, one of two arcs that connected it
        with the previous operation is dropped. Similarly, the disjunctive
        arcs associated with the previous scheduled operation are removed.

        Args:
            scheduled_operation:
                The scheduled operation that was dispatched.
        """
        super().update(scheduled_operation)
        machine_schedule = self.dispatcher.schedule.schedule[
            scheduled_operation.machine_id
        ]
        if len(machine_schedule) <= 1:
            return

        previous_scheduled_operation = machine_schedule[-2]

        # Remove the disjunctive arcs between the scheduled operation and the
        # previous operation
        scheduled_operation_node = self.job_shop_graph.get_operation_node(
            scheduled_operation.operation.operation_id
        )
        # They are not the same object after a reset, because the graph is
        # copied.
        if scheduled_operation_node.operation != scheduled_operation.operation:
            raise ValidationError(
                "Scheduled operation node does not match scheduled operation. "
                "Make sure that the graph and the dispatcher have the same "
                "instance."
            )
        previous_id = previous_scheduled_operation.operation.operation_id
        previous_node = self.job_shop_graph.get_operation_node(previous_id)
        if self.job_shop_graph.is_removed(
            previous_node
        ) or self.job_shop_graph.is_removed(scheduled_operation_node):
            return
        self._remove_disjunctive_edge(scheduled_operation_node, previous_node)

        # Now, remove all the disjunctive edges between the previous scheduled
        # operation and the other operations in the machine schedule
        operations_with_same_machine = (
            self.dispatcher.instance.operations_by_machine[
                scheduled_operation.machine_id
            ]
        )
        already_scheduled_operations = {
            scheduled_op.operation.operation_id
            for scheduled_op in machine_schedule
        }
        for operation in operations_with_same_machine:
            if operation.operation_id in already_scheduled_operations:
                continue
            operation_node = self.job_shop_graph.get_operation_node(
                operation.operation_id
            )
            self._remove_disjunctive_edge(previous_node, operation_node)
            self._remove_disjunctive_edge(operation_node, previous_node)

    def _remove_disjunctive_edge(self, source: Node, destination: Node):
        """Removes the disjunctive edge between the nodes if it exists.

        The edge may have been removed already if both operations can be
        processed by more than one common machine.
        """
        if self.job_shop_graph.has_edge(
            source, destination, type=EdgeType.DISJUNCTIVE
        ):
            self.job_shop_graph.remove_edge(
                source, destination, type=EdgeType.DISJUNCTIVE
            )
