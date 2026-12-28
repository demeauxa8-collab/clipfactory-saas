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
| `pictures` | `at, until, from, crop, zoom_to, speed, freeze, mirror, writing, faces, punch, look, enter, stack` | They follow each other without a hole. `crop` is the centre and the zoom: `[0.5, 0.4, 1.3]`. Under 1, the frame is taller than the picture, which lies over its own middle, soft and dark: `0.1` shows the whole of any picture. `look`: `none`, `bw`, `alarm`. `enter`: `cut`, `flash`. `stack`: two views `{from, crop, share, mirror, writing, faces, …}`. `faces`: where they are, `[[ms after from, eyebrows, mouth, chin], …]`, in shares of the height of the source, from its top. |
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

No title and no count is written on a face, in any look. Say where the faces of a view are in
`faces`, several times a second, whatever its frame: what a push, a slow motion or half a screen
does to them is counted here. A title that would cover one goes to the nearest free place, off the
words and off what the applications lay over a clip, its letters a little smaller if that is what
it takes. It has one place from its first frame to its last. When nothing is free for so long, it
leaves on a cut, once there was time to read it. A title that covers nothing does not move, and
without `faces` nothing does.

Letters that stand on nothing, the words of `brut` and the yellow note of every look, are read over
a face, a wall or a jumper, and not over other letters. The texts are drawn once the pictures are,
and each looks at what it covers: over something printed, a jumper with letters, a screen full of
figures, the stripes of a scarf, it gets a thin black edge. It does not move and is no larger, and
all that is said over a picture is written the same way. Nothing has to be asked for.

A mirrored view turns the writing on clothes and logos round. Say `writing: true` when something
can be read in a view: it is drawn the right way round, and `done.pictures` says so.

## Once the episode is gone

```python
from app.pipeline.timeline_render import keep_rushes

delivered = await render_timeline_candidate(timeline=timeline, source=source, …)
rushes = await keep_rushes(delivered, timeline=timeline, source=source)   # before it is deleted

again = json.loads(sidecar)["rushes"]["timeline"]                         # weeks later
await render_timeline_candidate(timeline=again, source=rushes, …)
```

The rushes are the few passages a clip is made of, a second around each, copied from the source
without encoding anything. The clip made from them is the same, and its texts, looks, sounds and
framing can change without the episode. A cut may move by a second at least, and a still or a slow
motion may play at its own pace. `timeline["kept"]` says how far, and where the room behind the
voice is: the renderer refuses what is asked elsewhere, `pictures[0]: not_in_the_rushes`.

| The source | What changes |
|---|---|
| mp4, mov, Matroska, WebM | Nothing: the clip is the same file. |
| Uncompressed sound, as a camera writes it | The pictures are the same. The voice is encoded once, AAC 256 kb/s, in the same place: the sidecar says `"voice": "re-encoded"`. |

They weigh what the source weighs, over two to five times the length of the clip: a passage starts
at the key frame before it. For a clip of 40 s, 5 MB from an episode at 0.4 Mb/s (720p), 33 MB at
1.9 Mb/s (1080p) and 81 MB at 6.5 Mb/s (4K), on average. No clip is refused for that. What
protects the disk is time: rushes are for 30 days, the finished clip stays. Nothing here deletes
them. Store them under a prefix of their own and not next to the clips, since the rules of a
bucket go by prefix. The sidecar has their weight, `rushes.bytes`.

Music is not in them, and the sidecar only has the name of its file: give its path back. When
`keep_rushes` raises, the clip and its sidecar are as good as before: it only cannot be made again.
It does so for a film with less than five pictures a second, a recorded screen where nothing moves.

Tests: `tests/test_tracks_*.py`. They render a source whose frames carry their own number, and read
it back on every frame of the clip.
