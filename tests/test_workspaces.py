"""Separate inbox ownership, shared history and drained private-only mode transitions."""
from pathlib import Path
import queue
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from fake_transport import fake_transport
from helpers import close_panel_store, run_ui_js
from panel import chat_view
from panel.api import chats, config, relay, shared
from wxbot.app.pipeline import Pipeline
from wxbot.core.private_mode import PrivateMode
from wxbot.core.config import chat_memory_enabled, chat_proactive_enabled, relay_handles_chat
from wxbot.core.paths import ROOT
from wxbot.core.store import CONFIG_APPLIED_KEY


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        close_panel_store()
        self.addCleanup(close_panel_store)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / 'config.toml').write_text((Path(ROOT) / 'config.toml').read_text())
        self.db = str(self.root / 'data/bot.db')
        (self.root / 'data').mkdir()
        self.st = shared.get_store(self.db)
        self.st.set_state('bot_account', 'wxid_bot')
        self.cfg = {'relay': {'enabled': True, 'owner': 'wxid_admin'}, 'reply': {'debounce_seconds': 0}}
        self.sent = []
        self.transport = fake_transport(me='wxid_bot', cfg=self.cfg,
            send_text=lambda c, text, **kw: self.sent.append((c, text)) or {'server_id': str(len(self.sent))})
        self.pipeline = Pipeline(self.cfg, self.st, self.transport)

    def event(self, cid='wxid_peer', text='hello'):
        ev = {'chat': cid, 'chat_name': 'Peer', 'text': text, 'type': 'text', 'is_group': False,
              'time': time.time(), 'local_id': text, 'reply': 'never', 'sender': cid}
        ev['_event'] = self.st.event_add(ev)
        return ev

    def save_ai(self, **body):
        with patch.object(shared, 'chat_name_map', return_value={}), patch.object(shared, 'wait_for_bot_sync', return_value={}):
            return config.save_chat_config({'chat': 'wxid_peer', **body}, root=str(self.root), db_path=self.db)

    def test_automatic_relay_discovery_does_not_add_ai_and_history_is_shared(self):
        self.pipeline._relay_event(self.event())
        with patch.object(shared, 'chat_name_map', return_value={}):
            self.assertEqual(chats.list_chats(self.cfg, self.db), [])
        inbox = relay.list_relay_chats(self.cfg, self.db)['chats']
        self.assertEqual([c['chat'] for c in inbox], ['wxid_peer'])
        self.assertTrue(inbox[0]['on'])
        added = self.save_ai(watch_list='listen', updates={'memory': True, 'system_prompt': 'Persona'})
        with patch.object(shared, 'chat_name_map', return_value={}):
            self.assertEqual([c['chat'] for c in chats.list_chats(added['config']['shared'] | {'chat_profiles': {'wxid_peer': {'memory': True}}}, self.db)], ['wxid_peer'])
        self.pipeline._relay_event(self.event('wxid_admin', 'administrator reply') | {'type': 'app', 'app_type': 57, 'quote': {'ref': '1'}})
        with patch.object(chat_view, '_db', side_effect=lambda: sqlite3.connect(self.db)), patch.object(chat_view, 'load_config', return_value=self.cfg):
            history = chat_view.chat('wxid_peer')['items']
        self.assertTrue(any(i.get('text') == 'hello' for i in history))
        self.assertTrue(any(i.get('reply_source') == '管理员中转' for i in history))
        with patch.object(shared, 'wait_for_bot_sync', return_value={}):
            config.remove_chat({'chat': 'wxid_peer'}, root=str(self.root), db_path=self.db)
        self.assertEqual([c['chat'] for c in relay.list_relay_chats(self.cfg, self.db)['chats']], ['wxid_peer'])
        self.assertEqual(len(self.sent), 2)

    def test_per_chat_pause_and_global_gate_and_exclusions(self):
        self.st.set_state('relay_threads', {c: {'name': c} for c in ['wxid_peer', 'wxid_admin', 'wxid_bot', 'g@chatroom', 'gh_service', 'filehelper']})
        (self.root / 'config.local.toml').write_text('[relay]\nenabled = false\nowner = "wxid_admin"\n')
        with patch.object(shared, 'wait_for_bot_sync', return_value={}):
            r = relay.set_chat_relay({'chat': 'wxid_peer', 'enabled': False}, str(self.root), self.db)
            self.assertEqual(r['relay']['chats'][0]['relay_state'], 'global_off')
            r = relay.set_chat_relay({'chat': 'wxid_peer', 'enabled': True}, str(self.root), self.db)
        self.assertEqual([c['chat'] for c in r['relay']['chats']], ['wxid_peer'])
        self.assertTrue(r['relay']['chats'][0]['on'])
        self.assertEqual(r['relay']['chats'][0]['relay_state'], 'global_off')
        self.assertFalse(relay_handles_chat(r['config']['shared'], 'wxid_peer'))
        self.cfg['relay']['paused_chats'] = ['wxid_peer']
        self.pipeline._relay_event(self.event())
        self.assertEqual(self.sent, [])
        self.cfg['relay']['paused_chats'] = []
        self.pipeline._relay_event(self.event(text='while paused') | {'_relay_paused': True})
        self.assertEqual(self.sent, [])
        with self.assertRaises(ValueError):
            relay.set_chat_relay({'chat': 'g@chatroom', 'enabled': True}, str(self.root), self.db)

    def test_private_background_ai_pauses_but_groups_continue(self):
        cfg = self.cfg | {'chat_profiles': {c: {'memory': True, 'proactive': True} for c in ['wxid_peer', 'g@chatroom']}}
        self.assertFalse(chat_memory_enabled(cfg, 'wxid_peer'))
        self.assertFalse(chat_proactive_enabled(cfg, 'wxid_peer'))
        self.assertTrue(chat_memory_enabled(cfg, 'g@chatroom'))
        self.assertTrue(chat_proactive_enabled(cfg, 'g@chatroom'))
        cfg['relay']['enabled'] = False
        self.assertTrue(chat_memory_enabled(cfg, 'wxid_peer'))

    def test_effective_mode_status_uses_live_bot_identity(self):
        self.st.set_state(CONFIG_APPLIED_KEY, {'pid': 123})
        self.st.set_state('private_mode', {'pid': 123, 'effective': False, 'requested': True, 'switching': True, 'active': 1})
        with patch.object(shared, 'bot_alive', return_value=True):
            status = relay.mode_status(self.cfg, self.st)
        self.assertTrue(status['switching'])
        self.assertFalse(status['effective'])
        with patch.object(shared, 'bot_alive', return_value=False):
            self.assertFalse(relay.mode_status(self.cfg, self.st)['switching'])

    def test_workspace_lists_banner_and_relay_configuration(self):
        run_ui_js(self, r'''
state.config={shared:{relay:{enabled:true,owner:'wxid_admin'},removed_chats:[]},private_mode:{effective:true},bot_running:true};
state.chats=[{chat:'wxid_ai',name:'AI friend'}];
state.recent=[{chat:'wxid_ai',last_preview:'shared history'}, {chat:'wxid_relay',last_preview:'relay history'}];
state.relayChats=[{chat:'wxid_relay',name:'Relay friend',on:true,relay_state:'active'}];
must(mergedChats().map(c=>c.chat).join(',')==='wxid_ai','AI whitelist only');
state.workspace='relay';
must(mergedChats().map(c=>c.chat).join(',')==='wxid_relay','relay discovery only');
state.chats.push({chat:'wxid_relay'}); state.workspace='ai';
must(mergedChats().find(c=>c.chat==='wxid_relay').last_preview==='relay history','shared history');
must(!SYS_CATS.some(c=>c.id==='relay'),'no relay entry in AI settings');
const html=relayChatConfigHtml({chat:'wxid_relay',name:'Relay friend'});
must(html.includes('开启此会话中转') && !html.includes('移除') && !html.includes('记忆'),'relay controls only');
const root={innerHTML:''}; document.querySelector=s=>s==='#workspaceStatus'?root:null;
renderWorkspaceStatus();
must(root.innerHTML.includes('私聊') && root.innerHTML.includes('群聊不受影响'),'precise AI notice');
state.workspace='relay'; renderWorkspaceStatus();
must(root.innerHTML.includes('全局私聊中转'),'global control at top');
state.config.private_mode={effective:false,switching:true}; renderWorkspaceStatus();
must(root.innerHTML.includes('等待当前轮次') && root.innerHTML.includes('disabled'),'pending switch locked');
''')


class PrivateModeTests(unittest.TestCase):
    def test_switch_drains_old_turn_queues_new_turn_and_never_blocks_groups(self):
        pending = threading.Event()
        class Recorder:
            def set_state(self, key, value):
                if value['switching']:
                    pending.set()
        mode = PrivateMode(store=Recorder())
        started, release, done = threading.Event(), threading.Event(), threading.Event()
        order = []
        def old_turn():
            with mode.task('wxid_a', wait=True):
                started.set()
                self.assertTrue(release.wait(3))
                # A nested task may finish the same turn even while a switch waits.
                with mode.task('wxid_a', ai=True) as admitted:
                    self.assertTrue(admitted)
                    order.append('old_reply_sent')
        old = threading.Thread(target=old_turn); old.start()
        self.assertTrue(started.wait(2))
        switch = threading.Thread(target=lambda: mode.switch(True, lambda: order.append('mode_applied')))
        switch.start(); self.assertTrue(pending.wait(2))
        with mode.task('g@chatroom', ai=True) as admitted:
            self.assertTrue(admitted)
        with mode.task('wxid_b', ai=True) as admitted:
            self.assertFalse(admitted)
        def next_turn():
            with mode.task('wxid_b', wait=True):
                order.append('new_message_processed'); done.set()
        new = threading.Thread(target=next_turn); new.start()
        self.assertFalse(done.is_set())
        release.set()
        for t in [old, switch, new]: t.join(3); self.assertFalse(t.is_alive())
        self.assertEqual(order, ['old_reply_sent', 'mode_applied', 'new_message_processed'])
        self.assertTrue(mode.enabled)
        self.assertFalse(mode.switching)

    def test_errors_release_turn_and_failed_apply_restores_gate(self):
        mode = PrivateMode()
        with self.assertRaises(TimeoutError):
            with mode.task('wxid_a'):
                raise TimeoutError('bounded model request timed out')
        self.assertEqual(mode.active, 0)
        with self.assertRaises(ValueError):
            mode.switch(True, lambda: (_ for _ in ()).throw(ValueError('invalid reload')))
        self.assertFalse(mode.enabled)
        self.assertFalse(mode.switching)
        mode.switch(True, lambda: None)
        with mode.task('wxid_a', ai=True) as admitted:
            self.assertFalse(admitted)
        mode.switch(False, lambda: None)
        with mode.task('wxid_a', ai=True) as admitted:
            self.assertTrue(admitted)

    def test_active_round_does_not_consume_messages_arriving_during_switch(self):
        from helpers import temp_store
        _, st = temp_store(self)
        cfg = {'relay': {'enabled': False}, 'reply': {'debounce_seconds': 0}}
        p = Pipeline(cfg, st, fake_transport())
        p._take = lambda *args: None
        p._parse_command = lambda ev: False
        p._group_wait = lambda *args: 0
        responded = []
        p._respond = lambda chat, batch: responded.extend(ev['local_id'] for ev in batch)
        q = queue.Queue()
        q.put({'chat':'wxid_a','local_id':'new','type':'text','reply':'always'})
        p.private_mode.switching = True  # the current turn already holds a lease before this flag is raised
        p._process_round('wxid_a', q, {'chat':'wxid_a','local_id':'current','type':'text','reply':'always'})
        self.assertEqual(responded, ['current'])
        self.assertEqual(q.get_nowait()['local_id'], 'new')
