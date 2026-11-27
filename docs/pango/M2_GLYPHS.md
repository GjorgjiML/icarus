# M2 glyph census: what the minimap shows in the golden VODs

Measured on 2026-11-27 by `sidecar/tools/census_minimap.py` on both golden matches (Haven and Sunset), each at
720p and 1080p: 288 frames per recording, 12 per round across buy start, barrier drop, 8 combat points, round end
and 2.5 s after it. No frame was labelled by hand; the observations below come from the tool's output plus
looking at its contact sheets.

## Where things are (1280x720 reference pixels)

| Region | Value | Anchor | How it was found |
|---|---|---|---|
| Minimap square | `(8, 16, 320, 320)` | left edge (`x·H/720`) | union of the static map art of both maps, with margin |
| Haven map art | `(39, 43, 229, 254)` at 720p, `(38.7, 42.7, 228.7, 254.7)` from 1080p | left | temporal median absolute deviation below 6 grey levels |
| Sunset map art | `(32, 38, 271, 286)` at 720p, `(32.0, 37.3, 271.3, 287.3)` from 1080p | left | same |
| Roster portraits | centres x = 312, 355.5, 399, 442.5, 486 (allies) and 795, 838.5, 882, 925.5, 969 (enemies), y = 30, 26 px square | centred (`W/2 + (x−640)·H/720`) | measured on a zoomed 720p frame; mirrored about x = 640 to within 1 px |

The map art box is per map and lands on the same reference pixels at 720p and 1080p (within 0.7 px), so the
height-scaling rule holds for the minimap too. The calibration (A1) finds the map inside the square per VOD.

## Is the minimap fixed?

Yes, on everything measured. The minimap never rotates or changes zoom:

| Recording | Rotation between round 1–12 and 13–24 medians | Scale | Shift (px) |
|---|---|---|---|
| Haven 720p | −0.20° | 1.0006 | 0.4, 0.6 |
| Haven 1080p | −0.34° | 0.9980 | −0.1, 2.4 |
| Sunset 1080p | 0.08° | 0.9976 | −0.1, 0.5 |
| Sunset 720p | (4.1°, 0.78: ECC failed to converge) | | |

Sunset 720p's ECC result is a registration failure, not a real change: it is the same match as Sunset 1080p, which
registers at 0.08° and 0.998, and its contact sheets show the same orientation (B left, A right) in every round.
Haven also keeps C left, A right on both sides. Attack and defense share one orientation, so §3's rotating-minimap
work is not needed.

## When it is drawn

Share of sampled frames where the minimap's wall outlines correlate with the median (edge correlation > 0.5):

| Recording | Buy start | Barrier drop | Combat | Round end | After end |
|---|---|---|---|---|---|
| Haven (720p and 1080p) | 92 % | 100 % | 97 % | 100 % | 100 % |
| Sunset (720p and 1080p) | 88 % | 100 % | 95 % | 100 % | 100 % |

The misses are frames with no minimap at all (spectator switching, full-screen transitions, the end-of-match
screen) and frames darkened by abilities (flashes, nearsight). The minimap stage must gate on this check per frame
and record a gap instead of detecting on a frame without a minimap.

A plain brightness correlation called Sunset's minimap missing most of the time: Sunset draws the area the watched
player can see in a lighter grey, and that shading moves every frame. Edges (the white wall outlines) don't.

## Marker kinds

Contact sheets (blobs that differ from the median, sorted by dominant colour; some cells are background noise):
[Haven 1080p](m2_glyphs/haven_1080p_markers.jpg), [Haven 720p](m2_glyphs/haven_720p_markers.jpg),
[Sunset 1080p](m2_glyphs/sunset_1080p_markers.jpg). Clean backgrounds:
[Haven](m2_glyphs/haven_1080p_median.jpg), [Sunset](m2_glyphs/sunset_1080p_median.jpg).

| Marker | Look | Seen in |
|---|---|---|
| Ally agent | agent portrait in a circle with a **teal** ring and a teal teardrop pointing where they face | every combat frame (the most common marker) |
| Watched player | the same portrait with a **white** ring and white teardrop (the spectated player) | most frames, one at a time |
| Enemy sighting | **red** ring or a red triangle in a red circle; most sightings in these VODs carry no readable portrait | rare: 31–37 of 288 frames on Haven, 7–16 on Sunset |
| Dead player | a cross: **blue** for allies, **red** for enemies | after kills, until the round ends |
| Utility | lines (Viper's wall in green, a blue wall line), yellow Killjoy gadgets, black discs with a white ability glyph, grey smoke circles, coloured ability radii | most rounds |
| Spike | no distinct marker found by the census | — |

Sizes: the changed-pixel blob of an ally marker has a median area of 90 px² at 720p and 238 px² at 1080p, so the
portrait circle is about 11 px across at 720p and 17 px at 1080p (the teardrop adds a few pixels). 2 % of the map
art width is 4.6 px on Haven 720p and 5.4 px on Sunset 720p.

## Class list (fixed for M2a)

| Detector class | Team | Agent identity |
|---|---|---|
| `ally` (teal or white ring) | ally | one of the 5 ally roster agents |
| `enemy` (red ring or red triangle) | enemy | one of the 5 enemy roster agents when a portrait is readable, otherwise unknown |
| `dead` (cross) | ally (blue) or enemy (red) | none |

The watched player is an `ally` with a white ring, not a class of its own: it is always one of the five allies.
Utility is not a class in M2a (it is M2d); the synthetic data draws it as clutter the detector must ignore. The
spike is not a class because the census found no marker for it.

What this means for the product: allies are tracked continuously; enemies are sparse sightings, usually without an
agent identity, so snapshots show enemies only where and when they were seen.
