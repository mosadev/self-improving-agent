"""Offline, genuinely trainable LoRA SFT and group-relative policy optimization.

Optional heavy dependencies are imported only when training is invoked. All
training data must be development/train data with independently verified labels;
protected test data and production secrets are never inputs.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
import random
import re
from typing import Any

from .engine import grade


class ModelTrainingError(ValueError):
    pass


@dataclass(frozen=True)
class TrainingConfig:
    method: str
    model_path: str
    dataset_path: str
    output_dir: str
    steps: int = 20
    learning_rate: float = 0.0001
    seed: int = 7
    max_tokens: int = 256
    group_size: int = 4
    reward_mode: str = 'exact'

    def validate(self) -> None:
        if self.method not in ("sft", "grpo"):
            raise ModelTrainingError("method must be sft or grpo")
        if not Path(self.model_path).is_dir():
            raise ModelTrainingError("Model must be an existing local directory")
        if not Path(self.dataset_path).is_file():
            raise ModelTrainingError("Dataset not found")
        if Path(self.output_dir).exists():
            raise ModelTrainingError("Output directory already exists; refusing overwrite")
        if type(self.steps) is not int or not 1 <= self.steps <= 1000:
            raise ModelTrainingError("steps must be between 1 and 1000")
        if not 0 < self.learning_rate <= 0.001:
            raise ModelTrainingError("learning rate out of range")
        if not 32 <= self.max_tokens <= 2048:
            raise ModelTrainingError("token budget out of range")
        if not 2 <= self.group_size <= 8:
            raise ModelTrainingError("group size must be 2 to 8")
        if self.reward_mode not in ("exact", "token_overlap"):
            raise ModelTrainingError("reward_mode must be exact or token_overlap")
        if self.reward_mode == "token_overlap" and self.method != "grpo":
            raise ModelTrainingError("token overlap reward shaping is for RL only")


def load_training_examples(path: str, *, method: str) -> list[dict]:
    p = Path(path)
    if p.stat().st_size > 20_000_000:
        raise ModelTrainingError("Dataset exceeds 20 MB")
    examples = []
    for number, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except (ValueError, TypeError):
            raise ModelTrainingError(f"Invalid JSONL line {number}") from None
        if not isinstance(item, dict) or item.get("split") not in ("dev", "train"):
            raise ModelTrainingError("Only explicit train/dev examples are permitted")
        if not isinstance(item.get("instruction"), str) or not 1 <= len(item["instruction"]) <= 4000:
            raise ModelTrainingError("Missing or oversized instruction")
        if method == "sft":
            if not isinstance(item.get("verified_response"), str) or not 1 <= len(item["verified_response"]) <= 4000:
                raise ModelTrainingError("SFT requires independently verified responses")
            if item.get("verified") is not True:
                raise ModelTrainingError("SFT requires verified=true")
        else:
            if not ("expected_number" in item or "expected_text" in item):
                raise ModelTrainingError("GRPO requires an independent numeric/text verifier")
            if "expected_number" in item and not all(k in item for k in ("expected_unit", "abs_tolerance")):
                raise ModelTrainingError("Numeric reward requires expected_unit/abs_tolerance")
        examples.append(item)
    if not examples or len(examples) > 10000:
        raise ModelTrainingError("Dataset must contain 1–10,000 examples")
    return examples



def _reward(text: str, example: dict, mode: str) -> float:
    """Grounded reward: exact verifier score, optionally weak partial-credit shaping.

    Partial credit is a TRAINING heuristic, not an independent correctness
    verifier and never used to score held-out tasks.
    """
    exact = float(grade(text, example))
    if exact or mode == "exact":
        return exact
    if "expected_number" in example:
        expected = "FINAL ANSWER: " + str(example["expected_number"]) + " " + str(example["expected_unit"])
    else:
        expected = str(example["expected_text"])
    target = re.findall(r"[a-z0-9]+", expected.casefold())
    observed = set(re.findall(r"[a-z0-9]+", text.casefold()))
    return 0.25 * sum(token in observed for token in target) / len(target) if target else 0.0


def train(config: TrainingConfig, *, approved: bool = False) -> dict:
    """Perform real local gradient updates and persist a LoRA adapter.

    This is an educational small-scale policy-gradient implementation, not
    PPO, not full RLHF or a production-scaled distributed GRPO trainer.
    """
    if not approved:
        raise ModelTrainingError("Training requires explicit --approve")
    config.validate()
    examples = load_training_examples(config.dataset_path, method=config.method)
    try:
        import torch
        from transformers import AutoTokenizer, AutoModelForCausalLM
        from peft import LoraConfig, TaskType, get_peft_model
    except ImportError:
        raise ModelTrainingError(
            "Install optional training dependencies: pip install -e '.[training]'"
        ) from None

    torch.manual_seed(config.seed)
    rng = random.Random(config.seed)
    tokenizer = AutoTokenizer.from_pretrained(
        config.model_path, local_files_only=True, trust_remote_code=False)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token
    base = AutoModelForCausalLM.from_pretrained(
        config.model_path, local_files_only=True, trust_remote_code=False)
    model = get_peft_model(base, LoraConfig(
        r=8, lora_alpha=16, lora_dropout=0, bias="none",
        task_type=TaskType.CAUSAL_LM))
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model.to(device)
    model.train()
    optimizer = torch.optim.AdamW(
        [p for p in model.parameters() if p.requires_grad],
        lr=config.learning_rate)
    history = []
    updates_applied = 0
    for step in range(config.steps):
        example = rng.choice(examples)
        prefix = "Instruction:\n" + example["instruction"] + "\nAnswer:\n"
        prompt_ids = tokenizer(prefix, return_tensors="pt", truncation=True,
                               max_length=config.max_tokens // 2).input_ids.to(device)
        if config.method == "sft":
            answer_ids = tokenizer(example["verified_response"], add_special_tokens=False,
                                   return_tensors="pt", truncation=True,
                                   max_length=config.max_tokens - prompt_ids.size(1) - 1).input_ids.to(device)
            if answer_ids.size(1) == 0:
                raise ModelTrainingError("Encoded response is empty")
            if tokenizer.eos_token_id is not None:
                answer_ids = torch.cat([answer_ids, torch.tensor(
                    [[tokenizer.eos_token_id]], device=device)], dim=1)
            inputs = torch.cat([prompt_ids, answer_ids], dim=1)
            labels = inputs.clone()
            labels[:, :prompt_ids.size(1)] = -100
            loss = model(input_ids=inputs, labels=labels).loss
            reward_avg = None
        else:
            # Group-relative REINFORCE: sample completions, compute independent
            # verifier rewards, and optimize mean token log-probabilities with
            # detached within-group advantage. Gradient is real.
            completions = []
            rewards = []
            model.eval()
            with torch.no_grad():
                for _ in range(config.group_size):
                    sample = model.generate(
                        input_ids=prompt_ids, do_sample=True, top_p=0.95,
                        temperature=1.0, max_new_tokens=min(96, config.max_tokens // 2),
                        pad_token_id=tokenizer.eos_token_id)
                    tokens = sample[:, prompt_ids.size(1):]
                    text = tokenizer.decode(tokens[0], skip_special_tokens=True)
                    completions.append(tokens.detach())
                    rewards.append(_reward(text, example, config.reward_mode))
            model.train()
            avg_reward = sum(rewards) / len(rewards)
            advantages = [r - avg_reward for r in rewards]
            losses = []
            for tokens, advantage in zip(completions, advantages):
                if tokens.size(1) == 0:
                    continue
                full = torch.cat([prompt_ids, tokens], dim=1)
                logits = model(input_ids=full).logits
                # The token at position i is predicted by logits at position i-1.
                prediction = logits[:, prompt_ids.size(1)-1:-1, :]
                log_probs = torch.log_softmax(prediction, dim=-1)
                selected = log_probs.gather(-1, tokens.unsqueeze(-1)).squeeze(-1)
                losses.append(-float(advantage) * selected.mean())
            if not losses:
                raise ModelTrainingError("Empty RL generation")
            loss = torch.stack(losses).mean()
            # Zero-variance rewards have no policy improvement signal. A zero
            # gradient here is intentional and reflected in the report.
            reward_avg = avg_reward
        if not torch.isfinite(loss):
            raise ModelTrainingError("Nonfinite training loss")
        optimizer.zero_grad(set_to_none=True)
        gradient_norm = 0.0
        if loss.requires_grad:
            loss.backward()
            norm = torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
            gradient_norm = float(norm.detach().cpu())
            if gradient_norm > 0:
                optimizer.step()
                updates_applied += 1
        history.append({"step": step + 1, "loss": float(loss.detach().cpu()),
                        "mean_reward": reward_avg,
                        "gradient_norm": gradient_norm,
                        "update_applied": gradient_norm > 0})
    target = Path(config.output_dir)
    target.mkdir(parents=True, exist_ok=False)
    model.save_pretrained(target / "adapter")
    tokenizer.save_pretrained(target / "adapter")
    report = {
        "method": config.method, "steps": config.steps,
        "examples": len(examples), "seed": config.seed,
        "model_path": str(Path(config.model_path).resolve()),
        "training_history": history,
        "optimizer_updates_applied": updates_applied,
        "reward_mode": config.reward_mode,
        "caveat": "No independent held-out improvement has been established by training."
    }
    (target / "training_report.json").write_text(json.dumps(report, indent=2))
    return {"adapter_path": str(target / "adapter"),
            "report_path": str(target / "training_report.json"),
            "method": config.method, "steps": config.steps,
            "optimizer_updates_applied": updates_applied}
