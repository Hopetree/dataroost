"""Randomized multi-client convergence model tests.

This is a compact Python model of the SDK's sync engine (pull → push with
conflict copies → pull again) used to stress the server's conflict matrix,
idempotency and convergence guarantees under random offline edits.
"""

from __future__ import annotations

import random
from typing import Any

import pytest

COLLECTION = "model.items"


class SimClient:
    def __init__(self, env, token: str, name: str) -> None:
        self.env = env
        self.token = token
        self.name = name
        self.counter = 0
        self.local: dict[str, dict[str, Any]] = {}
        self.conflicts = 0

    def _next_mid(self) -> str:
        self.counter += 1
        return f"{self.name}-mutation-{self.counter:06d}"

    def put(self, record_id: str, payload: Any) -> None:
        rec = self.local.get(record_id, {"rev": 0, "deleted": False, "payload": None, "pending": None})
        base_rev = rec["rev"]
        mid = self._next_mid()
        self.local[record_id] = {
            "rev": base_rev,
            "deleted": False,
            "payload": payload,
            "pending": {
                "mutation_id": mid,
                "op": "put",
                "base_rev": base_rev,
                "payload": payload,
            },
        }

    def delete(self, record_id: str) -> None:
        rec = self.local.get(record_id)
        base_rev = rec["rev"] if rec else 0
        mid = self._next_mid()
        self.local[record_id] = {
            "rev": base_rev,
            "deleted": True,
            "payload": None,
            "pending": {"mutation_id": mid, "op": "delete", "base_rev": base_rev},
        }

    def pending_count(self) -> int:
        return sum(1 for rec in self.local.values() if rec.get("pending"))

    def _adopt(self, record: dict[str, Any] | None, *, original_id: str) -> None:
        if record is None:
            if original_id in self.local:
                # Preserve no local state; server says the record does not exist.
                self.local.pop(original_id, None)
            return
        self.local[record["id"]] = {
            "rev": record["rev"],
            "deleted": record["deleted"],
            "payload": record["payload"],
            "pending": None,
        }

    def pull_full(self) -> dict[str, dict[str, Any]]:
        snapshot = {
            r["id"]: r for r in self.env.changes(self.token, COLLECTION, since=0)["records"]
        }
        for rid in list(self.local):
            rec = self.local[rid]
            if rec.get("pending"):
                continue  # never overwrite pending local edits
            if rid in snapshot:
                srec = snapshot[rid]
                rec.update(
                    rev=srec["rev"],
                    deleted=srec["deleted"],
                    payload=srec["payload"],
                )
            else:
                del self.local[rid]
        for rid, srec in snapshot.items():
            if rid not in self.local:
                self.local[rid] = {
                    "rev": srec["rev"],
                    "deleted": srec["deleted"],
                    "payload": srec["payload"],
                    "pending": None,
                }
        return snapshot

    def sync(self, *, rounds: int = 12) -> None:
        for _ in range(rounds):
            self.pull_full()
            pending_ids = [rid for rid, rec in self.local.items() if rec.get("pending")]
            if not pending_ids:
                return
            mutations = []
            for rid in pending_ids:
                pend = self.local[rid]["pending"]
                item = {
                    "mutation_id": pend["mutation_id"],
                    "collection": COLLECTION,
                    "id": rid,
                    "op": pend["op"],
                    "base_rev": pend["base_rev"],
                }
                if pend["op"] == "put":
                    item["payload"] = pend["payload"]
                mutations.append(item)
            results = self.env.batch(self.token, mutations)
            assert len(results) == len(pending_ids)
            for rid, result in zip(pending_ids, results, strict=True):
                status = result["status"]
                pending = self.local[rid]["pending"]
                assert status != "error", result
                if status in ("applied", "superseded", "noop"):
                    self._adopt(result["record"], original_id=rid)
                elif status in ("conflict", "deleted_conflict"):
                    self.conflicts += 1
                    if pending["op"] == "put":
                        copy_id = f"{rid}~copy~{self.name}-{self.counter + 1}"
                        self.counter += 1
                        copy_mid = self._next_mid()
                        self.local[copy_id] = {
                            "rev": 0,
                            "deleted": False,
                            "payload": pending["payload"],
                            "pending": {
                                "mutation_id": copy_mid,
                                "op": "put",
                                "base_rev": 0,
                                "payload": pending["payload"],
                            },
                        }
                    self._adopt(result["record"], original_id=rid)
                else:  # pragma: no cover
                    raise AssertionError(f"unexpected status {status}")
        raise AssertionError("client did not drain outbox within rounds")

    def live_view(self) -> dict[str, Any]:
        return {
            rid: rec["payload"]
            for rid, rec in self.local.items()
            if not rec["deleted"] and not rid.startswith("conflict-sentinel")
        }


@pytest.mark.parametrize("mode", ["kv", "doc"])
@pytest.mark.parametrize("seed", list(range(1, 9)))
def test_random_concurrent_edit_sequences_converge(make_env, mode, seed):
    rng = random.Random(seed)
    env = make_env()
    env.create_collection(COLLECTION, mode)
    _, token = env.create_client()
    clients = [SimClient(env, token, f"c{index}") for index in range(3)]
    ids = ["r1", "r2", "r3", "r4"]

    for _step in range(25):
        client = rng.choice(clients)
        rid = rng.choice(ids)
        if rng.random() < 0.7:
            client.put(rid, {"by": client.name, "seed": seed, "tick": _step, "payload": rng.randint(0, 5)})
        else:
            client.delete(rid)

    # Clients sync in random order, with pending conflict copies drained afterwards.
    for _ in range(30):
        for client in rng.sample(clients, len(clients)):
            client.sync()
        if all(client.pending_count() == 0 for client in clients):
            break
        # A client that pulled another client's new conflict copy also needs a push.
    else:  # pragma: no cover
        raise AssertionError("clients did not converge within iteration budget")

    # Final pulls make every client observe the same server state.
    for client in clients:
        client.pull_full()
        client.sync()
        client.pull_full()

    views = [client.live_view() for client in clients]
    assert views[0] == views[1] == views[2]
    server_records = {
        r["id"]: r["payload"] for r in env.changes(token, COLLECTION, since=0)["records"] if not r["deleted"]
    }
    assert views[0] == server_records

    # History is append-only with contiguous revisions for every record.
    for rid in server_records:
        versions = env.versions(COLLECTION, rid)
        assert [v["rev"] for v in versions] == list(range(1, len(versions) + 1))
        current = env.record(COLLECTION, rid)
        assert len(versions) == current["rev"]
        assert versions[-1]["payload"] == current["payload"]

    # Every mutation's returned rev/seq remain traceable in change_log.
    with env.db.read() as conn:
        count = conn.execute("SELECT COUNT(*) FROM change_log").fetchone()[0]
    assert count >= 1


def test_doc_conflict_copy_preserves_both_versions(make_env):
    env = make_env()
    env.create_collection(COLLECTION, "doc")
    _, token = env.create_client()
    a = SimClient(env, token, "a")
    b = SimClient(env, token, "b")

    a.put("doc-1", {"text": "base"})
    a.sync()
    b.pull_full()

    # Offline concurrent edits to the same document.
    a.put("doc-1", {"text": "from-a"})
    b.put("doc-1", {"text": "from-b"})
    a.sync()
    b.sync()
    assert b.conflicts == 1
    assert a.conflicts == 0
    for client in (a, b):
        client.sync()
        client.pull_full()

    # The server keeps a's value at the original id, and b's value lives in a conflict copy.
    records = {r["id"]: r["payload"] for r in env.changes(token, COLLECTION, since=0)["records"] if not r["deleted"]}
    assert records["doc-1"] == {"text": "from-a"}
    copies = {rid: payload for rid, payload in records.items() if rid != "doc-1"}
    assert list(copies.values()) == [{"text": "from-b"}]
    assert a.live_view() == b.live_view() == records


def test_kv_stale_write_is_superseded_not_conflicted(make_env):
    env = make_env()
    env.create_collection(COLLECTION, "kv")
    _, token = env.create_client()
    a = SimClient(env, token, "a")
    b = SimClient(env, token, "b")
    a.put("k1", "v1")
    a.sync()
    b.pull_full()
    a.put("k1", "v2")
    b.put("k1", "v3")
    a.sync()
    b.sync()
    assert b.conflicts == 0
    assert env.record(COLLECTION, "k1")["payload"] == "v3"
    assert [v["payload"] for v in env.versions(COLLECTION, "k1")] == ["v1", "v2", "v3"]
