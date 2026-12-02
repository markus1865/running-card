# running-card

[![Smoke test](https://github.com/markus1865/running-card/actions/workflows/smoke.yml/badge.svg)](https://github.com/markus1865/running-card/actions/workflows/smoke.yml)

Generate a transparent-background PNG or SVG card with running or cycling
stats. The tool reads a GPX, FIT, or TCX file and draws the route and a profile
graph.

The card is made for overlay on a photo or a video. The background stays
transparent. The text is white. Add an outline when the background is light or
busy.

## Examples

### Cards

These two cards come from `examples/demo.gpx`. The dark background is only for
the preview. The PNG file keeps a transparent background.

Vertical layout, `--width 800`:

<img src="examples/vertical-preview.png" width="300" alt="Vertical card: distance, time, pace, elevation, route, and elevation profile">

Horizontal layout, `--layout h --width 3200 --height 700`:

<img src="examples/horizontal-preview.png" width="820" alt="Horizontal banner: the four stats in one row, the route on the right, and the elevation profile below">

### On a photo

The frame below is a real photo from the Dagersheim forest run. The card comes
from the FIT file of the watch, so the data is real. The card sits on the left
side, clear of the runner.

<img src="examples/setup-race.jpg" width="480" alt="Vertical card on the left of a race photo: 10.28 km, 37:22, 3:38 per km, 56 m of climb">

The card is the same PNG file, so it also goes into a video editor as an
overlay. `make_examples.py` puts the card on the photo with Pillow. You can also
put a card on a photo in one step:

```
python running_card.py examples/dagersheim-waldlauf.fit \
    --background examples/backgrounds/race-dagersheim.jpg \
    --position left --output setup.jpg
```

The tool centres the card vertically. The example script places it at the
bottom left, where the runner is clear.

The two sample cards use `--outline-width`, so the white text stays readable on
a white page. The race card uses the default, `--outline 0`, because the
blurred photo behind it is dark and even. Add an outline when the background is
light or busy.

The option has two names: `--outline-width` and `--outline`.

### Files in `examples/`

1. `demo.gpx`: a 12 km run with 56 m of climb. The track is made up, not a real
   run.
2. `vertical.png` and `horizontal.png`: the cards, with a transparent
   background.
3. `vertical-preview.png` and `horizontal-preview.png`: the cards on a dark
   background.
4. `dagersheim-waldlauf.fit`: the watch file of a real 10 km race.
5. `race-card.png`: the card from that file.
6. `setup-race.jpg`: the card on a race photo. The photo is the author's own.
7. `backgrounds/race-dagersheim.jpg`: the photo without the card.
8. `make_examples.py`: builds the files again. Run
   `python examples/make_examples.py`.

## What the card shows

The stats appear in this order:

1. Distance in kilometres or miles.
2. Time, from the first to the last track point, as `HH:MM:SS` or `MM:SS`.
   `--time moving` removes stops.
3. Pace in `min/km`, or speed in `km/h`.
4. A grade-adjusted pace, when you use `--gap add` or `--gap replace`.
5. Elevation gain in metres, when the file has altitude data.
6. The GPS route, when the file has position data.
7. A profile graph below the route. It shows elevation, heart rate, or pace.

The tool leaves out a stat when the file has no data for it. For example, a GPX
file without an `<ele>` element gets no elevation stat and no elevation graph.

## Units

`--units metric` is the default. `--units imperial` shows miles, `min/mi`,
`mph`, and feet. The conversion applies to the stats, the GAP stat, and the graph
labels.

## Layouts

The vertical layout stacks the stats from top to bottom. The route is a square
block below the stats. The profile graph sits below the route.

The horizontal layout puts the stats in one row. Use it for wide banners and
video lower thirds. A thin separator line divides the stats from the route.
The route uses the full height of the stats row. The profile graph sits below
the row, so the final image is taller than `--height`.

The route keeps its true shape in both layouts. The tool corrects the length of
a longitude degree for the latitude, so a route does not look stretched.

### Fixed height

In the vertical layout, `--height` sets the final canvas height. The content is
centred in the canvas. If the content needs more height than `--height`, the
tool prints a warning and uses the natural height. It does not clip the card.

In the horizontal layout, `--height` sets the stats row and the route height.
The profile graph adds its own height below the row.

### Social presets

The presets set the size and use a compact two-column stats grid:

1. `--preset square`: 1080 x 1080.
2. `--preset portrait`: 1080 x 1350.
3. `--preset story`: 1080 x 1920.

The card fills the preset canvas. Do not combine a preset with `--width`,
`--height`, or `--layout h`.

## Time and pace

The default is elapsed time. `--time moving` removes the time of stops and long
gaps. A gap counts as a pause when it is longer than 30 seconds or 10 times the
median sample gap, whichever is larger. The larger value protects files with
sparse sampling.

The GPS distance also skips a pause gap and a jump that needs a speed above
30 m/s. This stops a tunnel or a GPS error from adding a straight line to the
distance.

For FIT files, `--distance-source` and `--pace-source` choose `gps` or
`footpod`. The two choices work independently. The average pace uses the
distance of the pace source. A card can show the footpod distance and the GPS
pace at the same time.

Pace seconds always round. A pace of 3:59.6 becomes 4:00.

## Grade-adjusted pace

Use `--gap` to show a grade-adjusted pace (GAP):

1. `--gap off` is the default. The card has no GAP stat.
2. `--gap add` keeps the normal pace and adds a GAP stat.
3. `--gap replace` shows GAP in place of the normal pace.

GAP is the pace that the same effort would give on flat ground. The tool
resamples the elevation profile every 20 m, smooths the grade over up to 100 m,
and uses the Minetti running cost curve. It clips the grade at 30 % in each
direction. GAP uses the elevation samples and the selected distance source.

GAP needs altitude samples. Without them, the tool prints a warning. With
`add`, it leaves out the GAP stat. With `replace`, it keeps the normal pace or
speed.

GAP is always a pace. With `--metric speed`, `add` shows speed and GAP.
`replace` shows GAP in place of speed. The add mode adds a fifth stat, so
`replace` fits narrow cards better. The cost curve is for running, not cycling.

## Profile graph

Choose the graph with `--graph`:

1. `--graph elevation`: the default. It needs altitude data.
2. `--graph hr`: heart rate. It needs heart rate data. FIT and TCX files can
   have it. A GPX file needs a Garmin TrackPointExtension with `hr`.
3. `--graph pace`: pace from the speed samples. The line is smoothed. With
   `--metric speed`, the graph shows speed in `km/h` or `mph` instead.

The pace graph puts the fastest part at the top. The elevation and heart rate
graphs put the highest value at the top. The top and bottom labels show the
values at those points.

The x-axis uses distance, not point number. Pauses and uneven sampling do not
stretch the graph.

## Output formats

### PNG

PNG is the default. The background is transparent. The text, route, start
marker, and finish marker are separate parts of the overlay.

### SVG

Use `--format svg`, or an output name with `.svg`. The text, route, and graph
are vector. The font family comes from the loaded font. Install the same font
for exact text positions. A viewer without the font uses a fallback.

An SVG with `--background` embeds the photo and stays a vector card on top of
it. The file is larger because the photo is inside it.

### JPEG

A JPEG has no transparency. Add `--background` to use a JPEG. The default
output name ends in `.jpg`. Use an output name with `.png`, or `--format png`,
for a lossless file.

## Put the card on a photo

Use `--background photo.jpg`. The tool picks a card width from the photo, then
scales the card to fit. Use `--width` for a larger card.

1. `--position left` is the default.
2. `--position right` puts the card at the right edge.
3. `--position center` centres the card.
4. `--blur 8` blurs the photo with a radius of 8 pixels.

The card is centred vertically. With `left` or `right`, a margin of 2 % of the
photo width stays at the edge.

## Batch mode

Pass a folder or a glob instead of one file:

```
python running_card.py runs/
python running_card.py "runs/*.fit"
python running_card.py runs/ --output cards/
```

The tool writes one card for each file. The output must be a folder path. The
tool creates the folder. The tool continues after an error and exits with code
1 if any file fails.

For one input, `--output` is a file name. Add a trailing slash when you want a
new folder:

```
python running_card.py my_run.fit --output cards/
```

## Options

| Option | Value | Default | Effect |
| --- | --- | --- | --- |
| `FILE` | path, folder, or glob | none | GPX, FIT, or TCX input. When you omit it, the tool asks for the stats by hand. |
| `--distance-source` | `gps`, `footpod` | `footpod` | Distance source for FIT files. |
| `--pace-source` | `gps`, `footpod` | `footpod` | Pace source for FIT files. |
| `--time` | `elapsed`, `moving` | `elapsed` | Show elapsed or moving time. |
| `--metric` | `pace`, `speed` | `pace` | Show pace in min/km or speed in km/h. |
| `--units` | `metric`, `imperial` | `metric` | Metric or imperial units. |
| `--layout` | `v`, `h` | `v` | Vertical or horizontal layout. |
| `--width` | pixels | 1200 for `v`, 3200 for `h` | Canvas width. |
| `--height` | pixels | auto | Vertical: final height. Horizontal: stats row and route height. |
| `--preset` | `square`, `portrait`, `story` | none | Social canvas with a compact stats grid. |
| `--outline-width`, `--outline` | pixels | `0` | Text outline width. `0` turns the outline off. |
| `--ele-band` | metres | `1.0` | Elevation hysteresis band. See the note below. |
| `--graph` | `elevation`, `hr`, `pace` | `elevation` | Profile graph. |
| `--gap` | `off`, `add`, `replace` | `off` | Add a grade-adjusted pace, or use it in place of the pace. |
| `--accent` | hex colour | `#FC5202` | Route and graph colour. |
| `--line-width` | pixels | auto | Route and graph line width. The default grows with the card width. |
| `--background` | path | none | Photo for the card. |
| `--position` | `left`, `right`, `center` | `left` | Card position on the photo. |
| `--blur` | pixels | `0` | Blur radius for the photo. |
| `--format` | `png`, `jpg`, `svg` | output name, else PNG | Output format. A background defaults to JPEG. |
| `--output` | path or folder | input name with a new ending | Output file or folder. |

## Elevation gain

The tool does not add up each height change. A GPS track has small height
noise, and a simple sum adds this noise to the result. The tool counts a climb
only after the track rises above the last low point by a set band.

1. `--ele-band 1.0` matches Garmin Connect.
2. `--ele-band 8.0` matches the stronger noise filter of Runalyze, and gives a
   lower value.

The tool computes the gain from the track samples. A watch can record another
total in its session message. For the sample race, the watch session says 48 m
and the tool shows 56 m with the default band. Use `--ele-band` when you want a
stronger filter. The GAP stat uses the same elevation samples. It does not use
the gain value.

## Memory and speed

The render layers have a pixel cap. A large card does not need several
gigabytes of memory. The tool also reduces the number of route points before it
draws the line. The default 1200 px card uses about 300 MB of peak memory.

## Colour and transparency

The route line and the profile graph use Strava orange (`#FC5202`) by default.
Use `--accent` to set another colour. The route has a white start disc and a
checkered finish disc. The text is white.

All other pixels are transparent, so you can place the PNG on any background,
and you can put it in a video editor as an overlay. The SVG is transparent
unless you add `--background`.

## Requirements

1. Python 3.10 or later.
2. Pillow.
3. fontconfig, on Linux, for the font fallback.
4. fitparse, only for FIT files.
5. A TrueType font. The tool tries Liberation, DejaVu, FreeFont, Noto, Arial,
   and Helvetica, in this order.

GPX, TCX, and SVG output need no extra package.

## Install

```
pip install Pillow
pip install fitparse    # only for FIT files
```

## Use

Read a file:

```
python running_card.py my_run.gpx
python running_card.py my_run.fit
python running_card.py my_run.tcx
```

The tool writes `my_run.png` next to the input file. Use `--output` to set
another path.

Enter the stats by hand:

```
python running_card.py
```

The tool asks for the time, the distance, and the elevation gain. It writes
`running_card.png`. With `--units imperial`, it asks for miles and feet.

Set the size, the layout, and the units:

```
python running_card.py my_run.gpx --layout h --width 1920 --height 600
python running_card.py my_run.fit --metric speed --width 1200
python running_card.py my_run.fit --units imperial
python running_card.py my_run.fit --time moving
python running_card.py my_run.fit --graph hr
python running_card.py my_run.fit --gap add
python running_card.py my_run.fit --gap replace
```

Make a social card:

```
python running_card.py my_run.fit --preset square
python running_card.py my_run.fit --preset story --graph pace
```

Make an SVG:

```
python running_card.py my_run.fit --format svg
python running_card.py my_run.fit --background photo.jpg --output card.svg
```

## Tests

1. Install the test dependencies: `pip install Pillow fitparse pytest`.
2. Run `python -m pytest -q` from the repository root.
3. GitHub runs the same tests in the `smoke` job on every push and pull request.
4. The `test` job runs after `smoke` and reports the `test` check. A pull request needs a passing `test` check.

## Contributing

See `CONTRIBUTING.md`. Open an issue for a large change. A pull request needs one approval and a passing `test` check before a merge. The repository owner can push directly to `main`. Report a security problem in private. See `SECURITY.md`.

## Licence

MIT. See `LICENSE`.
