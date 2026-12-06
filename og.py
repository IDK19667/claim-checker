"""
Server-rendered share/preview card (1200x630 PNG) for a checked claim, so a
shared link unfurls in iMessage/WhatsApp/Slack with the verdict itself.

Same page as the app: the claim and its verdict on the night ground, joined
by the thread, the verdict ringed in the words' colour; the short answer below on the day
stock. The ring and the ground are identical on every verdict: nothing here
is coloured by what the verdict was.
"""

import io
import os
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

import evidence

FONTS = os.path.join(os.path.dirname(__file__), "static", "fonts")
DISPLAY = os.path.join(FONTS, "BricolageGrotesque.ttf")
BODY = os.path.join(FONTS, "InstrumentSans.ttf")
MONO = os.path.join(FONTS, "IBMPlexMono-Medium.ttf")

W, H = 1200, 630
# The site's own tokens (static/style.css, static/desk.css). No accent: the pen
# ring and the thread's knots take the words' colour, as the page's pen does.
DEEP = "#12110f"
DEEP_LINE = "#302f2c"
ON_DEEP = "#f0ede9"
ON_DEEP_2 = "#a6a4a0"
ON_DEEP_3 = "#85837f"
PEN = ON_DEEP
PAPER = "#f4f2ef"
INK = "#151412"
INK_2 = "#4a4845"
INK_3 = "#65625f"
RULE = "#dddad7"
# The page's own words for the four verdicts (app.VERDICT_LABELS).
LABELS = {"true": "Likely true", "false": "Likely false", "complicated": "It's complicated",
          "insufficient": "Not enough evidence"}
# The line under every verdict, on the page, in the shared text and here.
DOCTOR_LINE = "Check important health decisions with a doctor."


def _font(path: str, size: int, weight: int | None = None) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(path, size)
    if weight is not None:
        try:
            f.set_variation_by_axes([weight])
        except Exception:
            pass
    return f


def _display(size: int) -> ImageFont.FreeTypeFont:
    return _font(DISPLAY, size, 350)


def _body(size: int, weight: int = 400) -> ImageFont.FreeTypeFont:
    return _font(BODY, size, weight)


def _mono(size: int) -> ImageFont.FreeTypeFont:
    return _font(MONO, size)


# The pen ring, as drawn on the page (templates/index.html), written out as
# four cubic curves in a 300 by 80 box.
_RING = [((58, 9), (150, 0), (292, 8), (296, 40)),
         ((296, 40), (300, 72), (210, 80), (140, 79)),
         ((140, 79), (70, 78), (2, 70), (4, 41)),
         ((4, 41), (6, 12), (70, 4), (168, 6))]


def _ring(im: Image.Image, box: tuple, width: float) -> Image.Image:
    """Draw the ring into `box` at twice the size and scale it down, so the
    stroke is smooth: Pillow does not antialias lines."""
    x, y, w, h = box
    k = 2
    layer = Image.new("RGBA", (im.width * k, im.height * k), (0, 0, 0, 0))
    pts = []
    for p0, p1, p2, p3 in _RING:
        for i in range(41):
            t = i / 40
            u = 1 - t
            px = u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0]
            py = u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1]
            pts.append(((x + px / 300 * w) * k, (y + py / 80 * h) * k))
    ImageDraw.Draw(layer).line(pts, fill=PEN, width=round(width * k), joint="curve")
    layer = layer.resize(im.size, Image.LANCZOS)
    return Image.alpha_composite(im.convert("RGBA"), layer)


def _pieces(draw, word: str, font, max_width: int) -> list[str]:
    """A word wider than the line (a URL, a run of letters) in pieces that each fit."""
    out, cur = [], ""
    for ch in word:
        if cur and draw.textlength(cur + ch, font=font) > max_width:
            out.append(cur)
            cur = ch
        else:
            cur += ch
    return out + [cur] if cur else out


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int, max_lines: int) -> list[str]:
    """
    `text` in at most `max_lines` lines no wider than `max_width`. A word too
    wide for a line is broken where it must be; if the text does not fit, the
    last line ends in an ellipsis that is itself inside the width.
    """
    tokens: list[tuple[str, bool]] = []  # (text, starts a new word)
    for w in text.split():
        if draw.textlength(w, font=font) > max_width:
            tokens += [(piece, i == 0) for i, piece in enumerate(_pieces(draw, w, font, max_width))]
        else:
            tokens.append((w, True))
    lines, line = [], ""
    for tok, new_word in tokens:
        trial = line + (" " if new_word and line else "") + tok
        if draw.textlength(trial, font=font) <= max_width:
            line = trial
        else:
            if line:
                lines.append(line)
            line = tok
    if line:
        lines.append(line)
    if len(lines) > max_lines:
        last = lines[max_lines - 1]
        while last and draw.textlength(last + "\u2026", font=font) > max_width:
            last = last[:-1]
        lines = lines[:max_lines - 1] + [last.rstrip(" ,;:") + "\u2026"]
    return lines


def strongest_cited(studies: list[dict], cited: list[str]) -> tuple[str, str, str] | None:
    """(label, year, title) of the best study the verdict actually relied on."""
    STRONG = ("Meta-Analysis", "Systematic Review", "Randomized Controlled Trial", "Practice Guideline")
    WEAK = ("Case Reports", "Editorial", "Comment", "Letter", "News", "Retracted Publication")

    def rank(s):
        types = s.get("publication_types") or []
        # A withdrawn paper ranks last, whatever design it was.
        if any(t.startswith("Retracted Publication") for t in types):
            return 0
        if any(t.startswith(x) for x in STRONG for t in types):
            return 3
        if any(t.startswith(x) for x in WEAK for t in types):
            return 1
        return 2

    pool = [s for s in studies if s.get("pmid") in set(cited or [])]
    if not pool:
        return None
    best = sorted(pool, key=rank, reverse=True)[0]
    types = [t for t in (best.get("publication_types") or []) if not t.startswith(("Journal Article", "Research Support", "English Abstract"))]
    label = ("Retracted Publication" if "Retracted Publication" in types
             else types[0] if types else "Journal article")
    return label, str(best.get("year") or ""), str(best.get("title") or "")


def _whole(draw, text: str, font, max_width: int, max_lines: int) -> bool:
    """Whether `text` fits in `max_lines` lines without being cut."""
    return " ".join(_wrap(draw, text, font, max_width, max_lines)) == " ".join(text.split())


def _cut_clean(draw, text: str, font, max_width: int, max_lines: int) -> list[str]:
    """`text` in at most `max_lines` lines, cut between words: the last line
    ends in an ellipsis after a whole word, never inside one."""
    lines = _wrap(draw, text, font, max_width, 10 ** 6)
    if len(lines) <= max_lines:
        return lines
    words = lines[max_lines - 1].split()
    while words and draw.textlength(" ".join(words).rstrip(" ,;:") + "\u2026", font=font) > max_width:
        words.pop()
    if not words:
        return _wrap(draw, text, font, max_width, max_lines)
    return lines[:max_lines - 1] + [" ".join(words).rstrip(" ,;:") + "\u2026"]


# The engine's own risk sentences (evidence._PRACTICES): a warning main shows,
# which a cut never removes.
ENGINE_RISKS = tuple(risk for *_x, risk in evidence._PRACTICES)


def split_risk(model: str, risks=ENGINE_RISKS) -> tuple[str, str] | None:
    """(the model's own words, the engine's risk sentence ending them), with
    "" when none ends them; None when a risk sentence sits anywhere else,
    where no cut could keep it whole."""
    for risk in risks:
        if risk and model.endswith(risk):
            rest = model[:-len(risk)].rstrip()
            return None if any(r and r in rest for r in risks) else (rest, risk)
    return None if any(r and r in model for r in risks) else (model, "")


def _short_lines(draw, joined: str, before: str, line: str, font, max_width: int, n: int) -> list[str]:
    """
    The short answer's lines on a card with room for `n`, when a safety line
    (`line`, as shown) may end it. The joined answer whole when it fits.
    Else the safety line outranks the tail of the model's own words: when the
    line, after the engine's risk sentence if the answer still has one, fits
    whole with at least one line of the model's words above it, those words
    are cut cleanly to make room and the risk sentence and the whole line
    follow. Else the card shows what it showed before lines were joined
    (`before`: the model's sentence, with the engine's risk sentence where
    the line had replaced it), so it never carries less warning. A cut only
    ever removes the model's words: never a safety line, never an engine
    risk sentence.
    """
    if not line or not joined.endswith(" " + line) or _whole(draw, joined, font, max_width, n):
        return _wrap(draw, joined, font, max_width, n)
    model = joined[:-len(line) - 1].rstrip()
    split = split_risk(model)
    if split:
        rest, risk = split
        keep = f"{risk} {line}" if risk else line
        own = _wrap(draw, keep, font, max_width, n)
        if rest and len(own) <= n - 1 and _whole(draw, keep, font, max_width, len(own)):
            return _cut_clean(draw, rest, font, max_width, n - len(own)) + own
    return _wrap(draw, before or model, font, max_width, n)


@lru_cache(maxsize=256)
def _render(claim: str, verdict: str, tldr: str, study_count: int, receipt: tuple | None,
            still_open: str = "", plain: str = "", safe: str = "", shown: str = "", checked: str = "") -> bytes:
    im = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(im)
    pad = 64
    inset = pad + 30

    claim_font = _body(34)
    claim_lines = _wrap(d, "\u201c" + claim.strip() + "\u201d", claim_font, W - inset - pad, 2)
    # `shown` is the page's own label for this claim (app.shown_label), which
    # may be the firm "False"; the card's ink never changes with it.
    label = shown or LABELS.get(verdict, verdict)
    size = 76
    while size > 48 and d.textlength(label, font=_display(size)) > W - inset - pad - 60:
        size -= 4
    vfont = _display(size)

    claim_label_y = 104
    claim_y = claim_label_y + 30
    verdict_label_y = claim_y + len(claim_lines) * 44 + 24
    verdict_y = verdict_label_y + 34
    # The one line under the verdict sits just below the ring's foot, and the
    # night runs a little further to hold it.
    doctor_y = verdict_y + size + 32
    field_h = doctor_y + 22 + 16

    # The night ground, identical on every verdict.
    d.rectangle([0, 0, W, field_h], fill=DEEP)
    d.text((pad, 34), "Evident", font=_font(DISPLAY, 30, 500), fill=ON_DEEP)
    basis = (f"{study_count} PubMed {'study' if study_count == 1 else 'studies'} read"
             if study_count else "No matching studies")
    small = _mono(16)
    d.text((W - pad - d.textlength(basis, font=small), 44), basis, font=small, fill=ON_DEEP_3)

    # The thread, from the claim's knot down to the verdict's.
    d.rectangle([pad + 3, claim_label_y + 10, pad + 4, verdict_label_y + 10], fill=DEEP_LINE)
    for ky in (claim_label_y + 10, verdict_label_y + 10):
        d.ellipse([pad, ky - 4, pad + 8, ky + 4], fill=PEN)
    d.text((inset, claim_label_y), "The claim you checked", font=small, fill=ON_DEEP_3)
    y = claim_y
    for line in claim_lines:
        d.text((inset, y), line, font=claim_font, fill=ON_DEEP)
        y += 44
    d.text((inset, verdict_label_y), "Verdict", font=small, fill=ON_DEEP_3)
    d.text((inset, verdict_y), label, font=vfont, fill=ON_DEEP)
    vw = d.textlength(label, font=vfont)
    # Wide enough at the shoulders that the pen never crosses a letter.
    im = _ring(im, (inset - 12 - vw * 0.07, verdict_y - 8, vw * 1.14 + 24, size + 34), 2)
    d = ImageDraw.Draw(im)
    d.text((inset, doctor_y), DOCTOR_LINE, font=_body(19), fill=ON_DEEP_2)

    # By day: the short answer, and the study it leaned on hardest.
    y = field_h + 30
    if tldr:
        body = _body(27)
        for line in _short_lines(d, tldr, plain, safe, body, W - pad * 2, 2):
            d.text((pad, y), line, font=body, fill=INK)
            y += 37
    # What the check could not settle: every share says it.
    still = " ".join((still_open or "").split())
    if still:
        y += 6
        lab = "Still open"
        lab_font = _mono(15)
        lab_w = int(d.textlength(lab, font=lab_font)) + 14
        d.text((pad, y + 7), lab, font=lab_font, fill=INK_3)
        # Up to three lines, as many as fit above the footer; only then an ellipsis.
        room = max(1, min(3, (H - 64 - y) // 29))
        for line in _wrap(d, still, _body(21), W - pad * 2 - lab_w, room):
            d.text((pad + lab_w, y), line, font=_body(21), fill=INK_2)
            y += 29
        y += 5
    if receipt and y < H - 120:
        label_r, year, title = receipt
        y += 8
        d.text((pad, y), f"{label_r}{', ' + year if year else ''}", font=_mono(15), fill=INK_3)
        y += 24
        for line in _wrap(d, title, _body(21), W - pad * 2, 1):
            d.text((pad, y), line, font=_body(21), fill=INK_2)

    # colophon
    foot = _mono(15)
    d.text((pad, H - 40), "Not medical advice", font=foot, fill=INK_3)
    host = "checkevident.com"
    d.text((W - pad - d.textlength(host, font=foot), H - 40), host, font=foot, fill=INK_3)
    # A claim on the checked library says who it was checked against, in the
    # colophon, only when the whole line fits between the two ends; else nothing.
    if checked:
        x = pad + d.textlength("Not medical advice", font=foot) + 36
        if x + d.textlength(checked, font=foot) < W - pad - d.textlength(host, font=foot) - 36:
            d.text((x, H - 40), checked, font=foot, fill=INK_3)

    buf = io.BytesIO()
    im.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()


# The card a link to the site itself unfurls with: no claim, so no verdict,
# no claim label and no study count. The name, what it does, where it is.
BRAND_LINE = "See what the research says about a health claim"
HOST = "checkevident.com"


@lru_cache(maxsize=1)
def render_brand() -> bytes:
    im = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(im)
    pad = 64
    field_h = 360
    # The night ground and the wordmark, as on every card, only larger.
    d.rectangle([0, 0, W, field_h], fill=DEEP)
    mark = _font(DISPLAY, 150, 500)
    d.text((pad, 96), "Evident", font=mark, fill=ON_DEEP)
    # By day: what it is for, in the reading face.
    body = _body(46)
    y = field_h + 52
    for line in _wrap(d, BRAND_LINE, body, W - pad * 2, 2):
        d.text((pad, y), line, font=body, fill=INK)
        y += 58
    foot = _mono(15)
    d.text((pad, H - 40), "Not medical advice", font=foot, fill=INK_3)
    d.text((W - pad - d.textlength(HOST, font=foot), H - 40), HOST, font=foot, fill=INK_3)
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def render_card(claim: str, verdict: str, tldr: str, study_count: int, receipt: tuple | None = None,
                still_open: str = "", plain: str = "", line: str = "", label: str = "", checked: str = "") -> bytes:
    """`plain` is the short answer as it read before a safety line was
    joined, and `line` that line as shown; both empty when none was.
    `label` is the verdict's label as the page shows it."""
    return _render(claim, verdict, tldr or "", study_count, tuple(receipt) if receipt else None, still_open or "",
                   plain or "", line or "", label or "", checked=checked or "")
