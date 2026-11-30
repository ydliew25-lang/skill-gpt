"""Render an effects-only mono PCM WAV from cue_map.py JSON. Mix under the live sound."""
import argparse
import json
import math
import random
import re
import sys
import wave
from array import array
from fractions import Fraction
from pathlib import Path
from tempfile import NamedTemporaryFile

# Each hit combines a falling drum tone and a quiet, filtered noise transient.
# Duration (seconds), final pitch (Hz), initial pitch offset (Hz) and decay.
TIMBRES = {
    "stage": (0.17, 190, 180, 8.5),
    "km": (0.30, 87, 145, 5.0),
    "finish": (0.56, 70, 145, 3.8),
    "step": (0.092, 125, 65, 19.0),
}


def make_hit(kind, rate):
    duration, pitch, sweep, decay = TIMBRES[kind]
    count = round(duration * rate)
    noise = random.Random(7241)
    filtered = 0.0
    wavelet = array("f")
    for index in range(count):
        t = index / rate
        phase = math.tau * (pitch * t + sweep * (1 - math.exp(-21 * t)) / 21)
        filtered = 0.65 * filtered + 0.35 * noise.uniform(-1, 1)
        sound = 0.8 * math.sin(phase) * math.exp(-decay * t)
        sound += 0.22 * filtered * math.exp(-32 * t)
        if kind == "finish":
            sound += 0.16 * math.sin(math.tau * 392 * t) * math.exp(-5 * t)
        edge = max(0.0, min(1.0, t / 0.003, (count - 1 - index) / (0.025 * rate)))
        wavelet.append(sound * edge)
    return wavelet


def list_hits(cues, rate, total):
    hits = []
    positions = {}
    for cue in cues:
        key, start = cue["key"], cue["audio_sample"]
        if not isinstance(start, int) or not 0 <= start < total or key in positions:
            raise ValueError(f"invalid or duplicate cue: {key}")
        positions[key] = start
        if re.fullmatch(r"km[0-9]+(?:\.[0-9]+)?", key):
            hits.append((start, "km", 0.82))
        elif key == "halfway":
            hits.append((start, "stage", 0.43))
        elif key == "finish":
            hits.append((start, "finish", 1.0))
        elif key in {"warmup", "start", "post", "reflection"}:
            hits.append((start, "stage", 0.53))
    if "sprint" in positions and "finish" in positions:
        finish = positions["finish"]
        start = max(positions["sprint"], finish - 12 * rate)
        if start >= finish:
            raise ValueError("sprint cue must precede finish")
        step = start
        while step + 0.18 * rate < finish:
            progress = (step - start) / (finish - start)
            hits.append((step, "step", 0.12 + 0.24 * progress))
            step += max(1, round(rate * (0.62 - 0.36 * progress)))
    return sorted(hits)


def render(plan, output, level_db):
    rate = plan["sample_rate"]
    if not isinstance(rate, int) or rate < 8000 or rate > 192000:
        raise ValueError("sample rate must be between 8000 and 192000 Hz")
    fps, frames = Fraction(plan["fps"]), plan["total_frames"]
    if fps <= 0 or not isinstance(frames, int) or frames <= 0:
        raise ValueError("fps and total_frames must be positive")
    total = round(rate * frames / fps)
    if total < 1 or total * 2 + 36 > 0xffffffff:
        raise ValueError("duration outside standard PCM WAV limits")
    hits = list_hits(plan["cues"], rate, total)
    sounds = {kind: make_hit(kind, rate) for kind in {h[1] for h in hits}}
    gain = math.floor(32767 * 10 ** (level_db / 20))
    # Stream silence around the sparse samples, keeping memory bounded on long runs.
    with wave.open(str(output), "wb") as wav:
        wav.setparams((1, 2, rate, total, "NONE", "not compressed"))
        cursor = 0
        for block in range(0, total, rate):
            size = min(rate, total - block)
            stop = block + size
            while cursor < len(hits) and hits[cursor][0] + len(sounds[hits[cursor][1]]) <= block:
                cursor += 1
            mix = [0.0] * size
            active = False
            for idx in range(cursor, len(hits)):
                start, kind, strength = hits[idx]
                if start >= stop:
                    break
                wavelet = sounds[kind]
                for pos in range(max(block, start), min(stop, start + len(wavelet))):
                    mix[pos - block] += wavelet[pos - start] * strength
                active = True
            if not active:
                wav.writeframesraw(bytes(size * 2))
                continue
            pcm = array("h", (round(max(-1.0, min(1.0, value)) * gain) for value in mix))
            if sys.byteorder != "little":
                pcm.byteswap()
            wav.writeframesraw(pcm.tobytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cue_map", type=Path)
    parser.add_argument("output", type=Path, help="effects-only .wav path")
    parser.add_argument("--level-db", type=float, default=-12,
                        help="output peak ceiling in dBFS (default -12, maximum 0)")
    args = parser.parse_args()
    temp = None
    try:
        if not -96 <= args.level_db <= 0:
            raise ValueError("--level-db must be between -96 and 0")
        if args.output.resolve() == args.cue_map.resolve():
            raise ValueError("use different paths for the cue map and WAV")
        plan = json.loads(args.cue_map.read_text(encoding="utf-8"))
        with NamedTemporaryFile(dir=args.output.parent, delete=False) as tmp:
            temp = Path(tmp.name)
        render(plan, temp, args.level_db)
        temp.replace(args.output)
    except (OSError, ValueError, KeyError, TypeError, ZeroDivisionError) as error:
        parser.error(str(error))
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
