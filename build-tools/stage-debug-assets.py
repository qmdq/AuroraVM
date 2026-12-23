"""Stage missing Qodroid v2.0.7 support files. Never take ARM QEMU or app code."""
from pathlib import Path
import hashlib
import sys
import zipfile

root = Path(__file__).resolve().parents[1] / "app/src/main"
apk = Path(sys.argv[1])
expected = "81d7f320db8d11858d87e2cc57811f4d8e8412fd20d49c72fa7349b6d8cd45ca"
if hashlib.sha256(apk.read_bytes()).hexdigest() != expected:
    raise ValueError("Expected the pinned local Qodroid 2.0.7 APK")
libs = ("epoxy","podroid-bridge","podroid-launcher","qemu-img","qemu-system-x86_64",
        "slirp","virglrenderer","virtiofsd","vulkan_freedreno")
paths = ["assets/vmlinuz-virt", "assets/qemu/AAVMF_VARS.fd"]
paths.extend("lib/arm64-v8a/lib"+name+".so" for name in libs)
with zipfile.ZipFile(apk) as archive:
    for path in paths:
        dest = root / path.replace("lib/", "jniLibs/", 1)
        data = archive.read(path)
        if dest.exists():
            if dest.read_bytes() != data:
                raise FileExistsError(dest)
            continue
        dest.parent.mkdir(parents=True,exist_ok=True)
        with dest.open("xb") as f:
            f.write(data)
        print(path,hashlib.sha256(data).hexdigest())
