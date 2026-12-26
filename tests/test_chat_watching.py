"""Subscription state must not be inferred from the independent reply switch."""
from pathlib import Path
import sqlite3
import tomllib
import tempfile
import unittest
from unittest.mock import patch

from helpers import close_panel_store, run_ui_js
from panel.api import chats, config, shared
from panel import chat_view
from wxbot.core.config import chat_memory_enabled, chat_proactive_enabled, relay_handles_chat, resolve_chat_profiles
from wxbot.transport.base import BaseContacts, chat_modes
from wxbot.core.paths import ROOT


class ChatWatchingTests(unittest.TestCase):
    def setUp(self):
        close_panel_store()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(close_panel_store)
        self.root = Path(self.tmp.name)
        (self.root / 'config.toml').write_text((Path(ROOT) / 'config.toml').read_text())
        self.db = str(self.root / 'bot.db')
        self.st = shared.get_store(self.db)
        self.st.set_state('chat_names', {'wxid_a': 'Alice'})

    def save(self, watch):
        with patch.object(shared, 'chat_name_map', return_value={}), \
             patch.object(shared, 'wait_for_bot_sync', return_value={}):
            return config.save_chat_config({'chat': 'wxid_a', 'watch_list': watch},
                                           root=str(self.root), db_path=self.db)

    def test_toggle_updates_subscription_but_preserves_reply_switch_and_history(self):
        self.st.set_enabled('wxid_a', True, 10)
        self.st.set_history_floor('wxid_a', 9)
        for watch, expected in [('listen', True), ('', False), ('listen', True)]:
            result = self.save(watch)
            self.assertEqual(result['detail']['watching'], expected)
            self.assertEqual(result['detail']['watch_list'], watch)
            self.assertTrue(result['detail']['on'])
            self.assertEqual(self.st.enabled('wxid_a'), 1)
        self.assertEqual(self.st.db.execute('select since from history_floor where chat=?', ('wxid_a',)).fetchone()[0], 9)

    def test_retained_profile_and_enabled_robot_do_not_imply_watching(self):
        (self.root / 'config.local.toml').write_text('[chat_profiles.wxid_a]\nmemory = true\n')
        self.st.set_enabled('wxid_a', True, 10)
        with patch.object(shared, 'chat_name_map', return_value={}):
            d = chats.get_chat_detail('wxid_a', cfg={'chat_profiles': {'wxid_a': {'memory': True}}}, db_path=self.db)
        self.assertTrue(d['on'])
        self.assertFalse(d['watching'])
        self.assertFalse(d['relay_watching'])

    def test_names_all_lists_and_relay_scope(self):
        for key in ['chats', 'mention', 'listen']:
            self.assertEqual(chats.chat_watch_status({key: ['Alice']}, 'wxid_a', 'Alice')['watch_list'], key)
        cfg = {'relay': {'enabled': True, 'owner': 'wxid_b'}}
        self.assertEqual(chats.chat_watch_status(cfg, 'wxid_a', 'Alice'),
                         {'watch_list': '', 'watching': False, 'relay_watching': True})
        for cid in ['r@chatroom', 'gh_service', 'filehelper']:
            self.assertFalse(chats.chat_watch_status(cfg, cid, cid)['watching'])
        self.assertTrue(chats.chat_watch_status({**cfg, 'listen': ['r@chatroom']}, 'r@chatroom', 'Room')['watching'])

    def test_remove_preserves_all_settings_and_records_and_readd_restores_watch_mode(self):
        saved_profile = {'memory': True, 'proactive': True, 'system_prompt': 'Saved persona'}
        (self.root / 'config.local.toml').write_text(
            'chats = ["wxid_a"]\n[chat_profiles.wxid_a]\nmemory = true\nproactive = true\nsystem_prompt = "Saved persona"\n')
        self.st.set_enabled('wxid_a', True, 10)
        self.st.add('wxid_a', 'user', 'retained history', at=12)
        self.st.event_add({'chat': 'wxid_a', 'chat_name': 'Alice', 'time': 12, 'local_id': '1', 'text': 'retained history'})
        with patch.object(shared, 'chat_name_map', return_value={}), \
             patch.object(shared, 'wait_for_bot_sync', return_value={}):
            removed = config.remove_chat({'chat': 'wxid_a'}, root=str(self.root), db_path=self.db)
        cfg = {**removed['config']['shared'], 'chat_profiles': {'wxid_a': saved_profile}}
        self.assertFalse(chat_memory_enabled(cfg, 'wxid_a'))
        self.assertFalse(chat_proactive_enabled(cfg, 'wxid_a'))
        self.assertNotIn('wxid_a', resolve_chat_profiles(cfg))
        self.assertTrue(relay_handles_chat({**cfg, 'relay': {'enabled': True}}, 'wxid_a'))
        with patch.object(shared, 'chat_name_map', return_value={}):
            self.assertNotIn('wxid_a', [c['chat'] for c in chats.list_chats(cfg, db_path=self.db)])
        with patch.object(chat_view, '_db', side_effect=lambda: sqlite3.connect(self.db)):
            self.assertEqual(chat_view.chats(cfg), [])
        directory = chats.chat_directory(cfg, fetch=lambda _: [{'chat': 'wxid_a', 'name': 'Alice'}])
        self.assertFalse(directory['chats'][0]['watched'])
        self.assertEqual(self.st.db.execute('select count(*) from messages').fetchone()[0], 1)
        local = tomllib.loads((self.root / 'config.local.toml').read_text())
        self.assertEqual(local['chat_profiles']['wxid_a'], saved_profile)
        self.assertEqual(local['chats'], ['wxid_a'])
        self.assertEqual(self.st.enabled('wxid_a'), 1)
        restored = self.save('listen')
        self.assertTrue(restored['detail']['watching'])
        self.assertEqual(restored['detail']['watch_list'], 'chats')
        self.assertTrue(restored['detail']['on'])
        self.assertEqual(restored['detail']['profile'], saved_profile)
        self.assertNotIn('wxid_a', restored['config']['shared']['removed_chats'])

    def test_removed_id_overrides_name_watch_and_global_relay(self):
        contacts = BaseContacts()
        contacts.by_user = {'wxid_a': {'remark': 'Alice', 'nick': '', 'alias': ''}, 'wxid_b': {}}
        cfg = {'chats': ['Alice'], 'removed_chats': ['wxid_a'], 'relay': {'enabled': True, 'owner': 'wxid_b'}}
        self.assertIn('wxid_a', chat_modes(contacts, cfg))
        self.assertIn('wxid_b', chat_modes(contacts, cfg))
        from wxbot.transport.base import Watch
        watch = Watch()
        watch.cfg, watch.targets = cfg, {'wxid_a'}
        self.assertTrue(watch._watches_relay_or_chat('wxid_a'))

    def test_remove_ui_cancel_failure_and_restore_entry(self):
        run_ui_js(self, r"""
state.view='chat'; state.sel='wxid_a'; state.detail={chat:'wxid_a'};
state.chats=[{chat:'wxid_a'},{chat:'wxid_b'}]; state.recent=[{chat:'wxid_a'}];
let calls=0, selected=0;
loadChats=async()=>{}; syncToast=()=>{}; toast=()=>{};
selectSystem=()=>selected++;
_openUiDialog=async()=>false;
api=async()=>{calls++;return {config:{shared:{removed_chats:['wxid_a']}}};};
await removeChatFromPanel({dataset:{}});
must(calls===0 && selected===0,'cancel does not remove');
_openUiDialog=async()=>true;
api=async()=>{throw Error('write failed');};
await removeChatFromPanel({dataset:{}});
must(state.chats.length===2 && state.sel==='wxid_a','failure keeps chat');
api=async(url,body)=>{must(url==='/api/agent/chat/remove' && body.chat==='wxid_a','remove endpoint');return {config:{shared:{removed_chats:['wxid_a']}}};};
await removeChatFromPanel({dataset:{}});
must(state.chats.length===1 && state.recent.length===0 && selected===1,'hidden after success');
state.recent=[{chat:'wxid_a'},{chat:'wxid_b'}];
must(mergedChats().every(c=>c.chat!=='wxid_a'),'stale polled rows remain hidden');
""")

    def test_ui_state_toggle_failure_cancel_relay_and_chat_navigation(self):
        run_ui_js(self, r'''
let html = chatWatchCardHtml({watching:false, on:true});
must(html.includes('未监听') && !html.includes(' checked'), 'enabled AI does not check listening');
html = chatWatchCardHtml({watching:true, relay_watching:true});
must(!html.includes(' disabled'), 'AI listening remains independently configurable');
let calls = [], rendered = 0;
state.view='chat'; state.sel='wxid_a'; state.tab='config'; state.detail={chat:'wxid_a',on:true};
_openUiDialog = async () => true;
syncToast = () => {};
loadChats = async () => {};
renderTab = () => rendered++;
writeConfig = async (scope, body) => {
  calls.push(body);
  return {detail:{chat:body.chat,on:true,watching:Boolean(body.watch_list)},config:{}};
};
let input={checked:true};
await toggleChatWatching(input);
must(calls[0].chat==='wxid_a' && calls[0].watch_list==='listen', 'subscribe explicitly');
must(state.detail.on && state.detail.watching && rendered===1, 'persisted state redraw');
_openUiDialog = async () => false;
input={checked:false}; await toggleChatWatching(input);
must(input.checked && calls.length===1, 'cancel restores checkbox without write');
_openUiDialog = async () => true;
input={checked:false}; await toggleChatWatching(input);
must(calls[1].watch_list==='' && !state.detail.watching && state.detail.on, 'unsubscribe preserves reply');
writeConfig=async () => {throw Error('disk full');}; toast=()=>{};
input={checked:true}; await toggleChatWatching(input);
must(!input.checked && !input.disabled, 'failed write rolls back control');
state.detail={chat:'wxid_a'};
writeConfig=async (scope, body) => {
 must(body.chat==='wxid_a','captured chat');
 state.sel='wxid_b'; state.detail={chat:'wxid_b'};
 return {detail:{chat:'wxid_a',watching:true},config:{}};
};
await toggleChatWatching({checked:true});
must(state.detail.chat==='wxid_b', 'late response cannot replace another chat');
''')
