"""Map body-timeline milestones to the finished picture, audio and chapters.

Frame 0 is the first visible frame. A cue falls on its frame's leading edge.
JSON on stdout. All chapter intervals and the body end are end-exclusive.
"""
import argparse
import csv
import json
import sys
from fractions import Fraction
from pathlib import Path

FIELDS = ("frame", "key", "label", "evidence")
EVIDENCE = {"physical", "spoken", "route", "inferred", "editorial"}


def read_cues(path, fps, body_frames, intro_frames, sample_rate):
    cues = []
    keys = set()
    last = -1
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if sorted(reader.fieldnames or []) != sorted(FIELDS):
            raise ValueError(f"CSV needs these columns: {', '.join(FIELDS)}")
        for row in reader:
            if None in row or any(not col or not col.strip() for col in row.values()):
                raise ValueError(f"CSV line {reader.line_num}: missing or extra field")
            key, label, evidence = (row[name].strip() for name in FIELDS[1:])
            frame = int(row["frame"])
            if not last < frame < body_frames:
                raise ValueError(f"{key}: frames must be in ascending order, within 0..{body_frames-1}")
            if key in keys:
                raise ValueError(f"duplicate key: {key}")
            if evidence not in EVIDENCE:
                raise ValueError(f"{key}: evidence must be one of {', '.join(sorted(EVIDENCE))}")
            if any(char in label for char in "\n\r\x00"):
                raise ValueError(f"{key}: label must be a single line")
            output_frame = intro_frames + frame
            seconds = output_frame / fps
            cues.append(dict(key=key, label=label, evidence=evidence,
                             body_frame=frame, output_frame=output_frame,
                             seconds=round(float(seconds), 9),
                             audio_sample=round(seconds * sample_rate)))
            keys.add(key)
            last = frame
    if not cues:
        raise ValueError("at least one cue is required")
    return cues


def chapters(cues, fps, intro_frames, body_frames):
    entries = [(c["output_frame"], c["label"]) for c in cues]
    if cues[0]["body_frame"] > 0:
        entries.insert(0, (intro_frames, "正片"))
    if intro_frames:
        entries.insert(0, (0, "片头"))
    ends = [frame for frame, _ in entries[1:]] + [intro_frames + body_frames]
    lines = [";FFMETADATA1"]
    for (start, title), end in zip(entries, ends):
        title = "".join(("\\" if char in "\\=;#" else "") + char for char in title)
        lines.extend(("[CHAPTER]", f"TIMEBASE={fps.denominator}/{fps.numerator}",
                      f"START={start}", f"END={end}", f"title={title}"))
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path, help="UTF-8 CSV with frame,key,label,evidence")
    parser.add_argument("--fps", default="30", help="interchange timeline rate, e.g. 30 or 30000/1001")
    parser.add_argument("--body-frames", type=int, required=True, help="number of frames before adding this intro")
    parser.add_argument("--intro-frames", type=int, default=0, help="newly prepended frames")
    parser.add_argument("--sample-rate", type=int, default=48000, help="audio timeline sample rate in Hz")
    parser.add_argument("--chapters", type=Path, help="optional FFmetadata chapter output")
    args = parser.parse_args()
    try:
        fps = Fraction(args.fps)
        if fps <= 0 or args.sample_rate <= 0 or args.body_frames <= 0 or args.intro_frames < 0:
            raise ValueError("fps, body-frames and sample-rate must be positive; intro-frames must be nonnegative")
        cues = read_cues(args.csv, fps, args.body_frames, args.intro_frames, args.sample_rate)
        if args.chapters:
            if args.chapters.resolve() == args.csv.resolve():
                raise ValueError("chapter output must differ from CSV input")
            args.chapters.write_text(chapters(cues, fps, args.intro_frames, args.body_frames), encoding="utf-8")
        json.dump(dict(fps=str(fps), sample_rate=args.sample_rate, intro_frames=args.intro_frames,
                       body_frames=args.body_frames, total_frames=args.intro_frames + args.body_frames,
                       cues=cues), sys.stdout, indent=2, ensure_ascii=False)
        print()
    except (OSError, ValueError, csv.Error, ZeroDivisionError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
