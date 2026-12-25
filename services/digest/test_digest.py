"""python3 -m unittest: ленты, отбор и сообщение без сети, Claude и Telegram."""
import datetime as dt, json, os, stat, tempfile, unittest
from pathlib import Path
from unittest import mock
import digest as d

NOW = dt.datetime(2026, 12, 24, 8, 40, tzinfo=dt.timezone.utc)


def rss(*items):
    return ("<rss><channel>" + "".join(f"<item><title>{t}</title><link>{u}</link><pubDate>{p}</pubDate><description>{x}</description></item>"
                                      for t, u, p, x in items) + "</channel></rss>").encode()


FRESH, OLD = "Thu, 24 Dec 2026 03:00:00 GMT", "Mon, 21 Dec 2026 03:00:00 GMT"


def item(i, section="soc", title="Exploit", note=""):
    return dict(id=i, section=section, source="S", title=title, link=f"https://e.x/{i}", text="t", at=NOW)


class Feeds(unittest.TestCase):
    def test_rss_and_atom(self):
        r = d.parse(rss(("A &amp;amp; B", "https://e.x/1?a=1&amp;utm_source=rss", FRESH, "&lt;p&gt;Текст&lt;/p&gt;")))
        self.assertEqual((r[0]["title"], r[0]["text"], r[0]["at"].hour), ("A & B", "Текст", 3))
        a = d.parse(b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>T</title><link rel="self" href="https://e.x/self"/>'
                    b'<link href="https://e.x/2"/><updated>2026-12-24T01:00:00Z</updated></entry></feed>')
        self.assertEqual((a[0]["link"], a[0]["at"].hour), ("https://e.x/2", 1))

    def test_bad_links_and_entities_are_refused(self):
        self.assertEqual(d.parse(rss(("A", "javascript:alert(1)", FRESH, ""))), [])
        with self.assertRaises(ValueError):
            d.parse(b'<!DOCTYPE x [<!ENTITY a "b">]><rss/>')

    def test_old_seen_and_doubles_are_skipped_and_a_broken_feed_is_named(self):
        def fetch(url):
            if url == "bad":
                raise OSError("нет сети")
            return rss(("new", "https://e.x/new?utm_medium=rss", FRESH, ""), ("double", "https://e.x/new", FRESH, ""),
                       ("old", "https://e.x/old", OLD, ""), ("seen", "https://e.x/seen", FRESH, ""))
        with mock.patch.object(d, "fetch", fetch), mock.patch.object(d, "FEEDS", [("soc", "A", "a"), ("soc", "B", "bad")]):
            items, broken = d.collect({"https://e.x/seen": "2026-12-23"}, NOW)
        self.assertEqual(([x["title"] for x in items], broken), (["new"], ["B"]))

    def test_kev_shows_new_ones_once(self):
        rows = [dict(cveID="CVE-2026-1111", dateAdded="2026-12-23"), dict(cveID="CVE-2026-2222", dateAdded="2026-12-01"),
                dict(cveID="CVE-2026-3333", dateAdded="2026-12-23"), dict(cveID="x\"><b>", dateAdded="2026-12-23")]
        with mock.patch.object(d, "fetch", lambda u: json.dumps(dict(vulnerabilities=rows)).encode()):
            self.assertEqual([r["cveID"] for r in d.kev({"CVE-2026-3333": "2026-12-23"}, NOW)], ["CVE-2026-1111"])


class Choice(unittest.TestCase):
    def test_invented_and_repeated_ids_are_dropped(self):
        ans = [dict(id=0, title="Дыра", note="Обнови"), dict(id=0, title="Ещё раз", note=""), dict(id=99, title="Выдумка", note="")]
        with mock.patch.object(d, "ask_claude", lambda i: ans):
            p, smart = d.choose([item(0), item(1, "devops")])
        self.assertEqual(([x["title"] for x in p["soc"]], p["devops"], smart), (["Дыра"], [], True))
        self.assertEqual(p["soc"][0]["link"], "https://e.x/0")

    def test_without_claude_keywords_choose(self):
        with mock.patch.object(d, "CLAUDE", "/nonexistent"):
            p, smart = d.choose([item(0, title="Ransomware attack"), item(1, title="Мы открыли офис"), item(2, "devops", "Kubernetes 1.40 release")])
        self.assertFalse(smart)
        self.assertEqual([[x["id"] for x in p[s]] for s in ("soc", "devops")], [[0], [2]])

    def test_claude_gets_no_tools_and_news_only_on_stdin(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t, "claude")
            f.write_text('#!/usr/bin/env python3\nimport json,sys\nopen(%r,"w").write(json.dumps([sys.argv[1:],sys.stdin.read()]))\n'
                         'print(json.dumps(dict(is_error=False,structured_output=dict(items=[dict(id=0,title="A",note="B")]))))\n' % (t + "/log"))
            f.chmod(f.stat().st_mode | stat.S_IXUSR)
            with mock.patch.object(d, "CLAUDE", str(f)):
                self.assertEqual(d.ask_claude([item(0, title="СЕКРЕТ")])[0]["title"], "A")
            args, stdin = json.loads(Path(t, "log").read_text())
        self.assertEqual(args[args.index("--tools") + 1], "")
        self.assertIn("СЕКРЕТ", stdin)
        self.assertNotIn("СЕКРЕТ", " ".join(args))


class Message(unittest.TestCase):
    def test_html_is_escaped_and_long_text_is_split(self):
        x = dict(item(0, title="<script>&"), note="n" * 250)
        out = d.render(dict(soc=[x] * 20, devops=[]), [], ["Лента"], True, NOW)
        self.assertGreater(len(out), 1)
        for t in out:
            self.assertLess(len(t), 4096)
            self.assertEqual(t.count("<a "), t.count("</a>"))
        self.assertIn("&lt;script&gt;&amp;", out[0])
        self.assertIn("Не открылись: Лента", out[-1])

    def test_quiet_day(self):
        self.assertIn("ничего важного", d.render(dict(soc=[], devops=[]), [], [], True, NOW)[0])

    def test_nothing_is_remembered_when_telegram_fails(self):
        with tempfile.TemporaryDirectory() as t:
            Path(t, "bot.json").write_text('{"token":"1:SECRET","owner":1}')
            with mock.patch.multiple(d, BOT=Path(t, "bot.json"), STATE=Path(t, "seen.json"), TG_API="http://127.0.0.1:9",
                                     collect=lambda s, n: ([], []), kev=lambda s, n: []), mock.patch("sys.argv", ["digest"]):
                with self.assertRaises(SystemExit) as e:
                    d.main()
            self.assertNotIn("SECRET", str(e.exception))
            self.assertFalse(os.path.exists(t + "/seen.json"))


if __name__ == "__main__":
    unittest.main()
