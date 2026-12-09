from hashlib import sha256

from django.db import transaction

from .models import SimulatedApolloWrite


class UncertainWrite(Exception):
    pass


class SimulatedApollo:
    """Independent, durable provider state. This adapter cannot make network calls."""

    def __init__(self, delayed_keys=(), coverage=("sends", "replies", "enrollments", "tasks", "contacts")):
        self.delayed_keys = set(delayed_keys)
        self.coverage = set(coverage)

    def list_tasks(self):
        from .crm.models import ApolloTask
        return ApolloTask.objects.all().iterator()

    def perform(self, action):
        delayed = action.key in self.delayed_keys
        with transaction.atomic():
            if action.operation in {"enroll", "create_task"}:
                remote_id = f"sim-{sha256(action.key.encode()).hexdigest()[:24]}"
                status = "active"
            elif action.operation == "update_contact":
                from .crm.models import ApolloContactSnapshot
                from .crm.apollo import PREVIEW_FIELD

                remote_id = action.payload["contact_id"]
                remote = ApolloContactSnapshot.objects.select_for_update().get(remote_id=remote_id)
                remote.fields = remote.fields | {PREVIEW_FIELD: action.payload["text"]}
                remote.save(update_fields=["fields"])
                status = "updated"
            else:
                target = action.work if action.work_id else action.enrollment
                binding = action.payload.get("dialer_binding")
                remote_id = binding["task_id"] if binding else target.remote_id
                if binding and (binding["tenant"] != "simulation" or not remote_id.startswith("sim-")
                                or remote_id != target.remote_id):
                    raise UncertainWrite(action.key)
                status = {"stop": "stopped", "skip": "skipped", "complete": "completed"}[action.operation]
                from .crm.models import ApolloTask

                imported = ApolloTask.objects.select_for_update().filter(remote_id=remote_id).first() if action.work_id else None
                if imported:
                    if imported.state == "deleted":
                        status = "deleted"
                    else:
                        imported.state = status
                        imported.save(update_fields=["state"])
                else:
                    remote = SimulatedApolloWrite.objects.select_for_update().filter(
                        remote_id=remote_id, operation__in=["enroll", "create_task"],
                    ).first()
                    if not remote:
                        raise UncertainWrite(action.key)
                    remote.status = status
                    remote.save(update_fields=["status"])
            result = SimulatedApolloWrite.objects.create(
                operation_key=action.key, operation=action.operation, remote_id=remote_id, visible=not delayed,
                status=status,
            )
        if delayed:
            raise UncertainWrite(action.key)
        return result

    def lookup(self, action):
        return SimulatedApolloWrite.objects.filter(operation_key=action.key, visible=True).first()
