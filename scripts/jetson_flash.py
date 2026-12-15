"""Container worker for flash-jetson.sh. Only the F5529 main flash is addressable."""
import argparse
import ctypes as ct
import hashlib
import os
from pathlib import Path
import struct

START, SIZE = 0x4400, 0x20000
ERASE_MAIN, READ, WRITE = 1, 1, 0  # TI MSP430.h, not ERASE_ALL
FORCE_RST_RESET = (1 << 3) | (1 << 1)  # Use the reset pin, never cycle VCC.
VECTOR = 0xFFFE - START


def digest(data):
    return hashlib.sha256(data).hexdigest()


def validate_image(data, sha):
    """A flat, gap-filled main image has a known base and an executable reset vector."""
    if len(data) != SIZE or digest(data) != sha.lower():
        raise ValueError("wrong main image length or SHA-256")
    pc = int.from_bytes(data[VECTOR:VECTOR + 2], "little")
    if not START <= pc < 0xFF80 or pc & 1 or data[pc-START:pc-START+2] == b"\xff\xff":
        raise ValueError("invalid reset vector")


def check_version(version):
    # A negative result requests a probe firmware change. Never perform one.
    if version != 31100001:
        raise RuntimeError(f"incompatible eZ-FET / MSPDS version {version}")


def check_target(info):
    # Packed DEVICE_T (184 bytes) in TI MSPDS 3.11.0.001 Inc/MSP430.h.
    name = info[4:36].split(b"\0", 1)[0]
    first = struct.unpack_from("<H", info, 36)[0]
    last = struct.unpack_from("<I", info, 66)[0]
    if (name, first, last) != (b"MSP430F5529", START, START + SIZE - 1):
        raise RuntimeError(f"unexpected target {name!r}, {first:#x}..{last:#x}")


def check(ti, result):
    if result:
        number = ti.MSP430_Error_Number()
        raise RuntimeError(f"TI error {number}: {ti.MSP430_Error_String(number)!r}")


def read_main(ti):
    buf = ct.create_string_buffer(SIZE)
    check(ti, ti.MSP430_Memory(START, buf, SIZE, READ))
    return buf.raw


def transfer(ti, backup, image, expected):
    """Keep a durable, non-overwriting backup before the one permitted erase."""
    current = read_main(ti)
    with backup.open("xb") as out:
        out.write(current)
        out.flush()
        os.fsync(out.fileno())
    if backup.read_bytes() != current:
        raise RuntimeError("backup verification failed")
    print("BACKUP main SHA256", digest(current))
    if image is None:
        return
    if digest(current) != expected.lower():
        raise RuntimeError("current flash changed; stopped before erase")
    if image == current:
        print("ALREADY MATCHES, no erase")
        return
    print("ERASE_MAIN and program once")
    check(ti, ti.MSP430_Erase(ERASE_MAIN, START, SIZE))
    # Omit blank blocks. Write the block with the reset vector last.
    block = 4096
    vector_block = VECTOR // block * block
    offsets = [i for i in range(0, SIZE, block) if i != vector_block]
    for offset in [*offsets, vector_block]:
        data = image[offset:offset + block]
        if data != b"\xff" * block:
            buf = ct.create_string_buffer(data, block)
            check(ti, ti.MSP430_Memory(START + offset, buf, block, WRITE))
    print("VERIFY all 131072 bytes")
    if read_main(ti) != image:
        raise RuntimeError("main flash readback mismatch, no retry")
    print("VERIFIED main SHA256", digest(image))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-external-vpwr-off", action="store_true", required=True)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--program", nargs=2, metavar=("IMAGE_SHA256", "CURRENT_SHA256"))
    args = parser.parse_args()
    image = expected = None
    if args.program:
        sha, expected = args.program
        image = Path("/opt/main.bin").read_bytes()
        validate_image(image, sha)
    # The container only receives the selected probe, never the application CDC.
    ti = ct.CDLL("/opt/libmsp430.so")
    ti.MSP430_Error_String.restype = ct.c_char_p
    count, busy, name = ct.c_int32(), ct.c_int32(), ct.c_char_p()
    check(ti, ti.MSP430_GetNumberOfUsbIfs(ct.byref(count)))
    if count.value != 1:
        raise RuntimeError("expected exactly one TI debugger")
    check(ti, ti.MSP430_GetNameOfUsbIf(0, ct.byref(name), ct.byref(busy)))
    dev = Path("/sys/class/tty", name.value.decode("ascii"), "device")
    if (busy.value or (dev / "../serial").read_text().strip() != args.serial
            or (dev / "interface").read_text().strip() != "MSP Debug Interface"):
        raise RuntimeError("wrong or busy debugger")
    version = ct.c_int32()
    check(ti, ti.MSP430_Initialize(name.value, ct.byref(version)))
    try:
        check_version(version.value)
        # LaunchPad logic supply only. The external TUSS VPWR must remain off.
        check(ti, ti.MSP430_VCC(3300))
        check(ti, ti.MSP430_OpenDevice(b"UNKNOWN", b"", 0, 0, 0))
        info = ct.create_string_buffer(184)
        check(ti, ti.MSP430_GetFoundDevice(info, len(info)))
        check_target(info.raw)
        print("MSP430F5529 via eZ-FET", args.serial, "MSPDS", version.value)
        transfer(ti, Path("/output/before.bin"), image, expected)
        # Release execution only after a backup or successful verification.
        # A soft PUC left CDC absent after a real backup on this LaunchPad.
        check(ti, ti.MSP430_Reset(FORCE_RST_RESET, 1, 1))
    finally:
        check(ti, ti.MSP430_Close(0))
    print("CLOSED")


if __name__ == "__main__":
    main()
