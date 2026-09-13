from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from lecturevault.visual.openai_vision import OpenAIVisualAnalyzer


class FakeResponses:
    def __init__(self):
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        payload = {
            "visual_type": "plot",
            "summary": "An ACF plot with a decaying pattern.",
            "qualitative_observations": ["Bars decay across lags."],
            "labels": ["Lag", "ACF"],
            "exact_values": [],
            "lecture_relevance": "Illustrates autocorrelation decay.",
            "uncertainty_notes": [],
        }
        return SimpleNamespace(
            output_text=json.dumps(payload),
            usage=SimpleNamespace(input_tokens=300, output_tokens=80),
            id="resp_test",
        )


class FakeClient:
    def __init__(self):
        self.responses = FakeResponses()


def test_openai_visual_analyzer_uses_image_and_structured_output(tmp_path: Path):
    image = tmp_path / "slide.png"
    Image.new("RGB", (800, 450), "white").save(image)
    client = FakeClient()
    analyzer = OpenAIVisualAnalyzer(
        model="gpt-5.6-terra", api_key_env="OPENAI_API_KEY",
        timeout_sec=30, max_retries=0, client=client,
    )
    payload, input_tokens, output_tokens, request_id = analyzer.analyze(
        image_path=image, context_text="Autocorrelation Function", resource_name="slides.pptx",
        locator={"slide": 5},
    )
    assert payload["visual_type"] == "plot"
    assert input_tokens == 300 and output_tokens == 80
    assert request_id == "resp_test"
    assert client.responses.kwargs["model"] == "gpt-5.6-terra"
    content = client.responses.kwargs["input"][0]["content"]
    assert content[1]["type"] == "input_image"
    assert content[1]["image_url"].startswith("data:image/png;base64,")
    assert client.responses.kwargs["text"]["format"]["type"] == "json_schema"
