"""Home of the `JobShopGraph` class."""

import collections
import enum
from typing import Any

import networkx as nx
import numpy as np

from job_shop_lib import JobShopInstance
from job_shop_lib.exceptions import ValidationError
from job_shop_lib.graphs import Node, NodeType


NODE_ATTR = "node"
DEFAULT_RELATION = "to"


# pylint: disable=too-many-instance-attributes
class JobShopGraph:
    """Represents a :class:`JobShopInstance` as a heterogeneous directed graph.

    Internally, the graph is represented using adjacency lists
    (``adjacency_in`` and ``adjacency_out``) for efficient
    addition and removal of nodes and edges.

    The graph can be converted to a
    :class:`networkx.DiGraph` on-demand via the
    :meth:`~JobShopGraph.get_networkx_graph` method.

    This transformation allows for the application of graph algorithms
    to analyze and solve scheduling problems.

    The class generates and manages node identifiers as tuples of the
    form `(node_type_name, local_id)`, e.g., `("operation", 42)`.

    Args:
        instance:
            The job shop instance that the graph represents.
        add_operation_nodes:
            Whether to add nodes of type :class:`NodeType.OPERATION` to the
            to the graph. If set to ``False``, the graph will be empty, and
            operation nodes will need to be added manually.
    """

    __slots__ = {
        "instance": "The job shop instance that the graph represents.",
        "_nodes": "List of all nodes added to the graph.",
        "_nodes_map": (
            "Dictionary mapping node ids to nodes for quick access."
        ),
        "_nodes_by_type": "Dictionary mapping node types to lists of nodes.",
        "_nodes_by_machine": (
            "List of lists mapping machine ids to operation nodes."
        ),
        "_nodes_by_job": "List of lists mapping job ids to operation nodes.",
        "removed_nodes": (
            "Dictionary mapping each node type name to a list of booleans. "
            "The element at index ``i`` indicates whether the node with "
            "``instance_id=i`` has been removed."
        ),
        "instance_id_map": (
            "Dictionary mapping each node type name to a dictionary that maps "
            "instance ids to nodes. It allows for quick access to nodes by "
            "their operation, machine, or job ids. Removed nodes are kept."
        ),
        "adjacency_in": (
            "Dictionary mapping each node to its incoming edges. These are "
            "stored as a dictionary that maps edge types to the list of "
            "source nodes. See :attr:`edge_types`."
        ),
        "adjacency_out": (
            "Dictionary mapping each node to its outgoing edges. These are "
            "stored as a dictionary that maps edge types to the list of "
            "destination nodes. See :attr:`edge_types`."
        ),
        "edge_types": (
            "Set with the types of all the edges that have been added to the "
            "graph. A type is kept even if all its edges are removed later. "
            "Edge types are tuples with the form "
            "``(source_node_type, relation, destination_node_type)``. The "
            "relation is ``'to'`` by default, or the name of the "
            ":class:`EdgeType` (e.g., ``'DISJUNCTIVE'``)."
        ),
        "_edge_attributes": (
            "Dictionary mapping each edge to its additional attributes. Edges "
            "are identified by their type and the instance ids of their nodes."
        ),
    }

    def __init__(
        self, instance: JobShopInstance, add_operation_nodes: bool = True
    ):
        self.instance = instance

        self._nodes: list[Node] = []
        self._nodes_map: dict[tuple[str, int], Node] = {}
        self._nodes_by_type: dict[NodeType, list[Node]] = (
            collections.defaultdict(list)
        )
        self._nodes_by_machine: list[list[Node]] = [
            [] for _ in range(instance.num_machines)
        ]
        self._nodes_by_job: list[list[Node]] = [
            [] for _ in range(instance.num_jobs)
        ]
        # These public attributes are not `defaultdict`s because reading a
        # missing key would add it, and thus change the graph.
        self.removed_nodes: dict[str, list[bool]] = {}
        self.instance_id_map: dict[str, dict[int, Node]] = {}
        self.adjacency_in: dict[
            Node,
            dict[tuple[str, str, str], list[Node]],
        ] = {}
        self.adjacency_out: dict[
            Node,
            dict[tuple[str, str, str], list[Node]],
        ] = {}

        self.edge_types: set[tuple[str, str, str]] = set()
        self._edge_attributes: dict[
            tuple[tuple[str, str, str], int, int], dict[str, Any]
        ] = {}

        if add_operation_nodes:
            self.add_operation_nodes()

    def get_networkx_graph(self) -> nx.DiGraph:
        """Constructs and returns a ``networkx.DiGraph`` object on-demand.

        Each node is represented by their node ID, and all edges have a "type"
        property in their data, along with any additional attribute passed to
        :meth:`add_edge`.

        Note:
            A ``networkx.DiGraph`` can only hold one edge per pair of nodes. If
            two nodes are connected by edges of different types, only the last
            one is kept.
        """
        g = nx.DiGraph()
        # Add only the nodes that have not been removed
        for node_obj in self.non_removed_nodes():
            g.add_node(node_obj.node_id, **{NODE_ATTR: node_obj})

        # Add edges as edges from removed nodes are not included
        # in the graph, as the process of removing nodes also removes
        # all edges connected to them.
        for node, neighbors in self.adjacency_out.items():
            for edge_type, neighbor_nodes in neighbors.items():
                for neighbor in neighbor_nodes:
                    g.add_edge(
                        node.node_id,
                        neighbor.node_id,
                        type=edge_type,
                        **self._edge_attributes[
                            (edge_type, node.instance_id, neighbor.instance_id)
                        ],
                    )
        return g

    @property
    def nodes(self) -> list[Node]:
        """List of the nodes in the graph. It does not include removed ones.

        It is a copy, so nodes can be removed while iterating over it. The same
        applies to :attr:`nodes_by_type`, :attr:`nodes_by_machine`, and
        :attr:`nodes_by_job`.
        """
        return self._nodes.copy()

    @property
    def nodes_map(self) -> dict[tuple[str, int], Node]:
        """Dictionary mapping node ids to nodes for quick access."""
        return self._nodes_map

    @property
    def nodes_by_type(self) -> dict[NodeType, list[Node]]:
        """Dictionary mapping node types to lists of nodes."""
        return collections.defaultdict(
            list,
            {
                node_type: nodes.copy()
                for node_type, nodes in self._nodes_by_type.items()
            },
        )

    @property
    def nodes_by_machine(self) -> list[list[Node]]:
        """List of lists mapping machine ids to operation nodes."""
        return [nodes.copy() for nodes in self._nodes_by_machine]

    @property
    def nodes_by_job(self) -> list[list[Node]]:
        """List of lists mapping job ids to operation nodes."""
        return [nodes.copy() for nodes in self._nodes_by_job]

    @property
    def num_edges(self) -> int:
        """Number of edges in the graph."""
        return len(self._edge_attributes)

    @property
    def num_job_nodes(self) -> int:
        """Number of job nodes in the graph."""
        return len(self._nodes_by_type[NodeType.JOB])

    def add_operation_nodes(self) -> None:
        """Adds operation nodes to the graph."""
        for job in self.instance.jobs:
            for operation in job:
                node = Node(node_type=NodeType.OPERATION, operation=operation)
                self.add_node(node)

    def add_node(self, node_for_adding: Node) -> None:
        """Adds a node to the graph and updates relevant class attributes.

        This method assigns a unique identifier to the node, adds it to the
        graph, and updates the nodes list and the nodes_by_type dictionary. The
        id is a tuple `(node_type_name, local_id)`. If the node is of type
        :class:`NodeType.OPERATION`, it also updates ``nodes_by_job`` and
        ``nodes_by_machine`` based on the operation's job id and machine ids.

        Args:
            node_for_adding:
                The node to be added to the graph.

        Note:
            This method directly modifies the graph attribute as well as
            several other class attributes. Thus, adding nodes to the graph
            should be done exclusively through this method to avoid
            inconsistencies.

        Raises:
            ValidationError:
                If the node is already in the graph, if there is already a
                node representing the same operation, machine, or job, or if
                these are not in the instance.
        """
        node = node_for_adding
        node_type_name = node.node_type.name.lower()
        if self._is_in_graph(node):
            raise ValidationError(f"{node} is already in the graph.")
        self._check_is_in_instance(node)

        if node.node_type == NodeType.OPERATION:
            num_instance_ids = self.instance.num_operations
        elif node.node_type == NodeType.MACHINE:
            num_instance_ids = self.instance.num_machines
        elif node.node_type == NodeType.JOB:
            num_instance_ids = self.instance.num_jobs
        else:
            # These nodes do not represent an element of the instance. They
            # are numbered in the order in which they are added.
            node.instance_id = len(self.removed_nodes.get(node_type_name, []))
            num_instance_ids = node.instance_id + 1

        same_instance_id = self.instance_id_map.get(node_type_name, {}).get(
            node.instance_id
        )
        if same_instance_id is not None and self._is_in_graph(
            same_instance_id
        ):
            raise ValidationError(
                f"The graph already has a {node_type_name} node with id "
                f"{node.instance_id}: {same_instance_id}."
            )

        node.node_id = (
            node_type_name,
            len(self._nodes_by_type[node.node_type]),
        )
        self._nodes_by_type[node.node_type].append(node)
        self._nodes.append(node)
        self._nodes_map[node.node_id] = node
        if node.node_type == NodeType.OPERATION:
            self._nodes_by_job[node.operation.job_id].append(node)
            for machine_id in node.operation.machines:
                self._nodes_by_machine[machine_id].append(node)

        self.instance_id_map.setdefault(node_type_name, {})[
            node.instance_id
        ] = node
        removed = self.removed_nodes.setdefault(node_type_name, [])
        removed.extend([False] * (num_instance_ids - len(removed)))
        removed[node.instance_id] = False

        self.adjacency_in[node] = {}
        self.adjacency_out[node] = {}

    def _check_is_in_instance(self, node: Node) -> None:
        """Raises an error if the ids of the node are not in the instance."""
        machine_ids: list[int] = []
        job_ids: list[int] = []
        operation_ids: list[int] = []
        if node.node_type == NodeType.OPERATION:
            operation_ids.append(node.operation.operation_id)
            job_ids.append(node.operation.job_id)
            machine_ids.extend(node.operation.machines)
        elif node.node_type == NodeType.MACHINE:
            machine_ids.append(node.machine_id)
        elif node.node_type == NodeType.JOB:
            job_ids.append(node.job_id)

        for name, ids, num_ids in (
            ("operation", operation_ids, self.instance.num_operations),
            ("job", job_ids, self.instance.num_jobs),
            ("machine", machine_ids, self.instance.num_machines),
        ):
            for id_ in ids:
                if not 0 <= id_ < num_ids:
                    raise ValidationError(
                        f"Cannot add {node}: {name} {id_} is not in the "
                        f"instance. Valid ids go from 0 to {num_ids - 1}."
                    )

    def _is_in_graph(self, node: Node) -> bool:
        """Returns whether this exact node object is currently in the graph.

        Comparing ids is not enough because they are reused when nodes are
        removed.
        """
        # pylint: disable=protected-access
        if node._node_id is None:
            return False
        return self._nodes_map.get(node._node_id) is node

    @staticmethod
    def _get_edge_type(
        u_of_edge: Node, v_of_edge: Node, edge_type: Any
    ) -> tuple[str, str, str]:
        """Returns the edge type as a tuple of strings.

        Args:
            u_of_edge:
                The source node of the edge.
            v_of_edge:
                The destination node of the edge.
            edge_type:
                The value of the ``type`` argument received by
                :meth:`add_edge`, :meth:`remove_edge`, or :meth:`has_edge`.

        Raises:
            ValidationError: If ``edge_type`` is not valid.
        """
        source = u_of_edge.node_type.name.lower()
        destination = v_of_edge.node_type.name.lower()
        if edge_type is None:
            return (source, DEFAULT_RELATION, destination)
        if isinstance(edge_type, enum.Enum):
            return (source, edge_type.name, destination)
        if isinstance(edge_type, str):
            return (source, edge_type, destination)
        if (
            isinstance(edge_type, tuple)
            and len(edge_type) == 3
            and isinstance(edge_type[1], str)
            and (edge_type[0], edge_type[2]) == (source, destination)
        ):
            return edge_type
        raise ValidationError(
            "The edge type must be an `EdgeType`, the name of the relation, "
            f"or a tuple with the form ('{source}', relation, "
            f"'{destination}'). Got: {edge_type!r}."
        )

    def add_edge(
        self,
        u_of_edge: Node,
        v_of_edge: Node,
        **attr,
    ) -> None:
        r"""Adds an edge to the graph.

        The edge type is stored as a tuple of strings:
        ``(source_node_type, relation, destination_node_type)``. The relation
        is ``"to"`` unless a different one is provided via the ``type`` key.

        Two nodes can be connected by several edges, as long as each edge has a
        different type. Adding an edge that already exists only updates its
        attributes.

        Args:
            u_of_edge:
                The source node of the edge.
            v_of_edge:
                The destination node of the edge.
            \**attr:
                Additional attributes to be added to the edge. The ``type`` key
                is used to set the type of the edge. It can be an
                :class:`EdgeType`, the name of the relation, or the whole
                tuple.

        Raises:
            ValidationError:
                If ``u_of_edge`` or ``v_of_edge`` are not in the graph, or if
                the edge type is not valid.
        """
        if not (self._is_in_graph(u_of_edge) and self._is_in_graph(v_of_edge)):
            raise ValidationError(
                "`u_of_edge` and `v_of_edge` must be in the graph."
            )
        edge_type = self._get_edge_type(
            u_of_edge, v_of_edge, attr.pop("type", None)
        )
        edge = (edge_type, u_of_edge.instance_id, v_of_edge.instance_id)
        if edge in self._edge_attributes:
            self._edge_attributes[edge].update(attr)
            return

        self._edge_attributes[edge] = attr
        self.edge_types.add(edge_type)
        self.adjacency_in[v_of_edge].setdefault(edge_type, []).append(
            u_of_edge
        )
        self.adjacency_out[u_of_edge].setdefault(edge_type, []).append(
            v_of_edge
        )

    def has_edge(self, u_of_edge: Node, v_of_edge: Node, **attr) -> bool:
        r"""Returns whether there is an edge between the given nodes.

        Args:
            u_of_edge:
                The source node of the edge.
            v_of_edge:
                The destination node of the edge.
            \**attr:
                Use the ``type`` key to set the type of the edge, as in
                :meth:`add_edge`.
        """
        edge_type = self._get_edge_type(u_of_edge, v_of_edge, attr.get("type"))
        edge = (edge_type, u_of_edge.instance_id, v_of_edge.instance_id)
        return edge in self._edge_attributes

    def remove_node(self, node_id: tuple[str, int]) -> None:
        """Removes a node and its edges from the graph.

        The local ids of the subsequent nodes of the same type are decreased by
        one to keep them contiguous. The removed node loses its ``node_id``,
        because it may now belong to a different node.

        Args:
            node_id:
                The id of the node to remove.

        Raises:
            ValidationError: If there is no node with this id in the graph.
        """
        if node_id not in self._nodes_map:
            raise ValidationError(
                f"There is no node with id {node_id!r} in the graph. Node ids "
                "are tuples with the form (node_type_name, local_id), such as "
                "('operation', 3)."
            )
        node = self._nodes_map[node_id]
        node_type_name, local_id = node.node_id

        # Remove the edges
        for edge_type, neighbors in self.adjacency_out[node].items():
            for neighbor in neighbors:
                self.adjacency_in[neighbor][edge_type].remove(node)
                del self._edge_attributes[
                    (edge_type, node.instance_id, neighbor.instance_id)
                ]
        del self.adjacency_out[node]
        for edge_type, neighbors in self.adjacency_in[node].items():
            for neighbor in neighbors:
                self.adjacency_out[neighbor][edge_type].remove(node)
                del self._edge_attributes[
                    (edge_type, neighbor.instance_id, node.instance_id)
                ]
        del self.adjacency_in[node]

        # Remove the node
        self.removed_nodes[node_type_name][node.instance_id] = True
        self._nodes.remove(node)
        self._nodes_by_type[node.node_type].remove(node)
        if node.node_type == NodeType.OPERATION:
            self._nodes_by_job[node.operation.job_id].remove(node)
            for machine_id in node.operation.machines:
                self._nodes_by_machine[machine_id].remove(node)
        del self._nodes_map[node_id]
        node.node_id = None

        # Renumber the subsequent nodes. They are sorted by their local id.
        # Nodes are hashed by their id, so they must be taken out of the
        # adjacency dictionaries before changing it.
        for node_to_update in self._nodes_by_type[node.node_type][local_id:]:
            old_node_id = node_to_update.node_id
            in_edges = self.adjacency_in.pop(node_to_update)
            out_edges = self.adjacency_out.pop(node_to_update)
            del self._nodes_map[old_node_id]

            node_to_update.node_id = (node_type_name, old_node_id[1] - 1)

            self.adjacency_in[node_to_update] = in_edges
            self.adjacency_out[node_to_update] = out_edges
            self._nodes_map[node_to_update.node_id] = node_to_update

    def remove_edge(
        self,
        u_of_edge: Node,
        v_of_edge: Node,
        **attr,
    ) -> None:
        r"""Removes an edge from the graph.

        If any of the nodes has been removed, nothing is done because their
        edges were removed too.

        Args:
            u_of_edge:
                The source node of the edge.
            v_of_edge:
                The destination node of the edge.
            \**attr:
                Use the ``type`` key to set the type of the edge, as in
                :meth:`add_edge`.

        Raises:
            ValidationError:
                If the edge or any of its nodes are not in the graph. Nodes
                from a copy of the graph are not in this graph.
        """
        if self.is_removed(u_of_edge) or self.is_removed(v_of_edge):
            return
        if not (self._is_in_graph(u_of_edge) and self._is_in_graph(v_of_edge)):
            raise ValidationError(
                "`u_of_edge` and `v_of_edge` must be in the graph."
            )

        edge_type = self._get_edge_type(u_of_edge, v_of_edge, attr.get("type"))
        edge = (edge_type, u_of_edge.instance_id, v_of_edge.instance_id)
        if edge not in self._edge_attributes:
            raise ValidationError(
                f"There is no edge of type {edge_type} from {u_of_edge} to "
                f"{v_of_edge}."
            )
        del self._edge_attributes[edge]
        self.adjacency_out[u_of_edge][edge_type].remove(v_of_edge)
        self.adjacency_in[v_of_edge][edge_type].remove(u_of_edge)

    def remove_isolated_nodes(self) -> None:
        """Removes the nodes without incoming or outgoing edges."""
        isolated_nodes = [
            node
            for node in self._nodes
            if not any(self.adjacency_in[node].values())
            and not any(self.adjacency_out[node].values())
        ]
        for node in isolated_nodes:
            self.remove_node(node.node_id)

    def is_removed(self, node: Node) -> bool:
        """Returns whether the node is removed from the graph.

        Args:
            node:
                The node to check.
        """
        removed = self.removed_nodes.get(node.node_type.name.lower())
        if removed is None:
            return False  # No nodes of this type have been added
        return removed[node.instance_id]

    def non_removed_nodes(self) -> list[Node]:
        """Returns the nodes that are not removed from the graph."""
        return [node for node in self._nodes if not self.is_removed(node)]

    def get_machine_node(self, machine_id: int) -> Node:
        """Returns the node representing the machine with the given id.

        Args:
            machine_id: The id of the machine.

        Returns:
            The node representing the machine with the given id.
        """
        return self.get_node_by_type_and_id(
            NodeType.MACHINE, machine_id, "machine_id"
        )

    def get_job_node(self, job_id: int) -> Node:
        """Returns the node representing the job with the given id.

        Args:
            job_id: The id of the job.

        Returns:
            The node representing the job with the given id.
        """
        return self.get_node_by_type_and_id(NodeType.JOB, job_id, "job_id")

    def get_operation_node(self, operation_id: int) -> Node:
        """Returns the node representing the operation with the given id.

        Args:
            operation_id: The id of the operation.

        Returns:
            The node representing the operation with the given id.
        """
        return self.get_node_by_type_and_id(
            NodeType.OPERATION, operation_id, "operation.operation_id"
        )

    def get_node_by_type_and_id(
        self, node_type: NodeType, node_id: int, id_attr: str
    ) -> Node:
        """Generic method to get a node by type and id.

        Args:
            node_type:
                The type of the node.
            node_id:
                The id of the node.
            id_attr:
                The attribute name to compare the id. Can be nested like
                'operation.operation_id'.

        Returns:
            The node with the given id.
        """

        nodes = self.instance_id_map.get(node_type.name.lower(), {})
        if node_id in nodes:
            return nodes[node_id]

        raise ValidationError(f"No node found with node.{id_attr}={node_id}")

    @property
    def edge_index_dict(self) -> dict[tuple[str, str, str], np.ndarray]:
        """Returns the edge index as a dictionary of numpy arrays.

        The keys are the elements of :attr:`edge_types`, and the values are
        numpy arrays of shape ``(2, num_edges)`` with the local ids of the
        nodes connected by the edges of that type. If all the edges of a type
        have been removed, its array has shape ``(2, 0)``.
        """
        sources: dict[tuple[str, str, str], list[int]] = {
            edge_type: [] for edge_type in sorted(self.edge_types)
        }
        destinations: dict[tuple[str, str, str], list[int]] = {
            edge_type: [] for edge_type in sources
        }
        for node, edges in self.adjacency_out.items():
            local_id = node.node_id[1]
            for edge_type, neighbors in edges.items():
                sources[edge_type].extend([local_id] * len(neighbors))
                destinations[edge_type].extend(
                    neighbor.node_id[1] for neighbor in neighbors
                )
        return {
            edge_type: np.array(
                [sources[edge_type], destinations[edge_type]], dtype=np.int32
            )
            for edge_type in sources
        }
