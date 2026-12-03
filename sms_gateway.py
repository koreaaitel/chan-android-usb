"""Bridge the Asterisk message technology to an authorized Android SMS companion."""

import asyncio
import base64
from contextlib import asynccontextmanager, suppress
import json
import os
import re
import socket


PROVIDER = "content://dev.clawcall.usbsms.bridge/access"
MAX_PACKET = 8192
MAX_BODY = 4000


class SmsError(Exception):
    pass


async def companion_call(adb, target, method, argument=None):
    command = ["shell", "content", "call", "--uri", PROVIDER, "--method", method]
    if argument is not None:
        command.extend(("--arg", str(argument)))
    response = await adb(target, *command, timeout=5)
    payload = re.fullmatch(rb"(?:Result: )?Bundle\[\{payload=([A-Za-z0-9_-]+)\}\]", response)
    if not payload:
        raise SmsError("Install and authorize the Android USB SMS companion.")
    encoded = payload[1]
    data = json.loads(base64.urlsafe_b64decode(encoded + b"=" * (-len(encoded) % 4)))
    if not isinstance(data, dict):
        raise SmsError("Invalid SMS companion response.")
    return data


class SmsGateway:
    def __init__(self, adb, devices, asterisk_socket):
        self.adb = adb
        self.devices = tuple(devices)
        self.targets = {}
        self.asterisk_socket = asterisk_socket
        self.loop = asyncio.get_running_loop()

    async def provider(self, target, method, argument=None):
        return await companion_call(self.adb, target, method, argument)

    async def accept_sends(self, listener):
        pending = set()
        try:
            while True:
                if len(pending) >= 16:
                    await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                peer, _ = await self.loop.sock_accept(listener)
                task = asyncio.create_task(self.send_one(peer))
                pending.add(task)
                task.add_done_callback(pending.discard)
        finally:
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    async def send_one(self, peer):
        with peer:
            peer.setblocking(False)
            accepted = False
            try:
                packet = await asyncio.wait_for(self.loop.sock_recv(peer, MAX_PACKET + 1), 1)
                if 0 < len(packet) <= MAX_PACKET:
                    accepted = await self.dispatch(packet)
            except (OSError, ValueError, TimeoutError, SmsError, RuntimeError):
                pass
            with suppress(OSError, TimeoutError):
                await asyncio.wait_for(self.loop.sock_sendall(peer, b"K" if accepted else b"X"), 1)

    async def dispatch(self, packet):
        request = json.loads(packet)
        if not isinstance(request, dict) or not isinstance(request.get("body"), str):
            return False
        device = request.get("device", "")
        if not isinstance(device, str) or not 0 < len(request["body"].encode("utf-8")) <= MAX_BODY:
            return False
        if not device:
            if len(self.devices) != 1:
                return False
            device = self.devices[0]
        target = self.targets.get(device)
        if target is None:
            return False
        encoded = base64.urlsafe_b64encode(packet).rstrip(b"=").decode("ascii")
        return (await self.provider(target, "send", encoded)).get("ok") is True

    async def push_event(self, packet):
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as peer:
            peer.setblocking(False)
            async with asyncio.timeout(2):
                await self.loop.sock_connect(peer, self.asterisk_socket)
                await self.loop.sock_sendall(peer, b"M" + packet)
                return await self.loop.sock_recv(peer, 1) == b"K"

    async def receive_events(self, device, target):
        errored = False
        while True:
            try:
                event = await self.provider(target, "peek")
                if event:
                    sequence = event.pop("seq")
                    event["device"] = device
                    packet = json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                    if len(packet) > MAX_PACKET or len(event["body"].encode("utf-8")) > MAX_BODY:
                        print(f"Android {device or 'USB'} SMS dropped a message exceeding the configured text limit.", flush=True)
                        await self.provider(target, "ack", sequence)
                    elif await self.push_event(packet):
                        await self.provider(target, "ack", sequence)
                    else:
                        raise SmsError("Asterisk did not accept the queued SMS event.")
                    errored = False
                    continue
                errored = False
            except (OSError, KeyError, ValueError, TimeoutError, SmsError, RuntimeError) as error:
                if not errored:
                    print(f"Android {device or 'USB'} SMS waiting: {error}", flush=True)
                errored = True
            await asyncio.sleep(1 if errored else 0.3)


@asynccontextmanager
async def phone_events(bridge, device, target):
    if bridge is None:
        yield
        return
    bridge.targets[device] = target
    task = asyncio.create_task(bridge.receive_events(device, target))
    try:
        yield
    finally:
        bridge.targets.pop(device, None)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@asynccontextmanager
async def messaging(adb, devices, asterisk_socket, command_socket):
    if not command_socket:
        yield
        return
    bridge = SmsGateway(adb, devices, asterisk_socket)
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
        listener.bind(command_socket)
        try:
            os.chmod(command_socket, 0o660)
            listener.listen(8)
            listener.setblocking(False)
            task = asyncio.create_task(bridge.accept_sends(listener))
            try:
                yield bridge
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        finally:
            os.unlink(command_socket)
