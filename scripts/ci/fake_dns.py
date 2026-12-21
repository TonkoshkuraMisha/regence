"""
A one-file DNS server for scripts/ci/nginx_dns_failover.sh (task 39.109): it answers an A query for any name with the
IPv4 address written in the control file, or SERVFAIL while the file says "servfail". That is how Docker's DNS on the
production server answers for a container that is being replaced (the host resolver is systemd-resolved), and the case
nginx must get through quickly. Standard library only; it runs as root inside a throwaway container.
"""

import socket
import struct
import sys

CONTROL_FILE = sys.argv[1] if len(sys.argv) > 1 else "/ctl/mode"
DNS_PORT = 53
FLAGS_ANSWER = 0x8180     # a response, recursion desired and available, no error
FLAGS_SERVFAIL = 0x8182   # the same with RCODE 2, "server failure"
ANSWER_TTL_S = 1


def question_end(packet: bytes) -> int:
    """The offset just past the first question (its name, then QTYPE and QCLASS)."""
    offset = 12
    while packet[offset] != 0:
        offset += packet[offset] + 1
    return offset + 5


def reply(packet: bytes, mode: str) -> bytes:
    """The answer to one query: SERVFAIL, or one A record pointing at the question's name."""
    question = packet[12:question_end(packet)]
    if mode == "servfail":
        return packet[:2] + struct.pack(">HHHHH", FLAGS_SERVFAIL, 1, 0, 0, 0) + question
    record = b"\xc0\x0c" + struct.pack(">HHIH", 1, 1, ANSWER_TTL_S, 4) + socket.inet_aton(mode)
    return packet[:2] + struct.pack(">HHHHH", FLAGS_ANSWER, 1, 1, 0, 0) + question + record


def main() -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", DNS_PORT))
    while True:
        packet, client = sock.recvfrom(512)
        try:
            with open(CONTROL_FILE, encoding="ascii") as control:
                sock.sendto(reply(packet, control.read().strip()), client)
        except (OSError, IndexError, struct.error) as exc:
            # A malformed query or an unreadable control file must not stop the server: the check would fail falsely.
            print(f"fake_dns: no answer to a query from {client}: {exc!r}", file=sys.stderr, flush=True)


if __name__ == "__main__":
    main()
