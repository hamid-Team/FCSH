"""Tests for pi/camera_stream.py -- the MJPEG browser stream.

The bug these tests exist to prevent is specific and was real on 2026-12-31.
The first version opened the sensor with ``cv2.VideoCapture(0)``; on that
image ``isOpened()`` returned True, the backend reported V4L2, and *every*
``read()`` then failed ("Failed to allocate required memory"). The capture
thread never produced a frame, and because the HTTP handler sent 200 first and
only then looked for a frame, a browser received a well-formed
``multipart/x-mixed-replace`` response containing zero bytes -- a blank page
that looked like a running stream.

So the guarantee under test is: **the server does not answer 200 until a
frame exists.** "No camera" must be visible, never disguised as a stream.
"""

import http.client
import importlib
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pi"))

# The module is importable without picamera2 on purpose, so these tests RUN on
# a laptop instead of skipping. A skipped test of the 503 guard would be no
# guard at all -- the bug it pins is precisely "no camera, still answered 200".
camera_stream = importlib.import_module("camera_stream")


def reset_frames():
    """Clear both stream slots.

    The module serves two streams from one sensor -- `low` for the link and
    `high` for the detector -- because a second process cannot open the camera.
    A test that resets only one would see the other stream's state leak across
    cases.
    """
    with camera_stream.LOCK:
        for slot in camera_stream.FRAMES.values():
            slot.update(jpeg=b"", count=0, last=0.0)


@pytest.fixture
def server():
    """A real HTTP server on an ephemeral port, with the frame state reset."""
    reset_frames()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), camera_stream.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()
        reset_frames()


def get(url, timeout=3.0):
    """Return (status, body) and turn HTTP errors into data, not exceptions."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read(200)
    except urllib.error.HTTPError as e:
        return e.code, e.read(200)


def test_no_frame_is_a_503_not_an_empty_200(server):
    """THE REGRESSION TEST. With no frame captured the answer must be 503.

    The old handler sent 200 and the MJPEG preamble regardless, so a viewer
    could not tell 'camera dead' from 'stream running'. If this test fails,
    that failure has come back.
    """
    status, body = get(server + "/")
    assert status == 503, (
        "the server claimed a stream exists with no frame captured; "
        "this is the blank-page-looking-healthy bug"
    )
    assert b"not delivering" in body


def test_no_frame_does_not_advertise_multipart(server):
    """A 503 must not carry the MJPEG content type: nothing is streamed."""
    with urllib.request.urlopen(server + "/status") as r:
        assert r.status == 200
    try:
        urllib.request.urlopen(server + "/", timeout=3.0)
    except urllib.error.HTTPError as e:
        assert "multipart" not in (e.headers.get("Content-Type") or "")


def test_status_reports_zero_frames_and_never(server):
    """The status endpoint must say 'never', not a fake age."""
    status, body = get(server + "/status")
    assert status == 200
    assert b"frames 0" in body
    assert b"last never" in body


def test_with_a_frame_the_stream_starts(server):
    """Once a frame exists the handler serves it as multipart, and the bytes
    that arrive are the JPEG that was stored -- not a replay of old data."""
    jpeg = b"\xff\xd8" + b"payload" * 50 + b"\xff\xd9"
    with camera_stream.LOCK:
        camera_stream.FRAMES["low"].update(
            jpeg=jpeg, count=1, last=__import__("time").monotonic()
        )

    # An MJPEG stream never ends, so read the first chunk from a raw socket
    # rather than urlopen (which waits for a close that never comes).
    resp = http.client.HTTPConnection("127.0.0.1", server.rsplit(":", 1)[1], timeout=3)
    resp.request("GET", "/")
    r = resp.getresponse()
    assert r.status == 200
    assert "multipart/x-mixed-replace" in r.getheader("Content-Type", "")
    # read1 returns what has arrived; read(n) blocks for exactly n bytes and
    # an MJPEG stream never closes, so it would time out.
    chunk = r.fp.read1(len(jpeg) + 512)
    while len(chunk) < len(jpeg):
        more = r.fp.read1(len(jpeg) + 512 - len(chunk))
        if not more:
            break
        chunk += more
    resp.close()
    assert b"--frame" in chunk
    assert jpeg in chunk


def test_unknown_path_is_404(server):
    status, _ = get(server + "/nope")
    assert status == 404


def test_each_frame_is_sent_once():
    """A viewer must not receive the same frame repeatedly.

    The first version slept 1/15 s and re-sent whatever was stored, so a
    stalled capture thread still produced output at 15 fps -- indistinguishable
    from a live stream. The handler now tracks the frame counter."""
    import inspect

    src = inspect.getsource(camera_stream.Handler.do_GET)
    assert "sent" in src and "n != sent" in src, (
        "the handler no longer checks the frame counter, so it can re-send "
        "one frame forever and look alive"
    )


def test_stall_threshold_is_short_enough_to_be_useful():
    """The watchdog must fire in seconds, not minutes: a camera that has been
    dead for a minute must not still be serving its last picture."""
    assert 0 < camera_stream.STALL_SECONDS <= 10


def test_fps_flag_reaches_the_sensor_config():
    """A parsed-but-ignored flag is worse than no flag.

    The first version accepted --fps and never applied it, so the encoder ran
    at the sensor's own 28.7 fps while the command line said 4. Every load and
    power figure taken from such a run was wrong, and looked controlled.
    """
    import inspect

    src = inspect.getsource(camera_stream.start_camera)
    assert "FrameRate" in src, (
        "--fps is accepted but not applied to the sensor, so the stream runs "
        "at the sensor's own rate and the run is not what it claims"
    )
    assert "fps" in src.split("configure")[0] or "FrameRate" in src


def test_the_detector_stream_is_a_separate_path(server):
    """`/high` must serve the detector's stream and `/` the link's.

    They share one sensor process. A single shared slot would let the encoder
    for one stream overwrite the other's frame, so a viewer would intermittently
    receive the wrong resolution -- a fault that looks like a dropped frame.
    """
    with camera_stream.LOCK:
        camera_stream.FRAMES["low"].update(count=1, jpeg=b"\xff\xd8LOW\xff\xd9")
        camera_stream.FRAMES["high"].update(count=1, jpeg=b"\xff\xd8HIGH\xff\xd9")

    def body(path):
        """Read past the multipart header to the JPEG that follows it.

        A single read1() returns whatever arrived first -- here the 57-byte
        boundary header -- so a test that inspects one read is testing the
        header, not the stream. Read until the frame is complete.
        """
        c = http.client.HTTPConnection("127.0.0.1", server.rsplit(":", 1)[1], timeout=3)
        c.request("GET", path)
        r = c.getresponse()
        assert r.status == 200
        buf = b""
        for _ in range(20):
            buf += r.fp.read1(256)
            if b"\xff\xd9" in buf:
                break
        c.close()
        return buf

    assert b"LOW" in body("/")
    assert b"HIGH" in body("/high")


def test_the_status_reports_both_streams(server):
    """Either stream stalling must be visible; a count for one alone hides it."""
    status, body = get(server + "/status")
    assert status == 200
    assert b"frames" in body and b"high" in body
