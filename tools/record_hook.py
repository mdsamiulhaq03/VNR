"""Record what a game's VN Reader hook sends, as a replayable file (one JSON packet per
line): python tools/record_hook.py session.jsonl

Close VN Reader first (it listens on the same port), start the game, play for a while,
then press Ctrl+C. The file holds the game's text, so keep it to yourself; to share a
recording, change the dialogue first. tests/replay.py plays such a file back through the
app with a fake voice server.
"""
import json
import socket
import sys

sys.path.insert(0, ".")
from app.game_scripts.renpy_hook import PORT  # noqa: E402


def main(path: str) -> None:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", PORT))
    n = 0
    print(f"Recording on 127.0.0.1:{PORT} -> {path}  (Ctrl+C to stop)")
    with open(path, "a", encoding="utf-8") as f:
        try:
            while True:
                data, _ = s.recvfrom(65536)
                try:
                    f.write(json.dumps(json.loads(data.decode("utf-8")),
                                       ensure_ascii=False) + "\n")
                except (ValueError, UnicodeDecodeError):
                    continue
                f.flush()
                n += 1
        except KeyboardInterrupt:
            print(f"\n{n} packets recorded")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
