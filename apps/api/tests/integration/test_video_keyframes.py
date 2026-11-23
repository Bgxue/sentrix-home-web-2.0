"""关键帧抽取：命令行形状、产物位置、失败判据（S8b T511）。

用假 subprocess：要钉的是「seek 用输入侧」「只取一帧」「产物落在哪」「失败了炸不炸」，
这些与机器上有没有 ffmpeg 无关（体例同 ``test_video_transcode.py``）。
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from sentrix.infrastructure.media.video_keyframes import FfmpegVideoKeyframeExtractor

PATCH_TARGET = "sentrix.infrastructure.media.video_keyframes.subprocess.run"


def _extractor(tmp_path: Path) -> FfmpegVideoKeyframeExtractor:
    return FfmpegVideoKeyframeExtractor(tmp_path)


def test_the_target_is_the_scene_slot_under_the_derived_video_root(tmp_path: Path):
    source = tmp_path / "in.mov"
    source.write_bytes(b"x")

    def fake_run(command, **kwargs):
        Path(command[-1]).write_bytes(b"jpg")
        return Mock(returncode=0, stdout="", stderr="")

    with patch(PATCH_TARGET, side_effect=fake_run):
        result = _extractor(tmp_path).extract(source, "asset_1", 3, 42.5)

    assert result == tmp_path / "derived" / "video" / "asset_1" / "scenes" / "003" / "kf_0001.jpg"
    assert result.is_file()


def test_the_command_seeks_before_the_input_and_takes_exactly_one_frame(tmp_path: Path):
    source = tmp_path / "in.mov"
    source.write_bytes(b"x")

    def fake_run(command, **kwargs):
        Path(command[-1]).write_bytes(b"jpg")
        return Mock(returncode=0, stdout="", stderr="")

    with patch(PATCH_TARGET, side_effect=fake_run) as run:
        _extractor(tmp_path).extract(source, "asset_1", 0, 30.0)

    command = run.call_args.args[0]
    assert command[0] == "ffmpeg"
    # ``-ss`` 必须在 ``-i`` 之前：输入侧 seek。放到后面 ffmpeg 会整段解码到该秒，
    # 一个几小时的录像就是几十分钟的等待——命令仍然正确，只是慢得不可用。
    assert command.index("-ss") < command.index("-i")
    assert command[command.index("-ss") + 1] == "30.000000000"
    assert command[command.index("-frames:v") + 1] == "1"
    assert command[command.index("-pix_fmt") + 1] == "yuvj420p"


def test_failure_raises_with_the_ffmpeg_stderr(tmp_path: Path):
    source = tmp_path / "in.mov"
    source.write_bytes(b"x")

    with (
        patch(PATCH_TARGET, return_value=Mock(returncode=1, stdout="", stderr="boom")),
        pytest.raises(RuntimeError, match="boom"),
    ):
        _extractor(tmp_path).extract(source, "asset_1", 0, 0.0)


def test_a_zero_exit_without_the_output_file_is_still_a_failure(tmp_path: Path):
    """ffmpeg 退出 0 但产物不在，同样是失败——只看退出码会交出一个不存在的路径。"""
    source = tmp_path / "in.mov"
    source.write_bytes(b"x")

    with (
        patch(PATCH_TARGET, return_value=Mock(returncode=0, stdout="", stderr="")),
        pytest.raises(RuntimeError),
    ):
        _extractor(tmp_path).extract(source, "asset_1", 0, 0.0)


def test_tail_time_is_not_rounded_past_the_last_frame(tmp_path: Path):
    def fake_run(command, **kwargs):
        assert command[command.index("-ss") + 1] == "13.179833333"
        Path(command[-1]).write_bytes(b"jpg")
        return Mock(returncode=0, stderr="")

    with patch(PATCH_TARGET, side_effect=fake_run):
        _extractor(tmp_path).extract(tmp_path / "in.mp4", "asset_1", 2, 13.179833333333333)


def test_tail_retry_uses_last_real_frame_and_publishes_only_success(tmp_path: Path):
    seeks = []

    def fake_run(command, **kwargs):
        seeks.append(command[command.index("-ss") + 1])
        if len(seeks) == 1:
            Path(command[-1]).write_bytes(b"")
            return Mock(returncode=0, stderr="empty output")
        Path(command[-1]).write_bytes(b"last-frame")
        return Mock(returncode=0, stderr="")

    with (
        patch(PATCH_TARGET, side_effect=fake_run),
        patch("sentrix.infrastructure.media.video_keyframes._last_frame_timestamp", return_value=13.179833),
    ):
        result = _extractor(tmp_path).extract(tmp_path / "in.mp4", "asset_1", 2, 13.18)

    assert seeks == ["13.180000000", "13.179833000"]
    assert result.read_bytes() == b"last-frame"
    assert not list(result.parent.glob(".pending-*"))


def test_failed_retry_preserves_published_frame_and_removes_partial_output(tmp_path: Path):
    target = tmp_path / "derived/video/asset_1/scenes/002/kf_0001.jpg"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"previous-good-frame")

    def fake_run(command, **kwargs):
        Path(command[-1]).write_bytes(b"partial")
        return Mock(returncode=1, stderr="encoder failed")

    with (
        patch(PATCH_TARGET, side_effect=fake_run),
        patch("sentrix.infrastructure.media.video_keyframes._last_frame_timestamp", return_value=13.179833),
        pytest.raises(RuntimeError, match="encoder failed"),
    ):
        _extractor(tmp_path).extract(tmp_path / "in.mp4", "asset_1", 2, 13.18)
    assert target.read_bytes() == b"previous-good-frame"
    assert not list(target.parent.glob(".pending-*"))


def test_an_ordinary_scene_failure_is_not_replaced_with_the_video_tail(tmp_path: Path):
    from sentrix.infrastructure.media.video_keyframes import _last_frame_timestamp

    with (
        patch(
            "sentrix.infrastructure.media.video_keyframes.run_ffprobe",
            return_value={
                "streams": [{"codec_type": "video", "duration": "30.448889", "avg_frame_rate": "30000/1001"}]
            },
        ),
        patch(PATCH_TARGET) as run,
    ):
        assert _last_frame_timestamp(tmp_path / "in.mp4", 10.0) is None
    run.assert_not_called()


def test_last_frame_probe_reads_actual_pts_with_stream_start_offset(tmp_path: Path):
    from sentrix.infrastructure.media.video_keyframes import _last_frame_timestamp

    with (
        patch(
            "sentrix.infrastructure.media.video_keyframes.run_ffprobe",
            return_value={
                "streams": [
                    {
                        "codec_type": "video",
                        "duration": "13.2132",
                        "start_time": "2",
                        "avg_frame_rate": "30000/1001",
                    }
                ]
            },
        ),
        patch(
            PATCH_TARGET,
            return_value=Mock(
                returncode=0,
                stdout='{"frames":['
                '{"best_effort_timestamp_time":"15.146467"},'
                '{"best_effort_timestamp_time":"15.179833"}]}',
            ),
        ),
    ):
        assert _last_frame_timestamp(tmp_path / "in.mp4", 13.18) == pytest.approx(13.179833)


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="requires FFmpeg")
@pytest.mark.parametrize("seek", [7 * 1001 / 30000, 8 * 1001 / 30000])
def test_real_ntsc_video_returns_last_frame_even_at_eof(tmp_path: Path, seek: float):
    """NTSC末帧四舍五入越界，以及请求EOF的恢复，都必须输出真正的末帧。"""
    source = tmp_path / "ntsc.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=96x64:rate=30000/1001",
            "-frames:v",
            "8",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(source),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    result = _extractor(tmp_path).extract(source, "asset_1", 0, seek)
    expected = tmp_path / "expected-last.jpg"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(source),
            "-vf",
            r"select=eq(n\,7),scale=iw*sar:ih,setsar=1",
            "-frames:v",
            "1",
            "-pix_fmt",
            "yuvj420p",
            "-q:v",
            "2",
            str(expected),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    assert result.read_bytes() == expected.read_bytes()
