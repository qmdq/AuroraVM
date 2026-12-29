"""Detect the lab image's READY line in QMP frames. Other firmware/fonts need visual review."""
from pathlib import Path
import argparse
import hashlib
import json
import struct
import zlib

HEADER = b"P6\n1280 720\n255\n"
# Reference pixels of AURORA_WINPE_ARM64_READY in the zh-CN 26100.9457 image.
MARKER = "c69b7706d74a0675209045c3ce65eaa227e2d83a0bd78efe427c99aa7bd707be"

def ready(frame):
    if not frame.startswith(HEADER) or len(frame) != len(HEADER)+1280*720*3:
        return False
    rgb = memoryview(frame)[len(HEADER):]
    line = b"".join(rgb[(y*1280+60)*3:(y*1280+252)*3] for y in range(134,146))
    return hashlib.sha256(line).hexdigest() == MARKER

def png(frame):
    """Lossless file-format conversion for the full, unmodified QMP capture."""
    magic, dimensions, maximum, body = frame.split(b"\n", 3)
    width, height = map(int, dimensions.split())
    stride = width * 3
    if magic != b"P6" or maximum != b"255" or +            width <= 0 or height <= 0 or len(body) != stride * height:
        raise ValueError("Invalid QMP RGB framebuffer")

    def chunk(key, data):
        return struct.pack(">I",len(data))+key+data+struct.pack(">I",zlib.crc32(key+data))
    lines = b"".join(b"\0" + body[n:n + stride] for n in range(0, len(body), stride))
    return (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",width,height,8,2,0,0,0))+
            chunk(b"IDAT",zlib.compress(lines))+chunk(b"IEND",b""))

def analyze(folder):
    previous=None
    for path in sorted(folder.glob("*.ppm"),key=lambda x:float(x.stem)):
        data=path.read_bytes()
        if ready(data):
            (folder/"offline-ready.png").write_bytes(png(data))
            return {"previous_frame_s":previous,"ready_frame_s":float(path.stem),
                    "frame_sha256":hashlib.sha256(data).hexdigest()}
        previous=float(path.stem)
    return {"previous_frame_s":previous,"ready_frame_s":None}

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    args=parser.parse_args()
    result=analyze(args.folder)
    print(json.dumps(result))
    if result["ready_frame_s"] is None:
        raise SystemExit("Marker not found. Inspect the captured frames.")
    # Offline captures may be deduplicated and have rounded timestamps.
    # Preserve the live sampling times and engine/media identities.
    (args.folder/"offline-ready.json").write_text(json.dumps(result,indent=2))
