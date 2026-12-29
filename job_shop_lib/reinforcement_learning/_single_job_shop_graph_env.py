"""Home of the `SingleJobShopGraphEnv` class."""

from copy import deepcopy
from collections.abc import Callable, Sequence
from typing import Any

import matplotlib.pyplot as plt
import gymnasium as gym
import numpy as np

from numpy.typing import NDArray

from job_shop_lib import JobShopInstance, Operation
from job_shop_lib.graphs import JobShopGraph, NodeType
from job_shop_lib.graphs.graph_updaters import (
    GraphUpdater,
    ResidualGraphUpdater,
)
from job_shop_lib.dispatching import (
    Dispatcher,
    filter_dominated_operations,
    DispatcherObserverConfig,
)
from job_shop_lib.dispatching.feature_observers import (
    FeatureObserverConfig,
    CompositeFeatureObserver,
    FeatureObserver,
    FeatureObserverType,
    FeatureType,
)
from job_shop_lib.visualization.gantt import GanttChartCreator
from job_shop_lib.reinforcement_learning import (
    RewardObserver,
    MakespanReward,
    RenderConfig,
    ObservationSpaceKey,
    ObservationDict,
    add_padding,
)
from job_shop_lib.reinforcement_learning._utils import (
    get_operation_and_machine_id,
    has_node_type,
)
from job_shop_lib.exceptions import ValidationError


_FEATURE_TYPE_TO_NODE_TYPE = {
    FeatureType.OPERATIONS: NodeType.OPERATION,
    FeatureType.MACHINES: NodeType.MACHINE,
    FeatureType.JOBS: NodeType.JOB,
}


class SingleJobShopGraphEnv(gym.Env):
    """A Gymnasium environment for solving a specific instance of the Job Shop
    Scheduling Problem represented as a graph.

    This environment manages the scheduling process for a single Job Shop
    instance, using a graph representation and various observers to track the
    state and compute rewards.

    Observation Space:
        A dictionary with the following keys:

        - "edge_index_dict": Dictionary mapping edge types to
          their COO format indices.
        - "available_operations_with_ids": Array with the available actions.
          Each row has the form (operation_id, machine_id, job_id).
        - "node_features_dict": (optional) Dictionary mapping node types to
          their feature matrices.
        - "node_mask_dict": (only with padding) Dictionary mapping node types
          to boolean arrays that indicate which rows of their feature matrices
          are not padding.

        See :class:`~job_shop_lib.reinforcement_learning.ObservationDict`.

    Action Space:
        MultiDiscrete space representing (operation_id, machine_id) pairs. Not
        all the actions in this space are valid. The valid ones are listed in
        the "available_operations_with_ids" key of the observation.

    All these ids are the local ids of the nodes in the current graph. They
    change when nodes are removed from it, so they must be read again from each
    new observation. If the graph does not have machine nodes (e.g., the
    disjunctive graph), the ids of the machines in the instance are used.

    Render Modes:

    - "human": Displays the current Gantt chart.
    - "save_video": Saves a video of the complete Gantt chart.
    - "save_gif": Saves a GIF of the complete Gantt chart.

    Attributes:
        dispatcher:
            Manages the scheduling process. See
            :class:`~job_shop_lib.dispatching.Dispatcher`.

        composite_observer:
            A :class:`~job_shop_lib.dispatching.feature_observers.
            CompositeFeatureObserver` which aggregates features from multiple
            observers.

        graph_updater:
            Updates the graph representation after each action. See
            :class:`~job_shop_lib.graphs.GraphUpdater`.

        reward_function:
            Computes rewards for actions taken. See
            :class:`~job_shop_lib.reinforcement_learning.RewardObserver`.

        action_space:
            Defines the action space. The action is a tuple of two integers
            (operation_id, machine_id). The machine_id can be -1 if the
            selected operation can only be scheduled in one machine.

        observation_space:
            Defines the observation space. The observation is a dictionary
            with the following keys:

            - "edge_index_dict": Dictionary mapping edge types to
              their COO format indices.
            - "available_operations_with_ids": Array with the available
              actions. Each row has the form
              (operation_id, machine_id, job_id).
            - "node_features_dict": (optional) Dictionary mapping
              node types to their feature matrices.
            - "node_mask_dict": (only with padding) Dictionary mapping
              node types to boolean arrays that indicate which rows of
              their feature matrices are not padding.

        render_mode:
            The mode for rendering the environment ("human", "save_video",
            "save_gif").

        gantt_chart_creator:
            Creates Gantt chart visualizations. See
            :class:`~job_shop_lib.visualization.GanttChartCreator`.

        use_padding:
            Whether the observations are padded to the shapes defined in the
            observation space. It cannot be changed after creating the
            environment.

    Args:
        job_shop_graph:
            The JobShopGraph instance representing the job shop problem.
        feature_observer_configs:
            A list of FeatureObserverConfig instances for the feature
            observers.
        reward_function_config:
            The configuration for the reward function.
        graph_updater_config:
            The configuration for the graph updater.
        ready_operations_filter:
            The function to use for pruning dominated operations.
        render_mode:
            The mode for rendering the environment ("human", "save_video",
            "save_gif").
        render_config:
            Configuration for rendering (e.g., paths for saving videos
            or GIFs). See :class:`~job_shop_lib.visualization.RenderConfig`.
        use_padding:
            Whether to fill the arrays of the observation with -1 to keep their
            shapes constant. Defaults to ``False``, because libraries for graph
            neural networks, such as PyTorch Geometric, support graphs of
            different sizes and would treat the padding as real nodes and
            edges.

            Set it to ``True`` for tools that require arrays with a fixed
            shape, such as Gymnasium's vectorized environments. Nodes are
            removed from the graph during the episode, so the arrays become
            smaller otherwise. Without padding, the observation space only
            describes the initial observation, and the following ones may not
            be contained in it.
    """

    metadata = {"render_modes": ["human", "save_video", "save_gif"]}

    # I think the class is easier to use this way. We could initiliaze the
    # class from Dispatcher or an already initialized RewardFunction. However,
    # it would be impossible to add good default values.
    # pylint: disable=too-many-arguments
    def __init__(
        self,
        job_shop_graph: JobShopGraph,
        feature_observer_configs: Sequence[
            str
            | FeatureObserverType
            | type[FeatureObserver]
            | FeatureObserverConfig
        ],
        reward_function_config: DispatcherObserverConfig[
            type[RewardObserver]
        ] = DispatcherObserverConfig(class_type=MakespanReward),
        graph_updater_config: DispatcherObserverConfig[
            type[GraphUpdater]
        ] = DispatcherObserverConfig(class_type=ResidualGraphUpdater),
        ready_operations_filter: (
            Callable[[Dispatcher, list[Operation]], list[Operation]] | None
        ) = filter_dominated_operations,
        render_mode: str | None = None,
        render_config: RenderConfig | None = None,
        use_padding: bool = False,
    ) -> None:
        super().__init__()
        # Used for resetting the environment
        self.initial_job_shop_graph = deepcopy(job_shop_graph)

        self.dispatcher = Dispatcher(
            job_shop_graph.instance,
            ready_operations_filter=ready_operations_filter,
        )

        # Observers added to track the environment state
        self.composite_observer = (
            CompositeFeatureObserver.from_feature_observer_configs(
                self.dispatcher, feature_observer_configs
            )
        )
        self.graph_updater = graph_updater_config.class_type(
            dispatcher=self.dispatcher,
            job_shop_graph=job_shop_graph,
            **graph_updater_config.kwargs,
        )
        self.reward_function = reward_function_config.class_type(
            dispatcher=self.dispatcher, **reward_function_config.kwargs
        )
        # The machine id can be -1, so there is one more value than machines
        self.action_space = gym.spaces.MultiDiscrete(
            [self.instance.num_operations, self.instance.num_machines + 1],
            start=[0, -1],
        )
        self._use_padding = use_padding
        self.observation_space: gym.spaces.Dict = self._get_observation_space()
        self.render_mode = render_mode
        if render_config is None:
            render_config = {}
        self.gantt_chart_creator = GanttChartCreator(
            dispatcher=self.dispatcher, **render_config
        )

    @property
    def instance(self) -> JobShopInstance:
        """Returns the instance the environment is working on."""
        return self.job_shop_graph.instance

    @property
    def job_shop_graph(self) -> JobShopGraph:
        """Returns the job shop graph."""
        return self.graph_updater.job_shop_graph

    @property
    def use_padding(self) -> bool:
        """Returns whether the observations are padded.

        It is read-only because the observation space depends on it.
        """
        return self._use_padding

    def current_makespan(self) -> int:
        """Returns current makespan of partial schedule."""
        return self.dispatcher.schedule.makespan()

    def _get_observation_space(self) -> gym.spaces.Dict:
        """Returns the observation space dictionary.

        The size of the graph can only decrease, so the shapes of the initial
        observation are used. The exception is the number of available actions.
        """
        initial_observation = self._get_observation_without_padding()
        available_actions = initial_observation[
            "available_operations_with_ids"
        ]
        num_available_actions = len(available_actions)
        if self.use_padding:
            # There is at most one available operation per job
            num_available_actions = sum(
                max((len(operation.machines) for operation in job), default=0)
                for job in self.instance.jobs
            )
        max_ids = np.array(
            [
                self.instance.num_operations - 1,
                self.instance.num_machines - 1,
                self.instance.num_jobs - 1,
            ],
            dtype=np.int32,
        )
        spaces: dict[str, gym.Space] = {
            ObservationSpaceKey.EDGE_INDEX.value: gym.spaces.Dict(
                {
                    edge_type: gym.spaces.Box(  # type: ignore[misc]
                        low=-1,
                        high=np.iinfo(np.int32).max,
                        shape=edge_index.shape,
                        dtype=np.int32,
                    )
                    for edge_type, edge_index in initial_observation[
                        "edge_index_dict"
                    ].items()
                }
            ),
            ObservationSpaceKey.ACTION_MASK.value: gym.spaces.Box(
                low=-1,
                high=np.tile(max_ids, (num_available_actions, 1)),
                shape=(num_available_actions, 3),
                dtype=np.int32,
            ),
        }
        if "node_features_dict" in initial_observation:
            spaces[ObservationSpaceKey.NODE_FEATURES.value] = gym.spaces.Dict(
                {
                    node_type: gym.spaces.Box(
                        low=-np.inf,
                        high=np.inf,
                        shape=matrix.shape,  # type: ignore[attr-defined]
                        dtype=np.float32,
                    )
                    for node_type, matrix in initial_observation[
                        "node_features_dict"
                    ].items()
                }
            )
            if self.use_padding:
                # `MultiBinary` is not used because its dtype is an integer.
                # Vectorized environments would convert the mask to integers,
                # and `features[mask]` would return the wrong rows.
                spaces[ObservationSpaceKey.NODE_MASK.value] = gym.spaces.Dict(
                    {
                        node_type: gym.spaces.Box(
                            low=0,
                            high=1,
                            shape=(len(matrix),),  # type: ignore[arg-type]
                            dtype=np.bool_,  # type: ignore[arg-type]
                        )
                        for node_type, matrix in initial_observation[
                            "node_features_dict"
                        ].items()
                    }
                )
        return gym.spaces.Dict(spaces)

    def reset(
        self,
        *,
        seed: int | None = None,
        options: dict[str, Any] | None = None,
    ) -> tuple[ObservationDict, dict[str, Any]]:
        """Resets the environment.

        Args:
            seed:
                Added to match the signature of the parent class. It is not
                used in this method.
            options:
                Additional options to pass to the environment. Not used in
                this method.

        Returns:
            A tuple containing the following elements:

            - The observation of the environment.
            - A dictionary with additional information. It contains the key
              "feature_names", which maps each node type in
              ``node_features_dict`` to the names of its features.
        """
        super().reset(seed=seed, options=options)
        self.dispatcher.reset()
        obs = self.get_observation()
        return obs, {"feature_names": self._get_feature_names()}

    def step(
        self, action: tuple[int, int]
    ) -> tuple[ObservationDict, float, bool, bool, dict[str, Any]]:
        """Takes a step in the environment.

        Args:
            action:
                The action to take. The action is a tuple of two integers
                (operation_id, machine_id):
                the operation ID and the machine ID in which to schedule the
                operation. The machine ID can be -1 if the operation can only
                be processed by one machine.

        Raises:
            ValidationError: If the action is invalid.

        Returns:
            A tuple containing the following elements:

            - The observation of the environment.
            - The reward obtained.
            - Whether the environment is done.
            - Whether the episode was truncated (always False).
            - A dictionary with additional information. The dictionary
              contains the key "feature_names", which maps each node type in
              ``node_features_dict`` to the names of its features.
        """
        operation, machine_id = get_operation_and_machine_id(
            self.job_shop_graph, *action
        )
        self.dispatcher.dispatch(operation, machine_id)

        obs = self.get_observation()
        reward = self.reward_function.last_reward
        done = self.dispatcher.schedule.is_complete()
        truncated = False
        info: dict[str, Any] = {"feature_names": self._get_feature_names()}
        return obs, reward, done, truncated, info

    def _get_feature_names(self) -> dict[str, list[str]]:
        """Returns the names of the features of each node type.

        It has the same keys as the ``node_features_dict`` of the observation.
        """
        column_names = self.composite_observer.column_names
        return {
            _FEATURE_TYPE_TO_NODE_TYPE[feature_type].name.lower(): list(
                column_names[feature_type]
            )
            for feature_type in self.composite_observer.features
        }

    def get_observation(self) -> ObservationDict:
        """Returns the current observation of the environment."""
        observation = self._get_observation_without_padding()
        if self.use_padding:
            self._add_padding(observation)
        return observation

    def _get_observation_without_padding(self) -> ObservationDict:
        """Returns the observation with only the nodes that are still in the
        graph."""
        observation: ObservationDict = {
            "edge_index_dict": self.job_shop_graph.edge_index_dict,
            "available_operations_with_ids": (
                self.get_available_actions_with_ids()
            ),
        }
        node_features: dict[str, NDArray[np.float32]] = {}
        for feature_type, features in self.composite_observer.features.items():
            matrix: NDArray[np.float32] = features.copy()
            node_type = _FEATURE_TYPE_TO_NODE_TYPE[feature_type]
            if has_node_type(self.job_shop_graph, node_type):
                # Rows are sorted by instance id. Select the ones of the nodes
                # that remain in the graph, sorted by their local id.
                instance_ids = [
                    node.instance_id
                    for node in self.job_shop_graph.nodes_by_type[node_type]
                ]
                matrix = matrix[np.array(instance_ids, dtype=np.int64)]
            node_features[node_type.name.lower()] = matrix
        if node_features:
            observation["node_features_dict"] = (
                node_features  # type: ignore[typeddict-item]
            )
        return observation

    def _add_padding(self, observation: ObservationDict) -> None:
        """Pads the arrays to the shapes defined in the observation space.

        It also adds the masks that indicate which rows of the node features
        are not padding.

        Raises:
            ValidationError:
                If an array does not fit in the observation space.
        """
        if "node_features_dict" in observation:
            observation["node_mask_dict"] = {  # type: ignore[typeddict-item]
                node_type: np.ones(
                    len(matrix),  # type: ignore[arg-type]
                    dtype=np.bool_,
                )
                for node_type, matrix in observation[
                    "node_features_dict"
                ].items()
            }
        for key, space in self.observation_space.spaces.items():
            value = observation[key]  # type: ignore[literal-required]
            if not isinstance(space, gym.spaces.Dict):
                padded_value: Any = self._pad_array(value, space)
            else:
                unknown_keys = set(value) - set(space.spaces)
                if unknown_keys:
                    raise ValidationError(
                        f"{unknown_keys} are not in the observation space of "
                        f"'{key}'. It is defined from the initial graph. "
                        "Padding cannot be used if new types are added later."
                    )
                # The biggest instance of `MultiJobShopGraphEnv` may have edge
                # types that are not present in the current one.
                padded_value = {
                    subkey: self._pad_array(
                        value.get(subkey, np.empty((2, 0))), subspace
                    )
                    for subkey, subspace in space.spaces.items()
                }
            observation[key] = padded_value  # type: ignore[literal-required]

    @staticmethod
    def _pad_array(array: NDArray[Any], space: gym.Space) -> NDArray[Any]:
        assert space.shape is not None  # For the type checker
        assert space.dtype is not None
        is_mask = space.dtype == np.bool_
        return add_padding(
            array,
            space.shape,
            padding_value=False if is_mask else -1,
            dtype=space.dtype.type,
        )

    def render(self):
        """Renders the environment.

        The rendering mode is set by the `render_mode` attribute:

        - human: Renders the current Gannt chart.
        - save_video: Saves a video of the Gantt chart. Used only if the
            schedule is completed.
        - save_gif: Saves a GIF of the Gantt chart. Used only if the schedule
            is completed.
        """
        if self.render_mode == "human":
            self.gantt_chart_creator.plot_gantt_chart()
            plt.show(block=False)
        elif self.render_mode == "save_video":
            self.gantt_chart_creator.create_video()
        elif self.render_mode == "save_gif":
            self.gantt_chart_creator.create_gif()

    def get_available_actions_with_ids(self) -> NDArray[np.int32]:
        """Returns an array of shape (num_actions, 3) with the available
        actions.

        Each row has the form (operation_id, machine_id, job_id). These are the
        local ids of the nodes in the current graph. If the graph does not have
        machine nodes, the id of the machine in the instance is used. If it
        does not have job nodes, the job id is -1. The array is never padded.
        """
        graph = self.job_shop_graph
        has_machine_nodes = has_node_type(graph, NodeType.MACHINE)
        has_job_nodes = has_node_type(graph, NodeType.JOB)
        actions: list[tuple[int, int, int]] = []
        for operation in self.dispatcher.available_operations():
            operation_node = graph.get_operation_node(operation.operation_id)
            job_id = -1
            if has_job_nodes:
                job_id = graph.get_job_node(operation.job_id).node_id[1]
            for machine_id in operation.machines:
                if has_machine_nodes:
                    machine_id = graph.get_machine_node(machine_id).node_id[1]
                actions.append((operation_node.node_id[1], machine_id, job_id))
        return np.array(actions, dtype=np.int32).reshape(-1, 3)

    def validate_action(self, action: tuple[int, int]) -> None:
        """Validates that the action is legal in the current state.

        Args:
            action:
                The action to validate. The action is a tuple of two integers
                (operation_id, machine_id), as in :meth:`step`.

        Raises:
            ValidationError: If the action is invalid.
        """
        operation, _ = get_operation_and_machine_id(
            self.job_shop_graph, *action
        )
        if not self.dispatcher.is_operation_ready(operation):
            raise ValidationError(
                f"Operation {operation} is not ready to be scheduled."
            )
