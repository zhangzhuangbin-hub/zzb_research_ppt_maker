# -*- coding: utf-8 -*-
"""Layout audit for research PPT decks (session 2026-12-08).

Checks per slide, beyond audit_pptx.py:
  - BOUNDS    shapes outside canvas
  - OVERFLOW  estimated text height > box height * 1.15
  - UNDERFILL content text < 35% of box height (sparse look; banner chrome
              at y<1.15in and single-line labels <=16 chars are exempt)
  - OCCLUDE   later opaque shape (picture / table / solid fill) covering an
              earlier text box OR picture (z-order matters)
  - TEXT-OVERLAP  two non-empty text boxes intersecting
  - TRAP-FIT  single-line no-wrap text wider than its autoshape
  - density envelope: content bbox coverage of usable area (90-95% target)

Text width model: CJK = 1.0 em, ASCII letter/digit = 0.55, space = 0.3,
other ASCII = 0.45.  Line height = pt * 1.22 * line_spacing.  '\\n' inside a
run splits lines (python-pptx renders it as a line break).

Usage:
  python scripts/audit_layout.py <deck.pptx> [--density]
"""
import math
import sys
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

EMU = 914400.0


def char_w(ch, sz):
    o = ord(ch)
    if o > 0x2E7F:
        return sz / 72.0
    if ch == ' ':
        return sz * 0.30 / 72.0
    if ch.isdigit() or ch.isalpha():
        return sz * 0.55 / 72.0
    return sz * 0.45 / 72.0


def est_text_height(tf, box_w):
    total = 0.0
    for p in tf.paragraphs:
        text = ''.join(r.text for r in p.runs)
        if not text:
            total += 0.18
            continue
        sz = None
        for r in p.runs:
            if r.font.size:
                sz = r.font.size.pt
                break
        sz = sz or 11.0
        ls = p.line_spacing if isinstance(p.line_spacing, float) else 1.0
        lh = sz * 1.22 * ls / 72.0
        for seg in text.split('\n'):
            if not seg:
                total += lh
                continue
            w = sum(char_w(c, sz) for c in seg)
            lines = max(1, math.ceil(w / max(box_w, 0.1) - 0.02))
            total += lines * lh
        if p.space_after is not None:
            total += p.space_after.pt / 72.0
    return total


def bbox(sh):
    x0 = sh.left / EMU
    y0 = sh.top / EMU
    return (x0, y0, x0 + sh.width / EMU, y0 + sh.height / EMU)


def is_opaque(sh):
    if sh.shape_type in (MSO_SHAPE_TYPE.PICTURE, MSO_SHAPE_TYPE.TABLE):
        return True
    try:
        if sh.fill.type is not None and str(sh.fill.type) == 'MSO_FILL_TYPE.SOLID':
            return True
    except Exception:
        pass
    return False


def inter(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    return ix * iy


def audit(path, density=False):
    prs = Presentation(path)
    W, H = prs.slide_width / EMU, prs.slide_height / EMU
    print('canvas: %.2f x %.2f, slides: %d' % (W, H, len(prs.slides)))
    problems = 0
    for si, s in enumerate(prs.slides, 1):
        shapes = [sh for sh in s.shapes if sh.left is not None]
        for sh in shapes:
            x0, y0, x1, y1 = bbox(sh)
            if x0 < -0.02 or y0 < -0.02 or x1 > W + 0.02 or y1 > H + 0.02:
                print('S%02d BOUNDS  %s (%.2f,%.2f)-(%.2f,%.2f)' % (si, str(sh.shape_type)[:18], x0, y0, x1, y1))
                problems += 1
        for sh in shapes:
            if not sh.has_text_frame:
                continue
            tf = sh.text_frame
            if not tf.text.strip():
                continue
            bw = sh.width / EMU
            bh = sh.height / EMU
            eh = est_text_height(tf, bw)
            if eh > bh * 1.15 + 0.03:
                print('S%02d OVERFLOW box %.2fx%.2f need~%.2f text=%r' % (si, bw, bh, eh, tf.text[:26]))
                problems += 1
            if bh > 0.35 and tf.word_wrap and eh < bh * 0.35:
                y_top = sh.top / EMU
                is_label = ('\n' not in tf.text) and len(tf.text.strip()) <= 16
                if y_top > 1.15 and not is_label:
                    print('S%02d UNDERFILL box %.2fx%.2f need~%.2f text=%r' % (si, bw, bh, eh, tf.text[:26]))
                    problems += 1
            if len(tf.paragraphs) == 1 and not tf.word_wrap:
                text = tf.text
                sz = None
                for r in tf.paragraphs[0].runs:
                    if r.font.size:
                        sz = r.font.size.pt
                        break
                sz = sz or 11
                w = sum(char_w(c, sz) for c in text)
                if w > bw + 0.02:
                    print('S%02d TRAP-FIT text=%r width %.2f > box %.2f' % (si, text[:16], w, bw))
                    problems += 1
        n = len(shapes)
        for i in range(n):
            a = shapes[i]
            is_text = a.has_text_frame and a.text_frame.text.strip()
            is_pic = a.shape_type == MSO_SHAPE_TYPE.PICTURE
            if not (is_text or is_pic):
                continue
            ab = bbox(a)
            for j in range(i + 1, n):
                b = shapes[j]
                if not is_opaque(b):
                    continue
                if b.shape_type == MSO_SHAPE_TYPE.PICTURE and a.shape_type == MSO_SHAPE_TYPE.PICTURE:
                    continue
                if inter(ab, bbox(b)) > 0.03:
                    print('S%02d OCCLUDE %s covered-by %s area=%.2f' % (si, (a.text_frame.text[:18] if is_text else 'PICTURE'), str(b.shape_type)[:16], inter(ab, bbox(b))))
                    problems += 1
        for i in range(n):
            a = shapes[i]
            if not a.has_text_frame or not a.text_frame.text.strip():
                continue
            ab = bbox(a)
            for j in range(i + 1, n):
                b = shapes[j]
                if not b.has_text_frame or not b.text_frame.text.strip():
                    continue
                ov = inter(ab, bbox(b))
                if ov > 0.05:
                    print('S%02d TEXT-OVERLAP %r <> %r area=%.2f' % (si, a.text_frame.text[:14], b.text_frame.text[:14], ov))
                    problems += 1
        if density:
            ux0, uy0, ux1, uy1 = 0.38, 1.16, W - 0.38, H - 0.46
            xs, ys, xe, ye = [], [], [], []
            for sh in shapes:
                x0, y0, x1, y1 = bbox(sh)
                cx0, cy0 = max(x0, ux0), max(y0, uy0)
                cx1, cy1 = min(x1, ux1), min(y1, uy1)
                if cx1 > cx0 and cy1 > cy0:
                    xs.append(cx0); ys.append(cy0); xe.append(cx1); ye.append(cy1)
            if xs:
                bx0, by0, bx1, by1 = min(xs), min(ys), max(xe), max(ye)
                cov = (bx1 - bx0) * (by1 - by0) / ((ux1 - ux0) * (uy1 - uy0)) * 100
                print('S%02d density envelope %.0f%%' % (si, cov))
    print('---- total problems:', problems)
    return problems


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    audit(sys.argv[1], density='--density' in sys.argv)
