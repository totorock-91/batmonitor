"""Run the KWin script against fake windows, in a real JS engine.

KWin's own scripts have no test harness and no console, so this stands in for
one: QJSEngine is the same engine KWin runs them in, and everything the script
touches - workspace, KWin, a window's signals and its frameGeometry - is a few
lines of JS here.
"""
import sys
from PySide6.QtQml import QJSEngine
from PySide6.QtCore import QCoreApplication

PRELUDE = """
var LOG = [];
function log(s) { LOG.push(s); }

function Signal() { this.fns = []; }
Signal.prototype.connect = function (f) { this.fns.push(f); };
Signal.prototype.emit = function () {
    var a = arguments, fns = this.fns.slice();
    for (var i = 0; i < fns.length; i++) { fns[i].apply(null, a); }
};

function Win(name, geom, pid, legacy) {
    this.name = name;
    // A KWin that reports dragging outright, unless `legacy` asks for the
    // older kind that does not. Both exist in the wild; the script has to
    // work on either.
    this.move = false;
    this.resize = false;
    if (!legacy) {
        this.interactiveMoveResizeStarted = new Signal();
        this.interactiveMoveResizeFinished = new Signal();
    }
    this.pid = pid;
    this.caption = name;
    this.normalWindow = true;
    this.desktops = ["d1"];
    this.maximizeMode = 0;
    this.minimized = false;
    this._g = geom;
    this.frameGeometryChanged = new Signal();
    this.outputChanged = new Signal();
    this.desktopsChanged = new Signal();
    this.minimizedChanged = new Signal();
    this.fullScreenChanged = new Signal();
    this.opacityChanged = new Signal();
    this.stackingOrderChanged = new Signal();
    this.opacity = 1;
    this.closed = new Signal();
    this.closedCalled = 0;
    var self = this;
    Object.defineProperty(this, "frameGeometry", {
        get: function () {
            return { x: self._g.x, y: self._g.y,
                     width: self._g.width, height: self._g.height };
        },
        set: function (v) {
            var g = { x: v.x, y: v.y, width: v.width, height: v.height };
            // `lag`: a Wayland client, which takes a new size only once it
            // has drawn at it - frameGeometry keeps the old one until
            // commit(). A move alone is the compositor's and is immediate.
            // The latest request wins, as the client acks the latest
            // configure: one back at the current size drops the pending one.
            if (self.lag && (g.width !== self._g.width || g.height !== self._g.height)) {
                self._pending = g;
                return;
            }
            self._pending = null;
            self._g = g;
            self.frameGeometryChanged.emit();
        }
    });
}
Win.prototype.commit = function () {
    if (!this._pending) { return; }
    this._g = this._pending;
    this._pending = null;
    this.frameGeometryChanged.emit();
};
Win.prototype.closeWindow = function () { this.closedCalled += 1; };
// A drag as KWin plays it out: the flag goes up, the geometry moves under the
// hand, the flag goes down, then the signal - on the KWin that has one.
Win.prototype.drag = function (x, y) {
    this.move = true;
    if (this.interactiveMoveResizeStarted) { this.interactiveMoveResizeStarted.emit(); }
    var g = this.frameGeometry;
    this.frameGeometry = { x: x, y: y, width: g.width, height: g.height };
    this.move = false;
    if (this.interactiveMoveResizeFinished) { this.interactiveMoveResizeFinished.emit(); }
};
Win.prototype.setMaximize = function () { this.maximizeMode = 0; };
Win.prototype.geom = function () {
    return this._g.x + "," + this._g.y + " " + this._g.width + "x" + this._g.height;
};

var SCREEN = { x: 0, y: 0, width: 2560, height: 1440 };
var KWin = { MaximizeArea: 1 };
// KWin's options as this machine has them (supportInformation, 2026-10-16).
var options = { windowSnapZone: 10, borderSnapZone: 10 };
// The list doubles as the stacking order, bottom to top, as KWin's is.
var workspace = {
    windowAdded: new Signal(),
    windowRemoved: new Signal(),
    windowActivated: new Signal(),
    currentDesktopChanged: new Signal(),
    currentDesktop: "d1",
    activeWindow: null,
    _list: [],
    windowList: function () { return this._list; },
    get stackingOrder() { return this._list.slice(); },
    clientArea: function () { return SCREEN; }
};
// KWin's D-Bus call, kept rather than made: "service path interface method arg".
var DBUS = [];
function callDBus() { DBUS.push(Array.prototype.slice.call(arguments).join(" ")); }
"""


def run(scenario):
    QCoreApplication([])
    engine = QJSEngine()
    engine.installExtensions(QJSEngine.Extension.AllExtensions)
    src = PRELUDE + open(sys.argv[1]).read() + scenario + "\nLOG.join('\\n');"
    result = engine.evaluate(src)
    if result.isError():
        print("JS ERROR line %s: %s" % (result.property("lineNumber").toInt(),
                                        result.toString()))
        return 1
    print(result.toString())
    return 0


SCENARIO = """
function check(what, got, want) {
    log((String(got) === String(want) ? "ok   " : "FAIL ") + what +
        ": " + got + (String(got) === String(want) ? "" : " (want " + want + ")"));
}

// A clean desktop per scenario. The windows of one used to stay in
// windowList() for all the ones after it - six fake konsoles at the same
// 0,0 1900x1380 - which nothing read until roomTaken() started asking who
// else is on screen. Only pair() and roomTaken() ever look at that list, and
// both are reached through windowAdded, so emptying it between scenarios
// changes nothing else: the windows themselves live on in their variables.
function fresh() { workspace._list = []; workspace.activeWindow = null; }

// --- a konsole 1200 tall on a 1440 screen, and a box that opens under it ---
var host = new Win("konsole", { x: 40, y: 0, width: 1900, height: 1380 }, 4242);
workspace._list.push(host);
workspace.activeWindow = host;
var box = new Win("batmonitor #4242", { x: 0, y: 0, width: 720, height: 270 }, 9999);
workspace._list.push(box);
workspace.windowAdded.emit(box);

log("-- anchored --");
check("box follows host width", box.frameGeometry.width, 1900);
check("box left edge on host", box.frameGeometry.x, 40);
check("host shortened", host.frameGeometry.height < 1380, true);
check("box below host", box.frameGeometry.y >= host.frameGeometry.y + host.frameGeometry.height, true);
check("box kept above", box.keepAbove, true);
check("in the taskbar", box.skipTaskbar === undefined || box.skipTaskbar === false, true);
check("in the pager", box.skipPager === undefined || box.skipPager === false, true);
check("in alt-tab", box.skipSwitcher === undefined || box.skipSwitcher === false, true);

log("-- konsole minimised, box follows --");
host.minimized = true; host.minimizedChanged.emit();
check("box minimised with host", box.minimized, true);
host.minimized = false; host.minimizedChanged.emit();
check("box back with host", box.minimized, false);

log("-- box changes its own height: stays anchored --");
var before = host.frameGeometry.height;
box.frameGeometry = { x: box.frameGeometry.x, y: box.frameGeometry.y,
                      width: box.frameGeometry.width, height: 400 };
check("still under host", box.frameGeometry.y >= host.frameGeometry.y + host.frameGeometry.height, true);
check("host gave more room", host.frameGeometry.height < before, true);
check("still kept above", box.keepAbove, true);

log("-- the compositor places it after windowAdded: stays anchored --");
var anchoredAt = box.frameGeometry.x + "," + box.frameGeometry.y;
box.frameGeometry = { x: 1225, y: 40, width: box.frameGeometry.width,
                      height: box.frameGeometry.height };
check("put back under the konsole", box.frameGeometry.x + "," + box.frameGeometry.y, anchoredAt);
check("still anchored", box.keepAbove, true);
check("konsole still lending", host.frameGeometry.height < 1380, true);

log("-- dragged onto the desktop: detaches --");
box.drag(300, 200);
check("stayed where dropped", box.frameGeometry.x + "," + box.frameGeometry.y, "300,200");
check("no longer kept above", box.keepAbove, false);
check("konsole made whole", host.frameGeometry.height, 1380);

log("-- after detaching, the host is no longer followed --");
host.frameGeometry = { x: 500, y: 100, width: 800, height: 600 };
check("box did not move", box.frameGeometry.x + "," + box.frameGeometry.y, "300,200");
host.minimized = true; host.minimizedChanged.emit();
check("box not minimised with host", box.minimized, false);
host.closed.emit();
check("box not closed with host", box.closedCalled, 0);

log("-- a second box: the konsole closing frees it, it is not closed --");
fresh();
var host2 = new Win("konsole", { x: 0, y: 0, width: 1900, height: 1380 }, 777);
workspace._list.push(host2);
workspace.activeWindow = host2;
var box2 = new Win("batmonitor #777", { x: 0, y: 0, width: 720, height: 270 }, 8888);
workspace._list.push(box2);
workspace.windowAdded.emit(box2);
var lent2 = 1380 - host2.frameGeometry.height;
check("host2 lent rows", lent2 > 0, true);
host2.closed.emit();
check("box2 still open", box2.closedCalled, 0);
check("host2 made whole", host2.frameGeometry.height, 1380);
check("box2 released", box2.keepAbove, false);

log("-- closing the box by hand gives the rows back --");
fresh();
var host3 = new Win("konsole", { x: 0, y: 0, width: 1900, height: 1380 }, 555);
workspace._list.push(host3);
workspace.activeWindow = host3;
var box3 = new Win("batmonitor #555", { x: 0, y: 0, width: 720, height: 270 }, 6666);
workspace._list.push(box3);
workspace.windowAdded.emit(box3);
check("host3 shortened", host3.frameGeometry.height < 1380, true);
workspace.windowRemoved.emit(box3);
check("host3 made whole", host3.frameGeometry.height, 1380);

log("-- a small nudge is not a drag --");
fresh();
var host4 = new Win("konsole", { x: 0, y: 0, width: 1900, height: 1380 }, 111);
workspace._list.push(host4);
workspace.activeWindow = host4;
var box4 = new Win("batmonitor #111", { x: 0, y: 0, width: 720, height: 270 }, 2222);
workspace._list.push(box4);
workspace.windowAdded.emit(box4);
var g = box4.frameGeometry;
box4.frameGeometry = { x: g.x + 2, y: g.y + 1, width: g.width, height: g.height };
check("still anchored after 2px", box4.keepAbove, true);

log("-- a KWin with no drag signal: first drift absorbed, second lets go --");
fresh();
var host5 = new Win("konsole", { x: 0, y: 0, width: 1900, height: 1380 }, 333, true);
workspace._list.push(host5);
workspace.activeWindow = host5;
var box5 = new Win("batmonitor #333", { x: 0, y: 0, width: 720, height: 270 }, 4444, true);
workspace._list.push(box5);
workspace.windowAdded.emit(box5);
var at5 = box5.frameGeometry.x + "," + box5.frameGeometry.y;
box5.frameGeometry = { x: 1225, y: 40, width: box5.frameGeometry.width,
                       height: box5.frameGeometry.height };
check("compositor placement put back", box5.frameGeometry.x + "," + box5.frameGeometry.y, at5);
check("still anchored", box5.keepAbove, true);
box5.frameGeometry = { x: 640, y: 480, width: box5.frameGeometry.width,
                       height: box5.frameGeometry.height };
check("second drift detaches", box5.keepAbove, false);
check("stayed where dropped", box5.frameGeometry.x + "," + box5.frameGeometry.y, "640,480");
check("konsole made whole", host5.frameGeometry.height, 1380);

log("-- a tiled konsole with a neighbour below: no anchor at all --");
fresh();
var host7 = new Win("konsole", { x: 0, y: 0, width: 1351, height: 772 }, 888);
// The neighbour, starting exactly where the host stops - the 2x2 measured on
// the machine on 2026-09-22. There is room in the work area below the host,
// so the old code took nothing off it and dropped the box on this one.
var mate = new Win("konsole", { x: 0, y: 772, width: 1351, height: 626 }, 999);
workspace._list.push(host7, mate);
workspace.activeWindow = host7;
var box7 = new Win("batmonitor #888", { x: 300, y: 400, width: 720, height: 270 }, 1234);
workspace._list.push(box7);
workspace.windowAdded.emit(box7);
check("host7 untouched", host7.frameGeometry.height, 772);
check("neighbour untouched", mate.geom(), "0,772 1351x626");
check("box7 left where it opened", box7.geom(), "300,400 720x270");
check("box7 not kept above", box7.keepAbove === undefined || box7.keepAbove === false, true);
box7.frameGeometry = { x: 310, y: 410, width: 720, height: 270 };
check("nothing places it afterwards", box7.geom(), "310,410 720x270");
check("host moving does not move it", (function () {
    host7.frameGeometry = { x: 0, y: 0, width: 1351, height: 600 };
    return box7.geom();
})(), "310,410 720x270");

log("-- the same konsole with nothing below it: anchors as usual --");
fresh();
var host8 = new Win("konsole", { x: 0, y: 0, width: 1351, height: 772 }, 890);
workspace._list.push(host8);
workspace.activeWindow = host8;
var box8 = new Win("batmonitor #890", { x: 300, y: 400, width: 720, height: 270 }, 1235);
workspace._list.push(box8);
workspace.windowAdded.emit(box8);
check("box8 anchored", box8.keepAbove, true);
check("box8 under the host", box8.frameGeometry.y, 778);
check("host8 kept its height", host8.frameGeometry.height, 772);

log("-- a maximised window behind the konsole is not a neighbour --");
fresh();
// Measured 2026-10-16: Dolphin maximised, the konsole started from it on top
// and ending at y=1131. The strip under the konsole is inside Dolphin only
// because Dolphin covers the whole screen.
var behind = new Win("dolphin", { x: 0, y: 0, width: 2560, height: 1398 }, 997);
var host12 = new Win("konsole", { x: 589, y: 266, width: 1382, height: 865 }, 897);
workspace._list.push(behind, host12);
workspace.activeWindow = host12;
var box12 = new Win("batmonitor #897", { x: 300, y: 400, width: 759, height: 231 }, 1239);
workspace._list.push(box12);
workspace.windowAdded.emit(box12);
check("box12 anchored", box12.keepAbove, true);
check("box12 under the host, at its width", box12.geom(), "589,1137 1382x231");
check("host12 kept its height", host12.frameGeometry.height, 865);
check("the window behind untouched", behind.geom(), "0,0 2560x1398");

log("-- a tiled neighbour a padding below still counts --");
fresh();
var host13 = new Win("konsole", { x: 0, y: 0, width: 1351, height: 772 }, 898);
var padded = new Win("konsole", { x: 0, y: 780, width: 1351, height: 618 }, 998);
workspace._list.push(host13, padded);
workspace.activeWindow = host13;
var box13 = new Win("batmonitor #898", { x: 300, y: 400, width: 720, height: 270 }, 1240);
workspace._list.push(box13);
workspace.windowAdded.emit(box13);
check("box13 left alone", !!box13.keepAbove, false);
check("host13 untouched", host13.frameGeometry.height, 772);

log("-- a window nobody can see is not a neighbour --");
fresh();
// Measured 2026-10-16: xwaylandvideobridge's window, 640x360 in the middle of
// the screen at opacity 0, under a konsole tiled to the top-left quarter.
var bridge = new Win("xwaylandvideobridge", { x: 960, y: 540, width: 640, height: 360 }, 999);
bridge.opacity = 0;
var host19 = new Win("konsole", { x: 0, y: 0, width: 1280, height: 524 }, 904);
workspace._list.push(bridge, host19);
workspace.activeWindow = host19;
var box19 = new Win("batmonitor #904", { x: 300, y: 400, width: 759, height: 231 }, 1246);
workspace._list.push(box19);
workspace.windowAdded.emit(box19);
check("box19 anchored over the invisible window", box19.keepAbove, true);
check("box19 under the host, at its width", box19.geom(), "0,530 1280x231");
check("the invisible window untouched", bridge.geom(), "960,540 640x360");
fresh();
var shown = new Win("player", { x: 960, y: 540, width: 640, height: 360 }, 999);
shown.opacity = 1;
var host20 = new Win("konsole", { x: 0, y: 0, width: 1280, height: 524 }, 905);
workspace._list.push(shown, host20);
workspace.activeWindow = host20;
var box20 = new Win("batmonitor #905", { x: 300, y: 400, width: 759, height: 231 }, 1247);
workspace._list.push(box20);
workspace.windowAdded.emit(box20);
check("the same window seen is one", !!box20.keepAbove, false);

log("-- a minimised neighbour is not in the way --");
fresh();
var host9 = new Win("konsole", { x: 0, y: 0, width: 1351, height: 772 }, 891);
var gone = new Win("konsole", { x: 0, y: 772, width: 1351, height: 626 }, 992);
gone.minimized = true;
workspace._list.push(host9, gone);
workspace.activeWindow = host9;
var box9 = new Win("batmonitor #891", { x: 300, y: 400, width: 720, height: 270 }, 1236);
workspace._list.push(box9);
workspace.windowAdded.emit(box9);
check("box9 anchored", box9.keepAbove, true);

log("-- a neighbour on another desktop is not in the way --");
fresh();
var host10 = new Win("konsole", { x: 0, y: 0, width: 1351, height: 772 }, 893);
var elsewhere = new Win("konsole", { x: 0, y: 772, width: 1351, height: 626 }, 994);
elsewhere.desktops = ["d2"];
workspace._list.push(host10, elsewhere);
workspace.activeWindow = host10;
var box10 = new Win("batmonitor #893", { x: 300, y: 400, width: 720, height: 270 }, 1237);
workspace._list.push(box10);
workspace.windowAdded.emit(box10);
check("box10 anchored", box10.keepAbove, true);
// ...and one on every desktop still is, which is what an empty list means.
fresh();
var host11 = new Win("konsole", { x: 0, y: 0, width: 1351, height: 772 }, 895);
var everywhere = new Win("konsole", { x: 0, y: 772, width: 1351, height: 626 }, 996);
everywhere.desktops = [];
workspace._list.push(host11, everywhere);
workspace.activeWindow = host11;
var box11 = new Win("batmonitor #895", { x: 300, y: 400, width: 720, height: 270 }, 1238);
workspace._list.push(box11);
workspace.windowAdded.emit(box11);
check("box11 left alone", !!box11.keepAbove, false);

log("-- mid-drag the box is left alone --");
fresh();
var host6 = new Win("konsole", { x: 0, y: 0, width: 1900, height: 1380 }, 222);
workspace._list.push(host6);
workspace.activeWindow = host6;
var box6 = new Win("batmonitor #222", { x: 0, y: 0, width: 720, height: 270 }, 5555);
workspace._list.push(box6);
workspace.windowAdded.emit(box6);
box6.move = true;
box6.frameGeometry = { x: 900, y: 300, width: box6.frameGeometry.width,
                       height: box6.frameGeometry.height };
check("not snapped back under the hand", box6.frameGeometry.x + "," + box6.frameGeometry.y, "900,300");
box6.move = false;

log("-- the konsole dragged: the box is carried, the konsole keeps its size --");
fresh();
var host14 = new Win("konsole", { x: 589, y: 266, width: 1382, height: 865 }, 899);
workspace._list.push(host14);
workspace.activeWindow = host14;
var box14 = new Win("batmonitor #899", { x: 300, y: 400, width: 759, height: 231 }, 1241);
workspace._list.push(box14);
workspace.windowAdded.emit(box14);
check("box14 anchored", box14.geom(), "589,1137 1382x231");
host14.move = true;
host14.interactiveMoveResizeStarted.emit();
check("out of the snap zone before the first move", box14.frameGeometry.y, 266 + 865 + 10 + 20);
// 200 px down in 20 steps, well past where the box fits under it. Measured
// 2026-10-16: the old script shortened the konsole on every one of them.
for (var i = 1; i <= 20; i++) {
    host14.frameGeometry = { x: 589 + i, y: 266 + 10 * i, width: 1382, height: 865 };
}
check("konsole kept its height mid-drag", host14.frameGeometry.height, 865);
check("konsole where the hand put it", host14.frameGeometry.x + "," + host14.frameGeometry.y, "609,466");
check("box carried under it, past the floor", box14.geom(), "609,1361 1382x231");
check("still anchored mid-drag", box14.keepAbove, true);
host14.move = false;
host14.interactiveMoveResizeFinished.emit();
// floor 1434 (1440 - GAP): 1434 - 231 - 6 - 865 = 332
check("dropped too low: the pair lifted", host14.geom(), "609,332 1382x865");
check("box back at GAP under it", box14.geom(), "609,1203 1382x231");

log("-- dropped where the box fits: left there --");
host14.move = true;
host14.interactiveMoveResizeStarted.emit();
host14.frameGeometry = { x: 700, y: 100, width: 1382, height: 865 };
host14.move = false;
host14.interactiveMoveResizeFinished.emit();
check("konsole where it was dropped", host14.geom(), "700,100 1382x865");
check("box at GAP under it", box14.geom(), "700,971 1382x231");
check("still anchored after the drop", box14.keepAbove, true);

log("-- the konsole resized by hand: met by the box, not lifted --");
host14.resize = true;
host14.interactiveMoveResizeStarted.emit();
host14.frameGeometry = { x: 700, y: 100, width: 1382, height: 1300 };
host14.resize = false;
host14.interactiveMoveResizeFinished.emit();
check("top left where it was", host14.frameGeometry.y, 100);
check("stopped by the box", host14.frameGeometry.height, 1434 - 237 - 100);
check("box under it", box14.frameGeometry.y, 100 + 1097 + 6);

log("-- a konsole that takes its new height a frame late: lent once --");
fresh();
// Measured 2026-10-16 under a konsole tiled to the full height: the box's
// own resize came back as a place() before the konsole had taken the height
// asked of it, which shortened it again and counted the loan twice.
var host15 = new Win("konsole", { x: 0, y: 0, width: 1280, height: 1398 }, 900);
host15.lag = true;
workspace._list.push(host15);
workspace.activeWindow = host15;
var box15 = new Win("batmonitor #900", { x: 300, y: 400, width: 720, height: 258 }, 1242);
workspace._list.push(box15);
workspace.windowAdded.emit(box15);
// KWin finishing its own placement of the box while the konsole has not
// redrawn yet: a place() that reads the konsole at its old height.
box15.frameGeometry = { x: 1225, y: 40, width: box15.frameGeometry.width,
                        height: box15.frameGeometry.height };
check("box under the height asked, before it is taken", box15.frameGeometry.y, 1434 - 258);
host15.commit();
// floor 1434: 1434 - 258 - 6 = 1170
check("konsole shortened to fit", host15.frameGeometry.height, 1170);
check("box under it", box15.geom(), "0,1176 1280x258");
// Made smaller by hand, then the box closed: what was lent comes back, once.
host15.resize = true;
host15.frameGeometry = { x: 0, y: 0, width: 1280, height: 600 };
host15.commit();
host15.resize = false;
workspace.windowRemoved.emit(box15);
host15.commit();
check("given back what was lent, once", host15.frameGeometry.height, 600 + 1398 - 1170);

log("-- the box closed before the konsole took its height --");
fresh();
var host16 = new Win("konsole", { x: 0, y: 0, width: 1280, height: 1398 }, 901);
host16.lag = true;
workspace._list.push(host16);
workspace.activeWindow = host16;
var box16 = new Win("batmonitor #901", { x: 300, y: 400, width: 720, height: 258 }, 1243);
workspace._list.push(box16);
workspace.windowAdded.emit(box16);
workspace.windowRemoved.emit(box16);
host16.commit();
check("konsole whole, not lent to nothing", host16.frameGeometry.height, 1398);

log("-- a plain drag keeps the loan --");
fresh();
var host18 = new Win("konsole", { x: 0, y: 0, width: 1280, height: 1398 }, 903);
workspace._list.push(host18);
workspace.activeWindow = host18;
var box18 = new Win("batmonitor #903", { x: 300, y: 400, width: 720, height: 231 }, 1245);
workspace._list.push(box18);
workspace.windowAdded.emit(box18);
check("konsole lent its bottom", host18.frameGeometry.height, 1434 - 237);
host18.move = true;
host18.interactiveMoveResizeStarted.emit();
host18.frameGeometry = { x: 0, y: 200, width: 1280, height: 1197 };
host18.move = false;
host18.interactiveMoveResizeFinished.emit();
check("dropped too low, lifted back", host18.geom(), "0,0 1280x1197");
workspace.windowRemoved.emit(box18);
check("loan given back after the drag", host18.frameGeometry.height, 1398);

log("-- a tiled konsole picked up: the loan goes with the tile --");
fresh();
var host17 = new Win("konsole", { x: 0, y: 0, width: 1280, height: 1398 }, 902);
workspace._list.push(host17);
workspace.activeWindow = host17;
var box17 = new Win("batmonitor #902", { x: 300, y: 400, width: 720, height: 231 }, 1244);
workspace._list.push(box17);
workspace.windowAdded.emit(box17);
check("tiled konsole lent its bottom", host17.frameGeometry.height, 1434 - 237);
host17.move = true;
host17.interactiveMoveResizeStarted.emit();
// KWin taking it out of its tile: the size it had before, under the hand.
host17.frameGeometry = { x: 100, y: 100, width: 1100, height: 699 };
host17.frameGeometry = { x: 140, y: 120, width: 1100, height: 699 };
host17.move = false;
host17.interactiveMoveResizeFinished.emit();
check("box under the restored konsole", box17.geom(), "140,825 1100x231");
workspace.windowRemoved.emit(box17);
check("nothing given back on top of the restored size", host17.frameGeometry.height, 699);

log("-- a box nobody can see is told so, once a change --");
fresh();
DBUS.length = 0;
function lastTold() { return DBUS.length ? DBUS[DBUS.length - 1].split(" ").pop() : "nothing"; }
// The box tiled where this machine had it, 2026-10-16, a video full screen.
var cbox = new Win("batmonitor", { x: 1280, y: 0, width: 1280, height: 524 }, 2001);
cbox.resourceClass = "org.totorock.batmonitor";
workspace._list.push(cbox);
workspace.windowAdded.emit(cbox);
check("a new box is told where it stands", DBUS.join(" | "),
      "org.totorock.batmonitor.w2001 /org/totorock/batmonitor org.totorock.batmonitor.Window SetCovered false");
var video = new Win("vlc", { x: 0, y: 0, width: 2560, height: 1440 }, 2002);
workspace._list.push(video);
workspace.windowAdded.emit(video);
check("a full-screen window over it: covered", lastTold(), "true");
var sent = DBUS.length;
video.frameGeometry = { x: 0, y: 0, width: 2560, height: 1440 };
workspace.windowActivated.emit(video);
check("nothing said when nothing changed", DBUS.length, sent);
video.minimized = true; video.minimizedChanged.emit();
check("the video minimised: uncovered", lastTold(), "false");
video.minimized = false; video.minimizedChanged.emit();
check("back: covered", lastTold(), "true");
workspace._list = [video, cbox]; cbox.stackingOrderChanged.emit();
check("the box raised above it: uncovered", lastTold(), "false");
workspace._list = [cbox, video]; video.stackingOrderChanged.emit();
check("the video raised again: covered", lastTold(), "true");
video.opacity = 0.9; video.opacityChanged.emit();
check("a see-through window does not cover", lastTold(), "false");
video.opacity = 1; video.opacityChanged.emit();
video.frameGeometry = { x: 0, y: 0, width: 2000, height: 1440 };
check("over part of it is not over it", lastTold(), "false");
video.frameGeometry = { x: 0, y: 0, width: 2560, height: 1440 };
check("over all of it again", lastTold(), "true");
video.desktops = ["d2"]; video.desktopsChanged.emit();
check("on another desktop it covers nothing", lastTold(), "false");
video.desktops = ["d1"]; video.desktopsChanged.emit();
var panel = new Win("panel", { x: 0, y: 0, width: 2560, height: 1440 }, 2003);
panel.normalWindow = false;
workspace._list.push(panel);
workspace.windowAdded.emit(panel);
workspace.windowRemoved.emit(video);
check("gone, and a panel is not a window over it", lastTold(), "false");
workspace._list = [cbox, panel];
workspace.currentDesktop = "d2"; workspace.currentDesktopChanged.emit();
check("a box left on another desktop is not on show", lastTold(), "true");
workspace.currentDesktop = "d1"; workspace.currentDesktopChanged.emit();
check("and back on this one, it is", lastTold(), "false");
workspace.windowRemoved.emit(cbox);
workspace._list = [panel];
sent = DBUS.length;
video.minimized = true; video.minimizedChanged.emit();
check("a closed box is told nothing", DBUS.length, sent);
check("every call for the box's own pid",
      DBUS.every(function (c) { return c.indexOf("org.totorock.batmonitor.w2001 ") === 0; }), true);
"""

if __name__ == "__main__":
    sys.exit(run(SCENARIO))
