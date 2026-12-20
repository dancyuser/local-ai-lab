import json
from pathlib import Path
import sqlite3
import sys
import unittest
from contextlib import closing

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import avito_publish as publication


class PublicationTests(unittest.TestCase):
    def test_report_privacy(self):
        publication.validate_station("[Данные](../docs/data.md) 100 000 ₽ 2026-12-20")
        for value in ("", "https://avito.ru/foo", "user@example.com", "private/avito",
                      "seller_id: 99", "1234567890", "+7 (900) 123-45-67"):
            with self.assertRaises(ValueError):
                publication.validate_station(value)

    def test_history_rollback(self):
        def payload(n):
            return dict(days=[dict(day="2026-12-01", observed_times=n)])
        publication.check_history(payload(1), payload(2))
        for current in (payload(1), dict(days=[])):
            with self.assertRaises(ValueError):
                publication.check_history(payload(2), current)

    def test_reports_only_paths(self):
        from unittest.mock import patch
        reports = {publication.HISTORY: b"{}", publication.STATION: b"ok"}
        with self.assertRaises(ValueError):
            publication.publish({}, dict(reports, extra=b"x"))
        with patch.object(publication, "git") as git, patch.object(publication.tempfile, "TemporaryDirectory") as temp:
            temp.return_value.__enter__.return_value = "mock-dir"
            git.side_effect = [publication.REMOTE.encode()]*2 + [
                b"", b"abc", b"", b"", b"1", b"2", b"", b"tree", b"tree", b"abc ref"]
            self.assertEqual(publication.publish({}, reports), "abc")
        updates = [c.kwargs["data"] for c in git.call_args_list if c.args[0] == "update-index"]
        self.assertEqual(updates, [b"100644 1\treports/avito-price-history.json\n"
                                  b"100644 2\treports/avito-station.md\n"])

    def test_actual_publication_dates(self):
        from avito_dates import publication
        ref="2026-12-31T21:15:00+00:00"
        self.assertEqual(publication("· сегодня в 00:03",ref)["published_at"],"2027-01-01T00:03+03:00")
        self.assertEqual(publication("· вчера в 14:07",ref)["published_at"],"2026-12-31T14:07+03:00")
        self.assertEqual(publication("· 28 декабря в 10:29",ref)["published_at"],"2026-12-28T10:29+03:00")
        self.assertEqual(publication("Вчера",ref),{"published_date":"2026-12-31","published_precision":"day"})
        for label in ("вчера в 27:90","31 февраля в 05:05","2 дня назад","сегодня в 14:45",None):
            self.assertFalse(publication(label,ref))

    def test_git_no_console(self):
        from unittest.mock import patch
        import subprocess
        with patch.object(subprocess,"run") as run:
            publication.git("status",env={"GIT_INDEX_FILE":"temp"})
        kwargs=run.call_args.kwargs
        self.assertEqual(kwargs["env"]["GIT_INDEX_FILE"],"temp")
        self.assertEqual(kwargs["env"]["GCM_INTERACTIVE"],"Never")
        self.assertEqual(kwargs["stderr"],subprocess.PIPE)
        if sys.platform=="win32":
            self.assertTrue(kwargs["creationflags"] & subprocess.CREATE_NO_WINDOW)
            self.assertEqual(kwargs["startupinfo"].wShowWindow,subprocess.SW_HIDE)

    def test_contact_filter(self):
        for item in ("телефон 8 999 555 22 11", "https://example.com", "test@example.com",
                     "ул. Тестовая, 25", "адрес доставки", "+7(999)123-45-67"):
            text=publication.public_text("RTX 3090\n"+item)
            self.assertNotIn(item,text)
            self.assertIn("RTX 3090",text)

    def test_obfuscated_contact(self):
        for value in ("＋７ ９９９ ５５５ ２２ １１", "8\u200b9\u206099－555–22—11",
                      "8 999\u2028555\n22 11", "+7 (999)\n555−22−11"):
            self.assertEqual(publication.public_text(value), "[контакты скрыты]")
        self.assertEqual(publication.public_text("RTX 3060\n12 GB"), "RTX 3060\n12 GB")

    def test_only_public_ids_latest_text(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript("CREATE TABLE details(id,at,data); CREATE TABLE inbox(id,raw);")
            for number,stamp,text in [("123456",1,"old"),("123456",2,"Только коробка"),
                                      ("654321",3,"private")]:
                db.execute("INSERT INTO details VALUES(?,?,?)",(number,stamp,json.dumps(
                    dict(author="secret",description=text,currentTitle="GPU"))))
            event=dict(url="https://www.avito.ru/moskva/card_123456")
            result=publication.evidence(db,[event,event])
            self.assertEqual(len(result),1)
            self.assertEqual(result[0]["id"],"123456")
            self.assertEqual(result[0]["description"],"Только коробка")
            self.assertIn("упаковка",result[0]["review_hints"])
            self.assertNotIn("secret",str(result))
