"""Unit: the REST client against a fake session — no network, no DB."""

import json

from django.test import SimpleTestCase

from services.warehouse import bigquery
from services.warehouse.bigquery import Client, WarehouseError


class FakeResponse:
    def __init__(self, body, status=200):
        self.body = body
        self.status_code = status
        self.text = json.dumps(body)

    def json(self):
        return self.body


class FakeSession:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.responses.pop(0)


def done(rows, fields=("a", "b"), token=None):
    body = {
        "jobReference": {"jobId": "j1"},
        "jobComplete": True,
        "schema": {"fields": [{"name": f} for f in fields]},
        "rows": [{"f": [{"v": v} for v in row]} for row in rows],
    }
    if token:
        body["pageToken"] = token
    return FakeResponse(body)


class QueryTests(SimpleTestCase):
    def client_with(self, *responses):
        session = FakeSession(*responses)
        return Client(session=session, project="p", location="asia-south1"), session

    def test_rows_come_back_as_dicts(self):
        client, _ = self.client_with(done([["1", "x"], ["2", None]]))
        self.assertEqual(client.query("SELECT 1"), [{"a": "1", "b": "x"}, {"a": "2", "b": None}])

    def test_parameters_are_named_never_formatted(self):
        client, session = self.client_with(done([]))
        client.query("SELECT @org", {"org": 7, "name": "x"})
        body = session.calls[0][2]["json"]
        self.assertEqual(body["parameterMode"], "NAMED")
        self.assertEqual(
            body["queryParameters"][0],
            {"name": "org", "parameterType": {"type": "INT64"}, "parameterValue": {"value": "7"}},
        )
        self.assertEqual(body["queryParameters"][1]["parameterType"]["type"], "STRING")
        self.assertEqual(body["location"], "asia-south1")

    def test_waits_for_an_unfinished_job_then_reads_every_page(self):
        client, session = self.client_with(
            FakeResponse({"jobReference": {"jobId": "j1"}, "jobComplete": False}),
            done([["1", "x"]], token="t2"),
            done([["2", "y"]]),
        )
        self.assertEqual([r["a"] for r in client.query("SELECT 1")], ["1", "2"])
        self.assertEqual(session.calls[1][0], "GET")
        self.assertEqual(session.calls[2][2]["params"]["pageToken"], "t2")

    def test_an_error_names_bigquerys_message(self):
        client, _ = self.client_with(FakeResponse({"error": {"message": "Not found: x"}}, 404))
        with self.assertRaisesMessage(WarehouseError, "404: Not found: x"):
            client.query("SELECT 1")


class ReplaceTableTests(SimpleTestCase):
    def setUp(self):
        self._sleep = bigquery.time.sleep
        bigquery.time.sleep = lambda s: None

    def tearDown(self):
        bigquery.time.sleep = self._sleep

    def test_loads_ndjson_with_write_truncate_and_waits_for_done(self):
        session = FakeSession(
            FakeResponse({"jobReference": {"jobId": "L"}, "status": {"state": "RUNNING"}}),
            FakeResponse({"jobReference": {"jobId": "L"}, "status": {"state": "DONE"}}),
        )
        client = Client(session=session, project="p", location="asia-south1")
        client.replace_table("ds", "customers", [("id", "INT64")], [{"id": 1}, {"id": 2}])

        method, url, kwargs = session.calls[0]
        self.assertEqual(kwargs["params"], {"uploadType": "multipart"})
        body = kwargs["data"].decode()
        self.assertIn('"writeDisposition": "WRITE_TRUNCATE"', body)
        self.assertIn('"tableId": "customers"', body)
        self.assertIn('{"id": 1}\n{"id": 2}', body)
        self.assertEqual(session.calls[1][0], "GET")

    def test_appends_into_a_table_partitioned_by_its_day(self):
        session = FakeSession(
            FakeResponse({"jobReference": {"jobId": "L"}, "status": {"state": "DONE"}})
        )
        client = Client(session=session, project="p", location="asia-south1")
        client.append_rows(
            "ds", "daily_health", [("day", "DATE")], [{"day": "2026-11-29"}], partition="day"
        )
        body = session.calls[0][2]["data"].decode()
        self.assertIn('"writeDisposition": "WRITE_APPEND"', body)
        self.assertIn('"timePartitioning": {"type": "DAY", "field": "day"}', body)

    def test_an_append_with_no_partition_names_none(self):
        session = FakeSession(
            FakeResponse({"jobReference": {"jobId": "L"}, "status": {"state": "DONE"}})
        )
        client = Client(session=session, project="p", location="asia-south1")
        client.append_rows("ds", "model_calls", [("id", "INT64")], [{"id": 3}])
        self.assertNotIn("timePartitioning", session.calls[0][2]["data"].decode())

    def test_a_failed_load_raises(self):
        session = FakeSession(
            FakeResponse(
                {
                    "jobReference": {"jobId": "L"},
                    "status": {"state": "DONE", "errorResult": {"message": "bad row"}},
                }
            )
        )
        client = Client(session=session, project="p", location="asia-south1")
        with self.assertRaisesMessage(WarehouseError, "load t: bad row"):
            client.replace_table("ds", "t", [("id", "INT64")], [{"id": 1}])
