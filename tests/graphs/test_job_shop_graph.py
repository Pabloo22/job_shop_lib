import copy
from collections import defaultdict
import pytest
import networkx as nx

from job_shop_lib import JobShopInstance, Operation
from job_shop_lib.exceptions import (
    UninitializedAttributeError,
    ValidationError,
)
from job_shop_lib.graphs import (
    EdgeType,
    JobShopGraph,
    Node,
    NodeType,
    add_conjunctive_edges,
    add_disjunctive_edges,
    add_source_sink_edges,
    add_source_sink_nodes,
    build_complete_resource_task_graph,
    build_disjunctive_graph,
)


def test_initialization(example_job_shop_instance):
    graph = JobShopGraph(example_job_shop_instance)
    assert graph.instance is example_job_shop_instance
    assert len(graph.nodes) == graph.instance.num_operations


def test_nodes(example_job_shop_instance):
    graph = JobShopGraph(example_job_shop_instance)
    add_source_sink_nodes(graph)
    assert graph.nodes == [
        data["node"] for _, data in graph.get_networkx_graph().nodes(data=True)
    ]


def test_node_ids(example_job_shop_instance):
    """
    Tests that node IDs are correctly formatted tuples, that nodes can be
    retrieved by their ID, and that local IDs are sequential per type.
    """
    graph = JobShopGraph(example_job_shop_instance)
    add_source_sink_nodes(graph)

    nodes_by_type = defaultdict(list)

    # Part 1: Verify ID format and that the node is accessible by its ID
    for node in graph.nodes:
        node_id = node.node_id

        # Assert the ID is a tuple of (str, int)
        assert isinstance(node_id, tuple)
        assert len(node_id) == 2
        assert isinstance(node_id[0], str)
        assert isinstance(node_id[1], int)

        # Assert the node type in the ID matches the node's actual type
        assert node_id[0] == node.node_type.name.lower()

        # Assert that we can retrieve the exact same node using its ID
        # This tests the `nodes_map` functionality.
        assert graph.nodes_map[node_id] is node

        # Group nodes for the next part of the test
        nodes_by_type[node.node_type].append(node)

    # Part 2: Verify that local IDs are sequential for each type
    for _, nodes_of_that_type in nodes_by_type.items():
        # Extract the local_id (the integer) from each node's tuple ID
        local_ids = [node.node_id[1] for node in nodes_of_that_type]
        local_ids.sort()

        # Assert that the local IDs form a complete sequence from 0..N-1
        assert local_ids == list(range(len(nodes_of_that_type)))


def test_node_types(example_job_shop_instance):
    graph = JobShopGraph(example_job_shop_instance)
    assert all(node.node_type == NodeType.OPERATION for node in graph.nodes)
    add_source_sink_nodes(graph)
    assert all(
        node.node_type in (NodeType.OPERATION, NodeType.SOURCE, NodeType.SINK)
        for node in graph.nodes
    )


def test_nodes_by_type(example_job_shop_instance):
    graph = JobShopGraph(example_job_shop_instance)
    add_source_sink_nodes(graph)

    all_nodes = set()
    for nodes in graph.nodes_by_type.values():
        all_nodes.update(nodes)

    assert all_nodes == set(graph.nodes)


def test_nodes_by_machine(example_job_shop_instance):
    graph = JobShopGraph(example_job_shop_instance)

    # Intermediate operations to test against potential side effects
    add_source_sink_nodes(graph)
    add_conjunctive_edges(graph)
    add_disjunctive_edges(graph)
    add_source_sink_edges(graph)

    for machine_id, nodes in enumerate(graph.nodes_by_machine):
        assert all(node.operation.machine_id == machine_id for node in nodes)


def test_nodes_by_job(example_job_shop_instance):
    graph = JobShopGraph(example_job_shop_instance)

    # Intermediate operations to test against potential side effects
    add_source_sink_nodes(graph)
    add_conjunctive_edges(graph)
    add_disjunctive_edges(graph)
    add_source_sink_edges(graph)

    for job_id, nodes in enumerate(graph.nodes_by_job):
        assert all(node.operation.job_id == job_id for node in nodes)


def test_operation_nodes_addition(example_job_shop_instance):
    graph = JobShopGraph(example_job_shop_instance)
    operation_nodes = [
        node for node in graph.nodes if node.node_type == NodeType.OPERATION
    ]
    assert len(operation_nodes) == sum(
        len(job) for job in example_job_shop_instance.jobs
    )


def test_remove_node(example_job_shop_instance):
    graph = JobShopGraph(example_job_shop_instance)
    # Initially add some nodes to the graph
    add_source_sink_nodes(graph)
    add_conjunctive_edges(graph)
    add_disjunctive_edges(graph)
    add_source_sink_edges(graph)
    # Dynamically select valid tuple IDs to remove.
    # This is more robust than hardcoding integer indices.
    op_nodes = graph.nodes_by_type[NodeType.OPERATION]
    # Ensure there are enough nodes to run the test
    assert len(op_nodes) >= 7, "Test instance needs at least 7 operations"
    nodes_to_remove = [
        op_nodes[0],
        op_nodes[3],
        op_nodes[6],
    ]

    # Remove nodes using their correct tuple IDs
    for node in nodes_to_remove:
        graph.remove_node(node.node_id)

    # Verify the nodes are no longer in the graph's node set
    for node in nodes_to_remove:
        assert node not in graph.nodes
        with pytest.raises(UninitializedAttributeError):
            _ = node.node_id

    # Verify the `removed_nodes` attribute is updated correctly via the API
    for node in nodes_to_remove:
        assert graph.is_removed(node)

    # This part of the test remains valid as it uses the is_removed() helper
    graph.remove_isolated_nodes()
    isolated_nodes = list(nx.isolates(graph.get_networkx_graph()))
    assert not isolated_nodes

    # Verify the integrity of the remaining graph structure
    remaining_node_ids = {
        node.node_id for node in graph.nodes if not graph.is_removed(node)
    }
    for u, v in graph.get_networkx_graph().edges():
        assert u in remaining_node_ids
        assert v in remaining_node_ids


def test_get_machine_node(example_job_shop_instance: JobShopInstance):
    graph = build_complete_resource_task_graph(example_job_shop_instance)

    for machine_id in range(example_job_shop_instance.num_machines):
        machine_node = graph.get_machine_node(machine_id)
        assert machine_node.node_type == NodeType.MACHINE
        assert machine_node.machine_id == machine_id


def test_get_job_node(example_job_shop_instance: JobShopInstance):
    graph = build_complete_resource_task_graph(example_job_shop_instance)

    for job_id in range(example_job_shop_instance.num_jobs):
        job_node = graph.get_job_node(job_id)
        assert job_node.node_type == NodeType.JOB
        assert job_node.job_id == job_id


def test_get_operation_node(example_job_shop_instance: JobShopInstance):
    graph = build_complete_resource_task_graph(example_job_shop_instance)

    for job in example_job_shop_instance.jobs:
        for operation in job:
            operation_node = graph.get_operation_node(operation.operation_id)
            assert operation_node.node_type == NodeType.OPERATION
            assert (
                operation_node.operation.operation_id == operation.operation_id
            )


def _assert_is_consistent(graph: JobShopGraph):
    """Checks that all the data structures describe the same graph."""
    assert set(graph.adjacency_in) == set(graph.nodes)
    assert set(graph.adjacency_out) == set(graph.nodes)
    assert graph.nodes_map == {node.node_id: node for node in graph.nodes}
    for nodes in graph.nodes_by_type.values():
        assert [node.node_id[1] for node in nodes] == list(range(len(nodes)))
    assert not any(graph.is_removed(node) for node in graph.nodes)

    outgoing = {
        (edge_type, u.node_id, v.node_id)
        for u, edges in graph.adjacency_out.items()
        for edge_type, neighbors in edges.items()
        for v in neighbors
    }
    incoming = {
        (edge_type, u.node_id, v.node_id)
        for v, edges in graph.adjacency_in.items()
        for edge_type, neighbors in edges.items()
        for u in neighbors
    }
    assert outgoing == incoming
    assert len(outgoing) == graph.num_edges
    assert graph.num_edges == sum(
        edges.shape[1] for edges in graph.edge_index_dict.values()
    )


def test_remove_node_keeps_graph_consistent(
    example_job_shop_instance: JobShopInstance, seeded_rng
):
    for builder in (
        build_disjunctive_graph,
        build_complete_resource_task_graph,
    ):
        graph = builder(example_job_shop_instance)
        _assert_is_consistent(graph)
        while graph.nodes:
            node = seeded_rng.choice(graph.nodes)
            graph.remove_node(node.node_id)
            assert graph.is_removed(node)
            _assert_is_consistent(graph)
        assert graph.num_edges == 0


def test_removed_node_cannot_be_mistaken_for_another(
    example_job_shop_instance: JobShopInstance,
):
    graph = JobShopGraph(example_job_shop_instance)
    node, next_node, other = graph.nodes[:3]
    graph.remove_node(node.node_id)

    assert next_node.node_id == ("operation", 0)
    assert node != next_node
    with pytest.raises(UninitializedAttributeError):
        graph.remove_node(node.node_id)
    with pytest.raises(ValidationError):
        graph.add_edge(node, other)
    assert not graph.is_removed(next_node)


def test_removal_is_tracked_per_node(
    example_job_shop_instance: JobShopInstance,
):
    graph = JobShopGraph(example_job_shop_instance)
    nodes = [Node(NodeType.GLOBAL) for _ in range(3)]
    for node in nodes:
        graph.add_node(node)
    graph.remove_node(nodes[1].node_id)

    assert [graph.is_removed(node) for node in nodes] == [False, True, False]
    assert nodes[2] in graph.non_removed_nodes()

    # The identifiers of removed nodes must not be reused
    new_node = Node(NodeType.GLOBAL)
    graph.add_node(new_node)
    assert not graph.is_removed(new_node)
    assert graph.is_removed(nodes[1])


def test_edges_can_be_added_after_removing_a_node(
    example_job_shop_instance: JobShopInstance,
):
    graph = JobShopGraph(example_job_shop_instance)
    graph.remove_node(("operation", 0))
    add_conjunctive_edges(graph)
    # One edge less than 3 jobs * 2 edges
    assert graph.num_edges == 5
    _assert_is_consistent(graph)

    graph = JobShopGraph(example_job_shop_instance)
    graph.remove_node(("operation", 0))
    graph.remove_isolated_nodes()
    assert not graph.nodes


def test_adding_a_node_twice_raises_error(
    example_job_shop_instance: JobShopInstance,
):
    graph = JobShopGraph(example_job_shop_instance)
    node = graph.nodes[0]
    with pytest.raises(ValidationError):
        graph.add_node(node)
    with pytest.raises(ValidationError):
        graph.add_node(Node(NodeType.OPERATION, operation=node.operation))

    # It is allowed if the first one has been removed
    graph.remove_node(node.node_id)
    graph.add_node(node)
    assert not graph.is_removed(node)


def test_edges_are_not_duplicated(
    flexible_job_shop_instance2x2: JobShopInstance,
):
    """Operations that share more than one machine must be connected once."""
    graph = JobShopGraph(flexible_job_shop_instance2x2)
    add_disjunctive_edges(graph)
    assert graph.num_edges == 4 * 3
    _assert_is_consistent(graph)

    node1, node2 = graph.nodes[:2]
    graph.remove_edge(node1, node2, type=EdgeType.DISJUNCTIVE)
    assert not graph.has_edge(node1, node2, type=EdgeType.DISJUNCTIVE)
    assert graph.has_edge(node2, node1, type=EdgeType.DISJUNCTIVE)
    _assert_is_consistent(graph)
    with pytest.raises(ValidationError):
        graph.remove_edge(node1, node2, type=EdgeType.DISJUNCTIVE)


def test_edge_attributes(example_job_shop_instance: JobShopInstance):
    graph = JobShopGraph(example_job_shop_instance)
    node1, node2, node3 = graph.nodes[:3]
    graph.add_edge(node1, node2, weight=5)
    graph.add_edge(node2, node3, weight=6)
    graph.add_edge(node2, node3, color="red")

    expected_type = ("operation", "to", "operation")
    nx_graph = graph.get_networkx_graph()
    assert nx_graph.edges[node1.node_id, node2.node_id] == {
        "type": expected_type,
        "weight": 5,
    }

    # Attributes must follow the nodes when their ids change
    graph.remove_node(node1.node_id)
    nx_graph = graph.get_networkx_graph()
    assert list(nx_graph.edges(data=True)) == [
        (
            ("operation", 0),
            ("operation", 1),
            {"type": expected_type, "weight": 6, "color": "red"},
        )
    ]


@pytest.mark.parametrize(
    "edge_type, expected_relation",
    [
        (None, "to"),
        (EdgeType.CONJUNCTIVE, "CONJUNCTIVE"),
        ("precedes", "precedes"),
        (("operation", "precedes", "operation"), "precedes"),
    ],
)
def test_edge_type(
    example_job_shop_instance: JobShopInstance, edge_type, expected_relation
):
    graph = JobShopGraph(example_job_shop_instance)
    node1, node2 = graph.nodes[:2]
    graph.add_edge(node1, node2, type=edge_type)
    expected_type = ("operation", expected_relation, "operation")
    assert graph.edge_types == {expected_type}
    assert graph.edge_index_dict[expected_type].tolist() == [[0], [1]]

    graph.remove_edge(node1, node2, type=edge_type)
    assert graph.num_edges == 0
    assert graph.edge_index_dict[expected_type].shape == (2, 0)


@pytest.mark.parametrize("edge_type", [1, ("machine", "to", "operation")])
def test_invalid_edge_type(
    example_job_shop_instance: JobShopInstance, edge_type
):
    graph = JobShopGraph(example_job_shop_instance)
    with pytest.raises(ValidationError):
        graph.add_edge(*graph.nodes[:2], type=edge_type)


def test_edge_types_of_disjunctive_graph(
    example_job_shop_instance: JobShopInstance,
):
    graph = build_disjunctive_graph(example_job_shop_instance)
    assert graph.edge_types == {
        ("operation", "DISJUNCTIVE", "operation"),
        ("operation", "CONJUNCTIVE", "operation"),
        ("source", "CONJUNCTIVE", "operation"),
        ("operation", "CONJUNCTIVE", "sink"),
    }
    assert set(graph.edge_index_dict) == graph.edge_types


@pytest.mark.parametrize(
    "node_id", [0, 3, ("operation", 99), ("machine", 0), ("unknown", 0)]
)
def test_removing_an_unknown_node_raises_error(
    example_job_shop_instance: JobShopInstance, node_id
):
    """Integer ids were valid in v1. They must not be ignored silently."""
    graph = build_disjunctive_graph(example_job_shop_instance)
    num_nodes = len(graph.nodes)
    with pytest.raises(ValidationError):
        graph.remove_node(node_id)
    assert len(graph.nodes) == num_nodes
    _assert_is_consistent(graph)


def test_remove_edge_with_nodes_from_another_graph(
    example_job_shop_instance: JobShopInstance,
):
    """The ids of nodes from a copy may refer to different nodes."""
    original_graph = build_disjunctive_graph(example_job_shop_instance)
    old_nodes = [original_graph.get_operation_node(i) for i in range(3)]
    graph = copy.deepcopy(original_graph)
    graph.remove_node(graph.get_operation_node(0).node_id)
    num_edges = graph.num_edges

    with pytest.raises(ValidationError):
        graph.remove_edge(
            old_nodes[1], old_nodes[2], type=EdgeType.CONJUNCTIVE
        )
    assert graph.num_edges == num_edges
    _assert_is_consistent(graph)
    assert graph.get_networkx_graph().number_of_nodes() == len(graph.nodes)

    # The edges of removed nodes do not exist, so there is nothing to do
    graph.remove_edge(old_nodes[0], old_nodes[1], type=EdgeType.CONJUNCTIVE)
    assert graph.num_edges == num_edges

    nodes = [graph.get_operation_node(i) for i in range(3)]
    graph.remove_edge(nodes[1], nodes[2], type=EdgeType.CONJUNCTIVE)
    assert graph.num_edges == num_edges - 1
    _assert_is_consistent(graph)


def test_reading_attributes_does_not_change_the_graph(
    example_job_shop_instance: JobShopInstance,
):
    graph = build_disjunctive_graph(example_job_shop_instance)
    node = graph.nodes[0]
    unknown_edge_type = ("operation", "to", "machine")
    for dictionary, unknown_key in (
        (graph.removed_nodes, "machine"),
        (graph.instance_id_map, "machine"),
        (graph.adjacency_in[node], unknown_edge_type),
        (graph.adjacency_out[node], unknown_edge_type),
    ):
        with pytest.raises(KeyError):
            _ = dictionary[unknown_key]  # type: ignore[index]
        assert unknown_key not in dictionary
    assert set(graph.edge_index_dict) == graph.edge_types


@pytest.mark.parametrize(
    "get_nodes",
    [
        lambda graph: graph.nodes,
        lambda graph: graph.nodes_by_type[NodeType.OPERATION],
        lambda graph: graph.nodes_by_machine[0],
        lambda graph: graph.nodes_by_job[0],
    ],
    ids=["nodes", "nodes_by_type", "nodes_by_machine", "nodes_by_job"],
)
def test_nodes_can_be_removed_inside_a_loop(
    example_job_shop_instance: JobShopInstance, get_nodes
):
    graph = build_disjunctive_graph(example_job_shop_instance)
    num_nodes = len(graph.nodes)
    num_nodes_to_remove = len(get_nodes(graph))
    assert num_nodes_to_remove > 1

    for node in get_nodes(graph):
        graph.remove_node(node.node_id)

    assert not get_nodes(graph)
    assert len(graph.nodes) == num_nodes - num_nodes_to_remove
    _assert_is_consistent(graph)


def _operation_from_another_instance(**attributes) -> Operation:
    operation = Operation(attributes.pop("machines", 0), 1)
    operation.job_id = 0
    operation.position_in_job = 0
    operation.operation_id = 0
    for name, value in attributes.items():
        setattr(operation, name, value)
    return operation


@pytest.mark.parametrize(
    "node",
    [
        Node(NodeType.MACHINE, machine_id=3),
        Node(NodeType.MACHINE, machine_id=-1),
        Node(NodeType.JOB, job_id=3),
        Node(NodeType.JOB, job_id=-1),
        Node(
            NodeType.OPERATION,
            operation=_operation_from_another_instance(operation_id=9),
        ),
        Node(
            NodeType.OPERATION,
            operation=_operation_from_another_instance(job_id=3),
        ),
        Node(
            NodeType.OPERATION,
            operation=_operation_from_another_instance(machines=[0, 3]),
        ),
    ],
    ids=repr,
)
def test_adding_a_node_that_is_not_in_the_instance_raises_error(
    example_job_shop_instance: JobShopInstance, node: Node
):
    """The instance has 3 jobs, 3 machines, and 9 operations."""
    graph = JobShopGraph(example_job_shop_instance, add_operation_nodes=False)
    with pytest.raises(ValidationError, match="not in the instance"):
        graph.add_node(node)

    assert not graph.nodes
    assert not graph.removed_nodes
    assert not any(graph.nodes_by_job + graph.nodes_by_machine)
    _assert_is_consistent(graph)


if __name__ == "__main__":
    pytest.main(["-vv", "tests/graphs/test_job_shop_graph.py"])
