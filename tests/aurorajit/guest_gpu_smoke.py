"""Exercise the Android QGPU renderer through ADB, without starting a guest."""

import argparse
import csv
import io
import json
import math
from pathlib import Path
import secrets
import socket
import struct
import subprocess
import time

PACKAGE = "com.pxkf.qodroid.aurorajit"
ACTIVITY = f"{PACKAGE}/com.pxkf.qodroid.gpu.GuestGpuLabActivity"
TRACE = "files/guest-gpu-lab.csv"


def packet(sequence, count, color, payload=b""):
    return struct.pack(">III4sI", 0x51475055, 1, sequence, color, count) + payload


def draw(sequence):
    angle = sequence / 96
    points = [coordinate for vertex in range(3)
              for coordinate in (0.6 * math.cos(angle + vertex * math.tau / 3),
                                 0.6 * math.sin(angle + vertex * math.tau / 3), 0, 0)]
    colors = [1, 0.3, 0.2, 1, 0.3, 1, 0.2, 1, 0.1, 0.3, 1, 1]
    return struct.pack("<24f4I", *points, *colors, *([0xFFFFFFFF] * 4))


def exchange(peer, payload, sequence):
    peer.sendall(payload)
    response = bytearray()
    while len(response) < 4:
        part = peer.recv(4 - len(response))
        if not part:
            raise RuntimeError(f"Connection closed before ACK {sequence}")
        response.extend(part)
    if struct.unpack(">I", response)[0] != sequence:
        raise RuntimeError(f"Incorrect ACK for frame {sequence}")


def expect_disconnect(port, payload):
    with socket.create_connection(("127.0.0.1", port), timeout=5) as peer:
        peer.sendall(payload)
        try:
            response = peer.recv(1)
        except ConnectionResetError:
            return
        if response:
            raise RuntimeError("Invalid request received a response")


def percentile(values, fraction):
    return sorted(values)[math.ceil(len(values) * fraction) - 1] if values else None


def verify_trace(trace, frame_count):
    frames_text, present_text = trace.split("# displayed\n", 1)
    frames = list(csv.DictReader(io.StringIO(frames_text.split("\n", 1)[1])))
    sequences = list(range(1, frame_count + 1))
    if [int(row["sequence"]) for row in frames] != sequences:
        raise RuntimeError("Trace is missing accepted frames")
    gpu = {int(row["gpu_sequence"]): int(row["gpu_ns"])
           for row in frames if row["gpu_sequence"]}
    presented = {int(row["sequence"]): int(row["actual_present_ns"])
                 for row in csv.DictReader(io.StringIO(present_text))
                 if int(row["actual_present_ns"]) > 0}
    if not set(gpu) <= set(sequences) or not set(presented) <= set(sequences):
        raise RuntimeError("Trace contains unknown frame sequences")
    times = sorted(presented.values())
    intervals = [b - a for a, b in zip(times, times[1:])]
    return {
        "frames": len(frames),
        "gpu_samples": len(gpu),
        "gpu_p95_ns": percentile(list(gpu.values()), 0.95),
        "displayed_samples": len(presented),
        "present_interval_p95_ns": percentile(intervals, 0.95),
        "jni_p95_ns": percentile([int(row["jni_ns"]) for row in frames], 0.95),
    }


def run(adb, output, frame_count, reuse_payload):
    policy = subprocess.check_output([*adb, "shell", "dumpsys", "window", "policy"])
    if b"mIsShowing=true" in policy:
        raise SystemExit("Unlock the Android device before starting the Vulkan smoke test.")
    token = secrets.token_bytes(16)
    color = b"\x19\x25\x38\xff"
    trace_command = [*adb, "exec-out", "run-as", PACKAGE, "cat", TRACE]
    previous = subprocess.run(trace_command, capture_output=True, text=True).stdout
    port = int(subprocess.check_output([*adb, "forward", "tcp:0", "tcp:41987"], text=True))
    try:
        # Start a fresh instance so each run has its own session and trace.
        launched = subprocess.check_output(
            [*adb, "shell", "am", "start", "-S", "-W", "-n", ACTIVITY,
             "--es", "token", token.hex(), "--ez", "profile", "true",
             "--ez", "reuse_payload", str(reuse_payload).lower()], text=True)
        if "Status: ok" not in launched:
            raise RuntimeError("The device could not launch the GPU lab activity")
        time.sleep(1)
        rtts = []
        with socket.create_connection(("127.0.0.1", port), timeout=5) as peer:
            peer.sendall(token)
            for sequence in range(1, frame_count + 1):
                # Include a large frame followed by a small and an empty one.
                count = (64, 1, 0)[(sequence - 1) % 3]
                wire = packet(sequence, count, color, draw(sequence) * count)
                now = time.monotonic_ns()
                exchange(peer, wire, sequence)
                rtts.append(time.monotonic_ns() - now)
        for attempt in range(30):
            result = subprocess.run(trace_command, capture_output=True, text=True)
            if result.returncode == 0 and result.stdout != previous:
                try:
                    summary = verify_trace(result.stdout, frame_count)
                    break
                except (KeyError, ValueError, RuntimeError):
                    if attempt == 29:
                        raise
            time.sleep(0.3)
        else:
            raise RuntimeError("Device did not export a trace")
        output.write_text(result.stdout, encoding="utf-8")
        expect_disconnect(port, bytes(t ^ 255 for t in token))
        expect_disconnect(port, token + packet(1, 65, color))
        invalid_draw = struct.pack("<f", math.nan) + draw(1)[4:]
        expect_disconnect(port, token + packet(1, 1, color, invalid_draw))
        # Reconnection after each failure uses a fresh renderer.
        with socket.create_connection(("127.0.0.1", port), timeout=5) as peer:
            peer.sendall(token)
            exchange(peer, packet(1, 0, color), 1)
        summary["adb_rtt_p95_ns"] = percentile(rtts, 0.95)
        summary["reuse_payload"] = reuse_payload
        summary["reconnected_after_invalid_input"] = True
        print(json.dumps(summary))
    finally:
        subprocess.run([*adb, "forward", "--remove", f"tcp:{port}"], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--serial")
    parser.add_argument("--frames", type=int, default=1200)
    parser.add_argument("--reuse-payload", action="store_true")
    args = parser.parse_args()
    if not 3 <= args.frames <= 16384:
        parser.error("--frames must be between 3 and 16384")
    run([args.adb, *(["-s", args.serial] if args.serial else [])],
        args.output, args.frames, args.reuse_payload)
