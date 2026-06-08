#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pperf — simple TCP/UDP load client/server (iperf-like)."""

from __future__ import annotations

import os
import random
import re
import socket
import struct
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

HEADER = struct.Struct("!II")  # seq, payload_len
DEFAULT_CONF = Path(__file__).resolve().parent / "pperf.conf"
SIZE_RAND_MIN = 64
SIZE_RAND_MAX = 1400
REPORT_EVERY = 1000  # print counters every N packets (TX or RX)

#--------------------------------------------------------------------------------------------------
@dataclass
class Config:
    type: str
    ip_addr: str
    protocol: str
    port: int
    npckt: int
    data: str
    size: str | int

    @property
    def is_server(self) -> bool:
        return self.type.lower() == "server"

    @property
    def is_tcp(self) -> bool:
        return self.protocol.upper() == "TCP"

    @property
    def is_udp(self) -> bool:
        return self.protocol.upper() == "UDP"

    @property
    def data_counter(self) -> bool:
        return self.data.lower() == "counter"

    @property
    def size_rand(self) -> bool:
        return str(self.size).lower() == "rand"

    def payload_size(self) -> int:
        if self.size_rand:
            return random.randint(SIZE_RAND_MIN, SIZE_RAND_MAX)
        return int(self.size)

#--------------------------------------------------------------------------------------------------
class Stats:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.sent_pkts = 0
        self.sent_bytes = 0
        self.recv_pkts = 0
        self.recv_bytes = 0
        self.start = time.monotonic()

    def _print_progress(self) -> None:
        elapsed = max(time.monotonic() - self.start, 0.001)
        sent_mbps = self.sent_bytes * 8 / elapsed / 1_000_000
        recv_mbps = self.recv_bytes * 8 / elapsed / 1_000_000
        print(
            f"[{elapsed:.1f}s] "
            f"TX: {self.sent_pkts} pkts, {self.sent_bytes} B ({sent_mbps:.2f} Mbit/s) | "
            f"RX: {self.recv_pkts} pkts, {self.recv_bytes} B ({recv_mbps:.2f} Mbit/s)",
            flush=True,
        )

    def add_sent(self, nbytes: int) -> None:
        with self.lock:
            self.sent_pkts += 1
            self.sent_bytes += nbytes
            if self.sent_pkts % REPORT_EVERY == 0:
                self._print_progress()

    def add_recv(self, nbytes: int) -> None:
        with self.lock:
            self.recv_pkts += 1
            self.recv_bytes += nbytes
            if self.recv_pkts % REPORT_EVERY == 0:
                self._print_progress()

    def summary(self) -> str:
        elapsed = max(time.monotonic() - self.start, 0.001)
        with self.lock:
            sent_mbps = self.sent_bytes * 8 / elapsed / 1_000_000
            recv_mbps = self.recv_bytes * 8 / elapsed / 1_000_000
            return (
                f"Sent:     {self.sent_pkts} pkts, {self.sent_bytes} bytes "
                f"({sent_mbps:.2f} Mbit/s)\n"
                f"Received: {self.recv_pkts} pkts, {self.recv_bytes} bytes "
                f"({recv_mbps:.2f} Mbit/s)\n"
                f"Time:     {elapsed:.1f} s"
            )

#--------------------------------------------------------------------------------------------------
def load_config(path: Path) -> Config:
    if not path.is_file():
        raise FileNotFoundError(f"Config not found: {path}")
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or "=" not in line:
            continue
        key, val = line.split("=", 1)
        values[key.strip().lower()] = val.strip()

    required = ("type", "ip addr", "protocol", "port", "npckt", "data", "size")
    missing = [k for k in required if k not in values]
    if missing:
        raise ValueError(f"Missing config parameters: {', '.join(missing)}")

    type_val = values["type"]
    if type_val.lower() not in ("server", "client"):
        raise ValueError("Type must be Server or Client")

    protocol = values["protocol"].upper()
    if protocol not in ("TCP", "UDP"):
        raise ValueError("Protocol must be TCP or UDP")

    try:
        port = int(values["port"])
    except ValueError as exc:
        raise ValueError("Port must be a number") from exc

    try:
        npckt = int(values["npckt"])
    except ValueError as exc:
        raise ValueError("Npckt must be a number (0 = until Ctrl+C)") from exc

    size_raw = values["size"]
    if size_raw.lower() != "rand":
        try:
            size_val: str | int = int(size_raw)
            if size_val <= 0:
                raise ValueError
        except ValueError as exc:
            raise ValueError("Size must be a number > 0 or rand") from exc
    else:
        size_val = "rand"

    data = values["data"].lower()
    if data not in ("counter", "rand"):
        raise ValueError("Data must be counter or rand")

    ip_addr = values["ip addr"]
    if not re.match(r"^[\d.]+$", ip_addr) and ":" not in ip_addr:
        raise ValueError(f"Invalid IP addr: {ip_addr}")

    return Config(
        type=type_val,
        ip_addr=ip_addr,
        protocol=protocol,
        port=port,
        npckt=npckt,
        data=data,
        size=size_val,
    )

#--------------------------------------------------------------------------------------------------
def get_local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"

#--------------------------------------------------------------------------------------------------
def build_payload(cfg: Config, seq: int, payload_len: int) -> bytes:
    if cfg.data_counter:
        # Counter 0, 1, 2, … K-1 inside payload (K = payload_len; byte = i mod 256)
        return bytes(i & 0xFF for i in range(payload_len))
    return os.urandom(payload_len)

#--------------------------------------------------------------------------------------------------
def build_packet(cfg: Config, seq: int) -> bytes:
    payload = build_payload(cfg, seq, cfg.payload_size())
    return HEADER.pack(seq, len(payload)) + payload

#--------------------------------------------------------------------------------------------------
def recv_exact(sock: socket.socket, n: int) -> bytes | None:
    buf = bytearray()
    while len(buf) < n:
        try:
            chunk = sock.recv(n - len(buf))
        except (ConnectionResetError, BrokenPipeError, OSError):
            return None
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)

#--------------------------------------------------------------------------------------------------
def recv_packet_tcp(sock: socket.socket) -> tuple[int, bytes] | None:
    header = recv_exact(sock, HEADER.size)
    if header is None:
        return None
    seq, plen = HEADER.unpack(header)
    payload = recv_exact(sock, plen)
    if payload is None:
        return None
    return seq, payload

#--------------------------------------------------------------------------------------------------
def apply_tcp_opts(sock: socket.socket) -> None:
    """Reduce buffering and enlarge windows for full-duplex TCP."""
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass
    for opt, val in ((socket.SO_SNDBUF, 2 * 1024 * 1024), (socket.SO_RCVBUF, 2 * 1024 * 1024)):
        try:
            sock.setsockopt(socket.SOL_SOCKET, opt, val)
        except OSError:
            pass

#--------------------------------------------------------------------------------------------------
def sender_loop(sock: socket.socket, cfg: Config, stats: Stats, stop: threading.Event) -> None:
    seq = 0
    limit = cfg.npckt if cfg.npckt > 0 else None
    sent = 0
    while not stop.is_set():
        if limit is not None and sent >= limit:
            print(
                f"\nNpckt limit={cfg.npckt}: send stopped ({sent} pkts). "
                f"Receive continues.",
                flush=True,
            )
            break
        packet = build_packet(cfg, seq)
        try:
            if cfg.is_tcp:
                sock.sendall(packet)
            else:
                sock.send(packet)
        except OSError as exc:
            if not stop.is_set():
                print(f"\nSend error: {exc}", flush=True)
            break
        stats.add_sent(len(packet))
        seq += 1
        sent += 1
        # Yield CPU to the receiver thread (GIL); otherwise peer sends ACKs only
        if sent % 16 == 0:
            time.sleep(0)

#--------------------------------------------------------------------------------------------------
def receiver_loop_tcp(sock: socket.socket, stats: Stats, stop: threading.Event) -> None:
    while not stop.is_set():
        item = recv_packet_tcp(sock)
        if item is None:
            break
        _seq, payload = item
        stats.add_recv(len(payload) + HEADER.size)

#--------------------------------------------------------------------------------------------------
def receiver_loop_udp(sock: socket.socket, stats: Stats, stop: threading.Event) -> None:
    sock.settimeout(0.5)
    while not stop.is_set():
        try:
            data, _addr = sock.recvfrom(65535)
        except socket.timeout:
            continue
        except OSError:
            break
        if len(data) < HEADER.size:
            continue
        stats.add_recv(len(data))

#--------------------------------------------------------------------------------------------------
def run_session(sock: socket.socket, cfg: Config) -> None:
    print("Connection established.\n")
    if cfg.npckt > 0:
        print(
            f"Npckt limit={cfg.npckt} — this node will send at most {cfg.npckt} pkts "
            f"(0 = no limit; set separately in pperf.conf on each side).\n"
        )
    if cfg.is_tcp:
        apply_tcp_opts(sock)
    stats = Stats()
    stop = threading.Event()

    threads: list[threading.Thread] = []
    if cfg.is_tcp:
        threads.append(
            threading.Thread(
                target=receiver_loop_tcp, args=(sock, stats, stop), daemon=True
            )
        )
    else:
        threads.append(
            threading.Thread(
                target=receiver_loop_udp, args=(sock, stats, stop), daemon=True
            )
        )
    threads.append(
        threading.Thread(target=sender_loop, args=(sock, cfg, stats, stop), daemon=True)
    )

    for t in threads:
        t.start()

    try:
        if cfg.npckt > 0:
            while any(t.is_alive() for t in threads):
                time.sleep(0.2)
            stop.set()
        else:
            while not stop.is_set():
                time.sleep(0.2)
    except KeyboardInterrupt:
        print("\nStopping…")
    finally:
        stop.set()
        for t in threads:
            t.join(timeout=2)
        print(stats.summary())

#--------------------------------------------------------------------------------------------------
def run_server(cfg: Config) -> None:
    local_ip = get_local_ip()
    print("Type: Server")
    print(f"My IP address: {local_ip}")
    print(f"Protocol = {cfg.protocol.upper()}")
    print(f"Port = {cfg.port}", end="")

    if cfg.is_tcp:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("0.0.0.0", cfg.port))
            sock.listen(1)
        except OSError as exc:
            print(f" - bind FAILED ({exc})")
            sys.exit(1)
        print(" - bind success")
        print(f"Waiting for connection from IP addr = {cfg.ip_addr}  (Ctrl+C to exit)")

        sock.settimeout(1.0)
        while True:
            try:
                conn, addr = sock.accept()
            except socket.timeout:
                continue
            except KeyboardInterrupt:
                print("\nExit.")
                sock.close()
                return
            peer_ip, peer_port = addr[0], addr[1]
            if peer_ip != cfg.ip_addr:
                print(
                    f"Rejected: {peer_ip}:{peer_port} "
                    f"(expected {cfg.ip_addr})"
                )
                conn.close()
                continue
            print(f"Accepted connection from {peer_ip}:{peer_port}")
            apply_tcp_opts(conn)
            try:
                run_session(conn, cfg)
            finally:
                conn.close()
            if cfg.npckt > 0:
                print("Session finished.")
                return
            print(f"Waiting for next connection from IP addr = {cfg.ip_addr}")
    else:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.bind(("0.0.0.0", cfg.port))
        except OSError as exc:
            print(f" - bind FAILED ({exc})")
            sys.exit(1)
        print(" - bind success")
        print(f"Waiting for packets from IP addr = {cfg.ip_addr}  (Ctrl+C to exit)")

        sock.settimeout(1.0)
        peer: tuple[str, int] | None = None
        while peer is None:
            try:
                _data, addr = sock.recvfrom(65535)
            except socket.timeout:
                continue
            except KeyboardInterrupt:
                print("\nExit.")
                sock.close()
                return
            if addr[0] != cfg.ip_addr:
                print(f"Ignoring packet from {addr[0]}:{addr[1]} (expected {cfg.ip_addr})")
                continue
            peer = (addr[0], addr[1])
            print(f"First packet from {peer[0]}:{peer[1]}")

        sock.connect(peer)
        run_session(sock, cfg)
        sock.close()

#--------------------------------------------------------------------------------------------------
def run_client(cfg: Config) -> None:
    local_ip = get_local_ip()
    print("Type: Client")
    print(f"My IP address: {local_ip}")
    print(f"Protocol = {cfg.protocol.upper()}")
    print(f"Port = {cfg.port}")
    print(f"Connecting to server IP addr = {cfg.ip_addr}")

    if cfg.is_tcp:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(15)
        try:
            sock.connect((cfg.ip_addr, cfg.port))
        except OSError as exc:
            print(f"Connection error: {exc}")
            sys.exit(1)
        apply_tcp_opts(sock)
        sock.settimeout(None)
    else:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect((cfg.ip_addr, cfg.port))

    run_session(sock, cfg)
    sock.close()

#--------------------------------------------------------------------------------------------------
def main() -> None:
    conf_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_CONF
    try:
        cfg = load_config(conf_path)
    except (FileNotFoundError, ValueError) as exc:
        print(f"Config error: {exc}")
        sys.exit(1)

    if cfg.is_server:
        run_server(cfg)
    else:
        run_client(cfg)

#--------------------------------------------------------------------------------------------------
if __name__ == "__main__":
    main()
