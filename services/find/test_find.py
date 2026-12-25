"""python3 -m unittest: обход, чтение, поиск и страница. Модель подменена: сеть и onnxruntime не нужны."""
import array, contextlib, http.client, io, json, os, tempfile, threading, unittest, zipfile
from pathlib import Path
from unittest import mock
import find


def fake(texts):
    return [array.array("f", [1.0] * 384).tobytes() for _ in texts]


class Near:
    """Вместо модели: ближайшими считаются куски с этим словом."""
    def __init__(self, c, word):
        self.c, self.word = c, word

    def ask(self, q):
        return [[r["id"], .9] for r in self.c.execute("SELECT id FROM chunks WHERE text LIKE ?", (f"%{self.word}%",))]


try:
    import numpy, tokenizers, onnxruntime
except ImportError:
    numpy = None


@unittest.skipUnless(numpy, "нужны пакеты из requirements.txt")
class RealTokenizer(unittest.TestCase):
    """Пакеты настоящие, сеть подменена: ловит смену их API."""
    def test_padding_truncation_and_length_one(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(find, "DATA", Path(t)):
            Path(t, "model").mkdir()
            Path(t, "model/tokenizer.json").write_text(json.dumps(dict(version="1.0", truncation=None, padding=None, added_tokens=[], normalizer=None, post_processor=None,
                decoder=None, pre_tokenizer=dict(type="Whitespace"), model=dict(type="WordLevel", vocab={"<unk>": 0, "<pad>": 1, "слово": 2}, unk_token="<unk>"))))

            class Net:
                def __init__(self, *a, **k):
                    pass

                def get_inputs(self):
                    return []

                def run(self, _, feed):
                    ids = self.ids = feed["input_ids"]
                    return [numpy.stack([ids, ids * 0 + 3], -1).astype(numpy.float32)]
            with mock.patch.object(onnxruntime, "InferenceSession", Net):
                m = find.Model()
            m.inputs = {"input_ids", "attention_mask"}
            v = m.run(["слово", "слово " * 1000])
            self.assertEqual(m.net.ids.shape, (2, 384))
            self.assertEqual(list(m.net.ids[0][:3]), [2, 1, 1])
            self.assertTrue(numpy.allclose(numpy.linalg.norm(v, axis=1), 1))
            self.assertTrue(numpy.allclose(v[0], v[1]))         # набивка не влияет на смысл
            self.assertEqual(len(m.passages(["слово"])[0]), 8)


class Find(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.docs = self.d / "docs"
        self.docs.mkdir()
        p = mock.patch.multiple(find, DATA=self.d / "data", ROOTS=[(str(self.docs), "D:\\Documents", "ПК")], CLIPS=self.d / "clips.json")
        p.start()
        self.addCleanup(p.stop)

    def put(self, name, data="текст " * 10):
        p = self.docs / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if isinstance(data, bytes) else data.encode())
        return p

    def index(self):
        with contextlib.redirect_stdout(io.StringIO()):
            find.index(fake)
        c = find.db()
        self.addCleanup(c.close)
        return c

    def titles(self, c, q, near=None):
        return [x["title"] for x in find.search(c, q, near)["items"]]

    def test_words_find_other_forms_and_the_path_on_the_pc(self):
        self.put("работа/аренда.txt", "Договор аренды квартиры на один год, оплата помесячно.")
        self.put("другое.txt", "Рецепт плова: рис, морковь, баранина, казан и терпение.")
        c = self.index()
        r = find.search(c, "договоры", None)
        self.assertEqual([x["title"] for x in r["items"]], ["аренда.txt"])
        self.assertEqual(r["items"][0]["shown"], "D:\\Documents\\работа\\аренда.txt")
        self.assertFalse(r["meaning"])
        self.assertTrue(find.search(c, "работа аренда", None)["items"][0]["text"].startswith("Договор"))
        for q in ('"', "a OR (", "NEAR(", "*", "-"):
            find.search(c, q, None)

    def test_meaning_adds_what_words_miss(self):
        self.put("a.txt", "Рецепт плова: рис, морковь, баранина, казан и терпение.")
        self.put("b.txt", "Договор аренды квартиры на один год, оплата.")
        c = self.index()
        self.assertEqual(self.titles(c, "приготовить ужин"), [])
        self.assertEqual(self.titles(c, "приготовить ужин", Near(c, "плова")), ["a.txt"])

    def test_one_common_word_does_not_beat_meaning(self):
        self.put("a.txt", "Письмо о зачислении: university admission letter for the spring semester.")
        for i in range(5):
            self.put(f"n{i}.txt", f"Письмо номер {i} про доставку воды и оплату счетов за квартиру.")
        c = self.index()
        self.assertEqual(self.titles(c, "письмо из вуза", Near(c, "admission"))[0], "a.txt")
        self.assertEqual(self.titles(c, "письмо номер 3", Near(c, "admission"))[0], "n3.txt")
        self.assertEqual(self.titles(c, "как это все"), [])

    def test_secrets_and_junk_are_never_indexed(self):
        for n in ("local-secrets.txt", "пароли.txt", "my passwords.docx", ".env.txt", "node_modules/a.md", "x/.git/b.txt", "secrets/c.txt", "Игры/readme.txt", "Klei — копия/save.txt", "tex.dds"):
            self.put(n)
        self.put("ok.txt")
        self.assertEqual([r["title"] for r in self.index().execute("SELECT title FROM files")], ["ok.txt"])

    def test_change_delete_and_a_lost_folder(self):
        a, b = self.put("a.txt", "Старый текст про велосипед и горы вокруг города."), self.put("b.txt")
        self.index()
        a.write_text("Новый текст про самолёты и облака над городом сегодня.")
        os.utime(a, (1, 1))
        b.unlink()
        c = self.index()
        self.assertEqual((self.titles(c, "велосипед"), self.titles(c, "самолёты")), ([], ["a.txt"]))
        self.assertEqual(c.execute("SELECT count(*) FROM files").fetchone()[0], 1)
        a.unlink()
        with self.assertRaises(SystemExit):
            find.index(fake)
        self.assertEqual(self.titles(c, "самолёты"), ["a.txt"])

    def test_office_encodings_and_broken_files(self):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr("word/document.xml", '<w:document xmlns:w="w"><w:p><w:t>Коммерческое предложение на серверы</w:t></w:p></w:document>')
        self.put("кп.docx", b.getvalue())
        self.put("битый.docx", b"PK broken")
        self.put("старый.txt", "Заметка в старой кодировке про настройку роутера".encode("cp1251"))
        with contextlib.redirect_stderr(io.StringIO()):
            c = self.index()
        self.assertEqual(self.titles(c, "предложение серверы"), ["кп.docx"])
        self.assertEqual(self.titles(c, "роутера"), ["старый.txt"])
        self.assertEqual(self.titles(c, "битый"), ["битый.docx"])

    def test_split_covers_the_text(self):
        s = "".join(f"Предложение номер {i}. " for i in range(300))
        parts = find.split(s)
        self.assertTrue(all(len(p) <= find.CHUNK for p in parts))
        for i in range(300):
            self.assertTrue(any(f"номер {i}." in p for p in parts), i)

    def test_clip_is_found_by_its_description(self):
        p = self.put("Valorant 1.mp4", b"0" * 100)
        find.CLIPS.write_text(json.dumps([dict(path=str(p), title="Haven, Phoenix, 4 убийства", text="Раунд 3: квадра, 4 убийства, Vandal", at=1, marks=[])]))
        c = self.index()
        r = find.search(c, "квадра Vandal", None)["items"][0]
        self.assertEqual((r["kind"], r["title"], r["video"]), ("Клип", "Haven, Phoenix, 4 убийства", True))
        self.assertEqual(len(find.recent_clips(c)), 1)

    def test_page_hosts_ranges_and_outside_files(self):
        self.put("v.mp4", bytes(range(256)) * 100)
        self.put("страница.txt")
        (self.d / "outside.txt").write_text("нельзя")
        c = self.index()
        ids = {r["title"]: r["id"] for r in c.execute("SELECT * FROM files")}
        c.execute("INSERT INTO files(path, title) VALUES(?, 'x')", (str(self.d / "outside.txt"),))
        c.commit()
        out = c.execute("SELECT id FROM files WHERE title='x'").fetchone()[0]
        with mock.patch.object(find.Page, "hosts", {"127.0.0.1"}), mock.patch.object(find.Page, "meaning", None):
            s = find.ThreadingHTTPServer(("127.0.0.1", 0), find.Page)
            threading.Thread(target=s.serve_forever, daemon=True).start()
            self.addCleanup(s.server_close)
            self.addCleanup(s.shutdown)

            def get(path, **h):
                k = http.client.HTTPConnection("127.0.0.1", s.server_port, timeout=5)
                k.request("GET", path, headers=h)
                r = k.getresponse()
                body = r.read()
                k.close()
                return r.status, body, r
            self.assertEqual(get("/")[0], 200)
            self.assertEqual(get("/", Host="evil.example")[0], 403)
            st, body, r = get(f"/file?id={ids['v.mp4']}", Range="bytes=10-19")
            self.assertEqual((st, body, r.getheader("Content-Range")), (206, bytes(range(10, 20)), "bytes 10-19/25600"))
            self.assertEqual(get(f"/file?id={ids['v.mp4']}", Range="bytes=-6")[1], bytes(range(250, 256)))
            self.assertEqual(get(f"/file?id={ids['v.mp4']}", Range="bytes=99999-")[0], 416)
            self.assertEqual(get(f"/file?id={out}")[0], 404)
            self.assertEqual(get("/file?id=../../etc/passwd")[0], 404)
            self.assertEqual(json.loads(get("/api/stat")[1])["files"], 3)

    def test_low_memory_means_words_only(self):
        m = find.Meaning()
        with mock.patch.object(m, "free_mb", lambda: 100):
            self.assertIsNone(m.ask("что угодно"))
        self.assertIsNone(m.p)


if __name__ == "__main__":
    unittest.main()
