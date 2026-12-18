# shrink (issue #76): a smaller copy of a photo or a video for sharing.
# Pictures are made with Pillow in tmp_path; the video path is checked with
# a faked ffmpeg, and once for real on a tiny generated clip when ffmpeg is
# installed. conftest.py points the home folder (and BoringStuff.yml) at
# tmp_path.

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from cases.pictures import shrink

ORIENTATION = 0x0112


def picture(path, size, mode="RGB", color=(200, 30, 30), orientation=None):
    image = Image.new(mode, size, color)
    kwargs = {}
    if orientation:
        exif = Image.Exif()
        exif[ORIENTATION] = orientation
        kwargs["exif"] = exif
    image.save(path, **kwargs)
    return path


@pytest.fixture
def folder(tmp_path):
    """A folder of its own - tmp_path also holds ~/.boring-stuff."""
    path = tmp_path / "files"
    path.mkdir()
    return path


def config(text):
    folder = Path.home() / ".boring-stuff"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "BoringStuff.yml").write_text(text, encoding="utf-8")


def test_a_big_photo_gets_a_smaller_copy_next_to_it(tmp_path, capsys):
    original = picture(tmp_path / "photo.jpg", (4000, 3000))
    before = original.read_bytes()

    assert shrink.main([str(original)]) == 0

    copy = tmp_path / "photo_small.jpg"
    with Image.open(copy) as image:
        assert image.size == (1920, 1440)
        assert image.format == "JPEG"
    assert original.read_bytes() == before
    assert "photo_small.jpg:" in capsys.readouterr().out


def test_the_exif_orientation_is_applied(tmp_path):
    original = picture(tmp_path / "portrait.jpg", (400, 300), orientation=6)  # rotated 90 degrees

    with Image.open(shrink.shrink(original)) as image:
        assert image.size == (300, 400)
        assert image.getexif().get(ORIENTATION) in (None, 1)  # not turned a second time


def test_a_small_picture_is_never_upscaled(tmp_path):
    original = picture(tmp_path / "small.png", (300, 200))
    with Image.open(shrink.shrink(original)) as image:
        assert image.size == (300, 200)


def test_the_configured_size_and_quality_are_used(tmp_path, folder):
    noisy = Image.effect_noise((1000, 2000), 60).convert("RGB")
    noisy.save(folder / "photo.webp", lossless=True)
    default_copy = shrink.shrink(folder / "photo.webp")

    config("shrink:\n  max_side: 500\n  jpeg_quality: 40\n")
    copy = shrink.shrink(folder / "photo.webp")

    assert copy.name == "photo_small (1).jpg"
    with Image.open(copy) as image:
        assert image.size == (250, 500)
        reference = folder / "reference.jpg"
        image.convert("RGB").save(reference, "JPEG", quality=40)
        with Image.open(reference) as expected:
            assert image.quantization == expected.quantization
    with Image.open(default_copy) as image:
        assert image.quantization != Image.open(reference).quantization


@pytest.mark.parametrize(
    ("text", "warning"),
    [
        ("max_side: 0", "shrink.max_side"),
        ("max_side: '1920'", "shrink.max_side"),
        ("jpeg_quality: 100", "shrink.jpeg_quality"),
    ],
)
def test_a_bad_setting_warns_and_uses_the_default(folder, capsys, text, warning):
    config(f"shrink:\n  {text}\n")
    original = picture(folder / "photo.jpg", (4000, 3000))

    assert shrink.main([str(original)]) == 0

    assert f"Warning: {warning}" in capsys.readouterr().out
    with Image.open(folder / "photo_small.jpg") as image:
        assert image.size == (1920, 1440)


def test_the_colour_profile_is_kept(folder):
    from PIL import ImageCms

    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    original = folder / "p3.png"
    Image.new("RGB", (3000, 2000), (250, 40, 40)).save(original, icc_profile=profile)

    with Image.open(shrink.shrink(original)) as image:
        assert image.format == "JPEG"
        assert image.info.get("icc_profile") == profile


def test_a_greyscale_profile_is_not_put_on_rgb_pixels(folder):
    original = folder / "grey.jpg"
    Image.new("L", (3000, 2000), 128).save(original, icc_profile=b"not an rgb profile")
    with Image.open(shrink.shrink(original)) as image:
        assert "icc_profile" not in image.info


def test_a_too_big_picture_is_explained(folder, monkeypatch, capsys):
    original = picture(folder / "huge.jpg", (400, 300))
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
    assert shrink.main([str(original)]) == 1
    assert "megapixels" in capsys.readouterr().out
    assert list(folder.iterdir()) == [original]


def test_a_transparent_picture_stays_png(tmp_path):
    original = picture(tmp_path / "logo.png", (3000, 1000), mode="RGBA", color=(0, 0, 0, 0))
    copy = shrink.shrink(original)
    assert copy.name == "logo_small.png"
    with Image.open(copy) as image:
        assert image.mode == "RGBA" and image.size == (1920, 640)


def test_an_existing_copy_is_not_overwritten(folder):
    original = picture(folder / "photo.jpg", (2000, 1000))
    (folder / "photo_small.jpg").write_text("keep me")
    assert shrink.shrink(original).name == "photo_small (1).jpg"
    assert (folder / "photo_small.jpg").read_text() == "keep me"


def test_heic_is_read(tmp_path):
    pillow_heif = pytest.importorskip("pillow_heif")
    pillow_heif.register_heif_opener()
    original = tmp_path / "iphone.heic"
    try:
        Image.new("RGB", (2400, 1800), (10, 120, 200)).save(original, "HEIF")
    except Exception as error:  # noqa: BLE001 - a build without a HEIF encoder
        pytest.skip(f"can't write HEIC here: {error}")
    with Image.open(shrink.shrink(original)) as image:
        assert image.format == "JPEG" and image.size == (1920, 1440)


def test_the_report_and_a_copy_that_is_not_smaller(tmp_path):
    big, small = tmp_path / "a.bin", tmp_path / "b.bin"
    big.write_bytes(b"x" * 13_000_000)
    small.write_bytes(b"x" * 943_000)
    assert shrink.report(big, small) == "12.4 MB -> 921 KB (-93 %)"
    assert "not smaller" in shrink.report(small, big)


def test_another_file_type_is_refused(folder, capsys):
    other = folder / "notes.txt"
    other.write_text("hi")
    assert shrink.main([str(other)]) == 1
    assert "not supported" in capsys.readouterr().out
    assert list(folder.iterdir()) == [other]


def test_a_missing_file(tmp_path, capsys):
    assert shrink.main([str(tmp_path / "gone.jpg")]) == 1
    assert "is not a file" in capsys.readouterr().out


# --- videos ----------------------------------------------------------------------


def test_a_video_goes_through_ffmpeg(tmp_path, monkeypatch):
    monkeypatch.setattr(shrink, "find_program", lambda _name: "ffmpeg")
    calls = []

    def run(command, check):
        calls.append(command)
        Path(command[-1]).write_bytes(b"small")

    video = tmp_path / "clip.MOV"
    video.write_bytes(b"x" * 1000)
    copy = shrink.shrink_video(video, run=run)

    assert copy == tmp_path / "clip_small.mp4"
    command = calls[0]
    assert Path(command[0]).stem == "ffmpeg" and command[command.index("-i") + 1] == str(video)
    assert command[command.index("-c:v") + 1] == "libx264"
    assert command[command.index("-crf") + 1] == "28"
    assert command[command.index("-c:a") + 1] == "aac"
    assert "1280" in command[command.index("-vf") + 1]


def test_a_failed_ffmpeg_leaves_no_copy(folder, monkeypatch):
    monkeypatch.setattr(shrink, "find_program", lambda _name: "ffmpeg")

    def run(command, check):
        Path(command[-1]).write_bytes(b"half")
        raise subprocess.CalledProcessError(1, command)

    video = folder / "clip.mp4"
    video.write_bytes(b"x")
    with pytest.raises(RuntimeError, match="ffmpeg failed"):
        shrink.shrink_video(video, run=run)
    assert list(folder.iterdir()) == [video]


def test_an_interrupted_ffmpeg_leaves_no_copy(folder, monkeypatch):
    monkeypatch.setattr(shrink, "find_program", lambda _name: "ffmpeg")

    def run(command, check):
        Path(command[-1]).write_bytes(b"half")
        raise KeyboardInterrupt

    video = folder / "clip.mp4"
    video.write_bytes(b"x")
    with pytest.raises(KeyboardInterrupt):
        shrink.shrink_video(video, run=run)
    assert list(folder.iterdir()) == [video]


def test_no_ffmpeg_is_explained(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(shrink, "find_program", lambda _name: None)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"x")
    assert shrink.main([str(video)]) == 1
    assert "ffmpeg was not found" in capsys.readouterr().out


@pytest.mark.skipif(shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None, reason="no ffmpeg")
def test_a_real_video_is_scaled_down(tmp_path):
    video = tmp_path / "clip.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=1920x1080:rate=25:duration=1",
         "-f", "lavfi", "-i", "sine=duration=1", "-c:v", "libx264", "-crf", "5", "-shortest", str(video)],
        check=True,
    )  # fmt: skip

    copy = shrink.shrink_video(video)

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(copy)],
        capture_output=True,
        text=True,
        check=True,
    )
    streams = json.loads(probe.stdout)["streams"]
    picture_stream = next(s for s in streams if s["codec_type"] == "video")
    assert (picture_stream["width"], picture_stream["height"]) == (1280, 720)
    assert picture_stream["codec_name"] == "h264"
    assert any(s["codec_type"] == "audio" and s["codec_name"] == "aac" for s in streams)
    assert copy.stat().st_size < video.stat().st_size
