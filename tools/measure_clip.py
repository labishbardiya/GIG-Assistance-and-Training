"""Measure the encoded frame cadence of a saved drill recording using ffprobe."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path


def measure(path):
    output = subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_frames",
        "-show_entries", "frame=best_effort_timestamp_time", "-of", "json", str(path),
    ])
    frames = json.loads(output)["frames"]
    if len(frames) < 2 or any("best_effort_timestamp_time" not in frame for frame in frames):
        raise ValueError("At least two video frames with timestamps are required.")
    timestamps = [float(frame["best_effort_timestamp_time"]) for frame in frames]
    gaps = [end - start for start, end in zip(timestamps, timestamps[1:])]
    if min(gaps) < 0 or max(gaps) == 0:
        raise ValueError("The recording has no usable increasing presentation timeline.")
    span = timestamps[-1] - timestamps[0]
    return {
        "frames": len(frames),
        "first_to_last_frame_seconds": round(span, 4),
        "average_recorded_fps": round((len(frames) - 1) / span, 2),
        "longest_frame_gap_ms": round(1000 * max(gaps), 1),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("clip", type=Path)
    args = parser.parse_args()
    if not shutil.which("ffprobe"):
        parser.exit(1, "Install FFmpeg to make ffprobe available.\n")
    try:
        result = measure(args.clip)
    except (ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Could not measure the recording: {error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
