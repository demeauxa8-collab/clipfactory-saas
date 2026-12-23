"""python -m app.pipeline.tracks timeline.json source.mp4 clip.mp4 [--voice sound.m4a]"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import asdict
from pathlib import Path

from . import TimelineRefused, render_timeline


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("timeline")
    parser.add_argument("source")
    parser.add_argument("out")
    parser.add_argument("--voice", help="file to take the voice from, when it lives apart")
    options = parser.parse_args()
    try:
        done = asyncio.run(render_timeline(
            json.loads(Path(options.timeline).read_text()), source=options.source,
            out_path=options.out, voice_source=options.voice))
    except TimelineRefused as refused:
        print("\n".join(map(str, refused.faults)), file=sys.stderr)
        return 2
    print(json.dumps(asdict(done)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
