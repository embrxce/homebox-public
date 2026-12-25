"""python3 -m unittest: поиск, история цены, выбор и сообщение без сети, Claude и Telegram."""
import datetime as dt, json, os, tempfile, time, unittest
from pathlib import Path
from unittest import mock
import hunt as h

NOW = dt.datetime(2026, 12, 24, 12, 30, tzinfo=h.TZ)
# Настоящий ответ сайта от 2026-12-24, лишние поля убраны.
ROW = {"id": 27541771, "name": "Dell power edge SC1430 serveri", "full_address": "Toşkent ş., Yaşnobod tumani, Ohangrabo va Tabassum",
       "confiscant_categories_name": "Taşkiliy texnika vositalari", "start_price": 1413027.99, "zaklad_summa": 353257.0,
       "auction_date_str": "28.12.2026 10:00", "order_end_time_str": "28.12.2026 09:00"}


def row(i, date="28.12.2026", price=1_000_000, **k):
    return ROW | dict(id=i, start_price=price, auction_date_str=date + " 10:00", order_end_time_str=date + " 09:00") | k


def answer(*rows, pages=1, total=None):
    return dict(totalPages=pages, totalRows=len(rows) if total is None else total, rows=list(rows))


def says(score=9, market=5_000_000, **k):
    return lambda items: [dict(id=x["id"], what="Сервер <Dell>", market=market, score=score, why="Дёшево", risk="Включить", **k) for x in items]


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for name, value in dict(DB=Path(d.name) / "x/hunt.db", PAUSE=0, PC_STATUS=Path(d.name) / "pc.json").items():
            p = mock.patch.object(h, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.db = h.connect()
        self.addCleanup(self.db.close)

    def put(self, *rows, status=h.ACTIVE):
        for r in rows:
            h.save(self.db, h.lot(r, status))
        return {r["id"] for r in rows}

    def pick(self, ids, claude):
        lots = h.open_lots(self.db, ids, NOW)
        with mock.patch.object(h, "ask_claude", claude):
            h.judge(self.db, lots)
        return h.choose(self.db, lots)


class Site(Base):
    def test_real_row(self):
        x = h.lot(ROW, h.ACTIVE)
        self.assertEqual((x["price"], x["deposit"], x["until"]), (1413028, 353257, "2026-12-28T09:00:00+05:00"))

    def test_pages_and_a_bad_row(self):
        pages = {1: answer(row(1), {"id": 5}, pages=2), 2: answer(row(2), pages=2)}
        with mock.patch.object(h, "ask_site", lambda **k: pages[k["current_page"]]):
            self.assertEqual([x["id"] for x in h.search(h.ACTIVE, lot_number="server")], [1, 2])

    def test_a_word_the_site_did_not_understand_is_ignored(self):
        with mock.patch.object(h, "ask_site", lambda **k: answer(row(1), total=125242)):
            self.assertEqual(list(h.search(h.ACTIVE, lot_number="ssd")), [])
        with mock.patch.object(h, "ask_site", lambda **k: answer(row(1), total=23546)):
            self.assertEqual(len(list(h.search(h.FAILED, lot_number="kompyuter"))), 1)

    def test_one_failure_is_fine_and_a_dead_site_is_an_error(self):
        def site(**k):
            if k["lot_number" if "lot_number" in k else "confiscant_categories_id"] == "server":
                raise OSError("нет сети")
            return answer(row(1))
        with mock.patch.object(h, "ask_site", site):
            self.assertEqual(h.collect(self.db, [h.ACTIVE]), {1})
        with mock.patch.object(h, "ask_site", side_effect=OSError), self.assertRaises(SystemExit):
            h.collect(self.db, [h.ACTIVE])


class Memory(Base):
    def test_price_falls_between_auctions(self):
        self.put(row(1, "26.05.2025", 2_792_468), row(2, "05.06.2025", 2_000_000), status=h.FAILED)
        ids = self.put(row(3, price=279_247))
        x, = h.open_lots(self.db, ids, NOW)
        self.assertEqual((x["first"], x["times"], x["same"]), (2_792_468, 2, 1))

    def test_same_things_side_by_side_are_one_line_without_a_false_discount(self):
        self.put(row(1, "20.12.2026", 2_900_000), row(2, "20.12.2026", 1_000_000), status=h.FAILED)
        ids = self.put(row(3, price=1_000_000), row(4, price=2_900_000))
        x, = h.open_lots(self.db, ids, NOW)
        self.assertEqual((x["id"], x["same"], x["first"]), (3, 2, None))

    def test_dear_late_and_vanished_lots_are_out(self):
        self.put(row(9, name="gone"))
        ids = self.put(row(1, price=h.MAX_PRICE + 1, name="dear"), row(2, "25.12.2026", name="late"), row(3, name="ok"))
        self.assertEqual([x["id"] for x in h.open_lots(self.db, ids, NOW)], [2, 3])
        self.assertEqual([x["id"] for x in h.open_lots(self.db, ids, NOW + dt.timedelta(hours=2))], [3])

    def test_similar_lots_go_to_claude_sold_first(self):
        self.put(row(1, "01.10.2026", 900_000, name="Server ML310e Gen8", full_address="A"), status=h.FAILED)
        self.put(row(2, "01.10.2026", 300_000, name="HP ML310e", full_address="B"), status=h.SOLD)
        ids, asked = self.put(row(3, name="serveri ML310e", full_address="C")), []
        self.pick(ids, lambda items: asked.extend(items) or [])
        self.assertEqual([(s["price"], s["sold"]) for s in asked[0]["similar"]], [(300_000, True), (900_000, False)])


class Choice(Base):
    def test_only_good_and_cheap(self):
        ids = self.put(row(1))
        self.assertEqual(len(self.pick(ids, says())), 1)
        for bad in (says(score=6), says(market=1_900_000), says(market=0)):
            self.db.execute("DELETE FROM verdicts")
            self.assertEqual(self.pick(ids, bad), [])

    def test_claude_is_asked_once_until_the_price_falls(self):
        ids, claude = self.put(row(1)), mock.Mock(side_effect=says())
        self.pick(ids, claude)
        self.pick(ids, claude)
        self.assertEqual(claude.call_count, 1)
        self.put(row(1, price=700_000))
        self.pick(ids, claude)
        self.assertEqual(claude.call_count, 2)

    def test_invented_number_is_dropped(self):
        ids = self.put(row(1))
        self.assertEqual(self.pick(ids, lambda items: [dict(says()(items)[0], id=77)]), [])


class Message(Base):
    def run_main(self, *rows):
        sent = []
        with mock.patch.object(h, "ask_site", lambda **k: answer(*(rows if k["filtered_auction_status"] == h.ACTIVE else [row(100, "01.01.2026")]))), \
             mock.patch.object(h, "ask_claude", says()), mock.patch.object(h, "send", sent.append), mock.patch("sys.argv", ["hunt.py"]), \
             mock.patch.object(h, "wait_for_match", lambda: not h.playing()):
            h.main()
        return sent

    def soon(self, days=5):
        return (dt.datetime.now(h.TZ) + dt.timedelta(days=days)).strftime("%d.%m.%Y")

    def test_told_once_and_again_when_cheaper(self):
        text, = self.run_main(row(1, self.soon()))
        self.assertIn('lot-view?lot_id=1"', text)
        self.assertIn("&lt;Dell&gt;", text)
        self.assertEqual(self.run_main(row(2, self.soon(6))), [])
        self.assertEqual(len(self.run_main(row(3, self.soon(7), 500_000))), 1)

    def test_silent_during_a_match_and_told_later(self):
        h.PC_STATUS.write_text(json.dumps(dict(valorant=True)))
        self.assertEqual(self.run_main(row(1, self.soon())), [])
        os.utime(h.PC_STATUS, (time.time() - 3600,) * 2)
        self.assertEqual(len(self.run_main(row(1, self.soon()))), 1)

    def test_longest_message_fits_telegram(self):
        v = dict(what="ш" * 300, why="ш" * 500, risk="ш" * 500, market=9_990_000, score=9)
        x = h.lot(row(1, full_address="ш" * 300), h.ACTIVE) | dict(same=9, first=9_000_000, v=v)
        self.assertLess(len(h.render([x] * h.MAX_IN_MESSAGE)), 4096)

    def test_money(self):
        self.assertEqual([h.money(n) for n in (279_247, 1_413_028, 3_000_000)], ["279 тыс. сум", "1,41 млн сум", "3 млн сум"])


if __name__ == "__main__":
    unittest.main()
