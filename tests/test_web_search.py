import unittest
from unittest.mock import patch
import httpx
from wxbot.features import web_search as ws


class SearchTests(unittest.TestCase):
    def test_global_switch_without_chat_attachment(self):
        from types import SimpleNamespace
        from panel.api import sources
        ctx = SimpleNamespace(cfg={}, chat='wxid_a', profiles={})
        feature = ws.SearchFeature()
        self.assertIn('search_web', feature.prepare_turn(ctx).handlers)
        ctx.cfg = {'web_search': {'enabled': False}}
        self.assertEqual(feature.prepare_turn(ctx).handlers, {})
        self.assertIn('web_search', sources.all_sources())
        self.assertTrue(ws.SearchPlugin().descriptor()['global_tool'])

    def test_master_switch_and_chat_override(self):
        from types import SimpleNamespace
        feature = ws.SearchFeature()
        cfg = {'llm': {'web_search': False}, 'web_search': {'enabled': True}}
        ctx = SimpleNamespace(cfg=cfg, chat='a', profiles={})
        self.assertEqual(feature.prepare_turn(ctx).handlers, {})
        self.assertFalse(feature.abilities[0].on(ctx))
        ctx.profiles = {'a': {'llm': {'web_search': True}}}
        self.assertEqual(feature.prepare_turn(ctx).handlers, {})
        cfg['llm']['web_search'] = True
        self.assertIn('search_web', feature.prepare_turn(ctx).handlers)
        cfg['web_search']['enabled'] = False
        self.assertEqual(feature.prepare_turn(ctx).handlers, {})
        cfg['web_search']['enabled'] = True
        cfg['llm']['web_search'] = True
        ctx.profiles = {'a': {'llm': {'web_search': False}}}
        self.assertEqual(feature.prepare_turn(ctx).handlers, {})

    def test_result_parsing_and_invalid_links(self):
        p = ws.Results()
        p.feed('<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Fa">Hello &amp; world</a><a class="result__a" href="javascript:alert(1)">bad</a>')
        self.assertEqual(p.rows, [{'url': 'https://example.org/a', 'title': 'Hello & world'}])

    def test_http_cache_and_challenge(self):
        calls = []
        def handle(r):
            calls.append(str(r.url))
            return httpx.Response(200, text='<a class="result__a" href="https://example.org">Title</a>')
        original = httpx.Client
        with patch.object(ws.httpx, 'Client', lambda **kw: original(transport=httpx.MockTransport(handle), **kw)):
            ws._cache.clear(); ws._last_request = 0
            result = ws.search('test')
            self.assertEqual(result['results'][0]['title'], 'Title')
            self.assertEqual(ws.search('test'), result)
            self.assertEqual(len(calls), 1)
        with patch.object(ws.httpx, 'Client', lambda **kw: original(transport=httpx.MockTransport(lambda r: httpx.Response(202)), **kw)):
            ws._last_request = 0
            self.assertIn('error', ws.search('challenge'))
        self.assertIn('error', ws.search(''))
