"""A made-up interview, as the face tool would measure it: two people, three cameras, lips,
voices, eyelids and a lamp whose light changes during the afternoon."""

import asyncio
import random

from app.pipeline.shot_plans import plans_from

VOICES = ((1.0, -0.5, 0.3, 0.0), (-0.2, 0.7, -0.6, 0.5))
CLOTHES = (((60, 128, 128), (140, 118, 146), (200, 126, 130)),
           ((25, 128, 128), (110, 118, 142), (40, 128, 128)),
           # Somebody else, dressed nearly like the first one.
           ((45, 128, 128), (130, 118, 146), (130, 126, 130)))
GUEST, HOST, STRANGER = 0, 1, 2
# Who each camera shows, where, how large: a face for each, and two of them in the wide one.
CAMERAS = {"guest": {GUEST: (0.55, 0.30)}, "host": {HOST: (0.42, 0.30)},
           "close": {GUEST: (0.48, 0.42)},
           "wide": {HOST: (0.25, 0.12), GUEST: (0.75, 0.12)},
           "archive": {STRANGER: (0.5, 0.34)}}


class Interview:
    """``shots``: camera, seconds, who speaks. ``cameras`` and ``clothes``: more of them, or
    others, for this show only. A camera "wide, …" stands where the camera "wide" does."""

    def __init__(self, shots, *, seed=4, sun=0.0, cameras=None, clothes=None):
        self.draw = random.Random(seed)
        self.cameras = CAMERAS | (cameras or {})
        self.clothes = dict(enumerate(CLOTHES)) | (clothes or {})
        self.decors = {name: [self.draw.uniform(40, 200) for _ in range(144)]
                       for name in self.cameras}
        self.tints = {name: [self.draw.uniform(120, 136) for _ in range(24)]
                      for name in self.cameras}
        for place in (self.decors, self.tints):
            place.update({name: place[name.split(",")[0]] for name in place})
        self.shots, at = [], 0.0
        for camera, lasts, speaks in shots:
            self.shots.append((at, at + lasts, camera, speaks))
            at += lasts
        self.lasts, self.sun = at, sun
        self.closed = ()  # seconds: when the guest's eyes are closed
        self.lowered = ()  # who, from, to: when their eyes look down
        self.glances = ()  # and when their eyes alone look elsewhere
        self.smiles = ()  # who, from, to
        self.aside = ()  # the same for somebody who turns their head away
        self.mouthing = ()  # and for somebody whose lips move while the other one is heard
        self.restless = ()  # their lips tremble: too much for a doubt, too little for a word
        self.laughs = ()  # the mouth stays open
        self.trembles = 0.012
        self.pauses = ()  # nobody is heard and lips are still: from, to, how open they stay
        self.shift = lambda ms: 0.0  # how far the guest moved
        self.melts = {}  # when a shot begins -> for how long the one before shows through
        self.writing = {}  # camera -> the lines read in it
        self.portrait = False  # a printed face beside the guest

    def speaker(self, seconds):
        return next(who for start, end, _, who in self.shots if start <= seconds < end)

    def heard(self, who, start, end):
        """For how long this person speaks in this stretch."""
        return sum(max(0.0, min(b, end) - max(a, start)) for a, b, _, says in self.shots
                   if says == who)

    def visible(self, seconds):
        """The cameras on the screen: two of them while one melts into the other."""
        return [camera for start, end, camera, _ in self.shots
                if start - self.melts.get(start, 0) / 2 <= seconds
                < end + self.melts.get(end, 0) / 2]

    def face(self, who, ms, x, tall, speaks, both):
        def now(spans):
            return any(name == who and a <= ms / 1000 < b for name, a, b in spans)

        x += self.shift(ms) if who == GUEST else 0.0
        x += self.draw.gauss(0, 0.002)
        wide, top = tall * 9 / 16, 0.24 + self.draw.gauss(0, 0.002)
        shut = who == GUEST and any(a <= ms / 1000 < b for a, b in self.closed)
        lid = 0.01 if shut else 0.045 + self.draw.gauss(0, 0.002)
        lid *= 0.65 if now(self.lowered) else 1.0
        glance = 0.05 * wide if now(self.glances) else 0.0
        eyes, mouth, brows = (top + share * tall for share in (0.3, 0.75, 0.16))
        moves = speaks or now(self.mouthing)
        opened = self.draw.uniform(0.02, 0.12) if moves else 0.02 + self.draw.gauss(0, 0.0005)
        opened += 0.12 if now(self.laughs) else 0.0
        if now(self.restless):
            opened += self.trembles * (round(ms * 6 / 1000) % 2)
        opened = next((still for a, b, still in self.pauses if a <= ms / 1000 < b), opened)
        smiles, aside = now(self.smiles), 0.3 * wide if now(self.aside) else 0.0
        corner = (0.26 if smiles else 0.19) * wide + self.draw.gauss(0, 0.0004)
        lift = (0.05 if smiles else 0.0) * tall + self.draw.gauss(0, 0.0004)
        half = opened * tall / 2
        return {
            "box": [x - wide / 2, top, wide, tall], "confidence": 1, "yaw": 0,
            "eyes": [[x - 0.2 * wide, eyes], [x + 0.2 * wide, eyes]],
            "mouth": opened,
            "marks": {
                "lids": [lid, lid], "chin": [x, top + 1.1 * tall],
                "nose": [x + aside, top + 0.55 * tall],
                "lips": [[x - corner, mouth - lift], [x + corner, mouth - lift],
                         [x, mouth - half], [x, mouth + half]],
                "pupils": [[x + side * wide + glance, eyes] for side in (-0.2, 0.2)],
                "brows": [[x - 0.2 * wide, brows], [x + 0.2 * wide, brows]]},
            "head": [x - 0.6 * wide, top - 0.45 * tall, x + 0.6 * wide],
            "colours": [list(part) for part in self.clothes[who]],
            **({"stir": [6.0 if speaks else 0.6, 0.6]} if both else {}),
        }

    def report(self, windows=None, pace=6.0):
        windows = windows or [(0.0, self.lasts)]
        out = []
        for start, end in windows:
            frames, ms = [], start * 1000
            while ms < end * 1000 - 1:
                _, _, camera, speaks = next(
                    shot for shot in self.shots if shot[0] <= ms / 1000 < shot[1])
                people = [person for name in self.visible(ms / 1000)
                          for person in self.cameras[name].items()]
                sun = self.sun * ms / 1000 / self.lasts
                faces = [self.face(who, ms, x, tall, who == speaks, len(people) > 1)
                         for who, (x, tall) in people]
                if self.portrait and camera == "guest":
                    printed = self.face(GUEST, ms, 0.85, 0.12, False, False)
                    printed["box"] = [0.82, 0.3, 0.0675, 0.12]
                    printed["marks"]["lids"] = [0.04, 0.04]
                    faces.append(printed)
                frames.append({
                    "ms": round(ms, 1), "faces": faces,
                    "tones": [*(value + sun + self.draw.gauss(0, 2)
                                for value in self.decors[camera]), *self.tints[camera]],
                    "text": self.writing.get(camera, []),
                })
                ms += 1000 / pace
            changes = [
                {"ms": begins * 1000, "before_ms": begins * 1000 - 40, "amount": 40.0,
                 "usual": 1.0} for begins, *_ in self.shots
                if start < begins < end and begins not in self.melts]
            melts = [
                {"ms": at * 1000, "start_ms": (at - lasts / 2) * 1000,
                 "end_ms": (at + lasts / 2) * 1000, "amount": 40.0}
                for at, lasts in self.melts.items() if start < at < end]
            voice = []
            for step in range(round((end - start) * 10)):
                at = min(self.lasts - 0.01, start + (step + 0.5) / 10)
                loud = 1.0 if any(a <= at < b for a, b, _ in self.pauses) else 10.0
                voice.append([loud, *(
                    v + self.draw.gauss(0, 0.6) for v in VOICES[self.speaker(at)])])
            out.append({"start_ms": start * 1000, "end_ms": end * 1000, "frames": frames,
                        "changes": changes, "melts": melts, "voice": voice})
        return {"version": 4, "voice_step_ms": 100, "decoder": "test", "width": 1280,
                "height": 720, "windows": out}


def talk():
    """Three minutes and a half: the wide camera comes back, always with somebody to hear."""
    return Interview([
        ("guest", 30, 0), ("host", 6, 1), ("guest", 40, 0), ("wide", 8, 1), ("wide", 0.2, 0),
        ("guest", 35, 0), ("host", 8, 1), ("wide", 9, 0), ("guest", 45, 0), ("host", 20, 1),
        ("wide", 7, 1), ("guest", 20, 0),
    ])


def made(show, tmp_path, *, report=None, **kwargs):
    return asyncio.run(plans_from(report or show.report(), workdir=tmp_path, **kwargs))
