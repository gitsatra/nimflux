import pytest

from nimflux import models


def test_default_model_exists_and_is_nvidia():
    m = models.get(models.DEFAULT_MODEL)
    assert m.provider == "nvidia"
    assert m.takes_size


def test_unknown_model_lists_the_keys():
    with pytest.raises(KeyError) as exc:
        models.get("dall-e")
    message = str(exc.value)
    for key in models.MODELS:
        assert key in message


def test_every_cloudflare_model_costs_something():
    for m in models.MODELS.values():
        if m.provider == "cloudflare":
            assert models.image_cost(m) > 0, m.key


def test_schnell_matches_the_published_rate():
    # 4.80 per 512x512 tile + 9.60 per step, 1024x1024 at 4 steps.
    assert models.image_cost(models.get("cf-schnell"), 1024, 1024, 4) == pytest.approx(57.6)


def test_tiles_round_up():
    schnell = models.get("cf-schnell")
    assert models.image_cost(schnell, 512, 512, 1) == pytest.approx(4.8 + 9.6)
    assert models.image_cost(schnell, 513, 512, 1) == pytest.approx(4.8 * 2 + 9.6)
    assert models.image_cost(schnell, 1024, 1024, 1) == pytest.approx(4.8 * 4 + 9.6)


def test_klein_9b_is_priced_per_megapixel():
    klein = models.get("cf-klein-9b")
    assert models.image_cost(klein, 1024, 1024) == pytest.approx(1363.64)
    assert models.image_cost(klein, 2048, 1024) == pytest.approx(1363.64 + 181.82)


def test_smallest_frame_still_costs_one_megapixel():
    klein = models.get("cf-klein-9b")
    assert models.image_cost(klein, 512, 512) == pytest.approx(1363.64)


def test_nvidia_costs_one_request_whatever_the_frame():
    klein3 = models.get("klein3")
    assert models.image_cost(klein3, 1360, 768, 32) == 1
    assert models.image_cost(klein3) == 1


def test_cheapest_is_schnell_on_cloudflare_and_klein3_on_nvidia():
    assert models.cheapest("cloudflare").key == "cf-schnell"
    assert models.cheapest().key == "klein3"


def test_catalogue_covers_every_model_with_a_price():
    rows = models.catalogue()
    assert len(rows) == len(models.MODELS)
    assert {r["key"] for r in rows} == set(models.MODELS)
    assert all(r["cost"] > 0 for r in rows)
    assert {r["provider"] for r in rows} == {"nvidia", "cloudflare"}
