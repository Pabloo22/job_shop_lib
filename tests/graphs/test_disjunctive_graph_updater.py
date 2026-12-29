import pytest

from job_shop_lib import JobShopInstance, Operation
from job_shop_lib.benchmarking import load_benchmark_instance
from job_shop_lib.dispatching import Dispatcher
from job_shop_lib.graphs import EdgeType, build_disjunctive_graph
from job_shop_lib.graphs.graph_updaters import DisjunctiveGraphUpdater


def _flexible_instance() -> JobShopInstance:
    machines = [[0, 1], [1, 2], [0, 1, 2]]
    return JobShopInstance(
        [
            [Operation(machines[(i + j) % 3], i + j + 1) for j in range(3)]
            for i in range(4)
        ],
        name="flexible",
    )


@pytest.mark.parametrize("name", ["ft06", "la01", "flexible"])
def test_disjunctive_edges(name: str, seeded_rng):
    """Checks the disjunctive edges after each step.

    Two operations that have not been scheduled must keep both edges. The last
    scheduled operation of a machine must have only one edge with the previous
    one, and the previous one must not have edges with the rest of the
    operations of the machine.
    """
    instance = (
        _flexible_instance()
        if name == "flexible"
        else load_benchmark_instance(name)
    )
    dispatcher = Dispatcher(instance)
    updater = DisjunctiveGraphUpdater(
        dispatcher, build_disjunctive_graph(instance)
    )

    def has_edge(op1: Operation, op2: Operation) -> bool:
        graph = updater.job_shop_graph
        return graph.has_edge(
            graph.get_operation_node(op1.operation_id),
            graph.get_operation_node(op2.operation_id),
            type=EdgeType.DISJUNCTIVE,
        )

    def is_removed(operation: Operation) -> bool:
        graph = updater.job_shop_graph
        return graph.is_removed(
            graph.get_operation_node(operation.operation_id)
        )

    num_checks = 0
    while not dispatcher.schedule.is_complete():
        operation = seeded_rng.choice(dispatcher.available_operations())
        dispatcher.dispatch(operation, seeded_rng.choice(operation.machines))

        unscheduled = dispatcher.unscheduled_operations()
        for op1 in unscheduled:
            for op2 in unscheduled:
                if op1 is not op2 and set(op1.machines) & set(op2.machines):
                    assert has_edge(op1, op2)

        for machine_id, machine_schedule in enumerate(
            dispatcher.schedule.schedule
        ):
            if len(machine_schedule) < 2:
                continue
            previous, last = [op.operation for op in machine_schedule[-2:]]
            if is_removed(previous) or is_removed(last):
                continue
            num_checks += 1
            assert has_edge(previous, last)
            assert not has_edge(last, previous)
            for other in unscheduled:
                if machine_id in other.machines:
                    assert not has_edge(previous, other)
                    assert not has_edge(other, previous)
    assert num_checks > 0


def test_reset(example_job_shop_instance: JobShopInstance):
    dispatcher = Dispatcher(example_job_shop_instance)
    updater = DisjunctiveGraphUpdater(
        dispatcher, build_disjunctive_graph(example_job_shop_instance)
    )
    num_edges = updater.job_shop_graph.num_edges
    for _ in range(2):
        while not dispatcher.schedule.is_complete():
            dispatcher.dispatch(dispatcher.available_operations()[0])
        assert updater.job_shop_graph.num_edges < num_edges
        dispatcher.reset()
        assert updater.job_shop_graph.num_edges == num_edges
