import asyncio
import datetime as dt
import logging
from app.db.connection import get_connection
from app.services.daily_review import scan_day
from app.services.face_attendance_service import _company_now

logger=logging.getLogger(__name__)


def refresh_days():
    conn=get_connection()
    try:
        now=_company_now(conn)[0]
        previous=conn.execute("SELECT MAX(work_date) FROM attendance_scan_days").fetchone()[0]
        yesterday=now.date()-dt.timedelta(days=1)
        start=min(dt.date.fromisoformat(previous)+dt.timedelta(days=1),yesterday) if previous else yesterday
        for i in range((now.date()-start).days+1):
            date=start+dt.timedelta(days=i)
            scan_day(conn,date.isoformat(),now)
            if date<now.date():
                conn.execute("INSERT INTO attendance_scan_days VALUES(?) ON CONFLICT(work_date) DO NOTHING",(str(date),))
            conn.commit()
    finally:
        conn.close()


async def monitor_days():
    while True:
        try:
            await asyncio.to_thread(refresh_days)
        except Exception:
            logger.exception("Daily attendance review failed")
        await asyncio.sleep(300)
