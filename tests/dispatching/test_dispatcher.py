import pytest

from job_shop_lib import (
    JobShopInstance,
    Operation,
    Schedule,
    ScheduledOperation,
)
from job_shop_lib.dispatching import (
    Dispatcher,
    HistoryObserver,
    no_setup_time_calculator,
)
from job_shop_lib.dispatching._dispatcher import _dispatcher_cache
from job_shop_lib.dispatching.rules import DispatchingRuleSolver
from job_shop_lib.exceptions import ValidationError


def test_dispatch(example_job_shop_instance: JobShopInstance):
    dispatcher = Dispatcher(example_job_shop_instance)

    job_1 = example_job_shop_instance.jobs[0]
    job_2 = example_job_shop_instance.jobs[1]
    job_3 = example_job_shop_instance.jobs[2]

    machine_1 = 0
    machine_2 = 1
    machine_3 = 2

    dispatcher.dispatch(job_1[0], machine_1)
    dispatcher.dispatch(job_1[1], machine_2)
    # try to dispatch an operation that is not ready
    with pytest.raises(ValidationError):
        dispatcher.dispatch(job_3[2])
    dispatcher.dispatch(job_3[0], machine_3)
    dispatcher.dispatch(job_3[1], machine_1)
    dispatcher.dispatch(job_2[0], machine_2)
    dispatcher.dispatch(job_1[2], machine_3)
    dispatcher.dispatch(job_3[2], machine_2)
    dispatcher.dispatch(job_2[1], machine_3)
    dispatcher.dispatch(job_2[2], machine_1)

    assert dispatcher.schedule.makespan() == 11
    assert dispatcher.job_next_available_time == [9, 11, 9]
    assert dispatcher.machine_next_available_time == [11, 9, 10]
    assert dispatcher.job_next_operation_index == [3, 3, 3]


def test_reset(example_job_shop_instance: JobShopInstance):
    dispatcher = Dispatcher(example_job_shop_instance)

    job_1 = example_job_shop_instance.jobs[0]
    job_2 = example_job_shop_instance.jobs[1]
    job_3 = example_job_shop_instance.jobs[2]

    machine_1 = 0
    machine_2 = 1
    machine_3 = 2

    dispatcher.dispatch(job_1[0], machine_1)
    dispatcher.dispatch(job_1[1], machine_2)
    dispatcher.dispatch(job_3[0], machine_3)
    dispatcher.dispatch(job_3[1], machine_1)
    dispatcher.dispatch(job_2[0], machine_2)
    dispatcher.dispatch(job_1[2], machine_3)

    dispatcher.reset()

    assert dispatcher.schedule.makespan() == 0
    assert dispatcher.job_next_available_time == [0, 0, 0]
    assert dispatcher.machine_next_available_time == [0, 0, 0]
    assert dispatcher.job_next_operation_index == [0, 0, 0]


def test_is_operation_ready(example_job_shop_instance: JobShopInstance):
    dispatcher = Dispatcher(example_job_shop_instance)

    job_1 = example_job_shop_instance.jobs[0]
    job_2 = example_job_shop_instance.jobs[1]
    job_3 = example_job_shop_instance.jobs[2]

    machine_1 = 0
    machine_2 = 1
    machine_3 = 2

    dispatcher.dispatch(job_1[0], machine_1)
    dispatcher.dispatch(job_1[1], machine_2)
    dispatcher.dispatch(job_3[0], machine_3)
    dispatcher.dispatch(job_3[1], machine_1)
    dispatcher.dispatch(job_2[0], machine_2)

    assert not dispatcher.is_operation_ready(job_1[0])
    assert not dispatcher.is_operation_ready(job_1[1])
    assert dispatcher.is_operation_ready(job_1[2])

    assert not dispatcher.is_operation_ready(job_2[0])
    assert dispatcher.is_operation_ready(job_2[1])
    assert not dispatcher.is_operation_ready(job_2[2])

    assert not dispatcher.is_operation_ready(job_3[0])
    assert not dispatcher.is_operation_ready(job_3[1])
    assert dispatcher.is_operation_ready(job_3[2])


def test_cache(example_job_shop_instance: JobShopInstance):
    # pylint: disable=protected-access
    dispatcher = Dispatcher(example_job_shop_instance)

    assert dispatcher.current_time() == dispatcher.current_time()

    assert (
        dispatcher.available_operations() == dispatcher.available_operations()
    )
    assert (
        dispatcher.uncompleted_operations()
        == dispatcher.uncompleted_operations()
    )
    job_1 = example_job_shop_instance.jobs[0]
    job_3 = example_job_shop_instance.jobs[2]

    machine_1 = 0
    machine_2 = 1
    machine_3 = 2

    dispatcher.dispatch(job_1[0], machine_1)
    assert (
        dispatcher.available_operations() == dispatcher.available_operations()
    )
    dispatcher.dispatch(job_1[1], machine_2)
    dispatcher.dispatch(job_3[0], machine_3)
    assert (
        dispatcher.uncompleted_operations()
        == dispatcher.uncompleted_operations()
    )


def test_current_time(example_job_shop_instance: JobShopInstance):
    dispatcher = Dispatcher(example_job_shop_instance)
    assignments = [
        (0, 0, 0),
        (0, 1, 1),
        (1, 0, 1),
        (2, 0, 2),
        (0, 2, 2),
        (1, 1, 2),
        (2, 1, 0),
        (1, 2, 0),
        (2, 2, 1),
    ]
    current_times = [0, 0, 0, 1, 1, 1, 7, 7, 11]
    for i, current_time in enumerate(current_times):
        job_id, position_in_job, machine_id = assignments[i]
        operation = example_job_shop_instance.jobs[job_id][position_in_job]
        dispatcher.dispatch(operation, machine_id)
        assert dispatcher.current_time() == current_time


def test_unscheduled_operations(example_job_shop_instance: JobShopInstance):
    dispatcher = Dispatcher(example_job_shop_instance)
    solver = DispatchingRuleSolver(dispatching_rule="most_work_remaining")
    expected_uncompleted_operations = set()
    for job in example_job_shop_instance.jobs:
        for operation in job:
            expected_uncompleted_operations.add(operation)

    while not dispatcher.schedule.is_complete():
        assert (
            set(dispatcher.unscheduled_operations())
            == expected_uncompleted_operations
        )
        operation = solver.dispatching_rule(dispatcher)
        solver.step(dispatcher)
        expected_uncompleted_operations.remove(operation)

    assert (
        set(dispatcher.uncompleted_operations())
        == expected_uncompleted_operations
    )


def test_is_ongoing(example_job_shop_instance: JobShopInstance):
    dispatcher = Dispatcher(example_job_shop_instance)

    job_0 = example_job_shop_instance.jobs[0]
    job_1 = example_job_shop_instance.jobs[1]
    job_2 = example_job_shop_instance.jobs[2]

    m0 = 0
    m1 = 1
    m2 = 2

    # Schedule some operations sequentially
    # job_1[0]: duration=1, starts at 0, ends at 1 on machine_1
    dispatcher.dispatch(job_0[0], m0)
    scheduled_op_1 = dispatcher.schedule.schedule[m0][-1]
    assert dispatcher.is_ongoing(scheduled_op_1)

    # dispatch job_0[0] and job_2[0] on machines 1 and 3 respectively
    dispatcher.dispatch(job_1[0], m1)
    scheduled_op_2 = dispatcher.schedule.schedule[m1][-1]
    assert dispatcher.is_ongoing(scheduled_op_2)

    dispatcher.dispatch(job_2[0], m2)
    scheduled_op_3 = dispatcher.schedule.schedule[m2][-1]
    assert dispatcher.is_ongoing(scheduled_op_2)
    assert not dispatcher.is_ongoing(scheduled_op_1)
    assert not dispatcher.is_ongoing(scheduled_op_3)


def test_next_operation(example_job_shop_instance: JobShopInstance):
    """Tests the next_operation method of the Dispatcher."""
    dispatcher = Dispatcher(example_job_shop_instance)

    # Initially, next_operation should return the first operation of each job
    assert dispatcher.next_operation(0) == example_job_shop_instance.jobs[0][0]
    assert dispatcher.next_operation(1) == example_job_shop_instance.jobs[1][0]
    assert dispatcher.next_operation(2) == example_job_shop_instance.jobs[2][0]

    # Dispatch the first operation of job 0
    dispatcher.dispatch(example_job_shop_instance.jobs[0][0], 0)

    # Now, next_operation for job 0 should return the second operation
    assert dispatcher.next_operation(0) == example_job_shop_instance.jobs[0][1]

    # Dispatch all operations of job 1
    dispatcher.dispatch(example_job_shop_instance.jobs[1][0], 1)
    dispatcher.dispatch(example_job_shop_instance.jobs[1][1], 2)
    dispatcher.dispatch(example_job_shop_instance.jobs[1][2], 0)

    # All operations for job 1 are scheduled, so it should raise an error.
    with pytest.raises(
        ValidationError,
        match="No more operations left for job 1 to schedule.",
    ):
        dispatcher.next_operation(1)


def test_subscribe_and_unsubscribe(example_job_shop_instance: JobShopInstance):
    """Tests the subscribe and unsubscribe methods of the Dispatcher."""
    dispatcher = Dispatcher(example_job_shop_instance)

    history_observer = HistoryObserver(dispatcher)
    assert len(dispatcher.subscribers) == 1
    dispatcher.unsubscribe(history_observer)
    assert len(dispatcher.subscribers) == 0


def _setup_time_of_ten(
    dispatcher: Dispatcher, operation: Operation, machine_id: int
) -> int:
    return no_setup_time_calculator(dispatcher, operation, machine_id) + 10


def test_ongoing_excludes_operations_queued_on_a_busy_machine():
    instance = JobShopInstance(
        [
            [Operation(0, 5)],
            [Operation(0, 2)],
            [Operation(1, 5), Operation(1, 1)],
        ]
    )
    dispatcher = Dispatcher(instance)
    first, queued = instance.jobs[0][0], instance.jobs[1][0]
    dispatcher.dispatch(first)
    dispatcher.dispatch(queued)
    running, waiting = dispatcher.schedule.schedule[0]

    # Machine 1 can still start at time zero. Machine 0 has work queued.
    assert dispatcher.current_time() == 0
    assert dispatcher.ongoing_operations() == [running]
    assert not dispatcher.completed_operations()
    assert set(dispatcher.uncompleted_operations()) == {
        first,
        queued,
        *instance.jobs[2],
    }

    # At the boundary the first operation is complete and the next is active.
    dispatcher.dispatch(instance.jobs[2][0])
    assert dispatcher.current_time() == 5
    assert dispatcher.ongoing_operations() == [waiting]
    assert running in dispatcher.completed_operations()
    assert set(dispatcher.uncompleted_operations()) == {
        queued,
        instance.jobs[2][1],
    }


def test_uncompleted_operations_does_not_modify_unscheduled_operations():
    jobs = [
        [Operation(0, 5), Operation(1, 1)],
        [Operation(1, 1), Operation(0, 5)],
    ]
    instance = JobShopInstance(jobs)
    dispatcher = Dispatcher(instance)
    # Runs on machine 0 during [0, 5), so it is still ongoing at time 0
    dispatcher.dispatch(instance.jobs[0][0])

    expected_unscheduled_operations = list(dispatcher.unscheduled_operations())
    uncompleted_operations = dispatcher.uncompleted_operations()
    unscheduled_operations = dispatcher.unscheduled_operations()

    assert unscheduled_operations == expected_unscheduled_operations
    assert not any(
        dispatcher.is_scheduled(operation)
        for operation in unscheduled_operations
    )
    assert unscheduled_operations is not uncompleted_operations
    assert set(uncompleted_operations) == set(unscheduled_operations) | {
        instance.jobs[0][0]
    }


def test_setting_ready_operations_filter_clears_cache(
    example_job_shop_instance: JobShopInstance,
):
    dispatcher = Dispatcher(example_job_shop_instance)
    assert len(dispatcher.available_operations()) == 3

    dispatcher.ready_operations_filter = lambda _, operations: operations[:1]
    assert len(dispatcher.available_operations()) == 1

    dispatcher.ready_operations_filter = None
    assert dispatcher.ready_operations_filter is None
    assert len(dispatcher.available_operations()) == 3


def test_setting_start_time_calculator_clears_cache(
    example_job_shop_instance: JobShopInstance,
):
    dispatcher = Dispatcher(example_job_shop_instance)
    assert dispatcher.current_time() == 0

    dispatcher.start_time_calculator = _setup_time_of_ten
    assert dispatcher.start_time_calculator is _setup_time_of_ten
    assert dispatcher.current_time() == 10


def test_dispatcher_cache_stores_none(
    example_job_shop_instance: JobShopInstance,
):
    class CountingDispatcher(Dispatcher):
        calls = 0

        @_dispatcher_cache
        def returns_none(self) -> None:
            CountingDispatcher.calls += 1

    dispatcher = CountingDispatcher(example_job_shop_instance)
    dispatcher.returns_none()
    dispatcher.returns_none()

    assert CountingDispatcher.calls == 1


def test_singleton_observer_error_message(
    example_job_shop_instance: JobShopInstance,
):
    dispatcher = Dispatcher(example_job_shop_instance)
    HistoryObserver(dispatcher)

    with pytest.raises(ValidationError, match="_is_singleton"):
        HistoryObserver(dispatcher)


def test_resume_empty_and_complete_schedule():
    instance = JobShopInstance(jobs=[[Operation(0, 2)]])
    dispatcher = Dispatcher.from_schedule(Schedule(instance))
    operation = instance.jobs[0][0]
    dispatcher.dispatch(operation)
    resumed = Dispatcher.from_schedule(dispatcher.schedule)
    assert resumed.schedule.is_complete()
    assert resumed.available_operations() == []
    assert resumed.machine_next_available_time == [2]
    dispatcher.schedule.add(ScheduledOperation(operation, 3, 0))
    with pytest.raises(ValidationError):
        Dispatcher.from_schedule(dispatcher.schedule)


def test_resume_partial_schedule():
    instance = JobShopInstance(
        jobs=[
            [Operation(1, 2), Operation([0, 1], 3), Operation(1, 1)],
            [Operation(0, 4)],
        ]
    )
    job, other = instance.jobs
    partial = Schedule(instance)
    partial.add(ScheduledOperation(job[0], start_time=2, machine_id=1))
    partial.add(ScheduledOperation(job[1], start_time=7, machine_id=0))

    dispatcher = Dispatcher.from_schedule(partial)
    assert dispatcher.schedule == partial
    assert dispatcher.job_next_operation_index == [2, 0]
    assert dispatcher.job_next_available_time == [10, 0]
    assert dispatcher.machine_next_available_time == [10, 4]
    dispatcher.dispatch(other[0])
    dispatcher.dispatch(job[2])
    assert dispatcher.schedule.is_complete()
    assert dispatcher.schedule.makespan() == 14
    assert partial.num_scheduled_operations == 2
    assert partial.makespan() == 10


def test_resume_with_filter_and_start_time_calculator():
    instance = JobShopInstance(
        jobs=[[Operation(0, 2), Operation(1, 3)], [Operation(1, 4)]]
    )
    partial = Schedule(instance)
    partial.add(ScheduledOperation(instance.jobs[0][0], 1, 0))

    dispatcher = Dispatcher.from_schedule(
        partial,
        ready_operations_filter=lambda _, operations: operations[:1],
        start_time_calculator=lambda dispatcher, operation, machine_id: (
            no_setup_time_calculator(dispatcher, operation, machine_id) + 10
        ),
    )

    assert dispatcher.schedule == partial
    assert dispatcher.available_operations() == [instance.jobs[0][1]]
    dispatcher.dispatch(instance.jobs[0][1])
    assert dispatcher.schedule.schedule[1][0].start_time == 13


def test_reset_after_resume_clears_the_schedule():
    instance = JobShopInstance(jobs=[[Operation(0, 2), Operation(1, 3)]])
    partial = Schedule(instance)
    partial.add(ScheduledOperation(instance.jobs[0][0], 1, 0))

    dispatcher = Dispatcher.from_schedule(partial)
    observer = HistoryObserver(dispatcher)
    assert observer.history == []

    dispatcher.reset()
    assert dispatcher.schedule.num_scheduled_operations == 0
    assert dispatcher.job_next_operation_index == [0]
    assert partial.num_scheduled_operations == 1


@pytest.mark.parametrize("first, second", [(None, 6), (1, 6), (2, 4)])
def test_resume_rejects_invalid_job_prefix(first, second):
    instance = JobShopInstance(
        jobs=[[Operation(0, 3, release_date=2), Operation(1, 1)]]
    )
    job = instance.jobs[0]
    partial = Schedule(instance)
    if first is not None:
        partial.add(ScheduledOperation(job[0], first, 0))
    partial.add(ScheduledOperation(job[1], second, 1))
    with pytest.raises(ValidationError):
        Dispatcher.from_schedule(partial)


if __name__ == "__main__":
    pytest.main(["-vv", "tests/dispatching/test_dispatcher.py"])
