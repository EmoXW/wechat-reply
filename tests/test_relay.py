"""Offline relay routing tests: no WeChat account or model credentials needed."""
import tempfile
import time
import unittest
from unittest.mock import Mock

from wxbot.app.relay import PrivateRelay, check_config
from wxbot.core.store import Store
from wxbot.transport.base import chat_modes


class RelayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = self.tmp.name + '/bot.db'
        self.store = Store(self.path)
        self.addCleanup(lambda: self.store.db.close())
        self.cfg = {'relay': {'enabled': True, 'owner': 'wxid_b'}}
        self.transport = Mock(me='wxid_c', supports_idempotency_key=True)
        self.counter = 0
        self.sent = []

        def send(target, text, **kwargs):
            self.counter += 1
            self.sent.append((target, text))
            return {'client_msg_id': str(self.counter), 'server_id': str(self.counter)}

        self.transport.send_text.side_effect = send
        self.blocked = False
        self.relay = PrivateRelay(self.store, self.transport, lambda: self.cfg, lambda: self.blocked)

    def event(self, chat='wxid_a', text='你好', **extra):
        return {'chat': chat, 'chat_name': chat, 'time': time.time(), 'type': 'text',
                'local_id': text or 'media-1', 'text': text, **extra}

    def test_paused_peer_cannot_be_reached_through_old_relay_quote(self):
        self.relay.process(self.event())
        self.cfg['relay']['paused_chats'] = ['wxid_a']
        self.sent.clear()
        self.relay.process(self.event('wxid_b', 'reply', type='app', app_type=57, quote={'ref': '1'}))
        self.assertTrue(self.sent)
        self.assertTrue(all(target != 'wxid_a' for target, _ in self.sent))
        self.sent.clear()
        self.relay.process(self.event('wxid_a', 'new message'))
        self.assertEqual(self.sent, [])

    def test_ai_removal_does_not_stop_independent_relay(self):
        self.cfg['removed_chats'] = ['wxid_a', 'wxid_b']
        self.relay.process(self.event())
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0][0], 'wxid_b')


    def test_two_peers_and_restart(self):
        self.relay.process(self.event())
        self.relay.process(self.event('wxid_d', '第二个好友'))
        self.store.db.close()
        self.store = Store(self.path)
        self.relay = PrivateRelay(self.store, self.transport, lambda: self.cfg, lambda: False)
        self.relay.process(self.event('wxid_b', '回第一个', type='app', app_type=57, quote={'ref': '1'}))
        self.relay.process(self.event('wxid_b', '回第二个', type='app', app_type=57, quote={'ref': '2'}))
        self.assertEqual(self.sent[-2:], [('wxid_a', '回第一个'), ('wxid_d', '回第二个')])

    def test_replay_does_not_duplicate(self):
        ev = self.event()
        self.relay.process(ev)
        self.relay.process(ev)
        self.assertEqual(len(self.sent), 1)

    def test_owner_must_quote_known_message(self):
        self.relay.process(self.event('wxid_b', quote={'ref': 'fake', 'text': 'wxid_a'}))
        self.assertEqual([target for target, _ in self.sent], ['wxid_b'])

    def test_new_owner_cannot_use_previous_owner_quote(self):
        self.relay.process(self.event())
        self.cfg['relay']['owner'] = 'wxid_e'
        self.relay.process(self.event('wxid_e', quote={'ref': '1'}))
        self.assertEqual([target for target, _ in self.sent], ['wxid_b', 'wxid_e'])

    def test_stale_self_and_stop_do_not_send(self):
        self.relay.process(self.event(is_self=True))
        self.relay.process(self.event(time=time.time() - 1000))
        self.blocked = True
        self.relay.process(self.event())
        self.assertEqual(self.sent, [])

    def test_dry_run_does_not_write_or_send(self):
        self.relay.dry_run = True
        self.relay.process(self.event())
        self.assertEqual(self.sent, [])
        self.assertEqual(self.store.db.execute('select count(*) from watcher_state').fetchone()[0], 0)

    def test_native_media_both_directions_and_dedup(self):
        forward = self.transport.forward_message
        forward.return_value = "sent"
        for n, (kind, sub) in enumerate([("image", 0), ("emoji", 0), ("video", 0), ("app", 6), ("app", 5)]):
            ev = self.event(type=kind, app_type=sub, message_id=f"m{n}", local_id=f"m{n}", text="")
            self.assertEqual(self.relay.process(ev), "sent")
            self.assertEqual(forward.call_args.args[:3], ("wxid_a", "wxid_b", f"m{n}"))
            self.relay.process(ev)
            reply = self.event("wxid_b", "", type=kind, app_type=sub, message_id=f"r{n}",
                               local_id=f"r{n}", quote={"ref": str(self.counter)})
            self.assertEqual(self.relay.process(reply), "replied")
            self.assertEqual(forward.call_args.args[:3], ("wxid_b", "wxid_a", f"r{n}"))
        self.assertEqual(forward.call_count, 10)

    def test_url_voice_and_uncertain_media(self):
        self.relay.process(self.event(type="app", app_type=5, url="https://example.org/demo"))
        self.assertIn("https://example.org/demo", self.sent[-1][1])
        self.relay.process(self.event(type="voice", message_id="v", local_id="v"))
        self.transport.forward_message.assert_not_called()
        self.transport.forward_message.return_value = "uncertain"
        ev = self.event(type="video", message_id="movie", local_id="movie")
        self.assertEqual(self.relay.process(ev), "uncertain")
        self.assertIn("待确认", self.sent[-1][1])
        self.relay.process(ev)
        self.transport.forward_message.assert_called_once()

    def test_forward_operation_poll(self):
        from wxbot.transport.agent_wechat.transport import AgentWeChat
        t = Mock(account="acc", _identity_mismatch=False)
        t.client.post.return_value = {"operation": {"id": "op", "state": "queued"}}
        t.client.get.return_value = {"operation": {"state": "succeeded"}}
        self.assertEqual(AgentWeChat.forward_message(t, "alice", "peer", "mid", "unique"), "sent")
        t.client.post.assert_called_once_with("/accounts/acc/forwards", {
            "sourceThreadId": "alice", "destination": "peer", "messageIds": ["mid"], "mode": "separate"
        }, key="unique")

    def test_attachment_is_explicitly_reported(self):
        self.relay.process(self.event(type='image', text=''))
        self.assertIn('附件未转发', self.sent[0][1])
        self.relay.process(self.event('wxid_b', type='image', quote={'ref': '1'}))
        self.assertEqual(self.sent[-1][0], 'wxid_b')

    def test_ambiguous_failure_is_not_retried(self):
        self.transport.send_text.side_effect = TimeoutError()
        ev = self.event()
        self.relay.process(ev)
        self.relay.process(ev)
        self.assertEqual(self.transport.send_text.call_count, 1)

    def test_all_private_chats_but_no_groups_or_system_contacts(self):
        self.assertTrue(self.relay.handles(self.event()))
        self.assertTrue(self.relay.handles(self.event('other')))
        self.assertFalse(self.relay.handles(self.event('filehelper')))
        self.assertFalse(self.relay.handles(self.event('gh_service')))
        self.assertFalse(self.relay.handles(self.event(is_group=True)))
        self.assertFalse(self.relay.handles(self.event('group@chatroom')))
        self.cfg['relay']['enabled'] = False
        self.assertFalse(self.relay.handles(self.event()))

    def test_validation_rejects_groups_system_and_missing_owner(self):
        for owner in ['g@chatroom', 'g@im.chatroom', '', ' wxid_b', 'gh_service', 'filehelper']:
            with self.assertRaises(ValueError):
                check_config({'enabled': True, 'owner': owner}, 'relay')
        check_config({'enabled': True, 'owner': 'wxid_b'}, 'relay')

    def test_relay_targets_are_watched_without_name_resolution(self):
        contacts = Mock()
        contacts.resolve.side_effect = lambda xs: xs
        contacts.by_user = {"wxid_a": {}, "wxid_d": {}, "room@chatroom": {}, "filehelper": {}}
        modes = chat_modes(contacts, {**self.cfg, 'chats': ['normal', 'wxid_a']})
        self.assertEqual(modes, {'normal': 'never', 'wxid_a': 'never', 'wxid_d': 'never', 'wxid_b': 'never'})

    def test_complete_quote_fallback_without_server_id(self):
        self.transport.send_text.side_effect = lambda *a, **k: {'client_msg_id': 'local'}
        self.relay.process(self.event())
        text = self.transport.send_text.call_args.args[1]
        self.relay.process(self.event('wxid_b', 'reply', type='app', app_type=57, quote={'text': text}))
        self.assertEqual(self.transport.send_text.call_args.args[:2], ('wxid_a', 'reply'))

    def test_pipeline_consumes_relay_without_model_calls(self):
        from wxbot.app.pipeline import Pipeline
        pipeline = Pipeline(self.cfg, self.store, self.transport)
        with unittest.mock.patch.object(pipeline, '_memorize') as memory:
            self.assertTrue(pipeline._relay_event(self.event()))
            self.assertFalse(pipeline._relay_event(self.event('room@chatroom')))
            self.assertFalse(pipeline._on('wxid_a', {'reply': 'always'}))
            self.assertEqual(pipeline.deliver_proactive('wxid_a', 'news'), {'skipped': 'private_mode'})
            self.assertFalse(memory.call_args.kwargs['is_on'])
        self.assertEqual(self.sent[0][0], 'wxid_b')

    def test_new_private_thread_is_watched_before_contacts_refresh(self):
        from wxbot.transport.base import Watch
        watch = Watch()
        watch.cfg, watch.targets = self.cfg, set()
        self.assertTrue(watch._watches_relay_or_chat('new_friend'))
        self.assertFalse(watch._watches_relay_or_chat('group@chatroom'))
        self.cfg['relay']['enabled'] = False
        self.assertFalse(watch._watches_relay_or_chat('new_friend'))
