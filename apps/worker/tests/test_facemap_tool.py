"""The tool that measures a source (native/facemap/main.swift), on pictures made up here.

It is compiled on a Mac by scripts/build_native.sh, and git does not carry it: where it is missing,
or older than its source, there is nothing to test.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app.pipeline.face_map import _is_cut
from app.settings import get_settings

TOOL = Path(get_settings().facemap_bin)
SOURCE = Path(__file__).resolve().parents[1] / "native" / "facemap" / "main.swift"

pytestmark = pytest.mark.skipif(
    not shutil.which("ffmpeg") or not TOOL.is_file()
    or TOOL.stat().st_mtime < SOURCE.stat().st_mtime,
    reason="needs ffmpeg, and the tool: scripts/build_native.sh",
)
# A building whose balconies cross the picture, light then dark. Somebody dark in front of a wall.
BANDS = "lt(mod(X+2*Y,240),120)"
BUILDING = f"60+150*{BANDS}"
SOMEBODY = "215-150*lt(hypot(X-400,(Y-260)/1.5),130)"


@pytest.mark.parametrize("arrived", [
    "1-P",  # everywhere at once: the balconies show through somebody until the end
    f"clip(1.3*(1-P)-0.3*{BANDS},0,1)",  # band after band
], ids=["at once", "band after band"])
def test_a_picture_in_diagonal_bands_that_melts_into_another_is_one_dissolve(tmp_path, arrived):
    video = tmp_path / "dissolve.mp4"
    pictures = "".join(
        f"color=s=640x360:r=25:d=0.04,geq=lum='{light}':cb=128:cr=128,loop=74:1,"
        f"format=yuv420p[{name}];" for name, light in (("a", BUILDING), ("b", SOMEBODY)))
    mix = f"A*(1-({arrived}))+B*({arrived})"
    subprocess.run([
        "ffmpeg", "-v", "error", "-filter_complex",
        f"{pictures}[a][b]xfade=transition=custom:duration=0.6:offset=2:expr='{mix}'",
        "-c:v", "libx264", "-preset", "veryfast", str(video)], check=True, timeout=60)
    told = subprocess.run(
        [str(TOOL), "--tones", "2", "--window", "0:5000", str(video)],
        check=True, capture_output=True, timeout=60).stdout
    [window] = json.loads(told)["windows"]
    assert not any(_is_cut(change) for change in window["changes"])
    [melt] = window["melts"]
    edges = [melt[name] for name in ("start_ms", "ms", "end_ms")]
    assert edges == pytest.approx([2000, 2300, 2600], abs=120)
