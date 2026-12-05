from nimflux import sizes


def test_every_catalogue_frame_is_legal():
    for name, (w, h) in sizes.catalogue():
        assert sizes.is_valid(w, h), (name, w, h)
        assert w * h <= sizes.MAX_PIXELS


def test_16_9_picks_a_frame_that_crops_to_1080p_with_a_few_pixels():
    w, h = sizes.best_frame(16 / 9)
    assert (w, h) == (1360, 768)  # 1.7708:1, an 8 px crop, not a 2% stretch
    assert w * h <= sizes.MAX_PIXELS


def test_portrait_mirrors_landscape():
    w, h = sizes.best_frame(9 / 16)
    assert (h, w) == sizes.best_frame(16 / 9)


def test_square_is_the_largest_that_fits():
    w, h = sizes.best_frame(1.0)
    assert w == h == 1024


def test_aspect_error_stays_under_one_percent():
    for name, ratio in sizes.ASPECTS.items():
        w, h = sizes.best_frame(ratio)
        assert abs((w / h) / ratio - 1) < 0.01, (name, w, h)


def test_parse_size_rejects_over_cap():
    assert sizes.parse_size("1360x768") == (1360, 768)
    for bad in ("1920x1080", "1568x800", "1000x1000", "1376x769"):
        try:
            sizes.parse_size(bad)
        except ValueError:
            continue
        raise AssertionError("%s should be rejected" % bad)
