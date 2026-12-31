"""desktop.music_player: loading progress, the load/poll loop, and the JS engine's transport (Stop,
and the controls refusing while a song loads) run in Node against a fake Web Audio context."""
import asyncio
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import tests.support  # noqa: F401  (puts src/ on the path)
from desktop import music_player
from desktop.music_player import SongLoadSuperseded, load_fraction, load_message
from desktop.pages.dm_operator import _status_text
from core.models import set_roll_prompt

set_roll_prompt(None)  # importing the page registers its dice pop-up, which would wait for a click forever


class LoadProgress(unittest.TestCase):
    def test_fetching_with_a_known_size_is_a_fraction_of_all_files(self):
        load = {"state": "fetching", "fileIndex": 1, "fileCount": 2, "loaded": 50, "total": 100}
        self.assertAlmostEqual(load_fraction(load), 0.75)
        self.assertEqual(load_message(load), "Loading file 2 of 2: 0.0 / 0.0 MB")

    def test_one_file_says_megabytes(self):
        load = {"state": "fetching", "fileIndex": 0, "fileCount": 1, "loaded": 3_000_000, "total": 28_200_000}
        self.assertEqual(load_message(load), "Loading: 3.0 / 28.2 MB")

    def test_decoding_and_unknown_sizes_are_indeterminate(self):
        self.assertIsNone(load_fraction({"state": "decoding", "fileIndex": 0, "fileCount": 1}))
        self.assertIsNone(load_fraction({"state": "fetching", "fileIndex": 0, "fileCount": 1, "total": 0}))
        self.assertEqual(load_message({"state": "decoding", "fileCount": 1}), "Decoding…")

    def test_ready_and_error(self):
        self.assertEqual(load_fraction({"state": "ready"}), 1.0)
        self.assertEqual(load_message({"state": "error", "error": "HTTP 404"}), "Couldn't load: HTTP 404")


class _FakeClient:
    """Answers run_javascript from a script: the load id for startLoad, then one load record per poll."""

    def __init__(self, load_id, polls):
        self.id, self.load_id, self.polls, self.calls = "page", load_id, list(polls), []

    async def run_javascript(self, code, timeout=1.0):
        self.calls.append(code)
        if code == "!!window.__dndMusic":
            return True
        if "startLoad(" in code:
            return self.load_id
        if "loadStatus()" in code:
            return self.polls.pop(0)
        raise AssertionError(f"unexpected JS: {code}")


def _song():
    return SimpleNamespace(title="Song", segments=[SimpleNamespace(path=Path("song.opus"), is_loop=False)],
                           loop_starts=[], loop_ends=[])


class LoadSongPolling(unittest.TestCase):
    def setUp(self):
        self._sleep = music_player.LOAD_POLL_SECONDS
        music_player.LOAD_POLL_SECONDS = 0
        self.addCleanup(setattr, music_player, "LOAD_POLL_SECONDS", self._sleep)

    def run_load(self, client, on_progress=None):
        return asyncio.run(music_player.load_song(client, _song(), on_progress=on_progress))

    def test_polls_until_ready_reporting_progress(self):
        client = _FakeClient(3, [
            {"id": 3, "state": "fetching", "fileIndex": 0, "fileCount": 1, "loaded": 1, "total": 2},
            {"id": 3, "state": "decoding", "fileIndex": 0, "fileCount": 1},
            {"id": 3, "state": "ready", "fileIndex": 1, "fileCount": 1},
        ])
        seen = []
        self.run_load(client, on_progress=lambda load: seen.append(load["state"]))
        self.assertEqual(seen, ["fetching", "decoding", "ready"])

    def test_a_newer_load_supersedes(self):
        client = _FakeClient(3, [{"id": 4, "state": "fetching"}])
        with self.assertRaises(SongLoadSuperseded):
            self.run_load(client)

    def test_a_failed_load_raises(self):
        client = _FakeClient(3, [{"id": 3, "state": "error", "error": "couldn't fetch segment 0 (HTTP 404)"}])
        with self.assertRaisesRegex(RuntimeError, "HTTP 404"):
            self.run_load(client)


class MusicPanelStatus(unittest.TestCase):
    def status(self, **fields):
        base = {"ready": True, "load": {"state": "ready"}, "regionNames": ["intro", "loop", "outro"],
                "regionIndex": 1, "playing": True, "paused": False, "stopRequested": False,
                "stopNext": None, "secondsToBoundary": 75.4}
        return {**base, **fields}

    def test_loading_says_the_controls_wait(self):
        text = _status_text(self.status(ready=False, load={"state": "decoding"}))
        self.assertIn("controls wait", text)

    def test_a_pending_stop_says_what_comes_next_and_how_to_stop_now(self):
        text = _status_text(self.status(stopRequested=True, stopNext="outro"))
        self.assertEqual(text, "Playing segment 1 (loop) — stopping: outro in 1:15. Stop again to stop now.")

    def test_stopped(self):
        self.assertEqual(_status_text(self.status(playing=False)), "Stopped.")


# The engine, in Node, with a fake AudioContext whose clock the test moves by hand. Every source
# records when it starts and stops, so "is anything audible at time t" can be asked.
_HARNESS = r"""
globalThis.window = globalThis;
const params = () => ({ value: 1, setValueAtTime(v) { this.value = v; }, linearRampToValueAtTime(v) { this.value = v; },
                        cancelScheduledValues() {} });
globalThis.__params = params;
const sources = [];
let timers = [];
let intervals = new Map();
let nextHandle = 1;
class FakeCtx {
  constructor() { this.currentTime = 0; this.state = "running"; this.destination = {};
                  this.audioWorklet = { addModule: async () => {} }; }
  createGain() { return { gain: params(), connect(x) { return x; } }; }
  createBufferSource() {
    const s = { playbackRate: params(), loop: false, startAt: null, offset: 0, duration: null, stopAt: null,
                connect() {}, start(at, offset, duration) { this.startAt = at; this.offset = offset;
                                                           this.duration = duration ?? null; },
                stop(at) { this.stopAt = Math.max(at || 0, 0); } };
    sources.push(s); return s;
  }
  async decodeAudioData(bytes) { return { duration: 6 }; }
  suspend() { this.state = "suspended"; return Promise.resolve(); }
  resume() { this.state = "running"; return Promise.resolve(); }
  close() {}
}
globalThis.AudioContext = FakeCtx;
globalThis.document = { addEventListener() {} };
globalThis.fetch = async () => {
  const chunks = [new Uint8Array(4), new Uint8Array(4)];
  return { ok: true, status: 200, headers: { get: () => "8" },
           body: { getReader: () => ({ read: async () => chunks.length ? { done: false, value: chunks.shift() }
                                                                      : { done: true }, cancel() {} }) } };
};
globalThis.setInterval = (fn) => { const h = nextHandle++; intervals.set(h, fn); return h; };
globalThis.clearInterval = (h) => { intervals.delete(h); };
const realSetTimeout = setTimeout;
globalThis.setTimeout = (fn, ms) => { timers.push({ fn, at: m.ctx.currentTime + ms / 1000 }); return 0; };

ENGINE

const m = window.__dndMusic;
const settle = () => new Promise((r) => realSetTimeout(r, 0));
async function advance(seconds) {
  for (let i = 0; i < Math.round(seconds * 10); i++) {
    if (m.ctx.state === "running") m.ctx.currentTime = Math.round((m.ctx.currentTime + 0.1) * 1000) / 1000;
    for (const fn of [...intervals.values()]) fn();
    const due = timers.filter((t) => t.at <= m.ctx.currentTime);
    timers = timers.filter((t) => t.at > m.ctx.currentTime);
    for (const t of due) t.fn();
  }
}
function audible(t = m.ctx.currentTime) {
  return sources.filter((s) => s.startAt != null && s.startAt <= t && (s.stopAt == null || t < s.stopAt)
    && (s.duration == null || t < s.startAt + s.duration) && (s.loop || t < s.startAt + (6 - s.offset))).length;
}
const out = {};
const id = m.startLoad("Tone", ["/song_file/x"], [false], [2.0], [4.0]);
out.loadingId = id;
out.playWhileLoading = m.playSegment(0);
out.stopWhileLoading = m.stop();
for (let i = 0; i < 50 && m.load.state !== "ready"; i++) await settle();
out.loaded = m.loadStatus();
out.names = m.regions.map((r) => r.name);

// From the intro (further back than the second-to-last): straight over to the outro, then the end.
m.playSegment(0); await advance(0.5);
out.stopFromIntro = m.stop();
out.afterStopFromIntro = { index: m.regionIndex, next: m.getStatus().stopNext,
                           outroOffset: sources[sources.length - 1].offset };
await advance(2.5);
out.afterIntroOutro = { playing: m.playing, audible: audible(), stopRequested: m.stopRequested };

// From the loop (second-to-last): finish this pass, play the outro, stop.
m.playSegment(1); await advance(1.0);
m.stop();
out.loopQueued = { index: m.regionIndex, next: m.getStatus().stopNext, audible: audible() };
await advance(1.5);
out.loopHandedOver = { index: m.regionIndex, next: m.getStatus().stopNext, audible: audible() };
await advance(2.5);
out.loopDone = { playing: m.playing, audible: audible() };

// Stop twice: the second stops now.
m.playSegment(1); await advance(0.5);
m.stop(); m.stop();
await advance(0.3);
out.stopTwice = { playing: m.playing, audible: audible(), stopRequested: m.stopRequested };

// Stop while paused stops now, and leaves the context running for the next Play.
m.playSegment(1); await advance(0.5);
m.togglePause();
out.stopPaused = m.stop();
out.afterStopPaused = { playing: m.playing, paused: m.paused, ctx: m.ctx.state, audible: audible() };

// A Stop timed for a segment's end doesn't stop a song played again before then.
m.playSegment(2); await advance(0.3);
m.stop(); await advance(0.3);
m.playSegment(1);
await advance(3.0);
out.replayAfterStop = { playing: m.playing, audible: audible() };

// Speed: twice as fast gets twice as far, and the source itself is sped up.
const near = (x) => Math.round(x * 10) / 10;
m.playSegment(0); await advance(0.5);
m.setSpeed(100); await settle(); await advance(0.2);
out.faster = { pos: near(m.getStatus().position), source: sources[sources.length - 1].playbackRate.value };
await advance(0.8);
out.fasterStill = { index: m.regionIndex, playing: m.playing };  // into the loop a second early
m.setSpeed(0); await settle(); m.stopNow(); await advance(0.3);

// A player's app following the DM's.
const dm = { region: 1, pos: 3, playing: true, paused: false, loop: null, volume: 0.5, rate: 1, pitch: 1 };
m.follow(dm); await advance(0.5);
out.followed = { index: m.regionIndex, pos: near(m.getStatus().position), volume: m.volumePercent, audible: audible() };
const before = sources.length;
m.follow({ ...dm, pos: 3.6 });  // near enough
out.smallDrift = sources.length - before;
m.follow({ ...dm, pos: 2.4 }); await advance(0.1);
out.bigDrift = { restarts: sources.length - before, pos: near(m.getStatus().position), audible: audible() };
await advance(2.0);
out.wrapped = { pos: near(m.getStatus().position), next: near(m.nextBoundaryTime - m.ctx.currentTime) };
m.follow({ ...dm, paused: true }); await advance(0.3);
out.followedPause = audible();
m.follow({ ...dm, loop: [0.5, 1.5], pos: 1.0 }); await advance(1.0);
out.followedLoop = near(m.getStatus().position);
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "Node isn't installed")
class EngineTransport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fake_soundtouch = ("data:text/javascript,export class SoundTouchNode { constructor() { this.parameters = "
                           "new Map([['pitch', globalThis.__params()], ['playbackRate', globalThis.__params()]]); } "
                           "connect(x) { return x; } }")
        engine = music_player._ENGINE_JS.replace(music_player._SOUNDTOUCH_MODULE_URL, fake_soundtouch)
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "harness.mjs"
            script.write_text(_HARNESS.replace("ENGINE", engine), encoding="utf-8")
            done = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60)
        if done.returncode != 0:
            raise AssertionError(done.stderr)
        cls.out = json.loads(done.stdout.strip().splitlines()[-1])

    def test_controls_refuse_while_loading(self):
        self.assertFalse(self.out["playWhileLoading"])
        self.assertFalse(self.out["stopWhileLoading"])
        self.assertEqual(self.out["loaded"]["state"], "ready")
        self.assertEqual(self.out["loaded"]["loaded"], 8)
        self.assertEqual(self.out["names"], ["intro", "loop", "outro"])

    def test_stop_from_the_intro_goes_straight_to_the_outro_then_ends(self):
        self.assertTrue(self.out["stopFromIntro"])
        self.assertEqual(self.out["afterStopFromIntro"], {"index": 2, "next": "end", "outroOffset": 4})
        self.assertEqual(self.out["afterIntroOutro"], {"playing": False, "audible": 0, "stopRequested": False})

    def test_stop_from_the_loop_finishes_it_then_plays_the_outro(self):
        self.assertEqual(self.out["loopQueued"], {"index": 1, "next": "outro", "audible": 1})
        self.assertEqual(self.out["loopHandedOver"], {"index": 2, "next": "end", "audible": 1})
        self.assertEqual(self.out["loopDone"], {"playing": False, "audible": 0})

    def test_stop_again_stops_now(self):
        self.assertEqual(self.out["stopTwice"], {"playing": False, "audible": 0, "stopRequested": False})

    def test_stop_while_paused_stops_now(self):
        self.assertTrue(self.out["stopPaused"])
        self.assertEqual(self.out["afterStopPaused"],
                         {"playing": False, "paused": False, "ctx": "running", "audible": 0})

    def test_speed_changes_the_speed(self):
        self.assertEqual(self.out["faster"], {"pos": 0.9, "source": 2})
        self.assertEqual(self.out["fasterStill"], {"index": 1, "playing": True})

    def test_following_another_player(self):
        self.assertEqual(self.out["followed"], {"index": 1, "pos": 3.5, "volume": 50, "audible": 1})
        self.assertEqual(self.out["smallDrift"], 0)
        self.assertEqual(self.out["bigDrift"], {"restarts": 1, "pos": 2.5, "audible": 1})
        self.assertEqual(self.out["wrapped"], {"pos": 2.5, "next": 1.5})
        self.assertEqual((self.out["followedPause"], self.out["followedLoop"]), (0, 1.0))

    def test_an_old_stop_timer_leaves_a_new_playback_alone(self):
        self.assertEqual(self.out["replayAfterStop"], {"playing": True, "audible": 1})


if __name__ == "__main__":
    unittest.main()
