"""PostgreSQL regression fixture. Set SAAS_SAMPLES=30 to run the timing benchmark."""

import os
from statistics import median, quantiles
from time import perf_counter
from unittest.mock import patch

from django.db import connection, transaction
from django.test import TestCase, override_settings

from . import tests as fixtures
from .api import run_status
from .providers import SimulatedApolloIntake, SimulatedTheirStack
from .services import drain, enqueue


@override_settings(SAAS_MODE="simulation", SAAS_SCHEDULE=False)
class AcquisitionBenchmark(TestCase):
    def test_fresh_and_saved(self):
        fixtures.offline(self)
        for offer in (fixtures.Offer.FIT, fixtures.Offer.PREBUILT):
            fixtures.Campaign.objects.get_or_create(built_in_offer=offer, defaults={"name": offer.label})
            slug, misses = ("salesforce", 2) if offer == "fit" else ("monday", 1)
            for i in range(25):
                fixtures.fixture(f"{offer}-{i:02}", offers=(offer,), technology=(slug,) if i >= misses else [])
        samples = int(os.environ.get("SAAS_SAMPLES", "1"))
        times = {"fresh": [], "saved": []}
        for i in range(samples + int(samples > 1)):
            with transaction.atomic():
                for name, sql_limit, http_limit in [("fresh", 389, 20), ("saved", 339, 17)]:
                    sql = []

                    def measure(execute, statement, params, many, context):
                        sql.append(statement.split()[0])
                        return execute(statement, params, many, context)

                    apollo = SimulatedApolloIntake()
                    at = fixtures.AT
                    with (
                        connection.execute_wrapper(measure),
                        patch.object(apollo, "search", wraps=apollo.search) as search,
                    ):
                        start = perf_counter()
                        run = enqueue(at, manual=True)
                        drain(at, adapters=(apollo, SimulatedTheirStack()), clock=lambda: at)
                        run.refresh_from_db()
                        duration = perf_counter() - start
                    self.assertEqual(search.call_count, 2 if name == "fresh" else 0)
                    self.assertEqual(run.state, "complete")
                    self.assertFalse(run.candidates.exclude(sync_state="confirmed").exists())
                    with self.assertNumQueries(2):
                        status = run_status(at)
                    self.assertEqual([o["qualified"] for o in status["offers"]], [10, 10])
                    requests = sum(status["requests"].values())
                    self.assertLessEqual(requests, http_limit)
                    self.assertLessEqual(len(sql), sql_limit)
                    if i or samples == 1:
                        times[name].append(duration)
                    if i == samples - 1 and samples > 1:
                        print(name, "SQL", len(sql), "requests", requests, "credits", status["credits"])
                transaction.set_rollback(True)
        if samples > 1:
            for name, values in times.items():
                print(name, "median", median(values), "p95", quantiles(values, n=20, method="inclusive")[18])
