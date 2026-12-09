from app.prefetch_depth import BASE_DEPTH, MAX_DEPTH, MIN_DEPTH, DepthTuner


def _play(t, hits):
    for h in hits:
        t.guessed("Next line.")
        t.arrived("Next line." if h else "Something else.")


def test_starts_at_the_base_depth_until_there_is_evidence():
    t = DepthTuner()
    assert t.depth() == BASE_DEPTH and t.rate is None
    _play(t, [True] * 5)
    assert t.depth() == BASE_DEPTH            # 5 samples is not enough yet


def test_reading_straight_through_goes_deeper():
    t = DepthTuner()
    _play(t, [True] * 10)
    assert t.depth() == MAX_DEPTH


def test_branchy_stretch_goes_shallow_and_recovers():
    t = DepthTuner(window=10)
    _play(t, [False] * 10)
    assert t.depth() == MIN_DEPTH
    _play(t, [True] * 10)                      # the old misses age out of the window
    assert t.depth() == MAX_DEPTH
    _play(t, [True, True, True, False, False, False, True, True, True, False])
    assert t.depth() in (2, BASE_DEPTH)


def test_no_guess_means_no_sample():
    t = DepthTuner()
    assert t.arrived("Anything.") is None
    t.guessed("")
    assert t.arrived("Anything.") is None and t.rate is None


def test_spacing_does_not_make_a_miss():
    t = DepthTuner()
    t.guessed("Hello   there.")
    assert t.arrived("Hello there.") is True


def test_reset_forgets():
    t = DepthTuner()
    _play(t, [False] * 10)
    t.reset()
    assert t.depth() == BASE_DEPTH
