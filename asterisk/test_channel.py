#!/usr/bin/env python3
"""Exercise AndroidUSB through a live Asterisk Echo dialplan and a simulated phone."""

import argparse
import asyncio
from contextlib import ExitStack
import importlib.util
from pathlib import Path
import socket
import struct
import sys
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SPEC = importlib.util.spec_from_file_location("gateway", ROOT / "asterisk-gateway.py")
gateway = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gateway)


class SimulatedPhone:
    def __init__(self):
        self.reader = asyncio.StreamReader()
        self.uplink = asyncio.Queue()
        self.state = "ringing"
        self.actions = []

    async def action(self, _, action):
        self.actions.append(action)
        if action == "answer":
            assert self.state == "ringing"
            self.state = "off-hook"
            self.feed(b"C", b"1")
            self.feed(b"D", bytes(gateway.PCM_FRAME))
        elif action == "hangup":
            assert self.state == "off-hook"
            self.end()
        return self.state

    def feed(self, kind, data):
        self.reader.feed_data(gateway.FRAME.pack(kind, len(data)) + data)

    def end(self):
        self.state = "idle"
        self.feed(b"C", b"0")

    def write(self, packet):
        assert gateway.FRAME.unpack_from(packet) == (b"U", gateway.PCM_FRAME)
        self.uplink.put_nowait(packet[gateway.FRAME.size:])

    async def drain(self):
        pass


async def asterisk_cli(args, command):
    p = await asyncio.create_subprocess_exec(
        args.asterisk, "-C", args.config, "-rx", command,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await asyncio.wait_for(p.communicate(), 3)
    assert p.returncode == 0, stderr.decode()
    return stdout.decode()


async def scenario(args, end_at_pbx):
    phone = SimulatedPhone()
    loop = asyncio.get_running_loop()
    with patch.object(gateway, "phone_action", phone.action), socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as peer:
        peer.setblocking(False)
        await loop.sock_connect(peer, args.socket)
        caller_number = "+15550101001" if end_at_pbx else ""
        bridge = gateway.InboundCall([], peer, (phone.reader, phone), caller_number=caller_number)
        task = asyncio.create_task(bridge.run())
        try:
            while not bridge.bridged:
                if task.done():
                    task.result()
                    raise AssertionError("Bridge closed before answer")
                await asyncio.sleep(0.02)
            pcm = struct.pack("<320h", *(sample - 160 for sample in range(320)))
            phone.feed(b"D", pcm)
            assert await asyncio.wait_for(phone.uplink.get(), 4) == pcm
            active = await asterisk_cli(args, "core show channels concise")
            channel = next(line.split("!", 1)[0] for line in active.splitlines() if line.startswith("AndroidUSB/"))
            detail = await asterisk_cli(args, f"core show channel {channel}")
            assert f"Caller ID: {caller_number or '(N/A)'}" in detail, detail
            if end_at_pbx:
                await asterisk_cli(args, f"channel request hangup {channel}")
            else:
                phone.end()
            await task
            assert phone.state == "idle"
            assert phone.actions.count("answer") == 1
            assert phone.actions.count("hangup") == int(end_at_pbx)
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)


async def two_simultaneous_calls(args):
    phones = {name: SimulatedPhone() for name in ("phone01", "phone02")}
    bridges = {}
    tasks = {}
    loop = asyncio.get_running_loop()

    async def action(target, command):
        return await phones[target].action(target, command)

    with patch.object(gateway, "phone_action", action), ExitStack() as sockets:
        try:
            for name, phone in phones.items():
                peer = sockets.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET))
                peer.setblocking(False)
                await loop.sock_connect(peer, args.socket)
                bridges[name] = gateway.InboundCall(name, peer, (phone.reader, phone), name)
                tasks[name] = asyncio.create_task(bridges[name].run())
            while not all(bridge.bridged for bridge in bridges.values()):
                for task in tasks.values():
                    if task.done():
                        task.result()
                        raise AssertionError("A concurrent channel closed before answer")
                await asyncio.sleep(0.02)

            active = await asterisk_cli(args, "core show channels concise")
            assert all(f"AndroidUSB/{name}!" in active for name in phones)
            expected = {"phone01": struct.pack("<320h", *range(320)),
                        "phone02": struct.pack("<320h", *range(1000, 1320))}
            for name, phone in phones.items():
                phone.feed(b"D", expected[name])
            for name, phone in phones.items():
                assert await phone.uplink.get() == expected[name]

            phones["phone01"].end()
            await tasks["phone01"]
            assert phones["phone02"].state == "off-hook" and not tasks["phone02"].done()
            phones["phone02"].feed(b"D", expected["phone02"])
            assert await phones["phone02"].uplink.get() == expected["phone02"]
            await asterisk_cli(args, "channel request hangup AndroidUSB/phone02")
            await tasks["phone02"]
            assert phones["phone02"].state == "idle"
        finally:
            for task in tasks.values():
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks.values(), return_exceptions=True)


async def test(args):
    await asyncio.wait_for(scenario(args, False), 10)
    await asyncio.wait_for(scenario(args, True), 10)
    print("Passed: inbound channel, caller ID, answer, bit-exact PCM echo, phone hangup and Asterisk hangup.")
    await asyncio.wait_for(two_simultaneous_calls(args), 10)
    print("Passed: separate AndroidUSB channels, concurrent bit-exact PCM, and independent hangup.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asterisk", default="asterisk")
    parser.add_argument("--config", required=True)
    parser.add_argument("--socket", required=True)
    asyncio.run(test(parser.parse_args()))
