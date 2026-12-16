"""Voice takes kept on disk: instant replays after a restart, never a damaged take."""
import os
import struct
import time

from app.audio_cache import VERSION, DiskCache, wav_ok
from app.speech_queue import Line, SpeechQueue
from tests.fakes import FakeVoiceStudio


def wav(n: int = 1000, tag: bytes = b"") -> bytes:
    """A minimal valid WAV with n bytes of samples (plus tag, to tell takes apart)."""
    body = b"\x00" * n + tag
    fmt = struct.pack("<HHIIHH", 1, 1, 24000, 48000, 2, 16)
    chunks = b"fmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", len(body)) + body
    return b"RIFF" + struct.pack("<I", 4 + len(chunks)) + b"WAVE" + chunks


def key(i=0):
    return ("voicestudio", ("m", 16), "clone1", (("steps", 16),), 1.0, f"Line {i}.")


# ---- validation --------------------------------------------------------------------
def test_wav_ok_accepts_whole_wavs_and_refuses_the_rest():
    good = wav()
    assert wav_ok(good)
    assert not wav_ok(good[:-10])                        # truncated
    assert not wav_ok(b"RIFF" + b"\x00" * 60)            # not a WAVE
    assert not wav_ok(b"")
    streaming = good[:4] + b"\xff\xff\xff\xff" + good[8:]
    assert wav_ok(streaming)                             # open-ended length is fine


# ---- the store ----------------------------------------------------------------------
def test_put_then_get_survives_a_new_object(tmp_path):
    DiskCache(tmp_path).put(key(), wav(tag=b"A"))
    assert DiskCache(tmp_path).get(key()) == wav(tag=b"A")      # "after a restart"


def test_a_miss_is_none_and_the_key_includes_everything(tmp_path):
    c = DiskCache(tmp_path)
    c.put(key(1), wav())
    assert c.get(key(2)) is None
    other_voice = ("voicestudio", ("m", 16), "clone2") + key(1)[3:]
    assert c.get(other_voice) is None                    # another clone: another take
    assert c.name(key(1)) != c.name(other_voice)


def test_version_is_part_of_the_name(tmp_path, monkeypatch):
    a = DiskCache.name(key())
    monkeypatch.setattr("app.audio_cache.VERSION", VERSION + 1)
    assert DiskCache.name(key()) != a                     # old takes are never reused


def test_takes_of_an_older_version_are_deleted_once(tmp_path, monkeypatch):
    monkeypatch.setattr("app.audio_cache.VERSION", VERSION - 1)
    DiskCache(tmp_path).put(key(1), wav())
    DiskCache(tmp_path).put(key(2), wav(), pin=True)
    monkeypatch.setattr("app.audio_cache.VERSION", VERSION)
    c = DiskCache(tmp_path)                               # the new version starts
    assert c.info() == (0, 0)
    c.put(key(3), wav())
    assert DiskCache(tmp_path).get(key(3)) == wav()       # its own takes stay


def test_a_damaged_file_is_removed_and_counts_as_a_miss(tmp_path):
    c = DiskCache(tmp_path)
    c.put(key(), wav())
    f = next(tmp_path.rglob("*.wav"))
    f.write_bytes(f.read_bytes()[:30])                    # cut short on disk
    assert c.get(key()) is None and not f.exists() and c.bad == 1


def test_invalid_audio_is_never_saved(tmp_path):
    c = DiskCache(tmp_path)
    assert not c.put(key(), b"not a wav")
    assert not c.put(key(), b"")
    assert list(tmp_path.rglob("*.wav")) == []


def test_least_recently_used_goes_first_and_reading_refreshes(tmp_path):
    take = wav(400_000)                                   # ~0.4 MB each
    c = DiskCache(tmp_path, max_mb=1)
    for i in range(2):
        c.put(key(i), take)
    old = time.time() - 1000
    for f in tmp_path.rglob("*.wav"):
        os.utime(f, (old, old))
    c.get(key(0))                                         # key 0 used just now
    c.put(key(2), take)                                   # over 1 MB: someone leaves
    assert c.get(key(0)) is not None and c.get(key(2)) is not None
    assert c.get(key(1)) is None                          # the least recently used
    assert c.evicted >= 1


def test_pinned_takes_outlive_the_rest(tmp_path):
    take = wav(400_000)
    c = DiskCache(tmp_path, max_mb=1)
    c.put(key(0), take, pin=True)
    old = time.time() - 5000
    os.utime(next((tmp_path / "pin").glob("*.wav")), (old, old))   # the oldest of all
    for i in range(1, 6):
        c.put(key(i), take)
    assert c.get(key(0)) is not None                      # still there
    assert c.info()[0] <= 1024 * 1024 * 1.2


def test_set_limit_trims_and_zero_turns_it_off(tmp_path):
    c = DiskCache(tmp_path, max_mb=4)
    for i in range(6):
        c.put(key(i), wav(400_000))
    c.set_limit(1)
    assert c.info()[0] <= 1024 * 1024
    c.set_limit(0)
    assert not c.put(key(9), wav())


def test_clear(tmp_path):
    c = DiskCache(tmp_path)
    c.put(key(0), wav()), c.put(key(1), wav(), pin=True)
    c.clear()
    assert c.info() == (0, 0)


# ---- through the queue ---------------------------------------------------------------
class _Player:
    def __init__(self):
        self.got = []

    def enqueue_bytes(self, audio, *a, **k):
        self.got.append(audio)

    def stop(self):
        pass


class _WavVS(FakeVoiceStudio):
    def synth(self, text, voice, speed=1.0, **opts):
        super().synth(text, voice, speed, **opts)
        return wav(tag=text.encode())


def _wait(cond, t=5.0):
    end = time.time() + t
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_a_take_made_before_a_restart_is_not_made_again(tmp_path):
    vs = _WavVS()
    q = SpeechQueue(vs, None, _Player())
    q.set_disk_limit(64, tmp_path)
    q.say(Line("G", "Mila", "Remember me."))
    assert _wait(lambda: q.player.got)
    q.shutdown()
    assert len(vs.calls) == 1 and q.disk.info()[1] == 1

    vs2 = _WavVS()                                        # a new session, empty memory
    q2 = SpeechQueue(vs2, None, _Player())
    q2.set_disk_limit(64, tmp_path)
    q2.say(Line("G", "Mila", "Remember me."))
    assert _wait(lambda: q2.player.got)
    q2.shutdown()
    assert vs2.calls == []                                # played from disk
    assert q2.stats["disk_hit"] == 1
    assert q2.player.got[0] == q.player.got[0]


def test_a_disk_hit_is_not_evidence_that_the_server_is_up(tmp_path):
    vs = _WavVS()
    q = SpeechQueue(vs, None, _Player())
    q.set_disk_limit(64, tmp_path)
    q.say(Line("G", "Mila", "Once."))
    assert _wait(lambda: q.player.got)
    q.shutdown()
    vs2 = _WavVS()
    q2 = SpeechQueue(vs2, None, _Player())
    q2.set_disk_limit(64, tmp_path)
    q2.breaker.failure()                                  # slow, awaiting proof
    q2.say(Line("G", "Mila", "Once."))
    assert _wait(lambda: q2.player.got)
    q2.shutdown()
    assert q2.breaker.state == "slow"


def test_main_cast_takes_are_pinned(tmp_path):
    q = SpeechQueue(_WavVS(), None, _Player())
    q.set_disk_limit(64, tmp_path)
    q.is_pinned = lambda voice: True
    q.say(Line("G", "Mila", "Main cast line.", char={"voice_override": "vs:abc"}))
    assert _wait(lambda: q.player.got)
    q.shutdown()
    assert list((tmp_path / "pin").glob("*.wav"))


def test_a_broken_disk_never_stops_a_line(tmp_path):
    q = SpeechQueue(_WavVS(), None, _Player())
    q.set_disk_limit(64, tmp_path)
    q.disk.get = lambda key: (_ for _ in ()).throw(OSError("disk gone"))
    q.disk.put = lambda *a, **k: (_ for _ in ()).throw(OSError("disk gone"))
    q.say(Line("G", "Mila", "Still spoken."))
    assert _wait(lambda: q.player.got)
    q.shutdown()
