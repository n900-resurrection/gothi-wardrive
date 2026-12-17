"""Small pictures of keys for the 128 x 64 canvas, drawn next to the things a key changes, so that a screen shows how to use it: a triangle for an arrow key
and the word OK. Every glyph is 7 pixels high. By default they are drawn bare; with ``framed`` set (the setting "Key frames") each one gets a rectangle
around it like a key cap (an arrow key is then 9 pixels wide, OK 13; bare they are 4 or 7, and 10). With `ink` 0 they are drawn white, for an inverted row."""
from gothi import keys

HEIGHT = 7
framed = False       # set by the module from the setting before it draws

# the bare pictures: the width of each row of the triangle, from the top; Left and Right point sideways, Up and Down are wider than high
_BARE = {
    keys.RIGHT: (4, [1, 2, 3, 4, 3, 2, 1]),
    keys.LEFT: (4, [1, 2, 3, 4, 3, 2, 1]),
    keys.UP: (7, [None, None, 1, 3, 5, 7, None]),
    keys.DOWN: (7, [None, 7, 5, 3, 1, None, None]),
}
# inside a frame (9 x 7, as a key cap) the triangle is smaller and keeps clear of the frame: (first column, number of columns) of each row
_FRAMED = {
    keys.RIGHT: [None, (3, 1), (3, 2), (3, 3), (3, 2), (3, 1), None],
    keys.LEFT: [None, (5, 1), (4, 2), (3, 3), (4, 2), (5, 1), None],
    keys.UP: [None, None, (4, 1), (3, 3), (2, 5), None, None],
    keys.DOWN: [None, None, (2, 5), (3, 3), (4, 1), None, None],
}
_FRAMED_OK, _BARE_OK = 13, 10


def width(key):
    """How many pixels wide the glyph of a key is now (it depends on ``framed``)."""
    if key == keys.OK:
        return _FRAMED_OK if framed else _BARE_OK
    return 9 if framed else _BARE[key][0]


def draw(c, x, y, key, ink=1):
    """The glyph of `key` (keys.UP, DOWN, LEFT, RIGHT or OK) with its top left corner at (x, y); returns its width."""
    w = width(key)
    if framed:
        c.frame(x, y, w, HEIGHT, ink)
    if key == keys.OK:
        c.text(x + (2 if framed else 0), y + 1, "OK", v=ink)
    elif framed:
        for row, span in enumerate(_FRAMED[key]):
            if span:
                c.hline(x + span[0], y + row, span[1], ink)
    else:
        for row, n in enumerate(_BARE[key][1]):
            if n:
                start = x + (w - n if key == keys.LEFT else (w - n) // 2 if key in (keys.UP, keys.DOWN) else 0)
                c.hline(start, y + row, n, ink)
    return w


def draw_row(c, x, y, glyphs, ink=1, gap=1):
    """Several glyphs side by side; returns the width used."""
    start = x
    for k in glyphs:
        x += draw(c, x, y, k, ink) + gap
    return x - gap - start


def row_width(glyphs, gap=1):
    return sum(width(k) for k in glyphs) + gap * (len(glyphs) - 1) if glyphs else 0
