#!/usr/bin/env python3
"""Build the application icon from source.png - a development tool.

install.sh never runs this: it copies the PNGs written here, so the machine
being installed on needs no imaging library. Run it again after changing
source.png, then ./install.sh.

The source is a light-grey bat on a dark tile, 474x355 and without alpha.
Its two tones are far apart (background under 90 of luminance, the bat at
187, next to nothing in between), so the bat is lifted out by luminance
alone - a soft ramp between the two, which keeps the anti-aliased edge.

Everything this writes is that bat, white, on nothing:

- bat.png, cut to its own outline, which the window paints left of
  user@host. install.sh puts it beside the modules.
- hicolor/<size>/apps/org.totorock.batmonitor.png, the same bat centred on
  a transparent square: the icon of the menu entry, and through it of the
  title bar and the taskbar.

The icon was the bat on a grey tile until 2026-09-28, kept because a light
shape on its own vanishes on a light panel. This desktop is Breeze Dark, and
the bare bat was asked for; a light theme is where to look first if it ever
goes missing.

    python3 src/icons/make_icons.py      # needs Pillow
"""
import os

from PIL import Image, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = "org.totorock.batmonitor"        # the GTK application id, on purpose
SIZES = (16, 22, 24, 32, 48, 64, 128, 256, 512)

BACKGROUND = 90                          # luminance at or under: the tile
BAT = 187                                # luminance of the bat itself
COLOUR = (255, 255, 255)                 # white, as asked
MARK_WIDTH = 512                         # drawn at about 35 px; mipmapped down
# Share of the square's width the bat spans. It is twice as wide as it is
# tall, so width is what limits it; a hair of margin keeps the wing tips off
# the edge, where some panels clip.
ICON_WIDTH = 0.96


def bat_mask():
    grey = Image.open(os.path.join(HERE, "source.png")).convert("L")
    ramp = [max(0, min(255, round((v - BACKGROUND) * 255 / (BAT - BACKGROUND))))
            for v in range(256)]
    mask = grey.point(ramp)
    left, top, right, bottom = mask.point(lambda v: 255 if v > 128 else 0).getbbox()
    return mask.crop((left - 2, top - 2, right + 2, bottom + 2))


def sharpen(mask):
    """Scaled up from a 330-pixel-wide bat, the edge comes out soft; a curve
    through the middle grey gives it back its line without losing the
    anti-aliasing."""
    return mask.point(lambda v: max(0, min(255, round((v - 64) * 255 / 128))))


def mark():
    """The bat alone: COLOUR on transparent, cut to its outline."""
    mask = bat_mask()
    height = round(mask.height * MARK_WIDTH / mask.width)
    mask = sharpen(mask.resize((MARK_WIDTH, height), Image.LANCZOS)
                   .filter(ImageFilter.GaussianBlur(0.5)))
    out = Image.new("RGBA", (MARK_WIDTH, height), COLOUR + (0,))
    out.putalpha(mask)
    return out.crop(mask.getbbox())


def icon(bat, size):
    """The bat centred on a transparent square of `size`."""
    width = round(size * ICON_WIDTH)
    height = max(1, round(bat.height * width / bat.width))
    out = Image.new("RGBA", (size, size), COLOUR + (0,))
    out.alpha_composite(bat.resize((width, height), Image.LANCZOS),
                        ((size - width) // 2, (size - height) // 2))
    return out


def main():
    bat = mark()
    path = os.path.join(HERE, "bat.png")
    bat.save(path, optimize=True)
    print(path)
    for size in SIZES:
        out = os.path.join(HERE, "hicolor", "%dx%d" % (size, size), "apps")
        os.makedirs(out, exist_ok=True)
        path = os.path.join(out, NAME + ".png")
        icon(bat, size).save(path, optimize=True)
        print(path)


if __name__ == "__main__":
    main()
