"""Runs the plugin against exDesktop's real SDK with a fake client and a fake seenbook server.

Usage: <exDesktop>/python/python.exe -B tests/run.py <exDesktop>/python/extera
"""

import importlib.util
import json
import sys
import tempfile
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.machinery import SourceFileLoader
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent / "staubsauger.plugin"
sys.path.insert(0, sys.argv[1])

OWN = 1000
PEERS = {
    OWN: {"type": "user", "bare_id": "1000", "name": "Me", "self": True},
    42: {"type": "user", "bare_id": "42", "access_hash": "7", "name": "Ada Lovelace", "username": "ada",
         "phone": "491701234567", "about": "Math", "contact": True},
    43: {"type": "user", "bare_id": "43", "name": ""},
    44: {"type": "user", "bare_id": "44", "name": "Deleted Account", "deleted": True},
    -5: {"type": "chat", "bare_id": "5", "name": "Small group"},
    -1234567890: {"type": "channel", "bare_id": "1234567890", "name": "Big group", "megagroup": True},
}

extera = types.ModuleType("_extera")
extera.peer_info = lambda ident: json.dumps(PEERS.get(ident, {}))  # the client answers {} for a peer it does not know
extera.self_id = lambda: OWN
extera.get_selected_account = lambda: 0
extera.__getattr__ = lambda name: (lambda *args: None)
sys.modules["_extera"] = extera

import extera_host  # noqa: E402
import file_utils  # noqa: E402
import plugin_guard  # noqa: E402

host_dir = Path(tempfile.mkdtemp())
extera_host._init({"plugins": str(host_dir / "plugins"), "settings": str(host_dir / "settings"), "client_version": "7.5.4.1",
                   "lang": "en", "unknown_sources": True, "sandbox_off": True})

received, statuses, commands = [], [], []


class Server(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert self.headers["Authorization"] == "Bearer secret"
        status = statuses.pop(0) if statuses else 200
        if any(e["account"].get("username") == "poison" for e in body["events"]):
            status = 400
        if status == 200:
            received.append(body)
        data = json.dumps({"accepted": len(body["events"]), "duplicates": 0, "rejected": []}).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        for command in commands:
            self.wfile.write(f": ping\n\nevent: command\ndata: {json.dumps(command)}\n\n".encode())
        self.wfile.flush()
        time.sleep(3)


server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
threading.Thread(target=server.serve_forever, daemon=True).start()

loader = SourceFileLoader("staubsauger_exd", str(PLUGIN))
spec = importlib.util.spec_from_loader("staubsauger_exd", loader)
m = importlib.util.module_from_spec(spec)
loader.exec_module(m)
data_dir = tempfile.mkdtemp()
file_utils.get_plugin_dir = lambda plugin_id=None: data_dir
SETTINGS = {"server": f"http://127.0.0.1:{server.server_port}/", "token": "secret"}


def plugin(**changes):
    p = m.StaubsaugerPlugin()
    values = {**SETTINGS, **changes}
    p.get_setting = lambda key, default=None: values.get(key, default)
    p.log = lambda *args, **kwargs: None
    p.add_hook = lambda *args, **kwargs: None
    p.hook_all_methods = lambda *args, **kwargs: []
    p._path = str(Path(data_dir) / "queue.json")
    return p


def message(**changes):
    return {"id": 9, "date": 1700000000, "dialog_id": -1234567890, "peer_type": "channel", "sender_id": 42,
            "sender_type": "user", "out": False, "post": False, "text": "very private words", **changes}


def feed(p, **changes):
    p.on_update_hook("updateNewMessage", 0, message(**changes))
    return [event for _, event in p._events]


def drain(p):
    while p._send_next():
        pass


def test_group_message():
    [event] = feed(plugin())
    assert event == {
        "id": "m:-1001234567890:9", "type": "account_seen", "at": 1700000000000, "occurrenceId": "-1001234567890:9",
        "account": {"id": "42", "bot": False, "displayName": "Ada Lovelace", "username": "ada"},
        "context": {"type": "group", "id": "-1001234567890", "name": "Big group"}}, event


def test_nothing_private_leaves():
    text = json.dumps(feed(plugin()))
    assert "private words" not in text and "4917" not in text


def test_other_chats():
    [event] = feed(plugin(), dialog_id=-5, peer_type="chat")
    assert event["context"] == {"type": "group", "id": "-5", "name": "Small group"}
    [event] = feed(plugin(), dialog_id=42, peer_type="user")
    assert event["context"] == {"type": "dm", "id": "42", "name": "Ada Lovelace"}


def test_skipped():
    for changes in ({"out": True, "sender_id": OWN}, {"post": True}, {"sender_id": -1234567890}, {"sender_id": 43},
                    {"dialog_id": -777}, {"sender_id": OWN}, {"sender_id": 999}, {"sender_id": 44}):
        assert not feed(plugin(), **changes), changes
    assert not feed(plugin(groups=False)) and not feed(plugin(direct=False), dialog_id=42, peer_type="user")
    assert not feed(plugin(token="")) and not feed(plugin(server="http://example.com"))


def test_server_address():
    assert m.valid_server("https://seenbook.example") and m.valid_server("http://[::1]:8787")
    assert not m.valid_server("http://10.0.0.5:8787") and not m.valid_server("seenbook.example")
    assert not m.valid_server("http://[::1"), "a mistyped address must not raise in the threads that read it"
    assert not feed(plugin(server="http://[::1"))


def test_other_own_account():
    p = plugin()
    feed(p, out=True, sender_id=42)
    assert not feed(p), "an account that sent messages here is the owner's own"


def test_profile():
    p = plugin()
    p._queue_profile(42)
    [[observer, event]] = p._events
    assert observer == OWN and event["sighting"] is False
    assert event["account"]["bio"] == "Math" and event["account"]["relationship"] == "friend"


def test_send_and_retry():
    received.clear()
    p = plugin()
    feed(p)
    statuses.append(503)
    try:
        drain(p)
        raise AssertionError("503 must raise")
    except m.requests.HTTPError:
        assert len(p._events) == 1
    drain(p)
    assert not p._events and received[0]["observer"] == {"accountId": "1000"} and received[0]["v"] == 1


def test_poison_is_isolated():
    received.clear()
    p = plugin()
    for i in range(7):
        feed(p, id=i)
    p._events[3][1]["account"]["username"] = "poison"
    drain(p)
    assert not p._events and p._dropped == 1 and p._sent == 6


def test_sandbox_block_is_isolated():
    p = plugin()
    feed(p)

    def blocked(*args):
        raise PermissionError("exDesktop sandbox: sending protected data is blocked")
    p._post = blocked
    drain(p)
    assert not p._events and p._dropped == 1


def test_refused_connection_drops_nothing():
    p = plugin()
    for i in range(3):
        feed(p, id=i)

    def refused(*args):
        raise PermissionError("exDesktop sandbox: Internet access is not allowed for this plugin")
    p._post = refused
    try:
        drain(p)
        raise AssertionError("a refused connection must raise so the sender waits")
    except PermissionError:
        assert len(p._events) == 3 and p._dropped == 0 and p._batch_size == m.MAX_BATCH


def test_saving_takes_turns():
    p = plugin()
    feed(p)
    real_dump, writers, most = m.json.dump, [], []

    def slow_dump(*args):
        writers.append(1)
        most.append(len(writers))
        time.sleep(0.2)
        real_dump(*args)
        writers.pop()
    m.json.dump = slow_dump
    try:
        first = threading.Thread(target=p._persist)
        first.start()
        time.sleep(0.05)
        feed(p, id=10)
        p._persist()
        first.join()
    finally:
        m.json.dump = real_dump
    assert most == [1, 1], most
    again = plugin()
    again._restore()
    assert len(again._events) == 2
    Path(p._path).unlink()


def test_observers_do_not_mix():
    received.clear()
    p = plugin()
    feed(p)
    p._enqueue(2000, {"type": "account_seen", "account": {"id": "1"}})
    drain(p)
    assert [b["observer"]["accountId"] for b in received] == ["1000", "2000"]


def test_queue_survives_restart():
    p = plugin()
    feed(p)
    p._persist()
    again = plugin()
    again._restore()
    assert list(again._events) == list(p._events)
    Path(p._path).unlink()


def test_gate():
    gate = m.LookupGate()

    def command(ident, user, platform="telegram"):
        return {"type": "lookup_account", "id": ident, "account": {"platform": platform, "id": user}}
    assert gate.admit(command("a", "42"), 0) == 42
    assert gate.admit(command("a", "44"), 0) is None and gate.admit(command("b", "42"), 5) is None
    assert gate.admit(command("c", "42"), 700) == 42 and gate.admit(command("d", "5", "discord"), 0) is None
    assert sum(gate.admit(command(f"x{i}", str(i + 100)), 800) is not None for i in range(300)) == 118


def user_full(**changes):
    """An answer to users.getFullUser that went through the SDK's own reader, like a real one."""
    import tl_runtime
    tl = m.TLRPC
    user = tl.TL_user(**{"id": 42, "access_hash": 7, "first_name": "Ada", "last_name": "Lovelace", "username": "ada",
                         "phone": "491701234567", "status": tl.TL_userStatusRecently(), **changes})
    full = tl.TL_userFull(id=42, settings=tl.TL_peerSettings(), notify_settings=tl.TL_peerNotifySettings())
    answer = tl.TL_users_userFull(full_user=full, chats=[], users=[user])
    return tl_runtime.deserialize(tl_runtime.serialize(answer), "users.UserFull")


def test_lookup_avatar():
    tl = m.TLRPC
    answer = user_full()
    event = m.lookup_event(answer.users[0], answer.full_user, 5)
    assert event["account"]["avatar"] is None and event["account"]["bio"] is None, "no photo arrives as no photo field"
    assert "4917" not in json.dumps(event)
    answer = user_full(photo=tl.TL_userProfilePhoto(photo_id=1, dc_id=4))
    assert "avatar" not in m.lookup_event(answer.users[0], answer.full_user, 5)["account"]


def test_whole_run():
    """Load, receive a lookup over the stream, answer it, unload."""
    import tl_runtime
    received.clear()
    commands[:] = [{"type": "lookup_account", "id": "cmd", "account": {"platform": "telegram", "id": "42"}}]
    requests_made = []

    def send(request, callback, account=None):
        requests_made.append(request)
        assert tl_runtime.serialize(request)[:4] == bytes.fromhex("18590fb6")
        callback(user_full(), None)
    m.send_request = send
    p = plugin()
    p.on_plugin_load()
    deadline = time.time() + 15
    while time.time() < deadline and not received:
        time.sleep(0.1)
    p.on_plugin_unload()
    assert len(requests_made) == 1
    details = received[0]["events"][0]["account"]
    assert details["bio"] is None and details["avatar"] is None and details["status"] == "recently", details
    time.sleep(1.5)
    assert not [t for t in threading.enumerate() if t.name == "staubsauger"], "threads must end on unload"


def test_flood_wait():
    p = plugin()
    m.send_request = lambda request, callback, account=None: callback(None, types.SimpleNamespace(text="FLOOD_WAIT_33"))
    assert p._look_up(42) == 33 and p._look_up(43) == 0


def test_settings_page():
    assert len(plugin().create_settings()) == 10


def test_plugin_guard():
    result = plugin_guard.scan(str(PLUGIN))
    print("   guard findings:", result["findings"], "endpoints:", result["endpoints"], "decoded:", result["decoded"])
    assert not [f for f in result["findings"] if f["level"] in ("CRITICAL", "HIGH", "MEDIUM")]


def test_real_install():
    """exDesktop's own installer and loader accept the plugin and build its settings page."""
    info = extera_host._install({"path": str(PLUGIN)})
    record = extera_host._records["staubsauger_exd"]
    assert record.instance is not None, info
    print("   ", {k: info.get(k) for k in ("id", "enabled", "error", "loaded")})
    assert len(record.instance.create_settings()) == 10 and not info.get("error")
    extera_host._event({"type": "update", "name": "updateNewMessage", "account": 0, "update": message()})
    assert not record.instance._events, "nothing is collected before it is set up"
    extera_host.set_setting(record.id, "server", SETTINGS["server"])
    extera_host.set_setting(record.id, "token", SETTINGS["token"])
    extera_host._event({"type": "update", "name": "updateNewMessage", "account": 0, "update": message()})
    assert len(record.instance._events) == 1
    m_real = sys.modules["staubsauger_exd"]
    m_real.PROFILE_DELAY = 0.1
    extera_host._event({"type": "screen", "screen": "profile", "dialog_id": 42, "view_id": 1})
    time.sleep(1)
    kinds = [event["id"].split(":")[0] for _, event in record.instance._events]
    assert kinds == ["m", "l"], kinds
    extera_host._deactivate(record)


def test_metadata():
    meta = extera_host.read_metadata(str(PLUGIN))
    record = extera_host.Record(str(PLUGIN), meta)
    extera_host.is_trusted_file = lambda path: True
    assert extera_host._blocked_reason(record) is None, extera_host._blocked_reason(record)
    print("   ", {k: meta[k] for k in ("id", "version", "desktop", "desktop_min_version")})


failed = 0
for name, test in [(n, t) for n, t in list(globals().items()) if n.startswith("test_")]:
    try:
        test()
        print("ok  ", name)
    except Exception as e:
        failed += 1
        import traceback
        print("FAIL", name, type(e).__name__, e)
        traceback.print_exc(limit=-3)
print("failed:", failed)
sys.exit(bool(failed))
