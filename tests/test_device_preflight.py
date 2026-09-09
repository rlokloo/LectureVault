from lecturevault.recorder.device_manager import DeviceManager


class ProbeBackend:
    def query_devices(self):
        return [
            {
                "name": "Legacy Microphone",
                "max_input_channels": 2,
                "default_samplerate": 44100.0,
                "hostapi": 0,
            },
            {
                "name": "Microphone Array (SoundWire Audio)",
                "max_input_channels": 2,
                "default_samplerate": 48000.0,
                "hostapi": 1,
            },
            {
                "name": "Input (AMD SoundWire Streaming Microphone)",
                "max_input_channels": 2,
                "default_samplerate": 48000.0,
                "hostapi": 2,
            },
        ]

    def query_hostapis(self):
        return [
            {"name": "MME"},
            {"name": "Windows WASAPI"},
            {"name": "Windows WDM-KS"},
        ]

    def default_input_device(self):
        return None

    def check_input_settings(self, *, device, channels, samplerate, dtype):
        assert channels == 1
        assert dtype == "int16"

    def probe_input_stream(self, *, device, channels, samplerate, dtype):
        if device == 2:
            raise RuntimeError("Invalid device [PaErrorCode -9996]")


def test_probe_filters_unopenable_endpoint_and_recommends_wasapi():
    manager = DeviceManager(ProbeBackend())
    probes = manager.list_probed_input_devices()

    by_id = {probe.device.device_id: probe for probe in probes}
    assert by_id[2].usable is False
    assert "-9996" in (by_id[2].error or "")
    assert by_id[1].usable is True
    assert by_id[1].recommended is True

    device, settings = manager.resolve_recording_settings(selector="default")
    assert device.device_id == 1
    assert settings.sample_rate == 48000
