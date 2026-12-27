from io import BytesIO

from PIL import Image

from app.services.card import (
    CARD_HEIGHT,
    CARD_WIDTH,
    DISAGREE,
    PANEL,
    is_png,
    png_dimensions,
    render_true_ratio_card,
)
from app.services.ratio import classify_verdict


LIVE_CARD = {
    "original_text": "This bill will absolutely overwhelm DOJ, which is the Democrats only goal.",
    "original_author": "chad_mizelle",
    "true": {"agree": 0, "disagree": 50, "neutral": 50},
    "raw": {"agree": 0, "disagree": 46, "neutral": 54},
    "shift": {"agree": 0, "disagree": 4, "neutral": -4},
    "bot_percentage": 0,
    "total_replies": 12,
    "human_replies": 12,
    "top_quote": "The bills creation is a result of the victims begging for justice for 20 plus years.",
    "top_quote_author": "graveyardgoonz",
    "is_demo": False,
    "verdict": "RATIO'D",
}


def test_card_is_valid_1200x675_png():
    png = render_true_ratio_card(
        {
            "original_text": "Are agents actually useful in production, or just demo theater?",
            "original_author": "shipfast",
            "true": {"agree": 58, "disagree": 27, "neutral": 15},
            "raw": {"agree": 41, "disagree": 44, "neutral": 15},
            "shift": {"agree": 17, "disagree": -17, "neutral": 0},
            "bot_percentage": 22,
            "total_replies": 18,
            "human_replies": 14,
            "top_quote": "Useful when the repo has tests.",
            "top_quote_author": "ops_lena",
            "is_demo": True,
        }
    )
    assert is_png(png)
    assert png_dimensions(png) == (CARD_WIDTH, CARD_HEIGHT)
    assert len(png) > 1000


def test_ratio_bar_corners_are_clipped_to_panel():
    png = render_true_ratio_card(LIVE_CARD)
    image = Image.open(BytesIO(png)).convert("RGB")
    # Bounding-box corners of the True Ratio pill sit on the panel, not the fill.
    for point in ((56, 262), (56, 307), (1143, 262), (1143, 307)):
        pixel = image.getpixel(point)
        assert pixel != DISAGREE
        assert pixel != (113, 118, 123)
        # Panel fill, outline, or anti-aliased blend — never a hard segment bleed.
        assert abs(pixel[0] - PANEL[0]) < 40
        assert abs(pixel[1] - PANEL[1]) < 40
        assert abs(pixel[2] - PANEL[2]) < 40


def test_card_uses_unfiltered_and_verdict_labels():
    png = render_true_ratio_card(LIVE_CARD)
    image = Image.open(BytesIO(png)).convert("RGB")
    # Second stat box is the VERDICT pill; RATIO'D uses a dark red fill.
    sample = image.getpixel((360, 450))
    assert sample[0] > sample[1]
    assert sample[0] > sample[2]
    assert classify_verdict(LIVE_CARD["true"], LIVE_CARD["human_replies"]) == "RATIO'D"
