"""End-to-end optional CPU smoke test of actual local LoRA training.

No pretrained weights, downloaded datasets or provider credentials are needed.
Heavy PyTorch/Hugging Face dependencies are required; not part of normal CI.
"""
from pathlib import Path
import json
import tempfile

from self_improving_agent.model_training import TrainingConfig, train
from self_improving_agent.local_model import _load

def nll(tokenizer, model, instruction: str, expected: str) -> float:
    import torch
    model.eval()
    prefix = "Instruction:\n" + instruction + "\nAnswer:\n"
    prompt_ids = tokenizer(prefix, return_tensors="pt").input_ids
    answer_ids = tokenizer(expected, add_special_tokens=False, return_tensors="pt").input_ids
    tokens = torch.cat([prompt_ids, answer_ids], dim=1)
    labels = tokens.clone()
    labels[:, :prompt_ids.size(1)] = -100
    with torch.no_grad():
        result = model(input_ids=tokens, labels=labels)
    return float(result.loss.detach().cpu())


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
        train_prompt = "What is 2 plus 2 ?"
        train_response = "FINAL ANSWER : 4 1"
        heldout_prompt = "What is 2 plus 3 ?"
        heldout_response = "FINAL ANSWER : 5 1"
        before_train = nll(tokenizer, model, train_prompt, train_response)
        before_heldout = nll(tokenizer, model, heldout_prompt, heldout_response)

        sft = root / "sft.jsonl"
        sft.write_text(json.dumps({
            "split": "train", "verified": True,
            "instruction": "What is 2 plus 2 ?",
            "verified_response": "FINAL ANSWER : 4 1",
        }) + "\n")
        sft_result = train(TrainingConfig(
            "sft", str(model_root), str(sft),
            str(root / "sft-output"), steps=8, learning_rate=0.001,
            max_tokens=64),
            approved=True)
        assert Path(sft_result["adapter_path"]).is_dir()
        _, sft_model, _ = _load(str(model_root), sft_result["adapter_path"])
        after_train = nll(tokenizer, sft_model, train_prompt, train_response)
        after_heldout = nll(tokenizer, sft_model, heldout_prompt, heldout_response)
        assert sft_result["optimizer_updates_applied"] > 0, "SFT had no gradient updates"

        rl = root / "rl.jsonl"
        rl.write_text(json.dumps({
            "split": "train", "instruction": "What is 2 plus 2 ?",
            "expected_number": "4", "expected_unit": "1",
            "abs_tolerance": "0",
        }) + "\n")
        rl_result = train(TrainingConfig(
            "grpo", str(model_root), str(rl),
            str(root / "rl-output"), steps=2, max_tokens=64, group_size=8, reward_mode="token_overlap"),
            approved=True)
        assert Path(rl_result["adapter_path"]).is_dir()
        _load(str(model_root), rl_result["adapter_path"])
        assert rl_result["optimizer_updates_applied"] > 0, "RL reward samples gave no policy gradient"
        report = {
            "model": "random tiny GPT2 synthetic",
            "train_loss_before": before_train,
            "train_loss_after": after_train,
            "heldout_loss_before": before_heldout,
            "heldout_loss_after": after_heldout,
            "sft_optimizer_updates": sft_result["optimizer_updates_applied"],
            "rl_optimizer_updates": rl_result["optimizer_updates_applied"],
            "rl_reward_mode": "token_overlap (training-only partial-credit heuristic)",
            "rl_mean_rewards": [
                item["mean_reward"] for item in json.loads(
                    Path(rl_result["report_path"]).read_text())["training_history"]
            ],
            "note": "Actual gradient updates and model reloads only; no evidence of broad generalization."
        }
        print(json.dumps(report, indent=2, sort_keys=True))
        dest = Path(__import__("os").environ.get("TRAINING_VALIDATION_REPORT", ""))
        if str(dest) not in ("", "."):
            dest.write_text(json.dumps(report, indent=2))
        print("Training runtime smoke completed; see quantitative train/holdout losses and update counts.")


if __name__ == "__main__":
    main()
