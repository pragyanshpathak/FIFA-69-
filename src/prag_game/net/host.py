from prag_game.football import (
    Player,
    delay_print,
    host_game,
    multiplayer_loop_host,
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


def run_host_mode():
    raw_name = input("Enter your name (Player 1): ").strip()
    name = sanitize_chat_text(raw_name or "Player 1", max_length=64).strip() or "Player 1"
    player1 = Player(name)

    lan_answer = (
        input("Allow LAN connections? (y/N, default localhost 127.0.0.1): ")
        .strip()
        .lower()
    )
    allow_lan = lan_answer == "y"
    pin = input("Set optional session PIN (press Enter for none): ").strip()

    try:
        conn, player2 = host_game(player1, allow_lan=allow_lan, pin=pin)
    except (
        AuthenticationError,
        PeerDisconnectedError,
        ProtocolError,
        TimeoutError,
        OSError,
    ) as exc:
        print(f"❌ Unable to start host session: {exc}")
        return

    log1, log2 = [], []
    delay_print("🏁 Starting multiplayer career mode...", color="cyan")

    try:
        multiplayer_loop_host(
            conn,
            player1,
            player2,
            log1,
            log2,
            enable_chat=True,
            save_fn=_save_peer_logs,
        )
    finally:
        print("🏁 Career simulation ended.")
        conn.close()


if __name__ == "__main__":
    run_host_mode()
