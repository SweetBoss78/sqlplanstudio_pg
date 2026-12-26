"""Pixel mascot geometry shared by the startup logo and generated icons."""

PALETTE = ('#12372c', '#31674f', '#226747', '#31865d', '#62b989', '#a6d8b8', '#d4eade', '#f9fffb')
THEME_PALETTES = {
    'sweet_orange': ('#411C0F', '#793015', '#A53200', '#C43D00', '#FF4F00', '#FF902E', '#FFC59F', '#FFFEFC'),
    'dark': ('#10233B', '#31557D', '#3E6B9B', '#5488B5', '#80B6DE', '#B5D5ED', '#D9E9F5', '#FFFFFF'),
    'light_gray': ('#24374E', '#506C8A', '#3D6288', '#668AAE', '#99BAD6', '#C5DBEC', '#E2EDF6', '#FFFFFF'),
    'white': ('#153154', '#365D8E', '#2E68A4', '#4C88C2', '#81B3DE', '#B6D5EF', '#DAEAF8', '#FFFFFF'),
    'matrix': ('#07351B', '#116B35', '#168A43', '#24AE58', '#55D880', '#9BF0B3', '#D5FCE3', '#F1FFF5'),
}
GRID_WIDTH, GRID_HEIGHT = 48, 42


def mascot_pixels(palette=PALETTE):
    """Hand-built cells: creased fedora, sunglasses and smiling face."""
    grid = [[None] * GRID_WIDTH for _ in range(GRID_HEIGHT)]

    def span(y, left, right, color):
        for x in range(left, right + 1):
            grid[y][x] = color

    def box(x, y, width, height, color):
        for row in range(y, y + height):
            span(row, x, x + width - 1, color)

    # Reference proportions: a short forehead, broad lenses and a shallow jaw.
    face = [(21, 9, 38), (22, 9, 38), (23, 9, 38),
            (24, 8, 39), (25, 8, 39), (26, 8, 39), (27, 8, 39),
            (28, 8, 39), (29, 8, 39), (30, 8, 39), (31, 8, 39),
            (32, 9, 38), (33, 9, 38), (34, 10, 37), (35, 11, 36),
            (36, 12, 35), (37, 14, 33), (38, 16, 31)]
    for y, left, right in face:
        span(y, left, right, 1)
        if y < 38:
            for x in range(left + 1, right):
                grid[y][x] = 6
    span(37, 17, 30, 5)
    for left in (12, 30):
        span(33, left, left + 5, 5)
    # Small ears are visible alongside the sunglasses in the source.
    box(6, 26, 2, 4, 6)
    box(40, 26, 2, 4, 6)

    # The hat sits one cell above the lenses (brim row 22, lenses row 24).
    crown = [(4, 14, 18), (4, 30, 33), (5, 12, 20), (5, 28, 35),
             (6, 11, 36), (7, 11, 36), (8, 10, 37), (9, 10, 37),
             (10, 9, 38), (11, 9, 38), (12, 9, 38),
             (13, 8, 39), (14, 8, 39)]
    for y, left, right in crown:
        span(y + 1, left, right, 0)
        if y >= 6:
            span(y + 1, left + 1, right - 1, 2)
    span(7, 21, 27, 0)
    span(8, 23, 25, 1)
    box(14, 9, 2, 2, 3)
    box(17, 11, 3, 3, 4)
    box(8, 16, 32, 1, 0)
    box(8, 17, 32, 2, 6)
    span(19, 5, 42, 0)
    span(20, 4, 43, 0)
    span(20, 5, 42, 2)
    span(21, 5, 42, 0)
    span(21, 7, 40, 1)
    span(22, 8, 39, 0)

    # Large lenses and diagonal white reflections, as in the source PNG.
    box(8, 24, 14, 7, 0)
    box(26, 24, 14, 7, 0)
    span(31, 9, 20, 0)
    span(32, 11, 18, 0)
    span(31, 27, 38, 0)
    span(32, 29, 36, 0)
    box(22, 26, 4, 2, 0)
    for left in (11, 29):
        box(left + 4, 25, 3, 2, 7)
        box(left + 2, 27, 3, 2, 7)
        box(left, 29, 3, 1, 7)
    # No nose: only the small U-shaped smile from the reference.
    span(33, 21, 21, 0)
    span(33, 26, 26, 0)
    span(34, 21, 22, 0)
    span(34, 25, 26, 0)
    span(35, 22, 25, 0)

    return tuple((x, y, palette[color]) for y, row in enumerate(grid)
                 for x, color in enumerate(row) if color is not None)

