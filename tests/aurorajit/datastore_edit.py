"""Read and rewrite an Android DataStore preferences protobuf without protobuf.

Usage:
  python datastore_edit.py dump FILE
  python datastore_edit.py set FILE key=value ...

Only the subset emitted by androidx.datastore.preferences is handled:
map<string, Value> where Value is one of bool/int32/int64/string/float/
double/bytes/StringSet. Unknown fields are preserved byte-for-byte.
"""
import sys


def read_varint(data, pos):
    value = 0
    shift = 0
    while True:
        byte = data[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, pos
        shift += 7


def write_varint(value):
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def read_fields(data):
    """Yield (field, wire, payload) for a message body."""
    pos = 0
    while pos < len(data):
        tag, pos = read_varint(data, pos)
        field, wire = tag >> 3, tag & 7
        if wire == 0:
            value, pos = read_varint(data, pos)
            yield field, wire, value
        elif wire == 1:
            yield field, wire, data[pos:pos + 8]
            pos += 8
        elif wire == 2:
            size, pos = read_varint(data, pos)
            yield field, wire, data[pos:pos + size]
            pos += size
        elif wire == 5:
            yield field, wire, data[pos:pos + 4]
            pos += 4
        else:
            raise ValueError("unsupported wire type %d" % wire)


def encode_field(field, wire, payload):
    tag = write_varint((field << 3) | wire)
    if wire == 0:
        return tag + write_varint(payload)
    if wire == 2:
        return tag + write_varint(len(payload)) + payload
    return tag + payload


def decode_value(body):
    for field, wire, payload in read_fields(body):
        if field == 5 and wire == 2:
            return "string", payload.decode("utf-8", "replace")
        if field == 1 and wire == 0:
            return "bool", bool(payload)
        if field == 3 and wire == 0:
            return "int32", payload
        if field == 4 and wire == 0:
            return "int64", payload
        if field == 2 and wire == 5:
            import struct
            return "float", struct.unpack("<f", payload)[0]
        if field == 7 and wire == 1:
            import struct
            return "double", struct.unpack("<d", payload)[0]
        if field == 8 and wire == 2:
            return "bytes", payload
    return "unknown", body


def parse(data):
    entries = []
    for field, wire, payload in read_fields(data):
        if field != 1 or wire != 2:
            continue
        key = None
        value_body = None
        for sub, subwire, subpayload in read_fields(payload):
            if sub == 1 and subwire == 2:
                key = subpayload.decode("utf-8", "replace")
            elif sub == 2 and subwire == 2:
                value_body = subpayload
        entries.append([key, value_body])
    return entries


def build(entries):
    out = bytearray()
    for key, body in entries:
        entry = encode_field(1, 2, key.encode()) + encode_field(2, 2, body)
        out += encode_field(1, 2, entry)
    return bytes(out)


def string_body(text):
    return encode_field(5, 2, text.encode())


def main():
    command, path = sys.argv[1], sys.argv[2]
    data = open(path, "rb").read()
    entries = parse(data)
    if command == "dump":
        for key, body in entries:
            print(key, decode_value(body))
        return
    if command != "set":
        raise SystemExit("unknown command")
    updates = {}
    for item in sys.argv[3:]:
        key, _, value = item.partition("=")
        updates[key] = value
    seen = set()
    for entry in entries:
        if entry[0] in updates:
            entry[1] = string_body(updates[entry[0]])
            seen.add(entry[0])
    for key, value in updates.items():
        if key not in seen:
            entries.append([key, string_body(value)])
    open(path, "wb").write(build(entries))


if __name__ == "__main__":
    main()
