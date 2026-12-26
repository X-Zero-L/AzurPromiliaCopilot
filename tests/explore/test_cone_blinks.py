"""The frames without a view in the inner rings of the minimap: passed over, counted and written down."""
from tasks.explore.minigames import cones


def test_a_view_ends_a_series_and_too_many_frames_without_one_end_the_step(monkeypatch):
    lines = []
    monkeypatch.setattr(cones.logger, 'info', lines.append)
    blinks = cones.Blinks(20388, most=3)
    assert not blinks.passes(12.) and not lines
    assert [blinks.passes(None) for _ in range(3)] == [True] * 3 and not blinks.passes(0.)
    assert [blinks.passes(None) for _ in range(4)] == [True] * 3 + [False]
    assert [line.split(': ')[1] for line in lines] == [
        'no view in the inner rings, the next frame is read', 'a view again after 3 frames without one',
        'no view in the inner rings, the next frame is read', 'no view on 4 frames in a row']
