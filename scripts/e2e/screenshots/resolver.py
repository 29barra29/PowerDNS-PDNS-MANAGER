"""Stellvertreter fuer die oeffentlichen Resolver in den Produktbildern (Dienst "resolvers" in compose.shots.yaml).

Die Umgebung hat kein Internet. Damit die Propagation-Pruefung trotzdem alle drei Gruppen zeigt, beantwortet dieses
Skript DNS-Anfragen an 1.1.1.1, 8.8.8.8 und 9.9.9.9. Es fragt dafuer ns1 und gibt dessen Antwort wie ein Resolver
weiter (AA geloescht, RA gesetzt, TTL etwas heruntergezaehlt). Die Adressen liegen nur auf der Loopback-Schnittstelle
im Namensraum des Beispiel-Backends.

Aufruf: resolver.py <upstream-ip> <ip> [<ip> ...]
"""
import asyncio
import fcntl
import socket
import struct
import sys

import dns.asyncquery
import dns.flags
import dns.message
import dns.rcode

SIOCSIFADDR, SIOCSIFNETMASK = 0x8916, 0x891C


def add_loopback_address(index: int, ip: str) -> None:
    """``ip/32`` als Alias ``lo:<index>`` setzen (das Image enthaelt kein ``ip``-Kommando)."""
    name = f"lo:{index}".encode()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        for request, value in ((SIOCSIFADDR, ip), (SIOCSIFNETMASK, "255.255.255.255")):
            addr = struct.pack("=H2x4s8x", socket.AF_INET, socket.inet_aton(value))  # sockaddr_in
            fcntl.ioctl(sock, request, struct.pack("16s16s", name, addr))


async def answer(wire: bytes, upstream: str, age: int) -> bytes:
    query = dns.message.from_wire(wire)
    forward = dns.message.make_query(query.question[0].name, query.question[0].rdtype)
    try:
        resp = await dns.asyncquery.tcp(forward, upstream, timeout=3)
    except Exception:  # noqa: BLE001 - jeder Fehler ist fuer den Fragenden ein SERVFAIL
        out = dns.message.make_response(query, recursion_available=True)
        out.set_rcode(dns.rcode.SERVFAIL)
        return out.to_wire()
    out = dns.message.make_response(query, recursion_available=True)
    out.set_rcode(resp.rcode())
    out.answer, out.authority = resp.answer, resp.authority
    for rrset in out.answer + out.authority:
        rrset.ttl = max(1, rrset.ttl - age)
    return out.to_wire()


class Udp(asyncio.DatagramProtocol):
    def __init__(self, upstream: str, age: int):
        self.upstream, self.age, self.tasks = upstream, age, set()

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        task = asyncio.ensure_future(self.reply(data, addr))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def reply(self, data, addr):
        self.transport.sendto(await answer(data, self.upstream, self.age), addr)


async def main(upstream: str, ips: list[str]) -> None:
    loop = asyncio.get_running_loop()
    for i, ip in enumerate(ips):
        add_loopback_address(i + 1, ip)
        age = 37 * (i + 1)

        async def tcp(reader, writer, age=age):
            try:
                size = struct.unpack("!H", await reader.readexactly(2))[0]
                out = await answer(await reader.readexactly(size), upstream, age)
                writer.write(struct.pack("!H", len(out)) + out)
                await writer.drain()
            except asyncio.IncompleteReadError:  # Verbindungstest des Healthchecks
                pass
            finally:
                writer.close()

        await loop.create_datagram_endpoint(lambda age=age: Udp(upstream, age), local_addr=(ip, 53))
        await asyncio.start_server(tcp, ip, 53)
    print("bereit:", ", ".join(ips), flush=True)
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2:]))
