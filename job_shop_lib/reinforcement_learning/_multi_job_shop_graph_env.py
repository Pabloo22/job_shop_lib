"""Home of the `GraphEnvironment` class."""

from collections.abc import Callable, Sequence
from typing import Any
from copy import deepcopy
from numpy.typing import NDArray

import gymnasium as gym
import numpy as np

from job_shop_lib import JobShopInstance, Operation
from job_shop_lib.dispatching import (
    Dispatcher,
    filter_dominated_operations,
    DispatcherObserverConfig,
)
from job_shop_lib.dispatching.feature_observers import FeatureObserverConfig
from job_shop_lib.generation import InstanceGenerator
from job_shop_lib.graphs import JobShopGraph, build_resource_task_graph
from job_shop_lib.graphs.graph_updaters import (
    GraphUpdater,
    ResidualGraphUpdater,
)
from job_shop_lib.reinforcement_learning import (
    SingleJobShopGraphEnv,
    RewardObserver,
    RenderConfig,
    MakespanReward,
    ObservationDict,
)


class MultiJobShopGraphEnv(gym.Env):
    """Gymnasium environment for solving multiple Job Shop Scheduling Problems
    using reinforcement learning and Graph Neural Networks.

    This environment generates a new Job Shop Scheduling Problem instance
    for each reset, creates a graph representation, and manages the scheduling
    process using a :class:`~job_shop_lib.dispatching.Dispatcher`.

    The observations and actions are the same as in
    :class:`~job_shop_lib.reinforcement_learning.SingleJobShopGraphEnv`. If
    padding is used, the arrays have the shapes required by the biggest
    instance that can be generated.

    Internally, the class creates a
    :class:`~job_shop_lib.reinforcement_learning.SingleJobShopGraphEnv`
    environment to manage the scheduling process for each
    :class:`~job_shop_lib.JobShopInstance`.

    Attributes:
        instance_generator:
            A :class:`~job_shop_lib.generation.InstanceGenerator` that
            generates a new problem instance on each reset.

        action_space:
            :class:`gymnasium.spaces.MultiDiscrete` space representing
            (operation_id, machine_id) pairs for the biggest instance that can
            be generated.

        observation_space:
            Dictionary of observation spaces. Keys are defined in
            :class:`~job_shop_lib.reinforcement_learning.ObservationSpaceKey`.

        single_job_shop_graph_env:
            Environment for a specific Job Shop Scheduling Problem instance.
            See :class:`SingleJobShopGraphEnv`.

        graph_initializer:
            Function to create the initial graph representation. It should
            take a :class:`~job_shop_lib.JobShopInstance` as input and return
            a :class:`~job_shop_lib.graphs.JobShopGraph`.

        render_mode:
            Rendering mode for visualization. Supported modes are:

            - human: Renders the current Gannt chart.
            - save_video: Saves a video of the Gantt chart. Used only if the
              schedule is completed.
            - save_gif: Saves a GIF of the Gantt chart. Used only if the
              schedule is completed.

        render_config:
            Configuration for rendering. See
            :class:`~job_shop_lib.RenderConfig`.

        feature_observer_configs:
            List of :class:`~job_shop_lib.dispatching.DispatcherObserverConfig`
            for feature observers.
        reward_function_config:
            Configuration for the reward function. See
            :class:`~job_shop_lib.dispatching.DispatcherObserverConfig` and
            :class:`~job_shop_lib.dispatching.RewardObserver`.

        graph_updater_config:
            Configuration for the graph updater. The graph updater is used to
            update the graph representation after each action. See
            :class:`~job_shop_lib.dispatching.DispatcherObserverConfig` and
            :class:`~job_shop_lib.graphs.GraphUpdater`.
    Args:
        instance_generator:
            A :class:`~job_shop_lib.generation.InstanceGenerator` that
            generates a new problem instance on each reset.

        feature_observer_configs:
            Configurations for feature observers. Each configuration
            should be a
            :class:`~job_shop_lib.dispatching.DispatcherObserverConfig`
            with a class type that inherits from
            :class:`~job_shop_lib.dispatching.FeatureObserver` or a string
            or enum that represents a built-in feature observer.

        graph_initializer:
            Function to create the initial graph representation.
            If ``None``, the default graph initializer is used:
            :func:`~job_shop_lib.graphs.build_resource_task_graph`.
        graph_updater_config:
            Configuration for the graph updater. The graph updater is used
            to update the graph representation after each action. If
            ``None``, the default graph updater is used:
            :class:`~job_shop_lib.graphs.ResidualGraphUpdater`.

        ready_operations_filter:
            Function to filter ready operations. If ``None``, the default
            filter is used:
            :func:`~job_shop_lib.dispatching.filter_dominated_operations`.

        reward_function_config:
            Configuration for the reward function. If ``None``, the default
            reward function is used:
            :class:`~job_shop_lib.dispatching.MakespanReward`.

        render_mode:
            Rendering mode for visualization. Supported modes are:

            - human: Renders the current Gannt chart.
            - save_video: Saves a video of the Gantt chart. Used only if
                the schedule is completed.
            - save_gif: Saves a GIF of the Gantt chart. Used only if the
                schedule is completed.
        render_config:
            Configuration for rendering. See
            :class:`~job_shop_lib.RenderConfig`.

        use_padding:
            Whether to fill the arrays of the observation with -1 to keep their
            shapes constant, even for instances of different sizes. Defaults to
            ``False``. In that case, the observation space is replaced on each
            reset by the one of the new instance. See
            :class:`~job_shop_lib.reinforcement_learning.SingleJobShopGraphEnv`
            for more information.
    """

    def __init__(
        self,
        instance_generator: InstanceGenerator,
        feature_observer_configs: Sequence[FeatureObserverConfig],
        graph_initializer: Callable[
            [JobShopInstance], JobShopGraph
        ] = build_resource_task_graph,
        graph_updater_config: DispatcherObserverConfig[
            type[GraphUpdater]
        ] = DispatcherObserverConfig(class_type=ResidualGraphUpdater),
        ready_operations_filter: Callable[
            [Dispatcher, list[Operation]], list[Operation]
        ] = filter_dominated_operations,
        reward_function_config: DispatcherObserverConfig[
            type[RewardObserver]
        ] = DispatcherObserverConfig(class_type=MakespanReward),
        render_mode: str | None = None,
        render_config: RenderConfig | None = None,
        use_padding: bool = False,
    ) -> None:
        super().__init__()

        # Create an instance with the maximum size
        instance_with_max_size = instance_generator.generate(
            num_jobs=instance_generator.max_num_jobs,
            num_machines=instance_generator.max_num_machines,
        )
        graph = graph_initializer(instance_with_max_size)

        self.single_job_shop_graph_env = SingleJobShopGraphEnv(
            job_shop_graph=graph,
            feature_observer_configs=feature_observer_configs,
            reward_function_config=reward_function_config,
            graph_updater_config=graph_updater_config,
            ready_operations_filter=ready_operations_filter,
            render_mode=render_mode,
            render_config=render_config,
            use_padding=use_padding,
        )
        self.instance_generator = instance_generator
        self.graph_initializer = graph_initializer
        self.render_mode = render_mode
        self.render_config = render_config
        self.feature_observer_configs = feature_observer_configs
        self.reward_function_config = reward_function_config
        self.graph_updater_config = graph_updater_config

        self.action_space = deepcopy(
            self.single_job_shop_graph_env.action_space
        )
        self.observation_space: gym.spaces.Dict = deepcopy(
            self.single_job_shop_graph_env.observation_space
        )

    @property
    def dispatcher(self) -> Dispatcher:
        """Returns the current dispatcher instance."""
        return self.single_job_shop_graph_env.dispatcher

    @property
    def reward_function(self) -> RewardObserver:
        """Returns the current reward function instance."""
        return self.single_job_shop_graph_env.reward_function

    @reward_function.setter
    def reward_function(self, reward_function: RewardObserver) -> None:
        """Sets the reward function instance."""
        self.single_job_shop_graph_env.reward_function = reward_function

    @property
    def ready_operations_filter(
        self,
    ) -> Callable[[Dispatcher, list[Operation]], list[Operation]] | None:
        """Returns the current ready operations filter."""
        return (
            self.single_job_shop_graph_env.dispatcher.ready_operations_filter
        )

    @ready_operations_filter.setter
    def ready_operations_filter(
        self,
        ready_operations_filter: Callable[
            [Dispatcher, list[Operation]], list[Operation]
        ],
    ) -> None:
        """Sets the ready operations filter."""
        self.single_job_shop_graph_env.dispatcher.ready_operations_filter = (
            ready_operations_filter
        )

    @property
    def use_padding(self) -> bool:
        """Returns whether the observations are padded."""
        return self.single_job_shop_graph_env.use_padding

    @property
    def job_shop_graph(self) -> JobShopGraph:
        """Returns the current job shop graph."""
        return self.single_job_shop_graph_env.job_shop_graph

    @property
    def instance(self) -> JobShopInstance:
        """Returns the current job shop instance."""
        return self.single_job_shop_graph_env.instance

    def reset(
        self,
        *,
        seed: int | None = None,
        options: dict[str, Any] | None = None,
    ) -> tuple[ObservationDict, dict[str, Any]]:
        """Resets the environment and returns the initial observation.

        Args:
            seed: Random seed for reproducibility.
            options: Additional options for reset (currently unused).

        Returns:
            tuple[ObservationDict, dict[str, Any]]:

            - ObservationDict: The initial observation of the environment.
            - dict: An info dictionary containing additional information about
              the reset state. This may include details about the generated
              instance or initial graph structure.
        """
        instance = self.instance_generator.generate()
        graph = self.graph_initializer(instance)
        self.single_job_shop_graph_env = SingleJobShopGraphEnv(
            job_shop_graph=graph,
            feature_observer_configs=self.feature_observer_configs,
            reward_function_config=self.reward_function_config,
            graph_updater_config=self.graph_updater_config,
            ready_operations_filter=self.ready_operations_filter,
            render_mode=self.render_mode,
            render_config=self.render_config,
            use_padding=self.use_padding,
        )
        self.single_job_shop_graph_env.action_space = self.action_space
        if self.use_padding:
            # Pad to the shapes of the biggest instance
            self.single_job_shop_graph_env.observation_space = (
                self.observation_space
            )
        else:
            self.observation_space = (
                self.single_job_shop_graph_env.observation_space
            )
        obs, info = self.single_job_shop_graph_env.reset(
            seed=seed, options=options
        )
        return obs, info

    def step(
        self, action: tuple[int, int]
    ) -> tuple[ObservationDict, float, bool, bool, dict[str, Any]]:
        r"""Takes a step in the environment.

        Args:
            action:
                The action to take. The action is a tuple of two integers
                (operation_id, machine_id):
                the operation ID and the machine ID in which to schedule the
                operation.

        Returns:
            tuple[ObservationDict, float, bool, bool, dict[str, Any]]:

            - The observation of the environment.
            - The reward obtained.
            - Whether the environment is done.
            - Whether the episode was truncated (always False).
            - A dictionary with additional information. The dictionary
              contains the key "feature_names", which maps each node type in
              ``node_features_dict`` to the names of its features.
        """
        obs, reward, done, truncated, info = (
            self.single_job_shop_graph_env.step(action)
        )

        return obs, reward, done, truncated, info

    def render(self) -> None:
        self.single_job_shop_graph_env.render()

    def get_available_actions_with_ids(self) -> NDArray[np.int32]:
        """Returns an array with the available actions in the form of
        (operation_id, machine_id, job_id). It is never padded."""
        return self.single_job_shop_graph_env.get_available_actions_with_ids()

    def validate_action(self, action: tuple[int, int]) -> None:
        """Validates the action.

        Args:
            action:
                The action to validate. The action is a tuple of two integers
                (operation_id, machine_id), as in :meth:`step`.

        Raises:
            ValidationError: If the action is invalid.
        """
        self.single_job_shop_graph_env.validate_action(action)
