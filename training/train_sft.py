"""QLoRA SFT of Qwen3-32B for the research-agent tasks (DDP over the GPUs in CUDA_VISIBLE_DEVICES).

    torchrun --nproc_per_node 2 -m training.train_sft --config training/qlora_research.yaml

Each example is rendered with the Qwen3 chat template in NON-thinking mode, exactly as production calls the model
(enable_thinking=False); the loss covers only the assistant JSON."""
import argparse
import hashlib
import json
import math
import os
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "training/qlora_research.yaml"))
    cfg = yaml.safe_load(open(ap.parse_args().config, encoding="utf-8"))
    cfg["base_model"] = os.environ.get("BASE_MODEL", cfg["base_model"])

    import torch
    from datasets import load_dataset
    from peft import LoraConfig
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    from trl import SFTConfig, SFTTrainer

    rank, world = int(os.environ.get("LOCAL_RANK", 0)), int(os.environ.get("WORLD_SIZE", 1))
    tc, lc = cfg["training"], cfg["lora"]
    accum = max(1, tc["gradient_accumulation_steps"] // world)
    tok = AutoTokenizer.from_pretrained(cfg["base_model"])

    def render(ex):
        msgs = ex["messages"]
        prompt = tok.apply_chat_template(msgs[:-1], tokenize=False, add_generation_prompt=True, enable_thinking=False)
        return {"prompt": prompt, "completion": msgs[-1]["content"] + "<|im_end|>\n"}

    data = load_dataset("json", data_files={"train": str(ROOT / cfg["train_file"]), "eval": str(ROOT / cfg["eval_file"])})
    data = data.map(render, remove_columns=data["train"].column_names)
    bnb = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
                             bnb_4bit_compute_dtype=torch.bfloat16)
    model = AutoModelForCausalLM.from_pretrained(cfg["base_model"], quantization_config=bnb, dtype=torch.bfloat16,
                                                 attn_implementation="sdpa", device_map={"": rank})
    steps = math.ceil(len(data["train"]) / (tc["per_device_train_batch_size"] * accum * world))
    out = ROOT / cfg["output_dir"]
    args = SFTConfig(
        output_dir=str(out), run_name=cfg["run_name"], learning_rate=tc["learning_rate"],
        num_train_epochs=tc["num_train_epochs"], max_length=tc["max_seq_length"],
        per_device_train_batch_size=tc["per_device_train_batch_size"], per_device_eval_batch_size=2,
        gradient_accumulation_steps=accum, ddp_find_unused_parameters=False,
        gradient_checkpointing=True, gradient_checkpointing_kwargs={"use_reentrant": False},
        lr_scheduler_type="cosine", warmup_steps=max(1, round(steps * tc["num_train_epochs"] * 0.05)), bf16=True,
        logging_steps=5, eval_strategy="steps", eval_steps=tc["eval_steps"], save_strategy="steps",
        save_steps=tc["eval_steps"], save_total_limit=3, load_best_model_at_end=True, metric_for_best_model="eval_loss",
        completion_only_loss=True, seed=42, report_to=[])
    trainer = SFTTrainer(model=model, args=args, train_dataset=data["train"], eval_dataset=data["eval"],
                         processing_class=tok,
                         peft_config=LoraConfig(r=lc["r"], lora_alpha=lc["lora_alpha"], lora_dropout=lc["lora_dropout"],
                                                target_modules=lc["target_modules"], task_type="CAUSAL_LM"))
    t0 = time.time()
    res = trainer.train()
    metrics = {**res.metrics, **trainer.evaluate(), "wall_clock_s": round(time.time() - t0)}
    trainer.save_model(str(out / "adapter"))
    if int(os.environ.get("RANK", 0)) == 0:
        tok.save_pretrained(str(out / "adapter"))
        manifest = {"name": cfg["run_name"], "base_model": cfg["base_model"], "dataset_version": cfg["dataset_version"],
                    "train_file": {"path": cfg["train_file"], "sha256": sha(ROOT / cfg["train_file"]), "n": len(data["train"])},
                    "eval_file": {"path": cfg["eval_file"], "sha256": sha(ROOT / cfg["eval_file"]), "n": len(data["eval"])},
                    "config": cfg, "metrics": metrics, "best_checkpoint": trainer.state.best_model_checkpoint,
                    "log_history": trainer.state.log_history}
        (out / "manifest.json").write_text(json.dumps(manifest, indent=1, default=str), encoding="utf-8")
        print("saved", out / "manifest.json", json.dumps(metrics, default=str))


if __name__ == "__main__":
    main()
