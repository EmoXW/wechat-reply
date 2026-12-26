"""Private-chat human relay. No model calls; routes are persisted before a send."""
import hashlib
import time
import uuid

from ..core import schema
from ..core.config import is_relay_private_chat, relay_handles_chat
from ..core.log import log


def check_config(table, label):
    if not table.get("enabled"):
        return
    owner = table.get("owner", "")
    if not owner or owner != owner.strip() or not is_relay_private_chat(owner):
        raise ValueError(f"{label}: 请选择一个私聊联系人作为管理员")


schema.register(schema.Section("relay", (
    schema.Field("enabled", "bool"), schema.Field("owner", "str"),
), defaults={"enabled": False, "owner": ""}, check=check_config))


class PrivateRelay:
    def __init__(self, store, transport, get_config, blocked, dry_run=False):
        self.store, self.transport = store, transport
        self.get_config, self.blocked, self.dry_run = get_config, blocked, dry_run

    def handles(self, ev):
        return not ev.get("is_group") and relay_handles_chat(self.get_config(), ev["chat"])

    def _key(self, kind, value):
        return "private_relay:" + kind + ":" + hashlib.sha256(value.encode()).hexdigest()

    def process(self, ev):
        """Caller consumes every relay event, including rejected / stale ones, without invoking AI."""
        if not self.handles(ev) or ev.get("is_self") or ev.get("type") == "system" or self.blocked():
            return
        cfg = self.get_config().get("relay") or {}
        try:
            check_config(cfg, "relay")
        except ValueError:
            log("private relay: invalid configuration; no messages forwarded")
            return
        if time.time() - ev["time"] > float((self.get_config().get("reply") or {}).get("max_age_seconds", 600)):
            return
        owner = cfg.get("owner")
        if owner == getattr(self.transport, "me", None):
            log("private relay: owner must be a different WeChat account")
            return
        if ev["chat"] == getattr(self.transport, "me", None):
            return
        body = (ev.get("text") or "").strip()
        # Quoted text arrives as type=app (49, subtype 57), not type=text.
        textual = ev.get("type") == "text" or (ev.get("type") == "app" and ev.get("app_type") == 57)
        route = None
        if ev["chat"] == owner:
            quote = ev.get("quote") or {}
            ref = str(quote.get("ref") or quote.get("server_id") or "")
            route = self.store.get_state(self._key("quote", owner + ":" + ref)) if ref else None
            if not route and quote.get("text"):
                route = self.store.get_state(self._key("quoted_text", owner + ":" + quote["text"]))
            if (not route or not is_relay_private_chat(route.get("peer"))
                    or route.get("peer") in (owner, getattr(self.transport, "me", None))
                    or route.get("owner") != owner):
                self._send(owner, "请引用助手转来的消息回复；未找到有效的中转记录，不会发送给任何好友。")
                return
            target = route["peer"]
            if not textual or not body:
                self._send(owner, "当前仅支持文字回复，请引用中转消息并输入文字。")
                return
            text = body
        else:
            target = owner
            name = ev.get("chat_name") or ev.get("sender_name") or ev["chat"]
            content = body if textual and body else f"[收到{ev.get('type', '未知')}消息，当前仅中转文字，附件未转发]"
            text = f"【私聊中转】{name}（{ev['chat']}）\n{content}\n\n引用本消息回复对方。"
        if self.dry_run:
            log(f"private relay (dry run): {ev['chat']} -> {target}")
            return
        event_key = self.store.event_key(ev)
        if not event_key:
            log("private relay: ignored message without a stable ID")
            return
        key = self._key("event", event_key)
        with self.store.transaction():
            if self.store.get_state(key):
                return
            # Mark before sending: ambiguous failures / crashes must never send a duplicate.
            self.store.set_state(key, {"state": "sending", "target": target})
        result = self._send(target, text)
        state = "failed"
        if result is not None:
            state = "uncertain" if result.get("uncertain") else "sent"
            if target == owner:
                self.store.set_state(self._key("quoted_text", owner + ":" + text),
                                     {"owner": owner, "peer": ev["chat"]})
                ref = str(result.get("server_id") or result.get("new_msg_id") or "")
                if ref:
                    self.store.set_state(self._key("quote", owner + ":" + ref),
                                         {"owner": owner, "peer": ev["chat"]})
                else:
                    log("private relay: sent without server ID; replies require the complete quoted text")
        self.store.set_state(key, {"state": state, "target": target})

    def _send(self, target, text):
        if self.dry_run or self.blocked():
            return None
        try:
            kw = {"idempotency_key": "relay-" + uuid.uuid4().hex} if self.transport.supports_idempotency_key else {}
            result = self.transport.send_text(target, text, **kw)
        except Exception as e:
            log(f"private relay: send to {target} failed ({type(e).__name__}); not retried")
            return None
        try:
            self.store.add(target, "assistant", text, at=time.time(), relay=True,
                           client_msg_id=result.get("client_msg_id"), server_id=result.get("server_id"),
                           uncertain=bool(result.get("uncertain")))
        except Exception as e:
            log(f"private relay: sent but history not recorded ({type(e).__name__})")
        return result
