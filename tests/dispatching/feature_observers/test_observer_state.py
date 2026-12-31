"""Tests that feature observers reflect the state of the dispatcher when they
are created after dispatching has started, and after a reset."""

import numpy as np
import pytest

from job_shop_lib import JobShopInstance, Operation
from job_shop_lib.dispatching import Dispatcher
from job_shop_lib.dispatching.feature_observers import (
    DatesObserver,
    DurationObserver,
    EarliestStartTimeObserver,
    FeatureObserver,
    FeatureType,
    IsCompletedObserver,
    IsReadyObserver,
    IsScheduledObserver,
    PositionInJobObserver,
    RemainingOperationsObserver,
)

OBSERVERS = [
    DatesObserver,
    DurationObserver,
    EarliestStartTimeObserver,
    IsCompletedObserver,
    IsReadyObserver,
    IsScheduledObserver,
    PositionInJobObserver,
    RemainingOperationsObserver,
]


@pytest.fixture(name="dispatcher")
def dispatcher_fixture() -> Dispatcher:
    jobs = [
        [Operation(0, 2), Operation(1, 3), Operation(2, 2)],
        [Operation(0, 4, release_date=1), Operation(2, 1)],
        [Operation(1, 5), Operation(0, 1, release_date=9)],
    ]
    return Dispatcher(JobShopInstance(jobs))


def _dispatch(dispatcher: Dispatcher, job_ids: list[int]):
    for job_id in job_ids:
        dispatcher.dispatch(dispatcher.next_operation(job_id))


@pytest.mark.parametrize("observer_type", OBSERVERS)
@pytest.mark.parametrize("job_ids", [[0], [0, 1], [0, 1, 2]])
def test_late_observer_matches_early_observer(
    dispatcher: Dispatcher,
    observer_type: type[FeatureObserver],
    job_ids: list[int],
):
    early = observer_type(dispatcher)
    _dispatch(dispatcher, job_ids)
    late = observer_type(dispatcher)

    for feature_type, features in early.features.items():
        np.testing.assert_allclose(late.features[feature_type], features)


@pytest.mark.parametrize("observer_type", OBSERVERS)
def test_reset_restores_initial_features(
    dispatcher: Dispatcher, observer_type: type[FeatureObserver]
):
    observer = observer_type(dispatcher)
    initial = {key: value.copy() for key, value in observer.features.items()}
    _dispatch(dispatcher, [0, 1, 2, 1, 0, 2, 0])
    assert dispatcher.schedule.is_complete()

    dispatcher.reset()

    for feature_type, features in initial.items():
        np.testing.assert_allclose(observer.features[feature_type], features)


def test_late_earliest_start_times_match_dispatcher(dispatcher: Dispatcher):
    _dispatch(dispatcher, [1, 2, 0])
    observer = EarliestStartTimeObserver(
        dispatcher, feature_types=FeatureType.JOBS
    )
    for operation in dispatcher.available_operations():
        expected = (
            dispatcher.earliest_start_time(operation)
            - dispatcher.current_time()
        )
        actual = observer.features[FeatureType.JOBS][operation.job_id, 0]
        assert actual == expected


def test_dates_observer_is_relative_to_initial_current_time():
    instance = JobShopInstance([[Operation(0, 2, release_date=5)]])
    dispatcher = Dispatcher(instance)
    assert dispatcher.current_time() == 5
    observer = DatesObserver(dispatcher)
    assert observer.features[FeatureType.OPERATIONS][0, 0] == 0


@pytest.mark.parametrize(
    ("observer_type", "remaining"),
    [(DurationObserver, [3, 0, 3]), (RemainingOperationsObserver, [1, 0, 1])],
)
def test_flexible_operation_leaves_all_eligible_machines(
    observer_type: type[FeatureObserver], remaining: list[int]
):
    jobs = [[Operation([0, 1], 5)], [Operation([0, 2], 3)]]
    dispatcher = Dispatcher(JobShopInstance(jobs))
    machines = FeatureType.MACHINES
    early = observer_type(dispatcher, feature_types=machines)
    dispatcher.dispatch(jobs[0][0], machine_id=1)
    late = observer_type(dispatcher, feature_types=machines)

    for observer in (early, late):
        np.testing.assert_array_equal(
            observer.features[machines][:, 0], remaining
        )

    dispatcher.dispatch(jobs[1][0], machine_id=0)
    for observer in (early, late):
        np.testing.assert_array_equal(observer.features[machines], 0)
