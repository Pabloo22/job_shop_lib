"""Tests for the actions, padding, and spaces of the graph environments."""

import gymnasium as gym
import numpy as np
import pytest

from job_shop_lib import JobShopInstance, Operation
from job_shop_lib.constraint_programming import ORToolsSolver
from job_shop_lib.dispatching import (
    DispatcherObserverConfig,
    OptimalOperationsObserver,
)
from job_shop_lib.dispatching.feature_observers import (
    FeatureObserverType,
    FeatureType,
)
from job_shop_lib.exceptions import ValidationError
from job_shop_lib.generation import GeneralInstanceGenerator
from job_shop_lib.graphs import (
    NodeType,
    build_complete_resource_task_graph,
    build_disjunctive_graph,
    build_resource_task_graph,
    build_resource_task_graph_with_jobs,
)
from job_shop_lib.graphs.graph_updaters import (
    DisjunctiveGraphUpdater,
    ResidualGraphUpdater,
)
from job_shop_lib.reinforcement_learning import (
    MultiJobShopGraphEnv,
    SingleJobShopGraphEnv,
    get_optimal_actions,
)

GRAPH_BUILDERS = [
    build_disjunctive_graph,
    build_resource_task_graph,
    build_resource_task_graph_with_jobs,
    build_complete_resource_task_graph,
]
FEATURES = [FeatureObserverType.DURATION, FeatureObserverType.IS_READY]


@pytest.fixture(name="flexible_instance")
def flexible_instance_fixture() -> JobShopInstance:
    machines = [[0, 1], [1, 2], [0, 1, 2], [2]]
    return JobShopInstance(
        [
            [Operation(machines[(i + j) % 4], i + j + 1) for j in range(3)]
            for i in range(4)
        ]
    )


@pytest.fixture(name="instance", params=["ft06", "flexible"])
def instance_fixture(request, ft06_instance, flexible_instance):
    return ft06_instance if request.param == "ft06" else flexible_instance


def _valid_actions(obs) -> np.ndarray:
    actions = obs["available_operations_with_ids"]
    return actions[actions[:, 0] >= 0]


def _instance_action(env, action) -> tuple[int, int]:
    """Translates the action independently of the library's implementation."""
    graph = env.job_shop_graph
    (operation_id,) = [
        node.operation.operation_id
        for node in graph.nodes
        if node.node_id == ("operation", action[0])
    ]
    machine_ids = [
        node.machine_id
        for node in graph.nodes
        if node.node_id == ("machine", action[1])
    ]
    return operation_id, machine_ids[0] if machine_ids else int(action[1])


@pytest.mark.parametrize("builder", GRAPH_BUILDERS)
@pytest.mark.parametrize("use_padding", [True, False])
def test_every_listed_action_can_be_taken(
    builder, use_padding, instance, seeded_rng
):
    env = SingleJobShopGraphEnv(
        builder(instance), FEATURES, use_padding=use_padding
    )
    for _ in range(3):
        obs, _ = env.reset()
        done = False
        while not done:
            actions = _valid_actions(obs)
            expected = {
                (operation.operation_id, machine_id)
                for operation in env.dispatcher.available_operations()
                for machine_id in operation.machines
            }
            assert {_instance_action(env, a) for a in actions} == expected
            for action in actions:
                assert env.action_space.contains(action[:2].astype(np.int64))
                env.validate_action(tuple(action[:2]))

            action = seeded_rng.choice(list(actions))
            expected_action = _instance_action(env, action)
            obs, _, done, *_ = env.step((action[0], action[1]))
            last = env.dispatcher.schedule.schedule[expected_action[1]][-1]
            assert last.operation.operation_id == expected_action[0]


@pytest.mark.parametrize("builder", GRAPH_BUILDERS)
@pytest.mark.parametrize("use_padding", [True, False])
def test_actions_contain_the_row_of_the_job_features(
    builder, use_padding, instance, seeded_rng
):
    """It must be possible to know the job, even without job nodes."""
    env = SingleJobShopGraphEnv(
        builder(instance), FEATURES, use_padding=use_padding
    )
    has_job_nodes = bool(env.job_shop_graph.nodes_by_type[NodeType.JOB])
    obs, _ = env.reset()
    done = False
    while not done:
        actions = _valid_actions(obs)
        all_features = env.composite_observer.features[FeatureType.JOBS]
        for action in actions:
            operation_id, _ = _instance_action(env, action)
            (operation,) = [
                operation
                for operation in env.dispatcher.available_operations()
                if operation.operation_id == operation_id
            ]
            assert action[2] >= 0
            if not has_job_nodes:
                assert action[2] == operation.job_id
            np.testing.assert_array_equal(
                obs["node_features_dict"]["job"][action[2]],
                all_features[operation.job_id],
            )
        action = seeded_rng.choice(list(actions))
        obs, _, done, *_ = env.step((action[0], action[1]))


@pytest.mark.parametrize("builder", GRAPH_BUILDERS)
@pytest.mark.parametrize("features", [FEATURES, []])
def test_padded_observations_are_in_the_observation_space(
    builder, features, instance, seeded_rng
):
    env = SingleJobShopGraphEnv(builder(instance), features, use_padding=True)
    obs, _ = env.reset()
    assert ("node_features_dict" in obs) == bool(features)
    assert ("node_mask_dict" in obs) == bool(features)
    assert env.observation_space.contains(obs)
    done = False
    while not done:
        action = seeded_rng.choice(list(_valid_actions(obs)))
        obs, _, done, *_ = env.step((action[0], action[1]))
        assert env.observation_space.contains(obs)
    assert len(_valid_actions(obs)) == 0


@pytest.mark.parametrize("builder", GRAPH_BUILDERS)
def test_padding_only_adds_rows_at_the_end(builder, instance, seeded_rng):
    env = SingleJobShopGraphEnv(builder(instance), FEATURES, use_padding=True)
    env_without_padding = SingleJobShopGraphEnv(builder(instance), FEATURES)
    obs, _ = env.reset()
    env_without_padding.reset()
    done = False
    while not done:
        action = seeded_rng.choice(list(_valid_actions(obs)))
        obs, _, done, *_ = env.step((action[0], action[1]))
        expected, *_ = env_without_padding.step((action[0], action[1]))

        pairs = [
            (
                obs["available_operations_with_ids"].T,
                expected["available_operations_with_ids"].T,
            )
        ]
        for key, edges in expected["edge_index_dict"].items():
            pairs.append((obs["edge_index_dict"][key], edges))
        for key, matrix in expected["node_features_dict"].items():
            pairs.append((obs["node_features_dict"][key].T, matrix.T))
        for padded, array in pairs:
            size = array.shape[1]
            np.testing.assert_array_equal(padded[:, :size], array)
            assert np.all(padded[:, size:] == -1)

        assert "node_mask_dict" not in expected
        assert set(obs["node_mask_dict"]) == set(obs["node_features_dict"])
        for key, matrix in expected["node_features_dict"].items():
            mask = obs["node_mask_dict"][key]
            assert mask.dtype == np.bool_
            np.testing.assert_array_equal(
                obs["node_features_dict"][key][mask], matrix
            )


@pytest.mark.parametrize("builder", GRAPH_BUILDERS)
def test_node_features_match_edges(builder, ft06_instance):
    """Rows must follow the local ids used in the edge index."""
    env = SingleJobShopGraphEnv(
        builder(ft06_instance),
        [FeatureObserverType.DURATION],
    )
    obs, _ = env.reset()
    done = False
    while not done:
        durations = obs["node_features_dict"]["operation"]
        nodes = [
            n for n in env.job_shop_graph.nodes if "operation" in n.node_id
        ]
        assert len(durations) == len(nodes)
        for node in nodes:
            # The feature is the remaining duration of the operation
            assert durations[node.node_id[1], 0] <= node.operation.duration
        for (source, _, destination), edges in obs["edge_index_dict"].items():
            for node_type, ids in zip((source, destination), edges):
                if node_type in obs["node_features_dict"] and len(ids) > 0:
                    num_nodes = len(obs["node_features_dict"][node_type])
                    assert max(ids) < num_nodes
        action = obs["available_operations_with_ids"][-1]
        obs, _, done, *_ = env.step((action[0], action[1]))
    assert obs["available_operations_with_ids"].shape == (0, 3)


def test_last_machine_is_in_the_action_space(ft06_instance):
    env = SingleJobShopGraphEnv(build_disjunctive_graph(ft06_instance), [])
    last_action = np.array(
        [ft06_instance.num_operations - 1, ft06_instance.num_machines - 1]
    )
    assert env.action_space.contains(last_action)
    assert not env.action_space.contains(last_action + 1)


@pytest.mark.parametrize(
    "action",
    [
        (-1, -1),  # Padding
        (100, 0),  # Unknown operation
        (0, 100),  # Unknown machine
        (1, 0),  # Operation 0 must be scheduled first
        (0, 2),  # The operation cannot be processed by this machine
        (0, -1),  # A machine is required
    ],
)
@pytest.mark.parametrize(
    "builder", [build_disjunctive_graph, build_resource_task_graph]
)
def test_invalid_actions(builder, action, flexible_instance):
    env = SingleJobShopGraphEnv(builder(flexible_instance), FEATURES)
    env.reset()
    with pytest.raises(ValidationError):
        env.validate_action(action)
    with pytest.raises(ValidationError):
        env.step(action)
    assert env.current_makespan() == 0


@pytest.mark.parametrize("builder", GRAPH_BUILDERS)
@pytest.mark.parametrize("use_padding", [True, False])
def test_get_optimal_actions_with_env(builder, use_padding, ft06_instance):
    """Following the optimal actions must lead to the optimal makespan."""
    schedule = ORToolsSolver().solve(ft06_instance)
    env = SingleJobShopGraphEnv(
        builder(ft06_instance),
        FEATURES,
        ready_operations_filter=None,
        use_padding=use_padding,
    )
    observer = OptimalOperationsObserver(env.dispatcher, schedule)
    obs, _ = env.reset()
    done = False
    while not done:
        labels = get_optimal_actions(
            observer, obs["available_operations_with_ids"], env.job_shop_graph
        )
        optimal = [action for action, label in labels.items() if label == 1]
        assert {_instance_action(env, a)[0] for a in optimal} == {
            operation.operation_id for operation in observer.optimal_available
        }
        obs, _, done, *_ = env.step(optimal[0][:2])
    assert env.current_makespan() == schedule.makespan() == 55


@pytest.mark.parametrize("builder", GRAPH_BUILDERS)
def test_multi_env_observation_space_is_constant_with_padding(
    builder, seeded_rng
):
    env = MultiJobShopGraphEnv(
        GeneralInstanceGenerator(
            num_jobs=(2, 5),
            num_machines=(2, 4),
            allow_less_jobs_than_machines=False,
            seed=42,
        ),
        FEATURES,  # type: ignore[arg-type]
        graph_initializer=builder,
        use_padding=True,
    )
    observation_space = env.observation_space
    sizes = set()
    for _ in range(20):
        obs, _ = env.reset()
        sizes.add((env.instance.num_jobs, env.instance.num_machines))
        assert env.observation_space is observation_space
        assert observation_space.contains(obs)
        done = False
        while not done:
            action = seeded_rng.choice(list(_valid_actions(obs)))
            assert env.action_space.contains(action[:2].astype(np.int64))
            env.validate_action((action[0], action[1]))
            obs, _, done, *_ = env.step((action[0], action[1]))
            assert observation_space.contains(obs)
    assert len(sizes) > 1


def test_multi_env_keeps_graph_updater_config():
    env = MultiJobShopGraphEnv(
        GeneralInstanceGenerator(num_jobs=3, num_machines=3, seed=42),
        FEATURES,  # type: ignore[arg-type]
        graph_initializer=build_disjunctive_graph,
        graph_updater_config=DispatcherObserverConfig(
            DisjunctiveGraphUpdater,
            kwargs={"remove_completed_job_nodes": False},
        ),
    )
    env.reset()
    updater = env.single_job_shop_graph_env.graph_updater
    assert isinstance(updater, ResidualGraphUpdater)
    assert isinstance(updater, DisjunctiveGraphUpdater)
    assert not updater.remove_completed_job_nodes


def test_padding_rejects_unknown_edge_types(ft06_instance):
    env = SingleJobShopGraphEnv(
        build_resource_task_graph(ft06_instance), FEATURES, use_padding=True
    )
    env.reset()
    nodes = env.job_shop_graph.nodes
    env.job_shop_graph.add_edge(nodes[0], nodes[1], type="new")
    with pytest.raises(ValidationError, match="new"):
        env.get_observation()


@pytest.mark.parametrize("builder", GRAPH_BUILDERS)
def test_observations_do_not_change_after_a_step(builder, ft06_instance):
    env = SingleJobShopGraphEnv(builder(ft06_instance), FEATURES)
    obs, _ = env.reset()
    copies = {k: v.copy() for k, v in obs["node_features_dict"].items()}
    for _ in range(6):
        action = env.get_available_actions_with_ids()[0]
        env.step((action[0], action[1]))
    for key, matrix in copies.items():
        np.testing.assert_array_equal(obs["node_features_dict"][key], matrix)


def test_padding_is_disabled_by_default(ft06_instance, seeded_rng):
    """Graph neural networks would treat the padding as real nodes."""
    single_env = SingleJobShopGraphEnv(
        build_resource_task_graph(ft06_instance), FEATURES
    )
    multi_env = MultiJobShopGraphEnv(
        GeneralInstanceGenerator(num_jobs=(2, 5), num_machines=2, seed=42),
        FEATURES,  # type: ignore[arg-type]
    )
    for env in (single_env, multi_env, multi_env, multi_env):
        assert not env.use_padding
        obs, _ = env.reset()
        assert env.observation_space.contains(obs)
        done = False
        while not done:
            actions = obs["available_operations_with_ids"]
            assert np.all(actions[:, :2] >= 0)
            assert all(
                np.all(edges >= 0) for edges in obs["edge_index_dict"].values()
            )
            for node_type in (NodeType.OPERATION, NodeType.MACHINE):
                features = obs["node_features_dict"][node_type.name.lower()]
                nodes = env.job_shop_graph.nodes_by_type[node_type]
                assert len(features) == len(nodes)
            action = seeded_rng.choice(list(actions))
            obs, _, done, *_ = env.step((action[0], action[1]))


def test_mask_with_instances_of_different_sizes(seeded_rng):
    env = MultiJobShopGraphEnv(
        GeneralInstanceGenerator(
            num_jobs=(2, 5),
            num_machines=(2, 4),
            allow_less_jobs_than_machines=False,
            seed=42,
        ),
        FEATURES,  # type: ignore[arg-type]
        graph_initializer=build_complete_resource_task_graph,
        use_padding=True,
    )
    for _ in range(10):
        obs, _ = env.reset()
        done = False
        while not done:
            for node_type in (
                NodeType.OPERATION,
                NodeType.MACHINE,
                NodeType.JOB,
            ):
                mask = obs["node_mask_dict"][node_type.name.lower()]
                nodes = env.job_shop_graph.nodes_by_type[node_type]
                assert mask.tolist() == [
                    i < len(nodes) for i in range(len(mask))
                ]
            action = seeded_rng.choice(list(_valid_actions(obs)))
            obs, _, done, *_ = env.step((action[0], action[1]))
        assert not any(mask.any() for mask in obs["node_mask_dict"].values())


@pytest.mark.parametrize("node_type", ["machine", "job"])
def test_reading_removed_nodes_does_not_break_the_env(
    node_type, ft06_instance
):
    """The disjunctive graph does not have machine or job nodes."""
    env = SingleJobShopGraphEnv(
        build_disjunctive_graph(ft06_instance), FEATURES
    )
    obs, _ = env.reset()
    with pytest.raises(KeyError):
        _ = env.job_shop_graph.removed_nodes[node_type]

    operation_id, machine_id, _ = _valid_actions(obs)[0]
    env.step((int(operation_id), int(machine_id)))
    assert env.dispatcher.schedule.num_scheduled_operations == 1


@pytest.mark.parametrize("use_padding", [True, False])
@pytest.mark.parametrize("builder", GRAPH_BUILDERS)
def test_feature_names_match_the_observation(
    builder, use_padding, ft06_instance
):
    env = SingleJobShopGraphEnv(
        builder(ft06_instance), FEATURES, use_padding=use_padding
    )
    obs, info = env.reset()
    operation_id, machine_id, _ = _valid_actions(obs)[0]
    next_obs, *_, next_info = env.step((int(operation_id), int(machine_id)))

    for observation, names in (
        (obs, info["feature_names"]),
        (next_obs, next_info["feature_names"]),
    ):
        assert set(names) == set(observation["node_features_dict"])
        for node_type, features in observation["node_features_dict"].items():
            assert names[node_type] == ["Duration", "IsReady"]
            assert features.shape[1] == len(names[node_type])

    # Changing the names must not affect the environment
    info["feature_names"]["job"].clear()
    _, info = env.reset()
    assert info["feature_names"]["job"] == ["Duration", "IsReady"]


@pytest.mark.parametrize("use_padding", [True, False])
def test_padding_cannot_be_changed(use_padding, ft06_instance):
    """The observation space depends on it, and it is only created once."""
    env = SingleJobShopGraphEnv(
        build_disjunctive_graph(ft06_instance),
        FEATURES,
        use_padding=use_padding,
    )
    with pytest.raises(AttributeError):
        env.use_padding = not use_padding  # type: ignore[misc]
    assert env.use_padding == use_padding


def test_vectorized_env_with_padding(ft06_instance):
    def create_env() -> SingleJobShopGraphEnv:
        return SingleJobShopGraphEnv(
            build_resource_task_graph(ft06_instance),
            FEATURES,
            use_padding=True,
        )

    single_env = create_env()
    vector_env = gym.vector.SyncVectorEnv([create_env, create_env])
    single_obs, _ = single_env.reset()
    obs, _ = vector_env.reset()
    for _ in range(ft06_instance.num_operations - 1):
        action = single_obs["available_operations_with_ids"][0, :2]
        single_obs, *_ = single_env.step((action[0], action[1]))
        obs, *_ = vector_env.step(np.stack([action, action]))
        for key, matrix in single_obs["node_features_dict"].items():
            masks = obs["node_mask_dict"][key]
            # It must remain boolean to be used as an index
            assert masks.dtype == np.bool_
            for i in range(2):
                np.testing.assert_array_equal(
                    obs["node_features_dict"][key][i][masks[i]],
                    matrix[single_obs["node_mask_dict"][key]],
                )
    vector_env.close()
