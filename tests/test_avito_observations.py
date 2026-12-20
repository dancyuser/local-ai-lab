import json
import hashlib
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from avito_observations import archive_page, backfill, coverage_gaps, recover_from_archive, replay_status, rows_for_page
from avito_stream import setup
from avito_price_history import public_history
from avito_price_audit import exact_targets
from avito_target_resolution import resolve

AT = "2026-12-20T12:00:01Z"


def offer(i=0, city="moskva", **kw):
    return dict(dict(title="Samsung 990 Pro 2TB", price="39 000 ₽", rating="4,7",
                     url=f"https://www.avito.ru/{city}/ssd_{100000+i}",delivery=True),**kw)


class ObservationTests(unittest.TestCase):
    def test_gap_recovery_requires_both_signatures_and_filter_checks(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as folder, closing(sqlite3.connect("")) as db:
            path = Path(folder)/"archive #1.sqlite"
            with closing(sqlite3.connect(path)) as archive:
                for conn in (db,archive):
                    setup(conn)
                    conn.execute("""CREATE TABLE IF NOT EXISTS page_events(
                        run,at,target,rf,requested,actual,state,signature,rows,missing)""")
                    for n in range(1,5):
                        valid = n != (3 if conn is db else 4)
                        at = AT if conn is db else "2026-12-20T15:00:01+03:00"
                        conn.execute("INSERT INTO filter_checks VALUES(?,?,?,?,?,?,?)",
                                     (1,at,"x",1,n,0,json.dumps(dict(accepted=valid,version=5,evidence={"f":"control"}))))
                        sig = hashlib.sha256(json.dumps([str(100000+n)]).encode()).hexdigest()
                        if n == 2 and conn is db:
                            sig = "changed"
                        conn.execute("""INSERT INTO page_events(run,at,target,rf,requested,actual,state,signature,rows,missing)
                                      VALUES(?,?,?,?,?,?,?,?,?,?)""",(1,at,"x",1,n,n,"next",sig,1,"[]"))
                        if conn is archive:
                            conn.execute("INSERT INTO pages VALUES(?,?,?,?,?,?,?)",
                                         (1,"x",-n,AT,"{}","[]",json.dumps([offer(n)])))
                    conn.commit()
                with self.assertRaises(ValueError):
                    recover_from_archive(archive,path)
            original = path.read_bytes()
            self.assertEqual(coverage_gaps(db),dict(verified_pages=3,missing_pages=3,missing_rows=3,unknown_size_pages=0))
            self.assertEqual(recover_from_archive(db,path),dict(added=1,verified=1))
            self.assertEqual(recover_from_archive(db,path),dict(added=0,verified=0))
            self.assertEqual(coverage_gaps(db)["missing_pages"],2)
            self.assertEqual(db.execute("SELECT id FROM search_observations").fetchone()[0],"100001")
            self.assertEqual(path.read_bytes(),original)

    def test_receipt_survives_replacement_of_filtered_page(self):
        with closing(sqlite3.connect(":memory:")) as db:
            setup(db)
            backfill(db)
            db.execute("INSERT INTO filter_checks VALUES(?,?,?,?,?,?,?)",
                       (1,"2026-12-20T15:00:01+03:00","x",1,1,0,json.dumps(dict(accepted=True,evidence={"f":"local"}))))
            self.assertEqual(coverage_gaps(db)["unknown_size_pages"],1)
            archive_page(db,1,"x",-1,AT,[offer(rating=None)],[])
            self.assertEqual(coverage_gaps(db)["missing_pages"],0)
            self.assertEqual(replay_status(db)["counts"]["rating_unknown"],1)

    def test_partial_replay_retries_and_does_not_double_count(self):
        with closing(sqlite3.connect(":memory:")) as db:
            setup(db)
            db.execute("CREATE TABLE search_replay(page_id,at)")
            db.execute("INSERT INTO search_replay VALUES(1,?)",(AT,))
            rows = [offer(),None,offer(2,price=150000),offer(3,rating=None),offer(4,delivery=False)]
            db.execute("INSERT INTO pages VALUES(?,?,?,?,?,?,?)",(1,"x",-1,AT,"{}","[]",json.dumps(rows)))
            db.execute("INSERT INTO filter_checks VALUES(?,?,?,?,?,?,?)",
                       (1,AT,"x",1,1,0,json.dumps(dict(accepted=True,event_at=AT,version=5,evidence={"f":"local"}))))
            self.assertEqual(backfill(db),2)
            self.assertEqual(backfill(db),0)
            status = replay_status(db)
            self.assertEqual(status["retry_pages"],1)
            self.assertEqual(status["counts"],dict(rows=5,parse_errors=1,scope=1,rating_unknown=1,accepted=2))
            rows[1] = offer(1)
            db.execute("UPDATE pages SET rows_json=?",(json.dumps(rows),))
            self.assertEqual(backfill(db),1)
            self.assertEqual(backfill(db),0)
            status = replay_status(db)
            self.assertEqual((status["checked_pages"],status["retry_pages"],status["counts"]["accepted"]),(1,0,3))
            self.assertEqual(tuple(db.execute("SELECT filter_version,complete FROM search_replay_audit").fetchone()),(5,1))

    def test_corrupt_page_does_not_block_next_batch(self):
        with closing(sqlite3.connect(":memory:")) as db:
            setup(db)
            for n in range(1,29):
                db.execute("INSERT INTO pages VALUES(?,?,?,?,?,?,?)",
                           (1,"x",-n,AT,"{}","[]","{" if n<28 else json.dumps([offer()])))
                db.execute("INSERT INTO filter_checks VALUES(?,?,?,?,?,?,?)",
                           (1,AT,"x",1,n,0,json.dumps(dict(accepted=True,evidence={"f":"control"}))))
            self.assertEqual(backfill(db),1)
            self.assertEqual(replay_status(db)["retry_pages"],27)
            db.execute("DELETE FROM pages WHERE page=-1")
            self.assertEqual(replay_status(db)["unavailable_pages"],1)

    def test_scope(self):
        rows = [offer(i,**over) for i,over in enumerate((
            dict(rating=None),dict(rating="4.69"),dict(price="150001"),dict(price="заказ"),
            dict(delivery=False),dict(city="sankt-peterburg"),dict(url="https://other.ru/a_999999"),
            dict(delivery=None),dict(price="150000"),dict(rating="5",reviews=0)))]
        self.assertEqual([(r[0],r[2]) for r in rows_for_page(1,"x",-1,AT,rows,["d"])],
                         [("100008",150000),("100009",39000)])
        self.assertEqual(len(list(rows_for_page(1,"x",1,AT,rows,[]))),1)

    def test_replay(self):
        with closing(sqlite3.connect(":memory:")) as db:
            setup(db)
            for run,accepted in [(1,True),(2,False),(3,True)]:
                at = AT.replace("12:",f"{run+11}:")
                rows = [offer(i) for i in range(3)]
                db.execute("INSERT INTO pages VALUES(?,?,?,?,?,?,?)",(run,"x",-1,at,"{}","[]",json.dumps(rows)))
                db.execute("INSERT INTO filter_checks VALUES(?,?,?,?,?,?,?)",
                           (run,AT,"x",1,1,0,json.dumps(dict(accepted=accepted,event_at=at,
                                                        evidence={"f":"url" if run==3 else "local"}))))
            self.assertEqual(backfill(db),3)
            self.assertEqual(backfill(db),0)
            archive_page(db,1,"x",-1,AT,rows,[])
            archive_page(db,1,"y",-2,AT,rows,[])
            archive_page(db,1,"x",-1,AT.replace("01Z","02Z"),[offer(price="30000")],[])
            db.execute("DELETE FROM pages")
            day=public_history(db)["days"][0]
            self.assertEqual((day["priced_times"],day["price_decreases"]),(4,1))
            self.assertEqual(day["groups"][0]["model"],"990-2tb")
            self.assertNotIn("100000",json.dumps(day))

    def test_model_boundaries(self):
        for name,key in [("2 Тб Samsung 980 PRO","980-2tb"),("WD Black SN850X 2TB","sn850x-2tb"),
                         ("Samsung 990 Pro SSD 2 ТБ","990-2tb")]:
            self.assertEqual(resolve(dict(title=name,category="ssd"))["target"],key)
        for name in ("Samsung 990 Pro 2 TB и 1TB","Samsung 990 Evo 2TB","Samsung 980 PRO 2 TB OEM",
                     "Коробка WD SN850X 2TB","RTX 3090 24GB без чипа", "RTX 3060 12 GB нерабочая"):
            self.assertFalse(exact_targets(name),name)

    def test_block_conflicting_day_without_erasing_price(self):
        from avito_observation_quality import conflict
        from avito_catalog_lots import classify
        from avito_catalog_reread import reason
        from datetime import datetime, timezone
        self.assertEqual(conflict(45000,"1 000 ₽","RTX 3060",""),"price")
        self.assertEqual(conflict(45000,"45000","RTX 3090","Отсутствует gpu"),"risk")
        self.assertEqual(conflict(45000,"45000","990 Pro","Рeплика"),"risk")
        self.assertIsNone(conflict(45000,"45 000 ₽","GPU","Полностью исправна"))
        row=dict(title="Комплект X99 + Xeon 2670v3",last_price=12000,status="в выдаче",card_price_conflict=True)
        self.assertIn("расходится",reason(row,datetime.now(timezone.utc)))
        self.assertIsNone(classify(row,"Цена за весь комплект","")["lot_price"])
        with closing(sqlite3.connect(":memory:")) as db:
            setup(db)
            backfill(db)
            archive_page(db,1,"x",-1,AT,[offer(i) for i in range(5)],[])
            db.executescript("CREATE TABLE details(id,at,data); CREATE TABLE seen(id,at,price,data);")
            data=json.dumps(dict(title="Samsung 990 Pro 2TB",city="moskva"))
            later=AT.replace("01Z","04Z")
            db.execute("INSERT INTO seen VALUES (?,?,?,?)",("100000",later,1000,data))
            db.execute("INSERT INTO details VALUES (?,?,?)",("100000",later,json.dumps(dict(currentPrice="1000"))))
            db.execute("INSERT INTO details VALUES (?,?,?)",("100001",later,json.dumps(dict(description="Рeплика"))))
            day=public_history(db)["days"][0]
            self.assertEqual((day["priced_times"],day["groups"][0]["count"]),(6,3))

    def test_aux_categories(self):
        from avito_preliminary import suggest
        from avito_facets import inspect_offer
        for text,category in [("Блок питания Corsair HX1000 1000W","psu"),
                              ("Кулер для процессора 2011-3","cooling"),
                              ("Корпус E-ATX","case")]:
            self.assertEqual(suggest(text),category)
            self.assertEqual(inspect_offer(text,"Полностью исправен")["composition"],"product")
        self.assertEqual(suggest("Кулер для RTX 3090"),"accessory")

    def test_like_for_like(self):
        from avito_station import comparable_gpu
        result=comparable_gpu([dict(groups=[dict(model=x,region="СПб",median=38000,count=5)
                                 for x in ("3060-12","4060ti-16","5060ti-16")])])
        self.assertIn("76.92",result)
        self.assertIn("93.46",result)
        self.assertNotIn("4060 Ti",result)
