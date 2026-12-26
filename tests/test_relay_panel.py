"""Relay settings persistence and administrator picker behavior."""
from pathlib import Path
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from helpers import close_panel_store, run_ui_js
from panel.api import config, shared
from wxbot.core.paths import ROOT


class RelayPanelTests(unittest.TestCase):
    def setUp(self):
        close_panel_store()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(close_panel_store)
        self.root = Path(self.tmp.name)
        (self.root / 'config.toml').write_text((Path(ROOT) / 'config.toml').read_text())
        self.db_path = str(self.root / 'bot.db')
        shared.get_store(self.db_path).set_state('bot_account', 'wxid_c')

    def save(self, relay):
        with patch.object(shared, 'wait_for_bot_sync', return_value={}):
            return config.save_system_config({'updates': {'relay': relay}}, root=str(self.root), db_path=self.db_path)

    def test_admin_only_config_persists_and_needs_no_peer_list(self):
        result = self.save({'enabled': True, 'owner': 'wxid_b'})
        self.assertEqual(result['config']['shared']['relay'], {'enabled': True, 'owner': 'wxid_b'})
        self.assertEqual(tomllib.loads((self.root / 'config.local.toml').read_text())['relay'],
                         {'enabled': True, 'owner': 'wxid_b'})
        self.save({'enabled': False, 'owner': 'wxid_b'})
        self.assertFalse(tomllib.loads((self.root / 'config.local.toml').read_text())['relay']['enabled'])

    def test_invalid_admin_does_not_overwrite_config(self):
        self.save({'enabled': True, 'owner': 'wxid_b'})
        before = (self.root / 'config.local.toml').read_bytes()
        for owner in ['wxid_c', 'group@chatroom', 'gh_service', '']:
            with self.assertRaises(ValueError):
                self.save({'enabled': True, 'owner': owner})
            self.assertEqual((self.root / 'config.local.toml').read_bytes(), before)

    def test_picker_filters_saves_and_restores_after_errors(self):
        run_ui_js(self, r'''
(async () => {
  state.workspace='relay'; state.view = 'system'; state.sysTab = 'relay';
  state.config = { transport:'agent-wechat', bound_account:'wxid_c', shared:{relay:{enabled:false,owner:''}}, chat_names:{} };
  renderSystemTab = () => {};
  toast = () => {};
  api = async () => ({chats:[
    {chat:'wxid_a',name:'Alice',is_group:false,relay_eligible:true},
    {chat:'wxid_a',name:'duplicate',is_group:false,relay_eligible:true},
    {chat:'wxid_b',name:'<Bob>',is_group:false,relay_eligible:true},
    {chat:'wxid_c',name:'Self',is_group:false,relay_eligible:true},
    {chat:'room@chatroom',name:'Group',is_group:true,relay_eligible:false},
    {chat:'gh_service',name:'Service',is_group:false,relay_eligible:false}
  ]});
  await loadRelayContacts(true);
  must(relayUi.rows.length === 2, 'only two eligible private contacts');
  let html = relaySettingsHtml(state.config);
  must(!SYS_CATS.some(x => x.id === 'relay'), 'relay absent from AI system settings');
  must(html.includes('type="radio"') && html.includes('所有好友'), 'admin single-select and global scope');
  must(html.includes('&lt;Bob&gt;') && !html.includes('<Bob>'), 'names escaped');
  must(!html.includes('room@chatroom') && !html.includes('gh_service'), 'no groups or service accounts');
  relayUi.query = 'alice';
  must(!relayContactListHtml().includes('wxid_b'), 'search filters contacts');
  relayUi.query = '';
  let payload;
  loadRelayInbox=async()=>{}; renderSidebar=()=>{};
  writeConfig = async (scope, body) => { payload=body; const relay={...state.config.shared.relay}; for(const [k,v] of Object.entries(body.updates)) relay[k.slice(6)]=v; return {config:{...state.config,shared:{relay}}}; };
  applyConfigResult = result => {state.config=result.config;};
  await saveRelaySettings({owner:'wxid_b'});
  must(payload.updates['relay.owner'] === 'wxid_b' && Object.keys(payload.updates).length===1, 'only administrator saved');
  await saveRelaySettings({enabled:true});
  must(state.config.shared.relay.enabled, 'global enabled');
  writeConfig = async () => {throw new Error('save failed');};
  await saveRelaySettings({owner:'wxid_a'});
  must(state.config.shared.relay.owner === 'wxid_b' && !relayUi.busy, 'failed change restores saved administrator');
  api = async () => ({chats:[],error:'请先登录'});
  await loadRelayContacts(true);
  must(relayUi.error === '请先登录' && !relayUi.loading, 'login errors displayed with retry');
  must(relayContactListHtml().includes('wxid_b'), 'saved selection survives directory failure');
})().catch(e => {console.error(e);process.exitCode=1;});
''')
