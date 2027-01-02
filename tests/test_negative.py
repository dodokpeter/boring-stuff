import struct
from pathlib import Path

import pytest
from PIL import Image, ImageOps

from cases.pictures import negative


def test_creates_negative_for_each_image_in_a_subfolder(tmp_path):
    img = Image.new("RGB", (4, 4), color=(10, 20, 30))
    img.save(tmp_path / "pic.png")

    negative.main([str(tmp_path)])

    out_path = tmp_path / "negative" / "pic.png"
    assert out_path.exists()
    inverted = Image.open(out_path)
    assert inverted.getpixel((0, 0)) == (245, 235, 225)


def test_second_run_does_not_reinvert_its_own_output(tmp_path):
    img = Image.new("RGB", (4, 4), color=(10, 20, 30))
    img.save(tmp_path / "pic.png")

    negative.main([str(tmp_path)])
    negative.main([str(tmp_path)])

    out_path = tmp_path / "negative" / "pic.png"
    inverted = Image.open(out_path)
    assert inverted.getpixel((0, 0)) == (245, 235, 225)


def test_converts_rgba_images_before_inverting(tmp_path):
    img = Image.new("RGBA", (4, 4), color=(10, 20, 30, 255))
    img.save(tmp_path / "pic.png")

    negative.main([str(tmp_path)])

    out_path = tmp_path / "negative" / "pic.png"
    inverted = Image.open(out_path)
    assert inverted.convert("RGB").getpixel((0, 0)) == (245, 235, 225)


def test_inverts_a_phone_photo_in_its_display_orientation(tmp_path):
    photo = tmp_path / "portrait.jpg"
    image = Image.new("L", (64, 32), 0)
    image.paste(255, (32, 0, 64, 32))
    exif = Image.Exif()
    exif[0x0112] = 6  # Rotate 90 degrees clockwise: the dark half goes on top.
    image.save(photo, exif=exif)
    original = photo.read_bytes()

    negative.main([str(photo)])

    with Image.open(tmp_path / "negative" / photo.name) as result:
        assert result.size == (32, 64)
        assert result.getpixel((16, 8)) > 240
        assert result.getpixel((16, 56)) < 15
        assert result.getexif().get(0x0112) in (None, 1)
    assert photo.read_bytes() == original


@pytest.mark.parametrize("filename", ["broken.jpg", "broken.png"])
def test_a_damaged_picture_does_not_stop_the_folder_run(tmp_path, monkeypatch, capsys, filename):
    broken = tmp_path / filename
    good = tmp_path / "good.png"
    Image.new("RGB", (128, 128)).save(broken)
    data = broken.read_bytes()
    if broken.suffix == ".jpg":
        broken.write_bytes(data[:-30])
    else:
        # End the first IDAT after one byte, then give Pillow an invalid chunk name.
        start = data.index(b"IDAT")
        broken.write_bytes(data[: start - 4] + (1).to_bytes(4, "big") + data[start : start + 5] + bytes(12))
    with Image.open(broken) as image:
        assert image.size == (128, 128)  # The header opens. Decoding the pixels fails.
    Image.new("RGB", (4, 4)).save(good)
    # Process the broken file first regardless of filesystem ordering.
    iterdir = Path.iterdir
    monkeypatch.setattr(Path, "iterdir", lambda path: iter([broken, good]) if path == tmp_path else iterdir(path))

    negative.main([str(tmp_path)])

    assert f"Skipping {filename}" in capsys.readouterr().out
    assert not (tmp_path / "negative" / broken.name).exists()
    assert (tmp_path / "negative" / good.name).exists()


def test_skips_malformed_binary_metadata(tmp_path, monkeypatch, capsys):
    photo = tmp_path / "broken.jpg"
    Image.new("RGB", (4, 4)).save(photo)

    def bad_metadata(image, *, in_place):
        raise struct.error("incomplete metadata")

    monkeypatch.setattr(ImageOps, "exif_transpose", bad_metadata)
    assert negative.invert_one(photo, tmp_path / "negative") is False
    assert "Skipping broken.jpg: incomplete metadata" in capsys.readouterr().out


def test_skips_an_image_that_cannot_be_saved_with_its_extension(tmp_path, capsys):
    photo = tmp_path / "photo.unknown"
    Image.new("RGB", (4, 4)).save(photo, format="PNG")

    assert negative.invert_one(photo, tmp_path / "negative") is False
    assert "Skipping photo.unknown" in capsys.readouterr().out


def test_skips_non_image_files_instead_of_crashing(tmp_path, capsys):
    img = Image.new("RGB", (4, 4), color=(10, 20, 30))
    img.save(tmp_path / "pic.png")
    (tmp_path / "notes.txt").write_text("not an image")

    negative.main([str(tmp_path)])

    out_path = tmp_path / "negative" / "pic.png"
    assert out_path.exists()

    out = capsys.readouterr().out
    assert "Skipping notes.txt" in out
    assert "pic.png was changed to negative" in out


def test_no_folder_exits_with_usage_error():
    with pytest.raises(SystemExit) as exc_info:
        negative.main([])
    assert exc_info.value.code == 2


def test_prints_message_and_returns_when_path_does_not_exist(tmp_path, capsys):
    negative.main([str(tmp_path / "nope")])  # must not raise

    assert "does not exist" in capsys.readouterr().out


def test_single_file_creates_negative_in_parent_folder(tmp_path):
    img = Image.new("RGB", (4, 4), color=(10, 20, 30))
    pic_path = tmp_path / "pic.png"
    img.save(pic_path)

    negative.main([str(pic_path)])

    out_path = tmp_path / "negative" / "pic.png"
    assert out_path.exists()
    inverted = Image.open(out_path)
    assert inverted.getpixel((0, 0)) == (245, 235, 225)


def test_single_file_does_not_touch_sibling_files(tmp_path):
    img = Image.new("RGB", (4, 4), color=(10, 20, 30))
    target_path = tmp_path / "pic.png"
    img.save(target_path)
    sibling = Image.new("RGB", (4, 4), color=(1, 2, 3))
    sibling.save(tmp_path / "sibling.png")

    negative.main([str(target_path)])

    assert (tmp_path / "negative" / "pic.png").exists()
    assert not (tmp_path / "negative" / "sibling.png").exists()


def test_single_non_image_file_prints_message_without_creating_folder(tmp_path, capsys):
    text_path = tmp_path / "notes.txt"
    text_path.write_text("not an image")

    negative.main([str(text_path)])

    assert "Skipping notes.txt" in capsys.readouterr().out
    assert not (tmp_path / "negative").exists()
