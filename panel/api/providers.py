"""Create, edit and remove custom model providers. API keys use the existing secrets endpoint."""
import copy
import hashlib
import ipaddress
import json
import os
import re
import threading
import time
from urllib.parse import urlsplit

import httpx

from ai import keys, registry
from panel import toml_edit
from panel.api import config as config_api
from panel.api import shared
from wxbot.core.config import CONFIG_LOCK, _merge, validate_config, write_local_config
from wxbot.core.paths import ROOT

_ID = re.compile(r'[A-Za-z][A-Za-z0-9_-]{0,63}\Z')


def _text(body, key, limit=2000):
    value = body.get(key, '')
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f'{key} 必须是长度不超过 {limit} 的文本')
    return value.strip()


def _url(value):
    try:
        parsed = urlsplit(value)
        valid = (parsed.scheme in ('http', 'https') and parsed.hostname and parsed.port != 0
                 and not parsed.username and not parsed.password and not parsed.query and not parsed.fragment
                 and not any(c.isspace() for c in value))
    except ValueError:
        valid = False
    if not valid:
        raise ValueError('接口地址必须是 HTTP/HTTPS 根地址，不能包含账号、密码、查询参数或片段')
    return value.rstrip('/')


def _editable(pid, local, defaults):
    if pid in registry.PROVIDERS or pid in (defaults.get('providers') or {}):
        raise ValueError('这里只能编辑或删除自行添加的供应商；内置供应商可在原设置中修改地址与密钥')
    if pid not in (local.get('providers') or {}):
        raise ValueError('自定义供应商不存在，请刷新后重试')


def _references(cfg, pid):
    """All references, including inactive roles, per-chat models and plugin-specific overrides."""
    found = []
    def visit(value, path):
        if isinstance(value, dict):
            for key, item in value.items():
                visit(item, f'{path}.{key}' if path else key)
        elif isinstance(value, list):
            for i, item in enumerate(value):
                visit(item, f'{path}[{i}]')
        elif isinstance(value, str) and value.strip().startswith(pid + '/'):
            found.append(path)
    for key, value in cfg.items():
        if key != 'providers':
            visit(value, key)
    return found


def save_provider(body, root=ROOT, db_path=None):
    pid, original = _text(body, 'id', 64), _text(body, 'original_id', 200)
    label, api = _text(body, 'label', 80), _text(body, 'api', 20)
    url = _url(_text(body, 'base_url'))
    if api not in registry.APIS:
        raise ValueError('接口协议只能是 chat 或 responses')
    if not label:
        raise ValueError('请填写供应商名称')
    if 'api_key' in body:
        raise ValueError('API Key 请通过凭据接口保存，不能写入供应商配置')
    with CONFIG_LOCK:
        base_path, raw, local, defaults = toml_edit.read_local_and_base(root)
        merged = _merge(copy.deepcopy(defaults), copy.deepcopy(local))
        if original:
            if original != pid:
                raise ValueError('供应商标识不能修改；如需更名请修改显示名称')
            _editable(pid, local, defaults)
        else:
            if not _ID.fullmatch(pid):
                raise ValueError('标识须以英文字母开头，只能包含字母、数字、下划线和连字符，最多 64 字符')
            if pid in registry.providers(merged):
                raise ValueError('该供应商标识已存在，请换一个')
        edited = copy.deepcopy(local)
        entry = edited.setdefault('providers', {}).setdefault(pid, {})
        entry.update(label=label, api=api, base_url=url)
        validate_config(_merge(copy.deepcopy(defaults), copy.deepcopy(edited)))
        mtime = write_local_config(toml_edit.patch_toml_text(raw, edited), base_path=base_path)
    sync = shared.wait_for_bot_sync(shared.get_store(db_path), mtime)
    return {'ok': True, 'provider': pid, 'config': config_api.config_view(root=root, db_path=db_path), **sync}


def remove_provider(body, root=ROOT, db_path=None):
    pid = _text(body, 'id', 200)
    with CONFIG_LOCK:
        base_path, raw, local, defaults = toml_edit.read_local_and_base(root)
        _editable(pid, local, defaults)
        merged = _merge(copy.deepcopy(defaults), copy.deepcopy(local))
        refs = _references(merged, pid)
        if refs:
            raise ValueError('该供应商仍被以下配置使用，请先切换模型：' + '、'.join(refs[:8]))
        edited = copy.deepcopy(local)
        edited['providers'].pop(pid)
        if not edited['providers']:
            edited.pop('providers')
        mtime = write_local_config(toml_edit.patch_toml_text(raw, edited), base_path=base_path)
    # Keep credentials: a custom key name may also be shared by another provider.
    sync = shared.wait_for_bot_sync(shared.get_store(db_path), mtime)
    return {'ok': True, 'config': config_api.config_view(root=root, db_path=db_path), **sync}


_CATALOG_TTL = 300
_CATALOG_MAX_MODELS = 10000
_CATALOG_MAX_BYTES = 2 * 1024 * 1024
_catalog_lock = threading.Lock()
_catalog_cache = {}


def _model_text(value, key, limit=512):
    if not isinstance(value, str):
        return ''
    value = value.strip()
    if (not value or len(value) > limit or any(ord(c) < 32 or ord(c) == 127 for c in value)
            or value == key or (len(key) >= 8 and key in value)):
        return ''
    return value


def _read_catalog(provider, key):
    """OpenAI-compatible GET {base_url}/models; never follow redirects with credentials.

    Reference: https://developers.openai.com/api/reference/resources/models/methods/list
    """
    url = _url(provider['base_url']) + '/models'
    host = urlsplit(url).hostname or ''
    try:
        local = ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = host.lower() == 'localhost'
    headers = {'Accept': 'application/json'}
    if key:
        headers['Authorization'] = 'Bearer ' + key
    result, seen, cursors = [], set(), set()
    params = {}
    deadline = time.monotonic() + 20
    truncated = False
    try:
        with httpx.Client(follow_redirects=False, trust_env=not local) as client:
            for page in range(10):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise httpx.TimeoutException('deadline')
                with client.stream('GET', url, headers=headers, params=params,
                                   timeout=httpx.Timeout(min(8, remaining), connect=min(3, remaining))) as response:
                    status = response.status_code
                    if status in (401, 403):
                        raise ValueError(f'获取模型失败（HTTP {status}），请检查 API Key 与模型列表访问权限')
                    if status in (404, 405, 501):
                        raise ValueError('供应商未提供兼容的模型列表接口，可继续手动填写模型 ID')
                    if 300 <= status < 400:
                        raise ValueError('模型列表接口发生重定向，请确认 API 根地址后重试')
                    if status != 200:
                        raise ValueError(f'获取模型失败（HTTP {status}），请稍后重试或手动填写模型 ID')
                    content = bytearray()
                    for chunk in response.iter_bytes():
                        if time.monotonic() > deadline:
                            raise httpx.TimeoutException('deadline')
                        if len(content) + len(chunk) > _CATALOG_MAX_BYTES:
                            raise ValueError('模型列表响应过大，请手动填写模型 ID')
                        content.extend(chunk)
                try:
                    data = json.loads(content)
                except (ValueError, UnicodeError):
                    raise ValueError('供应商没有返回有效的模型列表 JSON，可继续手动填写模型 ID') from None
                if not isinstance(data, dict) or not isinstance(data.get('data'), list):
                    raise ValueError('供应商返回的模型列表格式不兼容，可继续手动填写模型 ID')
                for row in data['data']:
                    if not isinstance(row, dict):
                        continue
                    ident = _model_text(row.get('id'), key)
                    if not ident or ident in seen:
                        continue
                    if len(result) >= _CATALOG_MAX_MODELS:
                        truncated = True
                        break
                    seen.add(ident)
                    result.append({'id': ident, 'label': _model_text(row.get('name'), key, 160) or ident})
                if truncated or data.get('has_more') is not True:
                    break
                cursor = _model_text(data.get('last_id'), key)
                if not cursor and data['data'] and isinstance(data['data'][-1], dict):
                    cursor = _model_text(data['data'][-1].get('id'), key)
                if not cursor or cursor in cursors or page == 9:
                    truncated = True
                    break
                cursors.add(cursor)
                params = {'after': cursor}
    except httpx.TimeoutException:
        raise ValueError('获取模型超时，请重试或手动填写模型 ID') from None
    except httpx.HTTPError:
        raise ValueError('无法连接供应商，请检查接口地址与网络，或手动填写模型 ID') from None
    return {'models': sorted(result, key=lambda m: (m['id'].casefold(), m['id'])),
            'truncated': truncated, 'fetched_at': time.time()}


def list_provider_models(body, root=ROOT, db_path=None):
    """Only contact a saved provider; credentials stay server-side. Lists do not attest role capability."""
    pid = _text(body, 'id', 200)
    with CONFIG_LOCK:
        _, _, local, defaults = toml_edit.read_local_and_base(root)
        provider = registry.providers(_merge(copy.deepcopy(defaults), copy.deepcopy(local))).get(pid)
        if not provider:
            raise ValueError('供应商不存在，请先保存连接配置')
        if provider.get('api') not in registry.APIS:
            raise ValueError('此供应商不提供兼容的模型列表，请使用推荐型号或手动填写模型 ID')
        key = keys.get(provider['key'])
    signature = (os.path.abspath(root), pid, provider['api'], provider['base_url'], hashlib.sha256(key.encode()).hexdigest())
    now = time.time()
    with _catalog_lock:
        stale = [k for k, value in _catalog_cache.items() if now - value['fetched_at'] >= _CATALOG_TTL]
        for k in stale:
            _catalog_cache.pop(k, None)
        cached = _catalog_cache.get(signature) if body.get('refresh') is not True else None
    if cached is not None:
        return {'ok': True, 'provider': pid, 'cached': True, **copy.deepcopy(cached)}
    catalog = _read_catalog(provider, key)
    with _catalog_lock:
        if len(_catalog_cache) >= 64:
            _catalog_cache.pop(min(_catalog_cache, key=lambda k: _catalog_cache[k]['fetched_at']))
        _catalog_cache[signature] = copy.deepcopy(catalog)
    return {'ok': True, 'provider': pid, 'cached': False, **catalog}


GET = {}
POST = {'/api/agent/provider/save': save_provider, '/api/agent/provider/remove': remove_provider,
        '/api/agent/provider/models': list_provider_models}
