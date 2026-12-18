import json
from pathlib import Path
import sqlite3
import sys
import unittest
from contextlib import closing

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import avito_publish as publication


class PublicationTests(unittest.TestCase):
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
