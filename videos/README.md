# Video

A narrated vertical video of the board (1080 x 1920, 30 fps, about a minute), built by script from the design files:
KiCad renders of the board, a Rhino animation of the case going together, captions in the black and yellow of the
firmware's web page, recorded narration and a music track.

`out/esp32-relay-b_vertical.mp4` is the current cut; `out/esp32-relay-b_cover.png` is a cover frame.

| Time (approx.) | Shot | Made from |
|---|---|---|
| 0:00 | Hook: fast spin, "20 A metered smart outlet" | `scripts/render_spin.sh` (KiCad ray tracer) |
| 0:03 | Slow orbit with three captions | `scripts/render_orbit.sh` |
| 0:10 | Board tour: ESP32-S3, microSD, real-time clock, relay, power monitoring | `scripts/render_top.sh`, regions in `build.py` (`TOUR`) |
| 0:35 | Assembly: board, cords, clamp bars, display and lid | `scripts/rhino_assembly.py` |
| 0:46 | Low voltage / mains: tinted halves, slot, Line and Neutral planes | `scripts/render_top.sh`, `scripts/dump_copper.py` |
| 0:56 | Web page scrolling in a phone outline | `../docs/web-phone.png` |
| 1:00 | End card | `build.py` |

## Build

```sh
python3 scripts/build.py          # captions, segments, audio mix -> out/esp32-relay-b_vertical.mp4 (about a minute)
python3 scripts/record_server.py  # narration recorder at http://127.0.0.1:8765/
```

Needs `ffmpeg`, Google Chrome (captions are HTML pages in `overlay/theme.css` styling, screenshotted headless) and
Python 3. A shot is stretched automatically when its narration take runs longer than the shot.

Not in the repository:

* **Rendered frames** (`frames/`, about 450 MB). Regenerate them with `render_spin.sh 0 89`, `render_orbit.sh 0 209`,
  `render_top.sh` (KiCad 10) and `rhino_assembly.py` (Rhino, after importing `../case/esp32_relay_b_case.3dm` into an
  empty document). `rhino_assembly.py` gathers steps that were run interactively and has not been re-run as one
  script.
* **The music track** (`audio/music.mp3`). It is licensed for use in the video, not for redistribution on its own;
  supply your own track under that name. Without one the build uses a quiet synthesised pad.

`audio/narration/` holds the recorded takes, one WAV per line (`s1` ... `s6` for the shots, `t1` ... `t5` for the board
tour). A line without a take falls back to a macOS system voice, which is a placeholder only: do not publish a cut
that uses it.

The earth track is kept out of frame on purpose (see the review notes on the 2 mm earth track), and the cord set shown
is a 15 A NEMA 5-15 pair.
