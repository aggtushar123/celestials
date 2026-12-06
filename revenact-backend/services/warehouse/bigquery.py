"""The two BigQuery calls this app makes, over plain REST.

No `google-cloud-bigquery`: the warehouse needs exactly "run this SQL" and
"replace this table with these rows", and `google-auth` (already here through
django-storages) gives an authorised session for both. Credentials are the
runtime's own (Cloud Run's service account); no key exists anywhere.
"""

import json
import time
import uuid

from django.conf import settings

API = "https://bigquery.googleapis.com/bigquery/v2"
UPLOAD = "https://bigquery.googleapis.com/upload/bigquery/v2"
#: How long one call waits for a job before polling again, and in total.
POLL_MS = 10_000
DEADLINE_SECONDS = 900


class WarehouseError(Exception):
    """BigQuery refused a job, or it did not finish in time."""


class Client:
    def __init__(self, session=None, project=None, location=None):
        self.project = project or settings.GOOGLE_CLOUD_PROJECT
        self.location = location or settings.WAREHOUSE_LOCATION
        if session is None:
            import google.auth
            from google.auth.transport.requests import AuthorizedSession

            credentials, _ = google.auth.default(
                scopes=["https://www.googleapis.com/auth/bigquery"]
            )
            session = AuthorizedSession(credentials)
        self.session = session

    # --- SQL ---------------------------------------------------------------

    def query(self, sql, params=None):
        """Run one statement; returns its rows as dicts of strings (or None).

        `params` are named (`@org`) INT64/STRING parameters, never formatted
        into the SQL."""

        body = {
            "query": sql,
            "useLegacySql": False,
            "location": self.location,
            "timeoutMs": POLL_MS,
        }
        if params:
            body["parameterMode"] = "NAMED"
            body["queryParameters"] = [_param(k, v) for k, v in params.items()]
        result = self._call("POST", f"{API}/projects/{self.project}/queries", json=body)
        job_id = result["jobReference"]["jobId"]
        deadline = time.monotonic() + DEADLINE_SECONDS
        rows = []
        while True:
            if result.get("jobComplete"):
                fields = [f["name"] for f in result.get("schema", {}).get("fields", [])]
                rows += [
                    dict(zip(fields, (cell["v"] for cell in row["f"]), strict=True))
                    for row in result.get("rows", [])
                ]
                token = result.get("pageToken")
                if not token:
                    return rows
                page = {"pageToken": token}
            else:
                if time.monotonic() > deadline:
                    raise WarehouseError(f"query {job_id} did not finish in time")
                page = {}
            result = self._call(
                "GET",
                f"{API}/projects/{self.project}/queries/{job_id}",
                params={"location": self.location, "timeoutMs": POLL_MS, **page},
            )

    # --- Load ----------------------------------------------------------------

    def replace_table(self, dataset, table, schema, rows):
        """Replace `dataset.table` with `rows` in one load job.

        WRITE_TRUNCATE, so the table is always exactly what the database held
        at export time, and a row deleted there is gone here too."""
        self._load(dataset, table, schema, rows, write="WRITE_TRUNCATE")

    def append_rows(self, dataset, table, schema, rows, *, partition=None):
        """Add `rows` to `dataset.table` in one load job (WRITE_APPEND).
        `partition` names the DATE column a table made here is partitioned
        by; for a table that exists it must be the one it already has."""
        self._load(dataset, table, schema, rows, write="WRITE_APPEND", partition=partition)

    def _load(self, dataset, table, schema, rows, *, write, partition=None):
        config = {
            "jobReference": {
                "jobId": f"load_{table}_{uuid.uuid4().hex}",
                "location": self.location,
            },
            "configuration": {
                "load": {
                    "destinationTable": {
                        "projectId": self.project,
                        "datasetId": dataset,
                        "tableId": table,
                    },
                    "sourceFormat": "NEWLINE_DELIMITED_JSON",
                    "writeDisposition": write,
                    "createDisposition": "CREATE_IF_NEEDED",
                    "schema": {"fields": [{"name": n, "type": t} for n, t in schema]},
                }
            },
        }
        if partition:
            config["configuration"]["load"]["timePartitioning"] = {
                "type": "DAY",
                "field": partition,
            }
        data = "\n".join(json.dumps(row, default=str) for row in rows).encode()
        boundary = uuid.uuid4().hex
        body = (
            (
                f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
                f"{json.dumps(config)}\r\n--{boundary}\r\n"
                "Content-Type: application/octet-stream\r\n\r\n"
            ).encode()
            + data
            + f"\r\n--{boundary}--\r\n".encode()
        )
        job = self._call(
            "POST",
            f"{UPLOAD}/projects/{self.project}/jobs",
            params={"uploadType": "multipart"},
            data=body,
            headers={"Content-Type": f"multipart/related; boundary={boundary}"},
        )
        job_id = job["jobReference"]["jobId"]
        deadline = time.monotonic() + DEADLINE_SECONDS
        while job["status"]["state"] != "DONE":
            if time.monotonic() > deadline:
                raise WarehouseError(f"load {job_id} did not finish in time")
            time.sleep(2)
            job = self._call(
                "GET",
                f"{API}/projects/{self.project}/jobs/{job_id}",
                params={"location": self.location},
            )
        if error := job["status"].get("errorResult"):
            raise WarehouseError(f"load {table}: {error.get('message')}")

    # --- Plumbing ------------------------------------------------------------

    def _call(self, method, url, **kwargs):
        response = self.session.request(method, url, timeout=60, **kwargs)
        if response.status_code >= 400:
            try:
                message = response.json()["error"]["message"]
            except (ValueError, KeyError, TypeError):
                message = response.text[:500]
            raise WarehouseError(f"{response.status_code}: {message}")
        return response.json()


def _param(name, value):
    kind = "INT64" if isinstance(value, int) else "STRING"
    return {
        "name": name,
        "parameterType": {"type": kind},
        "parameterValue": {"value": str(value)},
    }
