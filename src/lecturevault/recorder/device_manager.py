from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


class AudioDeviceError(RuntimeError):
    """Raised when no usable input device can be resolved."""


class SoundDeviceUnavailableError(RuntimeError):
    """Raised when the optional runtime audio backend cannot be imported."""


@dataclass(frozen=True)
class InputDevice:
    device_id: int
    name: str
    hostapi: str
    max_input_channels: int
    default_sample_rate: float
    is_default: bool = False


@dataclass(frozen=True)
class RecordingDeviceSettings:
    device_id: int | None
    sample_rate: int
    channels: int
    dtype: str = "int16"


@dataclass(frozen=True)
class DeviceProbeResult:
    device: InputDevice
    usable: bool
    sample_rate: int | None
    error: str | None = None
    recommended: bool = False


class DeviceBackend(Protocol):
    def query_devices(self) -> list[dict[str, Any]]: ...

    def query_hostapis(self) -> list[dict[str, Any]]: ...

    def default_input_device(self) -> int | None: ...

    def check_input_settings(
        self,
        *,
        device: int | None,
        channels: int,
        samplerate: int,
        dtype: str,
    ) -> None: ...


class SoundDeviceBackend:
    """Thin adapter around python-sounddevice.

    Importing sounddevice is delayed until the backend is actually used so unit
    tests and non-recording LectureVault commands do not require an audio device.
    """

    def __init__(self) -> None:
        try:
            import sounddevice as sd
        except ImportError as exc:  # pragma: no cover - install-time/runtime path
            raise SoundDeviceUnavailableError(
                "sounddevice is not installed. Reinstall LectureVault with "
                "`pip install -e \".[dev]\"`."
            ) from exc
        self._sd = sd

    def query_devices(self) -> list[dict[str, Any]]:
        return [dict(item) for item in self._sd.query_devices()]

    def query_hostapis(self) -> list[dict[str, Any]]:
        return [dict(item) for item in self._sd.query_hostapis()]

    def default_input_device(self) -> int | None:
        value = self._sd.default.device
        if isinstance(value, (tuple, list)):
            value = value[0]
        try:
            device_id = int(value)
        except (TypeError, ValueError):
            return None
        return device_id if device_id >= 0 else None

    def check_input_settings(
        self,
        *,
        device: int | None,
        channels: int,
        samplerate: int,
        dtype: str,
    ) -> None:
        self._sd.check_input_settings(
            device=device,
            channels=channels,
            samplerate=samplerate,
            dtype=dtype,
        )

    def probe_input_stream(
        self,
        *,
        device: int | None,
        channels: int,
        samplerate: int,
        dtype: str,
    ) -> None:
        """Open and immediately close a real PortAudio stream.

        ``check_input_settings`` alone can report success for Windows endpoints
        that are still rejected by ``Pa_OpenStream`` (observed with WDM-KS on the
        reference laptop).  This probe catches that class of device-enumeration
        false positive before a lecture recording starts.
        """

        stream = self._sd.RawInputStream(
            samplerate=samplerate,
            device=device,
            channels=channels,
            dtype=dtype,
            callback=None,
        )
        stream.close()


class DeviceManager:
    HOST_API_PRIORITY = {
        "windows wasapi": 100,
        "windows directsound": 70,
        "mme": 60,
        "windows wdm-ks": 40,
    }

    def __init__(self, backend: DeviceBackend | None = None):
        self.backend = backend or SoundDeviceBackend()

    def list_input_devices(self) -> list[InputDevice]:
        devices = self.backend.query_devices()
        hostapis = self.backend.query_hostapis()
        default_id = self.backend.default_input_device()
        result: list[InputDevice] = []

        for device_id, raw in enumerate(devices):
            max_inputs = int(raw.get("max_input_channels", 0) or 0)
            if max_inputs <= 0:
                continue
            hostapi_index = raw.get("hostapi")
            hostapi_name = "unknown"
            if isinstance(hostapi_index, int) and 0 <= hostapi_index < len(hostapis):
                hostapi_name = str(hostapis[hostapi_index].get("name", "unknown"))
            result.append(
                InputDevice(
                    device_id=device_id,
                    name=str(raw.get("name", f"Device {device_id}")),
                    hostapi=hostapi_name,
                    max_input_channels=max_inputs,
                    default_sample_rate=float(raw.get("default_samplerate", 0.0) or 0.0),
                    is_default=device_id == default_id,
                )
            )
        return result

    def resolve_device(self, selector: int | str | None) -> InputDevice:
        devices = self.list_input_devices()
        if not devices:
            raise AudioDeviceError("No input-capable microphone device was found.")

        if selector is None or str(selector).strip().lower() in {"", "default"}:
            default = next((device for device in devices if device.is_default), None)
            if default is not None:
                return default
            return devices[0]

        if isinstance(selector, int) or str(selector).strip().isdigit():
            device_id = int(selector)
            match = next((device for device in devices if device.device_id == device_id), None)
            if match is None:
                raise AudioDeviceError(f"Input device id not found: {device_id}")
            return match

        needle = str(selector).strip().casefold()
        matches = [device for device in devices if needle in device.name.casefold()]
        if not matches:
            raise AudioDeviceError(f"No input device name contains: {selector!r}")
        if len(matches) > 1:
            labels = ", ".join(f"{d.device_id}:{d.name}" for d in matches)
            raise AudioDeviceError(
                f"Input device selector is ambiguous: {selector!r}. Matches: {labels}"
            )
        return matches[0]

    def _validate_settings(
        self,
        *,
        device: InputDevice,
        samplerate: int,
        channels: int,
        dtype: str,
    ) -> None:
        self.backend.check_input_settings(
            device=device.device_id,
            channels=channels,
            samplerate=samplerate,
            dtype=dtype,
        )
        probe = getattr(self.backend, "probe_input_stream", None)
        if probe is not None:
            probe(
                device=device.device_id,
                channels=channels,
                samplerate=samplerate,
                dtype=dtype,
            )

    def probe_input_device(
        self,
        device: InputDevice,
        *,
        requested_sample_rate: int = 48_000,
        channels: int = 1,
        dtype: str = "int16",
    ) -> DeviceProbeResult:
        rates = [int(requested_sample_rate)]
        native_rate = int(round(device.default_sample_rate))
        if native_rate > 0 and native_rate not in rates:
            rates.append(native_rate)

        errors: list[str] = []
        for sample_rate in rates:
            try:
                self._validate_settings(
                    device=device,
                    samplerate=sample_rate,
                    channels=channels,
                    dtype=dtype,
                )
                return DeviceProbeResult(
                    device=device,
                    usable=True,
                    sample_rate=sample_rate,
                )
            except Exception as exc:  # backend-specific error types vary
                errors.append(f"{sample_rate} Hz: {exc}")

        return DeviceProbeResult(
            device=device,
            usable=False,
            sample_rate=None,
            error="; ".join(errors) or "Unknown input-device failure",
        )

    def _preference_score(self, probe: DeviceProbeResult) -> int:
        if not probe.usable:
            return -100_000

        device = probe.device
        score = self.HOST_API_PRIORITY.get(device.hostapi.casefold(), 20)
        name = device.name.casefold()

        if device.is_default:
            score += 500
        if "microphone" in name:
            score += 50
        if "mic" in name:
            score += 10
        if "array" in name:
            score += 10
        if "soundwire" in name:
            score += 5

        # These are commonly loopback/output endpoints and are poor defaults for
        # a classroom capture workflow even if PortAudio can technically open them.
        if "stereo mix" in name or "stereomix" in name:
            score -= 500
        if "speaker" in name or "output" in name:
            score -= 300

        return score

    def list_probed_input_devices(
        self,
        *,
        requested_sample_rate: int = 48_000,
        channels: int = 1,
        dtype: str = "int16",
    ) -> list[DeviceProbeResult]:
        probes = [
            self.probe_input_device(
                device,
                requested_sample_rate=requested_sample_rate,
                channels=channels,
                dtype=dtype,
            )
            for device in self.list_input_devices()
        ]
        usable = [probe for probe in probes if probe.usable]
        recommended_id: int | None = None
        if usable:
            recommended_id = max(usable, key=self._preference_score).device.device_id

        return [
            DeviceProbeResult(
                device=probe.device,
                usable=probe.usable,
                sample_rate=probe.sample_rate,
                error=probe.error,
                recommended=probe.device.device_id == recommended_id,
            )
            for probe in probes
        ]

    def recommended_input_device(
        self,
        *,
        requested_sample_rate: int = 48_000,
        channels: int = 1,
        dtype: str = "int16",
    ) -> DeviceProbeResult:
        probes = self.list_probed_input_devices(
            requested_sample_rate=requested_sample_rate,
            channels=channels,
            dtype=dtype,
        )
        recommended = next((probe for probe in probes if probe.recommended), None)
        if recommended is None:
            details = "; ".join(
                f"{p.device.device_id}:{p.device.name}: {p.error}" for p in probes
            )
            raise AudioDeviceError(f"No usable input device was found. {details}")
        return recommended

    def resolve_recording_settings(
        self,
        *,
        selector: int | str | None = None,
        requested_sample_rate: int = 48_000,
        channels: int = 1,
        dtype: str = "int16",
    ) -> tuple[InputDevice, RecordingDeviceSettings]:
        if channels != 1:
            raise AudioDeviceError("LectureVault records mono audio only (channels=1).")

        is_default_selector = selector is None or str(selector).strip().lower() in {"", "default"}
        if is_default_selector:
            recommended = self.recommended_input_device(
                requested_sample_rate=requested_sample_rate,
                channels=channels,
                dtype=dtype,
            )
            device = recommended.device
            assert recommended.sample_rate is not None
            return device, RecordingDeviceSettings(
                device_id=device.device_id,
                sample_rate=recommended.sample_rate,
                channels=channels,
                dtype=dtype,
            )

        device = self.resolve_device(selector)
        if device.max_input_channels < channels:
            raise AudioDeviceError(
                f"Device {device.device_id} supports only {device.max_input_channels} input channel(s)."
            )

        probe = self.probe_input_device(
            device,
            requested_sample_rate=requested_sample_rate,
            channels=channels,
            dtype=dtype,
        )
        if not probe.usable or probe.sample_rate is None:
            raise AudioDeviceError(
                f"Could not open input device {device.device_id} ({device.name}) with "
                f"supported settings. {probe.error}"
            )

        return device, RecordingDeviceSettings(
            device_id=device.device_id,
            sample_rate=probe.sample_rate,
            channels=channels,
            dtype=dtype,
        )
