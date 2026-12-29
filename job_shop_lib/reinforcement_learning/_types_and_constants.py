"""Contains types and enumerations used in the reinforcement learning
module."""

from enum import Enum
from typing import TypedDict

import numpy as np
from numpy.typing import NDArray

from job_shop_lib.visualization.gantt import (
    PartialGanttChartPlotterConfig,
    GifConfig,
    VideoConfig,
)


class RenderConfig(TypedDict, total=False):
    """Configuration needed to initialize the `GanttChartCreator` class."""

    partial_gantt_chart_plotter_config: PartialGanttChartPlotterConfig
    video_config: VideoConfig
    gif_config: GifConfig


class ObservationSpaceKey(str, Enum):
    """Enumeration of the keys for the observation space dictionary."""

    EDGE_INDEX = "edge_index_dict"
    NODE_FEATURES = "node_features_dict"
    NODE_MASK = "node_mask_dict"
    ACTION_MASK = "available_operations_with_ids"


class NodeFeaturesDict(TypedDict, total=False):
    """A dictionary containing feature matrices for different node types.

    Keys are the names of the node types used in the edge types (e.g.,
    'operation', 'job'). Values are the corresponding feature matrices
    (num_nodes, num_features).
    """

    operation: NDArray[np.float32]
    job: NDArray[np.float32]
    machine: NDArray[np.float32]


class NodeMaskDict(TypedDict, total=False):
    """A dictionary containing the mask of each matrix in
    :class:`NodeFeaturesDict`.

    Values are boolean arrays of shape (num_rows,). They are ``True`` for the
    rows that represent a node, and ``False`` for the ones added as padding.
    """

    operation: NDArray[np.bool_]
    job: NDArray[np.bool_]
    machine: NDArray[np.bool_]


class _ObservationDictRequired(TypedDict):
    """Required fields for the observation dictionary."""

    edge_index_dict: dict[tuple[str, str, str], NDArray[np.int32]]
    available_operations_with_ids: NDArray[np.int32]


class _ObservationDictOptional(TypedDict, total=False):
    """Optional fields for the observation dictionary."""

    node_features_dict: NodeFeaturesDict
    node_mask_dict: NodeMaskDict


class ObservationDict(_ObservationDictRequired, _ObservationDictOptional):
    """A dictionary containing the observation of the environment.

    This dictionary represents a heterogenous graph structure. If the
    environment uses padding, arrays are filled with -1 up to the shape defined
    in the observation space. The padding is always at the end. In the arrays
    with ids, a row or column is padding if its first element is -1. Features
    can be -1 too, so use ``node_mask_dict`` to know which rows are padding.

    Required fields:
        edge_index_dict: A dictionary mapping edge types
            (source_type, relation, destination_type) to their respective
            edge index tensors in COO format.
        available_operations_with_ids: An array of shape (num_actions, 3).
            Each row represents an available action with the form
            (local_operation_node_id,
            local_machine_node_id,
            local_job_node_id).
            If the graph does not have machine nodes, the second element is the
            id of the machine in the instance. If it does not have job nodes,
            the third one is the id of the job in the instance.
    Optional fields:
        node_features_dict: A dictionary mapping node type names to their
            corresponding feature matrices. The i-th row contains the features
            of the node with local id i. It is only present if there are
            feature observers.
        node_mask_dict: A dictionary mapping node type names to boolean arrays
            that are ``True`` for the rows of the feature matrix that are not
            padding. For example, ``features[mask]`` returns the features
            without padding. It is only present if the environment uses padding
            and there are feature observers.
    """
