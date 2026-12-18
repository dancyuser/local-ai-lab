import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import avito_hourly as a


def verified_search(url,data):
    evidence=dict(q="control",pmax="control",f="control",s="url")
    if parse_qs(urlsplit(url).query).get("d")==["1"]:
        evidence["d"]="control"
    return dict(url=url,data=data,nextPage=False,filters=dict(evidence=evidence,missing=[]))


class Source:
    price = "36 000 ₽"

    def read(self, url, detail=False):
        if detail:
            return {"description": "<script>bad()</script> в наличии 3 шт.",
                    "attributes": "Бренд: MSI RTX 3060 12GB"}
        row = dict(title="RTX 3060 12 GB", price=self.price,
                   url="https://www.avito.ru/sankt-peterburg/gpu/item_123456?x=1",
                   author="Имя\n5,0\n·\n230 отзывов", rating="5,0")
        return [row, row]


class Hourly(unittest.TestCase):
    def setUp(self):
        self.db = a.database(":memory:")
        self.addCleanup(self.db.close)
        self.cfg = json.loads((a.HERE.parent / "marketplace/watch/avito.example.json").read_text(encoding="utf8"))
        self.assertTrue({g["id"] for g in a.policy()["targets"]} <= {g["id"] for g in self.cfg["groups"]})
        enabled = {g["id"] for g in self.cfg["groups"] if g["enabled"]}
        self.assertTrue({g["id"] for g in a.policy()["targets"] if g["category"] in
                         ("board","ram","cpu","bundle")} <= enabled)
        self.cfg["stream"]=False  # Exercise bounded legacy collector unless a stream test opts in.
        self.g = self.cfg["groups"][0]
        self.cfg["groups"] = [self.g]

    def test_filters(self):
        self.g.update(url="https://www.avito.ru/sankt-peterburg/gpu?f=x%2By&d=1&s=1",
                      filters={"pmin": 15000})
        args = parse_qs(urlsplit(a.search(self.cfg, self.g, 2)).query)
        self.assertEqual(args, dict(q=["RTX 3060 12GB"], p=["2"], f=["x+y"], d=["1"],
                                    s=["104"], pmax=["150000"], pmin=["15000"]))
        with self.assertRaises(ValueError):
            a.search(self.cfg, {"url": "https://www.avito.ru@example.org"})

    def test_scope(self):
        row = Source().read("")[0]
        for title in ["RTX 3060Ti", "RTX 3060 M нерабочая", "RTX 3050", "3060M"]:
            self.assertIsNone(a.card(dict(row, title=title), self.g, self.cfg))
        self.assertIsNone(a.card(dict(row, url=row["url"].replace("sankt-peterburg", "moskva")), self.g, self.cfg))
        self.assertIsNone(a.quantity({"description": "2 шт или 3 шт"}))
        self.assertIsNone(a.metrics({})["reviews"])
        self.assertEqual(a.metrics({"reviews":"0 отзывов"})["reviews"], 0)

    def test_history_and_privacy(self):
        source = Source()
        for run in (1, 2):
            self.db.execute("INSERT INTO scans VALUES(?,?,?,?)", (run, a.now(), "ok", "{}"))
            self.assertEqual(a.collect(self.db, run, self.cfg, source, {}), "ok")
            source.price = "29000"
        x, = a.snapshot(self.db, 2)
        self.assertEqual((x["price"], x["previous"], x["author"], x["reviews"], x["quantity_hint"]),
                         (29000, 36000, "Имя", 230, 3))
        files = {}
        with patch.object(a, "write", files.__setitem__):
            a.report(self.db)
            a.stage(self.db)
        self.assertNotIn("<script>", files["index.html"])
        self.assertNotIn("Имя", files["batch.jsonl"])
        self.assertNotIn("bad()", files["batch.jsonl"])
        a.validate(json.loads(files["batch.jsonl"]), a.policy())
        self.assertEqual(len(json.loads(files["latest.json"])["series"]), 2)

    def test_block_preserves_search(self):
        class BlockDetail(Source):
            def read(self, url, detail=False):
                if detail:
                    raise a.Blocked()
                return super().read(url)
        with self.assertRaises(a.Blocked):
            a.collect(self.db, 1, self.cfg, BlockDetail(), {})
        self.assertEqual(len(list(a.snapshot(self.db, 1))), 1)
        self.assertEqual(self.db.execute("select count(*) from details").fetchone()[0], 0)

    def test_local_price_check_after_redirect(self):
        source = Source()
        source.missing = ["pmax"]
        source.final_path = "/sankt-peterburg/gpu"
        for i, (price, expected) in enumerate([("150000", 1), ("150001", 0), ("Договорная", 0)], 1):
            source.price = price
            log = {}
            self.assertEqual(a.collect(self.db, i, self.cfg, source, log), "ok")
            self.assertEqual(log[self.g["id"]]["price_check"], "local")
            self.assertEqual(len(list(a.snapshot(self.db, i))), expected)
        self.assertFalse(a.price_matches(499, {"pmin":"500"}))
        self.assertTrue(a.price_matches(500, {"pmin":"500"}))

    def test_unverified_sort_and_delivery(self):
        source = Source()
        source.final_path = "/sankt-peterburg/gpu"
        source.missing = ["q", "s"]
        self.assertEqual(a.collect(self.db, 1, self.cfg, source, {}), "partial")
        self.assertEqual(len(list(a.snapshot(self.db, 1))), 1)
        source.missing = ["d"]
        self.assertEqual(a.collect(self.db, 2, self.cfg, source, {}), "partial")
        self.assertFalse(list(a.snapshot(self.db, 2)))

    def test_boxes_and_bundle(self):
        row = dict(target="3060-12",title="RTX 3060 12GB",price=35000,detail_at=a.now(),
                   attributes="Модель: NVIDIA RTX 3060 12GB")
        for text in ["Только коробка от RTX 3060", "Продам коробку без видеокарты",
                     "Кулер для RTX 3060, только вентилятор", "RTX 3060 на запчасти"]:
            self.assertFalse(a.assess(dict(row,description=text))["offers"])
        for text in ["Видеокарта RTX 3060. Коробка в комплекте.", "RTX 3060 в заводской упаковке"]:
            self.assertEqual(a.assess(dict(row, description=text))["offers"][0]["price"],35000)

    def test_multi_product(self):
        x = dict(id="123456",target="3090-24",title="RTX 3050/3080(Ti)/3090",price=25000,
                 detail_at=a.now(),url="https://www.avito.ru/test_123456",
                 description="RTX 3050 8GB 25 000 ₽\nRTX 3080 Ti 12GB 67000 руб.\nRТX 3090 24Gb❗140000₽\nОбслуживание:\nRTX 3050 8GB 500р.")
        self.assertEqual([o["price"] for o in a.assess(x)["offers"]],[140000])
        self.assertEqual([o["price"] for o in a.catalogue(x)],[25000,67000,140000])
        self.assertFalse(a.assess(dict(x,description="RTX 3050 / RTX 3090 25000 ₽"))["offers"])

    def test_parallel_regions_and_retry_only_restricted(self):
        import avito_native as native
        import avito_stream as stream
        urls=[a.search(self.cfg,stream.query(self.g,rf)) for rf in (0,1)]
        events=[]
        transport=native.Extension(10,events.append)
        rows=Source().read(urls[0])
        first=dict(url=urls[0],data=rows,elapsed=3000)
        second=dict(url=urls[1],data=rows,elapsed=4000)
        pair=dict(pair=[first,dict(blocked=True)],elapsed=4100)
        with patch.object(native,"receive",side_effect=[dict(manual=True),dict(manual=True),pair,second]), patch.object(
                native,"send") as sent, patch.object(native,"notify_manual") as alert, patch.object(native.time,"sleep"):
            self.assertEqual(transport.pair(*urls)["blocked"],1)
            self.assertEqual(sent.call_args.args[0]["pairedUrl"],urls[1])
            self.assertEqual(transport.read(urls[0]),rows)
            self.assertEqual(transport.read(urls[1]),rows)
            self.assertEqual(sent.call_count,2)
            self.assertEqual(sent.call_args.args[0]["url"],urls[1])
            self.assertEqual(alert.call_count,2)
            self.assertEqual([e["seconds"] for e in events if e and "seconds" in e],[300])
            self.assertFalse(transport.cached)

    def test_pair_stream_end_to_end(self):
        import avito_native as native
        import avito_stream as stream
        self.cfg.update(stream=True,groups=[self.g],detail_parallelism=1)
        self.db.execute("INSERT INTO scans VALUES(1,?,'running','{}')",(a.now(),))
        def respond(msg):
            if msg["detail"]:
                replies.append(dict(url=msg["url"],data=dict(description="ok",rating=5,reviews=10)))
                return
            first,second=msg["url"],msg["pairedUrl"]
            self.assertIn("/sankt-peterburg/",first)
            self.assertIn("/rossiya/",second)
            self.assertIn("d=1",second)
            raw=Source().read(first)[0]
            remote=dict(raw,url=raw["url"].replace("sankt-peterburg","moskva").replace("123456","654321"))
            replies.append(dict(pair=[verified_search(u,[raw,remote]) for u in (first,second)],elapsed=4000))
        log={}
        replies=[]
        with patch.object(native,"send",side_effect=respond) as sent, patch.object(
                native,"receive",side_effect=lambda:replies.pop(0)), patch.object(native.time,"sleep"):
            stream.collect(self.db,1,self.cfg,native.Extension(10),log,seconds=3)
        self.assertEqual(sent.call_count,3)
        self.assertEqual(len(log["_pairs"]["events"]),1)
        self.assertEqual(dict(self.db.execute("select origin,count(*) from qualified group by origin")),{"spb":1,"rf":1})
        self.assertEqual(self.db.execute("select count(*) from details").fetchone()[0],2)

    def test_detail_pair_commits_success_before_backoff(self):
        import avito_native as native
        import avito_stream as stream
        self.cfg.update(stream=True,detail_parallelism=2)
        self.db.execute("INSERT INTO scans VALUES(1,?,'running','{}')",(a.now(),))
        replies=[]
        requests=[]
        def respond(msg):
            requests.append(msg)
            if not msg["detail"]:
                raw=Source().read(msg["url"])[0]
                second=dict(raw,url=raw["url"].replace("123456","234567"))
                replies.append(dict(pair=[verified_search(url,[raw,second])
                            for url in (msg["url"],msg["pairedUrl"])],elapsed=5000))
            elif "pairedUrl" in msg:
                self.assertNotEqual(msg["url"],msg["pairedUrl"])
                replies.append(dict(pair=[dict(blocked=True),dict(url=msg["pairedUrl"],
                    data=dict(description="second",reviews=12,rating=5))],elapsed=4300))
            else:
                self.assertEqual(msg["url"],requests[1]["url"])
                self.assertEqual(self.db.execute("select count(*) from details").fetchone()[0],1)
                replies.append(dict(url=msg["url"],data=dict(description="first",reviews=20,rating=5)))
        log={}
        events=[]
        browser=native.Extension(10,events.append)
        with patch.object(native,"send",side_effect=respond),patch.object(
                native,"receive",side_effect=lambda:replies.pop(0)),patch.object(native.time,"sleep"):
            stream.collect(self.db,1,self.cfg,browser,log,seconds=3)
        self.assertFalse(browser.fast_details)
        self.assertFalse(browser.cached)
        self.assertEqual(len(requests),3)
        self.assertEqual(events[0]["seconds"],300)
        self.assertEqual(log["_speed"]["blocked"],1)
        self.assertEqual(log["_details"]["saved"],2)
        self.assertEqual(log["_details"]["pending"],0)
        self.assertEqual(self.db.execute("select count(distinct id) from details").fetchone()[0],2)

    def test_partial_detail_committed_while_other_tab_busy(self):
        import avito_native as native
        import avito_stream as stream
        self.cfg.update(stream=True,detail_parallelism=2,weighted_queue=True)
        self.db.execute("INSERT INTO scans VALUES(1,?,'running','{}')",(a.now(),))
        replies=[]
        requests=[]
        def respond(msg):
            requests.append(msg)
            if not msg["detail"]:
                raw=Source().read(msg["url"])[0]
                second=dict(raw,url=raw["url"].replace("123456","234567"))
                replies.append(dict(pair=[verified_search(url,[raw,second])
                            for url in (msg["url"],msg["pairedUrl"])],elapsed=5000))
            elif "pairedUrl" in msg:
                self.assertNotEqual(msg["url"],msg["pairedUrl"])
                self.assertTrue(msg["streamDetails"])
                reply=dict(url=msg["pairedUrl"],data=dict(description="second",reviews=12,rating=5))
                replies.extend([dict(part=1,reply=reply)]*2)
                replies.append(dict(pair=[dict(blocked=True),dict(url=msg["pairedUrl"],
                    data=dict(description="second",reviews=12,rating=5))],elapsed=4300))
            else:
                self.assertEqual(msg["url"],requests[1]["url"])
                self.assertEqual(self.db.execute("select count(*) from details").fetchone()[0],1)
                replies.append(dict(url=msg["url"],data=dict(description="first",reviews=20,rating=5)))
        def receive():
            if replies[0].get("elapsed")==4300:
                self.assertFalse(self.db.in_transaction)
                self.assertEqual(self.db.execute("SELECT count(*) FROM details").fetchone()[0],1)
            return replies.pop(0)
        log={}
        events=[]
        browser=native.Extension(10,events.append)
        with patch.object(native,"send",side_effect=respond),patch.object(
                native,"receive",side_effect=receive),patch.object(native.time,"sleep"):
            stream.collect(self.db,1,self.cfg,browser,log,seconds=3)
        self.assertEqual(log["_streamed"],1)
        self.assertFalse(browser.fast_details)
        self.assertFalse(browser.cached)
        self.assertEqual(len(requests),3)
        self.assertEqual(events[0]["seconds"],300)
        self.assertEqual(log["_speed"]["blocked"],1)
        self.assertEqual(log["_details"]["saved"],2)
        self.assertEqual(log["_details"]["pending"],0)
        self.assertEqual(self.db.execute("select count(distinct id) from details").fetchone()[0],2)

    def test_weighted_queue_and_recheck(self):
        import avito_stream as stream
        import avito_flow as flow
        import avito_queue as queue
        import time
        stream.setup(self.db)
        flow.prepare(self.db,[self.g],1,{})
        raw=Source().read("")[0]
        for n in range(8):
            item=dict(raw,url=raw["url"].replace("123456",str(200000+n)),
                      title=("Коробка от " if not n else "")+raw["title"],
                      price=str(100+n*1000),excerpt="Тест   описания")
            stream.enqueue(self.db,None,item,[self.g],self.g["id"],a.now())
        jobs=queue.schedule(self.db,1,1,8)
        self.assertEqual(len({j["id"] for j in jobs}),8)
        self.assertEqual(jobs[0]["slot"],"price")
        self.assertEqual(jobs[0]["price"],1100)
        now=time.time()
        self.db.execute("UPDATE inbox SET checked=?",(now,))
        stream.enqueue(self.db,None,dict(item,excerpt="Тест описания"),[self.g],self.g["id"],a.now())
        self.assertFalse(queue.schedule(self.db,2,0,1))
        self.db.execute("UPDATE inbox SET checked=?",(now-8*86400,))
        self.assertEqual(queue.schedule(self.db,2,19,1)[0]["slot"],"refresh")
        stream.enqueue(self.db,None,dict(item,excerpt="Изменилось"),[self.g],self.g["id"],a.now())
        self.assertEqual(queue.schedule(self.db,2,0,1)[0]["id"],"200007")
        jobs=queue.schedule(self.db,2,19,6)
        self.assertEqual([job["id"] for job in jobs],["200007"])

    def test_wall_hour_counts_unique_and_net(self):
        import avito_flow as flow
        import avito_stream as stream
        stream.setup(self.db)
        flow.prepare(self.db,[self.g],1,{})
        for stamp,result,pending in [("2000-01-01","saved",10),(a.now(),"saved",8),
                                        (a.now(),"saved",7),(a.now(),"error",9)]:
            self.db.execute("INSERT INTO flow_events VALUES(1,?,'detail','gpu','id',?,20,?)",
                            (stamp,pending,result))
        self.assertEqual(flow.hourly_progress(self.db),dict(saved=1,errors=1,pages=0,net=1))

    def test_price_groups(self):
        from avito_queue import price_group
        self.assertIsNone(price_group("cpu","xeon-other","Xeon 2680v4 и 2650v4"))
        self.assertEqual(price_group("cpu","xeon-other","Xeon E5-2680 в4"),"2680v4")
        self.assertNotEqual(price_group("cpu","xeon-other","Xeon E5-2680 v4"),
                            price_group("cpu","xeon-other","Xeon E5-2680 v3"))
        self.assertIsNone(price_group("gpu","3060-12","RTX 3060 8GB"))
        self.assertIsNone(price_group("gpu","3060-12","RTX 3060 и RTX 3090"))

    def test_wall_hour_boundary_and_distinct_ids(self):
        import avito_flow as flow
        import avito_stream as stream
        import avito_benchmark as bench
        from datetime import datetime,timezone,timedelta
        stream.setup(self.db)
        flow.prepare(self.db,[self.g],1,{})
        self.db.execute("CREATE TABLE detail_batches(started REAL,blocked INT)")
        start=datetime(2026,1,1,tzinfo=timezone.utc)
        for run,delta,lid in [(1,-1,"past"),(1,0,"id"),(2,599,"id"),(2,3599,"other"),(2,3600,"late")]:
            stamp=(start+timedelta(seconds=delta)).isoformat()
            self.db.execute("INSERT INTO details VALUES(?,?,?,?)",(run,lid,stamp,'{}'))
            self.db.execute("INSERT INTO flow_events VALUES(?,?,'detail','gpu',?,20,40,'saved')",
                            (run,stamp,lid))
        result=bench.measure(self.db,start,dict(flow=0,pages=0,pending=22,total=40),
                             [self.g],now=start+timedelta(hours=1))
        self.assertTrue(result["complete"])
        self.assertEqual(result["unique"],2)
        self.assertEqual(result["ten_minutes"],[1,0,0,0,0,1])
        self.assertIn("Контрольный час",bench.render(result))

    def test_individual_empty_listing_is_not_general_latency(self):
        from avito_native import rolling_latency
        import avito_stream as stream
        ok=dict(data={"description":"OK"},elapsed=4000)
        blank=dict(data={},elapsed=16000)
        self.assertEqual(rolling_latency([ok]*5+[blank]),4000)
        self.assertEqual(rolling_latency([ok]*4+[blank,blank]),16000)
        self.assertEqual(rolling_latency([ok]*5+[dict(blank,elapsed=25000)]),25000)
        cfg=dict(adaptive_details=True,rolling_details=True,stable_pacing=True,detail_parallelism=2)
        log={}
        for _ in range(2):
            stream.adapt_details(cfg,log,dict(blocked=False,ms=14000))
        log["_pacing"]["since"]-=301
        for _ in range(10):
            stream.adapt_details(cfg,log,dict(blocked=False,saved=True))
        self.assertEqual(stream.adapt_details(cfg,log),(2,15))
        stream.adapt_details(cfg,log,dict(blocked=True))
        log["_pacing"]["since"]-=301
        for _ in range(10):
            stream.adapt_details(cfg,log,dict(blocked=False,saved=True))
        self.assertEqual(stream.adapt_details(cfg,log),(1,20))

    def test_overdue_regions_before_new_sweep(self):
        import time
        import avito_flow as flow
        import avito_stream as stream
        stream.setup(self.db)
        flow.prepare(self.db,[self.g],1,{})
        for rf in (0,1):
            self.db.execute("INSERT INTO crawl(target,rf,next,head) VALUES(?,?,0,?)",
                            (self.g["id"],rf,time.time()-5600-rf))
        self.assertEqual(flow.overdue_head(self.db,1)["rf"],1)
        self.db.execute("INSERT INTO page_events(run,at,target,rf,requested,actual,state) VALUES(1,?,?,1,1,1,'single')",
                        (a.now(),self.g["id"]))
        self.assertEqual(flow.overdue_head(self.db,1)["rf"],0)
        self.db.execute("UPDATE crawl SET head=?",(time.time(),))
        self.assertIsNone(flow.overdue_head(self.db,2))

    def test_preliminary_attributes_are_not_inventory(self):
        from avito_preliminary import attributes
        row=attributes("DDR4 2x32 ГБ HMA84GR7CJR4N","Новые, цена за комплект")
        self.assertEqual(row["sets"],[dict(modules=2,each_gb=32,total_gb=64)])
        self.assertIsNone(row["quantity"])
        self.assertIn("HMA84GR7CJR4N",row["models"])
        self.assertEqual(row["price_basis"],"за комплект")
        row=attributes("RTX 3060 12 ГБ","Б/у, в наличии 3 шт, цена за штуку")
        self.assertEqual((row["condition"],row["quantity"],row["memory_gb"]),("б/у",3,[12]))

    def test_strict_search_gate(self):
        import avito_native as native
        import avito_stream as stream
        browser=native.Extension(15)
        browser.require_filters=True
        url=a.search(self.cfg,stream.query(self.g,True))
        reply=dict(url=url,data=Source().read(url))
        browser.cached[url]=reply
        with self.assertRaisesRegex(ValueError,"filters unconfirmed"):
            browser.read(url)
        proof=dict(q="control",s="url",pmax="control",f="control",d="control")
        browser.cached[url]=dict(reply,filters=dict(evidence=proof,missing=[]))
        self.assertTrue(browser.read(url))
        browser.cached[url]=dict(reply,filters=dict(evidence=proof,missing=["route"]))
        with self.assertRaisesRegex(ValueError,"filters unconfirmed"):
            browser.read(url)

    def test_local_rating_and_unavailable(self):
        import avito_flow as flow
        import avito_stream as stream
        stream.setup(self.db)
        self.db.execute("INSERT INTO scans VALUES(1,?,'running','{}')",(a.now(),))
        flow.prepare(self.db,[self.g],1,{})
        self.db.execute("INSERT INTO crawl(target,rf,next) VALUES(?,0,0)",(self.g["id"],))
        class Local(Source):
            next_page=False
            missing=["f"]
            def read(self,url,detail=False):
                if detail:
                    raise ValueError("listing unavailable")
                self.filters=dict(evidence=dict(f="url"))
                row=super().read(url)[0]
                return [dict(row,rating=score,url=row["url"].replace("123456",str(123456+n)))
                        for n,score in enumerate(("4,6","4,7","4,9"))]
        browser=Local()
        job=self.db.execute("SELECT * FROM crawl").fetchone()
        stream.page(self.db,1,self.cfg,[self.g],job,False,browser,{self.g["id"]:{"error":"filters unconfirmed"}})
        self.assertEqual({x[0] for x in self.db.execute("SELECT id FROM inbox")},{"123457","123458"})
        self.assertEqual(self.db.execute("SELECT verified FROM filter_checks").fetchone()[0],0)
        self.assertEqual(browser.filters["evidence"]["f"],"local")
        self.assertEqual(browser.filters["excluded_rating"],1)
        job=self.db.execute("SELECT * FROM inbox LIMIT 1").fetchone()
        stream.visit(self.db,1,[self.g],job,browser,dict(attempted=0,errors={}))
        self.assertEqual(flow.pending(self.db),1)
        self.assertEqual(self.db.execute("SELECT reason FROM read_failures").fetchone()[0],"listing unavailable")
        self.assertEqual(self.db.execute("SELECT count(*) FROM details").fetchone()[0],0)

    def test_supervised_native_recovery(self):
        import avito_native as native
        self.db.execute("CREATE TABLE scan_owner(run INTEGER PRIMARY KEY,token TEXT)")
        self.db.execute("INSERT INTO scan_owner VALUES(1,'me')")
        self.db.execute("INSERT INTO scans VALUES(1,?,'running',?)",(a.now(),a.dump({"_queue_position":7})))
        self.db.commit()
        calls=[]
        def collect(db,run,cfg,browser,log,seconds):
            calls.append(seconds)
            if len(calls)==1:
                log["_queue_position"]=20
                raise KeyError("pages")
            self.assertEqual(log["_queue_position"],7)
            self.assertEqual(log["_automatic_restarts"][0]["seconds"],60)
            return "partial"
        with patch.object(a.time,"sleep") as sleep:
            result=a.supervised_collect(self.db,1,self.cfg,native.Extension(10),{},"me",collect)
        self.assertEqual(result,"partial")
        sleep.assert_called_once_with(60)
        self.assertEqual(len(calls),2)
        browser=native.Extension(10)
        browser.receiving=True
        with self.assertRaises(KeyError):
            a.supervised_collect(self.db,1,self.cfg,browser,{},"me",lambda *args,**kw: {}["bad"])

    def test_filter_audit_needs_both_regions_and_real_head(self):
        import avito_stream as stream
        import avito_filter_audit as audit
        stream.setup(self.db)
        for rf in (0,1):
            self.db.execute("INSERT INTO crawl(target,rf,next) VALUES(?,?,0)",(self.g["id"],rf))
        fields=dict(q="control",pmax="control",f="control",s="url")
        proof=dict(version=5,path=urlsplit(stream.query(self.g,False)["url"]).path.split("-ASg")[0],evidence=fields,accepted=True,actual=1,rows=2,counts=dict(passed=2),
                   controls=dict(q=True,pmax=True,f=True))
        self.db.execute("INSERT INTO filter_checks VALUES(1,?,?,0,1,1,?)",(a.now(),self.g["id"],a.dump(proof)))
        self.assertEqual(stream.audit_head(self.db,1,5)["rf"],1)
        self.db.execute("INSERT INTO filter_checks VALUES(1,?,?,1,1,1,?)",(a.now(),self.g["id"],a.dump(proof)))
        self.assertEqual(audit.matrix(self.db,[self.g],"")["summary"],{"confirmed":1,"failed":1})
        proof["path"]=urlsplit(stream.query(self.g,True)["url"]).path.split("-ASg")[0]
        fields.update(d="control",f="local")
        proof["controls"]["d"]=True
        proof["excluded_rating"]=0
        self.db.execute("UPDATE filter_checks SET verified=0,report=? WHERE rf=1",(a.dump(proof),))
        self.assertEqual(audit.matrix(self.db,[self.g],"")["summary"],{"confirmed":1,"local":1})
        self.assertIsNone(stream.audit_head(self.db,2,5))
        self.assertIsNotNone(stream.audit_head(self.db,2,6))

        # A stale success must not hide a newer failed check.
        for attempt in range(2):
            self.db.execute("INSERT INTO filter_checks VALUES(2,?,?,1,1,0,?)",
                            (a.now(),self.g["id"],a.dump(dict(version=5,accepted=False))))
            self.assertIsNone(stream.audit_head(self.db,2,5))
            self.db.execute("UPDATE filter_checks SET at='2026-01-01T00:00:00+00:00' WHERE run=2")
            entry=stream.audit_head(self.db,2,5)
            self.assertEqual(entry is not None,attempt==0)
        self.assertEqual(stream.audit_head(self.db,3,5)["rf"],1)

        self.db.execute("INSERT INTO filter_checks VALUES(2,?,?,0,1,0,'{}')",
                        ("2026-01-01T00:00:00+00:00",self.g["id"]))
        self.assertIsNotNone(stream.audit_head(self.db,3,5,(self.g["id"],0)))

    def test_browser_busy_retries_once(self):
        import avito_native as native
        busy=dict(error="Error: Tabs cannot be edited right now (user may be dragging a tab).")
        url="https://www.avito.ru/sankt-peterburg?q=cpu"
        for second in [busy,dict(url=url,data=[dict(title="test")])]:
            transport=native.Extension(18)
            with patch.object(native,"send") as send, patch.object(native,"receive",side_effect=[busy,second]), patch.object(native.time,"sleep") as sleep:
                if second==busy:
                    with self.assertRaisesRegex(ValueError,"Tabs cannot"):
                        transport.read(url)
                else:
                    self.assertEqual(transport.read(url),second["data"])
                self.assertEqual(send.call_count,2)
                sleep.assert_called_once_with(18)
                self.assertFalse(transport.pending)

    def test_model_page_preserves_controls(self):
        import avito_stream as stream
        url=a.search(self.cfg,stream.query(self.g,True),4)
        base=urlsplit(url)
        path=base.path+"/category-supermicro-x10"
        current=urlsplit(stream.model_page_url(url,path))
        self.assertEqual(current.path,path)
        self.assertEqual(current.query,base.query)
        for invalid in [path+"/../../",path+"?p=1",path+"#p=1","//other.invalid",None]:
            self.assertEqual(stream.model_page_url(url,invalid),url)

    def test_rotation_misses_and_prices(self):
        import avito_rotation as rot
        import avito_stream as stream
        import avito_flow as flow
        import avito_queue as aq
        import avito_prices as prices
        stream.setup(self.db)
        self.db.execute("INSERT INTO scans VALUES(1,?,'running','{}')",(a.now(),))
        key=self.g["id"]
        self.db.execute("INSERT INTO crawl(target,rf,next) VALUES(?,0,0)",(key,))
        flow.prepare(self.db,[self.g],1,{})
        raw=Source().read("")[0]
        lid,price=stream.enqueue(self.db,1,raw,[self.g],key,"2026-01-01T00:00:00+00:00")
        rot.prepare(self.db,[dict(target=key,rf=0,next=1,chain=[])],5)
        self.db.execute("UPDATE inbox SET at='2026-01-01T00:00:00+00:00',checked=100 WHERE id=?",(lid,))
        self.db.execute("UPDATE presence SET last_seen='2026-01-01T00:00:00+00:00'")
        self.assertFalse(aq.schedule(self.db,2,19,2))
        def observe(day,n,more,rows):
            rot.observe(self.db,key,0,n,f"2026-01-0{day}T00:00:0{n}+00:00",more,rows)
        self.db.execute("UPDATE crawl SET next=29")
        observe(2,1,True,[])
        self.assertIsNone(self.db.execute("SELECT started FROM rotation").fetchone()[0])
        self.db.execute("UPDATE crawl SET next=0")
        observe(2,1,True,[])
        observe(2,3,False,[])
        self.assertEqual(prices.histories(self.db)[1][lid],0)
        observe(2,2,False,[])
        self.assertEqual(prices.histories(self.db)[1][lid],1)
        observe(2,1,False,[])
        self.assertEqual(prices.histories(self.db)[1][lid],1)
        observe(3,1,False,[(lid,price)])
        observe(4,1,False,[(lid,20000)])
        history=prices.histories(self.db)
        self.assertEqual(history[1][lid],0)
        self.assertEqual([p for _,p in history[0][lid]][-1],20000)
        self.db.execute("UPDATE crawl SET head=100,next=2")
        self.assertFalse(rot.due(self.db,1,3699))
        self.assertTrue(rot.due(self.db,1,3700))
        completed=self.db.execute("SELECT completed FROM rotation").fetchone()[0]
        self.assertFalse(rot.tails(self.db,1,completed+86399))
        # Once per day, the next head starts the traversal. Never process an
        # old cursor before validating that head.
        self.assertFalse(rot.tails(self.db,1,completed+86400))
        observe(5,1,True,[])
        self.assertTrue(rot.tails(self.db,1,completed+86400))
        observe(5,2,False,[])
        self.assertFalse(rot.tails(self.db,1,completed+86400))

    def test_price_summary_and_light_labels(self):
        import avito_prices as prices
        import avito_light as light
        row=prices.summarize({("gpu","rf"):[(100,True),(200,False),(None,True)]})[0]
        self.assertEqual((row["median"],row["seen"],row["priced"],row["pending"]),(150,3,2,2))
        self.assertEqual(light.label("Чипсет: Intel"),"board")
        self.assertIsNone(light.label("Чипсет: Intel, тип: DDR4"))
        self.assertIsNone(light.label("Состояние: Б/у"))

    def test_offer_equivalence(self):
        from avito_stream import same_offer
        old=dict(price="34 000 ₽",title="RTX 3060",excerpt="Полный текст "*10)
        self.assertTrue(same_offer(old,dict(old,title="rtx  3060",price=34000,excerpt="Полный текст "*6+"…")))
        for delta in (dict(price="34001"),dict(title="RTX 3060 Ti"),dict(excerpt="Коробка"),
                      dict(excerpt="Полный текст "*10+" без карты")):
            self.assertFalse(same_offer(old,dict(old,**delta)))

    def test_filtered_sweep(self):
        import avito_stream as stream
        import avito_sweep as sweep
        import avito_flow as flow
        stream.setup(self.db)
        key=self.g["id"]
        self.db.execute("INSERT INTO scans VALUES(1,?,'running','{}')",(a.now(),))
        self.db.execute("INSERT INTO crawl(target,rf,next) VALUES(?,0,0)",(key,))
        flow.prepare(self.db,[self.g],1,{})
        path=urlsplit(stream.query(self.g,False)["url"]).path.split("-ASg")[0]
        def record(n,signature,rev=5):
            stamp=a.now()
            state="last" if n==3 else "next"
            proof=dict(version=rev,path=path,evidence=dict(q="control",pmax="control",f="control",s="url"),
                       accepted=True,actual=n,state=state,rows=2,counts=dict(passed=2),
                       controls=dict(q=True,pmax=True,f=True))
            self.db.execute("INSERT INTO filter_checks VALUES(1,?,?,0,?,1,?)",(stamp,key,n,a.dump(proof)))
            self.db.execute("INSERT INTO page_events VALUES(1,?,?,0,?,?,'link',?,?,2,0,'[]',3)",
                            (stamp,key,n,n,state,signature))
        record(1,"first")
        record(2,"old",4)
        record(3,"third")
        items=sweep.inspect(self.db,[self.g],5)
        self.assertEqual(items[0]["beyond"],[3])
        self.assertEqual(sweep.repair(self.db,items),[(key,0,2)])
        self.assertEqual(sweep.pending(self.db,items,1)["next"],2)
        record(2,"first")
        self.assertTrue(sweep.inspect(self.db,[self.g],5)[0]["duplicate"])
        record(2,"second")
        self.assertEqual(sweep.inspect(self.db,[self.g],5)[0]["next"],0)

    def test_snippet_hints(self):
        from avito_preliminary import preview
        self.assertTrue(preview("RTX 3060","Продаю только коробку")[0])
        self.assertFalse(preview("RTX 3060","С родной коробкой")[0])
        self.assertTrue(preview("Xeon E5","Цена за комплект")[1])
        self.assertEqual(preview("Каталог","RTX 3060 — 22 000 ₽; RTX 3090 — 65 000 ₽")[2],
                         (("3060",22000),("3090",65000)))
        self.assertFalse(preview("Каталог","RTX 3060 и RTX 3090 за 55 000 ₽")[2])

    def test_rolling_partial_stop(self):
        import avito_native as native
        browser=native.Extension(15)
        browser.stable_pacing=True
        browser.rolling_supported=True
        urls=["https://www.avito.ru/sankt-peterburg/gpu/item_"+str(123456+i) for i in range(6)]
        calls=[]
        browser.on_part=lambda i,r:calls.append(i)
        reply=dict(url=urls[1],data=dict(description="okay"),elapsed=5000)
        replies=[dict(part=1,reply=reply),dict(pair=[dict(blocked=True,elapsed=9000),reply],
                    elapsed=15000,starts=[0,1],rollingSupported=True)]
        with patch.object(native,"send") as send,patch.object(native,"receive",side_effect=replies):
            timing=browser.pair(*urls[:2],detail=True,extra=urls[2:],interval=15)
        self.assertTrue(send.call_args[0][0]["rolling"])
        self.assertEqual(timing["blocked"],1)
        self.assertEqual(timing["ms"],9000)
        self.assertEqual(calls,[1])
        self.assertEqual(set(browser.cached),set(urls[:2]))
        self.assertFalse(browser.fast_details)

    def test_repeat_sweep_gap_is_recoverable(self):
        import avito_flow as flow
        import avito_stream as stream
        stream.setup(self.db)
        flow.prepare(self.db,[self.g],1,{})
        self.db.execute("INSERT INTO crawl(target,rf,next) VALUES(?,0,4)",(self.g["id"],))
        self.db.execute("UPDATE walk SET state='gap',depth=3 WHERE rf=0")
        with patch.object(flow,"coverage",return_value={(self.g["id"],0):dict(revisited=True,completed=0)}):
            self.assertEqual(flow.unfinished(self.db,1)["next"],4)

    def test_title_hints_only(self):
        from avito_preliminary import suggest
        for title,expected in [("Коробка от RTX 3060","accessory"),("Райзер Tesla V100","accessory"),
                              ("Материнская плата X99 + Xeon E5","bundle"),("HMA84GR7CJR4N","ram"),
                              ("RTX 3060 12GB","gpu"),("Что-то","other")]:
            self.assertEqual(suggest(title),expected,title)

    def test_pair_interval_includes_load_and_legacy_fallback(self):
        import avito_native as native
        raw=Source().read("")[0]
        first=raw["url"].split("?")[0]
        second=first.replace("123456","234567")
        left=dict(url=first,data=dict(description="first"))
        right=dict(url=second,data=dict(description="second"))
        browser=native.Extension(10)
        response=dict(pair=[left,right],elapsed=4000)
        with patch.object(native,"receive",side_effect=[response,left]),patch.object(
                native,"send"),patch.object(native.time,"monotonic",side_effect=[0,4,5,10,14]),patch.object(
                native.time,"sleep") as sleep:
            browser.pair(first,second,True)
            self.assertEqual(browser.read(first,True)["description"],"first")
            self.assertEqual(browser.read(second,True)["description"],"second")
            self.assertIsNone(browser.pair(first,second,True))
            self.assertFalse(browser.fast_details)
            self.assertEqual(browser.read(first,True)["description"],"first")
            sleep.assert_called_once_with(5)

    def test_four_details_unique_with_error_and_short_tail(self):
        import avito_native as native
        import avito_stream as stream
        self.cfg.update(stream=True,detail_parallelism=4,detail_interval=7)
        self.db.execute("INSERT INTO scans VALUES(1,?,'running','{}')",(a.now(),))
        replies=[]
        sizes=[]
        def respond(msg):
            urls=[msg["url"],msg["pairedUrl"],*msg["extraUrls"]]
            if msg["detail"]:
                sizes.append(len(urls))
                self.assertEqual(len(urls),len(set(urls)))
                group=[dict(url=u,data=dict(description=a.canonical(u),rating=5,reviews=20)) for u in urls]
                if len(group)==4:
                    group[2]={"error":"missing description and specifications"}
            else:
                raw=Source().read(msg["url"])[0]
                cards=[dict(raw,url=raw["url"].replace("123456",str(100000+i))) for i in range(7)]
                group=[verified_search(url,cards) for url in urls]
            replies.append(dict(pair=group,elapsed=4000))
        with patch.object(native,"send",side_effect=respond),patch.object(
                native,"receive",side_effect=lambda:replies.pop(0)),patch.object(native.time,"sleep"):
            stream.collect(self.db,1,self.cfg,native.Extension(10),{},seconds=3)
        self.assertEqual(sizes,[4,3])
        recorded=list(self.db.execute("select id,data from details"))
        self.assertEqual(len(recorded),6)
        for lid,data in recorded:
            self.assertEqual(lid,json.loads(data)["description"])
        self.assertEqual(self.db.execute("select count(*) from inbox where failed=1").fetchone()[0],1)
        self.assertEqual([tuple(r) for r in self.db.execute("select width,interval from detail_batches")],[(4,7),(3,7)])

    def test_hourly_heads_across_restart(self):
        import avito_flow as flow
        import avito_stream as s
        s.setup(self.db)
        self.db.execute("INSERT INTO scans VALUES(1,?,'running','{}')",(a.now(),))
        flow.prepare(self.db,[self.g],1,{})
        key=self.g["id"]
        for rf in (0,1):
            self.db.execute("INSERT INTO crawl(target,rf,next) VALUES(?,?,0)",(key,rf))
            self.db.execute("INSERT INTO page_events(run,at,target,rf,requested,actual,state) VALUES(1,?,?,?,1,1,'single')",(a.now(),key,rf))
        self.assertEqual(flow.choose_page(self.db,2,rolling=True),(None,None,None))
        self.db.execute("UPDATE page_events SET state='error' WHERE rf=1")
        self.assertEqual(flow.choose_page(self.db,2,rolling=True)[0]["rf"],1)
        self.db.execute("UPDATE page_events SET at='2020-01-01T01:00:00+00:00' WHERE rf=0")
        self.assertEqual(flow.choose_page(self.db,2,rolling=True)[0]["rf"],0)

    def test_stable_cycle_resume_and_recovery(self):
        import avito_stream as s
        cfg=dict(adaptive_details=True,stable_pacing=True,detail_parallelism=4,detail_interval=8)
        log={}
        self.assertEqual(s.adapt_details(cfg,log),(2,15))
        self.assertEqual(s.adapt_details(cfg,log,dict(ms=25000,blocked=0)),(1,20))
        self.db.execute("INSERT INTO scans VALUES(1,?,'partial',?)",(a.now(),a.dump(log)))
        resumed={}
        s.resume_pacing(self.db,2,cfg,resumed)
        self.assertEqual(s.adapt_details(cfg,resumed),(1,20))
        self.assertEqual(s.adapt_details(cfg,resumed,dict(blocked=False,saved=True)),(1,20))
        s.adapt_details(cfg,resumed,dict(blocked=False,saved=False))
        self.assertEqual(resumed["_pacing"]["quick"],1)
        s.adapt_details(cfg,resumed,dict(blocked=True))
        self.assertEqual(resumed["_pacing"]["quick"],0)
        resumed["_pacing"]["since"]-=901
        for _ in range(10):
            s.adapt_details(cfg,resumed,dict(blocked=False,saved=True))
        self.assertEqual(s.adapt_details(cfg,resumed),(2,15))

    def test_stable_interval_counts_loading(self):
        import avito_native as native
        browser=native.Extension(15)
        browser.stable_pacing=True
        browser.last=107
        browser.start_anchor=100
        url=a.search(self.cfg,self.g)
        with patch.object(native,"send"),patch.object(native,"receive",return_value=dict(url=url,data=Source().read(url))),patch.object(native.time,"monotonic",return_value=108),patch.object(native.time,"sleep") as sleep:
            browser.read(url)
        sleep.assert_called_once_with(7)

    def test_repeated_parse_error_defers_only_matching_id(self):
        import avito_flow as flow
        import avito_stream as s
        s.setup(self.db)
        self.db.execute("INSERT INTO scans VALUES(1,?,'running','{}')",(a.now(),))
        flow.prepare(self.db,[self.g],1,{})
        raw=Source().read("")[0]
        s.enqueue(self.db,1,raw,[self.g],self.g["id"],a.now())
        job=flow.pick(self.db,1)
        source=Source()
        with patch.object(source,"read",side_effect=ValueError("missing")):
            for run in (1,2):
                s.visit(self.db,run,[self.g],flow.pick(self.db,run),source,dict(attempted=0,errors={}))
        self.assertIsNone(flow.pick(self.db,3))
        self.assertEqual(flow.pending(self.db),1)
        s.enqueue(self.db,3,dict(raw,price="18000"),[self.g],self.g["id"],a.now())
        self.assertEqual(flow.pick(self.db,3)["id"],job["id"])

    def test_slow_page_recovery_carries_across_hour(self):
        import avito_stream as stream
        cfg=dict(adaptive_details=True,stable_pacing=True,rolling_details=True,
                 detail_parallelism=4,detail_interval=8)
        log={}
        self.assertEqual(stream.adapt_details(cfg,log,dict(ms=35000,blocked=0)),(1,20))
        for _ in range(9):
            stream.adapt_details(cfg,log,dict(saved=True,blocked=False))
        log["_pacing"]["since"]-=301
        self.db.execute("INSERT INTO scans VALUES(1,?,'partial',?)",(a.now(),a.dump(log)))
        resumed={}
        stream.resume_pacing(self.db,2,cfg,resumed)
        self.assertEqual(stream.adapt_details(cfg,resumed,dict(saved=True,blocked=False)),(2,15))
        stream.adapt_details(cfg,resumed,dict(blocked=True))
        resumed["_pacing"]["since"]-=301
        for _ in range(11):
            self.assertEqual(stream.adapt_details(cfg,resumed,dict(saved=True,blocked=False)),(1,20))

    def test_adaptive_latency_and_warning(self):
        from avito_stream import adapt_details
        cfg=dict(adaptive_details=True,detail_parallelism=4,detail_interval=8)
        log={}
        def step(ms,blocked=0):
            return adapt_details(cfg,log,dict(ms=ms,blocked=blocked))
        self.assertEqual(step(12000),(4,8))
        self.assertEqual(step(12000),(3,10))
        self.assertEqual(step(25000),(2,15))
        for _ in range(9):
            self.assertEqual(step(5000),(2,15))
        self.assertEqual(step(5000),(2,15))
        log["_pacing"]["since"]-=301
        self.assertEqual(step(5000),(3,10))
        self.assertEqual(step(4000,1),(1,20))
        for _ in range(12):
            self.assertEqual(step(4000),(1,20))
        self.assertEqual(len(log["_pacing"]["changes"]),4)
        log["_pacing"]["since"]-=901
        for _ in range(9):
            self.assertEqual(adapt_details(cfg,log,dict(blocked=False,saved=True)),(1,20))
        self.assertEqual(adapt_details(cfg,log,dict(blocked=False,saved=True)),(2,15))
        self.assertEqual(adapt_details(cfg,{},manual=True),(1,20))

    def test_shared_backoff_preserves_all_four_jobs(self):
        import avito_native as native
        import avito_stream as stream
        self.cfg.update(stream=True,detail_parallelism=4,detail_interval=8)
        self.db.execute("INSERT INTO scans VALUES(1,?,'running','{}')",(a.now(),))
        replies=[]
        events=[]
        def respond(msg):
            if not msg["detail"]:
                raw=Source().read(msg["url"])[0]
                cards=[dict(raw,url=raw["url"].replace("123456",str(100000+i))) for i in range(4)]
                group=[verified_search(url,cards) for url in [msg["url"],msg["pairedUrl"]]]
                replies.append(dict(pair=group,elapsed=4000))
            elif msg.get("pairedUrl"):
                replies.append(dict(pair=[dict(blocked=True)]*4,elapsed=4000))
            else:
                replies.append(dict(url=msg["url"],data=dict(description="test")))
        browser=native.Extension(10,events.append)
        with patch.object(native,"send",side_effect=respond),patch.object(
                native,"receive",side_effect=lambda:replies.pop(0)),patch.object(native.time,"sleep"):
            stream.collect(self.db,1,self.cfg,browser,{},seconds=3)
        self.assertEqual([e["seconds"] for e in events if e],[300])
        self.assertFalse(browser.cached)
        self.assertEqual(self.db.execute("SELECT count(distinct id) FROM details").fetchone()[0],4)
        self.assertEqual(self.db.execute("SELECT blocked FROM detail_batches").fetchone()[0],4)

    def test_detail_limits_and_old_worker(self):
        import avito_native as native
        import avito_stream as stream
        self.assertEqual(stream.detail_limits({"detail_parallelism":4,"detail_interval":6}),(4,6))
        for n,t in [(5,10),(3,0),(4,"5"),(True,7),(2,float("nan"))]:
            self.assertEqual(stream.detail_limits(dict(detail_parallelism=n,detail_interval=t)),(1,10))
        url=Source().read("")[0]["url"].split("?")[0]
        urls=[url.replace("123456",str(100000+i)) for i in range(4)]
        transport=native.Extension(10)
        response=dict(pair=[dict(url=u,data=dict(description="ok")) for u in urls[:2]],elapsed=3000)
        with patch.object(native,"receive",return_value=response),patch.object(native,"send"):
            transport.pair(*urls[:2],detail=True,extra=urls[2:],interval=8)
        self.assertFalse(transport.fast_details)
        self.assertEqual(list(transport.cached),urls[:2])
        for u in urls[:2]:
            self.assertEqual(transport.read(u,True)["description"],"ok")

    def test_retry_disappearing_search_tab_every_five_minutes(self):
        import avito_native as native
        url=a.search(self.cfg,self.g)
        missing={"error":"Error: No tab with id: 123"}
        good={"url":url,"data":Source().read(url)}
        events=[]
        transport=native.Extension(10,events.append)
        with patch.object(native,"receive",side_effect=[missing,missing,good]), patch.object(
                native,"send") as sent,patch.object(native.time,"sleep") as sleep:
            self.assertEqual(transport.read(url),good["data"])
            self.assertEqual(sent.call_count,3)
            self.assertEqual([e["seconds"] for e in events if e],[300,300])
            self.assertEqual(sleep.call_count,2)
            self.assertIsNone(events[-1])

    def test_resume_fixed_retry(self):
        import avito_native as native
        old=dict(seconds=3600,retry_at="2026-12-17T21:00:00+00:00",attempt=6)
        transport=native.Extension(10,pending=old)
        self.assertEqual(transport.pending["retry_at"],"2026-12-17T20:05:00+00:00")
        self.assertEqual(transport.pending["attempt"],6)

    def test_retry_with_manual_confirmation(self):
        import avito_native as native
        url = a.search(self.cfg,self.g)
        events = []
        transport = native.Extension(30,events.append)
        manual = {"manual":True,"signal":"button"}
        valid = {"url":url, "data":Source().read(url)}
        with patch.object(native, "receive", side_effect=[{"blocked":True}]*6 + [manual,valid,valid]), \
             patch.object(native,"send") as sent, patch.object(native,"notify_manual") as alert, \
             patch.object(native.time,"sleep") as sleep:
            self.assertEqual(transport.read(url),valid["data"])
            transport.read(url)
            self.assertEqual([x["seconds"] for x in events[:-2]], [300]*6)
            self.assertTrue(events[-2]["manual"])
            self.assertIsNone(events[-1])
            self.assertEqual(sent.call_count,8)
            alert.assert_called_once()
            self.assertAlmostEqual(sleep.call_args.args[0],30,delta=1)

    def test_resume(self):
        original = self.g
        more = dict(original,id="extra",query="extra")
        self.cfg["groups"].append(more)
        run,log = a.begin_run(self.db,self.cfg,True)
        log["_source"] = {"browser":"Chrome extension"}
        class Interrupted(Source):
            def read(self,url,detail=False):
                if "extra" in url:
                    raise a.Blocked()
                return super().read(url,detail)
        with self.assertRaises(a.Blocked):
            a.collect(self.db,run,self.cfg,Interrupted(),log)
        run2,log = a.begin_run(self.db,self.cfg,True)
        self.assertEqual(run2,run)
        self.assertEqual(log["_resume"]["completed"],[original["id"]])
        source = Source()
        with patch.object(source,"read",wraps=source.read) as read:
            a.collect(self.db,run,self.cfg,source,log)
            self.assertEqual(read.call_count,2)
            self.assertIn("extra",read.call_args_list[0].args[0])
        self.assertEqual(len(list(a.snapshot(self.db,run))),2)

    def test_local_urls_and_categories(self):
        from avito_quality import listing_kind
        self.assertEqual(a.canonical("https://www.avito.ru/spb/mb/board_2.0_12345678"),"12345678")
        for slug in ("../a_123456", "a%2fb_123456", "a_12345", "a_123456?x=1"):
            with self.assertRaises(ValueError):
                a.canonical("https://www.avito.ru/spb/"+slug)
        cases = [("cpu","HP DL380 G9 24SFF / 2x 2699v3 / 96GB"),
                 ("cpu","Процессоры Xeon 2699v3 и 2698v3 на выбор"),
                 ("board","Huananzhi x99 f8 gaming + Xeon E5-2696 v4"),
                 ("gpu","Коробка от видеокарты Palit RTX 3060 12GB"),
                 ("ram","Samsung DDR4 32GB 2666MHz ECC REG серверная4шт")]
        for cat,title in cases:
            self.assertTrue(listing_kind(dict(title=title,category=cat,target="test")),title)
        self.assertIsNone(listing_kind(dict(title="Серверная память 32GB 2666 ECC REG", category="ram",target="test")))

    def test_offline_recheck_and_audit(self):
        import avito_audit
        import avito_recheck
        class Revision(Source):
            def read(self, url, detail=False):
                if detail:
                    return super().read(url,detail)
                raw = super().read(url)[0]
                return [dict(raw,url=raw["url"].replace("item_", "rev.2.0_")),
                        dict(raw,url=raw["url"].replace("sankt-peterburg","moskva").replace("123456","234567"))]
        self.db.execute("INSERT INTO scans VALUES(1,?,'running',NULL)", (a.now(),))
        self.g["title_pattern"]="no-match"
        second = dict(self.g,id="queued")
        log = {}
        a.collect(self.db,1,self.cfg,Revision(),log)
        self.g["title_pattern"]="3060"
        self.assertEqual(avito_recheck.replay(self.db,1,self.cfg)["3060-12"]["recovered"],1)
        self.assertEqual(len(list(a.snapshot(self.db,1))),0)
        avito_recheck.replay(self.db,1,self.cfg,True)
        avito_recheck.replay(self.db,1,self.cfg,True)
        self.assertEqual(len(list(a.snapshot(self.db,1))),1)
        self.assertNotIn("?x=1",self.db.execute("select rows_json from pages").fetchone()[0])
        self.cfg["groups"].append(second)
        self.db.execute("update plans set config=?",(a.dump(self.cfg),))
        report = avito_audit.review(self.db,1)
        self.assertEqual((report["queries"],report["responses"],report["distinct"]),(2,1,1))
        self.assertEqual(report["groups"][0]["excluded"]["region"],1)
        self.assertEqual(report["groups"][1]["state"],"в очереди")
        self.assertIn("rev.2.0_", avito_audit.render(report))

    def test_condition_and_memory(self):
        from avito_quality import listing_kind
        self.assertEqual(listing_kind(dict(title="Huananzhi X99 QD4 не запускается",category="board",target="x99-other")),
                         "указана неисправность")
        self.assertEqual(listing_kind(dict(title="Серверная память DDR4 32Gb 2933, 3200 ECC Reg",
                                          category="ram",target="rdimm-32-3200")), "несколько частот памяти")
        self.assertTrue(listing_kind(dict(title="E5-2699 V3 2шт",category="cpu",target="e5-2699v3")))
        self.assertIsNone(listing_kind(dict(title="DDR4 32GB 2Rx4 ECC REG 2666",category="ram",target="rdimm-32-2666")))

    def test_multiline_gpu_price(self):
        x = dict(id="123456", target="3060-12",price=44900,title="RTX 3060, Asus 3060Ti, Aorus 3080",
                 url="https://www.avito.ru/item_123456",detail_at=a.now(),
                 description="Видеокарта RТХ 3060\n(OC)\n12 Gb DDR6\n= 39 900 р.\n"
                             "RTX 3060 Ti\n8 Gb\n=44 900р.\nАОRUS RТХ 3080 GАМING ВОХ\n"
                             "На основе NVIDIА RТХ 3080\n10 Gb DDR6\n= 99 900 р.")
        self.assertEqual([p["price"] for p in a.assess(x)["offers"]],[39900])
        self.assertEqual([(p["model"],p["price"]) for p in a.catalogue(x)],
                         [("RTX 3060 12GB",39900),("RTX 3060TI 8GB",44900),("eGPU RTX 3080 10GB",99900)])
        self.assertFalse(a.assess(dict(x,description="RTX 3060\n12 Gb\nДоставка\n= 500 р."))["offers"])

    def test_kits_across_searches(self):
        import avito_kits as kits
        class Lots(Source):
            def read(self,url,detail=False):
                if detail:
                    return dict(description="Цена за комплект. Материнская плата X99 и Xeon 2699v3")
                base = super().read(url)[0]
                x = dict(base,title="X99-F8 + Xeon 2699v3 + 32Gb",price="150000 ₽")
                return [x,dict(x,url=x["url"].replace("123456","223456"),price="150001 ₽"),
                        dict(x,url=x["url"].replace("sankt-peterburg","moskva"))]
        self.db.execute("INSERT INTO scans VALUES(1,?,'ok','{}')",(a.now(),))
        self.cfg["groups"].append(dict(self.g,id="second"))
        a.collect(self.db,1,self.cfg,Lots(),{})
        self.assertFalse(list(a.snapshot(self.db,1)))
        for _ in range(2):
            items = kits.ingest(self.db,1,a.card,a.price_matches)
            self.assertEqual(len(items),1)
            x, = kits.snapshot(self.db,1)
            self.assertTrue(x["whole"])
            self.assertEqual(x["sources"],[self.g["id"],"second"])
        self.assertFalse(kits.parts("Сервер HP DL380 + 2x E5-2699 v3 + 32 Gb"))
        self.assertFalse(kits.parts("Intel Xeon E5-2699 v3 LGA 2011-3 X99"))
        self.assertEqual(kits.parts("DDR4 2x16GB REG ECC")["family"],"Набор памяти")
        self.assertFalse(kits.whole_price("продаю комплектом, цена за модуль"))

    def test_private_detail_error_keeps_link(self):
        import avito_daily as daily
        import avito_stream as stream
        from tempfile import TemporaryDirectory
        from zipfile import ZipFile
        stream.setup(self.db)
        raw=Source().read("")[0]
        raw["url"]=raw["url"].split("?")[0]
        lid=a.canonical(raw["url"])
        stream.enqueue(self.db,None,raw,[self.g],"gpu",a.now())
        log={"_details":{"errors":{lid:"missing description and specifications"}}}
        self.db.execute("INSERT INTO scans VALUES(1,?,'partial',?)",(a.now(),a.dump(log)))
        with TemporaryDirectory() as tmp, patch.object(a,"HOME",Path(tmp)):
            daily.export(self.db)
            name=str(daily.day_of(a.now()))
            with ZipFile(Path(tmp)/"daily"/(name+"-questions.zip")) as z:
                self.assertEqual(json.loads(z.read("errors.jsonl"))["url"],raw["url"])
                self.assertEqual(json.loads(z.read("questions.jsonl"))["id"],lid)

    def test_daily_data_questions_and_rollover(self):
        from tempfile import TemporaryDirectory
        from zipfile import ZipFile
        import avito_daily as daily
        class Difficult(Source):
            def read(self,url,detail=False):
                if detail:
                    return dict(description="Неясно, контакт +7 (999) 123-45-67 test@example.com")
                return super().read(url)
        with TemporaryDirectory() as tmp, patch.object(a,"HOME",Path(tmp)):
            for n,source in enumerate((Source(),Difficult()),1):
                self.db.execute("INSERT INTO scans VALUES(?,?,'partial','{}')",(n,"2026-12-15T21:01:00+00:00"))
                a.collect(self.db,n,self.cfg,source,{})
            with patch.object(a,"now",return_value="2026-12-16T20:50:00+00:00"):
                daily.export(self.db)
            root = Path(tmp)/"daily"
            def contents(kind):
                with ZipFile(root/("2026-12-16-"+kind+".zip")) as z:
                    self.assertIsNone(z.testzip())
                    return {key:z.read(key).decode() for key in z.namelist()}
            data = contents("data")
            self.assertTrue(json.loads(data["manifest.json"])["provisional"])
            self.assertEqual(len(data["observations.jsonl"].splitlines()),2)
            self.assertNotIn("Имя",str(data))
            self.assertNotIn("example.com",str(data))
            self.assertNotIn("bad()",str(data))
            a.validate(json.loads(data["batch.jsonl"]),a.policy())
            raw=contents("questions")["questions.jsonl"]
            self.assertNotIn("часть позиций",raw)
            self.assertIn("Неясно",raw)
            self.assertNotIn("example.com",raw)
            self.assertNotIn("999",raw)
            with patch.object(a,"now",return_value="2026-12-16T21:05:00+00:00"):
                daily.export(self.db)
                daily.export(self.db)
            self.assertFalse(json.loads(contents("data")["manifest.json"])["provisional"])
            self.assertEqual(contents("questions")["questions.jsonl"],raw)

    def test_cpu_choices_and_price_terms(self):
        import avito_daily as daily
        x = dict(id="123456",category="cpu",target="xeon-other",title="Процессоры Intel Xeon E5-2699 v3 и E5-2698 v3",
                 url="https://www.avito.ru/item_123456",detail_at=a.now(),
                 description="Модели: Intel Xeon E5-2699 v3 и Е5-2698 v3\nЦена: 2 599 ₽ за процессор")
        self.assertEqual([(r["model"],r["price"]) for r in a.catalogue(x)],[("E5-2699 v3",2599),("E5-2698 v3",2599)])
        self.assertFalse(a.catalogue(dict(x,description=x["description"].replace("за процессор","за оба"))))
        row, = a.catalogue(dict(x,title="Xeon E5-2690 v4",description="Цена за самовывоз с наличной оплатой 2300!!!"))
        self.assertEqual((row["price"],row["review"]),(2300,True))
        self.assertTrue(daily.unknown_model("Процессоры AMD EPYC"))
        self.assertFalse(daily.unknown_model("Процессор AMD EPYC 7302P"))

    def test_detail_overrides_title(self):
        x = dict(category="board",target="x99-f8",title="Материнская плата X99 F8",price=18000,pattern="F8",
                 detail_at=a.now(),description="Плата X99-F8 Gaming с процессором Xeon E5-2690 v3")
        self.assertFalse(a.assess(x)["offers"])
        y = dict(category="ram",target="rdimm-32-2666",title="Samsung 32GB ECC REG 2666",price=13000,
                 pattern=r"(?=.*32GB)(?=.*2666)",description="проверены",detail_at=a.now(),
                 attributes="RDIMM Объём одного модуля, ГБ: 32 Тактовая частота, МГц: 2666")
        self.assertTrue(a.assess(y)["offers"])
        self.assertFalse(a.assess(dict(y,attributes=y["attributes"].replace("32","16")))["offers"])

    def test_model_discrepancy_and_quantity(self):
        row = dict(title="AMD EPYC 7F52",target="7f52",category="cpu",pattern="7f52",price=20000,
                   description="7F52 в наличии",attributes="Модель: EPYC 7502",detail_at=a.now())
        self.assertIn("расходится",a.assess(row)["reason"])
        self.assertIsNone(a.quantity({"description":"Цена за 1шт"}))
        self.assertEqual(a.quantity({"description":"Цена за 1шт. В наличии 4 модуля"}),4)

    def test_dual_board_in_description(self):
        from avito_quality import board_with_cpu
        import avito_kits
        x = dict(title="Плата ZX-DU99D4",category="board",description="Плата с двумя процессорами E-2697v4, можно без видеокарты")
        self.assertTrue(board_with_cpu(x))
        self.assertTrue(avito_kits.parts(x["title"]+" + процессор "+x["description"])["variable"])

    def test_board_terms(self):
        x = dict(id="123456",category="board",target="tyan-s8030",title="Tyan S8030",url="",detail_at=a.now(),
                 description="При покупке с процом цена материнки будет 60000\nВерсия с 10гбит, ее цена 83000 рублей (в резерве)")
        self.assertEqual([r["price"] for r in a.catalogue(x)],[60000,83000])

    def test_stream_threshold_and_reviews(self):
        import avito_stream as s
        self.assertEqual([s.grade(n) for n in [None,0,1,4,5,9,10,99,100,123]],
            ["нет данных","без отзывов","сомнительно","сомнительно","приемлемо","приемлемо",
             "содержательно","содержательно","проверенный","проверенный"])
        x=dict(url="https://www.avito.ru/moskva/gpu/item_123456",rating=4.7,reviews=1)
        self.assertTrue(s.screen(x))
        self.assertIsNone(s.screen(dict(x,delivery=True)))
        self.assertIsNone(s.screen(dict(x,url=x["url"].replace("moskva","sankt-peterburg"))))
        for score in [4.6,None]:
            self.assertTrue(s.screen(dict(x,delivery=True,rating=score)))
        for category,(path,token) in s.CATEGORIES.items():
            for rf in (False,True):
                g=s.query(dict(self.g,category=category),rf)
                u=urlsplit(a.search(self.cfg,g,6))
                self.assertEqual(u.path,("/rossiya" if rf else "/sankt-peterburg")+path)
                args=parse_qs(u.query)
                self.assertEqual("d" in args,rf)
                self.assertEqual(args.get("f",[None])[0],token)
                self.assertEqual(args["p"],["6"])

    def test_stream_all_pages_details_and_cross_matches(self):
        import avito_stream as s
        self.cfg.update(stream=True)
        self.cfg["groups"].append(dict(self.g,id="7302p",category="cpu",query="EPYC",title_pattern="7302p"))
        self.db.execute("INSERT INTO scans VALUES(1,?,'running','{}')",(a.now(),))
        class Pages(Source):
            missing=[]
            calls=[]
            detail_ids=[]
            def read(self,url,detail=False):
                if detail:
                    self.detail_ids.append(a.canonical(url))
                    return dict(description="EPYC 7302P",rating=4.7,reviews=4)
                page=int(parse_qs(urlsplit(url).query).get("p",[1])[0])
                self.calls.append(page)
                self.next_page=page+1 if page<7 else False
                raw=super().read(url)[0]
                return [dict(raw,title="AMD EPYC 7302P" if i else "Без модели",
                    url=raw["url"].replace("sankt-peterburg","moskva").replace("123456",str(100000+page*10+i)))
                    for i in range(10)]
        browser=Pages()
        import itertools
        with patch.object(s.time,"time",side_effect=itertools.count(200000,6)):
            s.collect(self.db,1,self.cfg,browser,{},seconds=3)
        self.assertEqual(max(browser.calls),7)
        self.assertEqual(len(browser.detail_ids),70)
        self.assertEqual(len(set(browser.detail_ids)),70)
        rows=list(a.snapshot(self.db,1))
        self.assertEqual(len(rows),63)
        self.assertTrue(all(x["target"]=="7302p" and x["delivery"] and x["rating"]==4.7 for x in rows))
        self.assertEqual(self.db.execute("select count(*) from inspections").fetchone()[0],70)

    def test_persistent_backlog_after_interrupt(self):
        import avito_stream as s
        self.cfg.update(stream=True)
        class Pause(Source):
            next_page=False
            def read(self,url,detail=False):
                if detail:
                    raise a.Blocked("pause")
                return super().read(url)
        for run in [1,2]:
            self.db.execute("INSERT INTO scans VALUES(?,?,'running','{}')",(run,a.now()))
        with self.assertRaises(a.Blocked):
            s.collect(self.db,1,self.cfg,Pause(),{},seconds=1)
        self.assertEqual(self.db.execute("select count(*) from inbox where checked=0").fetchone()[0],1)
        browser=Source()
        browser.next_page=False
        s.collect(self.db,2,self.cfg,browser,{},seconds=1)
        self.assertEqual(self.db.execute("select count(*) from details where run=2").fetchone()[0],1)

    def test_pace_discovery_after_large_page_across_runs(self):
        import avito_flow as flow
        import avito_stream as stream
        stream.setup(self.db)
        flow.prepare(self.db,[self.g],1,{})
        def event(run,kind,total,result):
            self.db.execute("insert into flow_events values(?,?,?,?,?,?,?,?)",
                            (run,a.now(),kind,"gpu","card",0,total,result))
        event(1,"page",200,"next")
        event(1,"page",240,"next")
        event(1,"detail",240,"error")
        for _ in range(49):
            event(2,"detail",240,"saved")
        self.assertFalse(flow.allow_tail(self.db))
        event(2,"detail",240,"saved")
        self.assertTrue(flow.allow_tail(self.db))

    def test_confirmed_duplicate_page_advances_only_with_matching_number(self):
        import avito_flow as flow
        import avito_stream as stream
        stream.setup(self.db)
        key=self.g["id"]
        flow.prepare(self.db,[self.g],1,{})
        self.db.execute("INSERT INTO crawl(target,rf,next,signature) VALUES(?,0,2,'a')",(key,))
        self.db.execute("UPDATE walk SET state='gap',depth=1 WHERE rf=0")
        for n in (1,2,2):
            self.db.execute("INSERT INTO page_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (1,a.now(),key,0,n,1,"link","gap" if n==2 else "next","a",50,0,"[]",4))
        self.db.execute("INSERT INTO recoveries VALUES(?,?,?,?,?,?,?,?,?)",
            (1,key,0,2,a.now(),1,"link","displayed","gap"))
        self.assertFalse(flow.resume_duplicate(self.db,1,key,0))
        self.db.execute("UPDATE page_events SET actual=2 WHERE requested=2")
        self.assertTrue(flow.resume_duplicate(self.db,1,key,0))
        self.assertEqual(flow.coverage(self.db)[key,0]["depth"],2)
        import avito_connector as connector
        self.assertIn(",spb,2,100,2,,next",connector.coverage_csv(self.db))
        self.assertEqual(self.db.execute("select next from crawl").fetchone()[0],3)
        self.assertFalse(flow.resume_duplicate(self.db,1,key,0))
        self.assertEqual(self.db.execute("select count(*) from inbox").fetchone()[0],0)

    def test_terminal_redirect_does_not_forge_a_page(self):
        import avito_flow as flow
        import avito_stream as stream
        stream.setup(self.db)
        flow.prepare(self.db,[self.g],1,{})
        key=self.g["id"]
        for n,actual,rows in [(1,1,70),(2,2,32),(3,1,70),(3,1,70)]:
            self.db.execute("INSERT INTO page_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (1,a.now(),key,0,n,actual,"link","gap" if n==3 else "next",
                 "a",rows,0,'["p"]' if n==3 else "[]",3))
        self.assertIsNone(flow.boundary(self.db,key,0,3))
        self.db.execute("INSERT INTO page_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (1,a.now(),key,0,3,None,"unknown","error",None,0,0,"[]",None))
        self.db.execute("INSERT INTO page_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (1,a.now(),key,0,3,1,"link","gap","a",70,0,'["p"]',3))
        self.db.execute("INSERT INTO recoveries VALUES(?,?,?,?,?,?,?,?,?)",
            (1,key,0,3,a.now(),2,"link","displayed","gap"))
        self.assertEqual(flow.boundary(self.db,key,0,3),"short-page-redirect")
        self.assertEqual(flow.coverage(self.db)[key,0]["depth"],2)
        self.assertFalse(flow.coverage(self.db)[key,0]["completed"])
        self.db.execute("INSERT INTO crawl(target,rf,next) VALUES(?,0,3)",(key,))
        self.db.execute("UPDATE walk SET state='gap',depth=2 WHERE rf=0")
        flow.prepare(self.db,[self.g],1,{})
        self.assertEqual(self.db.execute("select next from crawl").fetchone()[0],3)
        flow.prepare(self.db,[self.g],2,{})
        self.assertEqual(self.db.execute("select next from crawl").fetchone()[0],0)
        self.assertEqual(flow.coverage(self.db)[key,0]["depth"],2)
        self.db.execute("INSERT INTO page_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (2,a.now(),key,0,1,1,"last","last","new",30,0,"[]",1))
        self.assertEqual(flow.coverage(self.db)[key,0]["completed"],1)
        self.db.execute("UPDATE page_events SET last=4")
        self.assertIsNone(flow.boundary(self.db,key,0,3))

    def test_resume_redirect_with_fresh_navigation(self):
        import avito_flow as flow
        import avito_stream as stream
        stream.setup(self.db)
        self.cfg.update(stream=True)
        self.db.execute("INSERT INTO scans VALUES(1,?,'running','{}')",(a.now(),))
        key=self.g["id"]
        self.db.execute("INSERT INTO crawl(target,rf,next) VALUES(?,0,0)",(key,))
        flow.prepare(self.db,[self.g],1,{})
        self.db.execute("UPDATE crawl SET next=2")
        self.db.execute("UPDATE walk SET state='gap',depth=1 WHERE rf=0")
        class Restore(Source):
            missing=[]
            last_page=2
            via="displayed"
            def read(self,url,detail=False):
                self.current_page=int(parse_qs(urlsplit(url).query).get("p",[1])[0])
                self.pager="last" if self.current_page==2 else "link"
                self.next_page=False if self.current_page==2 else 2
                rows=super().read(url)
                if self.current_page==2:
                    rows=[dict(row,url=row["url"].replace("123456","123457")) for row in rows]
                return rows
        job=flow.unfinished(self.db,1)
        stream.recover(self.db,1,self.cfg,[self.g],job,Restore(),{})
        self.assertEqual(tuple(self.db.execute("select previous,result from recoveries").fetchone()),(1,"last"))
        self.assertEqual(self.db.execute("select next from crawl").fetchone()[0],0)

    def test_connector_replay_and_private_input(self):
        import avito_connector as connector
        import avito_daily as daily
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp, patch.object(a,"HOME",Path(tmp)):
            self.db.execute("INSERT INTO scans VALUES(1,?,'partial','{}')",(a.now(),))
            a.collect(self.db,1,self.cfg,Source(),{})
            daily.export(self.db)
            root=Path(tmp)/"daily"
            first,events=connector.receive(list(root.glob("*-data.zip")),[])
            self.assertEqual(len(events),1)
            _,again=connector.receive(list(root.glob("*-data.zip")),events)
            self.assertEqual(again,events)
            with self.assertRaises(ValueError):
                connector.receive(list(root.glob("*-questions.zip")),[])
            with self.assertRaises(ValueError):
                connector.receive(list(root.glob("*-data.zip")),[dict(events[0],price_rub=1)])

    def test_verified_walk_requires_contiguous_pages(self):
        import avito_flow as flow
        import avito_stream as s
        s.setup(self.db)
        flow.prepare(self.db,[self.g],1,{})
        def add(run,n,actual,state):
            self.db.execute("INSERT INTO page_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (run,a.now(),"cpu",1,n,actual,"link",state,str(n),4,2,"[]",None))
            return flow.coverage(self.db)["cpu",1]
        add(1,1,1,"next")
        self.assertEqual(add(1,2,1,"gap")["blocked"],2)
        self.assertFalse(add(2,1,1,"single")["completed"])
        self.assertFalse(add(2,3,3,"last")["completed"])
        self.assertEqual(add(2,2,2,"last")["completed"],2)
        self.assertEqual(add(3,1,1,"next")["completed"],2)

    def test_queue_fresh_price_backlog(self):
        import avito_flow as flow
        import avito_stream as s
        s.setup(self.db)
        self.db.execute("INSERT INTO scans VALUES(1,?,'running','{}')",(a.now(),))
        flow.prepare(self.db,[self.g],1,{})
        for lid,price,age,first in [("old",None,"Вчера",1),("cheap","900","3 дня назад",2),
                                    ("fresh",12000,"1 час назад",3),("repeat",2000,None,0)]:
            raw=json.dumps(dict(price=price,published=age))
            stamp="2026-12-17T12:00:00+00:00"
            self.db.execute("INSERT INTO inbox VALUES(?,?,?,'gpu',1,0,0)",(lid,raw,stamp))
            flow.register(self.db,lid,dict(category="gpu",target="gpu"))
            self.db.execute("INSERT INTO qualified VALUES(?, 'spb', ?)",(lid,stamp if first else "2026-12-15T00:00:00+00:00"))
        self.assertEqual([flow.pick(self.db,1,mode=flow.queue_mode(i))["id"] for i in range(5)],
                         ["fresh","cheap","fresh","cheap","old"])
        self.assertEqual(flow.pick(self.db,1,[flow.pick(self.db,1,mode="price")],mode="price")["id"],"repeat")

    def test_fair_queue_and_no_repeats(self):
        import avito_flow as flow
        import avito_stream as s
        s.setup(self.db)
        self.db.execute("INSERT INTO scans VALUES(1,?,'running','{}')",(a.now(),))
        flow.prepare(self.db,[self.g],1,{})
        lanes=["gpu","board","cpu","ram","bundle","ssd","other"]
        for k in lanes:
            for i in range(40 if k=="gpu" else 2):
                lid=f"{k}{i}"
                self.db.execute("INSERT INTO inbox VALUES(?, '{}','',?,1,0,0)",(lid,k))
                flow.register(self.db,lid,dict(category=k,target=k))
                self.db.execute("INSERT INTO qualified VALUES(?, 'spb', '')",(lid,))
        self.db.execute("UPDATE inbox SET checked=1 WHERE id='gpu0'")
        picked=[]
        for i in range(14):
            job=flow.pick(self.db,1)
            picked.append(job["category"])
            self.assertNotEqual(job["id"],"gpu0")
            flow.mark_turn(self.db,job)
            self.db.execute("UPDATE inbox SET checked=9999999999 WHERE id=?",(job["id"],))
        self.assertEqual(set(picked[:7]),set(lanes))
        self.assertEqual(set(picked[7:]),set(lanes))
        self.assertEqual(flow.pending(self.db),37)
        self.db.execute("UPDATE inbox SET checked=0 WHERE id='board0'")
        self.assertEqual(flow.pick(self.db,1,gpu_first=True)["category"],"gpu")
        self.db.execute("UPDATE inbox SET failed=2 WHERE id LIKE 'gpu%'")
        self.assertEqual(flow.pick(self.db,3,gpu_first=True,mode="fresh")["category"],"board")
        self.assertEqual(flow.pick(self.db,3,gpu_first=True,mode="price")["category"],"board")
        self.assertEqual(flow.pick(self.db,3,gpu_first=True,mode="backlog")["category"],"gpu")
        for key in ("board","gpu"):
            self.db.execute("INSERT INTO crawl(target,rf,next) VALUES(?,0,0)",(key,))
            self.db.execute("INSERT INTO walk(target,rf,state) VALUES(?,0,'new')",(key,))
        self.assertEqual(flow.choose_page(self.db,1,["gpu"])[0]["target"],"gpu")

    def test_verified_page_or_gap(self):
        from avito_flow import assess_page,next_link
        browser=Source()
        browser.missing=["p"]
        browser.pager="link"
        browser.next_page=4
        self.assertEqual(assess_page(browser,3,[{}],"a","b")[1],"gap")
        browser.current_page=3
        self.assertEqual(assess_page(browser,3,[{}],"a","b"),(3,"next"))
        self.assertEqual(assess_page(browser,3,[{}],"a","a")[1],"gap")
        browser.pager="last"
        self.assertEqual(assess_page(browser,3,[{}],"a","b")[1],"last")
        url="https://www.avito.ru/rossiya?q=RTX&d=1&p=3"
        self.assertIsNone(next_link(url,"https://other.invalid/rossiya?p=4",3))
        self.assertIsNone(next_link(url,"https://www.avito.ru/rossiya?p=7",3))
        self.assertEqual(next_link(url,"https://www.avito.ru/rossiya?p=4&context=drop",3),
                         "https://www.avito.ru/rossiya?q=RTX&d=1&p=4")

    def test_repeated_page_is_not_a_success(self):
        import avito_stream as s
        self.cfg.update(stream=True)
        self.db.execute("INSERT INTO scans VALUES(1,?,'running','{}')",(a.now(),))
        class Repeats(Source):
            next_page=2
            pager="link"
            missing=[]
        log={}
        s.collect(self.db,1,self.cfg,Repeats(),log,seconds=1)
        self.assertEqual(self.db.execute("select count(*) from walk where state='gap'").fetchone()[0],2)
        self.assertEqual(self.db.execute("select count(*) from pages where abs(page)>1").fetchone()[0],0)
        self.assertEqual(self.db.execute("select count(*) from crawl where next=2").fetchone()[0],2)
        self.assertEqual(log["_details"]["saved"],1)

    def test_geo_precedes_queue(self):
        import avito_flow as flow
        local=Source().read("")[0]
        remote=dict(local,url=local["url"].replace("sankt-peterburg","moskva"))
        self.assertTrue(flow.accepts(local,False,set()))
        self.assertFalse(flow.accepts(local,True,set()))
        self.assertFalse(flow.accepts(remote,False,set()))
        self.assertTrue(flow.accepts(remote,True,set()))
        self.assertFalse(flow.accepts(remote,True,{"d"}))
        self.assertFalse(flow.accepts(dict(remote,delivery=False),True,set()))
