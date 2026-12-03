import ast
import json
import os
import pathlib
import socket
import struct
import tempfile
import threading
import time
import unittest
from unittest import mock

from prag_game import football
from prag_game.net import join as join_mod
from prag_game.net import protocol as proto

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _socketpair_loopback(timeout: float = 5.0) -> tuple[socket.socket, socket.socket]:
    """Create a connected TCP socket pair over 127.0.0.1 using an ephemeral port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]

        client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        client.settimeout(timeout)
        client.connect(("127.0.0.1", port))
        server_conn, _ = srv.accept()
        server_conn.settimeout(timeout)
        return server_conn, client


class MultiplayerProtocolTests(unittest.TestCase):
    def test_no_pickle_imports_in_networking_modules(self):
        target_files = [
            "src/prag_game/football.py",
            "src/prag_game/net/host.py",
            "src/prag_game/net/join.py",
            "src/prag_game/net/protocol.py",
        ]
        for rel_path in target_files:
            with self.subTest(file=rel_path):
                source = (ROOT / rel_path).read_text(encoding="utf-8")
                tree = ast.parse(source, filename=rel_path)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            self.assertNotEqual(
                                alias.name.split(".")[0],
                                "pickle",
                                f"Forbidden pickle import in {rel_path}",
                            )
                    elif isinstance(node, ast.ImportFrom):
                        mod = (node.module or "").split(".")[0]
                        self.assertNotEqual(
                            mod,
                            "pickle",
                            f"Forbidden from-pickle import in {rel_path}",
                        )

    def test_length_prefixed_json_roundtrip_and_envelopes(self):
        srv, cli = _socketpair_loopback()
        try:
            messages = [
                ("handshake", {"pin": "4242", "ok": True}),
                ("state", {"player": {"name": "Atlético München ⚽", "age": 18}}),
                ("chat", {"text": "Good match! 🏆"}),
                ("continue", {"ready": True}),
                ("quit", {"reason": "done"}),
            ]
            for msg_type, payload in messages:
                proto.send_message(cli, msg_type, payload)
                recv_type, recv_payload = proto.recv_message(srv, expected_types=(msg_type,))
                self.assertEqual(recv_type, msg_type)
                self.assertEqual(recv_payload, payload)
        finally:
            srv.close()
            cli.close()

    def test_oversized_frame_rejected_outbound_and_inbound(self):
        srv, cli = _socketpair_loopback()
        try:
            huge_payload = {"blob": "A" * (proto.MAX_FRAME_BYTES + 100)}
            with self.assertRaises(proto.FrameTooLargeError):
                proto.send_frame(cli, huge_payload)

            # Craft a malicious length prefix > MAX_FRAME_BYTES without sending a huge body
            cli.sendall(struct.pack("!I", proto.MAX_FRAME_BYTES + 1))
            with self.assertRaises(proto.FrameTooLargeError):
                proto.recv_frame(srv)
        finally:
            srv.close()
            cli.close()

    def test_malformed_json_and_protocol_errors_rejected(self):
        bad_bodies = [
            b"not-valid-json{{{",
            b"[1, 2, 3]",
            b"\xff\xfe\xfd",  # invalid UTF-8
            json.dumps({"v": 999, "type": "chat", "payload": {}}).encode("utf-8"),
            json.dumps({"v": 1, "type": "exec", "payload": {}}).encode("utf-8"),
            json.dumps({"v": 1, "type": "chat", "payload": "not-a-dict"}).encode("utf-8"),
        ]
        for body in bad_bodies:
            with self.subTest(body=body[:24]):
                srv, cli = _socketpair_loopback()
                try:
                    cli.sendall(struct.pack("!I", len(body)) + body)
                    with self.assertRaises(proto.ProtocolError):
                        proto.recv_message(srv)
                finally:
                    srv.close()
                    cli.close()

        # Zero-length frame rejected
        srv, cli = _socketpair_loopback()
        try:
            cli.sendall(struct.pack("!I", 0))
            with self.assertRaises(proto.ProtocolError):
                proto.recv_frame(srv)
        finally:
            srv.close()
            cli.close()

    def test_eof_and_partial_disconnect_handling(self):
        # Immediate EOF before header
        srv, cli = _socketpair_loopback()
        try:
            cli.close()
            with self.assertRaises(proto.PeerDisconnectedError):
                proto.recv_message(srv)
        finally:
            srv.close()

        # Mid-body disconnect (header says 100 bytes, peer sends 5 then closes)
        srv, cli = _socketpair_loopback()
        try:
            cli.sendall(struct.pack("!I", 100) + b'{"v":')
            cli.close()
            with self.assertRaises(proto.PeerDisconnectedError):
                proto.recv_message(srv)
        finally:
            srv.close()

        # Socket timeout raises TimeoutError cleanly
        srv, cli = _socketpair_loopback(timeout=0.05)
        try:
            with self.assertRaises(TimeoutError):
                proto.recv_message(srv)
        finally:
            srv.close()
            cli.close()

    def test_strict_player_serialization_and_validation(self):
        p = football.Player("Rival Striker")
        p.goals = 15
        p.assists = 7
        p.trophy_cabinet = ["League Title"]
        p.achievements = ["First goal scored at age 16"]

        serialized = proto.serialize_player(p)
        restored = proto.deserialize_player(serialized, player_cls=football.Player)
        self.assertEqual(restored.name, "Rival Striker")
        self.assertEqual(restored.goals, 15)
        self.assertEqual(restored.assists, 7)
        self.assertEqual(restored.trophy_cabinet, ["League Title"])
        self.assertEqual(restored.milestones, p.milestones)

        # Reject arbitrary/injected fields
        injected = dict(serialized)
        injected["__reduce__"] = "os.system"
        with self.assertRaises(proto.ProtocolError):
            proto.deserialize_player(injected, player_cls=football.Player)

        # Reject bool masquerading as int and out-of-bounds ints
        bad_bool = dict(serialized)
        bad_bool["age"] = True
        with self.assertRaises(proto.ProtocolError):
            proto.validate_player_dict(bad_bool)

        bad_range = dict(serialized)
        bad_range["goals"] = -5
        with self.assertRaises(proto.ProtocolError):
            proto.validate_player_dict(bad_range)

        # ANSI escape sequences inside player fields are stripped
        dirty = dict(serialized)
        dirty["name"] = "\x1b]0;pwn\x07Clean\x1b[31mName\x1b[0m"
        cleaned_player = proto.deserialize_player(dirty, player_cls=football.Player)
        self.assertEqual(cleaned_player.name, "CleanName")

    def test_sanitize_chat_text_strips_ansi_osc_and_controls(self):
        payload = (
            "\x1b[31mRed\x1b[0m "
            "\x1b]0;Evil Title\x07"
            "\x1b]52;c;YmFzZTY0\x1b\\"
            "\x9b2J\x9d0;c1title\x9c"
            "Hello\x00\x07\r\n\x1f\x7f\x85World ⚽"
        )
        cleaned = proto.sanitize_chat_text(payload)
        self.assertEqual(cleaned, "Red HelloWorld ⚽")
        self.assertNotIn("\x1b", cleaned)
        self.assertNotIn("\x07", cleaned)
        self.assertNotIn("\x9b", cleaned)
        self.assertNotIn("\x9d", cleaned)

    def test_sanitize_peer_filename_and_safe_log_save(self):
        self.assertEqual(proto.sanitize_peer_filename("../../evil/pwn"), "evil_pwn")
        self.assertEqual(proto.sanitize_peer_filename("..\\..\\secret"), "secret")
        self.assertEqual(proto.sanitize_peer_filename("CON"), "peer_CON")
        self.assertEqual(proto.sanitize_peer_filename("nul"), "peer_nul")
        self.assertEqual(proto.sanitize_peer_filename("   "), "peer")
        self.assertEqual(
            proto.sanitize_peer_filename("\x1b[31mLionel Messi\x1b[0m"),
            "Lionel_Messi",
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            saved = proto.save_peer_career_log("../../pwn", [{"age": 17}], directory=tmpdir)
            self.assertEqual(os.path.dirname(os.path.abspath(saved)), os.path.abspath(tmpdir))
            self.assertTrue(os.path.basename(saved).endswith("_career_log.json"))
            self.assertTrue(os.path.isfile(saved))
            with open(saved, "r", encoding="utf-8") as f:
                self.assertEqual(json.load(f), [{"age": 17}])

    def test_host_and_join_loopback_pin_pass_and_mismatch(self):
        p1 = football.Player("Host Ace")
        p2 = football.Player("Guest Ace")
        p1.goals = 12
        p2.goals = 9

        # 1. Matching PIN succeeds over loopback ephemeral port (without LAN broadcast)
        ready = threading.Event()
        bound_info = {}
        host_result = {}

        def on_listen(addr):
            bound_info["host"], bound_info["port"] = addr
            ready.set()

        def run_host():
            try:
                conn, remote_p2 = football.host_game(
                    p1,
                    host="127.0.0.1",
                    port=0,
                    pin="s3cr3t!",
                    allow_lan=False,
                    accept_timeout=5.0,
                    socket_timeout=5.0,
                    on_listen=on_listen,
                )
                host_result["conn"] = conn
                host_result["player2"] = remote_p2
            except Exception as exc:
                host_result["error"] = exc

        with mock.patch("prag_game.football.start_lan_broadcast") as mock_broadcast:
            t = threading.Thread(target=run_host)
            t.start()
            self.assertTrue(ready.wait(timeout=5.0))
            self.assertEqual(bound_info["host"], "127.0.0.1")
            mock_broadcast.assert_not_called()

            client, remote_p1, local_p2 = football.join_game(
                "127.0.0.1",
                port=bound_info["port"],
                pin="s3cr3t!",
                player2=p2,
                socket_timeout=5.0,
            )
            t.join(timeout=5.0)
            self.assertNotIn("error", host_result)
            try:
                self.assertEqual(remote_p1.name, "Host Ace")
                self.assertEqual(remote_p1.goals, 12)
                self.assertEqual(local_p2.name, "Guest Ace")
                self.assertEqual(host_result["player2"].name, "Guest Ace")
                self.assertEqual(host_result["player2"].goals, 9)
            finally:
                client.close()
                host_result["conn"].close()

        # 2. Mismatched PIN is rejected on both host and client
        ready2 = threading.Event()
        bound_info2 = {}
        host_result2 = {}

        def on_listen2(addr):
            bound_info2["host"], bound_info2["port"] = addr
            ready2.set()

        def run_host_bad_pin():
            try:
                conn, _ = football.host_game(
                    p1,
                    host="127.0.0.1",
                    port=0,
                    pin="correct-pin",
                    allow_lan=False,
                    accept_timeout=5.0,
                    socket_timeout=5.0,
                    on_listen=on_listen2,
                )
                conn.close()
            except Exception as exc:
                host_result2["error"] = exc

        t2 = threading.Thread(target=run_host_bad_pin)
        t2.start()
        self.assertTrue(ready2.wait(timeout=5.0))

        with self.assertRaises(proto.AuthenticationError):
            football.join_game(
                "127.0.0.1",
                port=bound_info2["port"],
                pin="wrong-pin",
                player2=p2,
                socket_timeout=5.0,
            )
        t2.join(timeout=5.0)
        self.assertIsInstance(host_result2.get("error"), proto.AuthenticationError)

    def test_multiplayer_loops_exchange_state_chat_and_quit_without_deadlock(self):
        srv, cli = _socketpair_loopback(timeout=5.0)
        try:
            host_p1 = football.Player("Host Hero")
            host_p2 = football.Player("Client Hero")
            client_p1 = football.Player("Host Hero")
            client_p2 = football.Player("Client Hero")

            host_log1, host_log2 = [], []
            client_log1, client_log2 = [], []
            errors = []

            def fake_simulate(player):
                player.age += 1
                player.goals += 3
                player.assists += 2

            host_inputs = iter(["GG!\x1b[31m", "n"])
            client_inputs = iter(["Thanks!"])

            def run_host_loop():
                try:
                    football.multiplayer_loop_host(
                        srv,
                        host_p1,
                        host_p2,
                        host_log1,
                        host_log2,
                        enable_chat=True,
                        save_fn=lambda *args: None,
                    )
                except Exception as exc:
                    errors.append(exc)

            def run_client_loop():
                try:
                    football.multiplayer_loop_client(
                        cli,
                        client_p1,
                        client_p2,
                        client_log1,
                        client_log2,
                        enable_chat=True,
                        save_fn=lambda *args: None,
                    )
                except Exception as exc:
                    errors.append(exc)

            def routed_input(prompt=""):
                if "Reply" in prompt:
                    return next(client_inputs)
                return next(host_inputs)

            with (
                mock.patch("prag_game.football.simulate_season", side_effect=fake_simulate),
                mock.patch("prag_game.football.show_rivalry"),
                mock.patch("prag_game.football.delay_print"),
                mock.patch("builtins.input", side_effect=routed_input),
            ):
                th = threading.Thread(target=run_host_loop)
                tc = threading.Thread(target=run_client_loop)
                th.start()
                tc.start()
                th.join(timeout=5.0)
                tc.join(timeout=5.0)

            self.assertFalse(th.is_alive(), "Host loop deadlocked")
            self.assertFalse(tc.is_alive(), "Client loop deadlocked")
            self.assertEqual(errors, [])
            self.assertEqual(len(host_log1), 1)
            self.assertEqual(len(client_log2), 1)
            self.assertEqual(host_p2.goals, 3)
            self.assertEqual(client_p1.goals, 3)
        finally:
            srv.close()
            cli.close()

    def test_multiplayer_loops_client_quit_does_not_deadlock_host(self):
        srv, cli = _socketpair_loopback(timeout=5.0)
        try:
            host_p1 = football.Player("Host One")
            host_p2 = football.Player("Client Two")
            client_p1 = football.Player("Host One")
            client_p2 = football.Player("Client Two")
            errors = []

            def fake_simulate(player):
                player.age += 1
                player.goals += 1

            def host_side():
                try:
                    football.multiplayer_loop_host(
                        srv, host_p1, host_p2, [], [], enable_chat=False, save_fn=lambda *a: None
                    )
                except Exception as exc:
                    errors.append(exc)

            def client_side():
                try:
                    football.multiplayer_loop_client(
                        cli, client_p1, client_p2, [], [], enable_chat=False, save_fn=lambda *a: None
                    )
                except Exception as exc:
                    errors.append(exc)

            # First prompt is host ("y"), second prompt is client ("n")
            answers = iter(["y", "n"])
            lock = threading.Lock()

            def next_answer(_prompt=""):
                with lock:
                    return next(answers)

            with (
                mock.patch("prag_game.football.simulate_season", side_effect=fake_simulate),
                mock.patch("prag_game.football.show_rivalry"),
                mock.patch("prag_game.football.delay_print"),
                mock.patch("builtins.input", side_effect=next_answer),
            ):
                th = threading.Thread(target=host_side)
                tc = threading.Thread(target=client_side)
                th.start()
                tc.start()
                th.join(timeout=5.0)
                tc.join(timeout=5.0)

            self.assertFalse(th.is_alive(), "Host deadlocked after client quit")
            self.assertFalse(tc.is_alive(), "Client failed to exit on quit")
            self.assertEqual(errors, [])
        finally:
            srv.close()
            cli.close()

    def test_discover_hosts_timeout_cap_and_broadcast_stop(self):
        # Find an unused UDP port so we do not collide with other services
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(("127.0.0.1", 0))
            test_port = probe.getsockname()[1]

        def send_announcements():
            time.sleep(0.05)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
                # Invalid packet ignored
                sender.sendto(b"GARBAGE", ("127.0.0.1", test_port))
                # Two distinct advertised ports to test max_hosts cap
                for game_port in (9999, 10000, 10001):
                    pkt = json.dumps({
                        "magic": proto.DISCOVERY_MAGIC,
                        "v": proto.PROTOCOL_VERSION,
                        "port": game_port,
                        "host_name": f"Host-{game_port}",
                    }).encode("utf-8")
                    sender.sendto(pkt, ("127.0.0.1", test_port))

        sender_thread = threading.Thread(target=send_announcements)
        sender_thread.start()
        hosts = football.discover_hosts(
            timeout=0.5,
            max_hosts=2,
            discovery_port=test_port,
            include_metadata=True,
        )
        sender_thread.join(timeout=2.0)

        self.assertEqual(len(hosts), 2)
        self.assertEqual(hosts[0]["ip"], "127.0.0.1")
        self.assertEqual({h["port"] for h in hosts}, {9999, 10000})

        # Verify start_lan_broadcast exits promptly when stop_event is set
        stop_ev = threading.Event()
        bt = football.start_lan_broadcast(
            port=9999,
            stop_event=stop_ev,
            host_name="TestHost",
            discovery_port=test_port,
            interval=5.0,
        )
        stop_ev.set()
        bt.join(timeout=2.0)
        self.assertFalse(bt.is_alive())

    def test_join_choose_host_validation(self):
        hosts = [
            {"ip": "192.168.1.10", "port": 9999, "host_name": "Alpha"},
            {"ip": "192.168.1.11", "port": 10000, "host_name": "Beta"},
        ]
        self.assertIsNone(join_mod.choose_host(hosts, input_fn=lambda _: "0"))
        self.assertIsNone(join_mod.choose_host(hosts, input_fn=lambda _: "-1"))
        self.assertIsNone(join_mod.choose_host(hosts, input_fn=lambda _: "3"))
        self.assertIsNone(join_mod.choose_host(hosts, input_fn=lambda _: "abc"))
        self.assertEqual(
            join_mod.choose_host(hosts, input_fn=lambda _: "2"),
            hosts[1],
        )


if __name__ == "__main__":
    unittest.main()
