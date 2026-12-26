#!/usr/bin/env python3
"""Exercise the shipped Python, native daemon version and panel using isolated disposable data."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, build_opener, ProxyHandler

app = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / 'dist/AIChat.app'
resources = app / 'Contents/Resources'
python = resources / 'runtime/bin/python3'
engine = resources / 'engine'
http = build_opener(ProxyHandler({}))

with tempfile.TemporaryDirectory(prefix='wechat-desktop-smoke-') as tmp:
    env = {**os.environ, 'WECHAT_REPLY_DIR': tmp, 'AGENT_WECHAT_DATA_DIR': tmp + '/agent-wechat',
           'PYTHONPATH': str(resources / 'dependencies') + ':' + str(engine),
           'PYTHONNOUSERSITE': '1', 'PYTHONDONTWRITEBYTECODE': '1',
           'SSL_CERT_FILE': str(resources / 'dependencies/certifi/cacert.pem')}
    subprocess.run([str(python), '-s', '-c',
        'from wxbot.app import bootstrap; bootstrap.load_all(); '
        'from wxbot.core import paths, schema; '
        'import httpx, cryptography, pilk, resvg_py, tomlkit; '
        'assert paths.PACKAGED; assert schema.defaults("relay")["enabled"] is False; '
        'print("Bundled Python and locked dependencies: OK")'], env=env, cwd=tmp, check=True)
    subprocess.run([str(resources / 'tools/wx'), '--version'], check=True, cwd=tmp)
    class CatalogFixture(BaseHTTPRequestHandler):
        def log_message(self, *args): pass
        def do_GET(self):
            if self.path != '/v1/models' or self.headers.get('Authorization') != 'Bearer test-only-not-a-real-key':
                self.send_error(401); return
            payload = json.dumps({'data': [{'id': 'fixture/model-a', 'name': 'Fixture A'}, {'id': 'fixture/model-b'}]}).encode()
            self.send_response(200); self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(payload))); self.end_headers(); self.wfile.write(payload)
    catalog_server = ThreadingHTTPServer(('127.0.0.1', 0), CatalogFixture)
    catalog_thread = threading.Thread(target=catalog_server.serve_forever, daemon=True)
    catalog_thread.start()
    catalog_url = f'http://127.0.0.1:{catalog_server.server_address[1]}/v1'
    port = 19766
    p = subprocess.Popen([str(python), '-s', str(engine / 'panel/server.py'), 'serve', '--port', str(port)],
                         env=env, cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    base = f'http://127.0.0.1:{port}'
    try:
        for _ in range(80):
            try:
                with http.open(base + '/api/agent/config', timeout=1) as response:
                    config = json.load(response)
                break
            except Exception:
                if p.poll() is not None:
                    raise RuntimeError(p.communicate()[0].decode())
                time.sleep(0.1)
        else:
            raise RuntimeError('Shipped panel failed to become ready')
        assert config['path'] == tmp + '/config.local.toml', config['path']
        assert config['shared']['relay'] == {'enabled': False, 'owner': ''}
        with http.open(base + '/static/relay.js', timeout=2) as response:
            assert b'saveRelaySettings' in response.read()
        payload = json.dumps({'updates': {'relay': {'enabled': True, 'owner': 'wxid_smoke_admin'}}}).encode()
        request = Request(base + '/api/agent/config/system', data=payload,
                          headers={'Content-Type': 'application/json', 'Origin': base}, method='POST')
        with http.open(request, timeout=10) as response:
            saved = json.load(response)
        assert saved['config']['shared']['relay'] == {'enabled': True, 'owner': 'wxid_smoke_admin'}
        def post(path, payload):
            req = Request(base + path, data=json.dumps(payload).encode(),
                          headers={'Content-Type': 'application/json', 'Origin': base}, method='POST')
            with http.open(req, timeout=10) as response:
                return json.load(response)
        listening = post('/api/agent/config/chat', {'chat': 'wxid_smoke_peer', 'watch_list': ''})
        assert not listening['detail']['watching'] and listening['detail']['relay_watching']
        post('/api/agent/config/system', {'updates': {'relay.enabled': False}})
        post('/api/agent/chat_switch', {'chat': 'wxid_smoke_peer', 'on': True})
        for watch, expected in [('listen', True), ('', False), ('listen', True)]:
            listening = post('/api/agent/config/chat', {'chat': 'wxid_smoke_peer', 'watch_list': watch})
            assert listening['detail']['watching'] is expected
            assert listening['detail']['on'] is True
            assert listening['detail']['relay_watching'] is False
        saved_profile = post('/api/agent/config/chat', {'chat': 'wxid_smoke_peer', 'updates': {'memory': True}})
        removed_chat = post('/api/agent/chat/remove', {'chat': 'wxid_smoke_peer'})
        assert 'wxid_smoke_peer' in removed_chat['config']['shared']['removed_chats']
        with http.open(base + '/api/agent/chats', timeout=2) as response:
            assert all(c['chat'] != 'wxid_smoke_peer' for c in json.load(response)['chats'])
        restored = post('/api/agent/config/chat', {'chat': 'wxid_smoke_peer', 'watch_list': 'listen'})
        assert restored['detail']['profile'] == saved_profile['detail']['profile']
        assert restored['detail']['on'] is True and restored['detail']['watching'] is True
        with http.open(base + '/static/config.js', timeout=2) as response:
            assert b'toggleChatWatching' in response.read()
        custom = post('/api/agent/provider/save', {'id': 'desktop_smoke', 'label': 'Desktop test',
                      'api': 'chat', 'base_url': catalog_url})
        row = next(p for p in custom['config']['models']['providers'] if p['id'] == 'desktop_smoke')
        assert row['custom']
        secret = post('/api/agent/secret', {'key': row['key'], 'value': 'test-only-not-a-real-key'})
        assert 'test-only-not-a-real-key' not in json.dumps(secret)
        catalog = post('/api/agent/provider/models', {'id': 'desktop_smoke'})
        assert [m['id'] for m in catalog['models']] == ['fixture/model-a', 'fixture/model-b']
        assert 'test-only-not-a-real-key' not in json.dumps(catalog)
        assert post('/api/agent/provider/models', {'id': 'desktop_smoke'})['cached'] is True
        selected = post('/api/agent/config/system', {'updates': {'models.reply.use': 'desktop_smoke/fixture/model-a'}})
        assert selected['config']['shared']['models']['reply']['use'] == 'desktop_smoke/fixture/model-a'
        post('/api/agent/config/system', {'resets': ['models.reply']})
        removed = post('/api/agent/provider/remove', {'id': 'desktop_smoke'})
        assert 'desktop_smoke' not in [p['id'] for p in removed['config']['models']['providers']]
        with http.open(base + '/static/providers.js', timeout=2) as response:
            assert b'openProviderModelPicker' in response.read()
        print('Shipped panel, relay, provider catalog discovery, model selection, chat listening and removal/restore: OK')
    finally:
        catalog_server.shutdown(); catalog_server.server_close(); catalog_thread.join(timeout=2)
        p.terminate()
        try: p.wait(timeout=5)
        except subprocess.TimeoutExpired: p.kill(); p.wait()
