"""Institute calendars and the staff activity index. Times are Shanghai local."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

import db


class CalendarConflict(ValueError):
    pass


def _member(sess, uid):
    user = sess.get(db.User, uid)
    if not user or not user.is_active or user.role not in db.TEAM_ROLES or (user.role != "admin" and not user.is_assessor):
        raise PermissionError("当前账号无法管理排班")
    return user


def _office_ids(sess, user):
    linked = list(sess.scalars(select(db.UserOffice.office_id).where(db.UserOffice.user_id == user.id)))
    if not linked and user.role == "admin" and user.office_id:
        linked = [user.office_id]
    stmt = select(db.Location.id).where(db.Location.active == 1)
    if linked or user.role != "admin":
        stmt = stmt.where(db.Location.id.in_(linked))
    return list(sess.scalars(stmt))


def _base(user):
    return user.calendar_office_id if user.role == "admin" else user.office_id


def calendar(uid):
    today = db.booking_today()
    last = today + timedelta(days=db.BOOKING_MAX_DAYS_AHEAD)
    with Session(db.engine) as sess:
        user = _member(sess, uid)
        offices = [{"id": loc.id, "name": loc.name} for loc in sess.scalars(
            select(db.Location).where(db.Location.id.in_(_office_ids(sess, user)))
            .order_by(db.Location.sort, db.Location.id))]
        ids = [loc["id"] for loc in offices]
        base = _base(user) if _base(user) in ids else None
        legacy = user.role == "admin" and base is None and user.office_id in ids
        if legacy:
            base = user.office_id
        availability = [f"{r.date}|{r.time_slot}" for r in sess.scalars(
            select(db.AssessorAvailability).where(
                db.AssessorAvailability.assessor_id == uid,
                db.AssessorAvailability.location_id == base,
                db.AssessorAvailability.date.between(today + timedelta(days=1), last),
                db.AssessorAvailability.is_available == 1))]
        if legacy:
            # Preserve assigned times when moving from the previous editor.
            for when in sess.scalars(select(db.Booking.appointment_time).where(
                    db.Booking.assessor_id == uid, db.Booking.location_id == base,
                    db.Booking.status != "cancelled",
                    db.Booking.appointment_time >= datetime.combine(today + timedelta(days=1), datetime.min.time()),
                    db.Booking.appointment_time <= datetime.combine(last, datetime.max.time()))):
                availability.append(when.strftime("%Y-%m-%d|%H:%M"))
            availability = sorted(set(availability))
        closures = defaultdict(list)
        for r in sess.scalars(select(db.Availability).where(
                db.Availability.location_id.in_([o["id"] for o in offices]),
                db.Availability.date.between(today, last), db.Availability.is_available == 0)):
            closures[r.location_id].append(f"{r.date}|{r.time_slot}")
        # Only the student's name and meeting logistics are needed on this page.
        meetings = [{"slot": when.strftime("%Y-%m-%d|%H:%M"), "student": student, "office": office,
                     "blocks": [f"{when.date()}|{s}" for s in db.overlapping_blocks(when, user.calendar_interval)]}
                    for when, student, office in sess.execute(
            select(db.Booking.appointment_time, db.Booking.student_name, db.Location.name)
            .outerjoin(db.Location, db.Location.id == db.Booking.location_id)
            .where(db.Booking.assessor_id == uid, db.Booking.status != "cancelled",
                   db.Booking.location_id.in_(ids),
                   db.Booking.appointment_time >= datetime.combine(today, datetime.min.time()),
                   db.Booking.appointment_time <= datetime.combine(last, datetime.max.time()))
            .order_by(db.Booking.appointment_time))]
        return dict(today=today.isoformat(), days=user.calendar_days, revision=user.calendar_revision,
                    office_id=base, offices=offices, slots=db.TIME_SLOTS,
                    interval=user.calendar_interval,
                    availability=availability, closures=closures, meetings=meetings)


def publish(uid, payload):
    if not isinstance(payload, dict) or set(payload) - {"interval"} != {"today", "days", "office_id", "revision", "availability"}:
        raise ValueError("请提交本人排班和办公室")
    days, office, items = payload["days"], payload["office_id"], payload["availability"]
    if type(days) is not int or days not in (7, 14, 21, db.BOOKING_MAX_DAYS_AHEAD):
        raise ValueError("开放周期无效")
    if type(office) is not int or type(payload["revision"]) is not int:
        raise ValueError("请选择办公室并刷新日历")
    if not isinstance(items, list) or len(items) > days * len(db.TIME_SLOTS):
        raise ValueError("时段数量无效")

    with Session(db.engine) as sess:
        db._lock_booking_location(sess, office)
        user = _member(sess, uid)
        today = db.booking_today()
        if payload["revision"] != user.calendar_revision or payload["today"] != today.isoformat():
            raise CalendarConflict("排班已更新，请重新载入后再保存")
        interval = payload.get("interval", user.calendar_interval)
        if type(interval) is not int or interval not in db.CALENDAR_INTERVALS:
            raise ValueError("请选择有效的接待间隔")
        if office not in _office_ids(sess, user):
            raise PermissionError("无权使用该办公室")
        valid = {f"{today + timedelta(days=i)}|{slot}" for i in range(1, days + 1)
                 for slot in db.TIME_SLOTS}
        if any(not isinstance(item, str) or item not in valid for item in items):
            raise ValueError("请在开放周期内选择时段")
        selected = set(items)
        previous = _base(user) or (user.office_id if user.role == "admin" else None)
        if previous not in _office_ids(sess, user):
            previous = None
        if previous:
            # Protect both assigned students and the remaining unassigned demand.
            end = today + timedelta(days=db.BOOKING_MAX_DAYS_AHEAD)
            roster = {}
            _, free, _ = db._office_schedule(sess, previous, today, end, roster=roster)
            intervals = roster["intervals"]
            updated = {**intervals, uid: interval}
            demand = defaultdict(int)
            blocked = set()
            for when, assigned in sess.execute(select(db.Booking.appointment_time, db.Booking.assessor_id)
                    .where(db.Booking.location_id == previous, db.Booking.status != "cancelled",
                           db.Booking.appointment_time >= datetime.combine(today + timedelta(days=1), datetime.min.time()),
                           db.Booking.appointment_time <= datetime.combine(end, datetime.max.time()))):
                key = when.date(), when.strftime("%H:%M")
                if assigned == uid:
                    if key in blocked and interval > user.calendar_interval:
                        raise CalendarConflict(f"{when:%m/%d %H:%M} 与已有预约间隔不足，请先改派")
                    blocked.update((key[0], t) for t in db.overlapping_blocks(when, interval))
                if assigned == uid and (previous != office or f"{key[0]}|{key[1]}" not in selected):
                    raise CalendarConflict(f"{when:%m/%d %H:%M} 已分配给你，请联系管理员改派")
                if assigned is None and key[1] in db.TIME_SLOTS:
                    demand[key] += 1
            for day in {d for d, _ in demand}:
                needs = Counter({t: n for (d, t), n in demand.items() if d == day})
                before = {t: {a["id"] for a in free[day, t]} for t in needs}
                after = {t: ids - {uid} for t, ids in before.items()}
                if previous == office:
                    for t in needs:
                        if (day, t) not in blocked and f"{day}|{t}" in selected:
                            after[t].add(uid)
                checked = set()
                for slot in needs:
                    if slot in checked or (before[slot] <= after[slot] and interval <= user.calendar_interval):
                        continue
                    group = db._related_demand(needs, slot)
                    checked.update(group)
                    if not db._can_cover(group, after, updated) and db._can_cover(group, before, intervals):
                        raise CalendarConflict(f"{day} 已有预约，请联系管理员安排接替")
        db._activate_calendar(sess, office)
        db._touch_location(sess, previous)
        db._clear_calendar(sess, uid)
        if user.role == "admin":
            user.calendar_office_id = office
            user.is_assessor = 1
        else:
            user.office_id = office
            for link in sess.scalars(select(db.UserOffice).where(db.UserOffice.user_id == uid)):
                link.is_default = int(link.office_id == office)
        user.calendar_interval = interval
        user.calendar_days = days
        user.calendar_revision += 1
        for item in selected:
            day, slot = item.split("|")
            sess.add(db.AssessorAvailability(assessor_id=uid, location_id=office,
                     date=date.fromisoformat(day), time_slot=slot, is_available=1))
        sess.commit()


def activity(view, query, page, *, office_ids=None):
    """Search the reservation and report indexes without loading report contents."""
    from sqlalchemy import func, literal, or_, union_all
    from growth_talk_store import GtReport
    from m1.store import M1Prep
    from m1.report_store import M1Report, M1ReportVersion

    b, st = db.Booking, db.Student
    reports = union_all(
        select(db.Report.student_id.label("sid"), literal("Y4").label("kind"),
               db.Report.id.label("number"), db.Report.created_at.label("stamp"),
               literal(None).label("prep")),
        select(db.SixAmProfile.student_id, literal("6AM"), db.SixAmProfile.version,
               db.SixAmProfile.created_at, literal(None)),
        select(GtReport.student_id, literal("First Touch"), GtReport.version,
               GtReport.created_at, literal(None)),
        select(M1Prep.student_id, literal("M1"), M1ReportVersion.n,
               M1ReportVersion.created_at, M1Prep.id)
        .join(M1Report, M1Report.prep_id == M1Prep.id)
        .join(M1ReportVersion, M1ReportVersion.report_id == M1Report.id)
    ).subquery()
    with Session(db.engine) as sess:
        scope = [b.location_id.in_(office_ids)] if office_ids else []
        counts = {
            "bookings": sess.scalar(select(func.count(b.id)).where(*scope)),
            "referrals": sess.scalar(select(func.count(b.id)).where(*scope, b.source == "referral")),
            "reports": sess.scalar(select(func.count()).select_from(reports)),
        }
        if view == "reports":
            cols = reports.c
            stmt = (select(st.name.label("name"), st.student_code.label("code"), cols.kind,
                           cols.number, cols.stamp, cols.prep)
                    .join(reports, st.id == cols.sid)
                    .order_by(cols.stamp.desc(), cols.kind, cols.sid, cols.number.desc()))
            fields = [st.name, st.student_code, cols.kind]
        else:
            stmt = (select(b.student_name.label("name"), st.student_code.label("code"),
                           b.appointment_time.label("stamp"), b.source, b.status, b.requester_name,
                           b.advisor_name, db.Location.name.label("office"),
                           func.coalesce(db.User.display_name, db.User.username).label("assessor"))
                    .outerjoin(st, b.student_id == st.id)
                    .outerjoin(db.Location, b.location_id == db.Location.id)
                    .outerjoin(db.User, b.assessor_id == db.User.id)
                    .where(*scope)
                    .order_by(b.created_at.desc(), b.id.desc()))
            if view == "referrals":
                stmt = stmt.where(b.source == "referral")
            fields = [b.student_name, st.student_code, b.advisor_name, b.requester_name,
                      db.Location.name, db.User.display_name]
        if query:
            stmt = stmt.where(or_(*(field.icontains(query, autoescape=True) for field in fields)))
        total = (sess.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
                 if query else counts[view])
        rows = []
        for row in sess.execute(stmt.offset((page - 1) * 25).limit(25)).mappings():
            stamp = row["stamp"]
            if stamp and view == "reports":
                stamp += timedelta(hours=8)
            rows.append({**row, "stamp": stamp.strftime("%Y-%m-%d %H:%M") if stamp else ""})
        return dict(rows=rows, counts=counts, total=total, page_size=25)


def team_day(day, office_ids, now):
    """Daily office and facilitator view. Only administrator routes may use this."""
    offices = []
    with Session(db.engine) as sess:
        query = select(db.Location).where(db.Location.active == 1)
        if office_ids:
            query = query.where(db.Location.id.in_(office_ids))
        locations = list(sess.scalars(query.order_by(db.Location.sort, db.Location.id)))
        names = {office.id: office.name for office in locations}
        b = db.Booking
        queue = [dict(id=row.id, name=row.student_name, when=row.appointment_time.isoformat(),
                      office_id=row.location_id, office=names[row.location_id])
                 for row in sess.scalars(select(b).where(
                     b.location_id.in_(names), b.assessor_id.is_(None),
                     b.status.in_(("pending", "confirmed")), b.appointment_time >= now)
                     .order_by(b.appointment_time, b.id))]
        for office in locations:
            roster = {}
            capacities, free, eligible = db._office_schedule(sess, office.id, day, day, roster=roster)
            closed = set(sess.scalars(select(db.Availability.time_slot).where(
                db.Availability.location_id == office.id, db.Availability.date == day,
                db.Availability.is_available == 0)))
            slots = []
            for t in db.TIME_SLOTS:
                key = day, t
                count = roster["booked"][day][t]
                remaining = 0 if t in closed else max(0, capacities[str(day)][t] - count)
                candidates = set(eligible[key])
                slots.append(dict(time=t, closed=t in closed, booked=count, remaining=remaining,
                    pending=roster["pending"][day][t], published=roster["published"][key],
                    busy=sorted(roster["busy"][key].intersection(p["id"] for p in roster["people"])),
                    available=[u["id"] for u in free[key] if u["id"] in candidates] if remaining else []))
            offices.append(dict(id=office.id, name=office.name, staffed=roster["staffed"],
                                people=roster["people"], slots=slots))
    return dict(date=str(day), offices=offices, queue=queue)
