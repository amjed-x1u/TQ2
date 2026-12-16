"""History store: earlier payments only, hashed identifiers, correct 1-hour and 24-hour windows."""
import sqlite3

from qtrust.history import HistoryStore

T0 = 1767225600 + 10 * 3600


def test_identifiers_are_hashed_in_storage(tmp_path):
    path = str(tmp_path / "h.sqlite")
    store = HistoryStore(path, salt="s")
    store.commit("PAYER-SECRET-7", "MER-SECRET-9", "PHONE-SECRET-3", T0, 500.0, 300.0)
    store.commit("PAYER-SECRET-7", "MER-SECRET-9", "PHONE-SECRET-3", T0 + 60, 700.0, 300.0)
    db = sqlite3.connect(path)
    dump = "\n".join(str(r) for table in ("payments", "devices") for r in db.execute(f"SELECT * FROM {table}"))
    db.close()
    assert "SECRET" not in dump
    assert "500.0" in dump  # amounts and times are kept, next to the hash


def test_counts_only_earlier_payments():
    store = HistoryStore(":memory:")
    store.commit("P1", "R1", "d", T0, 100.0, 10.0)
    assert store.payer_state("P1", T0 - 1)["prev_count"] == 0
    assert store.payer_state("P1", T0 + 1)["prev_count"] == 1


def test_one_hour_and_24_hour_windows():
    store = HistoryStore(":memory:")
    store.commit("P1", "R1", "d", T0 - 2 * 3600, 100.0, 10.0)      # two hours ago
    store.commit("P1", "R1", "d", T0 - 30 * 60, 100.0, 10.0)       # 30 minutes ago
    state = store.payer_state("P1", T0)
    assert state["count_1h"] == 1
    assert state["count_24h"] == 2
    assert state["prev_count"] == 2


def test_device_first_sight_is_fixed_then_ages():
    store = HistoryStore(":memory:")
    assert store.device_first("P1", "phone") is None
    store.commit("P1", "R1", "phone", T0, 100.0, 42.0)
    assert store.device_first("P1", "phone") == (T0, 42.0)
    store.commit("P1", "R1", "phone", T0 + 100, 100.0, 999.0)     # later report does not overwrite the first
    assert store.device_first("P1", "phone") == (T0, 42.0)


def test_pair_first_time_flag():
    store = HistoryStore(":memory:")
    assert store.pair_seen("P1", "R1") is False
    store.commit("P1", "R1", "d", T0, 100.0, 10.0)
    assert store.pair_seen("P1", "R1") is True
    assert store.pair_seen("P1", "R2") is False


def test_receiver_new_payers_counts_first_time_pairs_in_24h():
    store = HistoryStore(":memory:")
    store.commit("A", "SHOP", "d", T0, 100.0, 10.0)   # first pair with SHOP
    store.commit("A", "SHOP", "d", T0 + 60, 100.0, 10.0)  # repeat: not a new payer
    store.commit("B", "SHOP", "d", T0 + 120, 100.0, 10.0)  # new payer
    rs = store.receiver_state("SHOP", T0 + 200)
    assert rs["prev_count"] == 3
    assert rs["new_payers_24h"] == 2


def test_reset_clears_everything():
    store = HistoryStore(":memory:")
    store.commit("P1", "R1", "d", T0, 100.0, 10.0)
    store.reset()
    assert store.counts() == {"payments": 0, "devices": 0}
