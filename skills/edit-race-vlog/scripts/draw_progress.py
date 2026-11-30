"""Turn cue_map.py output into a continuous ASS progress strip and milestone hits."""
import argparse
import bisect
import json
import math
import re
from fractions import Fraction
from pathlib import Path


def stamp(seconds):
    # Floor cue times so the boundary belongs to the intended output frame.
    cs = math.floor(seconds * 100 + 1e-7)
    return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def color(a, b, amount):
    r, g, bl = (round(x + (y - x) * amount) for x, y in zip(a, b))
    return f"&H{bl:02X}{g:02X}{r:02X}&"


def safe_text(s):
    # Literal ASS override braces and escape sequences are not part of a caption.
    return str(s).replace("\\", "＼").replace("{", "｛").replace("}", "｝").replace("\n", " ").replace("\r", " ")


def draw(data, width, height, hint, side, impacts, preview_label="冲线预告"):
    fps = Fraction(data["fps"])
    if fps <= 0 or min(width, height) < 240:
        raise ValueError("use a positive fps and picture dimensions of at least 240 px")
    total = float(data["total_frames"] / fps)
    intro = float(data["intro_frames"] / fps)
    if not 0 <= intro < total:
        raise ValueError("invalid intro or film duration")
    cues = data["cues"]
    by_key = {c["key"]: float(c["output_frame"] / fps) for c in cues}
    times = list(by_key.values())
    if len(times) != len(cues) or not all(intro <= t < total for t in times) or any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError("use unique keys and increasing frame numbers from cue_map.py")
    if not all(k in by_key for k in ("start", "finish", "post")) or not by_key["start"] < by_key["finish"] < by_key["post"]:
        raise ValueError("include start, finish and post in this order; sprint is optional")
    start, finish, post = (by_key[k] for k in ("start", "finish", "post"))
    sprint = by_key.get("sprint", finish)
    if not start <= sprint <= finish:
        raise ValueError("put sprint between start and finish")

    # Fixed pre- and post-race portions keep short real-world stages readable.
    kilometre = re.compile(r"^km(\d+(?:\.\d+)?)$")
    milestones = [(c, by_key[c["key"]]) for c in cues if kilometre.fullmatch(c["key"])]
    if any(not start < t < finish for _, t in milestones):
        raise ValueError("put km nodes after start and before finish; finish itself marks the last distance")
    nodes = [(0, 0.0), (intro, 0.0), (start, .17)]
    # Use equal sections for explicit milestone nodes; the track is a film index.
    for i, (_, t) in enumerate(milestones, 1):
        nodes.append((t, .17 + .60 * i / (len(milestones) + 1)))
    nodes += [(finish, .77), (post, .83), (total, 1.)]
    nodes = sorted(dict(nodes).items())
    anchors = [t for t, _ in nodes]

    def progress(t):
        i = min(max(bisect.bisect_right(anchors, t) - 1, 0), len(nodes) - 2)
        a, p = nodes[i]
        b, q = nodes[i + 1]
        return p + (q - p) * (t - a) / (b - a)

    lines = [f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
ScaledBorderAndShadow: yes
WrapStyle: 2

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Race,Noto Sans CJK SC,40,&H00FFFFFF,&H00FFFFFF,&H002A202C,&H60201025,0,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1

[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text"""]

    def event(layer, a, b, tags, content):
        if stamp(b) != stamp(a):
            lines.append(f"Dialogue: {layer},{stamp(a)},{stamp(b)},Race,,0,0,0,,{{{tags}}}{content}")

    def box(layer, a, b, x, y, w, h, ink, tags=""):
        path = f"m 0 0 l {max(1,round(w))} 0 {max(1,round(w))} {max(1,round(h))} 0 {max(1,round(h))}"
        event(layer, a, b, rf"\an7\pos({x:.1f},{y:.1f})\p1\1c{ink}\bord0\shad0" + tags, path)

    def label(layer, a, b, x, y, s, ink, message, extra=""):
        event(layer, a, b, rf"\pos({x:.1f},{y:.1f})\fs{s:.1f}\1c{ink}" + extra, safe_text(message))

    cooldown = min(post, finish + 1.15) if sprint < finish else finish
    cuts = {0, intro, start, sprint, finish, cooldown, post, total, *anchors}
    # The geometry only changes during sprint and cooldown. Elsewhere one
    # animated fill per interval suffices, even for feature-length recordings.
    if sprint < finish:
        for a, b in [(sprint, finish), (finish, cooldown)]:
            count = max(1, math.ceil((b - a) * 15))
            cuts.update(a + (b - a) * i/count for i in range(1, count))
    cuts = sorted(cuts)
    u = min(width / 1920, height / 1080) if width >= height else width / 1080
    # Fix the horizontal edge opposite the expansion, keeping the panel in frame.
    base_w = width * (.47 if width >= height else .79)
    edge = width * .025
    top = height * .025
    white = "&HF5F9FF&"
    markers = milestones + [(next(c for c in cues if c["key"] == "finish"), finish)]
    finish_caption = markers[-1][0]["label"]
    final_distance = re.search(r"(\d+(?:\.\d+)?)\s*(?:km(?![a-z])|公里)", finish_caption, re.IGNORECASE)
    finish_tick = final_distance[1] + " km" if final_distance else "冲线"
    stride = max(1, math.ceil(len(markers) / (4 if width < height else 6)))
    tick_labels = [c for i, c in enumerate(markers) if (i + 1) % stride == 0 or i == len(markers) - 1]

    for a, b in zip(cuts, cuts[1:]):
        mid = (a + b) / 2
        f = 0.
        if sprint <= mid < finish:
            f = (mid - sprint) / (finish - sprint)
        elif finish <= mid < cooldown:
            f = (cooldown - mid) / (cooldown - finish)
        heat = f * f * (3 - 2 * f)
        scale = 1 + .105 * heat
        size = u * scale
        panel = base_w * scale
        left = edge if side == "left" else width - edge - panel
        pad = panel * .036
        track = panel - 2 * pad
        x, y = left + pad, top + 48 * size
        ink = color((200,168,251), (255,90,76), heat)
        bg = color((38,31,49), (111,29,39), heat)
        box(15, a, b, left, top, panel, 90 * size, bg)
        phase = 0 if mid < start else 1 if mid < post else 2
        for i, (name, loc, align) in enumerate([("赛前热身",0,4),("正式开跑",.5,5),("赛后感想",1,6)]):
            label(16, a, b, x + loc * track, top + 25 * size, 24 * size,
                  white if i == phase and mid >= intro else "&HBAB4C1&", name, rf"\an{align}\b1")
        box(16, a, b, x, y, track, 3 * size, "&H817684&")
        p0, p1 = x + track * progress(a), x + track * progress(b)
        # Libass interpolates rectangular clipping; anchor the full-width fill underneath.
        clip = rf"\clip({int(x)-1},0,{round(p0)},{height})\t(\clip({int(x)-1},0,{round(p1)},{height}))"
        box(17, a, b, x, y, track, 4 * size, ink, clip)
        r = 4 * size
        event(18, a, b, rf"\an7\move({p0-r:.2f},{y-r/2:.2f},{p1-r:.2f},{y-r/2:.2f})\p1\1c{white}",
              f"m 0 {round(r)} l {round(r)} 0 {round(2*r)} {round(r)} {round(r)} {round(2*r)}")
        for c, t in tick_labels:
            match = kilometre.fullmatch(c["key"])
            text = (("约" if c["evidence"] == "inferred" else "") + match[1] + " km") if match else finish_tick
            label(18, a, b, x + track*progress(t), top + 70*size, 19*size, white, text)
        status = preview_label if mid < intro else "说些有的没的" if phase == 2 else hint
        if status:
            label(18, a, b, x, top + 70*size, 17*size, "&HDBC9E4&", status, r"\an4")

    if impacts:
        for i, c in enumerate(cues):
            t = by_key[c["key"]]
            end = min(total, t + 1.12, by_key[cues[i+1]["key"]] if i+1 < len(cues) else total)
            caption = c["label"]
            if c["evidence"] == "inferred" and "约" not in caption and "估" not in caption:
                caption = "约 " + caption
            caption = caption.rstrip("。!！") + "！"
            strike = rf"\an4\b1\bord{3*u:.1f}\shad{2*u:.1f}\fscx75\fscy75\t(0,110,\fscx118\fscy118)\t(110,230,\fscx100\fscy100)\fad(15,140)"
            size = min(106*u, .80*width/(len(caption)+1))
            label(36,t,end,width*.10,height*.54,size,"&HE7F6FF&" if c["key"] != "finish" else "&H9BC6FF&",caption,strike)
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("map", type=Path, help="JSON exported by cue_map.py")
    parser.add_argument("output", type=Path, help="ASS subtitle output")
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--side", choices=("left","right"), default="right", help="upper corner for the strip")
    parser.add_argument("--hint", default="", help="optional brief text such as 长按为我加速")
    parser.add_argument("--preview-label", default="冲线预告", help="short label used only during an inserted intro")
    parser.add_argument("--no-hits", action="store_true", help="draw the strip only")
    args = parser.parse_args()
    try:
        if args.map.resolve() == args.output.resolve():
            raise ValueError("ASS output must differ from JSON input")
        data = json.loads(args.map.read_text(encoding="utf-8"))
        out = draw(data, args.width, args.height, args.hint, args.side, not args.no_hits, args.preview_label)
        args.output.write_text(out, encoding="utf-8")
    except (ValueError, KeyError, TypeError, ZeroDivisionError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
