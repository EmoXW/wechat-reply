"""Custom provider lifecycle, secret separation and panel forms; no model API requests."""
import json
from pathlib import Path
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from ai import keys
from panel import toml_edit
from panel.api import config, credentials, providers, shared
from wxbot.core.paths import ROOT
from helpers import close_panel_store, isolate_keys, run_ui_js


class ProviderManagementTests(unittest.TestCase):
    def setUp(self):
        close_panel_store()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(close_panel_store)
        self.root = Path(self.tmp.name)
        (self.root / 'config.toml').write_text((Path(ROOT) / 'config.toml').read_text())
        (self.root / 'config.local.toml').write_text('# Keep my comments\n[group]\nnames = ["小满"]\n')
        self.db = str(self.root / 'bot.db')
        self.local = self.root / 'config.local.toml'
        self.keys_dir, self.key_path = isolate_keys(self, 'MY_PROVIDER_API_KEY')
        p = patch.object(shared, 'wait_for_bot_sync', return_value={})
        p.start(); self.addCleanup(p.stop)
        self.body = {'id': 'my_provider', 'label': '我的服务', 'api': 'chat', 'base_url': 'http://127.0.0.1:11434/v1/'}

    def save(self, **changes):
        return providers.save_provider({**self.body, **changes}, root=str(self.root), db_path=self.db)

    def remove(self, pid='my_provider'):
        return providers.remove_provider({'id': pid}, root=str(self.root), db_path=self.db)

    def test_create_edit_and_credential_separation(self):
        res = self.save()
        row = next(p for p in res['config']['models']['providers'] if p['id'] == 'my_provider')
        self.assertTrue(row['custom'])
        self.assertEqual(row['base_url'], 'http://127.0.0.1:11434/v1')
        token = 'test-only-provider-secret'
        secret = credentials.save_secret({'key': row['key'], 'value': token}, root=str(self.root), db_path=self.db)
        self.assertEqual(keys.get(row['key']), token)
        self.assertNotIn(token, json.dumps(secret))
        self.assertNotIn(token, self.local.read_text())
        self.assertEqual(Path(self.key_path).stat().st_mode & 0o777, 0o600)
        self.save(original_id='my_provider', label='新名称', api='responses', base_url='https://example.test/v1')
        doc = tomllib.loads(self.local.read_text())
        self.assertEqual(doc['providers']['my_provider']['api'], 'responses')
        self.assertTrue(self.local.read_text().startswith('# Keep my comments'))
        self.assertEqual(doc['group']['names'], ['小满'])

    def test_duplicate_builtin_and_invalid_input_do_not_write(self):
        self.save()
        before = self.local.read_bytes()
        cases = [{'id': 'openai'}, {}, {'id': '../escape'}, {'id': 'a.b'}, {'api': 'unknown', 'id': 'new'},
                 {'id': 'new', 'base_url': 'file:///tmp/config'},
                 {'id': 'new', 'base_url': 'https://user:secret@example.test/v1'},
                 {'id': 'new', 'base_url': 'https://example.test/v1?api_key=secret'},
                 {'id': 'new', 'base_url': 'http://localhost:70000'},
                 {'id': 'new', 'api_key': 'never-in-config'}]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError): self.save(**case)
            self.assertEqual(self.local.read_bytes(), before)
        with self.assertRaises(ValueError): self.save(original_id='openai', id='openai')
        self.assertFalse(Path(self.key_path).exists())

    def test_edit_preserves_advanced_fields_and_id_is_immutable(self):
        self.save()
        doc = tomllib.loads(self.local.read_text())
        doc['providers']['my_provider']['suggest'] = {'generate': 'my-model'}
        doc['providers']['my_provider']['key'] = 'shared_key'
        self.local.write_text(toml_edit.patch_toml_text(self.local.read_text(), doc))
        self.save(original_id='my_provider', label='Renamed')
        entry = tomllib.loads(self.local.read_text())['providers']['my_provider']
        self.assertEqual(entry['key'], 'shared_key')
        self.assertEqual(entry['suggest'], {'generate': 'my-model'})
        with self.assertRaises(ValueError): self.save(original_id='my_provider', id='new_id')

    def test_remove_unused_provider_retains_credentials(self):
        self.save()
        keys.set_value('my_provider_api_key', 'keep-this-test-key')
        res = self.remove()
        self.assertNotIn('providers', tomllib.loads(self.local.read_text()))
        self.assertNotIn('my_provider', [p['id'] for p in res['config']['models']['providers']])
        self.assertEqual(keys.get('my_provider_api_key'), 'keep-this-test-key')
        with self.assertRaises(ValueError): self.remove('openai')

    def test_references_block_removal_even_in_per_chat_and_inactive_settings(self):
        self.save()
        base = self.local.read_text()
        for addition in [
            {'models': {'judge': {'use': 'my_provider/model'}}},
            {'chat_profiles': {'wxid_friend': {'models': {'reply': {'use': 'my_provider/model'}}}}},
            {'custom_plugin': {'model': 'my_provider/model'}},
        ]:
            doc = tomllib.loads(base); doc.update(addition)
            self.local.write_text(toml_edit.patch_toml_text(base, doc))
            before = self.local.read_bytes()
            with self.assertRaisesRegex(ValueError, '请先切换模型'): self.remove()
            self.assertEqual(self.local.read_bytes(), before)

    def test_provider_form_and_partial_credential_failure(self):
        run_ui_js(self, r'''
(async () => {
  state.view='system';state.sysTab='models';state.sub='newprovider:';
  state.config={shared:{},models:{roles:[],providers:[]}};
  let html=viewSystemModels(state.config);
  must(html.includes('保存供应商'), 'new-provider navigation renders form');
  html=providerFormHtml();
  must(html.includes('name="id"') && html.includes('name="base_url"'), 'connection fields');
  must(html.includes('type="password"') && html.includes('value="responses"'), 'separate credential and protocol');
  const p={id:'local',label:'<my service>',api:'chat',base_url:'http://127.0.0.1:11434/v1',custom:true};
  html=providerFormHtml(p);
  must(html.includes('&lt;my service&gt;') && html.includes('readonly'), 'escaped label and immutable ID');
  must(!html.includes('name="api_key"'), 'existing credentials edited in credential section');
  const fields={id:'local',label:'Local',api:'chat',base_url:'http://localhost:11434/v1',api_key:'dummy-private-key'};
  const form={dataset:{provider:'',dirty:'1'},reportValidity:()=>true};
  document.querySelector=selector=>selector==='#providerForm'?form:null;
  global.FormData=class { constructor() {return Object.entries(fields);} };
  renderSystemTab=()=>{};
  let calls=[],noticeText='';toast=text=>{noticeText=text;};
  api=async (url,body)=>{
    calls.push({url,body});
    if(url==='/api/agent/provider/save') return {provider:'local',config:{models:{providers:[{...p,key:'local_api_key'}]}}};
    throw new Error('credential disk error');
  };
  applyConfigResult=res=>{state.config=res.config;};
  await saveProviderForm();
  must(!('api_key' in calls[0].body), 'key never submitted to metadata endpoint');
  must(calls[1].url==='/api/agent/secret' && calls[1].body.value==='dummy-private-key', 'credential uses secret endpoint');
  must(state.sub==='provider:local' && !providerUi.busy, 'saved provider remains usable after key failure');
  must(noticeText.includes('API Key 未保存') && !noticeText.includes('dummy-private-key'), 'explicit partial failure without key exposure');
})().catch(e=>{console.error(e);process.exitCode=1;});
''')
