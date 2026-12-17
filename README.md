![make.fun bounty](https://make.fun/badge/u-kiencx-world-s-worst-alarm-clock-wake-the-cat-9ad66ac3.svg)
![rank](https://make.fun/badge/u-kiencx-world-s-worst-alarm-clock-wake-the-cat-9ad66ac3/inikangai14-sys/alarm-clock-wake-cat/rank.svg)
![reward](https://make.fun/badge/u-kiencx-world-s-worst-alarm-clock-wake-the-cat-9ad66ac3/inikangai14-sys/alarm-clock-wake-cat/reward.svg)

# World's Worst Alarm Clock: Wake the Cat

Entry for the make.fun bounty
[World's Worst Alarm Clock: Wake the Cat](https://make.fun/bounty/u-kiencx-world-s-worst-alarm-clock-wake-the-cat-9ad66ac3).

A frantic anthropomorphic alarm clock is doing absolutely everything to wake
a huge orange cat: bells rattling with motion arcs, sweat flying, screaming
through a megaphone straight at the cat's ear, tickling its nose with a
feather, and yanking the blanket off the bed with a third arm while one shoe
kicks wildly. The cat, sunk blissfully into its pillow with rosy cheeks, a
drool bubble, sleep bubbles drifting up, one paw clamped over its ear next to
a pink earplug, and another paw gripping the blanket, does not stir. Around
them, the evidence of earlier failures: a broken hammer, a spilled coffee
cup, scattered feathers, and the sun already up in the window while a bird on
the sill joins in shouting. No text anywhere in the image; the clock face has
tick marks only.

## How it works

`main.py` is a deterministic, Python-stdlib-only renderer. It draws the scene
with analytic scanline shapes (ellipses, rotated ellipses, polygons,
capsules, arcs, beziers) at 2x supersampling, box-downscales to 1024x1024,
and encodes the PNG by hand with `zlib`. Two runs produce byte-identical
output.

It writes `entry.png` to `$MAKEFUN_OUTPUT_DIR` when set, otherwise to
`/output/entry.png`, creating the directory if needed.

```sh
python3 main.py
```

## License

MIT — see [LICENSE](LICENSE).
