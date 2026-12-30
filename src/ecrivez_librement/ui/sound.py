"""Crisp commit sound feedback with built-in synthesized presets, custom audio files, and hook interface."""

from __future__ import annotations

import array
import hashlib
import io
import math
import sys
import tempfile
import wave
from pathlib import Path
from typing import Callable

from ..config import AppConfig

IS_WINDOWS = sys.platform == "win32"

SOUND_DING = "ding"
SOUND_CRYSTAL = "crystal"
SOUND_POP = "pop"
SOUND_CUSTOM = "custom"
SOUND_NONE = "none"

SOUND_PRESETS: tuple[str, ...] = (
    SOUND_DING,
    SOUND_CRYSTAL,
    SOUND_POP,
    SOUND_CUSTOM,
    SOUND_NONE,
)

_SOUNDS_DIR = Path(__file__).resolve().parent.parent / "assets" / "sounds"
_SAMPLE_RATE = 44100
# 220ms sub-audible (-58 dB) USB-DAC / Bluetooth / HDMI speaker wake-up lead-in
# Prevents hardware auto-mute gates (e.g. Edifier USB speakers) from swallowing the initial "Ding!" transient.
_DAC_WAKEUP_SEC = 0.22

# Public extension hook: external plugins/scripts can register custom commit sound handlers.
# Signature: handler(config: AppConfig) -> bool (return True if handled to override default playback)
SoundHook = Callable[[AppConfig], bool]
_CUSTOM_HOOKS: list[SoundHook] = []

# Cache raw PCM bytes & preloaded Qt QSoundEffect instances for zero-latency WASAPI playback
_WAV_CACHE: dict[str, bytes] = {}
_QT_EFFECT_CACHE: dict[str, object] = {}
# Keep QMediaPlayer references alive during async playback for non-WAV files (.mp3/.ogg/.flac/.m4a)
_ACTIVE_QT_PLAYER = None
_ACTIVE_QT_AUDIO = None


def register_commit_sound_hook(hook: SoundHook) -> None:
    """Register a custom callback invoked on successful text commit."""
    if hook not in _CUSTOM_HOOKS:
        _CUSTOM_HOOKS.append(hook)


def clear_commit_sound_hooks() -> None:
    """Clear registered custom sound hooks (mainly for testing)."""
    _CUSTOM_HOOKS.clear()


def _encode_pcm16_wav(
    samples: list[float],
    sample_rate: int = _SAMPLE_RATE,
    dac_wakeup_sec: float = _DAC_WAKEUP_SEC,
) -> bytes:
    peak = max((abs(s) for s in samples), default=1.0)
    norm = 0.90 / peak if peak > 1e-6 else 1.0

    # Prepend sub-audible (-58 dB, ~±32 LSB) wake-up lead-in so sleeping USB/BT/HDMI DACs
    # unmute cleanly BEFORE the crisp 0.2ms strike transient begins.
    lead_n = max(0, int(round(dac_wakeup_sec * sample_rate)))
    lead_pcm: list[int] = []
    if lead_n > 0:
        for i in range(lead_n):
            t = i / sample_rate
            fade = min(1.0, i / 120.0)
            lead_pcm.append(int(round(fade * 32.0 * math.sin(2.0 * math.pi * 60.0 * t))))

    body_pcm = [
        max(-32767, min(32767, int(round(s * norm * 32767.0)))) for s in samples
    ]
    pcm = array.array("h", lead_pcm + body_pcm)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def synthesize_preset_wav(preset: str) -> bytes:
    """Synthesize a crisp, zero-click studio-quality 44.1kHz 16-bit WAV for built-in presets."""
    sr = _SAMPLE_RATE

    if preset == SOUND_CRYSTAL:
        dur = 0.42
        n = int(sr * dur)
        out = [0.0] * n
        notes = [
            (0.0, 1318.51, 2637.02, 0.55, 11.0),  # E6 + E7
            (0.068, 1975.53, 3951.07, 0.65, 9.5),  # B6 + B7
        ]
        for start_t, f1, f2, gain, decay in notes:
            start_i = int(start_t * sr)
            for i in range(start_i, n):
                dt = (i - start_i) / sr
                env = min(1.0, dt / 0.002) * math.exp(-decay * dt)
                val = (
                    0.72 * math.sin(2.0 * math.pi * f1 * dt)
                    + 0.22 * math.sin(2.0 * math.pi * f2 * dt) * math.exp(-8.0 * dt)
                    + 0.06 * math.sin(2.0 * math.pi * (f1 * 1.5) * dt) * math.exp(-16.0 * dt)
                )
                out[i] += gain * env * val
        return _encode_pcm16_wav(out, sr)

    if preset == SOUND_POP:
        dur = 0.11
        n = int(sr * dur)
        out = [0.0] * n
        phase = 0.0
        for i in range(n):
            dt = i / sr
            freq = 520.0 + 620.0 * (1.0 - math.exp(-34.0 * dt))
            phase += 2.0 * math.pi * freq / sr
            env = min(1.0, dt / 0.0015) * math.exp(-32.0 * dt)
            out[i] = env * (0.85 * math.sin(phase) + 0.15 * math.sin(2.0 * phase))
        return _encode_pcm16_wav(out, sr)

    # Default: SOUND_DING — iconic M1 Garand spring-steel clip "PING!" (清脆金属弹匣叮！)
    dur = 0.52
    n = int(sr * dur)
    out = [0.0] * n
    # Pure high-Q stamped spring-steel U-clip modes (zero muddy low-mid hum)
    partials = (
        (2940.0, 0.58, 6.2),   # Primary spring-steel ping (crisp high F#7)
        (2972.0, 0.28, 7.8),   # Coupled U-clip tine shimmer (32 Hz subtle steel ring)
        (4860.0, 0.38, 11.0),  # Bright metallic upper mode (~1.65x inharmonic)
        (6440.0, 0.28, 16.5),  # Razor steel sheen (~2.19x)
        (8650.0, 0.18, 25.0),  # Ultra-crisp metallic zing
    )
    # Deterministic metallic micro-impulse for the 0..5ms steel latch ejection "tk-"
    seed = 0x5A17C31
    for i in range(n):
        dt = i / sr
        attack = min(1.0, dt / 0.0002)
        s = 0.0
        for freq, amp, decay in partials:
            s += amp * math.exp(-decay * dt) * math.sin(2.0 * math.pi * freq * dt)
        if dt < 0.0055:
            seed = (seed * 1664525 + 1013904223) & 0xFFFFFFFF
            noise = (seed / 2147483648.0) - 1.0
            clack_env = math.exp(-dt / 0.0013)
            s += 0.42 * clack_env * noise * math.sin(2.0 * math.pi * 5800.0 * dt)
        out[i] = attack * s
    return _encode_pcm16_wav(out, sr)


def ensure_bundled_preset_wavs(target_dir: Path | None = None) -> list[Path]:
    """Write built-in WAV files to assets/sounds so users can also inspect or replace them."""
    out_dir = target_dir or _SOUNDS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for preset in (SOUND_DING, SOUND_CRYSTAL, SOUND_POP):
        p = out_dir / f"{preset}.wav"
        p.write_bytes(synthesize_preset_wav(preset))
        written.append(p)
    return written


def _scale_wav_volume(wav_bytes: bytes, volume: float) -> bytes:
    """Apply volume scaling (0.0..1.0) to a 16-bit PCM WAV buffer in memory."""
    vol = max(0.0, min(1.0, float(volume)))
    if vol >= 0.99:
        return wav_bytes
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as rf:
            params = rf.getparams()
            if params.sampwidth != 2:
                return wav_bytes
            raw = rf.readframes(params.nframes)
        samples = array.array("h")
        samples.frombytes(raw)
        for i in range(len(samples)):
            samples[i] = max(-32767, min(32767, int(round(samples[i] * vol))))
        out = io.BytesIO()
        with wave.open(out, "wb") as wf:
            wf.setparams(params)
            wf.writeframes(samples.tobytes())
        return out.getvalue()
    except Exception:
        return wav_bytes


def _load_preset_wav(preset: str) -> bytes:
    cached = _WAV_CACHE.get(preset)
    if cached is not None:
        return cached
    disk_path = _SOUNDS_DIR / f"{preset}.wav"
    if disk_path.exists():
        data = disk_path.read_bytes()
    else:
        data = synthesize_preset_wav(preset)
    _WAV_CACHE[preset] = data
    return data


_PLAY_CACHE_DIR = Path(tempfile.gettempdir()) / "ecrivez_librement_sounds"


def _preset_wav_path(preset: str) -> Path:
    disk_path = _SOUNDS_DIR / f"{preset}.wav"
    if disk_path.exists():
        return disk_path
    _PLAY_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cached_path = _PLAY_CACHE_DIR / f"preset_{preset}.wav"
    if not cached_path.exists():
        cached_path.write_bytes(_load_preset_wav(preset))
    return cached_path


def _play_wav_via_qt_effect(wav_path: Path, volume: float) -> bool:
    """Play WAV through preloaded Qt WASAPI QSoundEffect (low latency, native volume, no WinMM lag)."""
    try:
        from PySide6.QtCore import QCoreApplication, QUrl
        from PySide6.QtMultimedia import QSoundEffect

        if QCoreApplication.instance() is None:
            return False

        key = str(wav_path.resolve())
        eff = _QT_EFFECT_CACHE.get(key)
        if eff is None:
            eff = QSoundEffect()
            eff.setLoopCount(1)
            eff.setSource(QUrl.fromLocalFile(key))
            _QT_EFFECT_CACHE[key] = eff

        eff.setVolume(max(0.0, min(1.0, float(volume))))
        if eff.status() == QSoundEffect.Status.Ready:
            if eff.isPlaying():
                eff.stop()
            eff.play()
            return True
        if eff.status() == QSoundEffect.Status.Loading:
            def _play_when_ready(e=eff) -> None:
                if e.status() == QSoundEffect.Status.Ready:
                    try:
                        e.statusChanged.disconnect(_play_when_ready)
                    except Exception:
                        pass
                    e.play()

            eff.statusChanged.connect(_play_when_ready)
            return True
    except Exception:
        pass
    return False


def warm_up_sound(config: AppConfig) -> None:
    """Preload the active WAV QSoundEffect into memory at startup so first commit has zero load lag."""
    preset = config.sound_preset or SOUND_DING
    if preset in (SOUND_DING, SOUND_CRYSTAL, SOUND_POP):
        wav_path = _preset_wav_path(preset)
    elif preset == SOUND_CUSTOM and config.custom_sound_path:
        wav_path = Path(config.custom_sound_path.strip())
        if not wav_path.exists() or wav_path.suffix.lower() != ".wav":
            return
    else:
        return

    try:
        from PySide6.QtCore import QCoreApplication, QUrl
        from PySide6.QtMultimedia import QSoundEffect

        if QCoreApplication.instance() is None:
            return
        key = str(wav_path.resolve())
        if key not in _QT_EFFECT_CACHE:
            eff = QSoundEffect()
            eff.setLoopCount(1)
            eff.setSource(QUrl.fromLocalFile(key))
            eff.setVolume(max(0.0, min(1.0, float(config.sound_volume))))
            _QT_EFFECT_CACHE[key] = eff
    except Exception:
        pass


def _play_wav_bytes_async(wav_bytes: bytes, volume: float) -> bool:
    if not IS_WINDOWS or volume <= 0.0:
        return False
    try:
        import winsound

        vol_pct = max(1, min(100, int(round(float(volume) * 100))))
        digest = hashlib.blake2b(wav_bytes, digest_size=8).hexdigest()
        _PLAY_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_path = _PLAY_CACHE_DIR / f"{digest}_{len(wav_bytes)}_{vol_pct}.wav"
        if not cache_path.exists():
            scaled = _scale_wav_volume(wav_bytes, vol_pct / 100.0)
            tmp_path = cache_path.with_suffix(".tmp")
            tmp_path.write_bytes(scaled)
            tmp_path.replace(cache_path)

        # Fallback path when no Qt app is running (headless scripts/tests)
        winsound.PlaySound(
            str(cache_path),
            winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
        )
        return True
    except Exception:
        return False


def _play_audio_file_async(file_path: Path, volume: float) -> bool:
    if not file_path.exists() or volume <= 0.0:
        return False
    suffix = file_path.suffix.lower()
    if suffix == ".wav":
        if _play_wav_via_qt_effect(file_path, volume):
            return True
        if IS_WINDOWS:
            try:
                return _play_wav_bytes_async(file_path.read_bytes(), volume)
            except Exception:
                pass

    # For .mp3 / .ogg / .flac / .m4a (or non-Windows), use PySide6 QtMultimedia
    try:
        from PySide6.QtCore import QUrl
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

        global _ACTIVE_QT_PLAYER, _ACTIVE_QT_AUDIO
        if _ACTIVE_QT_PLAYER is None:
            _ACTIVE_QT_PLAYER = QMediaPlayer()
            _ACTIVE_QT_AUDIO = QAudioOutput()
            _ACTIVE_QT_PLAYER.setAudioOutput(_ACTIVE_QT_AUDIO)
        _ACTIVE_QT_AUDIO.setVolume(max(0.0, min(1.0, float(volume))))
        _ACTIVE_QT_PLAYER.stop()
        _ACTIVE_QT_PLAYER.setSource(QUrl.fromLocalFile(str(file_path.resolve())))
        _ACTIVE_QT_PLAYER.play()
        return True
    except Exception:
        return False


def play_commit_sound(
    config: AppConfig,
    *,
    preset_override: str | None = None,
    custom_path_override: str | None = None,
    volume_override: float | None = None,
) -> bool:
    """Play commit confirmation sound according to config (with optional preview overrides)."""
    for hook in list(_CUSTOM_HOOKS):
        try:
            if hook(config):
                return True
        except Exception:
            pass

    preset = preset_override if preset_override is not None else (config.sound_preset or SOUND_DING)
    volume = volume_override if volume_override is not None else float(config.sound_volume)
    custom_path = custom_path_override if custom_path_override is not None else (config.custom_sound_path or "")

    if preset == SOUND_NONE or volume <= 0.01:
        return False

    if preset == SOUND_CUSTOM:
        path = Path(custom_path.strip()) if custom_path.strip() else None
        if path is not None and path.exists():
            return _play_audio_file_async(path, volume)
        preset = SOUND_DING

    if preset not in (SOUND_DING, SOUND_CRYSTAL, SOUND_POP):
        preset = SOUND_DING

    wav_path = _preset_wav_path(preset)
    if _play_wav_via_qt_effect(wav_path, volume):
        return True
    return _play_wav_bytes_async(_load_preset_wav(preset), volume)
