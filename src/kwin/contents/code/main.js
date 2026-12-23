// Places a batmonitor window under the konsole that asked for it, and lets
// go of it the moment you move it.
//
// A KWin script has no files, no arguments and no way to be told anything, so
// the pairing rides in the one thing it can read: the box's own caption,
// which carries the pid of the konsole that started it. Where that pid owns
// more than one window - konsole runs them all in one process unless started
// with --separate - the active one wins, which is the one the user just typed
// "claude" into.
//
// The anchoring is a convenience, not a cage. The box is an ordinary window:
// it shows in the taskbar, the pager and alt-tab, it can be minimised and
// brought back like anything else, and dragging it anywhere on the desktop
// detaches it for good - the konsole gets its rows back and the box stops
// being told where to live. It used to be skipTaskbar/skipPager/skipSwitcher,
// which made "minimise" a one-way door: the window went away with nothing
// left anywhere to click on to bring it back.
const PREFIX = "batmonitor #";
// Between the box and the konsole, and between the box and whatever is below
// it. Without it the box sits flush against the panel and reads as part of it.
const GAP = 6;
// A konsole is never shortened below this: a terminal with four rows left is
// worse than a box that overlaps it.
const MIN_HOST = 320;
// How far the box has to have drifted from where we put it before we call it
// a move by hand. Big enough not to fire on a rounding difference between
// what we asked for and what KWin granted, small enough that any real drag
// crosses it at once.
const DRIFT = 8;
// While the konsole is being dragged, how far past KWin's window snap zone
// the box rides under it. See dragGap().
const DRAG_SLACK = 20;

// How far under the konsole the box rides while the konsole is dragged. KWin
// snaps a dragged window's bottom edge onto the top edge of any window within
// windowSnapZone of it (10 px here), and at GAP the box was always inside
// that zone: one motion event snapped the konsole down onto the box, the box
// was put back GAP lower, the next event let go of it. Measured 2026-10-16,
// the konsole at y 441, 433, 439, 431, 437 while the hand moved it up two
// pixels - shaking for the whole drag. Past the zone by DRAG_SLACK, a drag
// snaps only if a single motion event carries it further down than that.
// The box closes back to GAP on the drop.
function dragGap() {
    const zone = (typeof options !== "undefined" && options.windowSnapZone) || 0;
    return zone > 0 ? zone + DRAG_SLACK : GAP;
}

function anchor(box, host) {
    // Before anything else: is the room the box would take the host's to give?
    //
    // place() below makes space by shortening the konsole, which is fair - the
    // box belongs to that terminal and is paid for out of it. That only works
    // where the space under the konsole is the konsole's own. On a tiled
    // desktop it is not. Measured 2026-09-22 on this machine, three konsoles
    // in a 2x2: the host ended at y=772 with another konsole starting at
    // exactly 772, so place() looked at the work area, found 772+304 well
    // inside 1392, took nothing off the host, and dropped the box on the
    // neighbour. Whatever moved it afterwards read as a drag and let it go -
    // which is how the box ended up loose in the middle of the screen.
    //
    // Three answers were on the table. Shorten the host anyway, and the box
    // covers a terminal that never agreed to it. Pin the box to the bottom of
    // the screen, and it is no longer under the terminal it belongs to. Or
    // leave it alone: the box opens as an ordinary window, and whoever wants
    // it somewhere puts it there - resizing the konsole first, if an anchored
    // one is what they want. That is the one taken, on 2026-09-22.
    //
    // Deliberately decided once, here, and never revisited: a box that
    // re-anchored the moment the neighbour moved would be snatched out from
    // under the hand that had just placed it.
    if (roomTaken(box, host)) { return; }
    // What we have taken off the konsole's height to make room, so it can be
    // given back when the box closes or is pulled away. Kept as an amount and
    // not as the old height: the user may have resized the window in between,
    // and restoring an absolute height would undo that too.
    let taken = 0;
    // frameGeometry assignments come back as frameGeometryChanged, which is
    // what this is connected to. Without the guard, moving the konsole once
    // sets off a loop of the two windows shoving each other down the screen.
    let placing = false;
    // The geometry we last asked for, as KWin granted it. What the box is
    // found at later, and is not this, is the user having moved it.
    let wanted = null;
    let detached = false;
    // The konsole is being moved by hand (not resized): set when KWin starts
    // the drag, cleared on the drop.
    let carried = false;
    // The konsole's height when the drag started.
    let carriedFrom = 0;
    // The height last asked of the konsole, until it has taken it:
    // { from: its height then, to: the height asked }. The konsole is a
    // Wayland client and resizes once it has drawn at the new size, a frame
    // or more after the request; frameGeometry gives the old height until
    // then. Read as it stood, the next place() in that frame - the box's own
    // resize comes back as one - found the konsole still too tall, shortened
    // it again to the same height and counted the loan twice. Measured
    // 2026-10-16 under a konsole tiled to the full height: lent 270, counted
    // 540, and closing the box after a drag gave it 540 back. Invisible
    // while the konsole stays put - the room under it is then exactly what
    // was lent - and the drag of 2.4.1 is what made it show.
    let asked = null;

    // The konsole's geometry, with a height asked for and not yet taken
    // counted as done.
    function hostGeometry() {
        const h = host.frameGeometry;
        if (asked && Math.abs(h.height - asked.from) < 0.5) {
            return { x: h.x, y: h.y, width: h.width, height: asked.to };
        }
        asked = null;
        return h;
    }

    // `dropped`: the konsole has just been let go of after a drag.
    function place(dropped) {
        if (placing || detached || !host || !box) { return; }
        placing = true;
        try {
            const area = workspace.clientArea(KWin.MaximizeArea, host);
            const floor = area.y + area.height - GAP;   // panels already out
            const b = box.frameGeometry;
            let h = hostGeometry();
            const need = b.height + GAP;
            // The konsole is being dragged: carry the box along and touch
            // nothing else, even if that takes it past the bottom of the
            // screen for a moment. The room-making below is for a box that
            // has to fit; run on every motion event of a drag, it shortened
            // the konsole instead of letting it move - measured 2026-10-16,
            // a konsole dragged 200 px down came out 371 px shorter, its top
            // sliding down while the box sat on the floor.
            if (host.move) {
                // A size change in the middle of a drag is never ours - we
                // only carry - but KWin's: a tiled konsole leaves its tile
                // as the drag starts and gets back the size it had before
                // (measured: 1128 tall in the tile, 699 once picked up). What
                // was lent was lent from the tile's height, and given back on
                // top of the restored one it made the konsole 270 px taller
                // than it ever was. The loan goes with the size it came off.
                if (carried && taken && Math.abs(h.height - carriedFrom) >= 0.5) {
                    taken = 0;
                }
                box.frameGeometry = { x: h.x, y: h.y + h.height + dragGap(),
                                      width: h.width, height: b.height };
                wanted = box.frameGeometry;
                return;
            }
            // Dropped where the box no longer fits under it: lift the pair
            // rather than shorten what was just put there. A drag is a move,
            // and comes out the size it went in. Shortening is left for a
            // konsole too tall to fit with the box anywhere on the screen.
            if (dropped && h.y + h.height + need > floor) {
                const up = Math.min(h.y + h.height + need - floor, h.y - area.y);
                if (up > 0) {
                    host.frameGeometry = { x: h.x, y: h.y - up, width: h.width,
                                           height: h.height };
                    h = hostGeometry();
                }
            }
            // Make room rather than cover it. The bottom of a terminal running
            // Claude Code is where the prompt is, and the lines under it -
            // the mode, what it is waiting for, what it just did - are the
            // ones you are reading while it works. Sitting on top of them is
            // the one place this window must not be.
            if (h.y + h.height + need > floor) {
                const shorter = floor - need - h.y;
                if (shorter >= MIN_HOST && shorter < h.height) {
                    if (host.maximizeMode) { host.setMaximize(false, false); }
                    taken += h.height - shorter;
                    asked = { from: host.frameGeometry.height, to: shorter };
                    host.frameGeometry = { x: h.x, y: h.y, width: h.width,
                                           height: shorter };
                    h = hostGeometry();
                }
            }
            let y = h.y + h.height + GAP;
            if (y + b.height > floor) { y = floor - b.height; }
            box.frameGeometry = { x: h.x, y: y, width: h.width, height: b.height };
            wanted = box.frameGeometry;          // as granted, not as asked
        } finally {
            placing = false;
        }
    }

    function giveBack() {
        if (!taken || !host) { return; }
        const area = workspace.clientArea(KWin.MaximizeArea, host);
        // A shortening still on its way counts as done, and this request
        // replaces it: given back from what the konsole is about to be.
        const h = hostGeometry();
        const room = area.y + area.height - (h.y + h.height);
        const back = Math.min(taken, room);
        taken = 0;
        asked = null;
        if (back > 0) {
            host.frameGeometry = { x: h.x, y: h.y, width: h.width,
                                   height: h.height + back };
        }
    }

    // Stop placing, then hand the rows back - in that order, and it has to be
    // that order. giveBack moves the konsole, the konsole's move comes back as
    // host.frameGeometryChanged, and that is connected to place(), which would
    // shorten it again and pocket the very rows just returned. Measured with a
    // JS harness on a fake konsole: 1380 tall, lent 222, given back 222, taken
    // again 222, left at 1158. This is the leak CLAUDE.md records as fixed by
    // moving to windowRemoved - moving there stopped KWin dropping the
    // assignment, and left this second path untouched.
    function release() {
        detached = true;
        giveBack();
    }

    // Let go: the box becomes an ordinary window of its own, wherever it has
    // just been dropped, and the konsole is made whole first. One way only -
    // nothing re-anchors it, because the pid it was paired by lives in a
    // caption the window drops seconds after it opens. Close it and start a
    // claude to get an anchored one back.
    function detach() {
        if (detached) { return; }
        release();
        box.keepAbove = false;
    }

    function drifted() {
        if (!wanted) { return false; }
        const b = box.frameGeometry;
        // Width as well as position: dragging the left or right edge moves no
        // corner this would otherwise notice. Not height - the box changes
        // that on its own when the drawing is rescaled, and the konsole is
        // meant to give up the difference.
        return Math.abs(b.x - wanted.x) > DRIFT
            || Math.abs(b.y - wanted.y) > DRIFT
            || Math.abs(b.width - wanted.width) > DRIFT;
    }

    // An ordinary window in every list a window can be in, so that minimising
    // it leaves something to click on. keepAbove holds only while it is
    // anchored: a box pinned under a terminal is part of that terminal, a box
    // you have pulled onto the desktop is not.
    box.keepAbove = true;
    box.desktops = host.desktops;
    place();
    // Follow it: moved, resized, another screen, another desktop, minimised.
    // A box that stayed put while its terminal moved would be a window about
    // nothing. Every one of these stops mattering once detached, which place()
    // and the handlers below check for themselves.
    host.frameGeometryChanged.connect(function () { place(false); });
    host.outputChanged.connect(function () { place(false); });
    // A drag of the konsole ends here, and only here: the last motion event
    // of it still has host.move set. Not a resize - a konsole pulled taller
    // keeps meeting the box as before. The box steps out of the snap zone as
    // the drag starts, before KWin's first move of it: measured, waiting for
    // that first move cost one snap, the konsole dropping 6 px under the hand.
    if (host.interactiveMoveResizeFinished) {
        host.interactiveMoveResizeStarted.connect(function () {
            carried = !!host.move;
            if (carried) {
                carriedFrom = hostGeometry().height;
                place(false);
            }
        });
        host.interactiveMoveResizeFinished.connect(function () {
            if (carried) { carried = false; place(true); }
        });
    }
    host.desktopsChanged.connect(function () {
        if (!detached) { box.desktops = host.desktops; }
    });
    host.minimizedChanged.connect(function () {
        if (!detached) { box.minimized = host.minimized; }
    });
    // The konsole closing does not close the box - it frees it. The figures in
    // it are the whole machine's, so it still has something to say with that
    // terminal gone, and there may well be other claudes running.
    host.closed.connect(detach);
    // Closed by hand: the konsole gets its rows back. release() and not
    // giveBack(), so that nothing places a window that no longer exists.
    //
    // Through workspace.windowRemoved and not through box.closed: closed
    // fires while the window is being torn down, and a frameGeometry set from
    // inside it is dropped on the floor - measured, the konsole kept the 422
    // pixels it had lent and lost more on the next open.
    workspace.windowRemoved.connect(function (w) {
        if (w === box) { release(); }
    });
    // Where KWin reports dragging outright, that is the whole of it, and the
    // drift check below is not armed at all. Measured on this machine: the
    // signal is there, and arming both detached the window the instant it
    // opened - KWin finishes its own initial placement *after* windowAdded,
    // so the box was placed at 2560,774, moved by the compositor to
    // 3785,671, and a drift check reading that as a drag let go before the
    // user had touched anything.
    const reportsDrags = !!box.interactiveMoveResizeFinished;
    if (reportsDrags) {
        box.interactiveMoveResizeFinished.connect(detach);
    }
    // One absorbed drift, for the KWin that has no such signal: the first
    // move the box makes on its own is that same initial placement, and only
    // what comes after it can be a hand.
    let settled = false;
    box.frameGeometryChanged.connect(function () {
        if (placing || detached) { return; }
        // Mid-drag the box belongs to the hand, not to the konsole. Putting it
        // back now would make it impossible to pull away in the first place.
        if (box.move || box.resize) { return; }
        if (!reportsDrags && drifted()) {
            if (settled) { detach(); return; }
            settled = true;
        }
        // Otherwise: the box changed its own height, or the compositor moved
        // it. Either way it goes back under the konsole, taller boxes taking
        // more room off it.
        place();
    });
}

// Is the strip under the konsole - the one the box would be placed into -
// already somebody else's?
//
// Measured on the host's own geometry and not on the box's: at windowAdded
// the box has whatever size the compositor gave it a moment ago, and KWin
// finishes its own placement after this runs. The strip runs from just below
// the konsole to the floor of the work area, across the konsole's width; what
// matters is whether anything is in there at all, not whether the box would
// have fitted beside it.
//
// A konsole that reaches the floor has no strip, which is the ordinary case
// and the one this returns false for at once - there, the room comes off the
// host and belongs to it.
function roomTaken(box, host) {
    const area = workspace.clientArea(KWin.MaximizeArea, host);
    const floor = area.y + area.height - GAP;   // panels already out
    const h = host.frameGeometry;
    const top = h.y + h.height + GAP;
    if (top >= floor) { return false; }
    let taken = false;
    workspace.windowList().forEach(function (w) {
        if (taken || w === box || w === host) { return; }
        // Desktops, panels and the like are not windows the box has to make
        // way for; a minimised one is not in the way at all, and neither is
        // one that lives on another virtual desktop.
        if (!w.normalWindow || w.minimized || !sharesDesktop(w, host)) { return; }
        // Nor is one nobody can see. Measured 2026-10-16: the X11 screen-cast
        // bridge (xwaylandvideobridge) keeps a 640x360 window in the middle
        // of the screen at opacity 0, and every konsole ending above it on
        // that side was left unanchored for a neighbour that was not there.
        if (w.opacity === 0) { return; }
        const g = w.frameGeometry;
        if (g.x >= h.x + h.width || g.x + g.width <= h.x) { return; }
        if (g.y >= floor || g.y + g.height <= top) { return; }
        // Below the konsole means starting where it stops, as a tile does. A
        // window that starts higher up is behind it (or over it), and the
        // strip is in it only because that window is everywhere: measured
        // 2026-10-16, a Dolphin maximised on the screen with the konsole
        // started from it floating on top - every box opened there was left
        // unanchored, for a neighbour that was not one. GAP of slack, for a
        // tiling that rounds a pixel or two the wrong way.
        if (g.y + GAP < h.y + h.height) { return; }
        taken = true;
    });
    return taken;
}

// Do two windows show on at least one common virtual desktop? An empty list
// is KWin's way of saying "all of them". Compared by id where a desktop has
// one, so the answer does not hang on two wrappers of the same object being
// the same JS value.
function sharesDesktop(a, b) {
    if (a.onAllDesktops || b.onAllDesktops) { return true; }
    const da = a.desktops || [], db = b.desktops || [];
    if (!da.length || !db.length) { return true; }
    const key = function (d) { return (d && d.id) || d; };
    const ids = db.map(key);
    return da.some(function (d) { return ids.indexOf(key(d)) >= 0; });
}

function pair(box, pid) {
    let host = null;
    const active = workspace.activeWindow;
    workspace.windowList().forEach(function (w) {
        if (w === box || w.pid !== pid || !w.normalWindow) { return; }
        if (host === null || w === active) { host = w; }
    });
    if (host) { anchor(box, host); }
}

workspace.windowAdded.connect(function (w) {
    const cap = w.caption || "";
    if (cap.indexOf(PREFIX) !== 0) { return; }
    const pid = parseInt(cap.slice(PREFIX.length).trim(), 10);
    if (pid > 0) { pair(w, pid); }
});

// --- telling a box nobody can see it -----------------------------------------
//
// A box under a full-screen video or game went on drawing as if on show.
// Measured 2026-10-16 on this KWin (6.7.5): a window wholly covered by another
// one is neither suspended nor kept waiting for its frame callbacks - drawn
// five times a second out of five - and the box behind a full-screen VLC cost
// 5.7% of a core. Nothing a client can ask tells it so; KWin knows, so this
// says it, over D-Bus, and the box slows right down (SetCovered, in
// bin/batmonitor). Every box is watched, anchored or not: known by its class,
// since its caption loses the pid seconds after it opens.
const BOX_CLASS = "org.totorock.batmonitor";
// What each box was last told, by pid: only a change is sent.
const told = {};

function isBox(w) { return w.resourceClass === BOX_CLASS; }

function onCurrentDesktop(w) {
    if (w.onAllDesktops) { return true; }
    const ds = w.desktops || [], current = workspace.currentDesktop;
    if (!ds.length || !current) { return true; }
    const key = function (d) { return (d && d.id) || d; };
    return ds.some(function (d) { return key(d) === key(current); });
}

// Is the whole box under one window stacked above it? One window and not a
// union of several: the case that costs is a full-screen or maximised window
// over it, and tiles that happen to add up are not worth the arithmetic.
// Opaque as far as KWin can tell, which is window opacity alone - a terminal
// with a see-through background passes for opaque. That is why a box told it
// is covered slows down and never stops: wrongly told, it still shows the
// figures, a little late. `gone` is a window on its way out, not counted.
function covered(box, gone) {
    if (box.minimized) { return false; }         // KWin suspends that one itself
    if (!onCurrentDesktop(box)) { return true; }
    const order = workspace.stackingOrder || [];
    const b = box.frameGeometry;
    let above = false;
    for (let i = 0; i < order.length; i++) {
        const w = order[i];
        if (w === box) { above = true; continue; }
        if (!above || w === gone || !w.normalWindow || w.minimized
            || w.opacity < 1 || !onCurrentDesktop(w)) { continue; }
        const g = w.frameGeometry;
        if (g.x <= b.x && g.y <= b.y && g.x + g.width >= b.x + b.width
            && g.y + g.height >= b.y + b.height) {
            return true;
        }
    }
    return false;
}

function tell(box, always, gone) {
    const now = covered(box, gone);
    if (!always && told[box.pid] === now) { return; }
    told[box.pid] = now;
    callDBus(BOX_CLASS + ".w" + box.pid, "/org/totorock/batmonitor",
             BOX_CLASS + ".Window", "SetCovered", now);
}

function recheck(gone) {
    workspace.windowList().forEach(function (w) {
        if (isBox(w) && w !== gone) { tell(w, false, gone); }
    });
}

// Whatever can put a window over a box or take it off: a window moving,
// resizing, going full screen, minimised, fading, changing desktop, raised.
function watch(w) {
    [w.frameGeometryChanged, w.minimizedChanged, w.fullScreenChanged,
     w.opacityChanged, w.desktopsChanged, w.stackingOrderChanged]
        .forEach(function (s) { if (s) { s.connect(function () { recheck(); }); } });
    if (isBox(w)) { tell(w, true); }
}

workspace.windowList().forEach(watch);
workspace.windowAdded.connect(function (w) { watch(w); recheck(); });
workspace.windowRemoved.connect(function (w) {
    if (isBox(w)) { delete told[w.pid]; } else { recheck(w); }
});
if (workspace.currentDesktopChanged) {
    workspace.currentDesktopChanged.connect(function () { recheck(); });
}
if (workspace.windowActivated) {
    workspace.windowActivated.connect(function () { recheck(); });
}
