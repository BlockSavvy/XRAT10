from io import BytesIO
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFont

from app.services.ratio import classify_verdict

CARD_WIDTH = 1200
CARD_HEIGHT = 675

BG = (8, 12, 18)
PANEL = (16, 22, 32)
INK = (231, 236, 243)
MUTED = (139, 152, 169)
LINE = (36, 48, 64)
ACCENT = (29, 155, 240)
AGREE = (0, 186, 124)
DISAGREE = (244, 33, 46)
NEUTRAL = (113, 118, 123)
GOLD = (255, 196, 87)

FONT_DIR = Path(__file__).resolve().parent.parent / "static" / "fonts"

VERDICT_STYLE = {
    "RATIO'D": {"fill": (48, 16, 20), "outline": DISAGREE, "text": DISAGREE},
    "BACKED": {"fill": (10, 36, 28), "outline": AGREE, "text": AGREE},
    "SPLIT": {"fill": (42, 32, 12), "outline": GOLD, "text": GOLD},
    "MIXED": {"fill": (42, 32, 12), "outline": GOLD, "text": GOLD},
    "MOSTLY NEUTRAL": {"fill": (24, 28, 34), "outline": NEUTRAL, "text": (196, 202, 210)},
}


def _font(name: str, size: int) -> ImageFont.FreeTypeFont:
    path = FONT_DIR / name
    if path.exists():
        return ImageFont.truetype(str(path), size=size)
    for fallback in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ):
        if Path(fallback).exists():
            return ImageFont.truetype(fallback, size=size)
    return ImageFont.load_default()


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int, max_lines: int) -> str:
    words = (text or "").split()
    if not words:
        return ""
    lines = []
    current = words[0]
    for word in words[1:]:
        trial = f"{current} {word}"
        if draw.textlength(trial, font=font) <= max_width:
            current = trial
        else:
            lines.append(current)
            current = word
            if len(lines) == max_lines:
                break
    if len(lines) < max_lines:
        lines.append(current)
    if len(lines) == max_lines and len(" ".join(words)) > len(" ".join(lines)):
        last = lines[-1]
        while last and draw.textlength(last + "…", font=font) > max_width:
            last = last[:-1]
        lines[-1] = (last.rstrip() + "…") if last else "…"
    return "\n".join(lines[:max_lines])


def _segment_widths(values: Sequence[float], bar_w: int) -> List[int]:
    total = sum(max(float(value), 0.0) for value in values)
    if total <= 0 or bar_w <= 0:
        return [0 for _ in values]
    widths = []
    remaining = bar_w
    positive = [index for index, value in enumerate(values) if float(value) > 0]
    last_positive = positive[-1] if positive else -1
    for index, value in enumerate(values):
        if float(value) <= 0:
            widths.append(0)
            continue
        if index == last_positive:
            widths.append(max(remaining, 0))
            remaining = 0
        else:
            width = int(round(bar_w * (float(value) / total)))
            width = min(max(width, 0), remaining)
            widths.append(width)
            remaining -= width
    return widths


def draw_ratio_bar(
    image: Image.Image,
    box: Tuple[int, int, int, int],
    agree: float,
    disagree: float,
    neutral: float,
    radius: int = 16,
    scale: int = 4,
) -> None:
    """Paint stacked ratio segments clipped to an anti-aliased rounded pill."""
    x0, y0, x1, y1 = box
    width, height = x1 - x0, y1 - y0
    hi_w, hi_h = width * scale, height * scale
    hi_radius = radius * scale
    segments = Image.new("RGB", (hi_w, hi_h), (10, 14, 20))
    draw = ImageDraw.Draw(segments)
    colors = (AGREE, DISAGREE, NEUTRAL)
    values = (agree, disagree, neutral)
    x = 0
    for segment_w, color in zip(_segment_widths(values, hi_w), colors):
        if segment_w > 0:
            draw.rectangle((x, 0, x + segment_w, hi_h), fill=color)
            x += segment_w
    mask = Image.new("L", (hi_w, hi_h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, hi_w - 1, hi_h - 1), radius=hi_radius, fill=255)
    pill = Image.new("RGBA", (hi_w, hi_h), (0, 0, 0, 0))
    pill.paste(segments, (0, 0), mask)
    ImageDraw.Draw(pill).rounded_rectangle(
        (0, 0, hi_w - 1, hi_h - 1),
        radius=hi_radius,
        outline=LINE + (255,),
        width=2 * scale,
    )
    crisp = pill.resize((width, height), Image.Resampling.LANCZOS)
    image.paste(crisp, (x0, y0), crisp.split()[-1])


def render_true_ratio_card(payload: Dict) -> bytes:
    image = Image.new("RGB", (CARD_WIDTH, CARD_HEIGHT), BG)
    draw = ImageDraw.Draw(image)

    title_font = _font("Inter-Bold.ttf", 34)
    label_font = _font("Inter-SemiBold.ttf", 18)
    body_font = _font("Inter-Regular.ttf", 22)
    small_font = _font("Inter-Medium.ttf", 16)
    huge_font = _font("Inter-Bold.ttf", 42)
    pct_font = _font("Inter-Bold.ttf", 28)

    draw.rounded_rectangle((28, 24, CARD_WIDTH - 28, CARD_HEIGHT - 24), radius=28, fill=PANEL, outline=LINE, width=2)
    badge = "@AskXRatio"
    badge_w = int(draw.textlength(badge, font=label_font)) + 32
    draw.rounded_rectangle((52, 46, 52 + badge_w, 86), radius=16, fill=ACCENT)
    draw.text((68, 54), badge, font=label_font, fill=(255, 255, 255))
    draw.text((270, 54), "TRUE OPINION RATIO", font=label_font, fill=ACCENT)
    if payload.get("is_demo"):
        demo_label = "DEMO DATA"
        demo_w = int(draw.textlength(demo_label, font=small_font)) + 28
        demo_x = 1148 - demo_w
        draw.rounded_rectangle((demo_x, 46, 1148, 86), radius=16, outline=GOLD, width=2)
        draw.text((demo_x + 14, 56), demo_label, font=small_font, fill=GOLD)
    else:
        draw.text((980, 54), "xrat10.aiya.sh", font=small_font, fill=MUTED)

    snippet = payload.get("original_text") or "No post text"
    author = payload.get("original_author") or ""
    header = f"@{author}  ·  {snippet}" if author else snippet
    wrapped = _wrap(draw, header, body_font, 1080, 3)
    draw.multiline_text((56, 112), wrapped, font=body_font, fill=INK, spacing=6)

    true_split = payload.get("true") or {}
    agree = float(true_split.get("agree") or 0)
    disagree = float(true_split.get("disagree") or 0)
    neutral = float(true_split.get("neutral") or 0)

    draw.text((56, 230), "TRUE RATIO", font=label_font, fill=MUTED)
    bar_x, bar_y, bar_w, bar_h = 56, 262, 1088, 46
    draw_ratio_bar(image, (bar_x, bar_y, bar_x + bar_w, bar_y + bar_h), agree, disagree, neutral)

    draw.text((56, 324), f"{agree:.0f}% Agree", font=pct_font, fill=AGREE)
    draw.text((430, 324), f"{disagree:.0f}% Disagree", font=pct_font, fill=DISAGREE)
    draw.text((860, 324), f"{neutral:.0f}% Neutral", font=pct_font, fill=NEUTRAL)

    raw = payload.get("raw") or {}
    bots = float(payload.get("bot_percentage") or 0)
    replies = int(payload.get("total_replies") or 0)
    humans = int(payload.get("human_replies") or 0)

    verdict = str(payload.get("verdict") or classify_verdict(
        {"agree": agree, "disagree": disagree, "neutral": neutral},
        humans,
    ))
    verdict_style = VERDICT_STYLE.get(verdict, VERDICT_STYLE["MIXED"])
    stats = [
        ("UNFILTERED", f"{float(raw.get('agree') or 0):.0f}% / {float(raw.get('disagree') or 0):.0f}% / {float(raw.get('neutral') or 0):.0f}%", None),
        ("VERDICT", verdict, verdict_style),
        ("LIKELY BOTS FILTERED", f"{bots:.0f}%", None),
        ("REPLIES ANALYZED", f"{replies}  ·  {humans} human", None),
    ]
    box_w = 258
    verdict_font = _font("Inter-Bold.ttf", 26)
    for index, (label, value, style) in enumerate(stats):
        left = 56 + index * (box_w + 16)
        fill = style["fill"] if style else (12, 17, 26)
        outline = style["outline"] if style else LINE
        value_fill = style["text"] if style else INK
        value_font = verdict_font if style else label_font
        draw.rounded_rectangle((left, 384, left + box_w, 478), radius=16, fill=fill, outline=outline, width=2 if style else 1)
        draw.text((left + 16, 398), label, font=small_font, fill=MUTED)
        draw.text((left + 16, 426), value, font=value_font, fill=value_fill)

    quote = payload.get("top_quote") or "No standout human quote yet."
    quote_author = payload.get("top_quote_author") or ""
    draw.text((56, 504), "TOP HUMAN TAKE", font=label_font, fill=MUTED)
    quote_text = f"@{quote_author}: {quote}" if quote_author else quote
    draw.multiline_text((56, 534), _wrap(draw, quote_text, body_font, 1080, 3), font=body_font, fill=INK, spacing=6)

    draw.text((56, 628), "Likely-human replies only  ·  heuristic bot filter", font=small_font, fill=MUTED)
    draw.text((860, 628), "xrat10.aiya.sh", font=small_font, fill=ACCENT)

    buffer = BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def png_dimensions(png_bytes: bytes) -> Tuple[int, int]:
    with Image.open(BytesIO(png_bytes)) as image:
        return image.size


def is_png(png_bytes: bytes) -> bool:
    return png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
