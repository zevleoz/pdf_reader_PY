"""Synthetic documents for disposable demos and tests only. No production fallback."""
from pathlib import Path


def samples(root):
    directory = Path(root) / "sample-course"
    directory.mkdir()
    handbook = "演示手册\n请逐节阅读。\n" + "".join(
        f"{n}　示例章节 {n}\n本节仅供测试阅读进度。\n" for n in "一二三四")
    handbook += "附录　家长与学生常见问题\n"
    for who, count in (("家长", 19), ("学生", 7)):
        if who == "学生":
            handbook += "学生问答\n"
        handbook += "".join(
            f"{i}　{who}示例问题 {i}\n示例说明。\n" for i in range(1, count + 1))
    reference = "演示教材\n" + "".join(
        f"第{n}章　示例 {n}\n请测试下一节按钮。\n" for n in "一二三四")
    codes = [f"{group}{i:02}" for group in "ABCDEFGHIJ" for i in range(1, 11)]
    bank = "演示题库\n作答说明\n仅供测试。\n第一部分　题目\n"
    bank += "".join(f"{c}　示例题目 {c}\n\n  补充材料　示例 {c}\n" for c in codes)
    bank += "\n题目到此结束\n第二部分　阅卷方法\n测试占位\n第三部分　按题号查阅卷要点\n"
    bank += "".join(f"{c}　占位 {c}\n  追问评分要点　占位\n" for c in codes)
    for name, text in (("faq", handbook), ("reference", reference), ("bank", bank)):
        (directory / (name + ".txt")).write_text(text, encoding="utf-8")
    return str(directory)


def configure_demo(root):
    import os
    from y4_content import DEFAULT_DIR
    if not DEFAULT_DIR.exists():
        os.environ["Y4_TRAINING_DIR"] = samples(root)
