"""Small pictures of keys for the 128 x 64 canvas, drawn next to the things a key changes, so that a screen shows how to use it: an arrow key is a framed
triangle, OK is a framed word. Every glyph is 7 pixels high (an OK key 13 wide, an arrow key 7). With `ink` 0 they are drawn white, for a selected (inverted) row."""
from gothi import keys

HEIGHT = 7
ARROW_WIDTH = 7
OK_WIDTH = 13

# the rows of the picture inside a 7 x 7 frame (a triangle for Left and Right, an arrow for Up and Down), as (first column, number of columns) per row; None: no ink on that row
_TRIANGLES = {
    keys.RIGHT: [None, (2, 1), (2, 2), (2, 3), (2, 2), (2, 1), None],
    keys.LEFT: [None, (4, 1), (3, 2), (2, 3), (3, 2), (4, 1), None],
    keys.UP: [None, (3, 1), (2, 3), (3, 1), (3, 1), (3, 1), None],
    keys.DOWN: [None, (3, 1), (3, 1), (3, 1), (2, 3), (3, 1), None],
}


def width(key):
    """How many pixels wide the glyph of a key is."""
    return OK_WIDTH if key == keys.OK else ARROW_WIDTH


def draw(c, x, y, key, ink=1):
    """The glyph of `key` (keys.UP, DOWN, LEFT, RIGHT or OK) with its top left corner at (x, y); returns its width."""
    w = width(key)
    c.frame(x, y, w, HEIGHT, ink)
    if key == keys.OK:
        c.text(x + 2, y + 1, "OK", v=ink)
    else:
        for row, span in enumerate(_TRIANGLES[key]):
            if span:
                c.hline(x + span[0], y + row, span[1], ink)
    return w


def draw_row(c, x, y, glyphs, ink=1, gap=1):
    """Several glyphs side by side; returns the width used."""
    start = x
    for k in glyphs:
        x += draw(c, x, y, k, ink) + gap
    return x - gap - start


def row_width(glyphs, gap=1):
    return sum(width(k) for k in glyphs) + gap * (len(glyphs) - 1) if glyphs else 0
