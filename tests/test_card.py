from app.services.card import CARD_HEIGHT, CARD_WIDTH, is_png, png_dimensions, render_true_ratio_card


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
