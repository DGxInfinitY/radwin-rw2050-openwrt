#!/usr/bin/env python3
"""
Reliable, zero-dependency, CRC32-verified chunked UART file sender for
RADWIN IPQ4029 (stock OpenWrt failsafe shell with Python 2.7.3).

Verified stock target details:
- Target Python 2.7.3 has binascii (crc32, a2b_base64) and hashlib (_md5), NOT zlib.
- NEVER invoke `stty` on QSDK 3.14 msm_serial /dev/console in failsafe (locks up UART!).
- Protocol is 100% echo-safe: all replies use distinct prefixes never present in commands.
"""

import argparse
import base64
import hashlib
import os
import select
import sys
import termios
import time
import zlib

CHUNK_SIZE = 2048  # raw bytes per chunk (~2,755 B base64 line < Linux 4096B MAX_CANON)

REMOTE_RX_SCRIPT = """import sys, os, select, binascii, hashlib
path = sys.argv[1]
chunk_size = int(sys.argv[2])
mode = 'r+b' if os.path.exists(path) else 'wb'
f = open(path, mode)
buf = ''
sys.stdout.write('RX_' + 'READY\\n')
sys.stdout.flush()
while True:
    while '\\n' not in buf:
        select.select([0], [], [])
        try:
            d = os.read(0, 4096)
        except OSError:
            continue
        if not d:
            break
        buf += d
    if '\\n' not in buf:
        break
    line, buf = buf.split('\\n', 1)
    line = line.strip()
    if line == 'PING':
        sys.stdout.write('PO' + 'NG\\n')
        sys.stdout.flush()
    elif line.startswith('C '):
        parts = line.split(' ', 3)
        if len(parts) != 4:
            sys.stdout.write('ER' + 'R -1\\n')
            sys.stdout.flush()
            continue
        try:
            seq = int(parts[1])
            want_crc = int(parts[2], 16)
            data = binascii.a2b_base64(parts[3])
            got_crc = binascii.crc32(data) & 0xffffffff
            if got_crc != want_crc:
                sys.stdout.write('ER' + 'R %d\\n' % seq)
            else:
                f.seek(seq * chunk_size)
                f.write(data)
                sys.stdout.write('O' + 'K %d\\n' % seq)
        except Exception:
            sys.stdout.write('ER' + 'R %s\\n' % parts[1])
        sys.stdout.flush()
    elif line.startswith('E '):
        parts = line.split(' ')
        total_size = int(parts[1])
        f.flush()
        f.truncate(total_size)
        f.close()
        h = hashlib.md5()
        with open(path, 'rb') as rf:
            while True:
                b = rf.read(65536)
                if not b:
                    break
                h.update(b)
        sys.stdout.write('DO' + 'NE %s\\n' % h.hexdigest())
        sys.stdout.flush()
        break
    elif line == 'QUIT':
        f.close()
        break
"""


def open_serial(port: str, baud: int) -> int:
    baud_map = {
        115200: termios.B115200,
        230400: termios.B230400,
        460800: termios.B460800,
        921600: termios.B921600,
    }
    if baud not in baud_map:
        raise ValueError(f"Unsupported baud rate: {baud}")
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    attrs = termios.tcgetattr(fd)
    attrs[0] = 0  # iflag
    attrs[1] = 0  # oflag
    attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL | baud_map[baud]  # cflag
    attrs[3] = 0  # lflag
    attrs[4] = baud_map[baud]  # ispeed
    attrs[5] = baud_map[baud]  # ospeed
    attrs[6][termios.VMIN] = 0
    attrs[6][termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    termios.tcflush(fd, termios.TCIOFLUSH)
    return fd


def write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    total = 0
    while total < len(data):
        _, wfds, _ = select.select([], [fd], [], 5.0)
        if not wfds:
            raise TimeoutError("Serial write timeout")
        n = os.write(fd, view[total:])
        total += n


class LineReader:
    def __init__(self, fd: int):
        self.fd = fd
        self.buf = bytearray()

    def drain(self, duration: float = 0.25) -> bytes:
        out = bytearray()
        deadline = time.monotonic() + duration
        while time.monotonic() < deadline:
            r, _, _ = select.select([self.fd], [], [], 0.05)
            if r:
                try:
                    chunk = os.read(self.fd, 4096)
                    if chunk:
                        out.extend(chunk)
                except BlockingIOError:
                    pass
        self.buf.clear()
        return bytes(out)

    def readline(self, timeout: float = 5.0) -> str | None:
        deadline = time.monotonic() + timeout
        while True:
            nl = self.buf.find(b"\n")
            if nl != -1:
                line = bytes(self.buf[: nl + 1])
                del self.buf[: nl + 1]
                return line.decode("ascii", errors="replace").strip()
            rem = deadline - time.monotonic()
            if rem <= 0:
                return None
            r, _, _ = select.select([self.fd], [], [], min(rem, 0.2))
            if r:
                try:
                    chunk = os.read(self.fd, 4096)
                    if chunk:
                        self.buf.extend(chunk)
                except BlockingIOError:
                    pass


def wait_for_prefix(reader: LineReader, prefixes: tuple[str, ...], timeout: float, seen: list[str] | None = None) -> str | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rem = deadline - time.monotonic()
        line = reader.readline(timeout=min(rem, 0.5))
        if line is None:
            continue
        if seen is not None:
            seen.append(line)
        for p in prefixes:
            if line.startswith(p):
                return line
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="CRC32-verified chunked UART sender for RADWIN failsafe")
    ap.add_argument("local_file", help="Local file to send")
    ap.add_argument("remote_path", nargs="?", default="/tmp/openwrt-initramfs.itb", help="Destination path on target")
    ap.add_argument("-p", "--port", default="/dev/ttyUSB0", help="Serial device (default: /dev/ttyUSB0)")
    ap.add_argument("-b", "--baud", type=int, default=115200, help="Baud rate (default: 115200)")
    ap.add_argument("--resume", type=int, default=0, help="Start from chunk sequence number (0-based)")
    args = ap.parse_args()

    if not os.path.isfile(args.local_file):
        print(f"ERROR: Local file not found: {args.local_file}", file=sys.stderr)
        return 1

    with open(args.local_file, "rb") as f:
        payload = f.read()

    total_size = len(payload)
    expected_md5 = hashlib.md5(payload).hexdigest()
    num_chunks = (total_size + CHUNK_SIZE - 1) // CHUNK_SIZE
    est_sec = (total_size * 4 / 3) / (args.baud / 10.0)

    print(f"File:        {args.local_file}")
    print(f"Size:        {total_size:,} bytes ({total_size / 1048576:.2f} MiB)")
    print(f"MD5:         {expected_md5}")
    print(f"Target:      {args.remote_path} via {args.port} @ {args.baud} 8N1")
    print(f"Chunks:      {num_chunks} x {CHUNK_SIZE} B (est. {est_sec / 60:.1f} min)")

    fd = open_serial(args.port, args.baud)
    reader = LineReader(fd)

    try:
        # Step 1: Verify we have an interactive failsafe root shell (NO stty calls!)
        write_all(fd, b"\n")
        time.sleep(0.2)
        reader.drain(0.3)
        write_all(fd, b"echo UART_SHELL_OK\n")
        seen: list[str] = []
        resp = wait_for_prefix(reader, ("UART_SHELL_OK",), timeout=3.0, seen=seen)
        if not resp:
            print(f"ERROR: No shell prompt response on serial port (seen={seen!r}).", file=sys.stderr)
            print("Make sure picocom is closed and the board is at the failsafe root shell.", file=sys.stderr)
            return 2

        # Step 2: Upload tiny Python 2.7 receiver script line-by-line (echo-safe, FIFO-safe)
        print("Uploading receiver script /tmp/rx.py to target...")
        write_all(fd, b"cat << 'RXEOF' > /tmp/rx.py\n")
        time.sleep(0.1)
        for line in REMOTE_RX_SCRIPT.splitlines():
            write_all(fd, (line + "\n").encode("ascii"))
            time.sleep(0.025)
        write_all(fd, b"RXEOF\n")
        time.sleep(0.2)
        write_all(fd, b"echo RX_SAVED_OK\n")
        seen = []
        if not wait_for_prefix(reader, ("RX_SAVED_OK",), timeout=5.0, seen=seen):
            print(f"ERROR: Failed to save /tmp/rx.py (seen={seen!r})", file=sys.stderr)
            return 3

        # Launch receiver
        reader.drain(0.15)
        write_all(fd, f"python -u /tmp/rx.py {args.remote_path} {CHUNK_SIZE}\n".encode("ascii"))
        seen = []
        resp = wait_for_prefix(reader, ("RX_READY",), timeout=8.0, seen=seen)
        if not resp:
            print(f"ERROR: Target receiver did not respond with RX_READY. Target output: {seen!r}", file=sys.stderr)
            return 3

        # Handshake check
        write_all(fd, b"PING\n")
        seen = []
        if wait_for_prefix(reader, ("PONG",), timeout=3.0, seen=seen) != "PONG":
            print(f"ERROR: PING/PONG handshake failed (seen={seen!r}).", file=sys.stderr)
            write_all(fd, b"QUIT\n")
            return 4

        print("Receiver ready! Starting transfer...")
        start_time = time.monotonic()
        retries = 0

        for seq in range(args.resume, num_chunks):
            off = seq * CHUNK_SIZE
            chunk = payload[off : off + CHUNK_SIZE]
            crc = zlib.crc32(chunk) & 0xFFFFFFFF
            b64 = base64.b64encode(chunk).decode("ascii")
            frame = f"C {seq} {crc:08x} {b64}\n".encode("ascii")

            ok = False
            for attempt in range(1, 6):
                write_all(fd, frame)
                reply = wait_for_prefix(reader, (f"OK {seq}", f"ERR {seq}", "ERR -1"), timeout=8.0)
                if reply == f"OK {seq}":
                    ok = True
                    break
                retries += 1
                print(f"\n[WARN] Chunk {seq} retry {attempt}/5 (reply={reply!r})", flush=True)
                reader.drain(0.3)

            if not ok:
                print(f"\nERROR: Chunk {seq} failed after 5 attempts! Resume with --resume {seq}", file=sys.stderr)
                write_all(fd, b"QUIT\n")
                return 5

            if (seq + 1) % 8 == 0 or seq + 1 == num_chunks:
                done_bytes = min((seq + 1) * CHUNK_SIZE, total_size)
                sent_bytes = done_bytes - args.resume * CHUNK_SIZE
                elapsed = max(time.monotonic() - start_time, 0.001)
                rate = sent_bytes / elapsed
                eta = (total_size - done_bytes) / max(rate, 1.0)
                pct = 100.0 * done_bytes / total_size
                sys.stdout.write(
                    f"\r[{pct:5.1f}%] {done_bytes / 1048576:5.2f}/{total_size / 1048576:5.2f} MiB | "
                    f"{rate / 1024:5.2f} KiB/s | retries={retries} | ETA {eta / 60:4.1f}m   "
                )
                sys.stdout.flush()

        print("\nFinalizing and verifying full-file MD5 on target...")
        write_all(fd, f"E {total_size} {expected_md5}\n".encode("ascii"))
        done_line = wait_for_prefix(reader, ("DONE ",), timeout=30.0)

        if not done_line:
            print("ERROR: Did not receive DONE <md5> from target!", file=sys.stderr)
            return 6

        got_md5 = done_line.split(" ", 1)[1].strip()
        elapsed_total = time.monotonic() - start_time
        if got_md5 != expected_md5:
            print(f"ERROR: MD5 MISMATCH! expected={expected_md5} got={got_md5}", file=sys.stderr)
            return 7

        print(f"SUCCESS! Verified MD5 {got_md5} in {elapsed_total / 60:.1f} min ({retries} retries).")
        print("\nNext steps:")
        print(f"  1. Write to unused Bank 2 volume (ubi0_4 = ubi_rootfs2):")
        print(f"       ubiupdatevol /dev/ubi0_4 {args.remote_path}")
        print(f"  2. Reboot and interrupt ULCBoot (2s countdown), then run:")
        print(f"       set mtdids nand0=nand0 && set mtdparts mtdparts=nand0:0x7b00000@0x4c0000(fs) && ubi part fs && ubi read 0x84000000 ubi_rootfs2 && bootm 0x84000000")
        return 0
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
