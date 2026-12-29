# Upgrading to v2

Version 2 changes how nodes are identified in `JobShopGraph`, and the observations and actions of the reinforcement learning environments. Node ids now start from zero for each node type, which is what libraries for heterogeneous graph neural networks, such as [PyTorch Geometric](https://pytorch-geometric.readthedocs.io), expect.

If you only create instances, solve them, or plot Gantt charts, **you do not need to change anything**.

## Try the beta version

`pip` ignores beta versions unless you ask for them:

```bash
pip install --pre job-shop-lib
```

## Graphs

### Node ids are tuples

`node.node_id` was an integer. Now, it is a tuple with the name of the node type and a local id, such as `("operation", 3)` or `("machine", 0)`.

**Local ids change when a node is removed**, because they are always contiguous. If operation 0 is removed, the node of operation 1 becomes `("operation", 0)`. Therefore, do not store node ids between steps. Use the ids of the instance to find a node:

```python
from job_shop_lib.benchmarking import load_benchmark_instance
from job_shop_lib.graphs import build_disjunctive_graph

graph = build_disjunctive_graph(load_benchmark_instance("ft06"))

# v1: graph.nodes[1]
node = graph.get_operation_node(1)
graph.remove_node(graph.get_operation_node(0).node_id)

assert node.node_id == ("operation", 0)  # It has changed
assert node.instance_id == 1  # It never changes
```

The same applies to dictionaries and sets that use nodes as keys, such as the `layout` of `plot_resource_task_graph`. Nodes are identified by their `node_id`, so **these dictionaries stop working when a node is removed**. Create them again, or use `(node.node_type, node.instance_id)` as the key.

### The networkx graph is created on demand

| v1 | v2 |
| --- | --- |
| `graph.graph` | `graph.get_networkx_graph()` |
| `graph.graph.remove_edge(u, v)` | `graph.remove_edge(u_node, v_node, type=...)` |
| `graph.graph.has_edge(u, v)` | `graph.has_edge(u_node, v_node, type=...)` |

`get_networkx_graph()` returns a new object each time. Modifying it does not change the `JobShopGraph`.

The `type` of an edge is always a tuple in v2. For example, a disjunctive edge has the type `("operation", "DISJUNCTIVE", "operation")` instead of `EdgeType.DISJUNCTIVE`. You can still use `type=EdgeType.DISJUNCTIVE` in `add_edge`, `has_edge`, and `remove_edge`.

### Other changes

- `graph.nodes`, `graph.nodes_by_type`, `graph.nodes_by_machine`, and `graph.nodes_by_job` no longer contain removed nodes. They return copies, so you can remove nodes while iterating over them.
- `graph.removed_nodes` is a dictionary with a list of booleans per node type. For example, `graph.removed_nodes["operation"][3]` is `True` if operation 3 has been removed.
- A removed node does not have a `node_id`. Reading it raises an `UninitializedAttributeError`.
- `remove_node` raises a `ValidationError` if there is no node with the given id. This includes the integer ids of v1.
- `add_edge` and `is_removed` only accept `Node` objects, not ids.
- Adding two nodes for the same operation, machine, or job raises a `ValidationError`. The same happens if the operation, machine, or job is not in the instance.
- Two nodes can be connected by several edges, as long as each edge has a different type.
- `graph.edge_index_dict` returns the edges of each type as arrays, ready to be used by a graph neural network.

## Reinforcement learning environments

### Actions use the operation instead of the job

`step` and `validate_action` receive `(operation_id, machine_id)` instead of `(job_id, machine_id)`. Both are the local ids of the nodes in the current graph. The valid actions are included in each observation:

```python
import random

from job_shop_lib.benchmarking import load_benchmark_instance
from job_shop_lib.graphs import build_resource_task_graph
from job_shop_lib.reinforcement_learning import SingleJobShopGraphEnv

env = SingleJobShopGraphEnv(
    build_resource_task_graph(load_benchmark_instance("ft06")),
    feature_observer_configs=["duration"],
)
obs, info = env.reset()
done = False
while not done:
    actions = obs["available_operations_with_ids"]
    operation_id, machine_id, job_id = random.choice(list(actions))
    obs, reward, done, truncated, info = env.step((operation_id, machine_id))
```

If the graph does not have machine nodes, as the disjunctive graph, `machine_id` is the id of the machine in the instance. If it does not have job nodes, `job_id` is the id of the job in the instance.

With or without job nodes, `job_id` is the row of the job in `obs["node_features_dict"]["job"]`.

### Observations are grouped by type

| v1 | v2 |
| --- | --- |
| `obs["edge_index"]` | `obs["edge_index_dict"][("operation", "to", "machine")]` |
| `obs["operations"]` | `obs["node_features_dict"]["operation"]` |
| `obs["machines"]` | `obs["node_features_dict"]["machine"]` |
| `obs["jobs"]` | `obs["node_features_dict"]["job"]` |
| `info["available_operations_with_ids"]` | `obs["available_operations_with_ids"]` |
| `obs["removed_nodes"]` | Removed nodes are not included in the observation |
| `info["feature_names"]["operations"]` | `info["feature_names"]["operation"]` |

The members of `ObservationSpaceKey` have changed accordingly.

### Padding is disabled by default

The arrays of the observation become smaller as nodes are removed. This means that observations may not be contained in `env.observation_space`, which only describes the initial one.

Use `use_padding=True` if you need arrays with a fixed shape, for example, to use Gymnasium's vectorized environments. Observations then include `node_mask_dict`, which indicates which rows are not padding:

```python
env = SingleJobShopGraphEnv(
    build_resource_task_graph(load_benchmark_instance("ft06")),
    feature_observer_configs=["duration"],
    use_padding=True,
)
obs, info = env.reset()
features = obs["node_features_dict"]["operation"]
mask = obs["node_mask_dict"]["operation"]
features_without_padding = features[mask]
```

`env.use_padding` cannot be changed after creating the environment.

You do not need padding to run a graph neural network on several observations at once. See [this example](examples/14-Batching-Observations.ipynb).

### `get_optimal_actions` needs the graph

It has a new required argument: the graph that the ids refer to. Use `env.job_shop_graph` for the actions of an environment, or `None` if you use the ids of the instance.

### Removed

- `ResourceTaskGraphObservation` and `ResourceTaskGraphObservationDict`. The environments now return this kind of observation directly.
- `SingleJobShopGraphEnv.machine_utilization`, which was deprecated in v1.1.2.
