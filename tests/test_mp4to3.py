from pathlib import Path

import pytest

from cases.webs import mp4to3
from core.programs import find_program


@pytest.fixture(autouse=True)
def ffmpeg_on_path_or_not(monkeypatch):
    """CI has no ffmpeg: fall back to the bare name for the mocked runs."""
    monkeypatch.setattr(mp4to3, "require_program", lambda name, hint="": find_program(name) or name)


def test_no_folder_exits_with_usage_error():
    with pytest.raises(SystemExit) as exc_info:
        mp4to3.main([])
    assert exc_info.value.code == 2


def test_extracts_audio_for_each_mp4_in_folder(tmp_path, monkeypatch):
    (tmp_path / "song1.mp4").write_bytes(b"")
    (tmp_path / "song2.Mp4").write_bytes(b"")
    (tmp_path / "notes.mov").touch()
    (tmp_path / "folder.mp4").mkdir()

    calls = []
    monkeypatch.setattr(
        mp4to3,
        "extract_audio",
        lambda input_path, output_path: calls.append((str(input_path), output_path)),
    )
    mp4to3.main([str(tmp_path)])

    assert len(calls) == 2
    names = {Path(c[0]).name for c in calls}
    assert names == {"song1.mp4", "song2.Mp4"}

    expected_audio_dir = Path(f"{tmp_path} - audio")
    for _input_path, output_path in calls:
        assert Path(output_path).parent == expected_audio_dir
        assert output_path.endswith(".mp3")


def test_prints_message_and_returns_when_path_does_not_exist(tmp_path, capsys):
    mp4to3.main([str(tmp_path / "nope")])  # must not raise

    assert "does not exist" in capsys.readouterr().out


@pytest.mark.parametrize("filename", ["song.mp4", "song.MP4", "song.mp4.backup.mp4"])
def test_single_file_extracts_audio_into_sibling_audio_folder(tmp_path, monkeypatch, filename):
    video_dir = tmp_path / "Videos"
    video_dir.mkdir()
    video_path = video_dir / filename
    video_path.write_bytes(b"")

    calls = []
    monkeypatch.setattr(
        mp4to3,
        "extract_audio",
        lambda input_path, output_path: calls.append((str(input_path), output_path)),
    )

    mp4to3.main([str(video_path)])

    assert len(calls) == 1
    input_path, output_path = calls[0]
    assert Path(input_path) == video_path
    assert Path(output_path) == Path(f"{video_dir} - audio") / f"{video_path.stem}.mp3"


def test_single_file_does_not_process_sibling_mp4_files(tmp_path, monkeypatch):
    video_dir = tmp_path / "Videos"
    video_dir.mkdir()
    target = video_dir / "song.mp4"
    target.write_bytes(b"")
    (video_dir / "other.mp4").write_bytes(b"")

    calls = []
    monkeypatch.setattr(
        mp4to3,
        "extract_audio",
        lambda input_path, output_path: calls.append(str(input_path)),
    )

    mp4to3.main([str(target)])

    assert calls == [str(target)]


def test_rejects_non_mp4_file_before_starting_ffmpeg(tmp_path, monkeypatch, capsys):
    video = tmp_path / "talk.mov"
    video.touch()
    monkeypatch.setattr(mp4to3, "extract_audio", lambda **kwargs: pytest.fail("unexpected extraction"))

    with pytest.raises(SystemExit) as exc_info:
        mp4to3.main([str(video)])

    assert exc_info.value.code != 0
    assert ".mp4" in capsys.readouterr().err
