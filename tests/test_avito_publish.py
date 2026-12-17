import json
from pathlib import Path
import sqlite3
import sys
import unittest
from contextlib import closing

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import avito_publish as publication


class PublicationTests(unittest.TestCase):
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
