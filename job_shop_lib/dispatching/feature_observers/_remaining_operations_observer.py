"""Home of the `RemainingOperationsObserver` class."""

from job_shop_lib import ScheduledOperation
from job_shop_lib.dispatching.feature_observers import (
    FeatureObserver,
    FeatureType,
)


class RemainingOperationsObserver(FeatureObserver):
    """Adds a feature indicating the number of remaining operations for each
    job and machine.

    It does not support :meth:`FeatureType.OPERATIONS`.
    """

    _supported_feature_types = [FeatureType.MACHINES, FeatureType.JOBS]

    def initialize_features(self):
        for operation in self.dispatcher.unscheduled_operations():
            if FeatureType.JOBS in self.features:
                self.features[FeatureType.JOBS][operation.job_id, 0] += 1
            if FeatureType.MACHINES in self.features:
                self.features[FeatureType.MACHINES][operation.machines, 0] += 1

    def update(self, scheduled_operation: ScheduledOperation):
        if FeatureType.JOBS in self.features:
            job_id = scheduled_operation.job_id
            self.features[FeatureType.JOBS][job_id, 0] -= 1
        if FeatureType.MACHINES in self.features:
            for machine_id in scheduled_operation.operation.machines:
                self.features[FeatureType.MACHINES][machine_id, 0] -= 1
