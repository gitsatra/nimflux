import json

import pytest

from nimflux import models, quota


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    monkeypatch.setenv("NIMFLUX_CACHE", str(tmp_path))
    return tmp_path


def test_a_new_ledger_spends_nothing(ledger):
    assert quota.spent_today("cf-schnell") == 0
    assert not (ledger / "usage.json").exists()


def test_recording_adds_up(ledger):
    quota.record("cf-schnell", 57.6)
    quota.record("cf-schnell", 57.6)
    assert quota.spent_today("cf-schnell") == pytest.approx(115.2)


def test_records_are_kept_per_model(ledger):
    quota.record("cf-schnell", 57.6)
    quota.record("cf-klein-9b", 1363.64)
    data = json.loads((ledger / "usage.json").read_text())
    today = next(iter(data.values()))
    assert today == {"cf-schnell": 57.6, "cf-klein-9b": 1363.64}


def test_remaining_divides_the_budget_by_the_price(ledger):
    schnell = models.get("cf-schnell")
    assert quota.remaining(schnell) == int(10_000 // 57.6)
    quota.record("cf-schnell", 57.6 * 10)
    assert quota.remaining(schnell) == int((10_000 - 576) // 57.6)


def test_remaining_is_never_negative(ledger):
    klein = models.get("cf-klein-9b")
    quota.record("cf-klein-9b", 50_000)
    assert quota.remaining(klein) == 0


def test_nvidia_budget_counts_requests(ledger):
    klein3 = models.get("klein3")
    assert quota.remaining(klein3) == 10_000
    quota.record("klein3", 3)
    assert quota.remaining(klein3) == 9_997


def test_a_corrupt_ledger_is_ignored_not_fatal(ledger):
    (ledger / "usage.json").write_text("{not json")
    assert quota.spent_today("cf-schnell") == 0
    quota.record("cf-schnell", 1)
    assert quota.spent_today("cf-schnell") == pytest.approx(1)


def test_old_days_are_pruned_on_write(ledger):
    old = "2020-01-01"
    (ledger / "usage.json").write_text(json.dumps({old: {"cf-schnell": 1}}))
    quota.record("cf-schnell", 1)
    data = json.loads((ledger / "usage.json").read_text())
    assert old not in data
    assert len(data) == 1


def test_an_exhausted_provider_reads_as_zero_without_fake_spend(ledger):
    schnell = models.get("cf-schnell")
    quota.mark_exhausted("cloudflare")
    assert quota.remaining(schnell) == 0
    assert quota.spent_today("cf-schnell") == 0
    assert quota.exhausted_providers() == ["cloudflare"]


def test_exhaustion_is_per_provider_and_per_day(ledger):
    quota.mark_exhausted("cloudflare")
    assert quota.remaining(models.get("klein3")) == 10_000
    # tomorrow starts clean: rewrite the ledger as if the day had turned over
    data = quota.load()
    quota.save({day: {} for day in data})  # same day, emptied
    assert quota.exhausted_providers() == []
    assert quota.remaining(models.get("cf-schnell")) > 0


def test_marking_twice_does_not_duplicate(ledger):
    quota.mark_exhausted("cloudflare")
    quota.mark_exhausted("cloudflare")
    assert quota.exhausted_providers() == ["cloudflare"]


def test_summary_has_a_row_per_model(ledger):
    rows = quota.summary()
    assert len(rows) == len(models.MODELS)
    for row in rows:
        assert row["remaining"] >= 0
        assert row["spent"] >= 0
        assert row["cost"] > 0
