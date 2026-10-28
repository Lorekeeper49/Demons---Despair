"""
Segmented/looping music player — see
src/assets/audio/music/template/how the music works.txt for the ruleset this
implements, and core.music_song for the file-format parsing.

Built on the real Web Audio API (not the plain <audio> tags the rest of
desktop/audio.py uses) because gapless segment-to-segment transitions and
frame-accurate loop points aren't achievable with <audio> tag swapping.
Pitch and speed are fully independent of each other, via a persistent
AudioWorklet node (SoundTouchNode, from the `@soundtouchjs/audio-worklet`
package loaded off jsDelivr) that every segment's source is routed through;
because that routing never changes, the processing latency it adds is
constant, so segment-to-segment gaplessness holds whether or not pitch/speed
are actively shifted.

Every control below is a plain, directly-callable async function — not just
a button's on_click closure — so an external script (e.g. a cutscene script)
can trigger the exact same "buttons" documented in the format guide by
importing and calling these directly. That's the entire "events" system:
there's no separate scripting layer to learn.
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse
from nicegui import Client, app

from core.music_song import Song

# Songs are referenced in place (core.music_library remembers folder paths
# rather than copying files into assets/) so they need their own route. A
# plain "serve whatever path you ask for" route would be a path-traversal /
# arbitrary-file-read hole the moment this app runs in --web mode (see
# desktop/main.py), so instead we only ever serve a file after our own code
# has resolved it as part of a real Song (via core.music_song), registering
# it under an opaque token first.
_registered_files: dict[str, Path] = {}


def _register_file(path: Path) -> str:
    path = path.resolve()
    for token, existing in _registered_files.items():
        if existing == path:
            return token
    token = uuid.uuid4().hex
    _registered_files[token] = path
    return token


def register_song_file_route() -> None:
    """Call once at app startup (see desktop/main.py)."""
    @app.get("/song_file/{token}")
    def _serve_song_file(token: str):
        path = _registered_files.get(token)
        if path is None or not path.exists():
            raise HTTPException(status_code=404, detail="Unknown or missing song file")
        return FileResponse(path)

_SOUNDTOUCH_MODULE_URL = "https://cdn.jsdelivr.net/npm/@soundtouchjs/audio-worklet@2.1.1/+esm"
_SOUNDTOUCH_PROCESSOR_URL = "https://cdn.jsdelivr.net/npm/@soundtouchjs/audio-worklet@2.1.1/.dist/soundtouch-processor.js"

_ENGINE_JS = """
(function() {
    if (window.__dndMusic) return;  // already injected this session

    // ── Scheduling constants ────────────────────────────────────────────
    const LOOKAHEAD = 0.5;   // seconds -- how far ahead we pre-schedule a handoff
    const TICK_MS = 100;     // how often we check whether a handoff is due
    const RAMP = 0.3;        // seconds -- volume/pitch/speed change ramp time

    class DndMusicPlayer {
        constructor() {
            this.ctx = null;
            this.stNode = null;
            this.gain = null;
            this.buffers = [];    // AudioBuffer per segment index, as given to loadSong
            this.regions = [];    // [{bufferIndex, start, end (seconds, null = buffer end), loops}]
            this.regionIndex = 0;
            this.sources = [];    // currently live/scheduled AudioBufferSourceNodes (usually 1)
            this.playing = false;
            this.paused = false;
            this.volumePercent = 100;
            this.pitchPercent = 0;
            this.speedPercent = 0;
            this.manualLoop = null;      // {start, end} in buffer-seconds, overriding the region's own loop points
            this.pendingAdvance = undefined; // undefined = default behavior; {targetIndex: n|null, stopAfter} = queued
            this.nextBoundaryTime = null;    // ctx time the current region naturally ends/loops
            this.handoffScheduled = false;
            this.songTitle = "";
            this._tickHandle = null;
        }

        async ensureContext() {
            if (this.ctx) return;
            this.ctx = new (window.AudioContext || window.webkitAudioContext)();
            if (this.ctx.state === "suspended") {
                // Browsers keep audio silent until the user has interacted with the page, so a song
                // started on page load (the title theme) begins on the first click or key press
                // instead -- unless the user has paused it themselves by then.
                const resume = () => { if (!this.paused) this.ctx.resume(); };
                document.addEventListener("pointerdown", resume, { once: true });
                document.addEventListener("keydown", resume, { once: true });
            }
            const mod = await import("SOUNDTOUCH_MODULE_URL_PLACEHOLDER");
            await this.ctx.audioWorklet.addModule("SOUNDTOUCH_PROCESSOR_URL_PLACEHOLDER");
            this.stNode = new mod.SoundTouchNode({ context: this.ctx });
            this.gain = this.ctx.createGain();
            this.stNode.connect(this.gain).connect(this.ctx.destination);
            this._applyVolume(true);
            this._applyPitch(true);
            this._applySpeed(true);
        }

        async loadSong(title, urls, loopFlags, loopStarts, loopEnds) {
            await this.ensureContext();
            this._haltAll();
            this.songTitle = title;
            this.buffers = [];
            for (const url of urls) {
                const resp = await fetch(url);
                const arrBuf = await resp.arrayBuffer();
                this.buffers.push(await this.ctx.decodeAudioData(arrBuf));
            }
            this.regions = [];
            if (urls.length === 1 && loopStarts.length > 0) {
                for (let i = 0; i < loopStarts.length; i++) {
                    this.regions.push({ bufferIndex: 0, start: loopStarts[i], end: loopEnds[i], loops: true });
                }
            } else {
                for (let i = 0; i < urls.length; i++) {
                    this.regions.push({ bufferIndex: i, start: 0, end: null, loops: !!loopFlags[i] });
                }
            }
            this.regionIndex = 0;
            this.manualLoop = null;
            this.pendingAdvance = undefined;
        }

        // ── Region math ─────────────────────────────────────────────────

        _regionBounds(region) {
            const buf = this.buffers[region.bufferIndex];
            const start = this.manualLoop ? this.manualLoop.start : region.start;
            const end = this.manualLoop ? this.manualLoop.end : (region.end != null ? region.end : buf.duration);
            return { start, end, buf };
        }

        _effectiveRate() {
            return Math.max(0.01, 1 + this.speedPercent / 100);
        }

        // ── Core transport ──────────────────────────────────────────────

        _haltAll(when) {
            for (const s of this.sources) {
                try { s.stop(when || 0); } catch (e) {}
            }
            this.sources = [];
            if (this._tickHandle) { clearInterval(this._tickHandle); this._tickHandle = null; }
        }

        _startTicking() {
            if (this._tickHandle) return;
            this._tickHandle = setInterval(() => this._maybeScheduleHandoff(), TICK_MS);
        }

        /** Plays region `index` from `offsetIntoRegion` seconds in, at audio-context time `atTime`. */
        _playRegion(index, offsetIntoRegion, atTime) {
            const region = this.regions[index];
            const { start, end, buf } = this._regionBounds(region);
            const useLoop = this.manualLoop ? true : region.loops;

            const src = this.ctx.createBufferSource();
            src.buffer = buf;
            src.connect(this.stNode);
            if (useLoop) {
                src.loop = true;
                src.loopStart = start;
                src.loopEnd = end;
            }
            const startOffset = start + offsetIntoRegion;
            src.start(atTime, startOffset);

            this.sources = [src];
            this.regionIndex = index;
            this.playing = true;
            this.paused = false;
            this.handoffScheduled = false;

            const rate = this._effectiveRate();
            if (useLoop) {
                // No fixed natural end -- the next boundary is the next time this
                // loop wraps back to `start`.
                const period = (end - start) / rate;
                if (this.ctx.currentTime <= atTime) {
                    // Not audible yet (still scheduled ahead) -- its first
                    // boundary is one full period after it actually starts.
                    this.nextBoundaryTime = atTime + period;
                } else {
                    // Already playing (e.g. recomputing after a live loop-point
                    // change) -- find the next period boundary after now.
                    const elapsed = (this.ctx.currentTime - atTime) % period;
                    this.nextBoundaryTime = this.ctx.currentTime + (period - elapsed);
                }
            } else {
                this.nextBoundaryTime = atTime + (end - start - offsetIntoRegion) / rate;
            }
            this._startTicking();
        }

        _maybeScheduleHandoff() {
            if (!this.playing || this.paused || this.nextBoundaryTime == null || this.handoffScheduled) return;
            if (this.nextBoundaryTime - this.ctx.currentTime > LOOKAHEAD) return;

            const region = this.regions[this.regionIndex];
            const useLoop = this.manualLoop ? true : region.loops;
            const pending = this.pendingAdvance;
            this.handoffScheduled = true;

            if (pending === undefined) {
                // Default behavior: a looping region just keeps looping (native
                // AudioBufferSourceNode.loop already handles that with no action
                // from us); a one-shot region auto-advances to the next one.
                if (useLoop) { this.handoffScheduled = false; return; }
                const next = this.regionIndex + 1;
                if (next >= this.regions.length) {
                    this._scheduleStopAt(this.nextBoundaryTime);
                } else {
                    this._playRegion(next, 0, this.nextBoundaryTime);
                }
                return;
            }

            // An explicit continue/stop was queued.
            if (pending.targetIndex === null) {
                this._scheduleStopAt(this.nextBoundaryTime);
            } else {
                this._playRegion(pending.targetIndex, 0, this.nextBoundaryTime);
                if (pending.stopAfter) {
                    // Arrived at the target -- now make THIS region halt at its
                    // own next boundary instead of resuming default behavior.
                    this.pendingAdvance = { targetIndex: null, stopAfter: true };
                } else {
                    this.pendingAdvance = undefined;
                }
            }
        }

        _scheduleStopAt(when) {
            for (const s of this.sources) { try { s.stop(when); } catch (e) {} }
            const delayMs = Math.max(0, (when - this.ctx.currentTime) * 1000) + 50;
            setTimeout(() => {
                this.playing = false;
                this.sources = [];
                if (this._tickHandle) { clearInterval(this._tickHandle); this._tickHandle = null; }
            }, delayMs);
        }

        // ── Public controls (see the format doc for exact semantics) ────

        playSegment(index) {
            if (!this.regions.length) return;
            index = Math.max(0, Math.min(index, this.regions.length - 1));
            this.pendingAdvance = undefined;
            this._haltAll();
            this._playRegion(index, 0, this.ctx.currentTime + 0.02);
        }

        togglePause() {
            if (!this.ctx || !this.playing) return;
            if (this.paused) { this.ctx.resume(); this.paused = false; }
            else { this.ctx.suspend(); this.paused = true; }
        }

        stop() {
            if (!this.regions.length) return;
            const last = this.regions.length - 1;
            if (this.regionIndex === last) {
                this.pendingAdvance = { targetIndex: null, stopAfter: true };
            } else {
                this.pendingAdvance = { targetIndex: last, stopAfter: true };
            }
            this.handoffScheduled = false;
        }

        continueToSegment(count) {
            if (!count || count < 1 || !this.regions.length) return;
            const target = Math.min(this.regionIndex + count, this.regions.length - 1);
            this.pendingAdvance = { targetIndex: target, stopAfter: false };
            this.handoffScheduled = false;
        }

        setLoop(start, end) {
            this.manualLoop = { start, end };
            const src = this.sources[this.sources.length - 1];
            if (src) { src.loop = true; src.loopStart = start; src.loopEnd = end; }
            // Recompute the boundary against the new loop, keeping current phase.
            if (this.playing) {
                const rate = this._effectiveRate();
                const period = (end - start) / rate;
                this.nextBoundaryTime = this.ctx.currentTime + period;
                this.handoffScheduled = false;
            }
        }

        stopLooping() {
            this.manualLoop = null;
            const region = this.regions[this.regionIndex];
            const src = this.sources[this.sources.length - 1];
            if (src) { src.loop = !!(region && region.loops); }
            this.handoffScheduled = false;
        }

        _applyVolume(instant) {
            if (!this.gain) return;
            const v = Math.max(0, this.volumePercent / 100);
            if (instant) { this.gain.gain.setValueAtTime(v, this.ctx.currentTime); return; }
            this.gain.gain.linearRampToValueAtTime(v, this.ctx.currentTime + RAMP);
        }

        _applyPitch(instant) {
            if (!this.stNode) return;
            const ratio = Math.pow(2, this.pitchPercent / 100);  // +/-100% = +/-1 octave
            const p = this.stNode.parameters.get("pitch");
            if (instant) p.setValueAtTime(ratio, this.ctx.currentTime);
            else p.linearRampToValueAtTime(ratio, this.ctx.currentTime + RAMP);
        }

        _applySpeed(instant) {
            if (!this.stNode) return;
            const rate = this._effectiveRate();
            const p = this.stNode.parameters.get("playbackRate");
            if (instant) p.setValueAtTime(rate, this.ctx.currentTime);
            else p.linearRampToValueAtTime(rate, this.ctx.currentTime + RAMP);
            // Existing scheduled boundary times were computed with the old rate;
            // best-effort correction rather than a full reschedule.
            if (this.playing && this.nextBoundaryTime != null) {
                const remaining = Math.max(0, this.nextBoundaryTime - this.ctx.currentTime);
                this.nextBoundaryTime = this.ctx.currentTime + remaining;
            }
        }

        async setVolume(percent) { this.volumePercent = percent; this._applyVolume(false); }
        async setPitch(percent) { this.pitchPercent = percent; await this.ensureContext(); this._applyPitch(false); }
        async setSpeed(percent) { this.speedPercent = percent; await this.ensureContext(); this._applySpeed(false); }

        getStatus() {
            return {
                songTitle: this.songTitle,
                regionIndex: this.regionIndex,
                regionCount: this.regions.length,
                playing: this.playing,
                paused: this.paused,
                volumePercent: this.volumePercent,
                pitchPercent: this.pitchPercent,
                speedPercent: this.speedPercent,
                manualLoop: this.manualLoop,
                contextTime: this.ctx ? this.ctx.currentTime : 0,
            };
        }
    }

    window.__dndMusic = new DndMusicPlayer();
})();
""".replace("SOUNDTOUCH_MODULE_URL_PLACEHOLDER", _SOUNDTOUCH_MODULE_URL).replace(
    "SOUNDTOUCH_PROCESSOR_URL_PLACEHOLDER", _SOUNDTOUCH_PROCESSOR_URL
)


async def _ensure_engine(client: Client) -> None:
    already = await client.run_javascript("!!window.__dndMusic")
    if not already:
        await client.run_javascript(_ENGINE_JS)


def _music_url(path) -> str:
    return f"/song_file/{_register_file(Path(path))}"


# ── Public control API — every one of these is also exactly what an external
#    script should call to fire the equivalent "event" described in the
#    format doc; there's no separate trigger/scripting layer. ──────────────

async def load_song(client: Client, song: Song) -> None:
    await _ensure_engine(client)
    urls = [_music_url(seg.path) for seg in song.segments]
    loop_flags = [seg.is_loop for seg in song.segments]
    # json.dumps, not repr() -- repr() of a Python bool list gives [True, False],
    # which isn't valid JS (it needs lowercase true/false); JSON syntax is a
    # valid JS expression for every value used here.
    # Fetching and decoding every segment can take a while for a long song (the title theme is
    # ~100 MB), far past run_javascript's default 1-second timeout.
    await client.run_javascript(
        f"window.__dndMusic.loadSong({json.dumps(song.title)}, {json.dumps(urls)}, "
        f"{json.dumps(loop_flags)}, {json.dumps(song.loop_starts)}, {json.dumps(song.loop_ends)})",
        timeout=300,
    )


async def play_segment(client: Client, index: int) -> None:
    await _ensure_engine(client)
    await client.run_javascript(f"window.__dndMusic.playSegment({int(index)})")


async def toggle_pause(client: Client) -> None:
    await _ensure_engine(client)
    await client.run_javascript("window.__dndMusic.togglePause()")


async def stop(client: Client) -> None:
    await _ensure_engine(client)
    await client.run_javascript("window.__dndMusic.stop()")


async def continue_to_segment(client: Client, count: int) -> None:
    if count < 1:
        raise ValueError("count must be at least 1")
    await _ensure_engine(client)
    await client.run_javascript(f"window.__dndMusic.continueToSegment({int(count)})")


async def set_loop(client: Client, start: float, end: float) -> None:
    await _ensure_engine(client)
    await client.run_javascript(f"window.__dndMusic.setLoop({float(start)}, {float(end)})")


async def stop_looping(client: Client) -> None:
    await _ensure_engine(client)
    await client.run_javascript("window.__dndMusic.stopLooping()")


async def set_volume(client: Client, percent: float) -> None:
    """0% and up (values above 100% are allowed -- boosts the gain past unity)."""
    await _ensure_engine(client)
    await client.run_javascript(f"window.__dndMusic.setVolume({float(percent)})")


async def set_pitch(client: Client, percent: float) -> None:
    """-100 to 100. Independent of speed. +/-100 = +/-1 octave."""
    await _ensure_engine(client)
    await client.run_javascript(f"window.__dndMusic.setPitch({float(percent)})")


async def set_speed(client: Client, percent: float) -> None:
    """-100 to 100. Independent of pitch. 0 = normal speed, -100 = stopped, 100 = double speed."""
    await _ensure_engine(client)
    await client.run_javascript(f"window.__dndMusic.setSpeed({float(percent)})")


async def get_status(client: Client) -> dict:
    await _ensure_engine(client)
    return await client.run_javascript("window.__dndMusic.getStatus()")
