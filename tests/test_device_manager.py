from lecturevault.recorder.device_manager import DeviceManager


class FakeDeviceBackend:
    def query_devices(self):
        return [
            {
                "name": "Speakers",
                "max_input_channels": 0,
                "default_samplerate": 48000.0,
                "hostapi": 0,
            },
            {
                "name": "Laptop Microphone",
                "max_input_channels": 2,
                "default_samplerate": 44100.0,
                "hostapi": 0,
            },
        ]

    def query_hostapis(self):
        return [{"name": "Windows WASAPI"}]

    def default_input_device(self):
        return 1

    def check_input_settings(self, *, device, channels, samplerate, dtype):
        if samplerate == 48000:
            raise RuntimeError("unsupported test rate")
        assert samplerate == 44100
        assert device == 1
        assert channels == 1
        assert dtype == "int16"


def test_lists_only_input_devices_and_falls_back_to_native_rate():
    manager = DeviceManager(FakeDeviceBackend())
    devices = manager.list_input_devices()
    assert len(devices) == 1
    assert devices[0].name == "Laptop Microphone"
    assert devices[0].is_default

    device, settings = manager.resolve_recording_settings(requested_sample_rate=48000)
    assert device.device_id == 1
    assert settings.sample_rate == 44100
    assert settings.channels == 1
