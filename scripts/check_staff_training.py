"""Validate private course data before rollout. Never print course contents."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from staff_learning import chapter_ids, question_ids
from y4_oral import DEFAULT, read_bank
from y4_content import ContentUnavailable


def main():
    try:
        counts = [len(chapter_ids(key)) for key in ("faq", "reference")]
        _, bank, _ = read_bank()
        if not all(counts) or not question_ids() or not set(DEFAULT).issubset(bank):
            raise ContentUnavailable
    except ContentUnavailable:
        raise SystemExit("资料缺失或格式有误，请核对 Y4_TRAINING_DIR 中的手册、解读教材和题库。")
    print(f"资料检查通过。手册 {counts[0]} 节，教材 {counts[1]} 节，题库 {len(bank)} 题。")


if __name__ == "__main__":
    main()
