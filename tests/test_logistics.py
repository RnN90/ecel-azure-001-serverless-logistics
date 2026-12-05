import json
from dataclasses import replace
from pathlib import Path

import pytest

from logistics import (
    PROJECTION,
    ProjectionBlocked,
    ReceiptConflict,
    StoreError,
    envelope,
    parse_event,
    parse_message,
    project,
)

FIXTURES = Path(__file__).parents[1] / "contracts/v1"
CREATED, IN_TRANSIT, DELIVERED = [
    parse_event((FIXTURES / name).read_bytes())
    for name in ("example.json", "in-transit.json", "delivered.json")
]


class Database:
    """Emula batch atômico e ETag sem depender de SDK ou Azure."""

    def __init__(self):
        self.documents = {}
        self.commit_then_raise = False
        self.etag = 0

    def read(self, key, item):
        return self.documents.get((key, item))

    def write(self, key, operations):
        working = dict(self.documents)
        for action, args, options in operations:
            document = args[-1]
            address = (key, document["id"])
            old = working.get(address)
            assert document["shipment_id"] == key
            if action == "create" and old is not None:
                raise StoreError(409)
            if action == "replace" and (
                old is None or old["_etag"] != options["if_match_etag"]
            ):
                raise StoreError(412)
            self.etag += 1
            working[address] = document | {"_etag": str(self.etag)}
        self.documents = working
        if self.commit_then_raise:
            raise StoreError(None)


def to_wire(doc):
    return json.dumps(doc).encode()


@pytest.mark.parametrize(
    "raw",
    [
        b'{"event_id": "a", "event_id": "b"}',
        b'{"bad":"\xff"}',
        b" " * 4097,
        b"[]",
    ],
)
def test_raw_contract_rejects_invalid_transport(raw):
    with pytest.raises(ValueError):
        parse_event(raw)


@pytest.mark.parametrize(
    "key,wrong",
    [
        ("id", "other"),
        ("time", "2026-01-01T00:00:00Z"),
        ("source", "other"),
        ("type", "other"),
        ("specversion", "0.3"),
        ("data_base64", "eA=="),
    ],
)
def test_message_rejects_mismatched_envelope(key, wrong):
    with pytest.raises(ValueError):
        parse_message(to_wire(envelope(CREATED) | {key: wrong}))


def test_message_round_trip_and_utc_offset():
    cloud = envelope(CREATED)
    assert parse_message(to_wire(cloud)) == CREATED
    assert (
        parse_message(
            to_wire(cloud | {"time": CREATED.occurred_at[:-1] + ".000+00:00"})
        )
        == CREATED
    )


def test_order_gaps_do_not_create_receipts():
    db = Database()
    for event in (DELIVERED, IN_TRANSIT):
        with pytest.raises(ProjectionBlocked):
            project(db, event)
    assert db.documents == {}
    for event in (CREATED, IN_TRANSIT, DELIVERED):
        assert project(db, event) == "applied"
    assert db.read(CREATED.shipment_id, PROJECTION)["status"] == "DELIVERED"


def test_receipt_replay_and_conflicting_content():
    db = Database()
    project(db, CREATED)
    project(db, IN_TRANSIT)
    snapshot = dict(db.documents)
    assert project(db, CREATED) == "duplicate"
    with pytest.raises(ReceiptConflict):
        project(db, replace(CREATED, correlation_id="other"))
    assert db.documents == snapshot


def test_same_id_is_independent_across_shipments():
    db = Database()
    assert project(db, CREATED) == "applied"
    assert project(db, replace(CREATED, shipment_id="another-shipment")) == "applied"


def test_timeout_after_commit_requires_matching_receipt():
    db = Database()
    db.commit_then_raise = True
    assert project(db, CREATED) == "duplicate"
    assert db.read(CREATED.shipment_id, PROJECTION)["sequence"] == 1


def test_etag_race_does_not_overwrite_concurrent_projection():
    class Race(Database):
        def write(self, key, operations):
            if operations[-1][0] == "replace" and not self.raced:
                self.raced = True
                super().write(
                    key,
                    [
                        (
                            "replace",
                            (PROJECTION, self.read(key, PROJECTION)),
                            operations[-1][2],
                        ),
                    ],
                )
            super().write(key, operations)

    db = Race()
    db.raced = False
    project(db, CREATED)
    assert project(db, IN_TRANSIT) == "applied"
    assert db.raced
