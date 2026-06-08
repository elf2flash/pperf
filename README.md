# pperf

**pperf** is a lightweight TCP/UDP traffic generator (similar to iperf): run a server and a client, exchange packets with a configurable size and payload pattern, and view live TX/RX statistics.

No external dependencies — Python 3.10+ only.

## Features

- **TCP** and **UDP** modes
- **Full-duplex** traffic (send and receive at the same time)
- Configurable packet count, payload size, and data pattern
- Progress every 1000 packets (TX or RX) with throughput in Mbit/s
- Server accepts connections only from a configured peer IP

## Quick start

```bash
git clone <your-repo-url>
cd pperf
cp pperf.conf.example pperf.conf   # or edit pperf.conf manually
```

### 1. Server (VPS or host A)

Edit `pperf.conf`:

```ini
Type = Server
IP addr = 203.0.113.50      # client public IP (who is allowed to connect)
Protocol = TCP
Port = 5201
Npckt = 0
Data = counter
Size = 1400
```

Run:

```bash
python pperf.py
```

Expected output:

```
Type: Server
My IP address: 203.0.113.10
Protocol = TCP
Port = 5201 - bind success
Waiting for connection from IP addr = 203.0.113.50  (Ctrl+C to exit)
```

Open the port in the firewall (`5201/tcp` or `5201/udp`).

### 2. Client (host B)

Edit `pperf.conf`:

```ini
Type = Client
IP addr = 203.0.113.10       # server IP
Protocol = TCP
Port = 5201
Npckt = 0
Data = counter
Size = 1400
```

Run:

```bash
python pperf.py
```

Press **Ctrl+C** on either side to stop. A summary is printed at the end.

Optional custom config path:

```bash
python pperf.py /path/to/pperf.conf
```

## Configuration (`pperf.conf`)

| Parameter   | Values              | Description |
|------------|---------------------|-------------|
| `Type`     | `Server`, `Client`  | Role of this host |
| `IP addr`  | IPv4 address        | **Server:** allowed client IP. **Client:** server IP to connect to |
| `Protocol` | `TCP`, `UDP`        | Transport protocol |
| `Port`     | 1–65535             | UDP/TCP port |
| `Npckt`    | `0` or `N`          | `0` = send until Ctrl+C. `N` = this node stops **sending** after N packets (receive continues). Set **separately** on server and client |
| `Data`     | `counter`, `rand`   | `counter` = payload bytes `0, 1, 2, …` (wraps mod 256). `rand` = random bytes |
| `Size`     | number or `rand`    | Payload size in bytes. `rand` = random 64…1400 bytes |

Example `pperf.conf.example` is included in the repo. **Do not commit** a real `pperf.conf` with your VPS IP or client IP to a public repository — add `pperf.conf` to `.gitignore`.

## Protocol notes

- Each application packet: 8-byte header (`sequence`, `payload_length`) + payload.
- **TCP:** full-duplex; both sides send and receive in parallel.
- **UDP:** server waits for the first datagram from `IP addr`, then replies to that peer.
- **Server** rejects TCP connections from any IP other than `IP addr`.

## Example session output

```
Connection established.

[0.0s] TX: 1000 pkts, 1408000 B (704.00 Mbit/s) | RX: 0 pkts, 0 B (0.00 Mbit/s)
[0.6s] TX: 2000 pkts, 2816000 B (35.15 Mbit/s) | RX: 348 pkts, 489984 B (6.12 Mbit/s)
[1.1s] TX: 3000 pkts, 4224000 B (29.62 Mbit/s) | RX: 965 pkts, 1358720 B (9.53 Mbit/s)
[1.2s] TX: 3086 pkts, 4345088 B (29.66 Mbit/s) | RX: 1000 pkts, 1408000 B (9.61 Mbit/s)
[1.6s] TX: 4000 pkts, 5632000 B (27.73 Mbit/s) | RX: 1728 pkts, 2433024 B (11.98 Mbit/s)
[1.8s] TX: 4253 pkts, 5988224 B (27.37 Mbit/s) | RX: 2000 pkts, 2816000 B (12.87 Mbit/s)
[2.1s] TX: 5000 pkts, 7040000 B (26.70 Mbit/s) | RX: 2875 pkts, 4048000 B (15.36 Mbit/s)
[2.2s] TX: 5108 pkts, 7192064 B (26.69 Mbit/s) | RX: 3000 pkts, 4224000 B (15.67 Mbit/s)
[2.5s] TX: 5851 pkts, 8238208 B (26.04 Mbit/s) | RX: 4000 pkts, 5632000 B (17.80 Mbit/s)
[2.6s] TX: 6000 pkts, 8448000 B (26.05 Mbit/s) | RX: 4247 pkts, 5979776 B (18.44 Mbit/s)
[2.9s] TX: 6613 pkts, 9311104 B (25.49 Mbit/s) | RX: 5000 pkts, 7040000 B (19.27 Mbit/s)
...
Stopping…
Sent:     6899 pkts, 9713792 bytes (25.37 Mbit/s)
Received: 5277 pkts, 7430016 bytes (19.41 Mbit/s)
Time:     3.1 s
```

## Troubleshooting

| Issue | What to check |
|-------|----------------|
| Client cannot connect | Firewall on server, correct `Port`, routing/NAT |
| RX stops, TX continues | `Npckt` limit on the **other** side (send limit reached) |
| Server shows only TCP ACKs in Wireshark | Update to latest `pperf.py` (full-duplex fix) |
| Ctrl+C does not exit (Windows) | Wait ~1 s — server uses accept timeout for clean shutdown |

## License

MIT — see [LICENSE](LICENSE).
