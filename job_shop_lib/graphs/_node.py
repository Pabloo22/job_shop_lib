"""Home of the `Node` class."""

from job_shop_lib import Operation
from job_shop_lib.exceptions import (
    UninitializedAttributeError,
    ValidationError,
)
from job_shop_lib.graphs._constants import NodeType


class Node:
    """Represents a node in the :class:`JobShopGraph`.

    A node is hashable by its id. The id is assigned when the node is added to
    the graph. The id must be unique for each node in the graph, and should be
    used to identify the node in the networkx graph. The id is a tuple
    containing the node type's name as a string and a local integer id,
    e.g., ``("machine", 42)``.

    The local id changes when nodes of the same type are removed from the
    graph, so that ids are always contiguous. Use :attr:`instance_id` to
    identify the operation, machine, or job represented by the node throughout
    the whole life of the graph. A node loses its ``node_id`` when it is
    removed from the graph.

    Depending on the type of the node, it can have different attributes. The
    following table shows the attributes of each type of node:

    +----------------+---------------------+
    | Node Type      | Required Attribute  |
    +================+=====================+
    | OPERATION      | ``operation``       |
    +----------------+---------------------+
    | MACHINE        | ``machine_id``      |
    +----------------+---------------------+
    | JOB            | ``job_id``          |
    +----------------+---------------------+

    In terms of equality, two nodes are equal if they have the same id.
    Additionally, a node is equal to a tuple if the tuple is equal to
    its id. It is also hashable by its id. A node without an id is only equal
    to itself.

    This allows for using the node as a key in a dictionary, at the same time
    we can use its id to index that dictionary. Example:

    .. code-block:: python

        node = Node(NodeType.SOURCE)
        node.node_id = ("source", 0)
        graph = {node: "some value"}
        print(graph[node])  # "some value"
        print(graph[("source", 0)])  # "some value"

    .. warning::

        Do not keep dictionaries or sets of nodes after removing a node from
        the graph. The ids of other nodes of the same type may change, and
        Python cannot find a key if its hash has changed. Looking up a node
        from a copy of the graph could even return the value of a different
        node. Create the dictionary again, or use a key that never changes,
        such as ``(node.node_type, node.instance_id)``.

    Args:
        node_type:
            The type of the node. See :class:`NodeType` for the available
            types.
        operation:
            The operation of the node. Required if ``node_type`` is
            :attr:`NodeType.OPERATION`.
        machine_id:
            The id of the machine. Required if ``node_type`` is
            :attr:`NodeType.MACHINE`.
        job_id:
            The id of the job. Required if ``node_type`` is
            :attr:`NodeType.JOB`.

    Raises:
        ValidationError:
            If the ``node_type`` is :attr:`NodeType.OPERATION`,
            :attr:`NodeType.MACHINE`, or :attr:`NodeType.JOB` and the
            corresponding ``operation``, ``machine_id``, or ``job_id`` is
            ``None``, respectively.

    """

    __slots__ = {
        "node_type": "The type of the node.",
        "_node_id": "Unique identifier for the node (tuple[str, int]).",
        "_operation": ("The operation associated with the node."),
        "_machine_id": ("The machine ID associated with the node."),
        "_job_id": "The job ID associated with the node.",
        "_instance_id": (
            "Permanent identifier for nodes that do not represent an "
            "operation, machine, or job."
        ),
    }

    def __init__(
        self,
        node_type: NodeType,
        operation: Operation | None = None,
        machine_id: int | None = None,
        job_id: int | None = None,
    ):
        if node_type == NodeType.OPERATION and operation is None:
            raise ValidationError("Operation node must have an operation.")

        if node_type == NodeType.MACHINE and machine_id is None:
            raise ValidationError("Machine node must have a machine_id.")

        if node_type == NodeType.JOB and job_id is None:
            raise ValidationError("Job node must have a job_id.")

        self.node_type: NodeType = node_type
        self._node_id: tuple[str, int] | None = None

        self._operation = operation
        self._machine_id = machine_id
        self._job_id = job_id
        self._instance_id: int | None = None

    @property
    def node_id(self) -> tuple[str, int]:
        """Returns a unique identifier for the node.

        Raises:
            UninitializedAttributeError:
                If the node has not been added to a graph, or if it has been
                removed from it.
        """
        if self._node_id is None:
            raise UninitializedAttributeError(
                "Node has no id. It has not been added to a graph yet, or it "
                "has been removed from it."
            )
        return self._node_id

    @node_id.setter
    def node_id(self, value: tuple[str, int] | None) -> None:
        self._node_id = value

    @property
    def instance_id(self) -> int:
        """Returns an identifier that does not change when nodes are removed.

        It is the ``operation_id``, ``machine_id``, or ``job_id`` for nodes of
        these types. For the rest of the nodes, it is the number of nodes of
        the same type that had been added to the graph before this one.

        Raises:
            UninitializedAttributeError:
                If the node does not represent an operation, machine, or job,
                and it has never been added to a graph.
        """
        if self.node_type == NodeType.OPERATION:
            return self.operation.operation_id
        if self.node_type == NodeType.MACHINE:
            return self.machine_id
        if self.node_type == NodeType.JOB:
            return self.job_id
        if self._instance_id is None:
            raise UninitializedAttributeError(
                "Node has not been added to a graph yet."
            )
        return self._instance_id

    @instance_id.setter
    def instance_id(self, value: int) -> None:
        self._instance_id = value

    @property
    def operation(self) -> Operation:
        """Returns the operation of the node.

        This property is mandatory for nodes of type
        :class:`NodeType.OPERATION`.

        Raises:
            UninitializedAttributeError: If the node has no operation.
        """
        if self._operation is None:
            raise UninitializedAttributeError("Node has no operation.")
        return self._operation

    @property
    def machine_id(self) -> int:
        """Returns the `machine_id` of the node.

        This property is mandatory for nodes of type `MACHINE`.

        Raises:
            UninitializedAttributeError: If the node has no ``machine_id``.
        """
        if self._machine_id is None:
            raise UninitializedAttributeError("Node has no ``machine_id``.")
        return self._machine_id

    @property
    def job_id(self) -> int:
        """Returns the `job_id` of the node.

        This property is mandatory for nodes of type `JOB`.

        Raises:
            UninitializedAttributeError: If the node has no `job_id`.
        """
        if self._job_id is None:
            raise UninitializedAttributeError("Node has no `job_id`.")
        return self._job_id

    def __hash__(self) -> int:
        return hash(self.node_id)

    def __eq__(self, __value: object) -> bool:
        if self is __value:
            return True
        if self._node_id is None:
            return False
        if isinstance(__value, Node):
            return self._node_id == __value._node_id
        return self._node_id == __value

    def __repr__(self) -> str:
        # Use self.node_id to trigger UninitializedAttributeError if not set
        try:
            node_id_repr = f"id={self.node_id}"
        except UninitializedAttributeError:
            node_id_repr = "id=None"

        if self.node_type == NodeType.OPERATION:
            return (
                f"Node(node_type={self.node_type.name}, {node_id_repr}, "
                f"operation={self.operation})"
            )
        if self.node_type == NodeType.MACHINE:
            return (
                f"Node(node_type={self.node_type.name}, {node_id_repr}, "
                f"machine_id={self._machine_id})"
            )
        if self.node_type == NodeType.JOB:
            return (
                f"Node(node_type={self.node_type.name}, {node_id_repr}, "
                f"job_id={self._job_id})"
            )
        return f"Node(node_type={self.node_type.name}, {node_id_repr})"
