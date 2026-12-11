"""Model manager: ollama.com page parsing and install-name checks (no network needed)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app import models  # noqa: E402

PAGE = """<ul>
<li x-test-model><a href="/library/qwen2.5"><span x-test-search-response-title>qwen2.5</span>
<p>Qwen2.5 models are pretrained on Alibaba&#39;s latest large-scale dataset.</p>
<span x-test-capability>tools</span><span x-test-size>3b</span><span x-test-size>7b</span><span x-test-pull-count>20.1M</span></a></li>
<li><a href="/library/big-cloud"><span>big-cloud</span><p>A very large model that only runs in the cloud service.</p><span>tools</span><span>cloud</span></a></li>
<li><a href="/library/nomic-embed-text"><span>nomic-embed-text</span><p>A high-performing open embedding model with a large context.</p><span>embedding</span></a></li>
</ul>"""


def test_parse_library():
    r = {x["name"]: x for x in models.parse_library(PAGE)}
    assert r["qwen2.5"]["sizes"] == ["3b", "7b"] and r["qwen2.5"]["pulls"] == "20.1M"
    assert "Alibaba's" in r["qwen2.5"]["description"]
    assert r["big-cloud"]["cloud_only"] and not r["qwen2.5"]["cloud_only"]
    assert r["nomic-embed-text"]["embedding"]


def test_names_and_flags():
    assert models.valid_name("qwen2.5:7b") and models.valid_name("library/llama3.2:3b")
    assert not models.valid_name("rm -rf /") and not models.valid_name("a;b")
    assert models.is_cloud({"name": "deepseek-v4.1-flash:cloud"}) and not models.is_cloud({"name": "qwen2.5:7b"})
    assert models.is_embedding({"name": "x", "details": {"family": "nomic-bert"}})
    assert models.same_model("gemma3", "gemma3:latest")
