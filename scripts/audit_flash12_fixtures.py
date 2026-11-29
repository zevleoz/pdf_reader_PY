# -*- coding: utf-8 -*-
"""Flash 12 本地走查夹具：临时 SQLite + 合成学生，供 127.0.0.1 手工/浏览器验收。

用法：DATABASE_URL=sqlite:////tmp/flash12_audit/app.db python3 scripts/audit_flash12_fixtures.py
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
import six_am  # noqa: E402


def raw(name, grade="高二", autonomy="偏低"):
    return {
        "student": {"name": name, "grade": grade, "school": "示例中学"},
        "schema_124": [
            {"code": "100", "label": "自驱力-自主性", "value": "5.2"},
            {"code": "1000", "label": "自驱力-自主性结果档位", "value": autonomy},
            {"code": "110", "label": "学习动机-深层动机", "value": "4.2"},
            {"code": "1100", "label": "学习动机-深层动机结果档位", "value": "偏低"},
            {"code": "200", "label": "睡眠习惯", "value": "6.8"},
            {"code": "2000", "label": "睡眠习惯结果档位", "value": "偏高"},
        ],
    }


def main():
    db.init_db()
    for username, role, advisor, display, extra in (
            ("flash12admin", "admin", "", "管理员甲", {}),
            ("flash12adv", "advisor", "顾问甲", "顾问甲", {}),
            ("flash12view", "viewer", "", "只读丁", {})):
        try:
            db.create_user(username, "F12-audit-2026", role, advisor_name=advisor,
                           display_name=display, **extra)
        except ValueError as exc:
            print("skip user:", exc)

    pending_id = db.create_student("演示待生成", grade="高一", school="示例中学",
                                  advisor_name="顾问甲")
    db.add_report(pending_id, date(2026, 11, 20), "pending.pdf",
                  json.dumps(raw("演示待生成", "高一"), ensure_ascii=False))

    sid = db.create_student("演示学生", grade="高二", school="示例中学",
                            advisor_name="顾问甲")
    rid = db.add_report(sid, date(2026, 11, 18), "demo.pdf",
                        json.dumps(raw("演示学生"), ensure_ascii=False))
    prof = six_am.run_v06_for_report(rid)
    six_am.run_v06_for_report(rid)  # 第二个版本，供版本选择器
    print("student", db.get_student(sid)["student_code"], "report", rid,
          "profile", prof["profile_id"], "levels",
          {d: prof["dims"][d]["level"] for d in ("A1", "A2", "A3", "A4", "A5")})

    blocked_sid = db.create_student("演示阻塞", grade="高三", school="示例中学",
                                    advisor_name="顾问甲")
    blocked_rid = db.add_report(blocked_sid, date(2026, 11, 22), "blocked.pdf",
                                json.dumps(raw("演示阻塞", "高三"), ensure_ascii=False))
    six_am.run_v06_for_report(
        blocked_rid, inputs={"talks": {"A1": {"result": "confirm", "causes": ["pressed"],
                                            "note": "会谈确认"}}})
    print("blocked student", db.get_student(blocked_sid)["student_code"],
          "report", blocked_rid)


if __name__ == "__main__":
    main()
