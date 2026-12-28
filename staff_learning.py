"""Account-level L1 onboarding. Reading marks belong to Y4, access decisions live here."""
from datetime import datetime
import y4_content
import re

from flask import jsonify, redirect, request, session
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import db
from y4_oral import progress


class LearningAccess(db.Base):
    __tablename__ = "institute_learning_access"
    uid = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    handbook = Column(DateTime, nullable=False, default=datetime.utcnow)
    enrolled = Column(DateTime)
    quiz = Column(DateTime)
    home = Column(String(16), nullable=False, default="calendar")


def book(key):
    return y4_content.read(key + ".txt").strip()


def chapter_ids(key):
    """Match the existing Training.tsx chapter boundaries and JS UTF-16 progress IDs."""
    text = book(key)
    if not text:
        return set()
    if key == "faq":
        text = text.split("附录　家长", 1)[0]
    # Keep the Feishu title and any opening note with chapter one, as in the reader.
    pattern = r"^(?=(?:[一二三四五六七八九十]+|第[一二三四五六七八九十]+章)　.+$)"
    intro, *parts = re.split(pattern, text, flags=re.M)
    if not parts:
        return set()
    parts[0] = intro + parts[0]
    return {reading_id(key, part) for part in parts}


def reading_id(key, text):
    value = 0
    units = text.encode("utf-16-le")
    for i in range(0, len(units), 2):
        value = (value * 31 + units[i] + 256 * units[i+1]) & 0xffffffff
    return f"{key}-{value:08x}"


def question_ids():
    """Keep existing chapter marks intact. Each answer has its own content-based mark."""
    _, _, appendix = book("faq").partition("附录　家长与学生常见问题")
    groups = re.split(r"^学生问答$", appendix, flags=re.M)
    if len(groups) != 2:
        return set()
    ids = set()
    for group in groups:
        items = re.split(r"^(?=[0-9]+　)", group.strip(), flags=re.M)[1:]
        if not items:
            return set()
        ids.update(reading_id("faq", "qa:" + item.strip()) for item in items)
    return ids


def access():
    with Session(db.engine) as s:
        row = s.get(LearningAccess, session["user_id"])
        return dict(handbook=bool(row), enrolled=bool(row and row.enrolled),
                    quiz=bool(row and row.quiz), home=row.home if row else "handbook")


def landing():
    return "/app/" + (access()["home"] if session["role"] == "L1" else "calendar")


def guard():
    endpoint = request.endpoint
    if endpoint not in {"app_shell.app_page", "tools.personal_calendar", "tools.publish_calendar",
                        "y4_oral.submit", "y4_oral.mark_step"}:
        return
    state = access()
    path = request.path.rstrip("/")
    if endpoint == "app_shell.app_page":
        if path in ("/app/calendar", "/app/journey") and not state["handbook"]:
            return redirect("/app/handbook")
        view = request.args.get("view")
        if path == "/app/journey" and ((view == "book" and not state["enrolled"])
                                       or (view == "quiz" and not state["quiz"])):
            return redirect("/app/journey")
        return
    if endpoint == "y4_oral.mark_step":
        body = request.get_json(silent=True)
        step = body.get("step") if isinstance(body, dict) else None
        if not isinstance(step, str) or step.startswith("faq-"):
            return  # mark_step validates the exact schema and step format.
        if step.startswith("reference-") and state["enrolled"]:
            return
    if not state["handbook"]:
        return jsonify(error="请先读完并确认 L1 手册"), 403
    if endpoint in ("y4_oral.submit", "y4_oral.mark_step") and not state["quiz"]:
        return jsonify(error="请先报名 L2 并完成教材阅读"), 403


def training():
    from y4_oral import material
    state = access() if session["role"] == "L1" else None
    texts = dict(faq=book("faq"), reference=book("reference") if not state or state["enrolled"] else "")
    if state and not state["quiz"]:
        # Do not issue a paper or send prompts, even to a client that hides them.
        with Session(db.engine) as s:
            marks = progress(s, session["user_id"])
        return dict(**texts, oral="", exam=dict(marks=marks, paper=0, states={}, codes=[]))
    return dict(**texts, **material())


def update():
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or len(body) != 1:
        return jsonify(error="请指定一个学习操作"), 400
    uid = session["user_id"]
    action = body.get("action")
    with Session(db.engine) as s:
        row = s.get(LearningAccess, uid)
        if action == "handbook":
            if not row:
                required = chapter_ids("faq")
                marks = set(progress(s, uid))
                if not required or not required.issubset(marks):
                    return jsonify(error="请读完手册全部章节后再确认"), 409
                questions = question_ids()
                if not questions or not questions.issubset(marks):
                    return jsonify(error="请读完并确认全部家长和学生问答"), 409
                s.add(LearningAccess(uid=uid))
        elif not row:
            return jsonify(error="请先确认 L1 手册"), 403
        elif action == "enroll":
            if not row.enrolled:
                row.enrolled = datetime.utcnow()
        elif action == "quiz":
            if not row.enrolled:
                return jsonify(error="请先报名 L2"), 403
            if not row.quiz:
                required = chapter_ids("reference")
                if not required or not required.issubset(progress(s, uid)):
                    return jsonify(error="请读完全部 L2 教材后再进入测验"), 409
                row.quiz = datetime.utcnow()
        elif body.get("home") in ("calendar", "handbook", "journey"):
            if body["home"] == "journey" and not row.enrolled:
                return jsonify(error="请先报名 L2"), 403
            row.home = body["home"]
        else:
            return jsonify(error="无效的学习操作"), 400
        try:
            s.commit()
        except IntegrityError:
            s.rollback()
            if action != "handbook" or not s.get(LearningAccess, uid):
                raise
    return jsonify(ok=True)
