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

import asyncio
import inspect
import json
import uuid
from collections.abc import Awaitable, Callable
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
    const PART_MIN = 0.01;   // seconds -- a gap shorter than this between loop points isn't a segment
    const STOP_FADE = 0.15;  // seconds -- a Stop-now fades out over this instead of clicking

    class DndMusicPlayer {
        constructor() {
            this.ctx = null;
            this.stNode = null;
            this.gain = null;
            this.buffers = [];    // AudioBuffer per segment index, as given to loadSong
            this.regions = [];    // [{bufferIndex, start, end (seconds, null = buffer end), loops, name}]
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
            // Where it's got to: `startPos` (seconds into the file) was heard at `startedAt`, at `rate`.
            this.startedAt = 0;
            this.startPos = 0;
            this.rate = 1;
            this.cameFrom = null;            // the region playing before a scheduled handoff
            this.songTitle = "";
            this._tickHandle = null;
            this._ctxPromise = null;
            // Loading: every loadSong gets a new id, and an older load still running when a newer one
            // starts gives up at its next step. `load` is the current one's progress (see loadStatus).
            this.loadId = 0;
            this.load = { id: 0, state: "idle", title: "", fileIndex: 0, fileCount: 0, loaded: 0, total: 0, error: null };
            this.stopRequested = false;  // a Stop is on its way (the outro, or the end of this pass)
            // Bumped by anything that replaces the transport (play, stop now, load, continue), so a
            // timer left by an earlier stop can't mark the new playback as stopped.
            this.transportGen = 0;
        }

        /** The audio context and the SoundTouch node, made once: concurrent callers share one promise
            (a second caller used to return before the node existed). */
        ensureContext() {
            if (!this._ctxPromise) {
                this._ctxPromise = this._createContext().catch((e) => {
                    if (this.ctx) { try { this.ctx.close(); } catch (_) {} }
                    this.ctx = null; this.stNode = null; this.gain = null; this._ctxPromise = null;
                    throw e;
                });
            }
            return this._ctxPromise;
        }

        async _createContext() {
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

        /** Starts loading a song and returns its load id at once; follow it with loadStatus(). */
        startLoad(title, urls, loopFlags, loopStarts, loopEnds) {
            this.loadSong(title, urls, loopFlags, loopStarts, loopEnds);  // never rejects
            return this.loadId;
        }

        loadStatus() { return Object.assign({}, this.load); }

        /** Fetches and decodes every segment, reporting progress in this.load. Resolves true when the
            song is ready, false if it failed (this.load.error says why) or a newer load replaced it. */
        async loadSong(title, urls, loopFlags, loopStarts, loopEnds) {
            const id = ++this.loadId;
            // `st` is this load's own record: a superseded load only ever writes to its own.
            const st = this.load = { id, state: "starting", title, fileIndex: 0, fileCount: urls.length,
                                     loaded: 0, total: 0, error: null };
            // The song playing now is being replaced, and the controls wait for the new one.
            this._stopTransport();
            this.songTitle = title;
            this.buffers = [];
            this.regions = [];
            const current = () => id === this.loadId;
            try {
                await this.ensureContext();
                if (!current()) return false;
                const buffers = [];
                for (let i = 0; i < urls.length; i++) {
                    st.fileIndex = i; st.loaded = 0; st.total = 0; st.state = "fetching";
                    const resp = await fetch(urls[i]);
                    if (!resp.ok) throw new Error(`couldn't fetch segment ${i} (HTTP ${resp.status})`);
                    st.total = Number(resp.headers.get("Content-Length")) || 0;
                    let bytes;
                    if (resp.body && resp.body.getReader) {
                        const reader = resp.body.getReader();
                        const chunks = [];
                        for (;;) {
                            const { done, value } = await reader.read();
                            if (!current()) { try { reader.cancel(); } catch (_) {} return false; }
                            if (done) break;
                            chunks.push(value);
                            st.loaded += value.length;
                        }
                        bytes = new Uint8Array(st.loaded);
                        let pos = 0;
                        for (const c of chunks) { bytes.set(c, pos); pos += c.length; }
                    } else {
                        bytes = new Uint8Array(await resp.arrayBuffer());
                        st.loaded = bytes.length;
                    }
                    if (!current()) return false;
                    st.state = "decoding";
                    buffers.push(await this.ctx.decodeAudioData(bytes.buffer));
                    if (!current()) return false;
                }
                this.buffers = buffers;
                this._buildRegions(urls, loopFlags, loopStarts, loopEnds);
                st.fileIndex = urls.length;
                st.state = "ready";
                return true;
            } catch (e) {
                st.state = "error";
                st.error = String((e && e.message) || e);
                if (current()) { this.buffers = []; this.regions = []; }
                return false;
            }
        }

        _ready() { return this.load.state === "ready" && this.regions.length > 0 && !!this.ctx; }

        _buildRegions(urls, loopFlags, loopStarts, loopEnds) {
            this.regions = [];
            if (urls.length === 1 && loopStarts.length > 0) {
                // One file with loop points: it's cut into the part before the first loop (an
                // intro), each loop, the parts between loops, and the part after the last loop (an
                // outro, which Stop plays) -- every one of them a segment, in file order. A part
                // shorter than PART_MIN (a loop starting at 0:00, or ending at the file's end) is
                // left out.
                const duration = this.buffers[0].duration;
                let cursor = 0;
                for (let i = 0; i < loopStarts.length; i++) {
                    if (loopStarts[i] - cursor > PART_MIN) {
                        this.regions.push({ bufferIndex: 0, start: cursor, end: loopStarts[i], loops: false,
                                            name: i === 0 ? "intro" : "bridge" });
                    }
                    this.regions.push({ bufferIndex: 0, start: loopStarts[i], end: loopEnds[i], loops: true,
                                        name: "loop" });
                    cursor = loopEnds[i];
                }
                if (duration - cursor > PART_MIN) {
                    this.regions.push({ bufferIndex: 0, start: cursor, end: null, loops: false, name: "outro" });
                }
            } else {
                for (let i = 0; i < urls.length; i++) {
                    this.regions.push({ bufferIndex: i, start: 0, end: null, loops: !!loopFlags[i],
                                        name: loopFlags[i] ? "loop" : "part" });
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

        /** Seconds into the current region's file, a loop's wraps counted. */
        _position() {
            const region = this.regions[this.regionIndex];
            if (!region || !this.ctx) return 0;
            const { start, end } = this._regionBounds(region);
            let pos = this.startPos + Math.max(0, this.ctx.currentTime - this.startedAt) * this.rate;
            if ((this.manualLoop || region.loops) && pos >= end) pos = start + (pos - start) % (end - start);
            return Math.min(pos, end);
        }

        /** Count from here on (before anything changes how the position moves). */
        _markPosition() {
            if (!this.ctx || this.ctx.currentTime < this.startedAt) return;
            this.startPos = this._position();
            this.startedAt = this.ctx.currentTime;
        }

        // ── Core transport ──────────────────────────────────────────────

        _haltAll(when) {
            for (const s of this.sources) {
                try { s.stop(when || 0); } catch (e) {}
            }
            this.sources = [];
            if (this._tickHandle) { clearInterval(this._tickHandle); this._tickHandle = null; }
        }

        /** Everything stops at once and nothing is pending: the state a fresh load starts from. */
        _stopTransport() {
            this.transportGen++;
            this._haltAll();
            this.playing = false;
            this.pendingAdvance = undefined;
            this.stopRequested = false;
            this.nextBoundaryTime = null;
            this.handoffScheduled = false;
            if (this.paused && this.ctx) this.ctx.resume();  // a pause belonged to the song now gone
            this.paused = false;
        }

        /** Undoes a Stop-now fade that's still running, back to the set volume. */
        _restoreGain() {
            if (!this.gain) return;
            this.gain.gain.cancelScheduledValues(this.ctx.currentTime);
            this._applyVolume(true);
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
            const rate = this._effectiveRate();
            src.playbackRate.value = rate;  // SoundTouch only undoes what this does to the pitch
            if (useLoop || region.end == null) {
                src.start(atTime, startOffset);
            } else {
                // A part cut out of a longer file stops where the part ends, not at the file's end.
                src.start(atTime, startOffset, Math.max(0, end - startOffset));
            }

            // Whatever was playing hands over at exactly atTime -- a looping source would
            // otherwise keep looping underneath the next segment forever.
            for (const old of this.sources) { try { old.stop(atTime); } catch (e) {} }
            this.sources = [src];
            this.cameFrom = this.playing ? this.regionIndex : null;
            this.startedAt = atTime;
            this.startPos = startOffset;
            this.rate = rate;
            this.regionIndex = index;
            this.playing = true;
            this.paused = false;
            this.handoffScheduled = false;

            if (useLoop) {
                // No fixed natural end -- the next boundary is the next time this
                // loop wraps back to `start`.
                const period = (end - start) / rate;
                if (this.ctx.currentTime <= atTime) {
                    // Not audible yet (still scheduled ahead) -- its first
                    // boundary is when it first gets to the loop's end.
                    this.nextBoundaryTime = atTime + (end - startOffset) / rate;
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
            if (useLoop) {
                // A loop wraps on its own, so its boundary has to be moved on by whole periods to the
                // wrap still to come -- left behind, a Stop or Continue would hand over "in the past":
                // at once, cutting the loop short, and with the next segment's end already gone by.
                const { start, end } = this._regionBounds(region);
                const period = (end - start) / this._effectiveRate();
                while (period > 0 && this.nextBoundaryTime < this.ctx.currentTime + 0.02) {
                    this.nextBoundaryTime += period;
                }
            }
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
            const gen = this.transportGen;
            setTimeout(() => {
                if (gen !== this.transportGen) return;  // something has played since
                this.playing = false;
                this.stopRequested = false;
                this.pendingAdvance = undefined;
                this.nextBoundaryTime = null;
                this.sources = [];
                if (this._tickHandle) { clearInterval(this._tickHandle); this._tickHandle = null; }
            }, delayMs);
        }

        // ── Public controls (see the format doc for exact semantics) ────
        // Each returns whether it did anything: none of them act while a song is loading (there's
        // nothing to play yet, and the old song's segments are gone).

        playSegment(index) {
            if (!this._ready()) return false;
            index = Math.max(0, Math.min(index, this.regions.length - 1));
            this.transportGen++;
            this.pendingAdvance = undefined;
            this.stopRequested = false;
            this._haltAll();
            this._restoreGain();
            // Playing again after a pause starts unpaused (a suspended context would stay silent).
            if (this.paused) { this.paused = false; this.ctx.resume(); }
            this._playRegion(index, 0, this.ctx.currentTime + 0.02);
            return true;
        }

        togglePause() {
            if (!this._ready() || !this.playing) return false;
            if (this.paused) { this.ctx.resume(); this.paused = false; }
            else { this.ctx.suspend(); this.paused = true; }
            return true;
        }

        /** Stop, as the format doc has it: from the second-to-last segment, finish it and play the last
            one as an outro; from further back, go over to the last one now; on the last one, finish it.
            Then stop. Stop again while that's under way (or while paused) stops at once. */
        stop() {
            if (!this._ready() || !this.playing) return false;
            if (this.paused || this.stopRequested) { this.stopNow(); return true; }
            const last = this.regions.length - 1;
            this.stopRequested = true;
            this.handoffScheduled = false;
            if (this.regionIndex >= last) {
                this.pendingAdvance = { targetIndex: null, stopAfter: true };
            } else if (this.regionIndex === last - 1) {
                this.pendingAdvance = { targetIndex: last, stopAfter: true };
            } else {
                this._playRegion(last, 0, this.ctx.currentTime + 0.05);
                this.pendingAdvance = { targetIndex: null, stopAfter: true };
            }
            return true;
        }

        /** Silence now (a short fade), whatever is pending. */
        stopNow() {
            if (!this.ctx) return false;
            const wasPaused = this.paused;
            this.transportGen++;
            this.playing = false;
            this.paused = false;
            this.pendingAdvance = undefined;
            this.stopRequested = false;
            this.nextBoundaryTime = null;
            this.handoffScheduled = false;
            if (wasPaused || !this.gain || this.ctx.state !== "running") {
                this._haltAll();
                if (wasPaused) this.ctx.resume();
                return true;
            }
            const now = this.ctx.currentTime;
            const g = this.gain.gain;
            g.cancelScheduledValues(now);
            g.setValueAtTime(g.value, now);
            g.linearRampToValueAtTime(0, now + STOP_FADE);
            this._haltAll(now + STOP_FADE);
            const gen = this.transportGen;
            setTimeout(() => { if (gen === this.transportGen) this._restoreGain(); }, STOP_FADE * 1000 + 100);
            return true;
        }

        continueToSegment(count) {
            if (!count || count < 1 || !this._ready()) return false;
            const target = Math.min(this.regionIndex + count, this.regions.length - 1);
            this.transportGen++;  // a stop already timed for this segment's end no longer applies
            this.stopRequested = false;
            this.pendingAdvance = { targetIndex: target, stopAfter: false };
            this.handoffScheduled = false;
            return true;
        }

        setLoop(start, end) {
            if (!this._ready()) return false;
            this._markPosition();
            this.manualLoop = { start, end };
            if (this.startPos >= end) this.startPos = start;  // (the source goes back to the loop's start)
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
            if (!this._ready()) return false;
            this._markPosition();
            this.manualLoop = null;
            const region = this.regions[this.regionIndex];
            const src = this.sources[this.sources.length - 1];
            if (src) { src.loop = !!(region && region.loops); }
            this.handoffScheduled = false;
            if (this.playing && region) {
                const { end } = this._regionBounds(region);
                this.nextBoundaryTime = this.ctx.currentTime + (end - this.startPos) / this.rate;
            }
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
            if (rate === this.rate) return;
            for (const s of this.sources) {
                if (instant) s.playbackRate.setValueAtTime(rate, this.ctx.currentTime);
                else {
                    s.playbackRate.setValueAtTime(this.rate, this.ctx.currentTime);
                    s.playbackRate.linearRampToValueAtTime(rate, this.ctx.currentTime + RAMP);
                }
            }
            this._markPosition();
            // The boundary comes that much sooner or later (a handoff already scheduled stays where it is).
            if (this.playing && this.nextBoundaryTime != null && !this.handoffScheduled) {
                const remaining = Math.max(0, this.nextBoundaryTime - this.ctx.currentTime);
                this.nextBoundaryTime = this.ctx.currentTime + remaining * this.rate / rate;
            }
            this.rate = rate;
        }

        /** Play as the DM's player does (core/table_audio.py's `play`): only what's different changes, and
            the position only if it's out by more than anyone would notice. */
        follow(play) {
            if (!this._ready()) return false;
            const percent = play.volume * 100, pitch = Math.log2(play.pitch) * 100, speed = (play.rate - 1) * 100;
            if (Math.abs(percent - this.volumePercent) > 0.01) this.setVolume(percent);
            if (Math.abs(pitch - this.pitchPercent) > 0.01) this.setPitch(pitch);
            if (Math.abs(speed - this.speedPercent) > 0.01) this.setSpeed(speed);
            if (!play.playing || play.paused) {
                if (this.playing) this.stopNow();
                return true;
            }
            const loop = play.loop ? { start: play.loop[0], end: play.loop[1] } : null;
            const sameLoop = JSON.stringify(loop) === JSON.stringify(this.manualLoop);
            if (this.playing && sameLoop) {
                if (this.ctx.currentTime < this.startedAt && play.region === this.cameFrom) return true;
                if (play.region === this.regionIndex) {
                    const { start, end } = this._regionBounds(this.regions[this.regionIndex]);
                    let gap = Math.abs(this._position() - play.pos);
                    if (loop || this.regions[this.regionIndex].loops) gap = Math.min(gap, Math.abs(end - start - gap));
                    if (gap < 0.35) return true;
                }
            }
            this.transportGen++;
            this.pendingAdvance = undefined;
            this.stopRequested = false;
            this._haltAll();
            this._restoreGain();
            if (this.paused) this.ctx.resume();
            this.manualLoop = loop;
            const { start } = this._regionBounds(this.regions[play.region]);
            this._playRegion(play.region, play.pos - start, this.ctx.currentTime + 0.02);
            return true;
        }

        async setVolume(percent) { this.volumePercent = percent; this._applyVolume(false); }
        async setPitch(percent) { this.pitchPercent = percent; await this.ensureContext(); this._applyPitch(false); }
        async setSpeed(percent) { this.speedPercent = percent; await this.ensureContext(); this._applySpeed(false); }

        getStatus() {
            return {
                songTitle: this.songTitle,
                regionIndex: this.regionIndex,
                regionCount: this.regions.length,
                regionNames: this.regions.map(r => r.name),
                playing: this.playing,
                paused: this.paused,
                volumePercent: this.volumePercent,
                pitchPercent: this.pitchPercent,
                speedPercent: this.speedPercent,
                manualLoop: this.manualLoop,
                // For the players' apps (core/table_audio.py):
                regions: this.regions.map(r => [r.bufferIndex, r.start,
                    r.end != null ? r.end : this.buffers[r.bufferIndex].duration, r.loops]),
                position: this._position(),
                starting: this.playing && !!this.ctx && this.ctx.currentTime < this.startedAt,
                rate: this._effectiveRate(),
                pitch: Math.pow(2, this.pitchPercent / 100),
                contextTime: this.ctx ? this.ctx.currentTime : 0,
                ready: this._ready(),
                load: this.loadStatus(),
                stopRequested: this.stopRequested,
                // What a pending Stop does next: "outro" (go over to the last segment) or "end".
                stopNext: !this.stopRequested || !this.pendingAdvance ? null
                    : (this.pendingAdvance.targetIndex === null ? "end" : "outro"),
                // Seconds until the current segment's next boundary (its end, or the loop's wrap).
                secondsToBoundary: this.playing && this.nextBoundaryTime != null && this.ctx
                    ? Math.max(0, this.nextBoundaryTime - this.ctx.currentTime) : null,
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


def file_url(path) -> str:
    """Where this app serves an audio file from wherever it is on this computer."""
    return f"/song_file/{_register_file(Path(path))}"


# ── Public control API — every one of these is also exactly what an external
#    script should call to fire the equivalent "event" described in the
#    format doc; there's no separate trigger/scripting layer. ──────────────

class SongLoadSuperseded(Exception):
    """A newer load_song (or a page reload) replaced this one before it finished."""


LOAD_POLL_SECONDS = 0.25
loaded_songs: dict[str, Song] = {}  # client id -> the song its engine has ready


async def load_song(
    client: Client,
    song: Song,
    on_progress: Callable[[dict], Awaitable[None] | None] | None = None,
) -> None:
    """Load `song` into the engine, returning once every segment is fetched and decoded.

    The engine starts the load and this polls it, so a long song (fetching and decoding a 28 MB
    opus file takes a while) has no time limit, and `on_progress` (if given) is called with the
    engine's load record each poll: {"state": "starting" | "fetching" | "decoding" | "ready" |
    "error", "fileIndex", "fileCount", "loaded", "total" (bytes of the file being fetched; total
    is 0 when the server didn't say), "error", "title"} -- see `load_fraction`. The playing song
    stops as the load starts, and no control acts until it's ready. Raises RuntimeError if the
    audio couldn't be loaded, SongLoadSuperseded if another load replaced this one.
    """
    loaded_songs.pop(client.id, None)
    await _ensure_engine(client)
    urls = [file_url(seg.path) for seg in song.segments]
    loop_flags = [seg.is_loop for seg in song.segments]
    # json.dumps, not repr() -- repr() of a Python bool list gives [True, False],
    # which isn't valid JS (it needs lowercase true/false); JSON syntax is a
    # valid JS expression for every value used here.
    load_id = await client.run_javascript(
        f"window.__dndMusic.startLoad({json.dumps(song.title)}, {json.dumps(urls)}, "
        f"{json.dumps(loop_flags)}, {json.dumps(song.loop_starts)}, {json.dumps(song.loop_ends)})",
        timeout=10,
    )
    while True:
        load = await client.run_javascript(
            "window.__dndMusic ? window.__dndMusic.loadStatus() : null", timeout=10
        )
        if not load or load.get("id") != load_id:
            raise SongLoadSuperseded(song.title)
        if on_progress is not None:
            result = on_progress(load)
            if inspect.isawaitable(result):
                await result
        if load.get("state") == "ready":
            loaded_songs[client.id] = song
            return
        if load.get("state") == "error":
            raise RuntimeError(load.get("error") or "the audio couldn't be loaded")
        await asyncio.sleep(LOAD_POLL_SECONDS)


def load_fraction(load: dict) -> float | None:
    """How much of a load (load_song's progress record) is done, 0..1 -- or None while that can't be
    told (decoding, or fetching a file whose size the server didn't send)."""
    state = load.get("state")
    if state == "ready":
        return 1.0
    count = max(1, int(load.get("fileCount") or 1))
    index = min(int(load.get("fileIndex") or 0), count)
    if state == "fetching" and load.get("total"):
        part = min(1.0, (load.get("loaded") or 0) / load["total"])
        return (index + part) / count
    if state == "starting":
        return 0.0
    return None


def load_message(load: dict) -> str:
    """A one-line description of a load's progress, for the Music panel."""
    state = load.get("state")
    count = int(load.get("fileCount") or 1)
    which = f" file {int(load.get('fileIndex') or 0) + 1} of {count}" if count > 1 else ""
    if state == "starting":
        return "Starting the audio engine…"
    if state == "fetching":
        loaded_mb = (load.get("loaded") or 0) / 1_000_000
        if load.get("total"):
            return f"Loading{which}: {loaded_mb:.1f} / {load['total'] / 1_000_000:.1f} MB"
        return f"Loading{which}: {loaded_mb:.1f} MB"
    if state == "decoding":
        return f"Decoding{which}…"
    if state == "ready":
        return "Ready"
    if state == "error":
        return f"Couldn't load: {load.get('error')}"
    return ""


async def play_segment(client: Client, index: int) -> None:
    await _ensure_engine(client)
    await client.run_javascript(f"window.__dndMusic.playSegment({int(index)})")


async def toggle_pause(client: Client) -> None:
    await _ensure_engine(client)
    await client.run_javascript("window.__dndMusic.togglePause()")


async def stop(client: Client) -> None:
    """Stop as the format doc has it (via the outro); calling it again while that's under way, or
    while paused, stops at once -- see stop_now."""
    await _ensure_engine(client)
    await client.run_javascript("window.__dndMusic.stop()")


async def stop_now(client: Client) -> None:
    """Silence at once (a short fade), skipping the outro."""
    await _ensure_engine(client)
    await client.run_javascript("window.__dndMusic.stopNow()")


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


async def follow(client: Client, play: dict) -> None:
    """Play as the DM's player does: `play` as in core/table_audio.py."""
    await _ensure_engine(client)
    await client.run_javascript(f"window.__dndMusic.follow({json.dumps(play)})")


async def get_status(client: Client) -> dict:
    await _ensure_engine(client)
    return await client.run_javascript("window.__dndMusic.getStatus()")


async def peek_status(client: Client) -> dict | None:
    """get_status in one round trip, for polling: None if the engine isn't on the page yet."""
    return await client.run_javascript("window.__dndMusic ? window.__dndMusic.getStatus() : null")
