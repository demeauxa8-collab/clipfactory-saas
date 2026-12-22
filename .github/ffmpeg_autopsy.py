"""Temporary: what FFmpeg 8.0.1 waits for when two filter graphs read the same openings.

Three renders of the tests stop for ever on the hosted runner, and only there. Each is run
again here in several shapes, and what the threads of the first stuck one wait for is
printed. Nothing here is used by the product.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

COMMANDS = json.loads(r'''{"dip": ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", "0.000", "-t", "1.700", "-accurate_seek", "-i", "SRC", "-ss", "7.800", "-t", "1.720", "-accurate_seek", "-i", "SRC", "-filter_complex", "[0:v]null[island_0_v_0];[1:v]null[island_1_v_0];[island_0_v_0]trim=start=0.000:end=1.700,setpts=(PTS-STARTPTS)/1,fps=30[v_raw_0];[v_raw_0]scale=360:640:force_original_aspect_ratio=decrease,pad=360:640:(ow-iw)/2:(oh-ih)/2:color=black[v_frame_0];[v_frame_0]tpad=stop_mode=clone:stop_duration=0.100,trim=end_frame=51,setpts=N/(30*TB),setsar=1,fade=t=out:s=48:n=3:color=white[v_shot_0];[island_1_v_0]trim=start=0.000:end=1.720,setpts=(PTS-STARTPTS)/1,fps=30[v_raw_1];[v_raw_1]scale=360:640:force_original_aspect_ratio=decrease,pad=360:640:(ow-iw)/2:(oh-ih)/2:color=black[v_frame_1];[v_frame_1]tpad=stop_mode=clone:stop_duration=0.100,trim=end_frame=52,setpts=N/(30*TB),setsar=1,fade=t=in:s=0:n=3:color=white[v_shot_1];[v_shot_0][v_shot_1]concat=n=2:v=1:a=0[v_concat];[v_concat]tpad=stop_mode=clone:stop_duration=0.100,trim=end_frame=103,setpts=N/(30*TB)[v_dialogue]", "-filter_complex", "[0:a]anull[island_0_a_0];[1:a]anull[island_1_a_0];[island_0_a_0]atrim=start=0.000:end=1.700,asetpts=PTS-STARTPTS,atempo=1,aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,apad=pad_dur=1.7,atrim=duration=1.7,asetpts=PTS-STARTPTS,afade=t=out:st=1.66:d=0.04[a_base_0];[island_1_a_0]atrim=start=0.000:end=1.720,asetpts=PTS-STARTPTS,atempo=1,aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,apad=pad_dur=1.733333,atrim=duration=1.733333,asetpts=PTS-STARTPTS,afade=t=in:st=0:d=0.04[a_base_1];[a_base_0][a_base_1]concat=n=2:v=0:a=1[a_concat];[a_concat]apad=pad_dur=3.433333,atrim=duration=3.433333,asetpts=PTS-STARTPTS[a_dialogue];[a_dialogue]loudnorm=I=-14:TP=-1:LRA=11:measured_I=-21.87:measured_TP=-19.71:measured_LRA=0:measured_thresh=-31.87:offset=0:linear=true,aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,apad=pad_dur=3.433333,atrim=duration=3.433333,asetpts=PTS-STARTPTS[a_edl_out]", "-map", "[v_dialogue]", "-map", "[a_edl_out]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.1", "-r", "30", "-frames:v", "103", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", "OUT"], "reorder": ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", "0.000", "-t", "1.520", "-accurate_seek", "-i", "SRC", "-ss", "8.000", "-t", "1.520", "-accurate_seek", "-i", "SRC", "-filter_complex", "[0:v]split=3[island_0_v_0][island_0_v_1][island_0_v_2];[1:v]split=3[island_1_v_0][island_1_v_1][island_1_v_2];[island_1_v_0]trim=start=0.000:end=1.520,setpts=(PTS-STARTPTS)/1.25,fps=30[v_raw_0];[v_raw_0]scale=w='trunc(360*1.1/2)*2':h='trunc(640*1.1/2)*2':force_original_aspect_ratio=increase,crop=360:640:x='max(0,min(iw-ow,iw*0.3-ow/2))':y='(ih-oh)/2'[v_frame_0];[v_frame_0]split=3[fx_0_0_pre_in][fx_0_0_mid_in][fx_0_0_post_in];[fx_0_0_pre_in]trim=start_frame=0:end_frame=9,setpts=N/(30*TB),setsar=1[fx_0_0_pre_out];[fx_0_0_mid_in]trim=start_frame=9:end_frame=15,setpts=N/(30*TB),scale=w='trunc(iw*1.136/2)*2':h='trunc(ih*1.136/2)*2',crop=360:640:x='(iw-ow)/2':y='(ih-oh)/2',setsar=1[fx_0_0_mid_out];[fx_0_0_post_in]trim=start_frame=15:end_frame=36,setpts=N/(30*TB),setsar=1[fx_0_0_post_out];[fx_0_0_pre_out][fx_0_0_mid_out][fx_0_0_post_out]concat=n=3:v=1:a=0[v_fx_0_0];[v_fx_0_0]split=3[fx_0_1_pre_in][fx_0_1_mid_in][fx_0_1_post_in];[fx_0_1_pre_in]trim=start_frame=0:end_frame=17,setpts=N/(30*TB),setsar=1[fx_0_1_pre_out];[fx_0_1_mid_in]trim=start_frame=17:end_frame=21,setpts=N/(30*TB),drawbox=x=0:y=0:w=iw:h=ih:color=white@0.425:t=fill,format=yuv420p,setsar=1[fx_0_1_mid_out];[fx_0_1_post_in]trim=start_frame=21:end_frame=36,setpts=N/(30*TB),setsar=1[fx_0_1_post_out];[fx_0_1_pre_out][fx_0_1_mid_out][fx_0_1_post_out]concat=n=3:v=1:a=0[v_fx_0_1];[v_fx_0_1]tpad=stop_mode=clone:stop_duration=0.100,trim=end_frame=36,setpts=N/(30*TB),setsar=1[v_shot_0];[island_0_v_0]trim=start=0.000:end=1.520,setpts=(PTS-STARTPTS)/1,fps=30[v_raw_1];[v_raw_1]split=2[frame_1_proof_bg][frame_1_proof_crop];[frame_1_proof_bg]scale=360:640:force_original_aspect_ratio=increase,crop=360:640,boxblur=20:2[frame_1_proof_blurred];[frame_1_proof_crop]crop=w='trunc(iw*0.7/2)*2':h='trunc(ih*0.45/2)*2':x='trunc(iw*0.15/2)*2':y='trunc(ih*0.2/2)*2',scale=360:640:force_original_aspect_ratio=decrease[frame_1_proof_fitted];[frame_1_proof_blurred][frame_1_proof_fitted]overlay=(W-w)/2:(H-h)/2,setsar=1[v_frame_1];[v_frame_1]split=3[fx_1_0_pre_in][fx_1_0_frame_in][fx_1_0_post_in];[fx_1_0_pre_in]trim=start_frame=0:end_frame=21,setpts=N/(30*TB),setsar=1[fx_1_0_pre_out];[fx_1_0_frame_in]trim=start_frame=21:end_frame=22,setpts=N/(30*TB),tpad=stop_mode=clone:stop_duration=0.133333,trim=end_frame=4,setpts=N/(30*TB),setsar=1[fx_1_0_frame_out];[fx_1_0_post_in]trim=start_frame=25:end_frame=46,setpts=N/(30*TB),setsar=1[fx_1_0_post_out];[fx_1_0_pre_out][fx_1_0_frame_out][fx_1_0_post_out]concat=n=3:v=1:a=0[v_fx_1_0];[v_fx_1_0]split=3[fx_1_1_pre_in][fx_1_1_mid_in][fx_1_1_post_in];[fx_1_1_pre_in]trim=start_frame=0:end_frame=32,setpts=N/(30*TB),setsar=1[fx_1_1_pre_out];[fx_1_1_mid_in]trim=start_frame=32:end_frame=35,setpts=N/(30*TB),eq=contrast=1.118:saturation=1.35,setsar=1[fx_1_1_mid_out];[fx_1_1_post_in]trim=start_frame=35:end_frame=46,setpts=N/(30*TB),setsar=1[fx_1_1_post_out];[fx_1_1_pre_out][fx_1_1_mid_out][fx_1_1_post_out]concat=n=3:v=1:a=0[v_fx_1_1];[v_fx_1_1]tpad=stop_mode=clone:stop_duration=0.100,trim=end_frame=46,setpts=N/(30*TB),setsar=1[v_shot_1];[island_1_v_1]trim=start=0.000:end=1.520,setpts=(PTS-STARTPTS)/1,fps=30[v_raw_2];[v_raw_2]scale=360:640:force_original_aspect_ratio=decrease,pad=360:640:(ow-iw)/2:(oh-ih)/2:color=black[v_frame_2];[v_frame_2]tpad=stop_mode=clone:stop_duration=0.100,trim=end_frame=46,setpts=N/(30*TB),setsar=1[v_shot_2];[island_0_v_1]trim=start=0.000:end=1.520,setpts=(PTS-STARTPTS)/1,fps=30[v_raw_3];[v_raw_3]scale=360:640:force_original_aspect_ratio=decrease,pad=360:640:(ow-iw)/2:(oh-ih)/2:color=black[v_frame_3];[v_frame_3]tpad=stop_mode=clone:stop_duration=0.100,trim=end_frame=46,setpts=N/(30*TB),setsar=1[v_shot_3];[island_1_v_2]trim=start=0.000:end=1.520,setpts=(PTS-STARTPTS)/1,fps=30[v_raw_4];[v_raw_4]scale=360:640:force_original_aspect_ratio=decrease,pad=360:640:(ow-iw)/2:(oh-ih)/2:color=black[v_frame_4];[v_frame_4]tpad=stop_mode=clone:stop_duration=0.100,trim=end_frame=46,setpts=N/(30*TB),setsar=1[v_shot_4];[island_0_v_2]trim=start=0.000:end=1.520,setpts=(PTS-STARTPTS)/1,fps=30[v_raw_5];[v_raw_5]scale=360:640:force_original_aspect_ratio=decrease,pad=360:640:(ow-iw)/2:(oh-ih)/2:color=black[v_frame_5];[v_frame_5]tpad=stop_mode=clone:stop_duration=0.100,trim=end_frame=46,setpts=N/(30*TB),setsar=1[v_shot_5];[v_shot_0][v_shot_1][v_shot_2][v_shot_3][v_shot_4][v_shot_5]concat=n=6:v=1:a=0[v_concat];[v_concat]eq=brightness='if(between(t,1.2,1.3),-0.12*(1-(t-1.2)/0.1),0)':contrast='if(between(t,1.2,1.3),1.12-0.12*(t-1.2)/0.1,1)':eval=frame[v_transition_0];[v_transition_0]tpad=stop_mode=clone:stop_duration=0.100,trim=end_frame=266,setpts=N/(30*TB)[v_dialogue];[v_dialogue]null[v_edl_out]", "-filter_complex", "[0:a]asplit=3[island_0_a_0][island_0_a_1][island_0_a_2];[1:a]asplit=3[island_1_a_0][island_1_a_1][island_1_a_2];[island_1_a_0]atrim=start=0.000:end=1.520,asetpts=PTS-STARTPTS,atempo=1.25,aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,apad=pad_dur=1.2,atrim=duration=1.2,asetpts=PTS-STARTPTS,afade=t=out:st=1.16:d=0.04[a_base_0];[island_0_a_0]atrim=start=0.000:end=1.520,asetpts=PTS-STARTPTS,atempo=1,aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,apad=pad_dur=1.533333,atrim=duration=1.533333,asetpts=PTS-STARTPTS,afade=t=in:st=0:d=0.008,afade=t=out:st=1.493333:d=0.04[a_base_1];[island_1_a_1]atrim=start=0.000:end=1.520,asetpts=PTS-STARTPTS,atempo=1,aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,apad=pad_dur=1.533333,atrim=duration=1.533333,asetpts=PTS-STARTPTS,afade=t=in:st=0:d=0.008,afade=t=out:st=1.493333:d=0.04[a_base_2];[island_0_a_1]atrim=start=0.000:end=1.520,asetpts=PTS-STARTPTS,atempo=1,aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,apad=pad_dur=1.533333,atrim=duration=1.533333,asetpts=PTS-STARTPTS,afade=t=in:st=0:d=0.008,afade=t=out:st=1.493333:d=0.04[a_base_3];[island_1_a_2]atrim=start=0.000:end=1.520,asetpts=PTS-STARTPTS,atempo=1,aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,apad=pad_dur=1.533333,atrim=duration=1.533333,asetpts=PTS-STARTPTS,afade=t=in:st=0:d=0.008,afade=t=out:st=1.493333:d=0.04[a_base_4];[island_0_a_2]atrim=start=0.000:end=1.520,asetpts=PTS-STARTPTS,atempo=1,aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,apad=pad_dur=1.533333,atrim=duration=1.533333,asetpts=PTS-STARTPTS,afade=t=in:st=0:d=0.008[a_base_5];[a_base_0][a_base_1][a_base_2][a_base_3][a_base_4][a_base_5]concat=n=6:v=0:a=1[a_concat];[a_concat]apad=pad_dur=8.866667,atrim=duration=8.866667,asetpts=PTS-STARTPTS[a_dialogue];[a_dialogue]loudnorm=I=-14:TP=-1:LRA=11:measured_I=-21.92:measured_TP=-20.41:measured_LRA=0.1:measured_thresh=-31.92:offset=-0.01:linear=true,aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,apad=pad_dur=8.866667,atrim=duration=8.866667,asetpts=PTS-STARTPTS[a_edl_out]", "-map", "[v_edl_out]", "-map", "[a_edl_out]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.1", "-r", "30", "-frames:v", "266", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", "OUT"], "loudness": ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", "1.000", "-t", "5.570", "-accurate_seek", "-i", "SRC", "-ss", "10.000", "-t", "5.570", "-accurate_seek", "-i", "SRC", "-filter_complex", "[0:v]null[island_0_v_0];[1:v]null[island_1_v_0];[island_0_v_0]trim=start=0.000:end=5.570,setpts=(PTS-STARTPTS)/1,fps=30[v_raw_0];[v_raw_0]scale=360:640:force_original_aspect_ratio=decrease,pad=360:640:(ow-iw)/2:(oh-ih)/2:color=black[v_frame_0];[v_frame_0]tpad=stop_mode=clone:stop_duration=0.100,trim=end_frame=167,setpts=N/(30*TB),setsar=1[v_shot_0];[island_1_v_0]trim=start=0.000:end=5.570,setpts=(PTS-STARTPTS)/1,fps=30[v_raw_1];[v_raw_1]scale=360:640:force_original_aspect_ratio=decrease,pad=360:640:(ow-iw)/2:(oh-ih)/2:color=black[v_frame_1];[v_frame_1]tpad=stop_mode=clone:stop_duration=0.100,trim=end_frame=167,setpts=N/(30*TB),setsar=1[v_shot_1];[v_shot_0][v_shot_1]concat=n=2:v=1:a=0[v_concat];[v_concat]tpad=stop_mode=clone:stop_duration=0.100,trim=end_frame=334,setpts=N/(30*TB)[v_dialogue]", "-filter_complex", "[0:a]anull[island_0_a_0];[1:a]anull[island_1_a_0];[island_0_a_0]atrim=start=0.000:end=5.570,asetpts=PTS-STARTPTS,atempo=1,aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,apad=pad_dur=5.566667,atrim=duration=5.566667,asetpts=PTS-STARTPTS,afade=t=out:st=5.526667:d=0.04[a_base_0];[island_1_a_0]atrim=start=0.000:end=5.570,asetpts=PTS-STARTPTS,atempo=1,aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,apad=pad_dur=5.566667,atrim=duration=5.566667,asetpts=PTS-STARTPTS,afade=t=in:st=0:d=0.008[a_base_1];[a_base_0][a_base_1]concat=n=2:v=0:a=1[a_concat];[a_concat]apad=pad_dur=11.133333,atrim=duration=11.133333,asetpts=PTS-STARTPTS[a_dialogue];[a_dialogue]loudnorm=I=-14:TP=-1:LRA=11:measured_I=-51.77:measured_TP=-50.96:measured_LRA=0.1:measured_thresh=-61.77:offset=0.05:linear=true,aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,apad=pad_dur=11.133333,atrim=duration=11.133333,asetpts=PTS-STARTPTS[a_edl_out]", "-map", "[v_dialogue]", "-map", "[a_edl_out]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.1", "-r", "30", "-frames:v", "334", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", "OUT"]}''')
LIMIT = 15


def say(*words):
    print(*words, flush=True)


def shapes(cmd):
    """The same render, asked in different ways."""
    first = cmd.index("-filter_complex")
    head, inputs = cmd[:cmd.index("-ss")], cmd[cmd.index("-ss"):first]
    pictures, sound, rest = cmd[first + 1], cmd[first + 3], cmd[first + 4:]
    openings = inputs.count("-i")
    limit = rest.index("-frames:v")
    own = re.sub(r"\[(\d+):a\]", lambda m: f"[{int(m[1]) + openings}:a]", sound)
    without_picture = rest[:rest.index("-map")] + rest[rest.index("-map") + 2:]
    second = [n for n, word in enumerate(rest) if word == "-map"][1]
    return {
        "two graphs, shared openings": head + inputs + [
            "-filter_complex", pictures, "-filter_complex", sound] + rest,
        "same, without -frames:v": head + inputs + [
            "-filter_complex", pictures, "-filter_complex", sound] + rest[:limit] + rest[limit + 2:],
        "one graph": head + inputs + ["-filter_complex", f"{pictures};{sound}"] + rest,
        "two graphs, own openings": head + inputs + inputs + [
            "-filter_complex", pictures, "-filter_complex", own] + rest,
        "pictures alone": head + inputs + ["-filter_complex", pictures] + rest[:second] + rest[second + 2:],
        "sound alone": head + inputs + ["-filter_complex", sound] + [
            word for word in without_picture if word not in ("-frames:v", cmd[cmd.index("-frames:v") + 1])],
    }


def threads(pid):
    for task in sorted(Path(f"/proc/{pid}/task").glob("*"), key=lambda path: int(path.name)):
        try:
            fields = (task / "stat").read_text().rsplit(")", 1)[1].split()
            say(f"    {task.name} {(task / 'comm').read_text().strip():16} {fields[0]} "
                f"cpu={int(fields[11]) + int(fields[12])}")
        except OSError as exc:
            say("   ", task.name, exc)


def backtrace(pid):
    if not shutil.which("gdb"):
        return say("no gdb")
    env = {**os.environ, "DEBUGINFOD_URLS": "https://debuginfod.ubuntu.com"}
    cmd = ["sudo", "-n", "--preserve-env=DEBUGINFOD_URLS", "gdb", "-p", str(pid), "-batch",
           "-iex", "set debuginfod enabled on", "-iex", "set pagination off",
           "-ex", "thread apply all -q -s bt 9"]
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=420, env=env)
        lines = [line for line in done.stdout.splitlines() if line.startswith(("#", "Thread"))]
        say("\n".join(lines[-900:]) or done.stderr[-3000:])
    except subprocess.TimeoutExpired:
        say("gdb took too long")


def run(cmd, *, look=False):
    started = time.monotonic()
    child = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.PIPE, text=True)
    try:
        _, err = child.communicate(timeout=LIMIT)
        return f"rc={child.returncode} {time.monotonic() - started:.1f}s {err.strip()[-200:]}"
    except subprocess.TimeoutExpired:
        if look and Path("/proc").exists():
            threads(child.pid)
            backtrace(child.pid)
        child.kill()
        child.communicate()
        return "HANGS"


def main():
    say(subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout.splitlines()[0])
    say("processors:", os.cpu_count())
    folder = Path(tempfile.mkdtemp())
    source, out = str(folder / "source.mp4"), str(folder / "out.mp4")
    subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=25:duration=20",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=20", "-shortest",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", source,
    ], check=True)
    stuck = None
    for name, words in COMMANDS.items():
        cmd = [{"SRC": source, "OUT": out}.get(word, word) for word in words]
        for shape, asked in shapes(cmd).items():
            ends = [run(asked) for _ in range(2 if shape != "two graphs, own openings" else 6)]
            say(f"{name:9} {shape:30} {' | '.join(ends)}")
            if stuck is None and "HANGS" in ends:
                stuck = (name, shape, asked)
    plain = ["ffmpeg", "-v", "error", "-y", "-ss", "0", "-t", "5", "-i", source, "-ss", "10", "-t", "5",
             "-i", source]
    joined = {
        "smallest, shared": plain + [
            "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
            "-filter_complex", "[0:a][1:a]concat=n=2:v=0:a=1[a]"],
        "smallest, one graph": plain + [
            "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v];[0:a][1:a]concat=n=2:v=0:a=1[a]"],
        "smallest, own openings": plain + plain[4:] + [
            "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
            "-filter_complex", "[2:a][3:a]concat=n=2:v=0:a=1[a]"],
    }
    for shape, asked in joined.items():
        ends = [run([*asked, "-map", "[v]", "-map", "[a]", "-c:v", "libx264", out]) for _ in range(3)]
        say(f"{shape:40} {' | '.join(ends)}")
    if stuck:
        say("=== what every thread waits for:", *stuck[:2])
        run(stuck[2], look=True)


if __name__ == "__main__":
    sys.exit(main())
