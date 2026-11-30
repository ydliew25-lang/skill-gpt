# 从一张表生成进度轴、音效和章节

先在剪辑软件里完成正片与预告的拼接，再叠加图形和声音。这里的三个 Python 3 脚本只依赖标准库。可以把结果交给剪辑软件，也可以使用带 libass 的 FFmpeg 合成。以下示例从 Skill 根目录运行，新文件均写入单独的工作目录。

## 填入时间和证据

复制 `references/example-cues.csv` 作为起点。示例为虚构的 3 公里路线，正片 3,600 帧，另加 180 帧开头，均为 30 fps，成片共 126 秒。换素材时使用实际总帧数和剪辑工程的恒定帧率。手机原片若为可变帧率，先在工程中确定输出帧率，以该时间轴标帧。29.97 fps 填 `30000/1001`。

| 列 | 填写规则 |
| --- | --- |
| `frame` | 从正片第 0 帧起算，严格递增。一个事件占一行；最后一公里与过门同帧时合并。 |
| `key` | `warmup`、`start`、`km1`、`km2` 等、可选的 `halfway` 与 `sprint`、`finish`、`post`。使用全片进度轴时需要开跑、冲线、赛后三个锚点。只有部分赛段时可单用节点表，按实有镜头自行设计画面。 |
| `label` | 写观众读到的文字，如“约 1 km”或“3 km · 冲线！”。长度以一个镜头看得完为准。 |
| `evidence` | `physical` 表示实物或动作可见，`spoken` 为本人原声，`route` 为路线资料已核对，`inferred` 为推算，`editorial` 为剪辑决定。仅靠路线插值推断跑到某处的时刻，应记为推算。 |

```sh
mkdir -p work
python3 scripts/cue_map.py references/example-cues.csv --fps 30 --body-frames 3600 --intro-frames 180 --chapters work/chapters.ffmeta > work/cues.json
python3 scripts/draw_progress.py work/cues.json work/progress.ass --width 1920 --height 1080 --hint '长按屏幕，为我加速'
python3 scripts/make_accents.py work/cues.json work/accents.wav
```

示例的 `start` 在正片第 150 帧。加 180 帧预告后，它的输出帧号为 330，对应第 11 秒和 48 kHz 音轨的第 528000 个采样点。若底片已经含有本次预告且表格来自该底片，按原点拆回正片帧号；单纯补字幕、没有另加开头时用 `--intro-frames 0` 并以眼前成片为准。每改一次镜头长度，都要更新受影响的节点。

## 合成

- `progress.ass` 包含顶部进度轴、节点弹字和冲刺红色渐变。按输出尺寸设置宽高。可用 `--side left` 把轴换到左上，或用 `--no-hits` 保留进度轴、逐镜自排花字。若预告选了其他动作，可用 `--preview-label` 改写“冲线预告”。先确认本机有可显示中文的字体。默认版式以画面为依据复核；若旧成片自带进度条，先清理或完整覆盖旧轴。
- `accents.wav` 是与成片等长的单声道效果轨，起点直接对齐成片第零帧。与本人原声分轨试听，在说话、呼吸或报地名处降低重音。可用 `--level-db -16` 降低整条效果轨。
- `chapters.ffmeta` 可供 FFmpeg 写入视频章节。散步、纯风景段或素材没有拍到的阶段，按需要选用工具。

将剪好的画面与现场声导出为 `work/picture.mp4`。以下示例假定该文件已经有完整原声音轨，时长等于 `total_frames / fps`。地点、手势、口播字幕依照每个镜头单独排好。如果还有独立 ASS 字幕层，可在同一视频滤镜链中按层叠加。

```sh
cd work
ffmpeg -i picture.mp4 -i accents.wav -f ffmetadata -i chapters.ffmeta \
  -filter_complex "[0:v]ass=progress.ass[v];[0:a:0][1:a:0]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95:level=0:latency=1[a]" \
  -map '[v]' -map '[a]' -map_metadata 0 -map_chapters 2 \
  -c:v libx264 -crf 18 -pix_fmt yuv420p -c:a aac -b:a 224k -movflags +faststart race-vlog.mp4
```

限幅仅作防峰值，实际音量由试听决定。已有成片若本身就有公里音效，挑需要替换的节点单独混合，避免叠两次。示例使用可分发的 SDR 输出；有既定 HDR 或竖屏母版时，遵循目标色彩空间、尺寸和帧率。

## 核查实际成片

```sh
ffprobe -v error -show_streams -show_chapters -show_format -of json race-vlog.mp4
ffmpeg -v error -xerror -i race-vlog.mp4 -map 0:v:0 -map 0:a:0 -f null -
```

核对视频和声音时长、首尾皆可播放、章节最后一个终点正确。在播放器按输出帧定位“里程牌首次清晰出现”“身体穿过拱门”和“赛后第一次开口”。另抽查被修的旧字幕淡入、淡出各一帧，以及所有易被进度轴遮住的脸、手和路牌。这些检查需要看导出的画面和听混合后的声音。
