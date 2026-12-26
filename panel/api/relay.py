"""Private relay inbox: discovered conversations only, sharing the existing message history."""
from panel import toml_edit
from panel.api import shared
from wxbot.core.config import CONFIG_LOCK, _merge, is_relay_private_chat, load_config, write_local_config
from wxbot.core.paths import ROOT
from wxbot.core.store import CONFIG_APPLIED_KEY, SENDER_STATUS_KEY
from panel.api.config import config_view


mode_status = shared.private_mode_status

def list_relay_chats(cfg=None, db_path=None):
    cfg = cfg if cfg is not None else load_config()
    st = shared.get_store(db_path)
    relay = cfg.get('relay') or {}
    threads = st.relay_threads()
    names = st.get_state('chat_names', {}) or {}
    excluded = {relay.get('owner'), st.get_state('bot_account')}
    paused = set(relay.get('paused_chats') or [])
    status = mode_status(cfg, st)
    sender = st.get_state(SENDER_STATUS_KEY) or {}
    running = shared.bot_alive(st, st.get_state(CONFIG_APPLIED_KEY) or {})
    out = []
    for chat, info in threads.items():
        if chat in excluded or not is_relay_private_chat(chat):
            continue
        enabled = chat not in paused
        state = ('switching' if status['switching'] else 'global_off' if not status['effective']
                 else 'paused' if not enabled else 'not_ready' if not relay.get('owner')
                 else 'stopped' if not running else 'offline' if sender.get('status') != 'ready' else 'active')
        out.append({'chat': chat, 'name': info.get('name') or names.get(chat) or chat,
                    'is_group': False, 'on': enabled, 'relay_state': state, 'last_time': info.get('at') or 0})
    return {'chats': sorted(out, key=lambda x: -x['last_time']), 'mode': status}


def set_chat_relay(body, root=ROOT, db_path=None):
    chat = str(body.get('chat') or '').strip()
    if not isinstance(body.get('enabled'), bool):
        raise ValueError('enabled 必须是布尔值')
    st = shared.get_store(db_path)
    with CONFIG_LOCK:
        base_p, raw, local, defaults = toml_edit.read_local_and_base(root)
        cfg = _merge(defaults, local)
        if chat not in {r['chat'] for r in list_relay_chats(cfg, db_path)['chats']}:
            raise ValueError('只能配置已收到消息的私聊会话')
        relay = dict(cfg.get('relay') or {})
        paused = list(relay.get('paused_chats') or [])
        paused = [c for c in paused if c != chat]
        if not body['enabled']:
            paused.append(chat)
        local.setdefault('relay', {})['paused_chats'] = paused
        mtime = write_local_config(toml_edit.patch_toml_text(raw, local), base_path=base_p)
    sync = shared.wait_for_bot_sync(st, mtime)
    return {'ok': True, 'config': config_view(root, db_path),
            'relay': list_relay_chats(load_config(base_p), db_path), **sync}


GET = {'/api/agent/relay/chats': lambda q: list_relay_chats()}
POST = {'/api/agent/relay/chat': set_chat_relay}
