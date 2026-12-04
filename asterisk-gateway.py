#!/usr/bin/env python3
"""Connect Android USB phones to the Asterisk AndroidUSB channel driver."""

import argparse
import asyncio
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import signal
import socket
import struct
import uuid

from usb_control import CURRENT_CALL_SCRIPT, DEVICE_SCRIPT, adb_environment
from sms_gateway import SmsError, companion_call, messaging, phone_events


FRAME = struct.Struct("<cH")
PCM_FRAME = 640  # 20 ms, mono signed 16-bit PCM at 16 kHz
MAX_PACKET = 4097
DEFAULT_JAR = Path(__file__).resolve().parent / ".build/PhoneBridge/android/helper/phonebridge-helper.jar"
HELPER = "dev.abin.phonebridge.Main"


class GatewayError(RuntimeError):
    pass


async def adb(target, *args, data=None, timeout=8):
    child = await asyncio.create_subprocess_exec(
        "adb", *target, *args, env=adb_environment(),
        stdin=asyncio.subprocess.PIPE if data is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        stdout, _ = await asyncio.wait_for(child.communicate(data), timeout)
    finally:
        if child.returncode is None:
            with suppress(ProcessLookupError):
                child.kill()
            await child.wait()
    if child.returncode:
        raise GatewayError(f"Android USB command failed ({args[0]}, exit {child.returncode}).")
    return stdout.strip()


async def phone_action(target, action):
    result = await adb(target, "shell", "-T", "sh", "-s", "--", action, data=DEVICE_SCRIPT.encode())
    return result.decode("ascii")


async def current_calls(target):
    response = await adb(target, "shell", "-T", "sh", "-s", data=CURRENT_CALL_SCRIPT.encode(), timeout=4)
    if not response.startswith(b"CALLS"):
        raise GatewayError("Android did not report its current Telecom calls.")
    return dict(re.findall(rb"^([A-Za-z0-9@_-]+) ([A-Z_]+)$", response, re.MULTILINE))


async def phone_frame(reader):
    kind, size = FRAME.unpack(await reader.readexactly(FRAME.size))
    return kind, await reader.readexactly(size)


@asynccontextmanager
async def phone_media(target, remote_jar):
    abstract = "clawcall_" + uuid.uuid4().hex
    child = await asyncio.create_subprocess_exec(
        "adb", *target, "shell", "-T", f"CLASSPATH={remote_jar}", "app_process", "/",
        HELPER, "serve", abstract, "60", "mute-mic",
        env=adb_environment(), stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    port = None
    writer = None
    try:
        line = await asyncio.wait_for(child.stdout.readline(), 8)
        if line.strip() != b"READY 1":
            raise GatewayError("The Android audio helper did not start.")
        port = int(await adb(target, "forward", "tcp:0", f"localabstract:{abstract}"))
        reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 3)
        if await asyncio.wait_for(phone_frame(reader), 3) != (b"H", b"PhoneBridge 1 16000 20"):
            raise GatewayError("Unexpected Android audio helper protocol.")
        yield reader, writer
    finally:
        if writer is not None:
            writer.close()
            with suppress(OSError, TimeoutError):
                await asyncio.wait_for(writer.wait_closed(), 1)
        if child.returncode is None:
            try:
                await asyncio.wait_for(child.wait(), 2)
            except TimeoutError:
                with suppress(ProcessLookupError):
                    child.kill()
                await child.wait()
        if port is not None:
            with suppress(GatewayError, OSError, TimeoutError):
                await adb(target, "forward", "--remove", f"tcp:{port}")


async def incoming_number(target):
    with suppress(GatewayError, OSError, SmsError, ValueError, TimeoutError):
        async with asyncio.timeout(1.5):
            # The Android broadcast can arrive after the telephony state changes.
            for _ in range(5):
                response = await companion_call(adb, target, "caller_id")
                number = response.get("number")
                if isinstance(number, str) and re.fullmatch(r"[+]?[0-9]{1,20}", number):
                    return number
                await asyncio.sleep(0.15)
    return ""


class InboundCall:
    def __init__(self, target, peer, phone, device="", caller_number=""):
        self.target = target
        self.device = device
        self.caller_number = caller_number
        self.peer = peer
        self.reader, self.writer = phone
        self.loop = asyncio.get_running_loop()
        self.live_audio = asyncio.Event()
        self.first_pcm = asyncio.Event()
        self.answer_requested = False
        self.answered_here = False
        self.answer_task = None
        self.bridged = False
        self.control_lock = asyncio.Lock()

    async def action(self, command):
        async with self.control_lock:
            return await phone_action(self.target, command)

    async def send_peer(self, packet):
        await asyncio.wait_for(self.loop.sock_sendall(self.peer, packet), 1)

    async def handle_asterisk(self):
        pending_audio = bytearray()
        while packet := await self.loop.sock_recv(self.peer, MAX_PACKET + 1):
            if packet == b"A" and not self.answer_requested:
                self.answer_requested = True
                self.answer_task = asyncio.create_task(self.action("answer"))
                if await asyncio.shield(self.answer_task) != "off-hook":
                    raise GatewayError("The phone did not confirm answer.")
                self.answered_here = True
                await asyncio.wait_for(self.live_audio.wait(), 2)
                await asyncio.wait_for(self.first_pcm.wait(), 2)
                await self.send_peer(b"K")
                self.bridged = True
                print(f"Android {self.device or 'USB'} call answered; bidirectional PCM bridge active.", flush=True)
            elif packet == b"X":
                if not self.answer_requested and await self.action("status") == "ringing":
                    await self.action("reject")
                return
            elif packet[:1] == b"U" and 3 <= len(packet) <= MAX_PACKET and len(packet) % 2:
                if self.bridged:
                    pending_audio.extend(packet[1:])
                    while len(pending_audio) >= PCM_FRAME:
                        self.writer.write(FRAME.pack(b"U", PCM_FRAME) + pending_audio[:PCM_FRAME])
                        del pending_audio[:PCM_FRAME]
                    await asyncio.wait_for(self.writer.drain(), 1)
            else:
                raise GatewayError("Unexpected Asterisk channel packet.")

    async def handle_phone(self):
        while True:
            kind, payload = await phone_frame(self.reader)
            if (kind, payload) == (b"C", b"1"):
                self.live_audio.set()
            elif (kind, payload) == (b"C", b"0"):
                return
            elif kind == b"E":
                raise GatewayError("Android reported a call audio failure.")
            elif kind == b"D" and len(payload) == PCM_FRAME:
                self.first_pcm.set()
                if self.bridged:
                    await self.send_peer(b"D" + payload)

    async def watch_call(self):
        while True:
            await asyncio.sleep(0.35)
            state = await self.action("status")
            if state not in {"ringing", "off-hook"} or (state == "off-hook" and not self.answer_requested):
                return

    async def run(self):
        device = self.device.encode("ascii")
        if self.caller_number:
            await self.send_peer(b"I" + device + b"\0" + self.caller_number.encode("ascii"))
        else:
            await self.send_peer(b"R" + device)
        tasks = {asyncio.create_task(method()) for method in (
            self.handle_asterisk, self.handle_phone, self.watch_call,
        )}
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if self.answer_task is not None and not self.answered_here:
                with suppress(GatewayError, OSError, TimeoutError):
                    self.answered_here = await self.answer_task == "off-hook"
            with suppress(OSError, TimeoutError):
                await self.send_peer(b"X")
            if self.answered_here and await self.action("status") == "off-hook":
                await self.action("hangup")


    async def run_outbound(self, number):
        if await self.action("status") != "idle" or await current_calls(self.target):
            await self.send_peer(b"B")
            return

        self.answer_requested = True
        owned_call = None

        async def place_call():
            result = await adb(self.target, "shell", "am", "start", "-W", "-a", "android.intent.action.CALL",
                               "-d", f"tel:{number}")
            if b"Status: ok" not in result:
                raise GatewayError("Android rejected the dial request.")

        async def dial():
            nonlocal owned_call
            await asyncio.shield(launch)
            deadline = self.loop.time() + 55
            announced = False
            while self.loop.time() < deadline or self.bridged:
                calls = await current_calls(self.target)
                if owned_call is None and len(calls) == 1:
                    call_id, state = next(iter(calls.items()))
                    if state in {b"CONNECTING", b"DIALING", b"ACTIVE"}:
                        owned_call = call_id
                if owned_call:
                    state = calls.get(owned_call)
                    if state in {None, b"DISCONNECTING", b"DISCONNECTED"}:
                        return
                    if not announced:
                        await self.send_peer(b"R")
                        announced = True
                    if state == b"ACTIVE" and not self.bridged:
                        await asyncio.wait_for(self.live_audio.wait(), 3)
                        await asyncio.wait_for(self.first_pcm.wait(), 3)
                        await self.send_peer(b"K")
                        self.bridged = True
                        print(f"Android {self.device or 'USB'} outbound call answered; PCM bridge active.", flush=True)
                await asyncio.sleep(0.35)
            raise GatewayError("The handset did not reach an answered outbound call.")

        async def finish():
            try:
                await launch
                calls = await current_calls(self.target)
                if owned_call in calls or (owned_call is None and len(calls) == 1
                        and next(iter(calls.values())) in {b"CONNECTING", b"DIALING", b"ACTIVE"}):
                    if await self.action("status") == "off-hook" and await self.action("hangup") == "idle":
                        print(f"Android {self.device or 'USB'} confirmed outbound hangup.", flush=True)
            except (GatewayError, OSError, TimeoutError) as error:
                print(f"Android {self.device or 'USB'} outbound cleanup failed: {error}", flush=True)

        launch = asyncio.create_task(place_call())
        tasks = {asyncio.create_task(method()) for method in (self.handle_asterisk, self.handle_phone, dial)}
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            cleanup = asyncio.create_task(finish())
            try:
                await asyncio.shield(cleanup)
            except asyncio.CancelledError:
                await cleanup
                raise
            with suppress(OSError, TimeoutError):
                await self.send_peer(b"X")


@dataclass
class PhoneEndpoint:
    target: list
    jar: str
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class OutboundCalls:
    def __init__(self):
        self.endpoints = {}
        self.loop = asyncio.get_running_loop()

    async def accept(self, listener):
        pending = set()
        try:
            while True:
                if len(pending) >= 16:
                    await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                peer, _ = await self.loop.sock_accept(listener)
                task = asyncio.create_task(self.handle(peer))
                pending.add(task)
                task.add_done_callback(pending.discard)
        finally:
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    async def handle(self, peer):
        with peer:
            peer.setblocking(False)
            try:
                request = await asyncio.wait_for(self.loop.sock_recv(peer, 56), 3)
                parts = re.fullmatch(rb"O(?:([A-Za-z0-9_-]{1,32})/)?([+]?[0-9]{1,20})", request)
                if not parts:
                    return
                device, number = ((parts[1] or b"").decode("ascii"), parts[2].decode("ascii"))
                endpoint = self.endpoints.get(device)
                if endpoint is None or endpoint.lock.locked():
                    await self.loop.sock_sendall(peer, b"F" if endpoint is None else b"B")
                    return
                async with endpoint.lock:
                    if await phone_action(endpoint.target, "status") != "idle":
                        await self.loop.sock_sendall(peer, b"B")
                        return
                    async with phone_media(endpoint.target, endpoint.jar) as media:
                        await InboundCall(endpoint.target, peer, media, device).run_outbound(number)
            except (GatewayError, OSError, TimeoutError, asyncio.IncompleteReadError):
                with suppress(OSError, TimeoutError):
                    await asyncio.wait_for(self.loop.sock_sendall(peer, b"F"), 1)


@asynccontextmanager
async def outbound_calls(command_socket):
    outbound = OutboundCalls()
    if not command_socket:
        yield outbound
        return
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
        listener.bind(command_socket)
        try:
            os.chmod(command_socket, 0o660)
            listener.listen(8)
            listener.setblocking(False)
            task = asyncio.create_task(outbound.accept(listener))
            try:
                yield outbound
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        finally:
            os.unlink(command_socket)


async def watch_inbound_calls(endpoint, socket_path, device, caller_id):
    target = endpoint.target
    announced = False
    while True:
        state = await phone_action(target, "status")
        if state == "idle":
            announced = False
        if state == "ringing" and not announced and not endpoint.lock.locked():
            announced = True
            try:
                async with endpoint.lock:
                    async with phone_media(target, endpoint.jar) as phone:
                        number = await incoming_number(target) if caller_id else ""
                        if await phone_action(target, "status") == "ringing":
                            with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as peer:
                                peer.setblocking(False)
                                await asyncio.wait_for(asyncio.get_running_loop().sock_connect(peer, socket_path), 2)
                                await InboundCall(target, peer, phone, device, number).run()
            except (GatewayError, OSError, TimeoutError, asyncio.IncompleteReadError) as error:
                print(f"Android {device or 'USB'} call bridge ended: {error}", flush=True)
        await asyncio.sleep(0.35)


async def default_target():
    try:
        serial = (await adb(["-d"], "get-serialno")).decode("ascii")
    except GatewayError:
        raise GatewayError("Connect exactly one Android phone by USB and authorize USB debugging.") from None
    if not serial or serial == "unknown":
        raise GatewayError("Connect and authorize one Android device by USB.")
    return ["-s", serial]


async def usb_target(serial):
    devices = (await adb([], "devices", "-l")).decode("ascii", errors="replace")
    matches = []
    for line in devices.splitlines():
        fields = line.split()
        if len(fields) >= 3 and fields[:2] == [serial, "device"] and any(
            field.startswith("usb:") for field in fields[2:]
        ):
            matches.append(fields[0])
    return ["-s", serial] if len(matches) == 1 else None


def helper_path():
    return "/data/local/tmp/clawcall_" + uuid.uuid4().hex + ".jar"


async def attached_phone(device, target, socket_path, jar, messages, remote_jar, caller_id, outbound):
    try:
        await adb(target, "push", str(jar), remote_jar, timeout=30)
        print(f"Android {device or 'USB'} ready; waiting for an incoming call.", flush=True)
        endpoint = PhoneEndpoint(target, remote_jar)
        outbound.endpoints[device] = endpoint
        async with phone_events(messages, device, target):
            await watch_inbound_calls(endpoint, socket_path, device, caller_id)
    finally:
        outbound.endpoints.pop(device, None)
        with suppress(GatewayError, OSError, TimeoutError):
            await adb(target, "shell", "rm", "-f", remote_jar)


async def named_phone(device, serial, socket_path, jar, messages, caller_id, outbound):
    waiting = False
    remote_jar = helper_path()
    while True:
        try:
            target = await usb_target(serial)
            if target is not None:
                waiting = False
                await attached_phone(device, target, socket_path, jar, messages, remote_jar, caller_id, outbound)
            elif not waiting:
                print(f"Android {device} waiting for its authorized USB device.", flush=True)
                waiting = True
        except (GatewayError, OSError, TimeoutError):
            if not waiting:
                print(f"Android {device} disconnected or unavailable; waiting for USB.", flush=True)
                waiting = True
        await asyncio.sleep(1)


async def server(socket_path, jar, sms_socket, devices, caller_id=False, outbound_socket=None):
    target = await default_target() if not devices else None
    async with (
        messaging(adb, devices or {"": None}, socket_path, sms_socket) as messages,
        outbound_calls(outbound_socket) as outbound,
    ):
        if target is not None:
            await attached_phone("", target, socket_path, jar, messages, helper_path(), caller_id, outbound)
            return
        async with asyncio.TaskGroup() as workers:
            for name, serial in devices.items():
                workers.create_task(named_phone(name, serial, socket_path, jar, messages, caller_id, outbound))


def load_devices(path):
    def unique_names(pairs):
        values = dict(pairs)
        if len(values) != len(pairs):
            raise GatewayError("Device names must be unique.")
        return values

    devices = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_names)
    if not isinstance(devices, dict) or not devices:
        raise GatewayError("The devices file must map each device name to a USB ADB serial.")
    for name, serial in devices.items():
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", name) or name == "lms":
            raise GatewayError("Use 1–32 ASCII letters, digits, underscores or hyphens for device names; lms is reserved.")
        if not isinstance(serial, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", serial):
            raise GatewayError(f"Device {name} must have a valid physical USB ADB serial.")
    if len(set(devices.values())) != len(devices):
        raise GatewayError("Each configured device must have a distinct ADB serial.")
    return devices


async def run_until_stopped(socket_path, jar, sms_socket, devices, caller_id=False, outbound_socket=None):
    loop = asyncio.get_running_loop()
    task = asyncio.create_task(server(socket_path, jar, sms_socket, devices, caller_id, outbound_socket))
    loop.add_signal_handler(signal.SIGTERM, task.cancel)
    try:
        await task
    except asyncio.CancelledError:
        pass
    finally:
        loop.remove_signal_handler(signal.SIGTERM)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", default="/run/asterisk/android-usb.sock")
    parser.add_argument("--helper-jar", type=Path, default=DEFAULT_JAR)
    parser.add_argument("--sms-socket", help="Enable SMS with a separate local socket for Asterisk send requests.")
    parser.add_argument("--devices", type=Path, help="JSON mapping device names to physical USB ADB serials.")
    parser.add_argument("--caller-id", action="store_true", help="Read allowed caller numbers from the Android companion.")
    parser.add_argument("--outbound-socket", help="Enable SIM dialing via an Asterisk command socket.")
    args = parser.parse_args()
    if not args.helper_jar.is_file():
        parser.exit(1, "Build the PhoneBridge helper or provide --helper-jar.\n")
    try:
        devices = load_devices(args.devices) if args.devices else None
        asyncio.run(run_until_stopped(args.socket, args.helper_jar.resolve(), args.sms_socket, devices, args.caller_id,
                                      args.outbound_socket))
    except KeyboardInterrupt:
        return
    except (GatewayError, OSError, ValueError, TimeoutError) as error:
        parser.exit(1, f"Android USB gateway: {error}\n")


if __name__ == "__main__":
    main()
