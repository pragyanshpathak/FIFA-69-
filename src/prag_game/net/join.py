from prag_game.football import (
    delay_print,
    discover_hosts,
    join_game,
    multiplayer_loop_client,
)
from prag_game.net.protocol import (
    AuthenticationError,
    PeerDisconnectedError,
    ProtocolError,
    sanitize_chat_text,
    save_peer_career_log,
)


def _save_peer_logs(player1, player2, log1, log2):
    for player, career_log in ((player1, log1), (player2, log2)):
        try:
            saved_path = save_peer_career_log(player.name, career_log)
            print(
                f"💾 Auto-saved {sanitize_chat_text(player.name)}'s career log to {saved_path}"
            )
        except (OSError, ValueError) as exc:
            print(f"❌ Failed to auto-save career log: {exc}")


def choose_host(hosts, input_fn=input):
    """Display discovered hosts and validate user choice within 1..len(hosts)."""
    if not hosts:
        return None

    print("\n🌐 Available hosts:")
    for i, entry in enumerate(hosts, start=1):
        if isinstance(entry, dict):
            ip = entry["ip"]
            port = entry.get("port", 9999)
            host_name = sanitize_chat_text(str(entry.get("host_name", "")), max_length=64)
            label = f"{ip}:{port}" + (f" ({host_name})" if host_name else "")
        else:
            label = str(entry)
        print(f"{i}. {label}")

    raw_choice = input_fn(f"Choose a host to connect to (1-{len(hosts)}): ").strip()
    try:
        choice = int(raw_choice)
    except ValueError:
        print("❌ Invalid selection. Please enter a number.")
        return None

    if not (1 <= choice <= len(hosts)):
        print(f"❌ Selection out of range (must be 1-{len(hosts)}).")
        return None

    return hosts[choice - 1]


def run_join_mode():
    hosts = discover_hosts(include_metadata=True)
    if hosts:
        selected = choose_host(hosts)
        if selected is None:
            return
        if isinstance(selected, dict):
            target_ip = selected["ip"]
            target_port = selected.get("port", 9999)
        else:
            target_ip = selected
            target_port = 9999
    else:
        print("❌ No hosts found on LAN.")
        manual_ip = input(
            "Enter host IP directly (default 127.0.0.1, or 'q' to cancel): "
        ).strip()
        if manual_ip.lower() == "q":
            return
        target_ip = manual_ip or "127.0.0.1"
        target_port = 9999

    pin = input("Enter session PIN (press Enter if none): ").strip()

    try:
        client, player1, player2 = join_game(
            target_ip,
            port=target_port,
            pin=pin,
        )
    except (
        AuthenticationError,
        PeerDisconnectedError,
        ProtocolError,
        TimeoutError,
        OSError,
    ) as exc:
        print(f"❌ Unable to join host: {exc}")
        return

    log1, log2 = [], []
    delay_print("🏁 Starting multiplayer career mode...", color="cyan")

    try:
        multiplayer_loop_client(
            client,
            player1,
            player2,
            log1,
            log2,
            enable_chat=True,
            save_fn=_save_peer_logs,
        )
    finally:
        print("🏁 Career simulation ended.")
        client.close()


if __name__ == "__main__":
    run_join_mode()
