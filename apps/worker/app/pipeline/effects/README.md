# Offline effects lab v1

This package is intentionally **not imported by the production runner**. It extends the existing
EDL compiler and FFmpeg graph in one video encode. No API credentials, database, Redis, paid model
calls, implicit downloads or production settings are needed. All configurable choices live in
`EffectsSettings` (`EFFECTS_` environment prefix, no `.env` loading).

The tested pack includes local face boxes with temporal IoU/EMA smoothing, payoff-only 1.10x
smooth punch-ins, group-level ASS pop, sparse keyword emphasis, conservative word-clock tightening,
a Pillow hook pill and a caller-supplied logo. Flash, shake, decorative blur/color/grain, speed
ramps, music, SFX and emoji have no entry point here. Existing `fit_blur` framing is retained as a
wide-shot fallback; it is not an added blur effect.

## Run locally

From the repository root, with all caches inside the clone:

```sh
export UV_CACHE_DIR="$PWD/.briefs/cache/uv"
export PIP_CACHE_DIR="$PWD/.briefs/cache/pip"
export MPLCONFIGDIR="$PWD/.briefs/cache/matplotlib"
export XDG_CACHE_HOME="$PWD/.briefs/cache"
uv venv .venv --python 3.11
uv pip install --python .venv/bin/python -e 'apps/worker[dev]' \
  -r apps/worker/app/pipeline/effects/requirements-lab.txt
export PYTHONPATH=apps/worker
.venv/bin/python apps/worker/scripts/effects_lab.py \
  --manifest .briefs/selections.json --settings .briefs/effects-settings.json \
  --output .briefs/blind-effects --artifacts .briefs/effects-results \
  --logo .briefs/brand-logo.png
```

The output folder must contain no previous MP4s, to prevent mixing experiments. Technical manifests
and the blind mapping belong in `--artifacts`, outside the review folder. The HTML works as a local
file and exports a real `effects-ratings.json` download. No human scores are generated or prefilled.
Each pair is randomized, as is rendering order. Render time excludes face analysis and asset
preparation; those durations are recorded separately.

The manifest is a list of exactly six distinct clips. Each item has this shape:

```json
{
  "id": "example-01",
  "source": ".briefs/media/source.mp4",
  "transcript": ".briefs/media/transcript.json",
  "hook_text": "A hook grounded in the selected dialogue",
  "selections": [{
    "first_word": 100,
    "last_word": 180,
    "payoff_word_ids": [170, 171, 172, 173, 174, 175, 176, 177, 178, 179, 180],
    "framing": "locked_face",
    "center_x": 0.5
  }]
}
```

`first_word`, `last_word` and payoff IDs address **the unchanged ASR word list**. There is no input
field for LLM cut seconds. The transcript uses the existing `Transcript` JSON shape. The lab may
retain a wide shot when multiple faces are present or a fixed crop cannot contain sampled faces;
it does not infer the active speaker. Missing or corrupt data fail explicitly.

Settings JSON example (model files are operator-provided):

```json
{
  "yunet_model": ".briefs/cache/models/yunet.onnx",
  "mediapipe_model": ".briefs/cache/models/blazeface.tflite",
  "pace": "natural",
  "logo_corner": "top_left",
  "logo_width_pct": 9,
  "logo_opacity": 0.8
}
```

YuNet is the measured default, MediaPipe the fallback. Native inference failure and fallback use
are recorded per sample; without a fallback an inference error propagates. Smooth state resets
for each selected segment, after a missing detection and after a gap. It is not identity tracking.
Apple Vision is an optional adapter; a native failure is reported as unavailable by the benchmark.

```sh
.venv/bin/python apps/worker/scripts/effects_face_benchmark.py \
  --annotations .briefs/face-benchmark/annotations.json \
  --settings .briefs/effects-settings.json --output .briefs/face-benchmark/results.json
.venv/bin/python -m pytest apps/worker/tests/test_effects_*.py -q
```

Annotation JSON contains `images: [{id, source, image, boxes:[{x,y,width,height}]}]` with normalized,
manual top-left boxes. Match IoU is 0.5, one-to-one; the saved policy defines eligibility. Speed
is measured on decoded RGB images, including resize and native bridge, excluding disk decoding,
with five timed repeats per frame after warmup. Keep source images and annotations out of Git.

## Safety and integration contract

- Source cut edges come from words or the silence between them. The 1 ms EDL clock introduces at
  most 0.5 ms of rounding; QC reports that tolerance and the observed penetration explicitly.
  ASR accuracy itself is not established by this check.
- Natural/tight/aggressive pauses default to 0.60/0.45/0.30 s, reduced to 0.18 s. Pauses preceding
  payoff IDs are protected; fillers require 120 ms of silence on both sides. Removed time is capped
  at 15%, joints are at least 0.8 s apart. Gaps over 1.5 s are retained and reported as unverified
  ASR holes. A 25 ms audio envelope avoids a discontinuity without shifting the word clock.
- Punches stay inside payoff windows, start after 1.5 s, end before the last second, have a 6 s
  minimum gap and 1.10x ceiling. Each is at most 1.5 s, with 200 ms smoothstep ramps. The fixed
  1080x1920 output uses oversampled zoompan; face anchors and crop coordinates are bounded.
- Text and logos are bounded to x=90..990, y=260..1660. Caption envelopes include the maximum
  106% pop, outline and shadow; the hook uses at most eight words/two measured lines with ellipsis.
  Configured text colors must meet 4.5:1 contrast against their outline/background.
- Caption events resume the group animation envelope rather than restarting a pop at each word.
  Overlapping ASR word ends are allowed; active-word display ends at the next start. Source clocks
  remain unchanged. Function words never receive either emphasis role.
- The baseline uses existing EDL karaoke captions and input framing; the pack may choose a safer
  detected framing. Source word selections are identical, except explicitly recorded removals.
- The codec defaults match this clone: x264 veryfast CRF20 Main@4.1, 30 fps, AAC128k/48k/stereo,
  single-pass loudnorm -14 LUFS / -1.5 dBTP. Updating finishing is a separate production change.

For a later integration PR, pass the campaign's payoff **word IDs** and brand settings into these
leaf modules after selection is frozen, then append the generated filters/ASS/PNG assets to the
production render plan. Reuse its new finishing settings. Do not call the whole lab orchestration
from the job runner. No migrations, endpoints or web changes are included here.

## Model and dependency licenses (verified 21 December 2026)

- YuNet `face_detection_yunet_2023mar.onnx`: **MIT**, including model weights: the
  [OpenCV Zoo directory](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet)
  explicitly covers every file with its [MIT license](https://github.com/opencv/opencv_zoo/blob/main/models/face_detection_yunet/LICENSE).
  Keep copyright/license notices if redistributing the model. The lab supplies paths rather than
  shipping weights. OpenCV Python is Apache-2.0.
- MediaPipe code and BlazeFace short-range FP16 model: **Apache-2.0**, commercial use allowed subject
  to its terms. The [model card](https://huggingface.co/litert-community/MediaPipe-FaceDetector-BlazeFace-Short-Range)
  documents the upstream Google artifact and license. The pinned upstream binary is
  `https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/1/blaze_face_short_range.tflite`.
  Preserve license/notice obligations on distribution; do not use this detector for identification.
- PyObjC packages: MIT (installed package metadata); Apple Vision is a proprietary macOS system
  framework, not model weights distributed by this lab. Its adapter follows the
  [documented rectangle request](https://developer.apple.com/documentation/vision/vndetectfacerectanglesrequest).
  Its native request fails in this sandbox, so it is not selected for deployment.
- No Ultralytics, InsightFace, TalkNet/AVA weights or other prohibited models are used.
  FFmpeg/x264 and system font deployment retain the project's existing licensing obligations.

A small local benchmark is a detector selection aid, not a population-wide accuracy claim. The
review page still needs real human evaluation. The report in `.briefs/REPORT.md` records measured
results and blockers for this run.
