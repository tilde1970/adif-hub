#!/usr/bin/env python3
"""Listens on the ADIF Hub UDP feed port and prints incoming QSOs.

Usage:
    python tools/udp_monitor.py            # default port 2238
    python tools/udp_monitor.py 2238
    python tools/udp_monitor.py 0.0.0.0 2238
"""

import socket
import sys
from datetime import datetime

HOST = "0.0.0.0"
PORT = 2238

args = sys.argv[1:]
if len(args) == 1:
    PORT = int(args[0])
elif len(args) == 2:
    HOST, PORT = args[0], int(args[1])

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind((HOST, PORT))
print(f"Lausche auf UDP {HOST}:{PORT}  (Ctrl+C zum Beenden)\n")

count = 0
try:
    while True:
        data, addr = sock.recvfrom(65535)
        count += 1
        ts = datetime.now().strftime("%H:%M:%S")
        text = data.decode("utf-8", errors="replace").strip()
        print(f"[{ts}] #{count} von {addr[0]}:{addr[1]}")
        print(text)
        print("-" * 60)
except KeyboardInterrupt:
    print(f"\n{count} Pakete empfangen.")
finally:
    sock.close()
