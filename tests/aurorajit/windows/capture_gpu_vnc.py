#!/usr/bin/env python3
"""Capture a lab VirtIO scanout from a loopback RFB 3.8 server."""

import argparse
import socket
import struct
from pathlib import Path


def capture(port):
    with socket.create_connection(("127.0.0.1", port), timeout=10) as conn:
        with conn.makefile("rb") as source:
            def read(length):
                data = source.read(length)
                if len(data) != length:
                    raise EOFError("VNC connection closed")
                return data

            if read(12) != b"RFB 003.008\n":
                raise ValueError("Expected RFB 3.8")
            conn.sendall(b"RFB 003.008\n")
            count = read(1)[0]
            if 1 not in read(count):
                raise ValueError("Expected local VNC security type None")
            conn.sendall(b"\x01")
            if read(4) != bytes(4):
                raise ValueError("VNC security negotiation failed")
            conn.sendall(b"\x01")
            width, height = struct.unpack(">HH", read(4))
            read(16)
            name_size = struct.unpack(">I", read(4))[0]
            if name_size > 4096 or not (0 < width <= 4096 and 0 < height <= 4096):
                raise ValueError("Invalid lab framebuffer dimensions or name")
            read(name_size)
            conn.sendall(struct.pack(">BBBBBBBBHHHBBB3x", 0, 0, 0, 0,
                                     32, 24, 0, 1, 255, 255, 255, 16, 8, 0))
            conn.sendall(struct.pack(">BBHi", 2, 0, 1, 0))  # Raw encoding.
            conn.sendall(struct.pack(">BBHHHH", 3, 0, 0, 0, width, height))

            if read(1) != b"\x00":
                raise ValueError("Expected a framebuffer update")
            read(1)
            rects = struct.unpack(">H", read(2))[0]
            if not 0 < rects <= 4096:
                raise ValueError("Invalid rectangle count")
            rgb = bytearray(width * height * 3)
            for _ in range(rects):
                x, y, w, h, encoding = struct.unpack(">HHHHi", read(12))
                if encoding != 0 or x + w > width or y + h > height:
                    raise ValueError("Invalid raw rectangle")
                data = read(w * h * 4)
                for row in range(h):
                    start = ((y + row) * width + x) * 3
                    pixels = data[row * w * 4:(row + 1) * w * 4]
                    for channel in range(3):
                        rgb[start + channel:start + w * 3:3] = pixels[2 - channel::4]
            return f"P6\n{width} {height}\n255\n".encode("ascii") + rgb, width, height


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", type=int, help="Host port forwarded to the Android loopback socket")
    parser.add_argument("output", type=Path, help="Output PPM image")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be in 1..65535")
    ppm, w, h = capture(args.port)
    args.output.write_bytes(ppm)
    print(f"Saved {w}x{h} VNC framebuffer to {args.output}")
