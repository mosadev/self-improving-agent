"""End-to-end optional CPU smoke test of actual local LoRA training.

No pretrained weights, downloaded datasets or provider credentials are needed.
Heavy PyTorch/Hugging Face dependencies are required; not part of normal CI.
"""
from pathlib import Path
import json
import tempfile

from self_improving_agent.model_training import TrainingConfig, train
from self_improving_agent.local_model import _load


def main() -> None:
    from transformers import GPT2Config, GPT2LMHeadModel, PreTrainedTokenizerFast
    from tokenizers import Tokenizer, models, pre_tokenizers

    with tempfile.TemporaryDirectory(prefix="agent-training-test-") as work:
        root = Path(work)
        model_root = root / "model"
        model_root.mkdir()
        terms = [
            "<pad>", "<eos>", "<unk>", "Instruction", "Answer", "What",
            "is", "2", "plus", "4", "?", "FINAL", "ANSWER", ":", "1", "N",
            "Convert", "12", "kN", "to", "12000", ".", "3", "5",
        ]
        vocab = {word: index for index, word in enumerate(terms)}
        tokenizer_engine = Tokenizer(models.WordLevel(vocab=vocab, unk_token="<unk>"))
        tokenizer_engine.pre_tokenizer = pre_tokenizers.Whitespace()
        tokenizer = PreTrainedTokenizerFast(
            tokenizer_object=tokenizer_engine, eos_token="<eos>",
            pad_token="<pad>", unk_token="<unk>")
        tokenizer.save_pretrained(model_root)
        model = GPT2LMHeadModel(GPT2Config(
            vocab_size=len(vocab), n_positions=128, n_ctx=128,
            n_embd=32, n_head=2, n_layer=1,
            bos_token_id=1, eos_token_id=1, pad_token_id=0))
        model.save_pretrained(model_root)

        sft = root / "sft.jsonl"
        sft.write_text(json.dumps({
            "split": "train", "verified": True,
            "instruction": "What is 2 plus 2 ?",
            "verified_response": "FINAL ANSWER : 4 1",
        }) + "\n")
        sft_result = train(TrainingConfig(
            "sft", str(model_root), str(sft),
            str(root / "sft-output"), steps=1, max_tokens=64),
            approved=True)
        assert Path(sft_result["adapter_path"]).is_dir()
        _load(str(model_root), sft_result["adapter_path"])

        rl = root / "rl.jsonl"
        rl.write_text(json.dumps({
            "split": "train", "instruction": "What is 2 plus 2 ?",
            "expected_number": "4", "expected_unit": "1",
            "abs_tolerance": "0",
        }) + "\n")
        rl_result = train(TrainingConfig(
            "grpo", str(model_root), str(rl),
            str(root / "rl-output"), steps=1, max_tokens=64, group_size=2),
            approved=True)
        assert Path(rl_result["adapter_path"]).is_dir()
        _load(str(model_root), rl_result["adapter_path"])
        print("SFT+group-relative RL smoke test completed (1 update each).")
        print("This verifies training execution, not learning quality or model safety.")


if __name__ == "__main__":
    main()
