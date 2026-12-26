"""The fictional episode of the montage tests, with a sound, two cameras and a few silent faces."""

from montage_story import EPISODE, talk

from app.pipeline.clauses import build_clauses
from app.pipeline.phrases import punctuation_marks
from app.pipeline.v4.loudness import STEP, Gaps, Loudness
from app.pipeline.v4.material import Face, Material, frame, shot_from

VOICE, ROOM = 160, 70  # (dB + 100) * 2: a voice at -20 dB, a room at -65 dB
CLOSE, MEDIUM = [0.5, 0.45, 2.0], [0.5, 0.45, 1.3]
CROP = frame((0.5, 0.45, 1.5))


def sound_of(transcript):
    """The loudness a microphone would have given: the voice on every word, the room elsewhere."""
    data = bytearray([ROOM]) * (round(transcript.words[-1].end / STEP) + 200)
    for word in transcript.words:
        for i in range(round(word.start / STEP), round(word.end / STEP)):
            data[i] = VOICE
    return Loudness(bytes(data))


def material(sentences=EPISODE, *, gaps=None):
    """Odile tells, Bastien listens. The camera changes every eleven seconds."""
    talked = talk(sentences, gaps=gaps)
    marks = punctuation_marks(talked)
    end = talked.words[-1].end + 2.0
    cameras = {
        "odile": {"who": "Odile", "crops": {"medium": MEDIUM, "close": CLOSE}},
        "large": {"crops": {"Odile": {"medium": MEDIUM}, "Bastien": {"medium": MEDIUM}}},
    }
    shots, t, n = [], 0.0, 0
    while t < end:
        camera = "odile" if n % 2 == 0 else "large"
        shots.append(
            shot_from(
                {"from": t, "to": min(end, t + 11), "camera": camera, "speaks": "Odile"}, cameras
            )
        )
        t, n = t + 11, n + 1
    faces = [
        Face("R1", "Bastien", 4.0, 7.0, "baisse les yeux", CROP),
        Face("R2", "Bastien", 20.0, 22.0, "sourit", CROP, stop=4, eyes=0.3),
        Face("R3", "Bastien", 30.0, 33.0, "va parler", CROP, talks=True),
    ]
    return Material(
        transcript=talked,
        units=build_clauses(talked),
        marks=marks,
        gaps=Gaps(talked.words, sound_of(talked)),
        shots=shots,
        faces=faces,
        cameras={"odile": "Odile de face", "large": "les deux"},
    )
