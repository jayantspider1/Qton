"""Finds rows of digits in a picture that the text recognition left out. Windows' recognition drops some long numbers completely (for
example 4111 1111 1111 1111), and then nobody would paint them over. The digits are not read here: what counts is their shape, many narrow
signs of exactly the same height next to each other.
"""
import numpy as np

LEAST, TALLEST = 7, 90                  # height of a digit in pixels
CONTRAST = 35


def rows(img, known: list[tuple]) -> list[tuple]:
    """The rectangles of such rows. known: where the recognition found words; that part is not looked at."""
    from PIL import ImageFilter
    grey = img.convert("L")
    a = np.asarray(grey, dtype=np.int16) - np.asarray(grey.filter(ImageFilter.BoxBlur(14)), dtype=np.int16)
    for left, top, right, bottom in known:
        a[max(0, top):max(0, bottom), max(0, left):max(0, right)] = 0
    return [r for ink in (a < -CONTRAST, a > CONTRAST) for r in _chains(_signs(ink))]


def _signs(ink) -> list[tuple]:
    """The rectangles of the connected parts that have the size of a digit."""
    padded = np.zeros((ink.shape[0], ink.shape[1] + 2), dtype=np.int8)
    padded[:, 1:-1] = ink
    edges = np.diff(padded, axis=1)
    ys, starts = np.nonzero(edges == 1)
    ends = np.nonzero(edges == -1)[1]                           # both are in the same order: row by row, from left to right
    if len(ys) > 400_000:                                       # a photo, not a page
        return []
    parent, boxes = [], []

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    above, here, row = [], [], -2
    for y, s, e in zip(ys.tolist(), starts.tolist(), ends.tolist()):
        if y != row:
            above, here, row, k = (here if y == row + 1 else []), [], y, 0
        me = len(parent)
        parent.append(me)
        boxes.append([s, y, e, y + 1])
        here.append((s, e, me))
        while k < len(above) and above[k][1] < s:
            k += 1
        j = k
        while j < len(above) and above[j][0] <= e:              # touching, also over the corner
            a, b = root(above[j][2]), root(me)
            if a != b:
                parent[b] = a
                p, q = boxes[a], boxes[b]
                boxes[a] = [min(p[0], q[0]), min(p[1], q[1]), max(p[2], q[2]), max(p[3], q[3])]
            j += 1
    return [tuple(boxes[i]) for i in range(len(parent)) if parent[i] == i and LEAST <= boxes[i][3] - boxes[i][1] <= TALLEST]


def _chains(signs: list[tuple]) -> list[tuple]:
    out, left = [], sorted(signs)
    while left:
        chain, rest = [left[0]], []
        first = left[0]
        high = first[3] - first[1]
        slack = max(1, round(high * 0.1))
        for b in left[1:]:
            last = chain[-1]
            if abs(b[1] - first[1]) <= slack and abs(b[3] - first[3]) <= slack and b[0] - last[2] <= 2 * high and b[2] - b[0] <= 4 * high:
                chain.append(b)
            else:
                rest.append(b)
        signs_in = sum(max(1, round((b[2] - b[0]) / (0.62 * high))) for b in chain)              # small digits can touch each other
        narrow = sum(b[2] - b[0] <= 0.9 * high for b in chain)
        if signs_in >= 8 and len(chain) >= 4 and narrow >= 0.7 * len(chain):
            out.append((chain[0][0], min(b[1] for b in chain), chain[-1][2], max(b[3] for b in chain)))
        left = rest
    return out
