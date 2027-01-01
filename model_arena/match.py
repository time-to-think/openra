"""Serve two local policy connections for a single scripted match."""

import asyncio
from contextlib import AsyncExitStack, suppress
import json
import os

from .engine import STANDARD, TOKENPLAY, engine_arguments


MAX_FRAME_BYTES = 8 * 1024 * 1024
MAX_ACTION_BYTES = 65536
CONNECT_TIMEOUT = 60
FRAME_TIMEOUT = 30
SHUTDOWN_TIMEOUT = 5
OUTCOMES = {"won": "win", "lost": "loss", "undecided": "draw"}


async def read_frame(reader, slot, last_tick, limits=STANDARD):
    line = await asyncio.wait_for(reader.readline(), FRAME_TIMEOUT)
    if not line.endswith(b"\n"):
        raise ValueError("policy connection closed before a complete frame")
    frame = json.loads(line)
    if (not isinstance(frame, dict) or frame.get("slot") != slot
            or type(frame.get("version")) is not int or frame["version"] != 1
            or type(frame.get("episode")) is not int or frame["episode"] != 1
            or type(frame.get("tick")) is not int or not last_tick <= frame["tick"] <= limits.ticks
            or frame.get("kind") not in ("observation", "end")):
        raise ValueError("invalid policy frame header")
    if frame["kind"] == "observation" and (frame["tick"] != last_tick + limits.interval):
        raise ValueError("invalid observation cadence")
    return frame


async def serve(slot, controller, peer, limits=STANDARD):
    try:
        reader, writer = await asyncio.wait_for(asyncio.shield(peer), CONNECT_TIMEOUT)
        last_tick = 0
        while True:
            frame = await read_frame(reader, slot, last_tick, limits)
            if frame["kind"] == "end":
                return frame
            last_tick = frame["tick"]
            orders = controller.orders(frame)
            if not isinstance(orders, list) or len(orders) > limits.orders:
                raise ValueError("invalid policy order count")
            packet = json.dumps({
                "kind": "action", "version": 1, "episode": 1,
                "tick": last_tick, "orders": orders,
            }, allow_nan=False, separators=(",", ":")).encode("utf-8")
            if len(packet) > MAX_ACTION_BYTES:
                raise ValueError("policy action exceeds the engine's byte limit")
            writer.write(packet + b"\n")
            await asyncio.wait_for(writer.drain(), FRAME_TIMEOUT)
    except asyncio.TimeoutError as exc:
        raise ValueError(f"{slot} policy connection timed out") from exc
    except Exception as exc:
        raise ValueError(f"{slot} policy failed: {exc}") from exc


async def listen(stack):
    peer = asyncio.get_running_loop().create_future()

    def accept(reader, writer):
        if peer.done():
            writer.close()
        else:
            peer.set_result((reader, writer))
        server.close()

    server = await asyncio.start_server(accept, "127.0.0.1", 0, limit=MAX_FRAME_BYTES)
    port = server.sockets[0].getsockname()[1]

    async def close():
        server.close()
        if peer.done():
            _, writer = peer.result()
            writer.close()
            with suppress(OSError, asyncio.TimeoutError):
                await asyncio.wait_for(writer.wait_closed(), SHUTDOWN_TIMEOUT)
        await server.wait_closed()

    stack.push_async_callback(close)
    return port, peer


def check_result(result, frames, map_uid, seed, limits=STANDARD):
    if result.get("error") or result.get("endReason") == "error":
        raise ValueError(f"OpenRA reported a match failure: {result.get('error', 'unknown error')}")
    if result.get("map") != map_uid or result.get("seed") != seed:
        raise ValueError("OpenRA result does not match the requested map and seed")
    reason = result.get("endReason")
    ticks = result.get("worldTicks")
    if (type(ticks) is not int or not 0 <= ticks <= limits.ticks
            or reason not in ("gameover", "timeout") or (reason == "timeout" and ticks != limits.ticks)):
        raise ValueError("OpenRA returned an invalid match end")
    players = result["players"]
    if len(players) != len(frames) or {player["slot"] for player in players} != frames.keys():
        raise ValueError("OpenRA result must contain the active policy slots")
    for player in players:
        end = frames[player["slot"]]
        if (player["botType"] != "external" or end.get("reason") != reason or end["tick"] != ticks
                or OUTCOMES.get(player["outcome"], "invalid") != end.get("outcome")):
            raise ValueError(f"OpenRA result disagrees with the policy end for {player['slot']}")
    return result


def policy_environment(parent, tokens, *, blind=False):
    env = {key: value for key, value in parent.items()
           if not key.upper().startswith("OPENRA_POLICY_")}
    env.update(OPENRA_POLICY_INTERVAL=str((TOKENPLAY if tokens else STANDARD).interval), OPENRA_POLICY_TIMEOUT_MS="5000")
    if tokens:
        env["OPENRA_POLICY_TOKENS"] = "1"
    if blind:
        if not tokens:
            raise ValueError("Blind duels require the token profile")
        env["OPENRA_POLICY_BLIND"] = "1"
    return env


async def play(engine, scratch, map_uid, seed, headless, controllers, *, tokens=False, blind=False):
    result_path = scratch / "result.json"
    log_path = scratch / "engine.log"
    result_path.unlink(missing_ok=True)
    limits = TOKENPLAY if tokens else STANDARD
    env = policy_environment(os.environ, tokens, blind=blind)
    async with AsyncExitStack() as stack:
        peers = {}
        for slot in controllers:
            port, peers[slot] = await listen(stack)
            env[f"OPENRA_POLICY_PORT_{slot}"] = str(port)
        with log_path.open("wb") as log:
            process = await asyncio.create_subprocess_exec(
                *engine_arguments(engine, scratch, result_path, map_uid, seed, headless, slots=controllers, limits=limits),
                cwd=engine, env=env, stdout=log, stderr=asyncio.subprocess.STDOUT,
            )
        workers = {slot: asyncio.create_task(serve(slot, controllers[slot], peers[slot], limits)) for slot in controllers}
        exited = asyncio.create_task(process.wait())
        tasks = [exited, *workers.values()]
        try:
            pending = set(tasks)
            loop = asyncio.get_running_loop()
            deadline = loop.time() + limits.timeout_seconds
            while exited in pending:
                done, pending = await asyncio.wait(
                    pending, timeout=deadline - loop.time(), return_when=asyncio.FIRST_COMPLETED)
                if not done:
                    raise ValueError("OpenRA timed out")
                if exited not in done:
                    for task in done:
                        task.result()
            if not result_path.is_file():
                raise ValueError(f"OpenRA exited with status {process.returncode} before writing a result")
            result = json.loads(result_path.read_bytes())
            if result.get("endReason") == "error":
                raise ValueError(f"OpenRA reported a match failure: {result.get('error', 'unknown error')}")
            if process.returncode:
                raise ValueError(f"OpenRA exited with status {process.returncode}")
            try:
                await asyncio.wait_for(asyncio.gather(*workers.values()), SHUTDOWN_TIMEOUT)
            except asyncio.TimeoutError as exc:
                raise ValueError("OpenRA exited without all policy end frames") from exc
            frames = {slot: worker.result() for slot, worker in workers.items()}
            return check_result(result, frames, map_uid, seed, limits)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            with log_path.open("rb") as log:
                log.seek(max(0, log_path.stat().st_size - 4096))
                details = log.read().decode("utf-8", errors="replace").strip()
            raise ValueError(f"{exc}\n{details}" if details else str(exc)) from exc
        finally:
            for task in tasks:
                task.cancel()
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), SHUTDOWN_TIMEOUT)
                except asyncio.TimeoutError:
                    with suppress(ProcessLookupError):
                        process.kill()
                    await process.wait()
            await asyncio.gather(*tasks, return_exceptions=True)
