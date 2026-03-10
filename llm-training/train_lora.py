"""
LoRA fine-tuning for a gaming assistant model.
Uses unsloth for fast 4-bit training on a single consumer GPU.

Requirements: NVIDIA GPU with >=12GB VRAM (tested on RTX 3090/4090)
Training time: ~2-4 hours for 3-5k examples on RTX 3090

Usage:
  python train_lora.py \
    --model mistralai/Mistral-7B-Instruct-v0.2 \
    --dataset dataset/gaming_instructions.jsonl \
    --output ./gaming-lora-adapter \
    --epochs 3
"""
import argparse
import json
from pathlib import Path


def load_jsonl(path: str) -> list[dict]:
    data = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                data.append(json.loads(line))
    return data


def format_instruction(example: dict) -> str:
    """Format as Alpaca-style instruction template."""
    return (
        "### Instruction:\n"
        f"{example['instruction']}\n\n"
        "### Response:\n"
        f"{example['response']}"
    )


def train(args):
    try:
        from unsloth import FastLanguageModel
        import torch
        from trl import SFTTrainer
        from transformers import TrainingArguments
        from datasets import Dataset
    except ImportError as e:
        print(f"Missing dependency: {e}")
        print("Run: pip install -r requirements.txt")
        return

    print(f"Loading model: {args.model}")
    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=args.model,
        max_seq_length=2048,
        dtype=None,
        load_in_4bit=True,
    )

    model = FastLanguageModel.get_peft_model(
        model,
        r=16,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        lora_alpha=16,
        lora_dropout=0.05,
        bias="none",
        use_gradient_checkpointing="unsloth",
        random_state=42,
    )

    print(f"Loading dataset: {args.dataset}")
    raw_data = load_jsonl(args.dataset)
    formatted = [{"text": format_instruction(d)} for d in raw_data]
    dataset = Dataset.from_list(formatted)

    training_args = TrainingArguments(
        output_dir=args.output,
        num_train_epochs=args.epochs,
        per_device_train_batch_size=4,
        gradient_accumulation_steps=4,
        warmup_steps=50,
        learning_rate=2e-4,
        fp16=not torch.cuda.is_bf16_supported(),
        bf16=torch.cuda.is_bf16_supported(),
        logging_steps=25,
        optim="adamw_8bit",
        weight_decay=0.01,
        lr_scheduler_type="cosine",
        save_steps=500,
        save_total_limit=2,
        report_to="none",
    )

    trainer = SFTTrainer(
        model=model,
        tokenizer=tokenizer,
        train_dataset=dataset,
        dataset_text_field="text",
        max_seq_length=2048,
        args=training_args,
    )

    print(f"Starting training for {args.epochs} epochs…")
    trainer.train()

    print(f"Saving adapter to {args.output}…")
    model.save_pretrained(args.output)
    tokenizer.save_pretrained(args.output)

    # Also save in GGUF format if requested
    if args.save_gguf:
        gguf_path = Path(args.output) / "gaming-lora-q4_k_m.gguf"
        print(f"Exporting GGUF to {gguf_path}…")
        model.save_pretrained_gguf(
            str(Path(args.output) / "gguf"),
            tokenizer,
            quantization_method="q4_k_m",
        )

    print("Training complete!")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fine-tune a gaming assistant LLM with LoRA")
    parser.add_argument("--model", default="mistralai/Mistral-7B-Instruct-v0.2", help="Base model")
    parser.add_argument("--dataset", default="dataset/gaming_instructions.jsonl", help="JSONL dataset path")
    parser.add_argument("--output", default="./gaming-lora-adapter", help="Output directory for adapter")
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--save-gguf", action="store_true", help="Also export GGUF for Ollama")
    train(parser.parse_args())
