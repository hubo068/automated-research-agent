"""Small, platform-owned CPU probe. The remote process never imports submitted code."""
import json
import shlex

from model_hub import ModelFailure

PROBE = r'''
import os, sys, json, shutil, re
from pathlib import Path
os.environ.update(CUDA_VISIBLE_DEVICES="", HIP_VISIBLE_DEVICES="", ROCR_VISIBLE_DEVICES="",
                  HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                  HF_DATASETS_OFFLINE="1", TOKENIZERS_PARALLELISM="false")
path, request = Path(sys.argv[1]), json.loads(sys.argv[2])
def fail(message, code="MODEL_VERIFICATION_FAILED"):
    print("ASSET_CHECK " + json.dumps({"error": message, "code": code}))
    sys.exit(1)
def checked(name):
    item = path / name
    if not item.is_file() or item.stat().st_size == 0:
        fail("缺少或未完整写入 " + name)
    return item
def metadata(name):
    item = checked(name)
    if item.stat().st_size > 32000000:
        fail("索引或配置文件异常。")
    return json.loads(item.read_text(encoding="utf-8"))
def inspect():
    if request.get("space"):
        return {"freeBytes": shutil.disk_usage(path).free}
    parts = request["components"]
    if "checkpoint" in parts:
        if not path.is_file() or not path.stat().st_size:
            fail("权重文件不存在或为空。")
        if path.suffix != ".safetensors":
            fail("不自动反序列化非 safetensors 检查点，请审核后转换并更新代码。")
        from safetensors import safe_open
        with safe_open(str(path), framework="pt", device="cpu") as data:
            if not data.keys():
                fail("检查点没有权重。")
        return {"bytes": path.stat().st_size, "load": "CPU 离线打开检查点"}
    if not path.is_dir():
        fail("找不到模型目录，请重新定位。")
    config = metadata("config.json") if "config" in parts else {}
    multimodal = "vision_config" in config and ("text_config" in config or "image_token_id" in config)
    if multimodal and "weights" in parts:
        parts = list(set(parts) | {"tokenizer", "processor"})
    weights = []
    if "weights" in parts:
        if (path / "model.safetensors.index.json").exists():
            index = metadata("model.safetensors.index.json")["weight_map"]
            if not isinstance(index, dict) or not index:
                fail("权重索引为空。")
            for name in sorted(set(index.values())):
                if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*\.safetensors", name):
                    fail("权重分片名称无效。")
                weights.append(checked(name))
        else:
            weights = [checked("model.safetensors")]
    if "tokenizer" in parts:
        if not any((path / name).is_file() and (path / name).stat().st_size for name in
                ("tokenizer.json", "vocab.txt", "vocab.json", "spiece.model", "tokenizer.model", "sentencepiece.bpe.model", "tekken.json", "qwen.tiktoken")):
            fail("缺少分词器词表。")
        if (path / "tokenizer_config.json").exists():
            metadata("tokenizer_config.json")
    if "processor" in parts:
        present = [name for name in ("preprocessor_config.json", "processor_config.json",
                   "feature_extractor_config.json") if (path / name).is_file()]
        if not present:
            fail("缺少处理器配置。")
        if config.get("model_type") == "qwen3_vl" or (path / "video_preprocessor_config.json").exists():
            present.append("video_preprocessor_config.json")
        for name in present:
            if not isinstance(metadata(name), dict):
                fail("处理器配置格式异常。")
    import transformers as lib
    options = dict(local_files_only=True, trust_remote_code=False)
    if "config" in parts:
        lib.AutoConfig.from_pretrained(str(path), **options)
    if "tokenizer" in parts:
        lib.AutoTokenizer.from_pretrained(str(path), **options)
    if "processor" in parts:
        proc = lib.AutoImageProcessor if any("ImageProcessor" in name for name in request["loaders"]) else lib.AutoProcessor
        proc.from_pretrained(str(path), **options)
    if weights:
        from safetensors import safe_open
        for shard in weights:
            with safe_open(str(shard), framework="pt", device="cpu") as data:
                if not data.keys():
                    fail("权重文件为空。")
                present = set(data.keys())
                if (path / "model.safetensors.index.json").exists() and present != {
                        key for key, name in index.items() if name == shard.name}:
                    fail("权重文件与分片索引不符。")
        loaders = {name.split(".")[-2] for name in request["loaders"] if name.endswith(".from_pretrained")
                   and re.fullmatch(r"AutoModel[A-Za-z0-9]*|[A-Za-z0-9_]+For(?:CausalLM|ConditionalGeneration)", name.split(".")[-2])}
        if not loaders:
            loaders = {"AutoModelForImageTextToText" if multimodal else "AutoModel"}
        for name in loaders:
            model, info = getattr(lib, name).from_pretrained(str(path), use_safetensors=True, output_loading_info=True,
                                                            torch_dtype="auto", **options)
            if info.get("missing_keys") or info.get("mismatched_keys"):
                fail("存在缺失或形状不符的权重，请核对模型类别和版本。")
            del model
    return {"bytes": sum(p.stat().st_size for p in path.iterdir() if p.is_file()), "load": "CPU 离线加载通过"}
try:
    print("ASSET_CHECK " + json.dumps(inspect()))
except ImportError as exc:
    fail("所选 Python 环境缺少模型加载依赖，请检查 transformers、torch 和 safetensors。" + str(exc.name or "")[:60], "MODEL_ENVIRONMENT")
except (MemoryError, AttributeError) as exc:
    fail("请核对服务器内存及 transformers 是否支持该模型。" + type(exc).__name__, "MODEL_ENVIRONMENT")
except Exception as exc:
    fail("模型离线核验失败，请核对文件、格式及所选环境。" + type(exc).__name__)
'''


def check_remote(run, python, path, request):
    data = {}

    def capture(event):
        line = event.get("message", "")
        if line.startswith("ASSET_CHECK "):
            data.update(json.loads(line[12:]))
    command = "unset PYTHONHOME PYTHONPATH; exec " + shlex.join(
        [python, "-I", "-B", "-c", PROBE, path, json.dumps(request, ensure_ascii=True)])
    result = run(command, capture)
    if result != 0 or not data or data.get("error"):
        raise ModelFailure(data.get("code", "MODEL_ENVIRONMENT"),
                           data.get("error") or "无法完成 CPU 离线核验，请检查所选 Python 环境和服务器内存。")
    return data
