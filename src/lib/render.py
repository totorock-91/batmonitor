"""The drawing core: btop's box grammar, rendered to Pango markup.

Everything here is pure computation over numbers and strings - no procfs, no
sysfs, no tmux, no process ever spawned - so what a box looks like can be
changed, and reasoned about, without going near where its figures came from.

A caller supplies the figures; this decides how they look. The entry point
is `render_stats_box` (a graph filling a box with a block of meters floating
on top - btop's cpu box construction), which returns one markup string per
terminal row. (`render_stat_rows_box`, the same rows without the floating
frame, went on 2026-09-28: nothing here had called it since the extraction.)

Styling is module state rather than an argument, because it is set once per
frame and read from a dozen places in the call tree:

    render.BOX_COLOR = "#556d59"     # box borders
    render.TITLE_COLOR = "#9aa4ae"   # box titles
    render.MAIN_FG = "#cccccc"       # labels and values
    render.SIZE_BASE = 1000.0        # or 1024.0, what `human_gigs` counts in

The defaults are btop's own "Default" theme, so the boxes drawn here are
indistinguishable from the ones btop draws beside them.
"""


# 1000 or 1024 bytes to the kilobyte, taken from btop's `base_10_sizes`.
SIZE_BASE = 1024.0

# The stats block floating inside each of the two top boxes.
STATS_MIN_W = 44


STATS_MAX_W = 66


def clamp(value, low, high):
    return max(low, min(high, value))


_RGB_CACHE = {}


def rgb(r, g, b):
    key = (r, g, b)
    value = _RGB_CACHE.get(key)
    if value is None:
        value = _RGB_CACHE[key] = f"#{r:02x}{g:02x}{b:02x}"
    return value


def escape(text):
    # html.escape's own work, inlined: importing the html package costs ~16ms,
    # a sizeable slice of a frame at this refresh rate. The guards pay for
    # themselves because most runs are box line or braille - no spaces to turn
    # into non-breaking ones, and nothing to escape.
    if "&" in text or "<" in text or ">" in text:
        text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return text.replace(" ", "\u00a0") if " " in text else text


BOX_COLOR = "#556d59"      # cpu_box
# The outer frame, in BOX_COLOR. Taken off on the morning of 2026-09-28 (the
# window's own edge as the frame, corners and sides left blank so no column
# moved) and put back the same evening, asked for: the box read better closed.
# False still blanks them. (An orange outer frame, Claude Code's
# rgb(215,119,87), was tried that morning too and turned down.)
OUTER_FRAME = True


# One step *behind* MAIN_FG rather than in front of it. btop's own title
# colour is #eeeeee, brighter than the body, which made the header groups the
# first thing read in a window whose point is the meters. Lowered 2026-09-22,
# together with dropping their bold: the request was for smaller text, which a
# monospace grid cannot give - one point down shortens a 76-column line by 5.5
# columns and the border stops closing - so the weight came off instead.
TITLE_COLOR = "#9aa4ae"    # title


MAIN_FG = "#cccccc"        # main_fg


METER_BG = "#404040"       # meter_bg


CPU_GRAD = ("#77ca9b", "#cbc06c", "#dc4c4c")


TEMP_GRAD = ("#4897d4", "#5474e8", "#ff40b6")


# The net square's two halves, in btop's Default theme colours, taken from
# their midpoint up: their low stops (#291f75, #620665) are near the window's
# own background, and a square two to four rows high is all low rows.
NET_DOWN_GRAD = ("#4f43a3", "#8076c0", "#b0a9de")
NET_UP_GRAD = ("#7d4180", "#ac78af", "#dcafde")


_GRADIENTS = {}


# How far down the graph's own gradient the baseline sits. The line has to
# read as the floor of a graph and not as the smallest possible reading, so it
# is the gradient's low stop taken well down towards the background - dark
# enough that a real sample of the same height is plainly brighter, light
# enough to be there at a glance on the window's #0d0f11 ground.
BASELINE_DIM = 0.45


def dim(color, factor=BASELINE_DIM):
    """A colour taken towards black, for a mark that is structure, not data."""
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return rgb(round(r * factor), round(g * factor), round(b * factor))


def gradient(stops):
    """101 colors interpolated start -> mid -> end, indexed by percentage."""
    cached = _GRADIENTS.get(stops)
    if cached:
        return cached
    def parse(c):
        return (int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16))
    start, mid, end = (parse(c) for c in stops)
    out = []
    for i in range(101):
        t = i / 100.0
        if t <= 0.5:
            a, b, f = start, mid, t * 2
        else:
            a, b, f = mid, end, (t - 0.5) * 2
        out.append(rgb(*(round(a[k] + (b[k] - a[k]) * f) for k in range(3))))
    _GRADIENTS[stops] = out
    return out


# Pango markup, written as such: <span foreground="..."> and <b>. It was
# HTML's <font color="..."> - this code drew a QML wallpaper before it drew
# this window - and box.to_pango rewrote every row with a regex, every frame,
# to say the same thing to Pango (0.06 ms a frame, until 2026-09-28).
#
# MAIN_FG is left unmarked: the label's own CSS colour is MAIN_FG, so a run
# without a tag comes out exactly as the tag would have made it, and a tag
# fewer is less for Pango to parse.
def styled(text, color, bold):
    if color == MAIN_FG:
        color = None
    if color and bold:
        return f'<span foreground="{color}"><b>{escape(text)}</b></span>'
    if color:
        return f'<span foreground="{color}">{escape(text)}</span>'
    if bold:
        return f'<b>{escape(text)}</b>'
    return escape(text)


class Cells:
    """A single terminal row being built up as coloured runs of text."""

    __slots__ = ("parts", "width")

    def __init__(self):
        # Runs hold a list of chunks rather than one string: add() is called
        # per character often enough that appending to a string would be
        # quadratic in the length of a run.
        self.parts = []
        self.width = 0

    def add(self, text, color=None, bold=False):
        if not text:
            return self
        parts = self.parts
        if parts and parts[-1][1] == color and parts[-1][2] == bold:
            parts[-1][0].append(text)
        else:
            parts.append(([text], color, bold))
        self.width += len(text)
        return self

    def add_cells(self, cells):
        """add() for each cell, with the merging done here. A graph row is a
        run of cells of one colour, and calling add() per cell was most of
        what a frame of tall squares spent - measured 2026-10-19 at the
        88x59 grid a full-height tile gives: 5900 add() calls a frame,
        5000 of them from here."""
        parts = self.parts
        last = parts[-1] if parts else None
        width = 0
        for ch, color, bold in cells:
            if not ch:
                continue
            if last is not None and last[1] == color and last[2] == bold:
                last[0].append(ch)
            else:
                last = ([ch], color, bold)
                parts.append(last)
            width += len(ch)
        self.width += width
        return self

    def extend(self, other):
        for chunks, color, bold in other.parts:
            self.add("".join(chunks), color, bold)
        return self

    def pad_to(self, width, color=None):
        if self.width < width:
            self.add(" " * (width - self.width), color)
        return self

    def truncate(self, width):
        """Cut the row back to `width` cells.

        A no-op at or under it, which is every row a box on this wallpaper
        actually asks for. It is here because the rows are stamped into a grid
        by column and then concatenated with the next box's: one row wider
        than the box that asked for it doesn't overflow visibly, it shifts
        every box to its right and leaves the frame's edge ragged. A stat
        row cannot be built
        narrower than 16 cells (label, meter, percentage and value, each with
        a floor of its own), so below that the width asked for is the one
        thing that can give.
        """
        if self.width <= width:
            return self
        kept = []
        left = width
        for chunks, color, bold in self.parts:
            text = "".join(chunks)
            if len(text) >= left:
                if left > 0:
                    kept.append(([text[:left]], color, bold))
                break
            kept.append(([text], color, bold))
            left -= len(text)
        self.parts = kept
        self.width = width
        return self

    def html(self):
        return "".join(styled("".join(chunks), color, bold)
                       for chunks, color, bold in self.parts)


def meter_cells(value, width, stops):
    """btop's Meter: filled blocks coloured along the gradient, rest dimmed."""
    if width <= 0:
        return []
    grad = gradient(stops)
    filled = int(round(clamp(value, 0.0, 100.0) * width / 100.0))
    return ([("■", grad[i * 100 // width], False) for i in range(1, filled + 1)]
            + [("■", METER_BG, False)] * (width - filled))


# Braille dot bits for a cell's left and right sub-column, filled n dots up
# from the bottom - indexed instead of looped over, since a full-box graph is
# thousands of cells per frame.
BRAILLE_LEFT_FILL = (0x00, 0x40, 0x44, 0x46, 0x47)


BRAILLE_RIGHT_FILL = (0x00, 0x80, 0xa0, 0xb0, 0xb8)


BRAILLE = tuple(chr(0x2800 + bits) for bits in range(256))


# btop's `graph_symbol`. Braille packs two samples into every cell and is the
# default, but it needs a font carrying U+28xx, and a machine without one would
# draw a screen of tofu boxes - worse than a coarser graph. Blocks need nothing
# beyond U+258x, which every monospace font has; box.apply_settings picks
# between them, by what the window measured (box.BRAILLE_FITS).
GRAPH_SYMBOL = "braille"
BLOCK_FILL = (" ", "\u2581", "\u2582", "\u2583", "\u2584",
              "\u2585", "\u2586", "\u2587", "\u2588")


def row_color(grad, height, r):
    """A graph row's colour: the gradient read by vertical position, the way
    btop colours its graphs.

    A one-row sparkline is the exception. It has no vertical axis to encode,
    and by the formula it would take the gradient's floor - the colour a tall
    graph paints its bottom row with, chosen to sit back the way a meter's
    unfilled cells do. Beside a meter that is barely there: a red gradient's
    floor is #592b26 on a near-black background. Its midpoint carries the same colour
    family and can actually be read.
    """
    if height == 1:
        return grad[50]
    return grad[clamp(int(round((height - 1 - r) * 100 / max(1, height - 1))), 0, 100)]


def block_rows(values, width, height, stops, floor=False):
    """The braille graph's shape, drawn with eighth-blocks: one sample per
    column, eight steps per row instead of braille's four."""
    if width <= 0:
        # Not just defensive: `values[-width:]` with width 0 is `values[0:]`,
        # the whole series, so a zero-width graph would return rows wider than
        # the box asked for and overflow the grid it is stamped into.
        return [[] for _ in range(height)]
    grad = gradient(stops)
    samples = [clamp(float(v), 0.0, 100.0) for v in values][-width:]
    taken = len(samples)
    samples = [0.0] * (width - taken) + samples

    steps = height * 8
    # Same as graph_rows: zero draws nothing, rather than a floor that reads
    # as activity. The two styles have to agree - box.conf picks between them.
    heights = [int(round(v * steps / 100.0)) for v in samples]
    if floor and taken:
        heights[-taken:] = [h or 1 for h in heights[-taken:]]
    tallest = max(heights) if heights else 0

    blank = [(" ", None, False)] * width
    rows = []
    for r in range(height):
        base = steps - 8 * (r + 1)
        empty = tallest <= 0
        if tallest <= base and not (empty and r == height - 1):
            rows.append(blank)
            continue
        color = row_color(grad, height, r)
        if empty:                                   # the baseline, alone
            rows.append([(BLOCK_FILL[1], dim(stops[0]), False)] * len(heights))
            continue
        rows.append([(BLOCK_FILL[clamp(h - base, 0, 8)], color, False)
                     for h in heights])
    return rows


def graph_rows(values, width, height, stops, floor=False):
    """btop's braille graph: 2 samples per column, 4 dot rows per line.

    Returns `height` rows of (char, colour, bold) cells, top row first,
    coloured by vertical position the way btop colours its graphs - shaped so a
    row drops straight into a box grid.

    `floor` lights at least one dot for every sample taken - a carpet, for
    the machine graphs (2026-10-01, asked for "more animated"): a
    cpu at 10% is under one dot in a two-row square, and was drawn as nothing.
    Only for samples actually taken: the padding before the first one stays
    empty, so a series still reads as filling in from the right. Not for the
    burn graph, whose zero has to read as quiet - see below.
    """
    if width <= 0:
        return [[] for _ in range(height)]      # see block_rows
    if GRAPH_SYMBOL == "block":
        return block_rows(values, width, height, stops, floor)
    grad = gradient(stops)
    # Slice first, clamp second. The series is far longer than the graph -
    # 1024 samples kept against about 150 drawn - and clamping the whole of it
    # to throw away six sevenths was the single most-called function in a
    # frame: 2078 clamp() calls, most of them on points no column would ever
    # show.
    samples = [clamp(float(v), 0.0, 100.0) for v in values[-(width * 2):]]
    taken = len(samples)
    samples = [0.0] * (width * 2 - taken) + samples

    dots = height * 4
    # No floor under this. It used to be max(1, ...), which lit the bottom dot
    # row for a sample of zero - so a graph that had measured nothing, or had
    # measured nothing but silence, drew a solid line along its own floor and
    # read as work. Measured: a series of plain zeros came out as forty
    # columns of "⣀". The padding above feeds this zeros for every sample not
    # taken yet, so the same floor also filled the whole width the moment the
    # window opened. A rate of nothing is now nothing drawn, and the graph can
    # say "quiet" - which is half of what a rate graph is for.
    heights = [int(round(v * dots / 100.0)) for v in samples]
    if floor and taken:
        heights[-taken:] = [h or 1 for h in heights[-taken:]]
    tallest = max(heights)

    # The floor, drawn only when the series reaches nothing anywhere: both
    # bottom dots, in the gradient's low stop taken down towards the
    # background. It says the graph is there and this is where zero is, which
    # an empty box cannot say.
    #
    # Only when *everything* is zero, because mixing it with data on the same
    # row put two blues side by side that mean different things - a vivid
    # column is a measurement, a dark one is the absence of one - and the
    # boundary between them crawls right to left as the EMA decays. Measured
    # with a 44-column graph: still all vivid after 40s of silence, one dark
    # column at 90s, all dark at 150s. That minute of half-and-half read as a
    # fault rather than as a reading.
    floor_char = BRAILLE[BRAILLE_LEFT_FILL[1] | BRAILLE_RIGHT_FILL[1]]
    floor_color = dim(stops[0])
    last = height - 1
    # Nothing measured anywhere: the whole bottom row is floor. Otherwise the
    # graph draws what it has and the gaps stay empty.
    empty = tallest <= 0

    blank = [(BRAILLE[0], None, False)] * width
    rows = []
    for r in range(height):
        base = dots - 4 * (r + 1)      # dots below this row
        # The bottom row is always drawn: it carries the baseline even when
        # the series reaches nothing at all.
        if tallest <= base and not (empty and r == last):
            rows.append(blank)          # nothing reaches this high
            continue
        color = row_color(grad, height, r)
        row = []
        for c in range(0, width * 2, 2):
            left = heights[c] - base
            right = heights[c + 1] - base
            if empty:
                row.append((floor_char, floor_color, False))
                continue
            row.append((BRAILLE[
                BRAILLE_LEFT_FILL[0 if left < 0 else 4 if left > 4 else left]
                | BRAILLE_RIGHT_FILL[0 if right < 0 else 4 if right > 4 else right]
            ], color, False))
        rows.append(row)
    return rows


def _column_bits(dots):
    """A cell's sub-column lit as a run of bits, bottom dot first, turned into
    the glyph's own bits: one lookup per cell for a column lit from the top as
    often as from the bottom."""
    return tuple(sum(bit for i, bit in enumerate(dots) if v >> i & 1)
                 for v in range(1 << len(dots)))


# Braille's left and right sub-columns, bottom dot first.
BRAILLE_COLUMN = (_column_bits((0x40, 0x04, 0x02, 0x01)),
                  _column_bits((0x80, 0x20, 0x10, 0x08)))
# The block fallback, by halves: lower, upper, both. Eighths only exist
# growing up from the bottom, and the lower half of the graph grows down.
BLOCK_HALVES = (" ", "▄", "▀", "█")


def mirror_rows(above, below, width, height, above_stops, below_stops):
    """btop's net graph in one box: `above` grows up from the middle, `below`
    down from it - download and upload (2026-10-01, asked for).

    Percentages like graph_rows, each scaled to its half of the box and
    floored: every sample taken lights the dot next to the middle, so the two
    carpets meet as a centre line. Nothing taken yet draws that line in the
    baseline's dimmed colour. A row is coloured by its distance from the
    middle; with an odd number of rows the middle one is shared, and a cell
    there takes the colour of the half that lights more of it.
    """
    if width <= 0:
        return [[] for _ in range(height)]      # see block_rows
    if GRAPH_SYMBOL == "block":
        per_row, columns, glyphs = 2, ((0, 1, 2, 3),), BLOCK_HALVES
    else:
        per_row, columns, glyphs = 4, BRAILLE_COLUMN, BRAILLE
    per_cell = len(columns)
    n = width * per_cell
    middle = height * per_row // 2

    def lit(values):
        taken = [max(1, int(round(clamp(float(v), 0.0, 100.0) * middle / 100.0)))
                 for v in values[-n:]]
        return [0] * (n - len(taken)) + taken

    ups, downs = lit(above), lit(below)
    empty = not any(ups) and not any(downs)
    if empty:
        ups = downs = [1] * n
    # Each sample as a column of `height * per_row` bits, bit 0 at the bottom.
    up_bits = [((1 << h) - 1) << middle for h in ups]
    down_bits = [((1 << h) - 1) << (middle - h) for h in downs]
    stops = (above_stops, below_stops)
    grads = (gradient(above_stops), gradient(below_stops))
    half = (height + 1) // 2                    # rows each way, the middle one included
    mask = (1 << per_row) - 1
    rows = []
    for r in range(height):
        base = per_row * (height - 1 - r)       # levels below this row
        if base >= middle:
            side, k = 0, (base - middle + per_row - 1) // per_row
        elif base + per_row <= middle:
            side, k = 1, (middle - base - 1) // per_row
        else:
            side, k = None, 0
        # As row_color: a half one row high has no axis, so its midpoint.
        at = 50 if half == 1 else int(round(k * 100 / (half - 1)))
        row = []
        for c in range(0, n, per_cell):
            bits = mine = 0
            for sub in range(per_cell):
                u = (up_bits[c + sub] >> base) & mask
                d = (down_bits[c + sub] >> base) & mask
                bits |= columns[sub][u | d]
                if side is None:
                    mine += bin(d).count("1") - bin(u).count("1")
            if not bits:
                row.append((glyphs[0], None, False))
                continue
            which = side if side is not None else (1 if mine > 0 else 0)
            color = dim(stops[which][0]) if empty else grads[which][at]
            row.append((glyphs[bits], color, False))
        rows.append(row)
    return rows


def box_groups(value):
    """A header side as a list of ┐…┌ groups. A bare string is one group, and
    an empty one is no group at all - a box that says what it is elsewhere
    gets a plain corner."""
    if isinstance(value, str):
        return [value] if value else []
    return [t for t in (value or []) if t]


def box_top(width, title, right_title=None, center=False, bottom=False,
            indent=0, corners=True, gap=None):
    """btop's box header: ╭─┐title┌────...────┐right┌╮, or a plain corner when
    the box says what it is somewhere else.

    `indent` holds that many columns of "─" between the corner and the first
    group, for a border anchored left rather than centred: without it the
    text starts against the corner while the header above it sits in from
    both sides, and the two borders of one window read as two different
    things. The fill on the right shrinks by the same amount, so the groups
    keep their columns and nothing else moves. Right-hand groups get the same
    margin before the closing corner, so a border carrying both reads the same
    from either end.

    `gap` sets the right-hand groups that many columns of "─" after the
    left-hand ones instead of against the closing corner, and the fill goes
    after them. None pushes them to the corner.

    `bottom` turns the corners over so the same line can *close* a box -
    ╰─┐title┌────...────┐right┌╯ - instead of opening a second one. The
    machine line used to be a box_top below a finished box, which drew a frame
    that was opened and never shut.

    Either side may be a string or a list, and a list gives each entry its own
    ┐…┌ group - the way the cpu box parks its figures next to the clock
    instead of spreading them across the box.

    `center` puts everything the header says in one ┐…┌ group in the middle of
    the border, the entries joined by " - ": ╭────┐first - second┌────╮. A
    header at both ends reads as two labels on one line, and what these boxes
    say is one sentence about one thing.
    """
    lefts, rights = box_groups(title), box_groups(right_title)
    if center:
        # Centred, and the groups it was handed stay groups:
        # ╭──┐first┌─┐second┌──╮. Whether two facts share a group or get one
        # each is the caller's decision, because it is a decision about
        # meaning. The gpu and cpu boxes say one thing about one piece of
        # hardware and hand their figures over as a single run; the claude box
        # keeps whose machine it is running on apart from what the AI is
        # doing, because reading those as one string invites the eye to tie
        # the model to the hostname.
        #
        # Each group is a run of facts joined by " - ", and when the header is
        # too long for the border it loses its last fact, then the one before
        # it - not its last characters.
        #
        # A cut at a character boundary does not shorten the last fact, it
        # replaces it: a machine named homeserver reads as homeser, a display
        # mode of "1920x1080 60Hz" as "1920x1", and nothing on screen says either
        # one was cut. Both were seen the day the top strip went from 84-column
        # boxes to 64 (a font size raised from 17 to 22), and a
        # header that quietly renames the machine is worse than one that
        # doesn't mention it. Leaving a fact out is what every box here already
        # does with a reading it hasn't got.
        #
        # The end goes first because that is the corner opposite - where what
        # the box is *not* about sits: the display mode beside the card, the
        # clock beside the model. So the last group empties before the one in
        # front of it is touched, and a group that empties takes its ┐…┌ away
        # with it rather than leaving an empty pair of brackets on the border.
        # The last fact standing is kept whatever its length, and trimmed below
        # as a last resort rather than dropped: a box with a bare border says
        # less than one with a cut name in it.
        groups = [[s for s in text.split(" - ") if s] for text in lefts + rights if text]
        # Two corners, and ─┐ … ┌ around each group: three columns a group.
        room = width - 2
        while (group_room(groups) > room
               and sum(len(g) for g in groups) > 1):
            for group in reversed(groups):
                if group:
                    group.pop()
                    break
        lefts = [" - ".join(g) for g in groups if g]
        rights = []
    # Groups are separated by a bar, not bracketed by notches. It used to be
    # ╭─┐first┌─┐second┌╮, two corner pieces per group butting against each
    # other; it is now ╭─ first │ second ─╮, one rule standing between them.
    # Same cost either way - three columns a group - so the change is
    # appearance only and header_width still measures it right: the run before
    # the first group is two columns, each separator three, and one space
    # closes the last, which comes to 3n.
    start, end = ("╰", "╯") if bottom else ("╭", "╮")
    if not corners:
        # A rule with no box to open or close: see OUTER_FRAME.
        start = end = " "
    # A horizontal rule between groups, in line with the border it sits in,
    # rather than a bar standing across it. Tried in order on 2026-09-22:
    # ┐…┌ notches around each group, then a full │, then half a one (╷ above,
    # ╵ below), then this.
    #
    # It is the same glyph as the fill, so the border reads as one continuous
    # rule with the groups laid along it - which is the point, and also the
    # thing to watch: the machine line joins its own readings with an ASCII
    # "-", so that line now carries two kinds of dash. The box-drawing one is
    # the wider mark and separates components; the ASCII one separates
    # readings inside a component.
    BAR = "─"

    def run(cells, texts, lead):
        for i, text in enumerate(texts):
            cells.add(lead if i == 0 else " %s " % BAR, BOX_COLOR, True)
            cells.add(text, TITLE_COLOR, False)
        if texts:
            cells.add(" ", BOX_COLOR, True)

    c = Cells().add(start, BOX_COLOR, True)
    if indent and not center:
        c.add("─" * indent, BOX_COLOR, True)
    run(c, lefts, "─ ")
    tail = Cells()
    run(tail, rights, "─ ")
    if indent and not center and rights:
        tail.add("─" * indent, BOX_COLOR, True)
    tail.add(end, BOX_COLOR, True)
    fill = width - c.width - tail.width
    if fill < 0:
        # Doesn't fit: trim rather than overflowing the row - the leading
        # left-hand group first, then the leading right-hand one, dropping each
        # once it has nothing left to give. Every pass loses at least one
        # character, so this ends; with nothing left to trim the box gets a
        # bare border. Trimmed text is rstripped so a cut landing mid-separator
        # doesn't leave a space hard up against the group's closing ┌.
        if lefts:
            head = lefts[0][:max(0, len(lefts[0]) + fill)].rstrip()
            return box_top(width, ([head] if head else []) + lefts[1:],
                           right_title if not center else None, center, bottom,
                           indent, corners, gap)
        if rights:
            head = rights[0][:max(0, len(rights[0]) + fill)].rstrip()
            return box_top(width, title, ([head] if head else []) + rights[1:],
                           center, bottom, indent, corners, gap)
        return Cells().add((start + "─" * (width - 2) + end)[:max(0, width)],
                           BOX_COLOR, True)
    if center:
        # Rebuilt rather than padded, because the fill has to go on both sides
        # of the group and `c` already starts with the corner. The group
        # opens with "─ " and closes with " " alone, so its text already
        # stands one column right of the run's middle: the fill before it is
        # one shorter to make up for it, and where the two sides cannot be
        # equal the odd column goes to the right. It was `fill // 2`, which
        # did the opposite - "╭── cpu ─╮", found on screen 2026-09-30.
        head = max(0, (fill - 1) // 2)
        out = Cells().add(start, BOX_COLOR, True).add("─" * head, BOX_COLOR, True)
        run(out, lefts, "─ ")
        out.add("─" * (fill - head), BOX_COLOR, True)
        return out.add(end, BOX_COLOR, True)
    if gap is not None and rights and fill > gap:
        # The same pieces as `tail`, with the fill after the right-hand
        # groups rather than in front of them - it joins the margin there.
        c.add("─" * gap, BOX_COLOR, True)
        run(c, rights, "─ ")
        c.add("─" * (fill - gap + (indent if not center else 0)), BOX_COLOR, True)
        return c.add(end, BOX_COLOR, True)
    c.add("─" * fill, BOX_COLOR, True)
    return c.extend(tail)


def group_room(groups):
    """The columns the ┐…┌ groups themselves take, corners excluded.

    Each group costs its text plus the "─┐" that opens it and the "┌" that
    closes it. Written once and used both by box_top, which lays them out, and
    by header_width, which measures them before anything is laid out.
    """
    return sum(len(" - ".join(g)) + 3 for g in groups if g)


def header_width(groups):
    """The columns a centred header wants, borders included.

    box_top's own arithmetic, kept beside it so a header cannot be measured one
    way and drawn another: two corners plus three columns of bracket around
    each group. A header with nothing to say is a plain corner - two columns.

    This is what lets a header size itself to what it has to say rather than
    to the room it happens to be given.
    """
    return 2 + group_room([[g] for g in groups if g])


def box_bottom(width, corners=True):
    c = Cells()
    if corners:
        c.add("╰" + "─" * (width - 2) + "╯", BOX_COLOR, True)
    else:
        c.add(" " + "─" * (width - 2) + " ", BOX_COLOR, True)
    return c


def graph_box(width, height, title, series, stops, right=None, floor=False):
    """A small framed graph, as rows of Cells `width` wide: the boxes view's
    squares. `series` is percentages, like graph_rows; an empty one draws the
    baseline, which says the graph is there and nothing has been measured.
    Its title, and `right` after it, centred in the top border, as every
    border of that view is. `floor` as graph_rows."""
    return _boxed(width, title, right,
                  graph_rows(series or [], width - 2, max(0, height - 2), stops,
                             floor))


def mirror_box(width, height, title, above, below, above_stops, below_stops):
    """graph_box for mirror_rows: the net square."""
    return _boxed(width, title, None,
                  mirror_rows(above or [], below or [], width - 2,
                              max(0, height - 2), above_stops, below_stops))


def _boxed(width, title, right, graph):
    rows = [box_top(width, title, right, center=True)]
    for r in graph:
        rows.append(Cells().add("│", BOX_COLOR, True).add_cells(r)
                    .add("│", BOX_COLOR, True))
    rows.append(box_bottom(width))
    return rows


def format_uptime(seconds):
    seconds = int(seconds)
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    clock = f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{days}d {clock}" if days else clock


def human_gigs(value):
    gigs = value / SIZE_BASE ** 3
    return f"{gigs:.1f}" if gigs < 100 else f"{gigs:.0f}"


def stats_capacity(height):
    """How many stat rows fit while leaving the graph visible above and below."""
    return max(1, height - 6)


# No stat row's label (GPU, VRAM, FREQ, ...) is anywhere near this long; the
# cap is here so one odd label can't squeeze the meters out of the row.
STAT_LABEL_MAX = 18


# A stat row's sparkline. Named rather than inline because a caller has to
# thin its series down to what will actually be drawn, and braille packs two
# samples into every cell - so this is five columns and ten samples.
STAT_GRAPH_W = 5
# The value column, pinned rather than measured from the values present: a
# column that sized itself would shift the meters every time a figure gained
# a digit, which is the trembling the machine line had.
#
# Eight and not twelve, since 2026-09-22: twelve left eight blank columns
# between the percentage and its value, and nothing needs them. Eight is the
# longest thing this box can put there - "100.0k/m", the Burn row at a hundred
# thousand tokens a minute, until 2026-10-26; it says the block's tokens in
# thousands since, "1251k", a hundred million before it needs eight
# ("100000k"); durations top out at "11d13h" (six) and the
# session words at "waiting" (seven, since 2026-10-26). A longer status than
# that would be cut, which is the price of the four columns.
STAT_RIGHT_W = 8

def stats_layout(specs, width, right_w=None):
    """Column widths shared by every stat row, so meters and values line up
    the way btop's per-core rows do.

    `right_w` pins the value column instead of measuring it from the values
    present, which is what keeps the top strip from shifting under itself."""
    if right_w is None:
        right_w = max((len(s["right"]) for s in specs), default=0)
    right_w = min(right_w, max(4, width // 3))
    label_w = clamp(max((len(s["label"]) for s in specs), default=4),
                    4, min(STAT_LABEL_MAX, max(4, width // 3)))
    graph_w = STAT_GRAPH_W if any(s.get("graph") for s in specs) else 0
    def meter_of(gw):
        # LABEL _ meter _ pct _ [graph _] right
        return width - (label_w + 1 + 1 + 4 + 1 + (gw + 1 if gw else 0) + right_w)
    meter_w = meter_of(graph_w)
    if meter_w < 4 and graph_w:
        graph_w = 0
        meter_w = meter_of(0)
    while meter_w < 4 and right_w > 4:
        right_w -= 1
        meter_w = meter_of(graph_w)
    return max(1, meter_w), graph_w, right_w, label_w


def stat_row(spec, width, layout):
    """One inner-box row: LABEL <meter> <pct> <graph> <value>."""
    meter_w, graph_w, right_w, label_w = layout
    pct_text = spec.get("pct_text")
    if pct_text is None:
        pct_text = f"{spec['pct']:3.0f}%"

    label = spec["label"]
    if len(label) > label_w:
        label = label[:label_w - 1] + "…"

    c = Cells()
    c.add(label.ljust(label_w), MAIN_FG)
    c.add(" ")
    c.add_cells(meter_cells(spec["pct"], meter_w, spec["stops"]))
    c.add(" ")
    c.add(pct_text.rjust(4), MAIN_FG)
    if graph_w:
        c.add(" ")
        graph = spec.get("graph")
        if graph:
            c.add_cells(graph_rows(graph, graph_w, 1, spec.get("graph_stops", CPU_GRAD))[0])
        else:
            c.add(" " * graph_w)
    c.pad_to(width - right_w - 1)
    c.add(" ")
    stops = spec.get("right_stops")
    color = gradient(stops[0])[clamp(int(stops[1]), 0, 100)] if stops else MAIN_FG
    c.add(spec["right"][:right_w].rjust(right_w), color)
    return c.pad_to(width).truncate(width)


# grid_row_html's answers by row. Most rows of a frame are the rows of the
# frame before - the header but for its clock, the frame of the meters, the
# blank ones - and a row's markup is a function of its cells alone. Hashing
# the cells is a tenth of the cost of merging them. Emptied when it outgrows
# a few frames' worth, so rows that went by (a graph scrolling) do not pile up.
_ROW_MARKUP = {}


def grid_row_html(row):
    key = tuple(row)
    markup = _ROW_MARKUP.get(key)
    if markup is None:
        if len(_ROW_MARKUP) > 512:
            _ROW_MARKUP.clear()
        markup = _ROW_MARKUP[key] = _grid_row_html(row)
    return markup


def _grid_row_html(row):
    """Merge a grid row's cells into styled runs.

    The colour and the weight are compared one at a time rather than as a
    pair: this runs over every cell of every box - some 8500 of them a frame -
    and packing two of them into a tuple to compare it costs an allocation
    each time, 0.12ms of a frame for nothing gained.

    A cell with nothing to draw (INKLESS) joins whatever run it falls in,
    whatever its own colour and weight, and blanks at the start of a run
    take the style of the first cell that draws. Not for tidiness: what
    Pango pays for is a run in the bold face next to one in the regular face
    - every border is bold, everything inside it is not - and not the runs
    themselves. Measured 2026-10-19 on the boxes view at the 88x59 grid a
    full-height tile gives: 834 bold runs among 1732, laid out in 18.4 ms;
    the same text all bold, or all regular, in 4.2. A blank between two
    borders, or a row of empty braille between the two sides of a square,
    is one alternation less. Laid out in 6.1 ms after this, 4.3 -> 2.6 ms at
    the size the window opens at, and identical to the pixel under the
    Vulkan and GL renderers (162 frames rendered both ways); only the cairo
    fallback, which rounds each run's position, moves an edge by a subpixel.
    """
    out = []
    buf = []
    current = None
    current_bold = False
    inked = False                    # does buf hold anything that draws?
    for ch, color, bold in row:
        if ch in INKLESS:
            buf.append(ch)
            continue
        if color != current or bold != current_bold:
            if inked:
                out.append(styled("".join(buf), current, current_bold))
                buf = []
            current, current_bold = color, bold
        buf.append(ch)
        inked = True
    if buf:
        out.append(styled("".join(buf), current, current_bold))
    return "".join(out)


# Cells that put no ink down in any face or colour: the space (written as a
# no-break space), and the empty braille cell every graph is padded with.
INKLESS = frozenset((" ", " ", "⠀"))


def put_row(grid, y, x, cells):
    """Stamp a built row into the grid, one cell per character - a run at a
    time, by slice, whatever of it falls inside the row."""
    if not 0 <= y < len(grid):
        return
    row = grid[y]
    n = len(row)
    for chunks, color, bold in cells.parts:
        text = "".join(chunks)
        end = x + len(text)
        lo, hi = max(x, 0), min(end, n)
        if lo < hi:
            row[lo:hi] = [(ch, color, bold) for ch in text[lo - x:hi - x]]
        x = end


def render_stats_box(title, specs, graph, width, height,
                     inner_title="", right_title=None, outer_right=None,
                     graph_stops=None, center_header=False, graph_label=None,
                     graph_note=None, header_indent=0, header_gap=None):
    """A btop-styled box: usage graph filling the whole box, with a block of
    meters laid over it - the construction btop uses for its cpu box, whose
    core box also floats on top of a full-box graph.

    `graph` None draws no graph at all, which is not the same as an empty
    series: an empty one still draws its baseline, the way a box whose history
    has not been collected yet should. No specs draws no inner box. Together
    they give a bare frame, which is what a box with nothing in it yet wants
    to be.

    `graph_stops` colours that graph. It defaults to the load gradient the cpu
    and gpu boxes use; a box whose meters run on another gradient passes its
    own, so the graph and the meters over it read as one thing.

    `graph_label` is written over the graph's top row, against the right-hand
    border - where the drawing reaches only at its own peak, so the text sits
    on empty cells almost always. It says how high the line is standing right
    now, which is the one thing a graph scaled to its own maximum cannot show
    by itself.

    `graph_note` sits on the same row, centred, and is for a line that belongs
    under the header rather than to the drawing - who and where this is. Drawn
    in TITLE_COLOR, the same grey the header's own groups take, so it reads as
    a caption and not as a reading. It is dropped rather than shortened where
    the box is too narrow to hold it clear of `graph_label`: a caption that
    collides with a figure is worse than no caption.
    """
    inner_w, inner_h = width - 2, height - 2
    specs = specs[:stats_capacity(height)]
    stats_w = min(inner_w, clamp(inner_w - 4, STATS_MIN_W, STATS_MAX_W))
    stats_w -= 1 - stats_w % 2   # odd, so the two core columns divide evenly
    stats_h = len(specs) + 2
    layout = stats_layout(specs, stats_w - 2, STAT_RIGHT_W)

    grid = [[(" ", None, False)] * width for _ in range(height)]

    if graph is not None:
        for r, row in enumerate(graph_rows(graph, inner_w, inner_h,
                                           graph_stops or CPU_GRAD)):
            grid[1 + r][1:1 + inner_w] = row

    if graph is not None and graph_label:
        # Right-aligned, one column clear of the border, and drawn before the
        # frame below so that the inner box would win if the two ever met.
        x = max(1, width - 1 - len(graph_label))
        put_row(grid, 1, x, Cells().add(graph_label[:width - 2], MAIN_FG))

    if graph_note:
        # Centred on the same row, and only where it fits with room to spare:
        # `graph_label` owns the right-hand end of this row, so the note has
        # to stop clear of it. Measured in columns rather than trusted - the
        # note is a name and a hostname, and neither is a fixed width.
        note = graph_note[:width - 2]
        x = max(1, 1 + (width - 2 - len(note)) // 2)
        right_edge = width - 1 - (len(graph_label) if graph_label else 0)
        if x + len(note) < right_edge:
            put_row(grid, 1, x, Cells().add(note, TITLE_COLOR))

    put_row(grid, 0, 0, box_top(width, title, outer_right, center_header,
                                indent=header_indent, corners=OUTER_FRAME,
                                gap=header_gap))
    put_row(grid, height - 1, 0, box_bottom(width, OUTER_FRAME))
    if OUTER_FRAME:
        for r in range(1, height - 1):
            grid[r][0] = ("│", BOX_COLOR, True)
            grid[r][width - 1] = ("│", BOX_COLOR, True)
    if specs:
        y0 = 1 + max(0, (inner_h - stats_h) // 2)
        x0 = 1 + max(0, (inner_w - stats_w) // 2)
        put_row(grid, y0, x0, box_top(stats_w, inner_title, right_title))
        for i, spec in enumerate(specs):
            row = Cells().add("│", BOX_COLOR, True)
            row.extend(stat_row(spec, stats_w - 2, layout))
            row.add("│", BOX_COLOR, True)
            put_row(grid, y0 + 1 + i, x0, row)
        put_row(grid, y0 + stats_h - 1, x0, box_bottom(stats_w))

    return [grid_row_html(row) for row in grid]


def freq_text(freq, freq_max=None):
    """A clock speed in the unit its own size calls for, over its maximum when
    one is known - the "used/total" shape the rest of the wallpaper uses.

    The space before the unit is there because this now sits in a box header
    next to the gpu box's own clock, and the two were written differently -
    "4.0/4.9GHz" against "20 MHz" - on the same row of the screen.
    """
    unit, scale = ("GHz", 1000.0) if max(freq, freq_max or 0) >= 1000 else ("MHz", 1.0)
    digits = 1 if scale > 1 else 0
    text = f"{freq / scale:.{digits}f}"
    if freq_max:
        text += f"/{freq_max / scale:.{digits}f}"
    return text + " " + unit
