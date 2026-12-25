"""Audio/video planning, probing and real FFmpeg conversions."""

from __future__ import annotations

import asyncio
import math
import struct
import subprocess
import wave
from pathlib import Path

import pytest
from PIL import Image

from app.core.capabilities import Losslessness, Preset, load_capabilities
from app.core.config import Settings, get_settings
from app.core.errors import ConversionFailed
from app.domain.plans import build_plan
from app.media.av_options import AVSettings, build_av_settings
from app.media.av_probe import pcm_sha256, probe_av, verify_av_output
from app.media.av_runner import build_av_argv, run_av_conversion
from app.media.tools import resolve_binary


def _write_wav(path: Path, *, seconds: float = 1.0) -> None:
    rate = 44_100
    with wave.open(str(path), "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(rate)
        frames = bytearray()
        for index in range(int(rate * seconds)):
            sample = int(12_000 * math.sin(2 * math.pi * 440 * index / rate))
            frames += struct.pack("<h", sample)
        fh.writeframes(bytes(frames))


def _require_tools() -> tuple[str, str]:
    settings = get_settings()
    ffmpeg = resolve_binary(settings.ffmpeg_path)
    ffprobe = resolve_binary(settings.ffprobe_path)
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg/ffprobe are not available")
    return ffmpeg, ffprobe


def _make_mp4(path: Path, frame: Path, audio: Path) -> None:
    ffmpeg, _ = _require_tools()
    result = subprocess.run(  # noqa: S603 - test fixture uses a fixed argv
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-loop",
            "1",
            "-framerate",
            "10",
            "-i",
            str(frame),
            "-i",
            str(audio),
            "-t",
            "1",
            "-shortest",
            "-c:v",
            "mpeg4",
            "-q:v",
            "5",
            "-c:a",
            "aac",
            "-b:a",
            "96k",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.skip(f"test fixture encoder unavailable: {result.stderr[-300:]}")


@pytest.fixture(scope="module")
def document():
    return load_capabilities(Settings(environment="test"))


def _preset(document, preset_id: str) -> Preset:
    return next(preset for preset in document.presets if preset.id == preset_id)


def _category_available(document, category_id: str) -> bool:
    return any(
        category.id == category_id and category.available for category in document.categories
    )


def test_av_settings_use_allowlisted_codecs_and_clamp_numbers(document) -> None:
    wild = Preset(
        id="wild",
        label="Wild",
        description="out of range",
        params={
            "audio": {"audio_bitrate_kbps": 99_999, "x264_crf": -5, "x264_preset": "rm -rf /"},
            "video": {"x264_crf": 999, "x264_preset": "rm -rf /"},
        },
    )
    audio = build_av_settings(
        wild,
        category="audio",
        target="flac",
        losslessness=Losslessness.LOSSLESS,
        strip_metadata=True,
    )
    assert audio.audio_codec == "flac"
    assert audio.audio_bitrate_kbps == 512
    assert audio.mode == "transcode"

    video = build_av_settings(
        wild,
        category="video",
        target="webm",
        losslessness=Losslessness.LOSSY,
        strip_metadata=True,
    )
    assert video.video_codec == "libvpx-vp9"
    assert video.audio_codec == "libopus"
    assert video.crf == 51
    assert video.encoder_preset == "medium"


def test_copy_plan_has_no_codec_rewrite(document) -> None:
    if not _category_available(document, "video"):
        pytest.skip("audio/video is disabled")
    probe = {
        "format_id": "mp4",
        "mime": "video/mp4",
        "category": "video",
        "duration_seconds": 1.0,
        "size_bytes": 100,
        "format_name": "mov,mp4",
        "has_video": True,
        "has_audio": True,
        "video": ({"codec": "h264", "width": 320, "height": 240},),
        "audio": ({"codec": "aac", "sample_rate": 44100, "channels": 2},),
    }
    result = build_plan(document, source="mp4", target="mkv", preset_id="original", probe=probe)
    assert result.mode == "copy"
    assert result.losslessness is Losslessness.COPY
    assert isinstance(result.save, AVSettings)
    assert result.save.video_codec is None
    argv = build_av_argv("ffmpeg", Path("in.mp4"), Path("out.mkv"), result.save)
    assert "-c" in argv and argv[argv.index("-c") + 1] == "copy"
    assert "libx264" not in argv


def test_audio_plan_and_argv_are_audio_only(document) -> None:
    if not _category_available(document, "audio"):
        pytest.skip("audio is disabled")
    probe = {
        "format_id": "wav",
        "mime": "audio/wav",
        "category": "audio",
        "duration_seconds": 1.0,
        "size_bytes": 100,
        "format_name": "wav",
        "has_video": False,
        "has_audio": True,
        "video": (),
        "audio": (
            {
                "codec": "pcm_s16le",
                "sample_rate": 44100,
                "channels": 1,
                "bits_per_raw_sample": 16,
                "sample_fmt": "s16",
            },
        ),
    }
    result = build_plan(document, source="wav", target="flac", preset_id="balanced", probe=probe)
    assert result.losslessness is Losslessness.LOSSLESS
    assert isinstance(result.save, AVSettings)
    argv = build_av_argv("ffmpeg", Path("in.wav"), Path("out.flac"), result.save)
    assert "-vn" in argv
    assert argv[argv.index("-c:a") + 1] == "flac"
    assert "-c:v" not in argv


def test_audio_losslessness_is_downgraded_for_32_bit_sources(document) -> None:
    if not _category_available(document, "audio"):
        pytest.skip("audio is disabled")
    probe = {
        "format_id": "wav",
        "mime": "audio/wav",
        "category": "audio",
        "duration_seconds": 1.0,
        "size_bytes": 100,
        "format_name": "wav",
        "has_video": False,
        "has_audio": True,
        "video": (),
        "audio": (
            {
                "codec": "pcm_s32le",
                "sample_rate": 44100,
                "channels": 1,
                "bits_per_raw_sample": 32,
                "sample_fmt": "s32",
            },
        ),
    }
    result = build_plan(document, source="wav", target="flac", preset_id="balanced", probe=probe)
    assert result.losslessness is Losslessness.NO_ADDITIONAL_LOSS
    assert any("more than 24 bits" in warning for warning in result.warnings)


def test_pcm_targets_use_24_bit_widths(document) -> None:
    if not _category_available(document, "audio"):
        pytest.skip("audio is disabled")
    for target, codec in (("wav", "pcm_s24le"), ("aiff", "pcm_s24be")):
        stream = {
            "codec": "flac",
            "sample_rate": 44100,
            "channels": 1,
            "bits_per_raw_sample": 24,
            "sample_fmt": "s32",
        }
        probe = {
            "format_id": "flac",
            "mime": "audio/flac",
            "category": "audio",
            "duration_seconds": 1.0,
            "size_bytes": 100,
            "format_name": "flac",
            "has_video": False,
            "has_audio": True,
            "video": (),
            "audio": (stream,),
        }
        result = build_plan(
            document, source="flac", target=target, preset_id="balanced", probe=probe
        )
        assert result.losslessness is Losslessness.LOSSLESS
        assert isinstance(result.save, AVSettings)
        assert result.save.audio_codec == codec


def test_wav_to_flac_to_wav_is_sample_identical(tmp_path: Path) -> None:
    _require_tools()
    document = load_capabilities(get_settings())
    if not _category_available(document, "audio"):
        pytest.skip("audio is disabled")
    source = tmp_path / "tone.wav"
    _write_wav(source)
    source_probe = probe_av(source, expected_format="wav")
    plan = build_plan(
        document,
        source="wav",
        target="flac",
        preset_id="balanced",
        probe=source_probe.as_dict(),
    )
    assert isinstance(plan.save, AVSettings)
    flac = tmp_path / "tone.flac"
    asyncio.run(
        run_av_conversion(
            src=source,
            dst=flac,
            settings=plan.save,
            duration_seconds=source_probe.duration_seconds,
            timeout_seconds=60,
            cancel_event=asyncio.Event(),
        )
    )
    assert pcm_sha256(source) == pcm_sha256(flac)
    verify_av_output(
        flac,
        source=source_probe,
        source_path=source,
        target="flac",
        target_category="audio",
        bit_exact_audio=True,
    )


def test_mp4_to_mkv_copies_codecs_and_duration(tmp_path: Path) -> None:
    _require_tools()
    document = load_capabilities(get_settings())
    if not _category_available(document, "video"):
        pytest.skip("video is disabled")
    wav = tmp_path / "tone.wav"
    _write_wav(wav)
    frame = tmp_path / "frame.png"
    Image.new("RGB", (160, 120), (12, 80, 160)).save(frame)
    source = tmp_path / "source.mp4"
    _make_mp4(source, frame, wav)
    source_probe = probe_av(source, expected_format="mp4")
    plan = build_plan(
        document,
        source="mp4",
        target="mkv",
        preset_id="original",
        probe=source_probe.as_dict(),
    )
    assert isinstance(plan.save, AVSettings)
    output = tmp_path / "copy.mkv"
    asyncio.run(
        run_av_conversion(
            src=source,
            dst=output,
            settings=plan.save,
            duration_seconds=source_probe.duration_seconds,
            timeout_seconds=60,
            cancel_event=asyncio.Event(),
        )
    )
    output_probe = verify_av_output(
        output,
        source=source_probe,
        source_path=source,
        target="mkv",
        target_category="video",
        copy_streams=True,
    )
    assert output_probe.video[0]["codec"] == source_probe.video[0]["codec"]
    assert output_probe.audio[0]["codec"] == source_probe.audio[0]["codec"]


def test_probe_enforces_duration_limit(tmp_path: Path) -> None:
    _require_tools()
    source = tmp_path / "one-second.wav"
    _write_wav(source, seconds=1.0)
    with pytest.raises(ConversionFailed) as caught:
        probe_av(source, expected_format="wav", max_duration_seconds=0.1)
    assert caught.value.code == "FILE_TOO_LARGE"


def test_probe_rejects_a_container_without_the_expected_media(tmp_path: Path) -> None:
    _require_tools()
    source = tmp_path / "tone.wav"
    _write_wav(source)
    with pytest.raises(ConversionFailed):
        probe_av(source, expected_format="mp4")


def test_without_ffmpeg_the_categories_are_disabled(tmp_path: Path) -> None:
    settings = Settings(
        environment="test",
        ffmpeg_path=str(tmp_path / "missing-ffmpeg"),
        ffprobe_path=str(tmp_path / "missing-ffprobe"),
    )
    document = load_capabilities(settings)
    for category in document.categories:
        if category.id in {"audio", "video"}:
            assert category.available is False
            assert category.reason and "FFmpeg" in category.reason
