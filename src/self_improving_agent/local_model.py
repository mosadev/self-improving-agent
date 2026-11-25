"""Opt-in inference on trusted local Transformers models and LoRA adapters.

No remote model downloads, remote code, or automatic GPU training occurs.
"""
from __future__ import annotations
from functools import lru_cache
from pathlib import Path


class LocalModelError(ValueError):
    pass


@lru_cache(maxsize=2)
def _load(model_path: str, adapter_path: str | None):
    if not Path(model_path).is_dir():
        raise LocalModelError("Local model directory not found")
    if adapter_path is not None and not Path(adapter_path).is_dir():
        raise LocalModelError("LoRA adapter directory not found")
    try:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
    except ImportError:
        raise LocalModelError("Install optional dependencies: pip install -e '.[training]'") from None
    tokenizer = AutoTokenizer.from_pretrained(
        model_path, local_files_only=True, trust_remote_code=False)
    model = AutoModelForCausalLM.from_pretrained(
        model_path, local_files_only=True, trust_remote_code=False)
    if adapter_path is not None:
        try:
            from peft import PeftModel
        except ImportError:
            raise LocalModelError("LoRA inference requires PEFT") from None
        model = PeftModel.from_pretrained(
            model, adapter_path, is_trainable=False, local_files_only=True)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model.to(device)
    model.eval()
    return tokenizer, model, device


def generate(spec, task: str, prompt: str, *, max_new_tokens: int = 128):
    from .engine import EngineError
    if spec.provider != "local-transformers":
        raise EngineError("Invalid local model provider")
    if not 1 <= max_new_tokens <= 512:
        raise EngineError("Invalid generation budget")
    tokenizer, model, device = _load(spec.model, spec.adapter_path)
    import torch
    sequence = "Instruction:\n" + prompt + "\nTask:\n" + task + "\nAnswer:\n"
    inputs = tokenizer(sequence, return_tensors="pt", truncation=True,
                       max_length=1024).to(device)
    input_len = inputs.input_ids.size(-1)
    with torch.no_grad():
        tokens = model.generate(**inputs, max_new_tokens=max_new_tokens,
                                do_sample=False,
                                pad_token_id=tokenizer.eos_token_id)
    answer_ids = tokens[0][input_len:]
    answer = tokenizer.decode(answer_ids, skip_special_tokens=True)
    return answer, "stop" if answer else "empty_response", {
        "prompt_tokens": input_len, "completion_tokens": len(answer_ids),
        "total_tokens": input_len + len(answer_ids)}
