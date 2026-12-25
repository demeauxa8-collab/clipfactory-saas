# Four tracks, one call

A clip is a voice, pictures, texts and sounds that do not know each other. Describe them, and
`render_timeline` returns the file, exactly as described, or says why it cannot.

```python
from app.pipeline.tracks import TimelineRefused, render_timeline

done = await render_timeline(timeline, source="episode.mp4", out_path="clip.mp4",
                             voice_source="episode.m4a")   # when the sound lives apart
done.seconds, done.loudness_lufs, done.took
```

```sh
python -m app.pipeline.tracks timeline.json episode.mp4 clip.mp4 --voice episode.m4a
```

Times are in milliseconds: `from` and `to` in the source, `at` and `until` in the clip, and always
on the nearest frame. A wrong description raises `TimelineRefused` before anything is decoded, with
every fault it has: `voice[1]: two_voices_at_once (at 1880 ms)`. Nothing is repaired in silence.

| Field | One item | What it does |
|---|---|---|
| `fps`, `duration` | | 24 to 60, 0.5 to 180 s |
| `voice` | `at, from, to, gain_db, tone` | A cut goes to the quietest spot within 40 ms, without moving the rest. A hole is filled with the room. `tone: "phone"` keeps 380 to 3,100 Hz, as loud as before. |
| `pictures` | `at, until, from, crop, zoom_to, speed, freeze, mirror, writing, punch, look, enter, stack` | They follow each other without a hole. `crop` is the centre and the zoom: `[0.5, 0.4, 1.3]`. `look`: `none`, `bw`, `alarm`. `enter`: `cut`, `flash`. `stack`: two views `{from, crop, share, mirror, writing, …}`. |
| `bands` | `at, until, text, y, size, bare` | The strip people write on their stories. |
| `captions` | `at, until, text, y, size, style, words` | `word`, `big` (it pops), `direction` (yellow). `y` is the middle of the line, `size` its height. `words`: the same text as it is spelled, `[{at, text}]`, each when it is said. |
| `cards` | `at, until, on, words[{at, text}]` | A sentence alone on the screen, 0.4 to 3 s. `on`: `black` or `face`. Each word lands when it is said. |
| `blacks` | `at, until` | The screen goes out, the voice goes on, 0.12 to 1.5 s. |
| `rewinds` | `at, until, to` | What was seen runs back on tape down to `to` (0: the first image), 0.2 to 1.2 s, with its sound. Leave a hole in the voice, and let a picture run under it. |
| `messages` | `at, until, who, words, sent, side, y` | A quoted sentence typed in a bubble, then sent. A drawing, never the look of a real application. |
| `sounds` | `at, kind, gain_db` | `whoosh`, `impact`, `riser`, `rewind`, `pop`, `shutter`, `heartbeat`, `bleep`. Levels count from the voice. |
| `music` | `file, pieces[{at, from, to, under_db, alone_db, thin}]` | One file, laid in pieces. `under_db` is how far under the voice the ear finds it while somebody speaks, `alone_db` when nobody does: 0 is as loud as the voice, however loud the file is. `thin: true` takes its lows out: it waits, and the next piece hits. Two pieces that touch meet without a seam, on the first beat of the second. Off in the dark and while a tape runs back. |
| `look`, `accent` | | How the texts are written: `brut`, `etiquettes` or `surligne`, in the `#RRGGBB` of a campaign, made lighter where it could not be read. |

Captions are silent under a card, a black, a tape or a message. The clip comes out at −14 LUFS and
−1 dBTP, 1080 × 1920, H.264.

A `look` changes nothing but the texts. It has its own letters, sizes and rows. What is said stays
under the chin, where the timeline writes it; the title, the count and the note pile up over the
face; between two faces, one above the other, all of it is on neither. A caption with its `words`
is cut again where the voice stops and the sentence breathes, whether or not the transcript has
commas, and never gives away the word that hits or what a card is about to say. Without `words`,
it is read as it comes, and a count between two faces is taken for a word that hits. A count
leaves with the last word, whenever the timeline ends it. Without a `look`, texts are what the
table above asks for, and nothing else. The looks are the table in `looks.py`. When it changes,
`python scripts/make_look_tiles.py` makes the tiles people choose from again.

A mirrored view turns the writing on clothes and logos round. Say `writing: true` when something
can be read in a view: it is drawn the right way round, and `done.pictures` says so.

## Once the episode is gone

```python
from app.pipeline.tracks.rushes import pack

rushes, moved = await pack(timeline, source, folder)   # while the source is still there
await render_timeline(moved, source=rushes, out_path="again.mp4")
```

The rushes are the few passages a clip is made of, a second around each, copied from the source
without encoding anything. The clip made from them is the same file, to the last byte, and its
texts, looks, sounds and framing can change without the episode. A cut may move by a second, and
a still or a slow motion may play at its own pace. `moved["kept"]` says what the file holds: the
renderer refuses what is asked elsewhere, `pictures[0]: not_in_the_rushes`. From a Matroska or a
WebM, the pictures are the same and the voice is in the same place, to a millisecond.

They weigh what the source weighs, over two to four times the length of the clip: a passage starts
at the key frame before it. Music stays the file it was. When `pack` raises, the clip is still
good: it only cannot be made again.

Tests: `tests/test_tracks_*.py`. They render a source whose frames carry their own number, and read
it back on every frame of the clip.
