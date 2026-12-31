import io
from unittest.mock import MagicMock, patch
from PIL import Image
from src.cards import _PAD, _WIDTH, hours_str, render_card
from src.models import GamePlaytime


def _art(size, color="#ff0000"):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return MagicMock(content=out.getvalue())


def _open(png):
    return Image.open(io.BytesIO(png)).convert("RGB")


@patch("src.cards.requests.get")
def test_art_is_on_the_left_and_every_card_is_the_same_width(mock_get):
    mock_get.return_value = _art((600, 900))
    short = _open(render_card(0, GamePlaytime("A", [("V", 1.0)], "https://x/a.jpg")))
    long = _open(render_card(11, GamePlaytime("Very long name " * 9, [("V", 1.0)] * 16, "https://x/b.jpg")))

    assert short.width == long.width == _WIDTH
    assert long.height > short.height   # room for all 16 players
    assert short.getpixel((_PAD + 75, _PAD + 112)) == (255, 0, 0)


@patch("src.cards.requests.get", side_effect=ConnectionError("down"))
def test_missing_art_still_gives_a_card(_mock_get):
    for url in (None, "https://x/broken.jpg"):
        assert _open(render_card(0, GamePlaytime("A", [("V", 1.0)], url))).width == _WIDTH


def test_a_few_minutes_is_not_shown_as_zero():
    assert hours_str(1 / 60) == "<0.1 hrs"
    assert hours_str(4) == "4.0 hrs"
