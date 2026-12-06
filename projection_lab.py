import argparse
import http.client
import json
import select
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Lock, Thread
from urllib.parse import urlencode, urlsplit


ROOT = Path(__file__).resolve().parent


def exchange(origin, method, path, data=None, content_type="application/json"):
    address = urlsplit(origin)
    headers = {"Content-Type": content_type} if data is not None else {}
    connection = http.client.HTTPConnection(address.hostname, address.port, timeout=12)
    try:
        connection.request(method, path, body=data, headers=headers)
        with connection.getresponse() as response:
            return response.status, response.getheader("Content-Type", "application/json"), response.read()
    finally:
        connection.close()


def call(origin, method, path, *, payload=None, query=None, expect=200):
    if query is not None:
        path += "?" + urlencode(query)
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    status, _, body = exchange(origin, method, path, data)
    result = json.loads(body)
    if status != expect:
        raise AssertionError(f"{method} {path}: expected {expect}, got {status}: {result}")
    return result


class Node:
    def __init__(self, role, database, peer=None, policy=None):
        self.role = role
        self.database = database
        self.peer = peer
        self.policy = policy
        self.process = None
        self.url = None

    def start(self):
        if self.process is not None:
            raise RuntimeError("Node already started")
        argv = [sys.executable, "-B", "projection_host.py", self.role, "--port", "0",
                "--db", str(self.database)]
        if self.peer is not None:
            argv.extend(("--peer", self.peer))
        if self.policy is not None:
            argv.extend(("--policy", self.policy))
        self.process = subprocess.Popen(argv, cwd=ROOT, stdout=subprocess.PIPE)
        try:
            stdout = self.process.stdout
            if not select.select([stdout], [], [], 8)[0]:
                raise RuntimeError(f"{self.role} did not print its address")
            self.url = stdout.readline().decode("ascii").strip()
            address = urlsplit(self.url)
            if address.scheme != "http" or address.hostname != "127.0.0.1" or not address.port:
                raise RuntimeError(f"{self.role} did not start: {self.url!r}")
            ready = call(self.url, "GET", "/health")
            if ready["role"] != self.role or ready["status"] != "ready":
                raise AssertionError(ready)
        except BaseException:
            self.stop()
            raise
        return self

    def stop(self):
        process = self.process
        if process is None:
            return
        try:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        finally:
            process.stdout.close()
            self.url = None
            self.process = None

    def restart(self):
        self.stop()
        return self.start()

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()


@dataclass
class Gate:
    method: str
    path: str
    action: str
    entered: Event = field(default_factory=Event)
    release: Event = field(default_factory=Event)
    upstream_status: int | None = None


class Relay:
    def __init__(self, target):
        self.target = target
        self.lock = Lock()
        self.gate = None

    def arm(self, method, path, action):
        if action not in ("pause", "drop"):
            raise ValueError("Expected pause or drop")
        with self.lock:
            if self.gate is not None:
                raise RuntimeError("A relay gate is already armed")
            self.gate = Gate(method, path, action)
            return self.gate

    def take(self, method, path):
        with self.lock:
            gate = self.gate
            if gate is None or (gate.method, gate.path) != (method, urlsplit(path).path):
                return None
            self.gate = None
            return gate

    def __enter__(self):
        relay = self

        class Handler(BaseHTTPRequestHandler):
            def forward(self):
                length = int(self.headers.get("Content-Length", "0"))
                data = self.rfile.read(length) if length else None
                gate = relay.take(self.command, self.path)
                if gate is not None:
                    gate.entered.set()
                if gate is not None and gate.action == "pause" and not gate.release.wait(8):
                    self.respond(504, "application/json", b"{}")
                    return
                try:
                    status, content_type, body = exchange(relay.target, self.command, self.path, data,
                                                          self.headers.get("Content-Type", "application/json"))
                except (OSError, http.client.HTTPException):
                    self.respond(502, "application/json", b"{}")
                    return
                if gate is not None:
                    gate.upstream_status = status
                    if gate.action == "drop" and 200 <= status < 300:
                        self.close_connection = True
                        return
                self.respond(status, content_type, body)

            def respond(self, status, content_type, body):
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = forward
            do_POST = forward

            def log_message(self, format, *args):
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05})
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


def prepare(origin, session="tour"):
    slide = {"slide_id": "three-cells", "version": "v1", "observable": [[0, 0], [1, 0], [2, 0]],
             "bounds": {"min_x": 0, "max_x": 2, "min_y": 0, "max_y": 0}}
    lesson = {"session": session, "slide_id": "three-cells", "version": "v1", "origin": [0, 0],
              "route": [{"axis": "x", "start": [0, 0], "end": [2, 0]}]}
    call(origin, "POST", "/slides", payload=slide)
    manifest = call(origin, "POST", "/lessons", payload=lesson)["manifest"]
    call(origin, "POST", "/load", payload={"manifest": manifest})


def walk_out(origin, session, target=2):
    move = call(origin, "POST", "/moves",
                payload={"session": session, "request_id": "R", "axis": "x", "target": target})
    if move["status"] != "started":
        raise AssertionError(move)
    observations = []
    for _ in range(target):
        stepped = call(origin, "POST", "/step", payload={"session": session, "axis": "x"})
        observations.append(stepped["observation"])
    return observations


def reconcile_all(stage_url, screen_url, session):
    receipts = call(screen_url, "GET", "/projection/receipts", query={"session": session})["receipts"]
    for receipt in receipts:
        call(stage_url, "POST", "/projection/reconcile", payload={"session": session, "receipt": receipt})
    return receipts


def exercise():
    with tempfile.TemporaryDirectory(prefix="projection-") as directory:
        root = Path(directory)
        with Node("screen", root / "screen.sqlite3") as screen, Relay(screen.url) as link:
            with Node("stage", root / "stage.sqlite3", peer=link.url) as stage, Relay(stage.url) as stage_link:
                prepare(stage.url)
                call(link.url, "GET", "/view", query={"session": "tour"}, expect=404)
                request = {"session": "tour", "request_id": "R", "axis": "x", "target": 2}
                if call(stage.url, "POST", "/moves", payload=request)["status"] != "started":
                    raise AssertionError("The sample move did not start")
                step = {"session": "tour", "axis": "x"}
                gate = stage_link.arm("POST", "/step", "pause")
                with ThreadPoolExecutor(max_workers=1) as worker:
                    later = worker.submit(call, stage_link.url, "POST", "/step", payload=step)
                    try:
                        if not gate.entered.wait(5):
                            raise AssertionError("The step did not reach the relay")
                        current = call(stage.url, "GET", "/view", query={"session": "tour"})
                        if current["center"] != [0, 0]:
                            raise AssertionError(current)
                    finally:
                        gate.release.set()
                    first = later.result()
                if first["observation"]["sequence"] != 1:
                    raise AssertionError(first)
                gate = stage_link.arm("POST", "/step", "drop")
                try:
                    call(stage_link.url, "POST", "/step", payload=step)
                except http.client.RemoteDisconnected:
                    if gate.upstream_status != 200:
                        raise AssertionError("The relay did not receive a successful reply")
                else:
                    raise AssertionError("The relay delivered a reply that should have been lost")
                screen.restart()
                link.target = screen.url
                if call(link.url, "GET", "/health")["role"] != "screen":
                    raise AssertionError("The screen did not return on its relay")
                stage.restart()
                view = call(stage.url, "GET", "/view", query={"session": "tour"})
                signed = call(stage.url, "POST", "/close", payload={"session": "tour", "receipt_id": "tour-record"})
                walk = signed["record"]["walk"]
                expected = [{"sequence": i, "center": [i, 0], "request_id": "R", "axis": "x"} for i in (1, 2)]
                if view["center"] != [2, 0] or signed["status"] != "signed" or walk != expected:
                    raise AssertionError({"view": view, "signed": signed})
                readback = call(stage.url, "GET", "/records", query={"receipt_id": "tour-record"})
                if readback["record"] != signed["record"]:
                    raise AssertionError(readback)
                result = {"center": view["center"], "walk": walk, "record": readback["record"]["receipt_id"]}
                print(json.dumps(result, ensure_ascii=False))


def projection_exercise():
    """Permit-cutoff drill: hold, show, reconcile and sign over the two-node link."""
    with tempfile.TemporaryDirectory(prefix="projection-hold-") as directory:
        root = Path(directory)
        with Node("screen", root / "screen.sqlite3") as screen, Relay(screen.url) as link:
            with Node("stage", root / "stage.sqlite3", peer=link.url) as stage:
                prepare(stage.url)
                enabled = call(stage.url, "POST", "/projection", payload={"session": "tour"})
                if enabled["status"] != "enabled" or enabled["policy"] != "offer":
                    raise AssertionError(enabled)
                if [observation["sequence"] for observation in walk_out(stage.url, "tour")] != [1, 2]:
                    raise AssertionError("The stage did not walk 1, 2")
                hold = call(stage.url, "POST", "/projection/hold",
                            payload={"session": "tour", "request_id": "H1", "sequence": 1})
                if hold != {"status": "accepted", "request_id": "H1", "sequence": 1}:
                    raise AssertionError(hold)
                offer = call(stage.url, "POST", "/projection/offer",
                             payload={"session": "tour", "offer_id": "O1"})["offer"]
                if offer["through"] != 2 or offer["hold_sequence"] != 1:
                    raise AssertionError(offer)
                if call(link.url, "POST", "/projection/install",
                        payload={"session": "tour", "offer": offer})["status"] != "installed":
                    raise AssertionError("The handover was not installed")
                first = call(link.url, "POST", "/projection/show",
                             payload={"session": "tour", "show_id": "S1"})
                if first["receipt"]["sequence"] != 1 or first["receipt"]["center"] != [1, 0]:
                    raise AssertionError(first)
                gate = link.arm("POST", "/projection/show", "drop")
                try:
                    call(link.url, "POST", "/projection/show",
                         payload={"session": "tour", "show_id": "S2"})
                except http.client.RemoteDisconnected:
                    if gate.upstream_status != 200:
                        raise AssertionError("The relay did not receive a successful reply")
                else:
                    raise AssertionError("The relay delivered a reply that should have been lost")
                screen.restart()
                link.target = screen.url
                second = call(link.url, "POST", "/projection/show",
                              payload={"session": "tour", "show_id": "S2"})
                if second["receipt"]["sequence"] != 2:
                    raise AssertionError(second)
                receipts = call(link.url, "GET", "/projection/receipts",
                                query={"session": "tour"})["receipts"]
                if [receipt["sequence"] for receipt in receipts] != [1, 2]:
                    raise AssertionError(receipts)
                call(stage.url, "POST", "/projection/reconcile",
                     payload={"session": "tour", "receipt": receipts[1]})
                status = call(stage.url, "GET", "/projection", query={"session": "tour"})
                if not status["pending"] or status["verified_sequences"] != [2]:
                    raise AssertionError(status)
                closing = call(stage.url, "POST", "/close",
                               payload={"session": "tour", "receipt_id": "tour-record"}, expect=202)
                if closing["status"] != "closing_pending":
                    raise AssertionError(closing)
                call(stage.url, "POST", "/projection/reconcile",
                     payload={"session": "tour", "receipt": receipts[0]})
                signed = call(stage.url, "POST", "/close",
                              payload={"session": "tour", "receipt_id": "tour-record"})
                record = signed["record"]
                projection = record["projection"]
                if [observation["sequence"] for observation in record["walk"]] != [1, 2] \
                        or projection["hold_sequence"] != 1 \
                        or [receipt["sequence"] for receipt in projection["receipts"]] != [1, 2]:
                    raise AssertionError(record)
                status = call(stage.url, "GET", "/projection", query={"session": "tour"})
                if status["pending"] or status["hold"]["sequence"] != 1 \
                        or status["verified_sequences"] != [1, 2]:
                    raise AssertionError(status)
                stage.restart()
                readback = call(stage.url, "GET", "/records", query={"receipt_id": "tour-record"})
                if readback["record"] != record:
                    raise AssertionError(readback)

                prepare(stage.url, "plain")
                call(stage.url, "POST", "/projection", payload={"session": "plain"})
                walk_out(stage.url, "plain")
                offer = call(stage.url, "POST", "/projection/offer",
                             payload={"session": "plain", "offer_id": "OP"})["offer"]
                if offer["hold_sequence"] is not None:
                    raise AssertionError(offer)
                call(link.url, "POST", "/projection/install", payload={"session": "plain", "offer": offer})
                shown = call(link.url, "POST", "/projection/show",
                             payload={"session": "plain", "show_id": "SP"})
                if shown["receipt"]["sequence"] != 2:
                    raise AssertionError(shown)
                reconcile_all(stage.url, link.url, "plain")
                signed = call(stage.url, "POST", "/close",
                              payload={"session": "plain", "receipt_id": "plain-record"})
                if [receipt["sequence"] for receipt in signed["record"]["projection"]["receipts"]] != [2] \
                        or [observation["sequence"] for observation in signed["record"]["walk"]] != [1, 2]:
                    raise AssertionError(signed)

                prepare(stage.url, "revisit")
                call(stage.url, "POST", "/projection", payload={"session": "revisit"})
                walk_out(stage.url, "revisit")
                back = call(stage.url, "POST", "/moves",
                            payload={"session": "revisit", "request_id": "B", "axis": "x", "target": 1})
                if back["status"] != "started":
                    raise AssertionError(back)
                third = call(stage.url, "POST", "/step", payload={"session": "revisit", "axis": "x"})
                if third["observation"]["sequence"] != 3 or third["observation"]["center"] != [1, 0]:
                    raise AssertionError(third)
                call(stage.url, "POST", "/projection/hold",
                     payload={"session": "revisit", "request_id": "HR", "sequence": 1})
                offer = call(stage.url, "POST", "/projection/offer",
                             payload={"session": "revisit", "offer_id": "OR"})["offer"]
                if offer["through"] != 3 or offer["hold_sequence"] != 1:
                    raise AssertionError(offer)
                call(link.url, "POST", "/projection/install", payload={"session": "revisit", "offer": offer})
                first = call(link.url, "POST", "/projection/show",
                             payload={"session": "revisit", "show_id": "SR1"})
                if first["receipt"]["sequence"] != 1:
                    raise AssertionError(first)
                latest = call(link.url, "POST", "/projection/show",
                              payload={"session": "revisit", "show_id": "SR2"})
                if latest["receipt"]["sequence"] != 3:
                    raise AssertionError(latest)
                reconcile_all(stage.url, link.url, "revisit")
                signed = call(stage.url, "POST", "/close",
                              payload={"session": "revisit", "receipt_id": "revisit-record"})
                if [receipt["sequence"] for receipt in signed["record"]["projection"]["receipts"]] != [1, 3] \
                        or [observation["sequence"] for observation in signed["record"]["walk"]] != [1, 2, 3]:
                    raise AssertionError(signed)

                prepare(stage.url, "clash")
                call(stage.url, "POST", "/projection", payload={"session": "clash"})
                walk_out(stage.url, "clash")
                offer = call(stage.url, "POST", "/projection/offer",
                             payload={"session": "clash", "offer_id": "OC"})["offer"]
                call(link.url, "POST", "/projection/install", payload={"session": "clash", "offer": offer})
                conflict = call(stage.url, "POST", "/projection/hold",
                                payload={"session": "clash", "request_id": "HC", "sequence": 1},
                                expect=409)
                if conflict["error"] != "hold_conflict":
                    raise AssertionError(conflict)
                stage.stop()
                shown = call(link.url, "POST", "/projection/show",
                             payload={"session": "clash", "show_id": "SC"})
                if shown["receipt"]["sequence"] != 2:
                    raise AssertionError(shown)
                result = {
                    "tour": {"hold": 1, "shown": [1, 2]},
                    "plain": {"shown": [2]},
                    "revisit": {"shown": [1, 3]},
                    "clash": {"conflict": conflict["error"], "offline": 2},
                }
                print(json.dumps(result, ensure_ascii=False))


def show_policy_exercise():
    """Display-cutoff drill: an earlier designation redirects an offered pending frame."""
    with tempfile.TemporaryDirectory(prefix="projection-show-") as directory:
        root = Path(directory)
        with Node("screen", root / "screen.sqlite3") as screen, Relay(screen.url) as link:
            with Node("stage", root / "stage.sqlite3", peer=link.url, policy="show") as stage:
                prepare(stage.url)
                call(stage.url, "POST", "/projection", payload={"session": "tour"})
                walk_out(stage.url, "tour")
                offer = call(stage.url, "POST", "/projection/offer",
                             payload={"session": "tour", "offer_id": "O1"})["offer"]
                call(link.url, "POST", "/projection/install", payload={"session": "tour", "offer": offer})
                hold = call(stage.url, "POST", "/projection/hold",
                            payload={"session": "tour", "request_id": "H1", "sequence": 1})
                if hold["status"] != "accepted":
                    raise AssertionError(hold)
                redirect = call(stage.url, "POST", "/projection/offer",
                                payload={"session": "tour", "offer_id": "O2"})["offer"]
                if redirect["hold_sequence"] != 1:
                    raise AssertionError(redirect)
                call(link.url, "POST", "/projection/install",
                     payload={"session": "tour", "offer": redirect})
                first = call(link.url, "POST", "/projection/show",
                             payload={"session": "tour", "show_id": "S1"})
                if first["receipt"]["sequence"] != 1:
                    raise AssertionError(first)
                second = call(link.url, "POST", "/projection/show",
                              payload={"session": "tour", "show_id": "S2"})
                if second["receipt"]["sequence"] != 2:
                    raise AssertionError(second)
                reconcile_all(stage.url, link.url, "tour")
                signed = call(stage.url, "POST", "/close",
                              payload={"session": "tour", "receipt_id": "tour-record"})
                if [receipt["sequence"] for receipt in signed["record"]["projection"]["receipts"]] != [1, 2]:
                    raise AssertionError(signed)

                prepare(stage.url, "late")
                call(stage.url, "POST", "/projection", payload={"session": "late"})
                walk_out(stage.url, "late")
                offer = call(stage.url, "POST", "/projection/offer",
                             payload={"session": "late", "offer_id": "OL"})["offer"]
                call(link.url, "POST", "/projection/install", payload={"session": "late", "offer": offer})
                shown = call(link.url, "POST", "/projection/show",
                             payload={"session": "late", "show_id": "SL"})
                if shown["receipt"]["sequence"] != 2:
                    raise AssertionError(shown)
                conflict = call(stage.url, "POST", "/projection/hold",
                                payload={"session": "late", "request_id": "HL", "sequence": 1},
                                expect=409)
                if conflict["error"] != "hold_conflict":
                    raise AssertionError(conflict)
                result = {"tour": {"redirect": 1, "shown": [1, 2]}, "late": {"conflict": conflict["error"]}}
                print(json.dumps(result, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description="Exercise the two-node loopback fixture")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.verify:
        normal = subprocess.run([sys.executable, "-B", "check_project.py"], cwd=ROOT)
        if normal.returncode:
            return normal.returncode
    exercise()
    projection_exercise()
    show_policy_exercise()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
