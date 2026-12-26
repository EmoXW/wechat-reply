"""Provider model discovery: bounded GET, credential isolation, caches, and selection/autosave."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
from ai import keys
from panel.api import providers, shared
from wxbot.core.paths import ROOT
from helpers import close_panel_store, isolate_keys, run_ui_js


class CatalogTests(unittest.TestCase):
    def setUp(self):
        close_panel_store()
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.addCleanup(close_panel_store)
        self.root = Path(self.tmp.name)
        (self.root / 'config.toml').write_text((Path(ROOT) / 'config.toml').read_text())
        (self.root / 'config.local.toml').write_text('[providers.custom]\napi="chat"\nbase_url="http://127.0.0.1:11434/v1"\nlabel="Custom"\n')
        isolate_keys(self, 'CUSTOM_API_KEY')
        keys.set_value('custom_api_key', 'test-only-catalog-key')
        with providers._catalog_lock:
            providers._catalog_cache.clear()
        self.calls = []
        self.handler = lambda request: httpx.Response(200, json={'data': [{'id': 'vendor/model-a'}]})
        client = httpx.Client
        def create(**kwargs):
            self.client_options = kwargs
            def respond(request):
                self.calls.append(request)
                return self.handler(request)
            return client(transport=httpx.MockTransport(respond), **kwargs)
        p = patch.object(providers.httpx, 'Client', side_effect=create);p.start();self.addCleanup(p.stop)

    def fetch(self, **body):
        return providers.list_provider_models({'id': 'custom', **body}, root=str(self.root))

    def test_models_and_friendly_labels_preserve_namespace_and_deduplicate(self):
        self.handler = lambda request: httpx.Response(200, json={'data': [
            {'id': 'vendor/model-z', 'name': 'Friendly Z'}, {'id': 'model-a'}, {'id': 'model-a'},
            {'id': ''}, {'id': 7}, {'id': 'bad\nmodel'}, None,
            {'id': 'test-only-catalog-key'}, {'id': 'secret-test-only-catalog-key'}]})
        res = self.fetch(base_url='https://unregistered.invalid')
        self.assertEqual(res['models'], [{'id': 'model-a', 'label': 'model-a'}, {'id': 'vendor/model-z', 'label': 'Friendly Z'}])
        self.assertEqual(str(self.calls[0].url), 'http://127.0.0.1:11434/v1/models')
        self.assertEqual(self.calls[0].method, 'GET')
        self.assertEqual(self.calls[0].headers['Authorization'], 'Bearer test-only-catalog-key')
        self.assertEqual(self.calls[0].content, b'')
        self.assertNotIn('test-only-catalog-key', json.dumps(res))
        self.assertFalse(self.client_options['follow_redirects'])
        self.assertFalse(self.client_options['trust_env'])

    def test_cache_force_refresh_key_rotation_and_endpoint_change(self):
        self.assertFalse(self.fetch()['cached'])
        self.assertTrue(self.fetch()['cached']);self.assertEqual(len(self.calls), 1)
        self.fetch(refresh=True);self.assertEqual(len(self.calls), 2)
        keys.set_value('custom_api_key', 'new-test-only-catalog-key')
        self.assertFalse(self.fetch()['cached']);self.assertEqual(len(self.calls), 3)
        self.assertEqual(self.calls[-1].headers['Authorization'], 'Bearer new-test-only-catalog-key')
        local = self.root / 'config.local.toml'
        local.write_text(local.read_text().replace('11434/v1', '11435/api/v1'))
        self.fetch();self.assertEqual(len(self.calls), 4)
        self.assertEqual(self.calls[-1].url.path, '/api/v1/models')

    def test_public_local_catalog_works_without_key(self):
        keys.set_value('custom_api_key', '')
        self.assertEqual(self.fetch()['models'][0]['id'], 'vendor/model-a')
        self.assertNotIn('Authorization', self.calls[0].headers)

    def test_auth_errors_do_not_echo_upstream_body_or_redirect(self):
        for status in (401, 403, 404, 405, 302, 500):
            self.handler = lambda request, status=status: httpx.Response(status, headers={'Location': 'https://other.invalid/models'},
                json={'error': 'test-only-catalog-key'})
            before = len(self.calls)
            with self.subTest(status=status), self.assertRaises(ValueError) as error:
                self.fetch(refresh=True)
            self.assertNotIn('test-only-catalog-key', str(error.exception))
            self.assertEqual(len(self.calls), before + 1)

    def test_timeout_and_invalid_response_are_recoverable(self):
        def timeout(request): raise httpx.ReadTimeout('test-only-catalog-key', request=request)
        self.handler = timeout
        with self.assertRaisesRegex(ValueError, '超时') as error: self.fetch()
        self.assertNotIn('test-only-catalog-key', str(error.exception))
        for response in [httpx.Response(200, text='<html>error</html>'), httpx.Response(200, json={'models': []}),
                         httpx.Response(200, json={'data': 'invalid'})]:
            self.handler = lambda request, response=response: response
            with self.assertRaises(ValueError): self.fetch()
        self.handler = lambda request: httpx.Response(200, json={'data': []})
        self.assertEqual(self.fetch()['models'], [])

    def test_response_size_and_model_count_are_bounded(self):
        self.handler = lambda request: httpx.Response(200, json={'data': [{'id': 'one'}, {'id': 'two'}, {'id': 'three'}]})
        with patch.object(providers, '_CATALOG_MAX_BYTES', 20), self.assertRaisesRegex(ValueError, '过大'):
            self.fetch()
        with patch.object(providers, '_CATALOG_MAX_MODELS', 2):
            result = self.fetch()
        self.assertEqual(len(result['models']), 2);self.assertTrue(result['truncated'])

    def test_pagination_and_duplicate_cursor_terminate(self):
        def pages(request):
            if not request.url.params.get('after'):
                return httpx.Response(200, json={'data': [{'id': 'vendor/a'}], 'has_more': True, 'last_id': 'vendor/a'})
            return httpx.Response(200, json={'data': [{'id': 'vendor/a'}, {'id': 'vendor/b'}], 'has_more': True, 'last_id': 'vendor/a'})
        self.handler = pages
        result = self.fetch()
        self.assertEqual([m['id'] for m in result['models']], ['vendor/a', 'vendor/b'])
        self.assertEqual(len(self.calls), 2);self.assertTrue(result['truncated'])

    def test_unknown_and_dedicated_provider_do_not_make_requests(self):
        for pid in ('unknown', 'volcspeech'):
            with self.assertRaises(ValueError): self.fetch(id=pid)
        self.assertEqual(self.calls, [])

    def test_search_escape_and_selection_reuse_existing_model_autosave(self):
        run_ui_js(self, r'''
(async () => {
  const p={id:'custom',label:'Custom',api:'chat',base_url:'http://localhost:11434/v1',key:'custom_api_key',set:true,can:['generate'],suggest:{}};
  state.config={models:{providers:[p]}};
  let html=modelPairHtml('sys','models.reply.use','custom/vendor/model-a',{needs:'generate'});
  must(html.includes('选择模型') && html.includes('mdl-name'), 'list picker alongside manual ID');
  must(!html.includes('custom_api_key'), 'credential name not rendered in model selector');
  let requests=[];
  api=async (url,body)=>{requests.push({url,body});return {provider:'custom',models:[{id:'vendor/model-a',label:'Friendly Alpha'}],truncated:false};};
  await Promise.all([requestProviderCatalog('custom'),requestProviderCatalog('custom')]);
  must(requests.length===1, 'concurrent catalog requests share one fetch');
  must(Object.keys(requests[0].body).sort().join(',')==='id,refresh', 'only saved provider ID and refresh sent');
  must(providerCatalogFor(p).models.length===1, 'cached for supplier overview');
  invalidateProviderCatalogForKey(p.key);
  must(providerCatalogFor(p)===null, 'credential changes invalidate browser catalog');
  const list={innerHTML:''},footer={innerHTML:''},root={hidden:false};
  const input={value:'vendor/old',style:{},focus(){this.focused=true;}};
  const pickButton={disabled:true,title:''};
  const field={dataset:{scope:'sys',path:'models.reply.use',type:'model',dirty:'0'},
    querySelector:s=>s==='.mdl-src'?{value:'custom'}:s==='.mdl-name'?input:s==='.mdl-pick'?pickButton:null};
  modelSrcChanged({value:'custom',closest:()=>field});
  must(!pickButton.disabled,'changing providers updates catalog-button availability');
  input.value='vendor/old';
  document.querySelector=s=>s==='#modelPickerList'?list:s==='#modelPickerFooter'?footer:s==='#modelPicker'?root:null;
  document.querySelectorAll=s=>s==='.cfg-field[data-type="model"]'?[field]:[];
  document.removeEventListener=()=>{};
  Object.assign(modelPicker,{open:true,provider:'custom',scope:'sys',path:'models.reply.use',loading:false,error:'',query:'ALPHA',origin:null,
    rows:[{id:'vendor/model-a',label:'Friendly Alpha'},{id:'<unsafe>"',label:'<img src=x>'}],current:'vendor/old'});
  must(filteredProviderModels().length===1,'case-insensitive label search');
  modelPicker.query='';renderModelPicker();
  must(list.innerHTML.includes('&lt;img') && !list.innerHTML.includes('<img src=x>'),'escape untrusted model labels');
  must(footer.innerHTML.includes('手动填写') && footer.innerHTML.includes('刷新列表'),'manual fallback and refresh');
  let saved=0;saveFields=async fields=>{saved++;must(readFieldValue(fields[0])==='custom/vendor/model-a','namespace preserved in existing model editor');};
  await chooseProviderModel('vendor/model-a');
  must(saved===1 && input.value==='vendor/model-a' && root.hidden,'selection saves via existing config path');
  Object.assign(modelPicker,{open:true,scope:'chat',chat:'chat-a',loading:false,error:''});state.detail={chat:'chat-b'};
  toast=()=>{};await chooseProviderModel('vendor/model-a');
  must(saved===1,'stale picker never writes another chat');
})().catch(e=>{console.error(e);process.exitCode=1;});
''')
