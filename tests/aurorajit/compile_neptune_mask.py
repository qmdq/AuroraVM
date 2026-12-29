"""Compile the Neptune D3D11 mask probe shaders on Windows."""
import ctypes as ct
from pathlib import Path


def compile_shader(source: bytes, stage: str) -> bytes:
    ptr = ct.c_void_p
    compile_dxbc = ct.WinDLL("d3dcompiler_47.dll").D3DCompile
    compile_dxbc.argtypes = [
        ct.c_char_p, ct.c_size_t, ct.c_char_p, ptr, ptr, ct.c_char_p,
        ct.c_char_p, ct.c_uint, ct.c_uint, ct.POINTER(ptr), ct.POINTER(ptr),
    ]
    compile_dxbc.restype = ct.c_long
    code, errors = ptr(), ptr()

    def method(blob, slot, result):
        table = ct.cast(blob, ct.POINTER(ct.POINTER(ptr)))[0]
        return ct.WINFUNCTYPE(result, ptr)(table[slot])(blob)

    def data(blob):
        return ct.string_at(method(blob, 3, ptr), method(blob, 4, ct.c_size_t))

    try:
        hr = compile_dxbc(source, len(source), None, None, None,
                          (stage + "Main").encode(), (stage + "_4_0").encode(),
                          0, 0, ct.byref(code), ct.byref(errors))
        if hr < 0:
            raise RuntimeError(data(errors).decode(errors="replace") if errors else hex(hr))
        return data(code)
    finally:
        for blob in (code, errors):
            if blob:
                method(blob, 2, ct.c_ulong)


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    output = here.parents[1] / "build/venus-lab/neptune"
    output.mkdir(parents=True, exist_ok=True)
    source = (here / "neptune_mask_probe.hlsl").read_bytes()
    for stage in ("vs", "ps"):
        (output / f"mask-{stage}.dxbc").write_bytes(compile_shader(source, stage))
