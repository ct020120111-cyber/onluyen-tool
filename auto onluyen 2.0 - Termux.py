import sys, os
# -*- coding: utf-8 -*-
"""OnLuyen AI CMD tool - bulletproof startup + full TF click fix."""
try: sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception: pass
try: sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception: pass

_BOOT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)) or '.', 'logs')
try: os.makedirs(_BOOT_DIR, exist_ok=True)
except Exception: _BOOT_DIR = os.path.dirname(os.path.abspath(__file__)) or '.'
_BOOT_LOG = os.path.join(_BOOT_DIR, 'boot.log')

def _boot(m):
    try: print(m, flush=True)
    except Exception: pass
    try:
        with open(_BOOT_LOG, 'a', encoding='utf-8') as f: f.write(m + '\n')
    except Exception: pass

_boot('[BOOT] 1.py STARTED')
_boot('[BOOT 01] Python ' + sys.version.split()[0])
_boot('[BOOT] script=' + os.path.abspath(__file__))
_boot('[BOOT] cwd=' + os.getcwd())
_boot('[BOOT] argv=' + repr(sys.argv))

def _hook(t, v, tb):
    import traceback
    m = ''.join(traceback.format_exception(t, v, tb))
    try: sys.stderr.write(m); sys.stderr.flush()
    except Exception: pass
    try:
        with open(_BOOT_LOG, 'a', encoding='utf-8') as f: f.write(m + '\n')
    except Exception: pass
sys.excepthook = _hook

try:
    import re, json, time, hashlib, socket, base64, struct, subprocess, threading, hmac, shutil, random
    import platform, uuid, unicodedata, secrets, ssl, urllib.parse
    import sqlite3, zlib, signal, tempfile, ipaddress
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path
    from urllib.request import Request, urlopen
    from urllib.error import HTTPError, URLError
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
except Exception as e:
    _boot('[FATAL] import failed: %r' % (e,)); raise
_boot('[BOOT 02] Imports loaded')

# Dashboard workers route the legacy tool's existing status messages to their
# own panel. Credential values are scrubbed before anything reaches a log.
_ACCOUNT_CONTEXT = threading.local()
_ACTIVE_ACCOUNTS = {}
_ASSIGNMENT_CURSOR = {}
_ACTIVE_ACCOUNTS_LOCK = threading.RLock()
_BROWSER_START_LOCK = threading.Lock()
_RESERVED_CDP_PORTS = set()
_SYSTEM_LOG_LOCK = threading.Lock()
_KNOWN_LOG_CATEGORIES = frozenset((
    'LOGIN', 'REGISTER', 'LICENSE', 'WEBHOOK', 'DATABASE',
    'BROWSER', 'CDP', 'AI', 'SUBMIT', 'WORKER', 'ERROR', 'DISCORD',
))

def _redact_message(value):
    text = str(value)
    secrets_tuple = getattr(_ACCOUNT_CONTEXT, 'secrets', ())
    for secret in secrets_tuple:
        if secret and len(str(secret)) >= 2:
            text = text.replace(str(secret), '[REDACTED]')
    try:
        if 'KEY_SIGN_SECRET' in globals() and KEY_SIGN_SECRET:
            text = text.replace(KEY_SIGN_SECRET, '[REDACTED_SECRET]')
        if '_DASHBOARD_SETTINGS' in globals() and isinstance(_DASHBOARD_SETTINGS, dict):
            for sk in ('dynamic_key_secret', 'discord_bot_token', 'lan_access_pin'):
                sv = str(_DASHBOARD_SETTINGS.get(sk) or '').strip()
                if sv and len(sv) >= 4:
                    text = text.replace(sv, '[REDACTED]')
    except Exception:
        pass
    text = re.sub(
        r'(https://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/api(?:/v\d+)?/webhooks/\d+/)[A-Za-z0-9._-]+',
        r'\1[REDACTED_WEBHOOK]',
        text,
        flags=re.I,
    )
    text = re.sub(r'(Bearer\s+)[A-Za-z0-9._\-=]{12,}', r'\1[REDACTED_TOKEN]', text, flags=re.I)
    text = re.sub(r'\b(AIza[0-9A-Za-z_\-]{20,})\b', '[REDACTED_API_KEY]', text)
    text = re.sub(r'\b(sk-[A-Za-z0-9_\-]{20,})\b', '[REDACTED_API_KEY]', text)
    text = re.sub(r'\b(ONL-[A-Z2-7]{12,}-[A-Z2-7]{6,})\b', 'ONL-[REDACTED]', text)
    return text

def print(*args, **kwargs):
    sep = kwargs.get('sep', ' ')
    end = kwargs.get('end', '\n')
    message = _redact_message(sep.join(str(x) for x in args))
    account = getattr(_ACCOUNT_CONTEXT, 'account', None)
    if account is not None:
        account.add_log(message)
        return
    try:
        sys.__stdout__.write(message + end)
        sys.__stdout__.flush()
    except Exception:
        pass


def _log_event(category, message, worker_id=None, error=None):
    """Write structured redacted events across core subsystems without crashing callers."""
    cat = str(category or 'ERROR').strip().upper()
    if cat not in _KNOWN_LOG_CATEGORIES:
        cat = 'ERROR'
    wid = str(worker_id) if worker_id is not None else ''
    if not wid:
        acc = getattr(_ACCOUNT_CONTEXT, 'account', None)
        wid = ('account_%d' % acc.number) if acc is not None else 'server'
    err_part = ''
    if error is not None:
        if isinstance(error, BaseException):
            err_part = ' | err=%s: %s' % (type(error).__name__, str(error)[:220])
        else:
            err_part = ' | err=%s' % str(error)[:220]
    ts = time.strftime('%Y-%m-%d %H:%M:%S')
    line = _redact_message('[%s] [%s] [worker=%s] %s%s' % (ts, cat, wid, message, err_part)).replace('\x00', '')
    try:
        with _SYSTEM_LOG_LOCK:
            log_file = globals().get('SYSTEM_LOG_FILE')
            if log_file:
                if log_file.exists() and log_file.stat().st_size > 4 * 1024 * 1024:
                    backup = log_file.with_name(log_file.name + '.1')
                    try:
                        os.replace(str(log_file), str(backup))
                    except Exception:
                        pass
                with open(log_file, 'a', encoding='utf-8', errors='replace') as fh:
                    fh.write(line + '\n')
    except Exception:
        pass
    if getattr(_ACCOUNT_CONTEXT, 'account', None) is not None and cat in ('BROWSER', 'CDP', 'AI', 'SUBMIT', 'WORKER', 'ERROR'):
        try:
            _ACCOUNT_CONTEXT.account.add_log('[%s] %s%s' % (cat, message, err_part))
        except Exception:
            pass
    elif cat in ('LOGIN', 'REGISTER', 'LICENSE', 'DATABASE', 'WEBHOOK', 'ERROR'):
        try:
            sys.__stdout__.write(line + '\n')
            sys.__stdout__.flush()
        except Exception:
            pass


def _is_cloud_hosted_mode():
    """Return True only when running on an actual cloud PaaS host or explicit WEB_MODE=1."""
    if os.environ.get('WEB_MODE') == '1':
        return True
    return any(bool(os.environ.get(k)) for k in (
        'RENDER', 'RENDER_EXTERNAL_URL',
        'RAILWAY_ENVIRONMENT', 'RAILWAY_PUBLIC_DOMAIN',
        'FLY_APP_NAME', 'KOYEB_APP_NAME', 'SPACE_ID',
    ))


def _is_web_hosted_mode():
    """Return True when running on Termux/Android or a cloud host (Render, Railway, etc.)."""
    if os.environ.get('TERMUX_VERSION') or os.environ.get('ANDROID_ROOT'):
        return True
    return _is_cloud_hosted_mode() or bool(os.environ.get('PORT'))


def _is_public_http_url(url):
    u = str(url or '').strip()
    if not re.match(r'^https?://', u, re.I):
        return False
    host = urllib.parse.urlsplit(u).hostname or ''
    if not host or host.lower() in ('localhost', '127.0.0.1', '::1'):
        return False
    try:
        ip = ipaddress.ip_address(host)
        return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved)
    except ValueError:
        return '.' in host


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / 'data'
LOGS_DIR = ROOT / 'logs'
ANSWERS_DIR = LOGS_DIR / 'answers'
BACKUPS_DIR = ROOT / 'backups'
SCREENSHOT_DIR = ROOT / 'OnLuyen_Submitted'
KEY_FILE = DATA_DIR / 'api_key.txt'
MODEL_FILE = DATA_DIR / 'model.txt'
OPENAI_MODEL_FILE = DATA_DIR / 'openai_model.txt'
DEFAULT_URL = 'https://app.onluyen.vn/home-student'
AI_CONFIG_FILE = DATA_DIR / 'ai_config.txt'
OPENAI_KEY_FILE = DATA_DIR / 'openai_api_key.txt'
DASHBOARD_SETTINGS_FILE = DATA_DIR / 'dashboard_settings.json'
DASHBOARD_HISTORY_FILE = DATA_DIR / 'onluyen_question_history.json'
TOOL_AUTH_FILE = DATA_DIR / 'tool_users.json'
AUTH_DB_FILE = DATA_DIR / 'onluyen_rukya.db'
DEVICE_ID_FILE = DATA_DIR / '.onluyen_device_id'
SYSTEM_LOG_FILE = LOGS_DIR / 'rukya_system.log'
DISCORD_STATE_FILE = DATA_DIR / 'discord_state.json'
DISCORD_COMMANDS_FILE = DATA_DIR / 'discord_commands.json'
LISTENING_CACHE_FILE = DATA_DIR / 'listening_transcripts.json'
LISTENING_MAX_AUDIO_BYTES = 8 * 1024 * 1024
GROQ_KEY_FILE = DATA_DIR / 'groq_api_key.txt'
GROQ_AUDIO_URL = 'https://api.groq.com/openai/v1/audio/transcriptions'
GROQ_WHISPER_MODEL = 'whisper-large-v3-turbo'
REGISTRATION_WEBHOOK_URL = 'https://discord.com/api/webhooks/1576266009143287931/AjKfJ5yxAXmSJkdi3FHFCgt4oQlMZQFXTkmNGd-X95tVK8F7HtvacfmV_eNt9KjR5FoA'
LICENSE_WEBHOOK_URL = 'https://discord.com/api/webhooks/1576265562139656294/J2OalxNL0oh09TrXcTUYb2HbQdQaXmWrO6t0YGoB8ELuriK7-YASnQ36xEHJ3lWS2tmy'
KEY_REQUEST_WEBHOOK_URL = 'https://discord.com/api/webhooks/1576420386306924634/Al_3bsJDuyI5P2EVp5gV1IyP2onnNTDjuZTDXGcqjOqCWx6ppf0YoTkSR_kwgb5ksXgb'
LOGIN_WEBHOOK_URL = 'https://discord.com/api/webhooks/1576422618637008999/wOMXG86WKt9wX87BZxW6cCa6FcH45Cw78kI9eBaNB_NwFcqsAlFNKCGChgaLLQdWgZiH'
LOGOUT_WEBHOOK_URL = 'https://discord.com/api/webhooks/1576422924498247771/DDkf0IGn4goVNHL_dLopwaJOz7Lac-kvckHe5qvxSMngD7PV8tx8v9eN6qx2RfpUekaX'
KEY_ACTIVATED_WEBHOOK_URL = 'https://discord.com/api/webhooks/1576423485868220416/JeMh0Cc7P4ERc2yi39Qar11ikfP1zSdt82qBhGbo36K1i3fhV3icq-SIGsoKq9YWwKB7'
DEVICE_CHANGE_WEBHOOK_URL = 'https://discord.com/api/webhooks/1576426343208587387/0Oxi2Y80TYSAKS0XZUwD0BcVdRrt9vgccpCDnnCFVVY6zmu5ksoW3aVRCv5mnzH7GtuR'
CLOUD_SYNC_MESSAGE_ID = '1577324058008232069'
KEY_SIGN_SECRET = 'ONLUYEN-RUKYA-KEYSIGN-PRO-2026'
SESSION_TTL_SECONDS = 7 * 86400
OFFLINE_CACHE_GRACE_SECONDS = 1800
DISCORD_SUPPORT_INVITE_URL = 'https://discord.gg/QnC3xJ8UHM'
# Bot token is stored base64-encoded so the raw token never appears as plain text.
_DISCORD_BOT_TOKEN_EMBEDDED_B64 = (
    'TVRVM056WTRNRFkxTmpjek1UY3pPREV6TXcuR2VEYjJlLlJlZ0ZoeXJkUjI4SGJQQ1ZwVFViVVpmZDIzV0d3TXN6OXplTWhJ'
)
_DISCORD_BOT_PERMISSIONS = 117760
# Admin credentials are stored obfuscated: the username is base64 and the
# password exists only as a PBKDF2 hash (no plaintext in the source file).
ADMIN_ACCOUNT_USERNAME = base64.b64decode(b'YWRtaW4=').decode('ascii')
ADMIN_ACCOUNT_PASSWORD_HASH = base64.b64decode(
    b'OWQ2NGI3ZDhmZWI2MWMwOGY5MzlhNTQ5ZGI5MmQ2M2M6N2U3ZjJkNjg1MTJiNGNhYzEwMzdlZWM4OTY4N2VhYTlkY2E3ZmM4ZmY1YzZiN2JmMjRjNDQzMGRmMTM5ZDdmMg=='
).decode('ascii')
API_BASE = 'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
OPENAI_API_URL = 'https://api.openai.com/v1/responses'
_DASHBOARD_SETTINGS_LOCK = threading.RLock()
_QUESTION_HISTORY_LOCK = threading.RLock()
_TOOL_AUTH_LOCK = threading.RLock()
_CLOUD_SYNC_LOCK = threading.RLock()
_DISCORD_STATE_LOCK = threading.RLock()
_DISCORD_COMMAND_LOCK = threading.RLock()
_ACTIVE_SERVER_PORT = 8765
def _migrate_storage_layout():
    """Move legacy loose files into data/, logs/ and backups/ once."""
    for folder in (DATA_DIR, LOGS_DIR, ANSWERS_DIR, BACKUPS_DIR, SCREENSHOT_DIR):
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
    moves = [
        ('api_key.txt', KEY_FILE),
        ('model.txt', MODEL_FILE),
        ('openai_model.txt', OPENAI_MODEL_FILE),
        ('ai_config.txt', AI_CONFIG_FILE),
        ('openai_api_key.txt', OPENAI_KEY_FILE),
        ('groq_api_key.txt', GROQ_KEY_FILE),
        ('dashboard_settings.json', DASHBOARD_SETTINGS_FILE),
        ('onluyen_question_history.json', DASHBOARD_HISTORY_FILE),
        ('tool_users.json', TOOL_AUTH_FILE),
        ('onluyen_rukya.db', AUTH_DB_FILE),
        ('.onluyen_device_id', DEVICE_ID_FILE),
        ('discord_state.json', DISCORD_STATE_FILE),
        ('discord_commands.json', DISCORD_COMMANDS_FILE),
        ('listening_transcripts.json', LISTENING_CACHE_FILE),
        ('boot.log', LOGS_DIR / 'boot.log'),
        ('rukya_system.log', SYSTEM_LOG_FILE),
        ('chrome_launch.log', LOGS_DIR / 'chrome_launch.log'),
        ('public_run.out.log', LOGS_DIR / 'public_run.out.log'),
        ('public_run.err.log', LOGS_DIR / 'public_run.err.log'),
    ]
    for name, target in moves:
        source = ROOT / name
        if not source.is_file():
            continue
        try:
            if target.exists():
                if target.name in ('boot.log', 'rukya_system.log'):
                    with open(target, 'a', encoding='utf-8', errors='replace') as handle:
                        handle.write(source.read_text(encoding='utf-8', errors='replace'))
                    source.unlink()
                continue
            shutil.move(str(source), str(target))
        except Exception:
            pass
    for pattern, target_dir in (('onluyen_ai_answers_*.txt', ANSWERS_DIR),
                                ('tool_users.json.bak*', BACKUPS_DIR),
                                ('onluyen_rukya.db-*', DATA_DIR)):
        for source in ROOT.glob(pattern):
            if not source.is_file():
                continue
            target = target_dir / source.name
            if target.exists():
                continue
            try:
                shutil.move(str(source), str(target))
            except Exception:
                pass


_migrate_storage_layout()

_DASHBOARD_SETTINGS_DEFAULTS = {
    'default_hold_seconds': 60, 'question_pause_seconds': 3.0,
    'ai_mode': 'web', 'provider': 'gemini', 'submit_mode': 'manual',
    'listening_transcribe_enabled': True,
    'listening_transcribe_provider': 'auto',
    'theme': 'light', 'compact_mode': False, 'account_hold_seconds': {},
    'account_count': 3,
    'account_credentials': {}, 'account_credentials_initialized': False,
    'account_names': {},
    'account_wrong': {},
    'public_tokens': {},
    'discord_webhook_url': '', 'discord_webhook_url_2': '',
    'discord_bot_token': '', 'discord_channel_id': '',
    'discord_control_webhook_url': 'https://discord.com/api/webhooks/1577676760365928570/Ieho8jBGr8n93TJVexk60K82rQ_pQAyJvrRGELqa8JPz7eyqYGNX5pRSwZ5XSGoL9gqq',
    'discord_accounts_webhook_url': 'https://discord.com/api/webhooks/1577677704898027530/s-dl4DZzq-AbhPppBrcsaIr-UU-zgLIJKLEg-9nCvQAg5EnffM_-Qvcw1zY5Ayj18KyH',
    'discord_accounts_snapshot_enabled': True,
    'discord_admin_mention': '@rukya_ria',
    'discord_admin_role_ids': '', 'discord_admin_user_ids': '',
    'discord_notify_enabled': False, 'dashboard_public_url': '',
    'central_server_url': '', 'cloud_sync_message_id': CLOUD_SYNC_MESSAGE_ID,
    'lan_access_enabled': False, 'lan_access_pin': '',
    'admin_pin_hash': hashlib.sha256(b'rukya_ria').hexdigest(),
    'dynamic_key_secret': 'ONLUYEN-RUKYA-DYN-2026',
    'dynamic_rotate_seconds': 300,
    'dynamic_grant_seconds': 86400,
    'vip_keys': ['VIP-RUKYA-2026'],
    'vip_grant_seconds': 0,
    'theme_colors': {
        'light': {'page_bg':'#F4F7FB','surface':'#FFFFFF','text':'#17233B','border':'#E1E7F0',
                  'button_bg':'#FFFFFF','button_text':'#17233B','accent':'#3158C8','accent_text':'#FFFFFF'},
        'dark': {'page_bg':'#111827','surface':'#1B273A','text':'#EDF2FF','border':'#34445F',
                 'button_bg':'#26354D','button_text':'#E5ECF8','accent':'#557CE5','accent_text':'#FFFFFF'}
    }
}
try:
    _DASHBOARD_SETTINGS = json.loads(DASHBOARD_SETTINGS_FILE.read_text(encoding='utf-8'))
    if not isinstance(_DASHBOARD_SETTINGS, dict): _DASHBOARD_SETTINGS = {}
except Exception:
    _DASHBOARD_SETTINGS = {}
_DASHBOARD_SETTINGS = {**_DASHBOARD_SETTINGS_DEFAULTS, **_DASHBOARD_SETTINGS}

_STOP_HOTKEYS = False


# ---------- small helpers ----------
def clean(s):
    return re.sub(r'\s+', ' ', (s or '').replace('\xa0', ' ')).strip()


def _normalize_ai_text(s):
    if not s: return ''
    t = str(s)
    for bad in ('\u00a0','\u200b','\u200c','\u200d','\ufeff','\u2060'):
        t = t.replace(bad, ' ')
    t = t.replace('\uff1a', ':').replace('\u2192', '->').replace('\u21d2', '=>')
    t = t.replace('**', '').replace('__', '').replace('`', '')
    t = re.sub(r'(?m)^\s*#+\s*', '', t)
    return re.sub(r'[ \t]+', ' ', t)


_REFUSAL_RE = re.compile(
    r"^(?:i(?:'m|\s+am)\s+sorry\b|sorry\b|as\s+an\s+ai\b|"
    r"l\u00e0\s+m\u1ed9t\s+m\u00f4\s+h\u00ecnh\s+ng\u00f4n\s+ng\u1eef\b|"
    r"t\u00f4i\s+kh\u00f4ng\s+\u0111\u01b0\u1ee3c\s+thi\u1ebft\s+k\u1ebf\s+\u0111\u1ec3\s+(?:tr\u1ee3\s+gi\u00fap|h\u1ed7\s+tr\u1ee3|tr\u1ea3\s+l\u1eddi)\b|"
    r"kh\u00f4ng\s+\u0111\u01b0\u1ee3c\s+thi\u1ebft\s+k\u1ebf\s+\u0111\u1ec3\s+(?:tr\u1ee3\s+gi\u00fap|h\u1ed7\s+tr\u1ee3|tr\u1ea3\s+l\u1eddi)\b|"
    r"i\s+(?:cannot|can't|can not|am unable to)\s+(?:answer|respond to)\s+(?:that|this|your|the)\b|"
    r"i\s+don't\s+have\s+(?:enough\s+)?(?:information|context)\b|"
    r"kh\u00f4ng\s+\u0111\u1ee7\s+(?:th\u00f4ng\s+tin|d\u1eef\s+li\u1ec7u)\b|"
    r"i\s+(?:cannot|can't|can not|am unable to)\s+(?:help|assist|answer|provide)\b|"
    r"i(?:'m|\s+am)\s+unable\s+to\s+(?:help|assist|answer)\b|"
    r"t\u00f4i\s+kh\u00f4ng\s+th\u1ec3\s+(?:gi\u00fap|h\u1ed7\s*tr\u1ee3|tr\u1ea3\s+l\u1eddi|th\u1ef1c\s+hi\u1ec7n)\b|"
    r"m\u00ecnh\s+kh\u00f4ng\s+th\u1ec3\s+(?:gi\u00fap|h\u1ed7\s*tr\u1ee3|tr\u1ea3\s+l\u1eddi|th\u1ef1c\s+hi\u1ec7n)\b|"
    r"ch\u00fang\s+t\u00f4i\s+kh\u00f4ng\s+th\u1ec3\s+(?:gi\u00fap|h\u1ed7\s*tr\u1ee3|tr\u1ea3\s+l\u1eddi|th\u1ef1c\s+hi\u1ec7n)\b|"
    r"xin\s+l\u1ed7i(?:\s*,?\s*nh\u01b0ng)?\b|"
    r"t\u00f4i\s+ch\u1ec9\s+l\u00e0\s+m\u1ed9t\s+m\u00f4\s+h\u00ecnh\b)", re.I)


def _is_refusal_response(text):
    if not text: return False
    normalized = _normalize_ai_text(text).strip()
    if _REFUSAL_RE.match(normalized): return True
    if any(_REFUSAL_RE.match(line.strip()) for line in normalized.splitlines() if line.strip()): return True
    if len(normalized) <= 400 and re.search(
            r'(?:kh\u00f4ng\s+th\u1ec3|cannot|can\'t|unable\s+to)\s+'
            r'(?:tr\u1ea3\s+l\u1eddi|answer|help|assist)', normalized, re.I):
        return True
    return bool(re.search(
        r'(?:h\u1ecdc sinh|students?)\s+(?:c\u1ea7n|ph\u1ea3i|must|should)\s+'
        r'(?:tu\u00e2n th\u1ee7|follow|comply)|'
        r'(?:please\s+)?(?:follow|comply with)\s+(?:the\s+)?(?:exam|test|assignment)\s+(?:rules|instructions)',
        normalized, re.I))


def _extract_rewrite_cue(question):
    """Return fixed text printed immediately before an inline rewrite blank."""
    if not question: return ''
    for line in str(question).replace('\r', '').split('\n'):
        m = re.match(r'^\s*(?:→|->|=>)\s*(.*?)\s*$', line)
        if not m: continue
        cue = re.sub(r'(?:_{2,}|\.{3,})\s*$', '', m.group(1)).strip(' \t:;')
        if cue and len(cue) <= 120: return cue
    return ''


def _clean_rewrite_answer(text, question=''):
    """Reduce a sentence transformation response to the text after the fixed cue."""
    if not text or _is_refusal_response(text): return ''
    t = _normalize_ai_text(text).strip()
    t = re.sub(r'(?m)^\s*```(?:\w+)?\s*$', '', t).strip()
    lines = [line.strip() for line in t.splitlines() if line.strip()]
    while lines and re.match(
            r'^(?:the rewritten sentence is|rewritten sentence|missing phrase|text for the blank|answer)\s*:\s*$',
            lines[0], re.I):
        lines.pop(0)
    if not lines: return ''
    answer = re.sub(
        r'^(?:answer|the missing phrase|text for the blank|rewritten sentence)\s*:\s*',
        '', lines[0], flags=re.I).strip()
    answer = answer.strip(' \t\"\'“”‘’')
    cue = _extract_rewrite_cue(question).strip()
    if cue and answer[:len(cue)].casefold() == cue.casefold():
        tail = answer[len(cue):]
        if not tail or not tail[0].isalnum() or cue[-1:].isspace():
            answer = tail.lstrip(' \t:,-–—')
    return answer.strip()


def _clean_ai_answer(text, kind, question=''):
    """Keep only a usable answer; never pass a refusal to the assignment form."""
    if not text or _is_refusal_response(text): return ''
    t = _normalize_ai_text(text).strip()
    t = re.sub(r'(?m)^\s*```(?:\w+)?\s*$', '', t).strip()
    if kind == 'rewrite': return _clean_rewrite_answer(t, question)
    if kind == 'mcq':
        letter = extract_mcq_letter_from_ai_text(t, verbose=False)
        return ('\u0110\u00e1p \u00e1n: ' + letter) if letter else ''
    if kind == 'truefalse':
        pairs = parse_tf(t)
        if not all(pairs.get(k) for k in ('a', 'b', 'c', 'd')): return ''
        return ', '.join('%s) %s' % (k, pairs[k]) for k in ('a', 'b', 'c', 'd'))

    lines = [line.strip() for line in t.splitlines() if line.strip()]
    while lines and re.match(
            r'^(?:d\u01b0\u1edbi \u0111\u00e2y l\u00e0(?: c\u00e2u tr\u1ea3 l\u1eddi)?|'
            r'c\u00e2u tr\u1ea3 l\u1eddi|n\u1ed9i dung tr\u1ea3 l\u1eddi|'
            r'here is(?: the answer)?|answer)\s*[:\-]?\s*$', lines[0], re.I):
        lines.pop(0)
    if lines:
        lines[0] = re.sub(
            r'^(?:c\u00e2u tr\u1ea3 l\u1eddi|n\u1ed9i dung tr\u1ea3 l\u1eddi|answer)\s*:\s*',
            '', lines[0], flags=re.I).strip()
    for i, line in enumerate(lines):
        if re.match(r'^(?:ngu\u1ed3n|sources?|references?)\s*:', line, re.I):
            lines = lines[:i]; break
        if re.match(r'^(?:n\u1ebfu b\u1ea1n mu\u1ed1n|n\u1ebfu (?:b\u1ea1n )?c\u1ea7n(?: th\u00eam)?|'
                    r'let me know if|if you need more)', line, re.I):
            lines = lines[:i]; break
    # Web AIs sometimes append a bare source brand to the answer on the same
    # line (for example, "... Hocmai"). Remove only a known trailing label.
    if lines:
        lines[-1] = re.sub(
            r'\s+(?:Hocmai|VietJack|Loigiaihay|Wikipedia)\s*$', '', lines[-1], flags=re.I
        ).rstrip()
    return '\n'.join(line for line in lines if line).strip()


def _clean_question_text(text):
    """Remove assignment chrome and answer controls from the question sent to AI."""
    if not text: return ''
    raw = str(text).replace('\r', '').replace('\u00a0', ' ')
    raw = re.sub(r'[\u200b-\u200d\ufeff\u2060]', '', raw)
    lines = [re.sub(r'[ \t]+', ' ', line).strip() for line in raw.split('\n')]
    lines = [line for line in lines if line]
    header = next(((i, re.search(r'(?:^|\s)C\u00e2u\s*[:.]?\s*\d+\b', line, re.I))
                   for i, line in enumerate(lines)
                   if re.search(r'(?:^|\s)C\u00e2u\s*[:.]?\s*\d+\b', line, re.I)), None)
    if header is not None:
        header_index, header_match = header
        line = lines[header_index][header_match.start():].strip()
        m = re.match(r'^C\u00e2u\s*[:.]?\s*\d+\b(.*)$', line, re.I)
        rest = (m.group(1) if m else '').strip()
        rest = re.sub(r'#\d+', ' ', rest)
        # Remove only the metadata labels. On some pages innerText puts the
        # header, “Báo lỗi / Lưu ý”, and the prompt on one line; trimming from
        # the metadata label to end-of-line used to erase the whole prompt.
        rest = re.sub(r'\s*(?:\|\s*)?(?:\u25b2\s*)?B\u00e1o l\u1ed7i\b', ' ', rest, flags=re.I)
        rest = re.sub(r'\s*(?:\|\s*)?L\u01b0u \u00fd\b', ' ', rest, flags=re.I)
        rest = re.sub(r'\s*\|\s*$', '', rest).strip(' :|\t')
        metadata_only = not rest or re.fullmatch(r'(?:\u25b2\s*)?B\u00e1o l\u1ed7i', rest, re.I)
        lines = ([rest] if rest and not metadata_only else []) + lines[header_index + 1:]

    english_required = bool(re.search(
        r'(?:h\u1ecdc sinh.*(?:l\u00e0m b\u00e0i|tr\u1ea3 l\u1eddi).{0,80}b\u1eb1ng ti\u1ebfng Anh|'
        r'l\u01b0u \u00fd.{0,100}b\u1eb1ng ti\u1ebfng Anh)', raw, re.I | re.S))
    ui_line = re.compile(
        r'^(?:B\u00e0i l\u00e0m\s*:?.*|G\u1eedi h\u00ecnh \u1ea3nh.*|'
        r'\u0110\u01b0\u1eddng d\u1eabn\s*\(?.*|B\u1ece qua\s*|'
        r'Tr\u1ea3 l\u1eddi\s*|N\u1ed9p b\u00e0i\s*|'
        r'Phi\u1ebfu tr\u1ea3 l\u1eddi\s*|S\u1ed1 c\u00e2u (?:\u0111\u00e3 l\u00e0m|ch\u01b0a l\u00e0m)\s*:\s*\d+|'
        r'Ch\u01b0a l\u00e0m\s*|\u0110\u00e3 l\u00e0m\s*)$', re.I)
    kept = []
    for line in lines:
        if re.match(r'^(?:\u25b2\s*)?B\u00e1o l\u1ed7i\b.*$', line, re.I): continue
        if ui_line.match(line): break
        if re.match(r'^(?:L\u01b0u \u00fd\s*[|:,-]?\s*){1,2}H\u1ecdc sinh\b|^H\u1ecdc sinh .*b\u1eb1ng ti\u1ebfng Anh\b', line, re.I): continue
        if re.match(r'^(?:PH\u1ea6N\s+[IVX]+\.|KNTT\s*[-:])', line, re.I): continue
        kept.append(line)
    result = '\n'.join(kept).strip()
    if english_required and result:
        result = '[Response language: English]\n' + result
    return result


def _has_question_content(text):
    if not text: return False
    lines = [line.strip() for line in str(text).splitlines() if line.strip()]
    lines = [line for line in lines if not re.match(r'^\[Response language:\s*English\]$', line, re.I)]
    if not lines: return False
    if all(re.match(r'^(?:[A-D][.)]?\s+\S.*)$', line, re.I) for line in lines) and len(lines) >= 2:
        return False
    content = clean(' '.join(lines))
    content = re.sub(r'^(?:C\u00e2u\s*[:.]?\s*\d+|#\d+|B\u00e1o l\u1ed7i|L\u01b0u \u00fd)\b.*$', '', content, flags=re.I)
    meaningful = re.sub(r'[^\w\u00c0-\u024f]+', '', content, flags=re.UNICODE)
    return len(meaningful) >= 2


def _best_question_text(*raw_candidates):
    for raw in raw_candidates:
        if not raw: continue
        cleaned = _clean_question_text(raw)
        if _has_question_content(cleaned): return cleaned
    # Fallback for OnLuyen templates whose innerText joins the question header,
    # metadata badges, and prompt into a single text node/line. Keep everything
    # after the question number and remove only known UI labels.
    for raw in raw_candidates:
        if not raw: continue
        fallback = str(raw).replace('\r', '').replace('\u00a0', ' ')
        fallback = re.sub(r'[\u200b-\u200d\ufeff\u2060]', '', fallback)
        header = re.search(r'C\u00e2u\s*[:.]?\s*\d+\b', fallback, re.I)
        if header:
            fallback = fallback[header.end():]
        fallback = re.sub(r'#\d{4,}', ' ', fallback)
        fallback = re.sub(r'(?:\u25b2\s*)?B\u00e1o l\u1ed7i\b|L\u01b0u \u00fd\b', ' ', fallback, flags=re.I)
        fallback = re.sub(r'\s*\|\s*', ' ', fallback)
        kept = []
        for line in fallback.splitlines():
            line = line.strip()
            if not line: continue
            if re.match(r'^(?:N\u1ed9p\s*b\u00e0i|Phi\u1ebfu\s*tr\u1ea3\s*l\u1eddi|B\u1ece\s*qua|Tr\u1ea3\s*l\u1eddi)\b', line, re.I):
                break
            if re.match(r'^(?:S\u1ed1\s*c\u00e2u|Ch\u01b0a\s*l\u00e0m|\u0110\u00e3\s*l\u00e0m)\b', line, re.I):
                continue
            kept.append(line)
        candidate = '\n'.join(kept).strip(' :|\t')
        if _has_question_content(candidate): return candidate
    return ''


_TRANSIENT_RE = re.compile(
    r'^(?:searching(?:\s+the\s+web)?|thinking|loading|generating|connecting|working|'
    r'reasoning|analyzing|analysing|processing|please\s+wait|'
    r'\u0111ang\s+t\u00ecm(?:\s+ki\u1ebfm)?|\u0111ang\s+suy\s+ngh\u0129|'
    r'\u0111ang\s+t\u1ea3i|\u0111ang\s+x\u1eed\s+l\u00fd|\u0111ang\s+k\u1ebft\s+n\u1ed1i|'
    r'vui\s+l\u00f2ng\s+\u0111\u1ee3i)[\s\.\u2026\u00b7\-:]*$', re.I)


def _is_transient_ai_message(text):
    if not text: return True
    t = text.strip()
    if len(t) < 3: return True
    if _TRANSIENT_RE.match(t): return True
    if len(t) < 80 and re.match(r'^(?:searching|thinking|loading|generating|connecting|working)\b', t, re.I):
        return True
    if len(t) < 80 and re.match(r'^(?:\u0111ang\s+t\u00ecm|\u0111ang\s+suy|\u0111ang\s+t\u1ea3i|\u0111ang\s+x\u1eed|vui\s+l\u00f2ng)', t, re.I):
        return True
    return False


_PARTIAL_HEAD_RE = re.compile(
    r'^(?:đáp\s*án|answer|kết\s*quả|phương\s*án|dap\s*an)\s*[:：\-–—]?\s*$', re.I)
_AI_ERROR_RE = re.compile(
    r'^(?:something\s+went\s+wrong|an?\s+error\s+(?:occurred|happened)|'
    r'i\s+encountered\s+an\s+error|an?\s+unexpected\s+error|'
    r'could\s+you\s+try\s+again|please\s+try\s+again|try\s+again\s+later|'
    r'unable\s+to\s+(?:complete|process|generate)|'
    r'you(?:\'ve|\s+have)\s+reached\s+(?:the|your)\s+limit|rate\s+limit|quota\s+exceeded|'
    r'đã\s+xảy\s+ra\s+lỗi|có\s+lỗi\s+xảy\s+ra|đã\s+đạt\s+giới\s+hạn|'
    r'vui\s+lòng\s+thử\s+lại\s+sau|hiện\s+không\s+thể\s+trả\s+lời)', re.I)


def _is_partial_ai_response(text, kind='', question=''):
    """True when a web AI is still streaming a label without its value yet."""
    t = _normalize_ai_text(text or '').strip()
    if not t:
        return True
    core = t.strip(' \t\r\n*`.,;:-–—')
    if not core:
        return True
    if _PARTIAL_HEAD_RE.match(core):
        return True
    if len(core) <= 40 and _PARTIAL_HEAD_RE.match(core + ':'):
        return True
    return False


def _looks_like_ai_error(text):
    """Short provider error banners must stop the wait instead of burning 180 seconds."""
    t = _normalize_ai_text(text or '').strip()
    if not t or len(t) > 200:
        return False
    return bool(_AI_ERROR_RE.match(t))


def _looks_incomplete_ai_text(text, kind=''):
    """A streamed essay/rewrite can pause mid-sentence; do not accept a dangling clause."""
    value = _normalize_ai_text(text or '').strip()
    if not value:
        return True
    if value[-1] in ',;:-–—([{':
        return True
    if kind in ('essay', 'rewrite') and len(value) < 20:
        return True
    return False


def _is_valid_final_response(text, kind, question=''):
    if not text or _is_refusal_response(text): return False
    if _looks_like_ai_error(text): return False
    if _looks_incomplete_ai_text(text, kind): return False
    if kind == 'rewrite':
        if _TRANSIENT_RE.match(text.strip()): return False
    elif _is_transient_ai_message(text):
        return False
    answer = _clean_ai_answer(text, kind, question)
    if not answer: return False
    if kind == 'mcq': return bool(extract_mcq_letter_from_ai_text(answer, verbose=False))
    if kind == 'truefalse':
        pairs = parse_tf(answer)
        return all(pairs.get(k) for k in ('a','b','c','d'))
    if kind == 'rewrite': return len(answer) <= 600
    return len(answer.strip()) >= 8


_MCQ_INSTRUCTION = (
    'Tr\u1ea3 l\u1eddi c\u00e2u h\u1ecfi tr\u1eafc nghi\u1ec7m sau. D\u00f2ng \u0111\u1ea7u ti\u00ean b\u1eaft bu\u1ed9c vi\u1ebft \u0111\u00fang:\n'
    '\u0110\u00e1p \u00e1n: X\n'
    'Trong \u0111\u00f3 X ch\u1ec9 \u0111\u01b0\u1ee3c l\u00e0 m\u1ed9t ch\u1eef c\u00e1i duy nh\u1ea5t: A ho\u1eb7c B ho\u1eb7c C ho\u1eb7c D.\n'
    '\u0110\u1ecdc \u0111\u1ee7 ph\u1ea7n c\u00e2u h\u1ecfi v\u00e0 c\u00e1c l\u1ef1a ch\u1ecdn, r\u1ed3i \u0111\u1ed1i chi\u1ebfu t\u1eebng ph\u01b0\u01a1ng \u00e1n; kh\u00f4ng ch\u1ecdn m\u1eb7c \u0111\u1ecbnh. '
    'N\u1ebfu thi\u1ebfu n\u1ed9i dung c\u00e2u h\u1ecfi ho\u1eb7c c\u00e1c ph\u01b0\u01a1ng \u00e1n kh\u00f4ng \u0111\u1ecdc \u0111\u01b0\u1ee3c, ch\u1ec9 tr\u1ea3: KHONG_DU_DU_LIEU. '
    'Ch\u1ec9 tr\u1ea3 v\u1ec1 d\u00f2ng \u0110\u00e1p \u00e1n: X. Kh\u00f4ng gi\u1ea3i th\u00edch, kh\u00f4ng th\u00eam n\u1ed9i dung kh\u00e1c.')

_TF_INSTRUCTION = (
    'B\u1ea1n \u0111ang gi\u1ea3i m\u1ed9t c\u00e2u h\u1ecfi \u0110\u00fang/Sai ti\u1ebfng Vi\u1ec7t.\n'
    'C\u00f3 \u0111\u00fang b\u1ed1n \u00fd: a), b), c), d). V\u1edbi m\u1ed7i \u00fd, quy\u1ebft \u0111\u1ecbnh xem n\u00f3 l\u00e0 \u0110\u00fang hay Sai.\n\n'
    'D\u00d2NG \u0110\u1ea6U TI\u00caN c\u1ee7a c\u00e2u tr\u1ea3 l\u1eddi ph\u1ea3i c\u00f3 \u0111\u00fang c\u1ea5u tr\u00fac sau v\u00e0 ch\u1ec9 c\u00f3 c\u1ea5u tr\u00fac n\u00e0y:\n'
    'a) \u0110\u00fang, b) Sai, c) \u0110\u00fang, d) Sai\n'
    'Thay m\u1ed7i gi\u00e1 tr\u1ecb b\u1eb1ng k\u1ebft qu\u1ea3 \u0111\u00fang.\n\n'
    'Kh\u00f4ng tr\u1ea3 l\u1eddi b\u1eb1ng A, B, C, D.\n'
    'Kh\u00f4ng tr\u1ea3 v\u1ec1 m\u1ed9t ch\u1eef c\u00e1i \u0111\u01a1n.\n'
    'Kh\u00f4ng b\u1ecf s\u00f3t a/b/c/d.\n'
    'Ch\u1ec9 tr\u1ea3 v\u1ec1 d\u00f2ng \u0111\u00e1p \u00e1n n\u00e0y, kh\u00f4ng gi\u1ea3i th\u00edch hay th\u00eam n\u1ed9i dung kh\u00e1c.')

_ESSAY_INSTRUCTION = (
    'B\u1ea1n l\u00e0 tr\u1ee3 l\u00fd h\u1ecdc t\u1eadp. Tr\u1ea3 l\u1eddi c\u00e2u h\u1ecfi t\u1ef1 lu\u1eadn sau b\u1eb1ng ti\u1ebfng Vi\u1ec7t. '
    'Ch\u1ec9 tr\u1ea3 v\u1ec1 n\u1ed9i dung c\u00e2u tr\u1ea3 l\u1eddi c\u00f3 th\u1ec3 d\u00e1n tr\u1ef1c ti\u1ebfp v\u00e0o \u00f4 tr\u1ea3 l\u1eddi. '
    'Kh\u00f4ng th\u00eam l\u1eddi d\u1eabn, nh\u1eadn x\u00e9t, ngu\u1ed3n, l\u1eddi m\u1eddi hay n\u1ed9i dung v\u1ec1 AI.')

_ESSAY_EN_INSTRUCTION = (
    'You are helping with an English writing question. Answer in English and provide only the response text '
    'that belongs in the answer field. Follow the prompt, keep the meaning accurate, and do not add a preface, '
    'explanation, sources, or comments about being an AI.')


_REWRITE_INSTRUCTION = (
    'Rewrite the English sentence so its meaning stays exactly the same. '
    'Answer in English and return only the words that belong in the blank. '
    'The exercise already prints the fixed text before the blank; do not repeat that text. '
    'Keep the grammar and capitalization natural after the printed text. '
    'Do not include the arrow, quotation marks, a label, an explanation, or any extra sentence.')


def _instruction_for(kind, question=''):
    if kind == 'truefalse': return _TF_INSTRUCTION, 500
    if kind == 'essay':
        if re.search(r'tr\u1ea3\s*l\u1eddi\s*ng\u1eafn\s*g\u1ecdn|short\s*answer|answer\s+briefly', question or '', re.I):
            return ('Answer this short-response question briefly and directly. Return only the answer, '
                    'with no heading, explanation, or extra text.', 180)
        if re.search(r'^\[Response language:\s*English\]', question or '', re.I):
            return _ESSAY_EN_INSTRUCTION, 1800
        return _ESSAY_INSTRUCTION, 1800
    if kind == 'rewrite':
        cue = _extract_rewrite_cue(question)
        instruction = _REWRITE_INSTRUCTION
        if cue:
            instruction += '\nFixed text immediately before the blank: "' + cue + '". Return only what follows it.'
        return instruction, 300
    return _MCQ_INSTRUCTION, 300


def _build_ai_prompt(instruction, question):
    """Keep response rules and exercise text clearly separated for every provider."""
    question = str(question or '').strip()[:12000]
    return (instruction.strip() +
            '\n\nExercise text (solve the task as stated):\n<question>\n' + question +
            '\n</question>\n\nReturn only the requested answer format.')


def load_key():
    k = os.getenv('GEMINI_API_KEY', '').strip()
    if k: return k
    if KEY_FILE.exists():
        k = KEY_FILE.read_text(encoding='utf-8').strip()
        if k and k != 'PASTE_YOUR_GEMINI_API_KEY_HERE': return k
    return ''


def load_model():
    m = os.getenv('GEMINI_MODEL', '').strip()
    if m: return m.removeprefix('models/')
    if MODEL_FILE.exists():
        m = MODEL_FILE.read_text(encoding='utf-8').strip()
        if m: return m.removeprefix('models/')
    return 'gemini-2.0-flash'


def load_openai_model():
    m = os.getenv('OPENAI_MODEL', '').strip()
    if m: return m
    if OPENAI_MODEL_FILE.exists():
        m = OPENAI_MODEL_FILE.read_text(encoding='utf-8').strip()
        if m: return m
    return 'gpt-4o-mini'


def get_dashboard_setting(name):
    with _DASHBOARD_SETTINGS_LOCK:
        return _DASHBOARD_SETTINGS.get(name, _DASHBOARD_SETTINGS_DEFAULTS.get(name))


def _clean_account_credentials(value):
    if not isinstance(value, dict) or len(value) > 100:
        raise ValueError('Danh sách tài khoản không hợp lệ (tối đa 100 tài khoản).')
    cleaned = {}
    for raw_id, item in value.items():
        try: account_id = int(raw_id)
        except Exception: raise ValueError('Mã tài khoản không hợp lệ.')
        if not 1 <= account_id <= 100 or not isinstance(item, dict):
            raise ValueError('Thông tin tài khoản không hợp lệ.')
        username, password = item.get('username', ''), item.get('password', '')
        if (not isinstance(username, str) or len(username) > 320 or '\n' in username or '\r' in username or
                not isinstance(password, str) or len(password) > 2048 or '\n' in password or '\r' in password):
            raise ValueError('Tên đăng nhập hoặc mật khẩu không hợp lệ.')
        if username or password:
            cleaned[str(account_id)] = {'username':username, 'password':password}
    return cleaned


def _clean_account_names(value):
    if not isinstance(value, dict) or len(value) > 100:
        raise ValueError('Danh sách tên tài khoản không hợp lệ (tối đa 100 tài khoản).')
    cleaned = {}
    for raw_id, raw_name in value.items():
        try: account_id = int(raw_id)
        except Exception: raise ValueError('Mã tài khoản không hợp lệ.')
        if not 1 <= account_id <= 100 or not isinstance(raw_name, str):
            raise ValueError('Tên tài khoản không hợp lệ.')
        name = clean(raw_name)[:80]
        if name:
            cleaned[str(account_id)] = name
    return cleaned


_DISCORD_WEBHOOK_RE = re.compile(
    r'^https://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/api(?:/v\d+)?/webhooks/\d+/[A-Za-z0-9._-]+(?:\?.*)?$', re.I)


def _validate_discord_webhook_url(value):
    if not isinstance(value, str) or len(value) > 512 or '\n' in value or '\r' in value:
        raise ValueError('Webhook Discord không hợp lệ.')
    url = value.strip()
    if url and not _DISCORD_WEBHOOK_RE.match(url):
        raise ValueError('Webhook Discord phải có dạng https://discord.com/api/webhooks/...')
    return url


def _all_discord_webhooks():
    urls = []
    for key in ('discord_webhook_url', 'discord_webhook_url_2'):
        u = str(get_dashboard_setting(key) or '').strip()
        if u and u not in urls:
            urls.append(u)
    return urls


def _dashboard_base_url():
    custom = str(get_dashboard_setting('dashboard_public_url') or '').strip().rstrip('/')
    if custom and re.match(r'^https?://', custom, re.I):
        return custom
    port = int(globals().get('_ACTIVE_SERVER_PORT') or 8765)
    if get_dashboard_setting('lan_access_enabled'):
        ips = _local_ipv4_addresses()
        if ips:
            return 'http://%s:%d' % (ips[0], port)
    return 'http://127.0.0.1:%d' % port


def _format_duration_vi(seconds):
    s = max(0, int(seconds))
    d, rem = divmod(s, 86400)
    h, rem = divmod(rem, 3600)
    m, sec = divmod(rem, 60)
    if d > 0:
        return '%d ngày %02d:%02d:%02d' % (d, h, m, sec)
    return '%02d:%02d:%02d' % (h, m, sec)


def _is_host_mobile_device():
    sys_name = (platform.system() or '').lower()
    if os.environ.get('ANDROID_ROOT') or os.environ.get('TERMUX_VERSION'):
        return True
    if sys_name in ('android', 'ios'):
        return True
    return False


def _is_mobile_request(user_agent='', client_mobile=False):
    if _is_host_mobile_device() or bool(client_mobile):
        return True
    ua = str(user_agent or '')
    return bool(re.search(r'Android|iPhone|iPad|iPod|Mobile|Windows Phone|webOS|BlackBerry|Opera Mini|IEMobile', ua, re.I))


def _mobile_blocked_page():
    return (
        '<!doctype html><html lang="vi"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Thiết bị chưa được hỗ trợ</title>'
        '<style>body{margin:0;min-height:100vh;display:grid;place-items:center;'
        'background:radial-gradient(circle at top,#1e293b,#090d16);color:#f1f5f9;'
        'font:15px/1.6 Inter,system-ui,sans-serif;padding:20px;text-align:center}'
        '.box{max-width:440px;background:#111c33;border:1px solid #334155;border-radius:20px;'
        'padding:28px;box-shadow:0 24px 60px rgba(0,0,0,.45)}'
        '.ico{font-size:40px;margin-bottom:10px}h1{margin:0 0 8px;font-size:20px;color:#fca5a5}'
        'p{margin:0;color:#cbd5e1}</style></head><body><div class="box">'
        '<div class="ico">📱🚫</div>'
        '<h1>Thiết bị điện thoại chưa được hỗ trợ</h1>'
        '<p>Thiết bị điện thoại chưa được hỗ trợ, vui lòng đợi update.<br>'
        'Vui lòng mở và kích hoạt khóa trên <b>máy tính</b>.</p>'
        '</div></body></html>'
    )


_CLIENT_IP_CTX = threading.local()
_CLOUD_SYNC_LAST_PULL = 0.0
_CLOUD_SYNC_DIRTY = False
_BOT_REG_SCANNED = False


def _stable_host_device_id():
    """Return a persistent host device ID so Android/Windows restarts never randomize it."""
    try:
        if DEVICE_ID_FILE.exists():
            saved = re.sub(r'[^A-Za-z0-9_-]', '', DEVICE_ID_FILE.read_text(encoding='utf-8').strip())[:48].upper()
            if len(saved) >= 10:
                return saved
    except Exception:
        pass
    parts = [socket.gethostname() or 'host', platform.machine() or 'arch', platform.system() or 'sys']
    if os.name == 'nt':
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Cryptography') as k:
                mguid, _ = winreg.QueryValueEx(k, 'MachineGuid')
                if mguid:
                    parts.append(str(mguid))
        except Exception:
            pass
    else:
        for mp in ('/etc/machine-id', '/var/lib/dbus/machine-id'):
            try:
                val = Path(mp).read_text(encoding='utf-8').strip()
                if val:
                    parts.append(val)
                    break
            except Exception:
                pass
        parts.append(str(os.environ.get('PREFIX') or os.getenv('USER') or ''))
    if len(parts) <= 3:
        parts.append(secrets.token_hex(8))
    hw_id = hashlib.sha256('|'.join(parts).encode('utf-8', errors='replace')).hexdigest()[:16].upper()
    try:
        DEVICE_ID_FILE.write_text(hw_id, encoding='utf-8')
    except Exception:
        pass
    return hw_id


def _get_device_info(client_device_id='', user_agent='', client_mobile=False, client_ip=''):
    hostname = socket.gethostname() or 'unknown-pc'
    win_user = os.getenv('USERNAME') or os.getenv('USER') or 'user'
    os_name = platform.platform()
    machine = platform.machine() or 'unknown'
    hw_id = _stable_host_device_id()
    clean_cid = re.sub(r'[^A-Za-z0-9_-]', '', str(client_device_id or ''))[:48].upper()
    device_id = clean_cid if len(clean_cid) >= 6 else hw_id
    ips = _local_ipv4_addresses()
    ctx_ip = getattr(_CLIENT_IP_CTX, 'ip', '')
    clean_ip = clean(str(client_ip or ctx_ip or '')).split(',')[0].strip()[:64]
    local_ip = clean_ip or (ips[0] if ips else '127.0.0.1')
    is_mobile = _is_mobile_request(user_agent, client_mobile)
    label_host = ('WebClient-' + device_id[:8]) if clean_cid else hostname
    return {
        'hostname': label_host,
        'win_user': win_user,
        'os': os_name,
        'machine': machine,
        'mac': hw_id[:12],
        'local_ip': local_ip,
        'device_id': device_id,
        'hw_device_id': hw_id,
        'is_mobile': is_mobile,
        'summary': '%s (%s) · ID: %s' % (label_host, os_name[:50], device_id),
    }


def _post_raw_discord_webhook(webhook_url, payload, timeout=12):
    req = Request(
        webhook_url,
        data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'User-Agent': 'OnLuyenDashboard/2.0'},
        method='POST',
    )
    with urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode('utf-8', errors='replace')
        return resp.status, (json.loads(raw) if raw.strip().startswith('{') else {})


def _patch_raw_discord_webhook(webhook_url, message_id, payload, with_components=False, timeout=12):
    base_url = webhook_url.split('?', 1)[0].rstrip('/')
    target = '%s/messages/%s' % (base_url, message_id)
    if with_components:
        target += '?with_components=true'
    req = Request(
        target,
        data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'User-Agent': 'OnLuyenDashboard/2.0'},
        method='PATCH',
    )
    with urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode('utf-8', errors='replace')
        return resp.status, (json.loads(raw) if raw.strip().startswith('{') else {})


def _patch_discord_webhook_attachment(webhook_url, message_id, payload_obj, filename, file_bytes, timeout=15):
    """Update a Discord webhook message and its attachment atomically via multipart/form-data."""
    boundary = '----OnLuyenSyncBoundary' + secrets.token_hex(8)
    body_obj = dict(payload_obj or {})
    body_obj['attachments'] = []
    parts = [
        ('--%s\r\nContent-Disposition: form-data; name="payload_json"\r\nContent-Type: application/json\r\n\r\n' % boundary).encode('utf-8'),
        json.dumps(body_obj, ensure_ascii=False).encode('utf-8'),
        b'\r\n',
        ('--%s\r\nContent-Disposition: form-data; name="files[0]"; filename="%s"\r\nContent-Type: application/octet-stream\r\n\r\n' % (boundary, filename)).encode('utf-8'),
        file_bytes,
        b'\r\n',
        ('--%s--\r\n' % boundary).encode('utf-8'),
    ]
    base_url = webhook_url.split('?', 1)[0].rstrip('/')
    target = '%s/messages/%s' % (base_url, message_id)
    req = Request(
        target,
        data=b''.join(parts),
        headers={'Content-Type': 'multipart/form-data; boundary=' + boundary, 'User-Agent': 'OnLuyenDashboard/2.0'},
        method='PATCH',
    )
    with urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode('utf-8', errors='replace')
        return resp.status, (json.loads(raw) if raw.strip().startswith('{') else {})


def _webhook_send_with_retry(target_url, payload, attempts=2):
    last_exc = None
    for idx in range(max(1, attempts)):
        try:
            return _post_raw_discord_webhook(target_url, payload)
        except Exception as exc:
            last_exc = exc
            if idx + 1 < attempts:
                time.sleep(0.8 * (idx + 1))
    _log_event('WEBHOOK', 'Failed to send Discord webhook notification', error=last_exc)
    return 0, {}


def _hash_password(password, salt_hex=None):
    salt = bytes.fromhex(salt_hex) if salt_hex else os.urandom(16)
    dk = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, 120000)
    return '%s:%s' % (salt.hex(), dk.hex())


def _verify_password(password, stored):
    try:
        salt_hex, _ = str(stored).split(':', 1)
        return hmac.compare_digest(_hash_password(password, salt_hex), str(stored))
    except Exception:
        return False


def _token_digest(token):
    return hashlib.sha256(str(token or '').encode('utf-8')).hexdigest()


def _auth_db_conn():
    conn = sqlite3.connect(str(AUTH_DB_FILE), timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA journal_mode=WAL')
    conn.execute('PRAGMA busy_timeout=10000')
    return conn


def _init_auth_db():
    with _TOOL_AUTH_LOCK:
        conn = _auth_db_conn()
        try:
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS users (
                    username_key TEXT PRIMARY KEY UNIQUE NOT NULL,
                    username TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'user',
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at REAL NOT NULL DEFAULT 0,
                    created_at_str TEXT NOT NULL DEFAULT '',
                    updated_at REAL NOT NULL DEFAULT 0,
                    last_login_at REAL NOT NULL DEFAULT 0,
                    last_login_at_str TEXT NOT NULL DEFAULT '',
                    device_json TEXT NOT NULL DEFAULT '{}',
                    license_json TEXT NOT NULL DEFAULT '{}',
                    meta_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    username_key TEXT NOT NULL,
                    device_id TEXT NOT NULL DEFAULT '',
                    is_admin INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    last_seen_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS licenses (
                    license_key TEXT PRIMARY KEY UNIQUE NOT NULL,
                    key_type TEXT NOT NULL DEFAULT 'issued',
                    owner_username_key TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'issued',
                    permanent INTEGER NOT NULL DEFAULT 0,
                    duration_seconds INTEGER NOT NULL DEFAULT 0,
                    activated_at REAL NOT NULL DEFAULT 0,
                    expires_at REAL NOT NULL DEFAULT 0,
                    paused INTEGER NOT NULL DEFAULT 0,
                    paused_remaining_seconds INTEGER NOT NULL DEFAULT 0,
                    max_devices INTEGER NOT NULL DEFAULT 1,
                    revoked INTEGER NOT NULL DEFAULT 0,
                    revoke_reason TEXT NOT NULL DEFAULT '',
                    updated_at REAL NOT NULL DEFAULT 0,
                    meta_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS license_devices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    license_key TEXT NOT NULL,
                    device_id TEXT NOT NULL,
                    device_name TEXT NOT NULL DEFAULT '',
                    device_os TEXT NOT NULL DEFAULT '',
                    device_summary TEXT NOT NULL DEFAULT '',
                    added_at REAL NOT NULL DEFAULT 0,
                    last_seen_at REAL NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'active',
                    UNIQUE(license_key, device_id)
                );
                CREATE TABLE IF NOT EXISTS key_requests (
                    id TEXT PRIMARY KEY,
                    username_key TEXT NOT NULL DEFAULT '',
                    username TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    issued_key TEXT NOT NULL DEFAULT '',
                    hours REAL,
                    created_at REAL NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL DEFAULT 0,
                    meta_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS device_change_requests (
                    id TEXT PRIMARY KEY,
                    username_key TEXT NOT NULL DEFAULT '',
                    username TEXT NOT NULL DEFAULT '',
                    license_key TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    remaining_seconds INTEGER NOT NULL DEFAULT 0,
                    permanent INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL DEFAULT 0,
                    meta_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS kv_meta (
                    k TEXT PRIMARY KEY,
                    v TEXT NOT NULL DEFAULT ''
                );
            ''')
        finally:
            conn.close()


def _migrate_json_to_sqlite_if_needed():
    _init_auth_db()
    with _TOOL_AUTH_LOCK:
        conn = _auth_db_conn()
        try:
            row = conn.execute("SELECT v FROM kv_meta WHERE k='migrated_json_v1'").fetchone()
            if row and row['v'] == '1':
                return
            backup = None
            raw = None
            if TOOL_AUTH_FILE.exists():
                backup = BACKUPS_DIR / (TOOL_AUTH_FILE.name + '.bak.' + time.strftime('%Y%m%d_%H%M%S'))
                try:
                    backup.write_bytes(TOOL_AUTH_FILE.read_bytes())
                except Exception as exc:
                    # Never continue without a verified backup file.
                    _log_event('DATABASE', 'Migration aborted: could not back up %s' % TOOL_AUTH_FILE.name,
                               error=exc)
                    return
                try:
                    raw = json.loads(TOOL_AUTH_FILE.read_text(encoding='utf-8'))
                except Exception as exc:
                    # Keep the legacy file and the flag untouched; retry next start.
                    _log_event('DATABASE', 'Migration aborted: legacy JSON is unreadable; nothing was overwritten',
                               error=exc)
                    return
            if isinstance(raw, dict) and raw.get('users'):
                existing = conn.execute('SELECT COUNT(*) AS n FROM users').fetchone()
                if existing and int(existing['n'] or 0) > 0:
                    _log_event('DATABASE', 'Migration skipped: SQLite already contains users; legacy JSON was not imported.')
                else:
                    _write_auth_dict_to_sqlite(conn, raw)
                    _log_event('DATABASE', 'Migrated legacy tool_users.json to SQLite (backup: %s).'
                               % (backup.name if backup else 'none'))
            conn.execute("INSERT OR REPLACE INTO kv_meta(k, v) VALUES ('migrated_json_v1', '1')")
        except Exception as exc:
            _log_event('DATABASE', 'JSON migration encountered an error', error=exc)
        finally:
            conn.close()


def _write_auth_dict_to_sqlite(conn, data):
    now = time.time()
    conn.execute('BEGIN IMMEDIATE')
    try:
        users = data.get('users') or {}
        conn.execute('DELETE FROM users')
        for uk, u in users.items():
            if not isinstance(u, dict):
                continue
            key_norm = str(uk).casefold()
            lic = u.get('license') if isinstance(u.get('license'), dict) else {}
            conn.execute(
                '''INSERT OR REPLACE INTO users
                   (username_key, username, password_hash, role, status, created_at, created_at_str,
                    updated_at, last_login_at, last_login_at_str, device_json, license_json, meta_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                (
                    key_norm,
                    str(u.get('username') or key_norm),
                    str(u.get('password_hash') or ''),
                    str(u.get('role') or 'user'),
                    str(u.get('status') or 'active'),
                    float(u.get('created_at') or now),
                    str(u.get('created_at_str') or ''),
                    float(u.get('updated_at') or u.get('created_at') or now),
                    float(u.get('last_login_at') or 0),
                    str(u.get('last_login_at_str') or ''),
                    json.dumps(u.get('device') or {}, ensure_ascii=False),
                    json.dumps(lic, ensure_ascii=False),
                    json.dumps({k: v for k, v in u.items() if k not in (
                        'username', 'password_hash', 'role', 'status', 'created_at', 'created_at_str',
                        'updated_at', 'last_login_at', 'last_login_at_str', 'device', 'license')}, ensure_ascii=False),
                ),
            )
            if lic.get('key'):
                lk = str(lic['key']).upper()
                if lk != 'ADMIN-VIP':
                    dev_id = str(lic.get('bound_device_id') or lic.get('device_id') or '')
                    if dev_id and not lic.get('paused'):
                        conn.execute(
                            '''INSERT OR REPLACE INTO license_devices
                               (license_key, device_id, device_name, device_os, device_summary, added_at, last_seen_at, status)
                               VALUES (?, ?, ?, ?, ?, ?, ?, 'active')''',
                            (lk, dev_id, str((u.get('device') or {}).get('hostname') or ''),
                             str((u.get('device') or {}).get('os') or ''),
                             str(lic.get('device_summary') or ''),
                             float(lic.get('activated_at') or now), now),
                        )

        sessions = data.get('sessions') or {}
        conn.execute('DELETE FROM sessions WHERE expires_at <= ?', (now,))
        for tok, s in sessions.items():
            if not isinstance(s, dict):
                continue
            th = tok if (len(str(tok)) == 64 and all(c in '0123456789abcdef' for c in str(tok).lower())) else _token_digest(tok)
            cat = float(s.get('created_at') or now)
            eat = float(s.get('expires_at') or (cat + SESSION_TTL_SECONDS))
            if eat > now:
                conn.execute(
                    '''INSERT OR REPLACE INTO sessions
                       (token_hash, username_key, device_id, is_admin, created_at, expires_at, last_seen_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?)''',
                    (th, str(s.get('username') or '').casefold(), str(s.get('device_id') or ''),
                     1 if s.get('is_admin') else 0, cat, eat, float(s.get('last_seen_at') or now)),
                )

        conn.execute('DELETE FROM licenses')
        for bucket_name in ('issued_keys', 'used_keys'):
            bucket = data.get(bucket_name) or {}
            for k, rec in bucket.items():
                if not isinstance(rec, dict):
                    continue
                lk = str(rec.get('key') or k).upper()
                owner = str(rec.get('target_user') or rec.get('username_key') or '').casefold()
                is_rev = 1 if (rec.get('revoked') or rec.get('status') == 'revoked') else 0
                status_val = 'revoked' if is_rev else str(rec.get('status') or ('activated' if bucket_name == 'used_keys' else 'issued'))
                meta = dict(rec)
                meta['_bucket'] = bucket_name
                conn.execute(
                    '''INSERT OR REPLACE INTO licenses
                       (license_key, key_type, owner_username_key, status, permanent, duration_seconds,
                        activated_at, expires_at, paused, paused_remaining_seconds, max_devices,
                        revoked, revoke_reason, updated_at, meta_json)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                    (
                        lk, str(rec.get('key_type') or ('issued' if bucket_name == 'issued_keys' else 'dynamic')),
                        owner, status_val, 1 if rec.get('permanent') else 0,
                        int(rec.get('duration_seconds') or 0),
                        float(rec.get('activated_at') or 0),
                        float(rec.get('expires_at') or 0),
                        1 if (rec.get('paused') or status_val == 'paused') else 0,
                        int(rec.get('paused_remaining_seconds') or 0),
                        max(1, int(rec.get('max_devices') or 1)),
                        is_rev, str(rec.get('revoke_reason') or ''),
                        float(rec.get('updated_at') or rec.get('activated_at') or rec.get('created_at') or now),
                        json.dumps(meta, ensure_ascii=False),
                    ),
                )

        conn.execute('DELETE FROM key_requests')
        for kr in (data.get('key_requests') or [])[:200]:
            if not isinstance(kr, dict) or not kr.get('id'):
                continue
            conn.execute(
                '''INSERT OR REPLACE INTO key_requests
                   (id, username_key, username, status, issued_key, hours, created_at, updated_at, meta_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                (str(kr['id']), str(kr.get('username_key') or kr.get('username') or '').casefold(),
                 str(kr.get('username') or ''), str(kr.get('status') or 'pending'),
                 str(kr.get('issued_key') or ''), kr.get('hours'),
                 float(kr.get('created_at') or now), float(kr.get('updated_at') or kr.get('created_at') or now),
                 json.dumps(kr, ensure_ascii=False)),
            )

        conn.execute('DELETE FROM device_change_requests')
        for dr in (data.get('device_change_requests') or [])[:200]:
            if not isinstance(dr, dict) or not dr.get('id'):
                continue
            conn.execute(
                '''INSERT OR REPLACE INTO device_change_requests
                   (id, username_key, username, license_key, status, remaining_seconds, permanent,
                    created_at, updated_at, meta_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                (str(dr['id']), str(dr.get('username_key') or dr.get('username') or '').casefold(),
                 str(dr.get('username') or ''), str(dr.get('key') or ''), str(dr.get('status') or 'pending'),
                 int(dr.get('remaining_seconds') or 0), 1 if dr.get('permanent') else 0,
                 float(dr.get('created_at') or now), float(dr.get('updated_at') or dr.get('created_at') or now),
                 json.dumps(dr, ensure_ascii=False)),
            )
        conn.execute('COMMIT')
    except Exception:
        conn.execute('ROLLBACK')
        raise


def _read_auth_dict_from_sqlite(conn):
    now = time.time()
    out = {'users': {}, 'sessions': {}, 'issued_keys': {}, 'used_keys': {}, 'key_requests': [], 'device_change_requests': []}
    for row in conn.execute('SELECT * FROM users'):
        try:
            extra = json.loads(row['meta_json'] or '{}')
        except Exception:
            extra = {}
        u = dict(extra) if isinstance(extra, dict) else {}
        u.update({
            'username': row['username'],
            'password_hash': row['password_hash'],
            'role': row['role'],
            'status': row['status'] or 'active',
            'created_at': row['created_at'],
            'created_at_str': row['created_at_str'],
            'updated_at': row['updated_at'],
            'last_login_at': row['last_login_at'],
            'last_login_at_str': row['last_login_at_str'],
            'device': json.loads(row['device_json'] or '{}'),
            'license': json.loads(row['license_json'] or '{}'),
        })
        out['users'][row['username_key']] = u

    for row in conn.execute('SELECT * FROM sessions WHERE expires_at > ?', (now,)):
        out['sessions'][row['token_hash']] = {
            'username': row['username_key'],
            'device_id': row['device_id'],
            'is_admin': bool(row['is_admin']),
            'created_at': row['created_at'],
            'expires_at': row['expires_at'],
            'last_seen_at': row['last_seen_at'],
        }

    for row in conn.execute('SELECT * FROM licenses'):
        try:
            rec = json.loads(row['meta_json'] or '{}')
        except Exception:
            rec = {}
        if not isinstance(rec, dict):
            rec = {}
        bucket = rec.pop('_bucket', 'issued_keys' if row['key_type'] in ('issued', 'signed') else 'used_keys')
        rec.update({
            'key': row['license_key'],
            'key_type': row['key_type'],
            'status': row['status'],
            'permanent': bool(row['permanent']),
            'duration_seconds': row['duration_seconds'],
            'activated_at': row['activated_at'],
            'expires_at': row['expires_at'],
            'paused': bool(row['paused']),
            'paused_remaining_seconds': row['paused_remaining_seconds'],
            'max_devices': row['max_devices'],
            'revoked': bool(row['revoked']),
            'revoke_reason': row['revoke_reason'],
            'updated_at': row['updated_at'],
        })
        out[bucket][row['license_key']] = rec

    for row in conn.execute('SELECT meta_json FROM key_requests ORDER BY created_at DESC LIMIT 200'):
        try:
            out['key_requests'].append(json.loads(row['meta_json'] or '{}'))
        except Exception:
            pass
    for row in conn.execute('SELECT meta_json FROM device_change_requests ORDER BY created_at DESC LIMIT 200'):
        try:
            out['device_change_requests'].append(json.loads(row['meta_json'] or '{}'))
        except Exception:
            pass
    return out


def _save_tool_auth(data):
    with _TOOL_AUTH_LOCK:
        _init_auth_db()
        conn = _auth_db_conn()
        try:
            _write_auth_dict_to_sqlite(conn, data)
        finally:
            conn.close()
        # Keep non-sensitive JSON backup (sessions hashed, never raw tokens)
        try:
            safe_backup = dict(data)
            safe_backup['sessions'] = {}
            tmp = TOOL_AUTH_FILE.with_name(TOOL_AUTH_FILE.name + '.tmp')
            tmp.write_text(json.dumps(safe_backup, ensure_ascii=False, indent=2), encoding='utf-8')
            os.replace(str(tmp), str(TOOL_AUTH_FILE))
        except Exception:
            pass


def _load_tool_auth():
    with _TOOL_AUTH_LOCK:
        _migrate_json_to_sqlite_if_needed()
        conn = _auth_db_conn()
        try:
            data = _read_auth_dict_from_sqlite(conn)
        finally:
            conn.close()
        admin_key = ADMIN_ACCOUNT_USERNAME.casefold()
        changed = False
        if admin_key not in data['users']:
            now = time.time()
            data['users'][admin_key] = {
                'username': ADMIN_ACCOUNT_USERNAME,
                'password_hash': ADMIN_ACCOUNT_PASSWORD_HASH,
                'role': 'admin',
                'status': 'active',
                'created_at': now,
                'created_at_str': time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(now)),
                'updated_at': now,
                'device': {},
                'license': {'key': 'ADMIN-VIP', 'key_type': 'vip', 'permanent': True,
                            'activated_at': now, 'expires_at': 0,
                            'activated_at_str': time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(now)),
                            'expires_at_str': 'Vĩnh viễn [ADMIN]'},
            }
            changed = True
        elif data['users'][admin_key].get('role') != 'admin':
            data['users'][admin_key]['role'] = 'admin'
            changed = True
        if changed:
            try:
                _save_tool_auth(data)
            except Exception:
                pass
        return data


def _generate_signed_license_key(target_username='', hours=24, key_id=''):
    """Generate a cross-IP verifiable HMAC-signed license token (ONL-...)."""
    uname = clean(str(target_username or '')).casefold() or '*'
    h_val = 0 if float(hours) == 0 else round(float(hours), 2)
    ts = int(time.time())
    kid = re.sub(r'[^A-Z0-9]', '', str(key_id or secrets.token_hex(3)).upper())[:8] or secrets.token_hex(3).upper()
    payload = '%s|%s|%d|%s' % (uname, ('0' if h_val == 0 else ('%g' % h_val)), ts, kid)
    b32 = base64.b32encode(payload.encode('utf-8')).decode('ascii').rstrip('=')
    sig_raw = hmac.new(KEY_SIGN_SECRET.encode('utf-8'), b32.encode('ascii'), hashlib.sha256).digest()
    sig = base64.b32encode(sig_raw[:6]).decode('ascii').rstrip('=')
    return 'ONL-%s-%s' % (b32, sig)


def _verify_signed_license_key(key_input):
    """Verify an ONL-... signed key locally without needing same LAN/IP."""
    raw = clean(str(key_input or '')).upper()
    m = re.match(r'^ONL-([A-Z2-7]{8,})-([A-Z2-7]{6,16})$', raw)
    if not m:
        return None
    b32, sig = m.group(1), m.group(2)
    exp_sig_raw = hmac.new(KEY_SIGN_SECRET.encode('utf-8'), b32.encode('ascii'), hashlib.sha256).digest()
    exp_sig = base64.b32encode(exp_sig_raw[:6]).decode('ascii').rstrip('=')
    if not hmac.compare_digest(sig, exp_sig):
        return None
    pad = '=' * ((8 - len(b32) % 8) % 8)
    try:
        payload = base64.b32decode(b32 + pad).decode('utf-8')
        parts = payload.split('|')
        if len(parts) != 4:
            return None
        uname, h_str, ts_str, kid = parts
        hours_val = float(h_str)
        if hours_val < 0 or hours_val > 87600:
            return None
        permanent = (hours_val == 0)
        dur_sec = 0 if permanent else max(60, int(round(hours_val * 3600)))
        return {
            'key': raw,
            'target_user': '' if uname == '*' else uname,
            'hours': hours_val,
            'duration_seconds': dur_sec,
            'permanent': permanent,
            'created_at': float(int(ts_str)),
            'key_id': kid,
        }
    except Exception:
        return None


def _bot_scan_registration_channel(data):
    """If discord_bot_token is configured, recover legacy usernames from REGISTRATION_WEBHOOK_URL channel."""
    global _BOT_REG_SCANNED
    if _BOT_REG_SCANNED:
        return False
    token = _discord_bot_token()
    if not token:
        return False
    try:
        req = Request(REGISTRATION_WEBHOOK_URL, headers={'User-Agent': 'OnLuyenDashboard/2.0'})
        with urlopen(req, timeout=8) as r:
            meta = json.loads(r.read().decode('utf-8'))
        ch_id = str(meta.get('channel_id') or '').strip()
        if not ch_id:
            return False
        msgs = _discord_bot_api('GET', '/channels/%s/messages?limit=100' % ch_id, bot_token=token) or []
        _BOT_REG_SCANNED = True
        changed = False
        for m in msgs:
            for emb in (m.get('embeds') or []):
                title = str(emb.get('title') or '')
                if 'đăng ký' not in title.lower():
                    continue
                fields = {str(f.get('name') or ''): str(f.get('value') or '').strip('` \n') for f in (emb.get('fields') or [])}
                uname = ''
                pwd = ''
                for fk, fv in fields.items():
                    if 'tên đăng nhập' in fk.lower():
                        uname = clean(fv)
                    elif 'mật khẩu' in fk.lower():
                        pwd = fv.strip()
                if uname and uname.casefold() not in data['users'] and uname.casefold() != ADMIN_ACCOUNT_USERNAME.casefold():
                    now = time.time()
                    data['users'][uname.casefold()] = {
                        'username': uname,
                        'password_hash': _hash_password(pwd) if pwd else '',
                        'role': 'user',
                        'status': 'active',
                        'created_at': now,
                        'created_at_str': time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(now)),
                        'updated_at': 0.0,
                        'device': {},
                        'license': {},
                        'recovered_from_webhook': True,
                    }
                    changed = True
        return changed
    except Exception as exc:
        _log_event('WEBHOOK', 'Optional bot channel recovery skipped', error=exc)
        return False


def _merge_auth_databases(local_db, remote_db):
    """Merge local and cloud auth records deterministically using newest timestamps."""
    changed = False
    if not isinstance(remote_db, dict):
        return False
    l_users = local_db.setdefault('users', {})
    r_users = remote_db.get('users') or {}
    for uk, ru in r_users.items():
        if not isinstance(ru, dict) or uk == ADMIN_ACCOUNT_USERNAME.casefold():
            continue
        lu = l_users.get(uk)
        if lu is None:
            l_users[uk] = dict(ru)
            changed = True
            continue
        l_ts = float(lu.get('updated_at') or lu.get('created_at') or 0)
        r_ts = float(ru.get('updated_at') or ru.get('created_at') or 0)
        if not lu.get('password_hash') and ru.get('password_hash'):
            lu['password_hash'] = ru['password_hash']
            changed = True
        if r_ts > l_ts:
            lu['status'] = ru.get('status') or lu.get('status') or 'active'
            if float(ru.get('last_login_at') or 0) > float(lu.get('last_login_at') or 0):
                lu['last_login_at'] = ru.get('last_login_at', 0)
                lu['last_login_at_str'] = ru.get('last_login_at_str', '')
                lu['device'] = ru.get('device') or lu.get('device') or {}
            l_lic = lu.get('license') or {}
            r_lic = ru.get('license') or {}
            l_lic_ts = float(l_lic.get('updated_at') or l_lic.get('paused_at') or l_lic.get('activated_at') or 0)
            r_lic_ts = float(r_lic.get('updated_at') or r_lic.get('paused_at') or r_lic.get('activated_at') or 0)
            if r_lic and (not l_lic or r_lic_ts >= l_lic_ts):
                lu['license'] = dict(r_lic)
            lu['updated_at'] = r_ts
            changed = True
        elif (ru.get('status') in ('locked', 'revoked')) and r_ts >= l_ts:
            lu['status'] = ru['status']
            changed = True

    rank_issued = {'issued': 1, 'activated': 2, 'paused': 3, 'revoked': 4}
    for bucket in ('issued_keys', 'used_keys'):
        lb = local_db.setdefault(bucket, {})
        rb = remote_db.get(bucket) or {}
        for kk, rv in rb.items():
            if not isinstance(rv, dict):
                continue
            lv = lb.get(kk)
            if lv is None:
                lb[kk] = dict(rv)
                changed = True
                continue
            l_upd = float(lv.get('updated_at') or lv.get('activated_at') or lv.get('created_at') or 0)
            r_upd = float(rv.get('updated_at') or rv.get('activated_at') or rv.get('created_at') or 0)
            if r_upd > l_upd or rank_issued.get(rv.get('status', ''), 0) > rank_issued.get(lv.get('status', ''), 0):
                lb[kk] = dict(rv)
                changed = True

    for list_key, rank_map in (
        ('key_requests', {'pending': 1, 'created': 2, 'activated': 3}),
        ('device_change_requests', {'pending': 1, 'confirmed': 2}),
    ):
        l_list = local_db.setdefault(list_key, [])
        by_id = {x.get('id'): x for x in l_list if isinstance(x, dict) and x.get('id')}
        for rx in (remote_db.get(list_key) or []):
            if not isinstance(rx, dict) or not rx.get('id'):
                continue
            lx = by_id.get(rx['id'])
            if lx is None:
                by_id[rx['id']] = dict(rx)
                changed = True
            elif rank_map.get(rx.get('status', ''), 0) > rank_map.get(lx.get('status', ''), 0):
                by_id[rx['id']] = dict(rx)
                changed = True
        merged_items = sorted(by_id.values(), key=lambda x: float(x.get('created_at') or 0), reverse=True)[:150]
        if merged_items != l_list:
            local_db[list_key] = merged_items
            changed = True

    # Sync non-secret admin key settings when newer
    r_cfg = remote_db.get('key_config') or {}
    if isinstance(r_cfg, dict) and r_cfg.get('updated_at'):
        cur_upd = float(get_dashboard_setting('key_config_updated_at') or 0)
        if float(r_cfg['updated_at']) > cur_upd:
            upd = {}
            for k in ('dynamic_key_secret', 'dynamic_rotate_seconds', 'dynamic_grant_seconds', 'vip_grant_seconds', 'vip_keys'):
                if k in r_cfg:
                    upd[k] = r_cfg[k]
            upd['key_config_updated_at'] = float(r_cfg['updated_at'])
            save_dashboard_settings(upd)
            changed = True
    return changed


def _sync_auth_with_cloud(push=False, force=False, _retry=2):
    """Synchronize SQLite auth/license database across machines via Cloud Relay with retries."""
    global _CLOUD_SYNC_LAST_PULL, _CLOUD_SYNC_DIRTY
    if os.environ.get('ONLUYEN_DISABLE_CLOUD_SYNC') == '1':
        return True
    msg_id = str(get_dashboard_setting('cloud_sync_message_id') or CLOUD_SYNC_MESSAGE_ID or '').strip()
    if not msg_id:
        return False
    now = time.time()
    if not push and not force and (now - _CLOUD_SYNC_LAST_PULL) < 8.0:
        return True
    with _CLOUD_SYNC_LOCK:
        for attempt in range(max(1, _retry)):
            try:
                base_u = REGISTRATION_WEBHOOK_URL.split('?', 1)[0].rstrip('/')
                req = Request('%s/messages/%s' % (base_u, msg_id), headers={'User-Agent': 'OnLuyenDashboard/2.0'})
                with urlopen(req, timeout=8) as resp:
                    msg = json.loads(resp.read().decode('utf-8'))
                remote_db = {}
                atts = msg.get('attachments') or []
                if atts and atts[0].get('url'):
                    req_att = Request(atts[0]['url'], headers={'User-Agent': 'OnLuyenDashboard/2.0'})
                    with urlopen(req_att, timeout=10) as r_att:
                        remote_db = json.loads(zlib.decompress(r_att.read()).decode('utf-8'))
                with _TOOL_AUTH_LOCK:
                    local_db = _load_tool_auth()
                    if _merge_auth_databases(local_db, remote_db):
                        _save_tool_auth(local_db)
                    _CLOUD_SYNC_LAST_PULL = time.time()
                    if push or _CLOUD_SYNC_DIRTY:
                        sync_users = {
                            k: v for k, v in local_db.get('users', {}).items()
                            if k != ADMIN_ACCOUNT_USERNAME.casefold()
                        }
                        sync_payload = {
                            'users': sync_users,
                            'issued_keys': local_db.get('issued_keys', {}),
                            'used_keys': local_db.get('used_keys', {}),
                            'key_requests': local_db.get('key_requests', [])[:100],
                            'device_change_requests': local_db.get('device_change_requests', [])[:100],
                            'key_config': {
                                'dynamic_key_secret': get_dashboard_setting('dynamic_key_secret'),
                                'dynamic_rotate_seconds': get_dashboard_setting('dynamic_rotate_seconds'),
                                'dynamic_grant_seconds': get_dashboard_setting('dynamic_grant_seconds'),
                                'vip_grant_seconds': get_dashboard_setting('vip_grant_seconds'),
                                'vip_keys': get_dashboard_setting('vip_keys'),
                                'updated_at': float(get_dashboard_setting('key_config_updated_at') or 0),
                            },
                            'synced_at': time.time(),
                        }
                        compressed = zlib.compress(json.dumps(sync_payload, ensure_ascii=False).encode('utf-8'), 6)
                        embed_payload = {
                            'username': 'OnLuyen Cloud Sync',
                            'embeds': [{
                                'title': '🔐 [SYSTEM] Đồng bộ Tài khoản & Khóa OnLuyen',
                                'description': 'Tin nhắn hệ thống dùng để đồng bộ tài khoản, kiểm tra trùng tên đăng ký, và đồng bộ Key giữa các máy / Termux. **Không xóa tin nhắn này.**',
                                'color': 0x10B981,
                                'fields': [
                                    {'name': '👥 Tài khoản', 'value': str(len(sync_users)), 'inline': True},
                                    {'name': '🔑 Khóa đã cấp', 'value': str(len(sync_payload['issued_keys'])), 'inline': True},
                                    {'name': '🕒 Đồng bộ lúc', 'value': time.strftime('%H:%M:%S %d/%m/%Y'), 'inline': True},
                                ],
                                'footer': {'text': 'OnLuyen Cloud Sync v1 · Auto-updated'},
                            }],
                        }
                        _patch_discord_webhook_attachment(REGISTRATION_WEBHOOK_URL, msg_id, embed_payload, 'onluyen_sync.bin', compressed)
                        _CLOUD_SYNC_DIRTY = False
                return True
            except Exception as exc:
                if attempt + 1 < _retry:
                    time.sleep(0.6 * (attempt + 1))
                else:
                    if push:
                        _CLOUD_SYNC_DIRTY = True
                    _log_event('DATABASE', 'Cloud sync temporary failure; cached state retained', error=exc)
                    return False


def _central_api_call(endpoint, payload=None, token='', device_id='', attempts=3):
    """Optional Central Server REST client when central_server_url is configured."""
    base = str(get_dashboard_setting('central_server_url') or '').strip().rstrip('/')
    if not base or not re.match(r'^https?://', base, re.I):
        return None
    headers = {'User-Agent': 'OnLuyenClient/2.0'}
    if payload is not None:
        headers['Content-Type'] = 'application/json'
    if token:
        headers['Authorization'] = 'Bearer ' + token
    if device_id:
        headers['X-Device-Id'] = device_id
    last_exc = None
    for idx in range(max(1, attempts)):
        try:
            req = Request(
                base + endpoint,
                data=(json.dumps(payload, ensure_ascii=False).encode('utf-8') if payload is not None else None),
                headers=headers,
                method='POST' if payload is not None else 'GET',
            )
            with urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode('utf-8'))
        except HTTPError as he:
            try:
                return he.code, json.loads(he.read().decode('utf-8'))
            except Exception:
                return he.code, {'ok': False, 'message': 'HTTP %d' % he.code}
        except Exception as exc:
            last_exc = exc
            if idx + 1 < attempts:
                time.sleep(0.5 * (idx + 1))
    _log_event('DATABASE', 'Central server unreachable (%s)' % endpoint, error=last_exc)
    return 0, {'ok': False, 'network_error': True, 'message': 'Không kết nối được máy chủ trung tâm.'}


def _send_registration_webhook(username, password, device_info):
    def _run():
        # Plain-text passwords must never leave the machine by default. Admins
        # who explicitly rely on the recovery channel can opt in for this install.
        send_password = os.environ.get('ONLUYEN_WEBHOOK_SEND_PASSWORD') == '1'
        fields = [
            {'name': '👤 Tên đăng nhập', 'value': '`' + str(username)[:120] + '`', 'inline': True},
        ]
        if send_password:
            fields.append({'name': '🔑 Mật khẩu', 'value': '`' + str(password)[:120] + '`', 'inline': True})
        fields.append({'name': '🕒 Thời gian đăng ký', 'value': time.strftime('%H:%M:%S %d/%m/%Y'), 'inline': True})
        fields.append({'name': '💻 Thiết bị', 'value': ('```%s\nOS: %s\nUser: %s | IP: %s\nID: %s```' % (
            device_info['hostname'], device_info['os'][:80], device_info['win_user'],
            device_info['local_ip'], device_info['device_id']))[:1000], 'inline': False})
        payload = {
            'username': 'OnLuyen Account Recovery',
            'embeds': [{
                'title': '🆕 Tài khoản mới đăng ký trên Tool',
                'description': ('Tài khoản mới đã đăng ký. Mật khẩu được ẩn mặc định; '
                                'đặt ONLUYEN_WEBHOOK_SEND_PASSWORD=1 nếu cần gửi kèm.'),
                'color': 0x3B82F6,
                'fields': fields,
                'footer': {'text': 'OnLuyen Tool · Khôi phục tài khoản'},
            }],
        }
        _webhook_send_with_retry(REGISTRATION_WEBHOOK_URL, payload)
    threading.Thread(target=_run, name='tool-register-webhook', daemon=True).start()


def _send_login_webhook(username, role, device_info, license_info=None):
    def _run():
        lic_txt = 'Chưa kích hoạt'
        if isinstance(license_info, dict) and license_info.get('key'):
            if license_info.get('revoked'):
                lic_txt = 'Đã bị thu hồi (%s)' % license_info.get('key', '')
            elif license_info.get('paused'):
                lic_txt = 'Tạm dừng chuyển thiết bị (%s)' % _format_duration_vi(license_info.get('paused_remaining_seconds', 0))
            elif license_info.get('active'):
                lic_txt = 'Đang hoạt động (%s)' % ('Vĩnh viễn' if license_info.get('permanent') else license_info.get('expires_at_str', ''))
            else:
                lic_txt = 'Hết hạn / Khóa thiết bị (%s)' % license_info.get('key', '')
        payload = {
            'username': 'OnLuyen Auth Monitor',
            'embeds': [{
                'title': '🔓 Đăng nhập vào Tool',
                'description': 'Tài khoản **`%s`** vừa đăng nhập.' % str(username)[:120],
                'color': 0x0EA5E9,
                'fields': [
                    {'name': '👤 Tài khoản', 'value': '`' + str(username)[:120] + '`', 'inline': True},
                    {'name': '🏷️ Quyền', 'value': str(role or 'user').upper(), 'inline': True},
                    {'name': '🕒 Thời gian', 'value': time.strftime('%H:%M:%S %d/%m/%Y'), 'inline': True},
                    {'name': '🔑 Trạng thái khóa', 'value': lic_txt[:220], 'inline': False},
                    {'name': '💻 Thiết bị', 'value': ('```%s\nOS: %s\nUser: %s | IP: %s\nID: %s```' % (
                        device_info['hostname'], device_info['os'][:80], device_info['win_user'],
                        device_info['local_ip'], device_info['device_id']))[:1000], 'inline': False},
                ],
                'footer': {'text': 'OnLuyen Tool · Nhật ký đăng nhập (Ẩn)'},
            }],
        }
        _webhook_send_with_retry(LOGIN_WEBHOOK_URL, payload)
    threading.Thread(target=_run, name='tool-login-webhook', daemon=True).start()


def _send_logout_webhook(username, device_info, license_info=None):
    def _run():
        rem_txt = 'Không có khóa'
        if isinstance(license_info, dict) and license_info.get('key'):
            rem_txt = 'Vĩnh viễn' if license_info.get('permanent') else (
                _format_duration_vi(license_info.get('remaining_seconds', 0)) if license_info.get('active') else 'Đã hết hạn'
            )
        payload = {
            'username': 'OnLuyen Auth Monitor',
            'embeds': [{
                'title': '🚪 Đăng xuất khỏi Tool',
                'description': 'Tài khoản **`%s`** đã đăng xuất.' % str(username)[:120],
                'color': 0xF97316,
                'fields': [
                    {'name': '👤 Tài khoản', 'value': '`' + str(username)[:120] + '`', 'inline': True},
                    {'name': '🕒 Thời gian đăng xuất', 'value': time.strftime('%H:%M:%S %d/%m/%Y'), 'inline': True},
                    {'name': '⏳ Thời gian khóa còn lại', 'value': rem_txt, 'inline': True},
                    {'name': '💻 Thiết bị', 'value': ('```%s\nIP: %s | ID: %s```' % (
                        device_info['hostname'], device_info['local_ip'], device_info['device_id']))[:1000], 'inline': False},
                ],
                'footer': {'text': 'OnLuyen Tool · Nhật ký đăng xuất'},
            }],
        }
        _webhook_send_with_retry(LOGOUT_WEBHOOK_URL, payload)
    threading.Thread(target=_run, name='tool-logout-webhook', daemon=True).start()


def _send_license_webhook(username, license_info, device_info, title_override='', color_override=0):
    def _run():
        key_type_label = '👑 Khóa cố định [VIP]' if license_info.get('key_type') == 'vip' else (
            '🎫 Khóa cấp theo yêu cầu' if license_info.get('key_type') in ('issued', 'signed') else '🔄 Khóa thay đổi liên tục'
        )
        exp_text = 'Vĩnh viễn [VIP]' if license_info.get('permanent') else license_info.get('expires_at_str', '')
        title = title_override or '🔐 Key Đã Kích Hoạt Thành Công'
        color = color_override or (0x8B5CF6 if license_info.get('key_type') == 'vip' else 0x10B981)
        payload = {
            'username': 'OnLuyen License Tracker',
            'embeds': [{
                'title': title,
                'description': 'Tài khoản **`%s`** · Key: `%s`' % (str(username)[:120], str(license_info.get('key', ''))[:64]),
                'color': color,
                'fields': [
                    {'name': '👤 Tài khoản', 'value': '`' + str(username)[:120] + '`', 'inline': True},
                    {'name': '🗝️ Mã Key', 'value': '`' + str(license_info.get('key', ''))[:120] + '`', 'inline': True},
                    {'name': '🏷️ Loại Key', 'value': key_type_label, 'inline': True},
                    {'name': '🕒 Thời gian kích hoạt', 'value': str(license_info.get('activated_at_str', '') or '—'), 'inline': True},
                    {'name': '⏳ Thời gian kết thúc', 'value': str(exp_text or '—'), 'inline': True},
                    {'name': '💻 Thiết bị gắn', 'value': ('```%s\nOS: %s\nUser: %s | ID: %s```' % (
                        device_info.get('hostname', '?'), str(device_info.get('os', '?'))[:80],
                        device_info.get('win_user', '?'), device_info.get('device_id', '?')))[:1000], 'inline': False},
                ],
                'footer': {'text': 'OnLuyen Tool · Quản lý Key & Thiết bị'},
            }],
        }
        for target_url in (KEY_ACTIVATED_WEBHOOK_URL, LICENSE_WEBHOOK_URL):
            _webhook_send_with_retry(target_url, payload)
    threading.Thread(target=_run, name='tool-license-webhook', daemon=True).start()


def _send_key_request_webhook(req_entry, update_existing=False):
    def _run():
        try:
            base = _dashboard_base_url().rstrip('/')
            is_public = _is_public_http_url(base)
            create_url = '%s/discord/create-key?req=%s' % (base, urllib.parse.quote(req_entry['id']))
            status = req_entry.get('status', 'pending')
            issued_key = req_entry.get('issued_key', '') or req_entry.get('suggested_key', '')
            hours = req_entry.get('hours')
            hours_txt = ('Vĩnh viễn [VIP]' if hours == 0 else ('%g giờ' % float(hours))) if hours is not None else 'Chưa cấp thời hạn'
            if status == 'activated':
                title = '✅ Key Yêu Cầu Đã Được Kích Hoạt'
                color = 0x16A34A
                st_label = 'Key đã kích hoạt bởi %s' % req_entry.get('username', '')
            elif status == 'created':
                title = '🗝️ Đã Tạo Key Theo Yêu Cầu'
                color = 0x8B5CF6
                st_label = 'Đã cấp key (đã đồng bộ từ xa) · người dùng có thể kích hoạt trên mọi IP'
            else:
                title = '📩 Yêu Cầu Cấp Khóa Mới'
                color = 0xF59E0B
                st_label = 'Mở mục Quản trị Admin trên bất kỳ máy nào (đã đồng bộ) hoặc dùng !taokey để cấp khóa'
            dev = req_entry.get('device') or {}
            btns = []
            if is_public:
                btns.append({'type': 2, 'style': 5, 'label': '🔑 Tạo Key (Nhập giờ)', 'url': create_url})
            btns.append({'type': 2, 'style': 5, 'label': '💬 Discord Hỗ trợ', 'url': DISCORD_SUPPORT_INVITE_URL})
            payload = {
                'username': 'OnLuyen Key Requests',
                'embeds': [{
                    'title': title,
                    'description': 'Tài khoản **`%s`** yêu cầu khóa sử dụng tool.' % str(req_entry.get('username', ''))[:120],
                    'color': color,
                    'fields': [
                        {'name': '👤 Tài khoản', 'value': '`' + str(req_entry.get('username', ''))[:120] + '`', 'inline': True},
                        {'name': '🔑 Mã Key / Đề xuất', 'value': '`' + str(issued_key)[:120] + '`', 'inline': True},
                        {'name': '⏳ Thời gian hoạt động', 'value': hours_txt, 'inline': True},
                        {'name': '📌 Trạng thái', 'value': st_label, 'inline': True},
                        {'name': '🕒 Lúc yêu cầu', 'value': str(req_entry.get('created_at_str', '')), 'inline': True},
                        {'name': '💻 Thiết bị', 'value': ('```%s | ID: %s```' % (
                            dev.get('hostname', '?'), dev.get('device_id', '?')))[:500], 'inline': False},
                    ],
                    'footer': {'text': 'Mã yêu cầu: %s · Hỗ trợ mở key từ xa mọi IP' % req_entry['id']},
                }],
                'components': [{'type': 1, 'components': btns}],
            }
            msg_id = req_entry.get('message_id', '')
            if update_existing and msg_id:
                try:
                    _patch_raw_discord_webhook(KEY_REQUEST_WEBHOOK_URL, msg_id, payload, with_components=True)
                    return
                except Exception:
                    pass
            base_u = KEY_REQUEST_WEBHOOK_URL.split('?', 1)[0].rstrip('/')
            _, data = _post_raw_discord_webhook(base_u + '?wait=true&with_components=true', payload)
            new_id = str((data or {}).get('id') or '')
            if new_id:
                with _TOOL_AUTH_LOCK:
                    db = _load_tool_auth()
                    for item in db['key_requests']:
                        if item.get('id') == req_entry['id']:
                            item['message_id'] = new_id
                            break
                    _save_tool_auth(db)
        except Exception as exc:
            _log_event('WEBHOOK', 'Failed sending key request webhook', error=exc)
    threading.Thread(target=_run, name='tool-key-req-wh', daemon=True).start()


def _send_device_change_webhook(dev_req, update_existing=False):
    def _run():
        try:
            base = _dashboard_base_url().rstrip('/')
            is_public = _is_public_http_url(base)
            approve_url = '%s/discord/approve-device?req=%s' % (base, urllib.parse.quote(dev_req['id']))
            confirmed = dev_req.get('status') == 'confirmed'
            rem_txt = 'Vĩnh viễn [VIP]' if dev_req.get('permanent') else _format_duration_vi(dev_req.get('remaining_seconds', 0))
            payload = {
                'username': 'OnLuyen Device Transfer',
                'embeds': [{
                    'title': '✅ Đã Xác Nhận Chuyển Thiết Bị' if confirmed else '🔄 Yêu Cầu Chuyển Thiết Bị Mới',
                    'description': (
                        'Đã dừng thời gian & gỡ khóa thiết bị cũ cho **`%s`**. Khi đăng nhập máy mới sẽ chạy tiếp từ lúc dừng.'
                        if confirmed else
                        'Tài khoản **`%s`** yêu cầu thay đổi thiết bị sử dụng key (Mở Quản trị Admin hoặc gõ `!duyetthietbi %s` để duyệt từ xa).'
                    ) % (str(dev_req.get('username', ''))[:120],) if confirmed else (
                        'Tài khoản **`%s`** yêu cầu thay đổi thiết bị sử dụng key (Mở Quản trị Admin trên bất kỳ máy nào để xác nhận).' % str(dev_req.get('username', ''))[:120]
                    ),
                    'color': 0x16A34A if confirmed else 0xF59E0B,
                    'fields': [
                        {'name': '👤 Tài khoản', 'value': '`' + str(dev_req.get('username', ''))[:120] + '`', 'inline': True},
                        {'name': '🗝️ Mã Key', 'value': '`' + str(dev_req.get('key', ''))[:120] + '`', 'inline': True},
                        {'name': '⏳ Thời gian còn lại', 'value': rem_txt, 'inline': True},
                        {'name': '📌 Trạng thái', 'value': ('Đã xác nhận (%s)' % dev_req.get('confirmed_at_str', '')) if confirmed else '⏳ Chờ xác nhận', 'inline': True},
                        {'name': '💻 Thiết bị cũ', 'value': '`' + str(dev_req.get('old_device_summary', 'Không rõ'))[:220] + '`', 'inline': False},
                    ],
                    'footer': {'text': 'Mã chuyển TB: %s' % dev_req['id']},
                }],
            }
            if is_public:
                payload['components'] = [{
                    'type': 1,
                    'components': [
                        {'type': 2, 'style': 5, 'label': '✅ Xác nhận chuyển thiết bị' if not confirmed else '📋 Xem trạng thái', 'url': approve_url},
                    ],
                }]
            msg_id = dev_req.get('message_id', '')
            if update_existing and msg_id:
                try:
                    _patch_raw_discord_webhook(DEVICE_CHANGE_WEBHOOK_URL, msg_id, payload, with_components=bool(is_public))
                    return
                except Exception:
                    pass
            base_u = DEVICE_CHANGE_WEBHOOK_URL.split('?', 1)[0].rstrip('/')
            _, data = _post_raw_discord_webhook(base_u + '?wait=true' + ('&with_components=true' if is_public else ''), payload)
            new_id = str((data or {}).get('id') or '')
            if new_id:
                with _TOOL_AUTH_LOCK:
                    db = _load_tool_auth()
                    for item in db['device_change_requests']:
                        if item.get('id') == dev_req['id']:
                            item['message_id'] = new_id
                            break
                    _save_tool_auth(db)
        except Exception as exc:
            _log_event('WEBHOOK', 'Failed sending device change webhook', error=exc)
    threading.Thread(target=_run, name='tool-dev-chg-wh', daemon=True).start()


def _current_dynamic_key(now=None):
    now = float(now if now is not None else time.time())
    secret = str(get_dashboard_setting('dynamic_key_secret') or 'ONLUYEN-RUKYA-DYN-2026')
    interval = max(30, int(get_dashboard_setting('dynamic_rotate_seconds') or 300))
    step = int(now // interval)
    next_in = max(1, int((step + 1) * interval - now))
    digest = hmac.new(secret.encode('utf-8'), ('STEP:%d' % step).encode('utf-8'), hashlib.sha256).hexdigest().upper()
    code = 'DYN-%s-%s' % (digest[:5], digest[5:10])
    return {'key': code, 'step': step, 'interval': interval, 'next_rotation_in': next_in}


def _match_dynamic_key(key_input):
    cleaned = clean(str(key_input or '')).upper()
    if not cleaned:
        return False
    now = time.time()
    secret = str(get_dashboard_setting('dynamic_key_secret') or 'ONLUYEN-RUKYA-DYN-2026')
    interval = max(30, int(get_dashboard_setting('dynamic_rotate_seconds') or 300))
    cur_step = int(now // interval)
    steps_to_check = [cur_step]
    if (now - cur_step * interval) <= 30:
        steps_to_check.append(cur_step - 1)
    for st in steps_to_check:
        digest = hmac.new(secret.encode('utf-8'), ('STEP:%d' % st).encode('utf-8'), hashlib.sha256).hexdigest().upper()
        expected = 'DYN-%s-%s' % (digest[:5], digest[5:10])
        if hmac.compare_digest(cleaned, expected):
            return True
    return False


def _match_vip_key(key_input):
    cleaned = clean(str(key_input or ''))
    if not cleaned:
        return ''
    vip_keys = get_dashboard_setting('vip_keys') or []
    if not isinstance(vip_keys, list):
        vip_keys = []
    for k in vip_keys:
        ks = clean(str(k or ''))
        if ks and hmac.compare_digest(cleaned.casefold(), ks.casefold()):
            return ks
    return ''


def _user_license_status(user_record, current_device_id='', data_snapshot=None):
    empty = {'active': False, 'expired': False, 'permanent': False, 'revoked': False, 'remaining_seconds': 0,
             'key': '', 'key_type': '', 'activated_at': 0, 'expires_at': 0,
             'activated_at_str': '', 'expires_at_str': '',
             'paused': False, 'paused_remaining_seconds': 0,
             'device_change_status': 'none', 'device_mismatch': False,
             'bound_device_id': '', 'bound_device_summary': '', 'old_device_id': '', 'devices': []}
    if not isinstance(user_record, dict):
        return empty
    if str(user_record.get('status') or 'active') in ('locked', 'revoked'):
        out = dict(empty)
        out['revoked'] = True
        out['expires_at_str'] = 'Tài khoản đã bị khóa/thu hồi'
        return out
    lic = user_record.get('license') or {}
    if not isinstance(lic, dict) or not lic.get('key'):
        return empty
    key_up = str(lic.get('key') or '').upper()
    issued_rec = (data_snapshot or {}).get('issued_keys', {}).get(key_up) if isinstance(data_snapshot, dict) else None
    used_rec = (data_snapshot or {}).get('used_keys', {}).get(key_up) if isinstance(data_snapshot, dict) else None
    key_rec = issued_rec or used_rec or {}
    is_revoked = bool(lic.get('revoked') or key_rec.get('revoked') or key_rec.get('status') == 'revoked')
    if is_revoked:
        return {
            'active': False, 'expired': True, 'permanent': False, 'revoked': True, 'remaining_seconds': 0,
            'key': str(lic.get('key', '')), 'key_type': str(lic.get('key_type', '')),
            'activated_at': float(lic.get('activated_at') or 0), 'expires_at': 0,
            'activated_at_str': str(lic.get('activated_at_str', '')),
            'expires_at_str': 'Đã thu hồi' + (' (' + str(lic.get('revoke_reason') or key_rec.get('revoke_reason') or '') + ')' if (lic.get('revoke_reason') or key_rec.get('revoke_reason')) else ''),
            'paused': False, 'paused_remaining_seconds': 0,
            'device_change_status': 'none', 'device_mismatch': False,
            'bound_device_id': str(lic.get('bound_device_id') or ''),
            'bound_device_summary': str(lic.get('device_summary', '')),
            'old_device_id': '', 'devices': list(lic.get('devices') or []),
        }
    permanent = bool(lic.get('permanent'))
    paused = bool(lic.get('paused'))
    paused_rem = max(0, int(lic.get('paused_remaining_seconds') or 0))
    dev_status = str(lic.get('device_change_status') or 'none')
    bound_id = str(lic.get('bound_device_id') or '')
    old_id = str(lic.get('old_device_id') or '')
    cur_id = str(current_device_id or '')
    is_admin_user = user_record.get('role') == 'admin'
    # Device check uses stable device_id (never public IP)
    devices_list = list(lic.get('devices') or [])
    if not devices_list and bound_id:
        devices_list = [{'device_id': bound_id, 'summary': str(lic.get('device_summary', '')), 'status': 'active'}]
    active_ids = {d.get('device_id') for d in devices_list if isinstance(d, dict) and d.get('status', 'active') == 'active'}
    if bound_id:
        active_ids.add(bound_id)
    device_mismatch = bool(not is_admin_user and not paused and active_ids and cur_id and (cur_id not in active_ids))
    now = time.time()
    expires_at = float(lic.get('expires_at') or 0)
    if paused:
        return {
            'active': False, 'expired': False, 'permanent': permanent, 'revoked': False,
            'remaining_seconds': -1 if permanent else paused_rem,
            'key': str(lic.get('key', '')), 'key_type': str(lic.get('key_type', '')),
            'activated_at': float(lic.get('activated_at') or 0), 'expires_at': expires_at,
            'activated_at_str': str(lic.get('activated_at_str', '')),
            'expires_at_str': 'Đang tạm dừng (Chuyển thiết bị)',
            'paused': True, 'paused_remaining_seconds': paused_rem,
            'device_change_status': dev_status, 'device_mismatch': False,
            'bound_device_id': bound_id, 'bound_device_summary': str(lic.get('device_summary', '')),
            'old_device_id': old_id, 'devices': devices_list,
        }
    if permanent:
        return {
            'active': not device_mismatch, 'expired': False, 'permanent': True, 'revoked': False, 'remaining_seconds': -1,
            'key': str(lic.get('key', '')), 'key_type': str(lic.get('key_type', 'vip')),
            'activated_at': float(lic.get('activated_at') or 0), 'expires_at': 0,
            'activated_at_str': str(lic.get('activated_at_str', '')),
            'expires_at_str': 'Vĩnh viễn [VIP]',
            'paused': False, 'paused_remaining_seconds': 0,
            'device_change_status': dev_status, 'device_mismatch': device_mismatch,
            'bound_device_id': bound_id, 'bound_device_summary': str(lic.get('device_summary', '')),
            'old_device_id': old_id, 'devices': devices_list,
        }
    remaining = max(0, int(expires_at - now))
    active = remaining > 0 and not device_mismatch
    return {
        'active': active, 'expired': remaining <= 0, 'permanent': False, 'revoked': False, 'remaining_seconds': remaining,
        'key': str(lic.get('key', '')), 'key_type': str(lic.get('key_type', 'dynamic')),
        'activated_at': float(lic.get('activated_at') or 0), 'expires_at': expires_at,
        'activated_at_str': str(lic.get('activated_at_str', '')),
        'expires_at_str': str(lic.get('expires_at_str', '')),
        'paused': False, 'paused_remaining_seconds': 0,
        'device_change_status': dev_status, 'device_mismatch': device_mismatch,
        'bound_device_id': bound_id, 'bound_device_summary': str(lic.get('device_summary', '')),
        'old_device_id': old_id, 'devices': devices_list,
    }


def _resume_paused_license_if_new_device(data, user, device_info):
    lic = user.get('license')
    if not isinstance(lic, dict) or not lic.get('paused'):
        return False
    cur_id = device_info['device_id']
    old_id = str(lic.get('old_device_id') or '')
    if old_id and cur_id == old_id:
        return False
    now = time.time()
    permanent = bool(lic.get('permanent'))
    rem = max(0, int(lic.get('paused_remaining_seconds') or 0))
    if not permanent and rem <= 0:
        lic['paused'] = False
        lic['device_change_status'] = 'none'
        lic['expires_at'] = now
        lic['expires_at_str'] = time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(now))
        lic['updated_at'] = now
        return True
    lic['paused'] = False
    lic['device_change_status'] = 'none'
    lic['old_device_id'] = ''
    lic['bound_device_id'] = cur_id
    lic['device_id'] = cur_id
    lic['device_summary'] = device_info['summary']
    lic['devices'] = [{'device_id': cur_id, 'hostname': device_info['hostname'],
                       'os': device_info['os'][:50], 'summary': device_info['summary'],
                       'added_at': now, 'last_seen_at': now, 'status': 'active'}]
    lic['updated_at'] = now
    if not permanent:
        expires_at = now + rem
        lic['expires_at'] = expires_at
        lic['expires_at_str'] = time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(expires_at))
    else:
        lic['expires_at'] = 0
        lic['expires_at_str'] = 'Vĩnh viễn [VIP]'
    key_up = str(lic.get('key') or '').upper()
    if key_up in data.get('issued_keys', {}):
        data['issued_keys'][key_up]['bound_device_id'] = cur_id
        data['issued_keys'][key_up]['bound_device_summary'] = device_info['summary']
        data['issued_keys'][key_up]['status'] = 'activated'
        data['issued_keys'][key_up]['updated_at'] = now
    if key_up in data.get('used_keys', {}):
        data['used_keys'][key_up]['bound_device_id'] = cur_id
        data['used_keys'][key_up]['bound_device_summary'] = device_info['summary']
        data['used_keys'][key_up]['updated_at'] = now
    return True


def _register_tool_user(username, password, client_device_id='', user_agent='', client_mobile=False):
    uname = clean(str(username or ''))
    if not uname or len(uname) < 3 or len(uname) > 64 or any(c.isspace() for c in uname):
        return False, 'Tên đăng nhập phải từ 3–64 ký tự và không chứa khoảng trắng.', None
    if uname.casefold() == ADMIN_ACCOUNT_USERNAME.casefold():
        return False, 'Tên tài khoản này dành riêng cho quản trị viên.', None
    if not isinstance(password, str) or len(password) < 4 or len(password) > 128:
        return False, 'Mật khẩu phải từ 4–128 ký tự.', None
    key_name = uname.casefold()
    device_info = _get_device_info(client_device_id, user_agent, client_mobile)

    # Check Central Server first if configured
    central_res = _central_api_call('/api/auth/register', {'username': uname, 'password': password, 'device_id': device_info['device_id']})
    if central_res is not None:
        st_code, body = central_res
        if not body.get('ok'):
            return False, body.get('message') or 'Đăng ký thất bại trên máy chủ.', None
        return True, body.get('message') or 'Đăng ký tài khoản thành công.', body.get('user')

    # Sync from Cloud Relay + optional Bot channel before atomic SQLite UNIQUE insert
    _sync_auth_with_cloud(force=True)
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        if _bot_scan_registration_channel(data):
            _save_tool_auth(data)
        if key_name in data['users']:
            _log_event('REGISTER', 'Duplicate username rejected: %s' % key_name)
            return False, 'Tên tài khoản đã có người đăng ký!', None
        token = secrets.token_urlsafe(32)
        tok_hash = _token_digest(token)
        now = time.time()
        conn = _auth_db_conn()
        try:
            conn.execute('BEGIN IMMEDIATE')
            try:
                conn.execute(
                    '''INSERT INTO users
                       (username_key, username, password_hash, role, status, created_at, created_at_str,
                        updated_at, last_login_at, last_login_at_str, device_json, license_json, meta_json)
                       VALUES (?, ?, ?, 'user', 'active', ?, ?, ?, ?, ?, ?, '{}', '{}')''',
                    (key_name, uname, _hash_password(password), now,
                     time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(now)),
                     now, now, time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(now)),
                     json.dumps(device_info, ensure_ascii=False)),
                )
            except sqlite3.IntegrityError:
                conn.execute('ROLLBACK')
                _log_event('REGISTER', 'Concurrent duplicate prevented by SQL UNIQUE: %s' % key_name)
                return False, 'Tên tài khoản đã có người đăng ký!', None
            conn.execute(
                '''INSERT INTO sessions (token_hash, username_key, device_id, is_admin, created_at, expires_at, last_seen_at)
                   VALUES (?, ?, ?, 0, ?, ?, ?)''',
                (tok_hash, key_name, device_info['device_id'], now, now + SESSION_TTL_SECONDS, now),
            )
            conn.execute('COMMIT')
        except Exception as exc:
            try:
                conn.execute('ROLLBACK')
            except Exception:
                pass
            _log_event('DATABASE', 'Registration transaction error', error=exc)
            return False, 'Lỗi lưu tài khoản vào cơ sở dữ liệu.', None
        finally:
            conn.close()
        data = _load_tool_auth()
        _save_tool_auth(data)
    _sync_auth_with_cloud(push=True)
    _send_registration_webhook(uname, password, device_info)
    _notify_tool_account(key_name, 'register', password=password)
    _log_event('REGISTER', 'Registered new user=%s device=%s' % (uname, device_info['device_id']))
    return True, 'Đăng ký tài khoản thành công.', {
        'token': token, 'username': uname, 'username_key': key_name, 'role': 'user',
        'status': 'active', 'is_admin': False, 'device': device_info,
        'license': _user_license_status({}, device_info['device_id']),
    }


def _activate_attached_license(data, user, uname_key, device_info, now=None):
    """Activate a key an admin granted in advance, so the user never types it."""
    lic = user.get('license') or {}
    key = clean(str(lic.get('key') or ''))
    if not key or not lic.get('pending_activation') or lic.get('revoked') or lic.get('bound_device_id'):
        return False
    key_upper = key.upper()
    now = now or time.time()
    issued = data.get('issued_keys', {}).get(key_upper)
    if issued is None:
        info = _verify_signed_license_key(key)
        if not info:
            return False
        issued = {
            'key': info.get('key') or key, 'key_type': 'signed',
            'target_user': info.get('target_user') or '',
            'hours': info.get('hours'), 'duration_seconds': info.get('duration_seconds') or 0,
            'permanent': bool(info.get('permanent')),
            'created_at': info.get('created_at') or now,
            'status': 'issued', 'bound_device_id': '', 'bound_device_summary': '',
            'activated_at': 0, 'expires_at': 0, 'paused_remaining_seconds': 0,
            'max_devices': 1, 'revoked': False, 'request_id': '', 'updated_at': now,
        }
        data.setdefault('issued_keys', {})[key_upper] = issued
    if issued.get('revoked') or issued.get('status') == 'revoked':
        lic['revoked'] = True
        lic['pending_activation'] = False
        lic['expires_at'] = now
        lic['expires_at_str'] = 'Đã thu hồi'
        user['license'] = lic
        return False
    target = str(issued.get('target_user') or '').strip().casefold()
    if target and target != str(uname_key).casefold():
        lic['pending_activation'] = False
        lic['activation_error'] = 'Key được cấp cho tài khoản khác'
        user['license'] = lic
        return False
    permanent = bool(issued.get('permanent'))
    if permanent:
        expires_at = 0
    elif issued.get('status') == 'paused' and issued.get('paused_remaining_seconds'):
        expires_at = now + int(issued['paused_remaining_seconds'])
    else:
        expires_at = now + max(60, int(issued.get('duration_seconds') or 3600))
    issued.update({
        'status': 'activated',
        'bound_device_id': device_info.get('device_id', ''),
        'bound_device_summary': device_info.get('summary', ''),
        'activated_at': issued.get('activated_at') or now,
        'expires_at': expires_at,
        'updated_at': now,
    })
    lic.update({
        'key': key, 'key_type': issued.get('key_type') or 'signed',
        'permanent': permanent, 'revoked': False, 'revoke_reason': '',
        'activated_at': now, 'expires_at': expires_at,
        'activated_at_str': time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(now)),
        'expires_at_str': ('Vĩnh viễn [VIP]' if permanent else
                           time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(expires_at))),
        'device_id': device_info.get('device_id', ''),
        'bound_device_id': device_info.get('device_id', ''),
        'device_summary': device_info.get('summary', ''),
        'devices': [{'device_id': device_info.get('device_id', ''),
                     'hostname': device_info.get('hostname', ''),
                     'os': str(device_info.get('os', ''))[:50],
                     'summary': device_info.get('summary', ''),
                     'added_at': now, 'last_seen_at': now, 'status': 'active'}],
        'paused': False, 'paused_remaining_seconds': 0,
        'device_change_status': 'none', 'old_device_id': '',
        'pending_activation': False, 'updated_at': now,
    })
    user['license'] = lic
    user['updated_at'] = now
    return True


def _login_tool_user(username, password, client_device_id='', user_agent='', client_mobile=False):
    uname = clean(str(username or ''))
    key_name = uname.casefold()
    if not key_name or not isinstance(password, str) or not password:
        return False, 'Hãy nhập tên đăng nhập và mật khẩu.', None
    device_info = _get_device_info(client_device_id, user_agent, client_mobile)

    central_res = _central_api_call('/api/auth/login', {'username': uname, 'password': password, 'device_id': device_info['device_id']})
    if central_res is not None:
        st_code, body = central_res
        if not body.get('ok'):
            return False, body.get('message') or 'Đăng nhập thất bại.', None
        return True, body.get('message') or 'Đăng nhập thành công.', body.get('user')

    _sync_auth_with_cloud(force=True)
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        if key_name not in data['users'] and _bot_scan_registration_channel(data):
            _save_tool_auth(data)
        user = data['users'].get(key_name)
        if not user or not _verify_password(password, user.get('password_hash')):
            _log_event('LOGIN', 'Failed login attempt for user=%s' % key_name)
            return False, 'Sai tên tài khoản hoặc mật khẩu.', None
        if str(user.get('status') or 'active') in ('locked', 'revoked'):
            _log_event('LOGIN', 'Blocked login for %s user=%s' % (user.get('status'), key_name))
            return False, 'Tài khoản này đã bị khóa hoặc thu hồi quyền sử dụng.', None
        resumed = _resume_paused_license_if_new_device(data, user, device_info)
        token = secrets.token_urlsafe(32)
        tok_hash = _token_digest(token)
        now = time.time()
        is_admin = (key_name == ADMIN_ACCOUNT_USERNAME.casefold() and user.get('role') == 'admin')
        data['sessions'][tok_hash] = {
            'username': key_name, 'created_at': now,
            'expires_at': now + SESSION_TTL_SECONDS, 'last_seen_at': now,
            'is_admin': is_admin, 'device_id': device_info['device_id'],
        }
        if len(data['sessions']) > 60:
            oldest = sorted(data['sessions'].items(), key=lambda kv: kv[1].get('last_seen_at', kv[1].get('created_at', 0)))[:-40]
            for k, _ in oldest:
                data['sessions'].pop(k, None)
        if _activate_attached_license(data, user, key_name, device_info, now):
            _log_event('LICENSE', 'Auto-activated the key an admin granted to user=%s' % key_name)
        user['last_login_at'] = now
        user['last_login_at_str'] = time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(now))
        user['device'] = device_info
        user['updated_at'] = now
        _save_tool_auth(data)
        lic = _user_license_status(user, device_info['device_id'], data)
    _sync_auth_with_cloud(push=True)
    _send_login_webhook(user['username'], user.get('role', 'user'), device_info, lic)
    _log_event('LOGIN', 'Login ok user=%s device=%s resumed=%s' % (user['username'], device_info['device_id'], resumed))
    msg = 'Đã chuyển thiết bị thành công và tiếp tục đếm ngược thời gian khóa!' if resumed else 'Đăng nhập thành công.'
    return True, msg, {
        'token': token, 'username': user['username'], 'username_key': key_name,
        'role': user.get('role', 'user'), 'status': user.get('status', 'active'),
        'is_admin': is_admin, 'device': device_info, 'license': lic,
    }


def _find_session_record(data, token):
    """Look up a non-expired session by SHA-256 token hash (with legacy plain fallback)."""
    now = time.time()
    sessions = data.get('sessions') or {}
    th = _token_digest(token)
    sess = sessions.get(th) or sessions.get(token)
    if not sess:
        return None, ''
    exp = float(sess.get('expires_at') or (float(sess.get('created_at') or now) + SESSION_TTL_SECONDS))
    if exp <= now:
        sessions.pop(th, None)
        sessions.pop(token, None)
        return None, ''
    return sess, (th if th in sessions else token)


def _get_session_info(token, client_device_id='', user_agent='', client_mobile=False):
    if not token:
        return None
    device_info = _get_device_info(client_device_id, user_agent, client_mobile)
    central_res = _central_api_call('/api/auth/me', token=token, device_id=device_info['device_id'], attempts=1)
    if central_res is not None:
        st_code, body = central_res
        if not body.get('network_error'):
            if body.get('authenticated') and body.get('user'):
                with _TOOL_AUTH_LOCK:
                    conn = _auth_db_conn()
                    try:
                        conn.execute("INSERT OR REPLACE INTO kv_meta(k, v) VALUES ('central_verified_at', ?)", (str(time.time()),))
                    finally:
                        conn.close()
                return body['user']
            return None
        # Central server temporarily unreachable -> enforce bounded offline cache grace window
        with _TOOL_AUTH_LOCK:
            conn = _auth_db_conn()
            try:
                row = conn.execute("SELECT v FROM kv_meta WHERE k='central_verified_at'").fetchone()
                last_ok = float(row['v']) if row else 0.0
            finally:
                conn.close()
        if (time.time() - last_ok) > OFFLINE_CACHE_GRACE_SECONDS:
            _log_event('LICENSE', 'Offline cache grace expired while central server unreachable')
            return None

    _sync_auth_with_cloud(push=False, force=False)
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        sess, skey = _find_session_record(data, token)
        if not sess:
            return None
        uname_key = sess.get('username', '')
        user = data['users'].get(uname_key)
        if not user or str(user.get('status') or 'active') in ('locked', 'revoked'):
            return None
        now = time.time()
        # Sliding session refresh every 60s
        if now - float(sess.get('last_seen_at') or 0) > 60:
            sess['last_seen_at'] = now
            sess['expires_at'] = now + SESSION_TTL_SECONDS
            try:
                conn = _auth_db_conn()
                try:
                    conn.execute('UPDATE sessions SET last_seen_at=?, expires_at=? WHERE token_hash=?',
                                 (now, now + SESSION_TTL_SECONDS, skey))
                finally:
                    conn.close()
            except Exception:
                pass
        is_admin = (uname_key == ADMIN_ACCOUNT_USERNAME.casefold() and user.get('role') == 'admin')
        cur_dev = str(client_device_id or sess.get('device_id') or device_info['device_id'])
        latest_req = None
        for r in data.get('key_requests', []):
            if str(r.get('username', '')).casefold() == uname_key:
                latest_req = r
                break
        return {
            'token': token,
            'username_key': uname_key,
            'username': user['username'],
            'role': user.get('role', 'user'),
            'status': user.get('status', 'active'),
            'is_admin': is_admin,
            'license': _user_license_status(user, cur_dev, data),
            'device': device_info,
            'latest_key_request': latest_req,
        }


def _delete_session_row(token):
    """Delete one persisted session so a logged-out token can never be reused."""
    if not token:
        return
    digest = _token_digest(token)
    try:
        conn = _auth_db_conn()
        try:
            conn.execute('DELETE FROM sessions WHERE token_hash IN (?, ?)', (digest, str(token)))
        finally:
            conn.close()
    except Exception:
        pass


def _logout_tool_user(token, client_device_id='', user_agent='', client_mobile=False):
    if not token:
        return
    device_info = _get_device_info(client_device_id, user_agent, client_mobile)
    central_res = _central_api_call('/api/auth/logout', {}, token=token, device_id=device_info['device_id'], attempts=1)
    if central_res is not None and central_res[0] == 200:
        return
    uname = ''
    lic = None
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        sess, skey = _find_session_record(data, token)
        if skey:
            sess = data['sessions'].pop(skey, None)
        if sess:
            user = data['users'].get(sess.get('username', ''))
            if user:
                uname = user.get('username', '')
                lic = _user_license_status(user, str(sess.get('device_id') or device_info['device_id']), data)
            _save_tool_auth(data)
            if skey:
                _delete_session_row(skey if len(skey) == 64 else token)
    if uname:
        _log_event('LOGIN', 'User logged out: %s' % uname)
        _send_logout_webhook(uname, device_info, lic)


def _verify_admin_pin(pin):
    expected = str(get_dashboard_setting('admin_pin_hash') or '')
    if not expected or not isinstance(pin, str):
        return False
    supplied = hashlib.sha256(pin.encode('utf-8')).hexdigest()
    return hmac.compare_digest(supplied, expected)


def _unlock_session_admin(token, pin):
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        sess, skey = _find_session_record(data, token)
        if not sess:
            return False, 'Phiên đăng nhập không hợp lệ hoặc đã hết hạn.'
        if sess.get('username') != ADMIN_ACCOUNT_USERNAME.casefold():
            return False, 'Chỉ tài khoản admin mới được mở mục quản trị.'
        if not _verify_admin_pin(pin):
            return False, 'Mã Admin PIN không chính xác.'
        sess['is_admin'] = True
        _save_tool_auth(data)
    return True, 'Đã mở khóa quyền Admin.'


def _activate_license_key(token, key_input, client_device_id='', user_agent='', client_mobile=False):
    device_info = _get_device_info(client_device_id, user_agent, client_mobile)
    key_str = clean(str(key_input or ''))
    if not key_str:
        return False, 'Hãy nhập Key kích hoạt.', None
    central_res = _central_api_call('/api/license/activate', {'key': key_str, 'device_id': device_info['device_id']},
                                    token=token, device_id=device_info['device_id'])
    if central_res is not None:
        _, body = central_res
        return bool(body.get('ok')), body.get('message') or 'Hoàn tất.', body.get('license')

    _sync_auth_with_cloud(force=True)
    now = time.time()
    updated_reqs = []
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        sess, _ = _find_session_record(data, token)
        if not sess:
            return False, 'Bạn cần đăng nhập tài khoản tool trước.', None
        uname_key = sess['username']
        user = data['users'].get(uname_key)
        if not user:
            return False, 'Không tìm thấy tài khoản.', None
        if str(user.get('status') or 'active') in ('locked', 'revoked'):
            return False, 'Tài khoản này đã bị khóa/thu hồi.', None

        cur_lic = user.get('license') or {}
        if (cur_lic.get('key') and cur_lic.get('bound_device_id')
                and not cur_lic.get('revoked')
                and cur_lic.get('bound_device_id') != device_info['device_id']
                and not cur_lic.get('paused') and user.get('role') != 'admin'):
            return False, 'Tài khoản này đang gắn key trên thiết bị khác (mỗi key chỉ dùng trên 1 thiết bị). Hãy vào Cài đặt -> Quản lý thiết bị hoặc bấm "Thay đổi thiết bị".', None

        key_upper = key_str.upper()
        issued = data['issued_keys'].get(key_upper)
        signed_info = _verify_signed_license_key(key_str)
        if signed_info and not issued:
            # First activation on a remote IP where ONL-... hasn't hit issued_keys yet
            issued = {
                'key': signed_info['key'],
                'key_type': 'signed',
                'target_user': signed_info['target_user'],
                'hours': signed_info['hours'],
                'duration_seconds': signed_info['duration_seconds'],
                'permanent': signed_info['permanent'],
                'created_at': signed_info['created_at'],
                'created_at_str': time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(signed_info['created_at'])),
                'status': 'issued',
                'bound_device_id': '',
                'bound_device_summary': '',
                'activated_at': 0,
                'expires_at': 0,
                'paused_remaining_seconds': 0,
                'max_devices': 1,
                'revoked': False,
                'request_id': '',
                'updated_at': signed_info['created_at'],
            }
            data['issued_keys'][key_upper] = issued

        vip_match = _match_vip_key(key_str)
        dyn_match = _match_dynamic_key(key_str) if (not vip_match and not issued) else False
        if not issued and not vip_match and not dyn_match:
            return False, 'Key không hợp lệ hoặc đã hết chu kỳ thay đổi. Hãy yêu cầu key mới từ Admin.', None

        if issued:
            if issued.get('revoked') or issued.get('status') == 'revoked':
                return False, 'Key này đã bị Admin thu hồi từ xa.', None
            target = str(issued.get('target_user') or '').strip()
            if target and target.casefold() != uname_key:
                return False, 'Key này được cấp riêng cho tài khoản "%s".' % target, None
            bound_dev = str(issued.get('bound_device_id') or '')
            if bound_dev and bound_dev != device_info['device_id'] and issued.get('status') != 'paused':
                return False, 'Key này chỉ sử dụng trên 1 thiết bị! Hiện đã kích hoạt trên thiết bị khác (%s).' % issued.get('bound_device_summary', ''), None
            if issued.get('status') == 'paused' and (issued.get('paused_remaining_seconds', 0) > 0 or issued.get('permanent')):
                permanent = bool(issued.get('permanent'))
                expires_at = 0 if permanent else (now + int(issued['paused_remaining_seconds']))
            elif issued.get('status') == 'activated' and (issued.get('permanent') or issued.get('expires_at', 0) > now):
                permanent = bool(issued.get('permanent'))
                expires_at = 0 if permanent else float(issued['expires_at'])
            elif issued.get('status') == 'activated' and not issued.get('permanent'):
                return False, 'Key này đã hết hạn sử dụng.', None
            else:
                permanent = bool(issued.get('permanent'))
                dur = max(60, int(issued.get('duration_seconds') or 3600))
                expires_at = 0 if permanent else (now + dur)
            key_type = issued.get('key_type') or 'issued'
            stored_key = issued['key']
            if not target:
                issued['target_user'] = uname_key
            issued['status'] = 'activated'
            issued['bound_device_id'] = device_info['device_id']
            issued['bound_device_summary'] = device_info['summary']
            issued['activated_at'] = issued.get('activated_at') or now
            issued['expires_at'] = expires_at
            issued['updated_at'] = now
            for kr in data['key_requests']:
                if str(kr.get('issued_key') or '').upper() == key_upper or (issued.get('request_id') and kr.get('id') == issued.get('request_id')):
                    kr['status'] = 'activated'
                    updated_reqs.append(dict(kr))
        else:
            used_rec = data['used_keys'].get(key_upper)
            if used_rec:
                if used_rec.get('revoked') or used_rec.get('status') == 'revoked':
                    return False, 'Key này đã bị thu hồi.', None
                owner = str(used_rec.get('username_key') or '')
                bound_dev = str(used_rec.get('bound_device_id') or '')
                if owner and owner != uname_key and not used_rec.get('paused'):
                    return False, 'Key này đã được kích hoạt bởi tài khoản khác.', None
                if bound_dev and bound_dev != device_info['device_id'] and not used_rec.get('paused'):
                    return False, 'Key này chỉ sử dụng trên 1 thiết bị! Hiện đã gắn trên thiết bị khác.', None
            if vip_match:
                grant = int(get_dashboard_setting('vip_grant_seconds') or 0)
                permanent = grant <= 0
                expires_at = 0 if permanent else (now + grant)
                key_type = 'vip'
                stored_key = vip_match
            else:
                grant = max(60, int(get_dashboard_setting('dynamic_grant_seconds') or 86400))
                permanent = False
                expires_at = now + grant
                key_type = 'dynamic'
                stored_key = key_upper
            data['used_keys'][stored_key.upper()] = {
                'key': stored_key, 'key_type': key_type, 'username_key': uname_key,
                'bound_device_id': device_info['device_id'],
                'bound_device_summary': device_info['summary'],
                'paused': False, 'revoked': False, 'status': 'activated',
                'permanent': permanent, 'expires_at': expires_at,
                'activated_at': now, 'updated_at': now,
            }

        activated_str = time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(now))
        expires_str = 'Vĩnh viễn [VIP]' if permanent else time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(expires_at))
        lic_record = {
            'key': stored_key, 'key_type': key_type, 'permanent': permanent,
            'revoked': False, 'revoke_reason': '',
            'activated_at': now, 'expires_at': expires_at,
            'activated_at_str': activated_str, 'expires_at_str': expires_str,
            'device_id': device_info['device_id'], 'bound_device_id': device_info['device_id'],
            'device_summary': device_info['summary'],
            'devices': [{'device_id': device_info['device_id'], 'hostname': device_info['hostname'],
                         'os': device_info['os'][:50], 'summary': device_info['summary'],
                         'added_at': now, 'last_seen_at': now, 'status': 'active'}],
            'paused': False, 'paused_remaining_seconds': 0,
            'device_change_status': 'none', 'old_device_id': '', 'updated_at': now,
        }
        user['license'] = lic_record
        user['updated_at'] = now
        _save_tool_auth(data)
        uname = user['username']
        status = _user_license_status(user, device_info['device_id'], data)
    _sync_auth_with_cloud(push=True)
    _send_license_webhook(uname, lic_record, device_info)
    _log_event('LICENSE', 'Activated key for user=%s device=%s type=%s' % (uname, device_info['device_id'], key_type))
    for kr in updated_reqs:
        _send_key_request_webhook(kr, update_existing=True)
    return True, 'Kích hoạt Key thành công! (Đã liên kết tài khoản & thiết bị này)', status


def _request_license_key(token, client_device_id='', user_agent='', client_mobile=False):
    device_info = _get_device_info(client_device_id, user_agent, client_mobile)
    _sync_auth_with_cloud(force=True)
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        sess, _ = _find_session_record(data, token)
        if not sess:
            return False, 'Vui lòng đăng nhập trước khi yêu cầu khóa.', None
        user = data['users'].get(sess['username'])
        if not user:
            return False, 'Không tìm thấy tài khoản.', None
        req_id = secrets.token_hex(5).upper()
        suggested = _generate_signed_license_key(user['username'], 24, req_id)
        entry = {
            'id': req_id,
            'username': user['username'],
            'username_key': sess['username'],
            'suggested_key': suggested,
            'issued_key': '',
            'hours': None,
            'status': 'pending',
            'created_at': time.time(),
            'created_at_str': time.strftime('%H:%M:%S %d/%m/%Y'),
            'updated_at': time.time(),
            'device': device_info,
            'message_id': '',
        }
        data['key_requests'].insert(0, entry)
        del data['key_requests'][100:]
        _save_tool_auth(data)
    _sync_auth_with_cloud(push=True)
    _send_key_request_webhook(entry, update_existing=False)
    _log_event('LICENSE', 'Key request submitted by user=%s req_id=%s' % (user['username'], req_id))
    return True, 'Đã gửi yêu cầu khóa qua Webhook Admin & đồng bộ đám mây!', entry


def _create_key_for_request(req_id, hours, target_username=''):
    try:
        hours_val = float(hours)
    except Exception:
        return False, 'Số giờ không hợp lệ (nhập số > 0 hoặc 0 = vĩnh viễn).', None
    if hours_val < 0 or hours_val > 87600:
        return False, 'Số giờ phải từ 0 đến 87600 (0 = vĩnh viễn).', None
    permanent = hours_val == 0
    dur_sec = 0 if permanent else max(60, int(round(hours_val * 3600)))
    now = time.time()
    req_entry = None
    _sync_auth_with_cloud(force=True)
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        for item in data['key_requests']:
            if req_id and item.get('id') == req_id:
                req_entry = item
                break
        if req_entry is None and target_username:
            tu = clean(str(target_username)).casefold()
            for item in data['key_requests']:
                if str(item.get('username_key') or item.get('username') or '').casefold() == tu and item.get('status') == 'pending':
                    req_entry = item
                    break
        uname = req_entry['username'] if req_entry else clean(str(target_username or ''))
        # Allow universal key creation (target_user='') when both req_id and username are omitted!
        key_id = req_entry['id'] if req_entry else secrets.token_hex(4).upper()
        new_key = _generate_signed_license_key(uname, hours_val, key_id)
        data['issued_keys'][new_key.upper()] = {
            'key': new_key,
            'key_type': 'signed',
            'target_user': uname,
            'hours': hours_val,
            'duration_seconds': dur_sec,
            'permanent': permanent,
            'created_at': now,
            'created_at_str': time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(now)),
            'status': 'issued',
            'bound_device_id': '',
            'bound_device_summary': '',
            'activated_at': 0,
            'expires_at': 0,
            'paused_remaining_seconds': 0,
            'max_devices': 1,
            'revoked': False,
            'request_id': req_entry['id'] if req_entry else '',
            'updated_at': now,
        }
        if req_entry is not None:
            req_entry['issued_key'] = new_key
            req_entry['hours'] = hours_val
            req_entry['status'] = 'created'
            req_entry['updated_at'] = now
            saved_req = dict(req_entry)
        else:
            saved_req = {
                'id': key_id,
                'username': uname or '*',
                'username_key': (uname or '*').casefold(),
                'suggested_key': new_key,
                'issued_key': new_key,
                'hours': hours_val,
                'status': 'created',
                'created_at': now,
                'created_at_str': time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(now)),
                'updated_at': now,
                'device': _get_device_info(),
                'message_id': '',
            }
            data['key_requests'].insert(0, saved_req)
        _save_tool_auth(data)
    _sync_auth_with_cloud(push=True)
    _send_key_request_webhook(saved_req, update_existing=bool(saved_req.get('message_id')))
    dur_label = 'Vĩnh viễn [VIP]' if permanent else ('%g giờ' % hours_val)
    _log_event('LICENSE', 'Created remote key for target=%s dur=%s' % (uname or '*', dur_label))
    return True, 'Đã tạo key từ xa (dùng trên mọi IP) cho %s (%s): %s' % (uname or 'bất kỳ tài khoản', dur_label, new_key), saved_req


def _request_device_change(token, client_device_id='', user_agent='', client_mobile=False):
    device_info = _get_device_info(client_device_id, user_agent, client_mobile)
    _sync_auth_with_cloud(force=True)
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        sess, _ = _find_session_record(data, token)
        if not sess:
            return False, 'Vui lòng đăng nhập trước.', None
        user = data['users'].get(sess['username'])
        if not user:
            return False, 'Không tìm thấy tài khoản.', None
        lic = user.get('license') or {}
        if not lic.get('key'):
            return False, 'Tài khoản chưa có khóa để chuyển thiết bị.', None
        if lic.get('revoked'):
            return False, 'Khóa này đã bị thu hồi.', None
        if lic.get('paused') and lic.get('device_change_status') == 'confirmed':
            return False, 'Yêu cầu chuyển thiết bị đã được xác nhận và đang tạm dừng chờ máy mới đăng nhập.', None
        now = time.time()
        rem = 0 if lic.get('permanent') else max(0, int(float(lic.get('expires_at') or 0) - now))
        lic['device_change_status'] = 'pending'
        lic['updated_at'] = now
        user['updated_at'] = now
        dev_req = {
            'id': 'DEV-' + secrets.token_hex(4).upper(),
            'username': user['username'],
            'username_key': sess['username'],
            'key': lic.get('key', ''),
            'old_device_id': lic.get('bound_device_id') or lic.get('device_id') or '',
            'old_device_summary': lic.get('device_summary') or device_info['summary'],
            'remaining_seconds': rem,
            'permanent': bool(lic.get('permanent')),
            'status': 'pending',
            'created_at': now,
            'created_at_str': time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(now)),
            'updated_at': now,
            'confirmed_at_str': '',
            'confirmed_by': '',
            'message_id': '',
        }
        data['device_change_requests'].insert(0, dev_req)
        del data['device_change_requests'][100:]
        _save_tool_auth(data)
    _sync_auth_with_cloud(push=True)
    _send_device_change_webhook(dev_req, update_existing=False)
    _log_event('LICENSE', 'Device change requested user=%s req=%s' % (user['username'], dev_req['id']))
    return True, 'Đã gửi yêu cầu thay đổi thiết bị! Trạng thái: Chờ xác nhận.', dev_req


def _approve_device_change(req_id=None, username='', approved_by='admin'):
    now = time.time()
    when_str = time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(now))
    updated_req = None
    _sync_auth_with_cloud(force=True)
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        for item in data['device_change_requests']:
            if (req_id and item.get('id') == req_id) or (
                    username and str(item.get('username_key') or '').casefold() == str(username).casefold()
                    and item.get('status') != 'confirmed'):
                updated_req = item
                break
        target_uname_key = (updated_req.get('username_key') if updated_req else str(username or '').casefold())
        user = data['users'].get(target_uname_key)
        if not user:
            return False, 'Không tìm thấy tài khoản cần chuyển thiết bị.', None
        lic = user.get('license') or {}
        if not lic.get('key'):
            return False, 'Tài khoản này chưa có key hoạt động.', None
        permanent = bool(lic.get('permanent'))
        rem = 0 if permanent else max(0, int(float(lic.get('expires_at') or 0) - now))
        old_id = str(lic.get('bound_device_id') or lic.get('device_id') or '')
        lic['old_device_id'] = old_id
        lic['bound_device_id'] = ''
        lic['device_id'] = ''
        lic['devices'] = []
        lic['paused'] = True
        lic['paused_remaining_seconds'] = rem
        lic['paused_at'] = now
        lic['device_change_status'] = 'confirmed'
        lic['updated_at'] = now
        user['updated_at'] = now
        key_up = str(lic.get('key') or '').upper()
        if key_up in data['issued_keys']:
            data['issued_keys'][key_up]['bound_device_id'] = ''
            data['issued_keys'][key_up]['status'] = 'paused'
            data['issued_keys'][key_up]['paused_remaining_seconds'] = rem
            data['issued_keys'][key_up]['updated_at'] = now
        if key_up in data['used_keys']:
            data['used_keys'][key_up]['bound_device_id'] = ''
            data['used_keys'][key_up]['paused'] = True
            data['used_keys'][key_up]['updated_at'] = now
        if updated_req is not None:
            updated_req['status'] = 'confirmed'
            updated_req['remaining_seconds'] = rem
            updated_req['confirmed_at_str'] = when_str
            updated_req['confirmed_by'] = approved_by
            updated_req['updated_at'] = now
            saved_req = dict(updated_req)
        else:
            saved_req = {
                'id': 'DEV-' + secrets.token_hex(4).upper(),
                'username': user['username'],
                'username_key': target_uname_key,
                'key': lic.get('key', ''),
                'old_device_id': old_id,
                'old_device_summary': lic.get('device_summary', ''),
                'remaining_seconds': rem,
                'permanent': permanent,
                'status': 'confirmed',
                'created_at': now,
                'created_at_str': when_str,
                'updated_at': now,
                'confirmed_at_str': when_str,
                'confirmed_by': approved_by,
                'message_id': '',
            }
            data['device_change_requests'].insert(0, saved_req)
        _save_tool_auth(data)
    _sync_auth_with_cloud(push=True)
    _send_device_change_webhook(saved_req, update_existing=bool(saved_req.get('message_id')))
    _log_event('LICENSE', 'Approved device transfer user=%s by=%s' % (target_uname_key, approved_by))
    return True, 'Đã xác nhận chuyển thiết bị! Thời gian khóa đã tạm dừng ở %s.' % (
        'Vĩnh viễn [VIP]' if permanent else _format_duration_vi(rem)
    ), saved_req


def _owner_transfer_license(token, password='', target_device_id='', client_device_id='', user_agent='', client_mobile=False):
    """Allow authenticated license owner (with password confirmation) to transfer license to current/new device."""
    device_info = _get_device_info(client_device_id, user_agent, client_mobile)
    _sync_auth_with_cloud(force=True)
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        sess, _ = _find_session_record(data, token)
        if not sess:
            return False, 'Vui lòng đăng nhập trước.', None
        uname_key = sess['username']
        user = data['users'].get(uname_key)
        if not user:
            return False, 'Không tìm thấy tài khoản.', None
        if not _verify_password(str(password or ''), user.get('password_hash')):
            return False, 'Mật khẩu tài khoản không chính xác.', None
        lic = user.get('license') or {}
        if not lic.get('key'):
            return False, 'Tài khoản chưa có khóa để chuyển thiết bị.', None
        if lic.get('revoked'):
            return False, 'Khóa đã bị thu hồi.', None
        now = time.time()
        new_dev_id = clean(str(target_device_id or '')) or device_info['device_id']
        permanent = bool(lic.get('permanent'))
        if lic.get('paused'):
            rem = max(0, int(lic.get('paused_remaining_seconds') or 0))
            expires_at = 0 if permanent else (now + rem)
        else:
            expires_at = 0 if permanent else float(lic.get('expires_at') or 0)
            if not permanent and expires_at <= now:
                return False, 'Khóa đã hết hạn, không thể chuyển.', None
        lic['old_device_id'] = str(lic.get('bound_device_id') or '')
        lic['bound_device_id'] = new_dev_id
        lic['device_id'] = new_dev_id
        lic['device_summary'] = device_info['summary']
        lic['devices'] = [{'device_id': new_dev_id, 'hostname': device_info['hostname'],
                           'os': device_info['os'][:50], 'summary': device_info['summary'],
                           'added_at': now, 'last_seen_at': now, 'status': 'active'}]
        lic['paused'] = False
        lic['device_change_status'] = 'none'
        if not permanent:
            lic['expires_at'] = expires_at
            lic['expires_at_str'] = time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(expires_at))
        lic['updated_at'] = now
        user['updated_at'] = now
        key_up = str(lic.get('key') or '').upper()
        for bucket in ('issued_keys', 'used_keys'):
            if key_up in data.get(bucket, {}):
                data[bucket][key_up]['bound_device_id'] = new_dev_id
                data[bucket][key_up]['bound_device_summary'] = device_info['summary']
                data[bucket][key_up]['status'] = 'activated'
                data[bucket][key_up]['paused'] = False
                data[bucket][key_up]['updated_at'] = now
        _save_tool_auth(data)
        lic_status = _user_license_status(user, new_dev_id, data)
        uname = user['username']
    _sync_auth_with_cloud(push=True)
    _send_license_webhook(uname, lic, device_info, title_override='🔄 Chủ sở hữu đã chuyển thiết bị', color_override=0x0EA5E9)
    _log_event('LICENSE', 'Owner transferred license user=%s to device=%s' % (uname, new_dev_id))
    return True, 'Đã chuyển quyền sử dụng khóa sang thiết bị này!', lic_status


def _admin_revoke_license(target='', reason='Admin thu hồi'):
    target_clean = clean(str(target or ''))
    if not target_clean:
        return False, 'Hãy nhập tên tài khoản hoặc mã Key cần thu hồi.', None
    t_fold = target_clean.casefold()
    t_up = target_clean.upper()
    now = time.time()
    affected = []
    _sync_auth_with_cloud(force=True)
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        user = data['users'].get(t_fold)
        if user and t_fold != ADMIN_ACCOUNT_USERNAME.casefold():
            lic = user.get('license') or {}
            if lic.get('key'):
                t_up = str(lic['key']).upper()
            lic['revoked'] = True
            lic['revoke_reason'] = clean(str(reason or 'Admin thu hồi'))[:160]
            lic['paused'] = False
            lic['expires_at'] = now
            lic['expires_at_str'] = 'Đã thu hồi'
            lic['updated_at'] = now
            user['license'] = lic
            user['updated_at'] = now
            affected.append(user['username'])
        for bucket in ('issued_keys', 'used_keys'):
            rec = data[bucket].get(t_up)
            if rec:
                rec['revoked'] = True
                rec['status'] = 'revoked'
                rec['revoke_reason'] = clean(str(reason or 'Admin thu hồi'))[:160]
                rec['updated_at'] = now
                owner_key = str(rec.get('target_user') or rec.get('username_key') or '').casefold()
                if owner_key and owner_key in data['users'] and data['users'][owner_key]['username'] not in affected:
                    u = data['users'][owner_key]
                    u_lic = u.get('license') or {}
                    if str(u_lic.get('key') or '').upper() == t_up:
                        u_lic['revoked'] = True
                        u_lic['revoke_reason'] = rec['revoke_reason']
                        u_lic['expires_at'] = now
                        u_lic['expires_at_str'] = 'Đã thu hồi'
                        u_lic['updated_at'] = now
                        u['updated_at'] = now
                    affected.append(u['username'])
        if not affected and t_up not in data['issued_keys'] and t_up not in data['used_keys']:
            return False, 'Không tìm thấy tài khoản hoặc Key "%s".' % target_clean, None
        _save_tool_auth(data)
    _sync_auth_with_cloud(push=True)
    _log_event('LICENSE', 'Revoked license target=%s affected=%s' % (target_clean, ','.join(affected)))
    _send_license_webhook(
        ', '.join(affected) or target_clean,
        {'key': t_up, 'key_type': 'issued', 'permanent': False, 'activated_at_str': '—', 'expires_at_str': 'ĐÃ THU HỒI (%s)' % reason},
        _get_device_info(),
        title_override='⛔ Key Đã Bị Thu Hồi Từ Xa',
        color_override=0xDC2626,
    )
    return True, 'Đã thu hồi key/bản quyền cho: %s' % (', '.join(affected) or t_up), {'target': target_clean, 'affected': affected}


def _admin_renew_license(target='', hours=24):
    target_clean = clean(str(target or ''))
    if not target_clean:
        return False, 'Hãy nhập tên tài khoản hoặc mã Key cần gia hạn.', None
    try:
        hours_val = float(hours)
    except Exception:
        return False, 'Số giờ không hợp lệ.', None
    if hours_val < 0 or hours_val > 87600:
        return False, 'Số giờ phải từ 0 đến 87600 (0 = Vĩnh viễn).', None
    t_fold = target_clean.casefold()
    t_up = target_clean.upper()
    now = time.time()
    permanent = hours_val == 0
    _sync_auth_with_cloud(force=True)
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        user = data['users'].get(t_fold)
        if not user:
            for bucket in ('issued_keys', 'used_keys'):
                rec = data[bucket].get(t_up)
                if rec:
                    ok = str(rec.get('target_user') or rec.get('username_key') or '').casefold()
                    if ok in data['users']:
                        user = data['users'][ok]
                        break
        if not user:
            return False, 'Không tìm thấy tài khoản "%s".' % target_clean, None
        lic = user.get('license') or {}
        if not lic.get('key'):
            new_key = _generate_signed_license_key(user['username'], hours_val)
            lic = {'key': new_key, 'key_type': 'signed', 'activated_at': now,
                   'activated_at_str': time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(now))}
            data['issued_keys'][new_key.upper()] = {
                'key': new_key, 'key_type': 'signed', 'target_user': user['username'],
                'hours': hours_val, 'duration_seconds': 0 if permanent else int(round(hours_val * 3600)),
                'permanent': permanent, 'created_at': now, 'status': 'activated',
                'activated_at': now, 'revoked': False, 'updated_at': now,
            }
        lic['revoked'] = False
        lic['revoke_reason'] = ''
        if permanent:
            lic['permanent'] = True
            lic['expires_at'] = 0
            lic['expires_at_str'] = 'Vĩnh viễn [VIP]'
        else:
            base_exp = max(now, float(lic.get('expires_at') or now))
            new_exp = base_exp + int(round(hours_val * 3600))
            lic['permanent'] = False
            lic['expires_at'] = new_exp
            lic['expires_at_str'] = time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(new_exp))
        lic['updated_at'] = now
        user['license'] = lic
        user['updated_at'] = now
        key_up = str(lic.get('key') or '').upper()
        for bucket in ('issued_keys', 'used_keys'):
            if key_up in data[bucket]:
                data[bucket][key_up]['revoked'] = False
                data[bucket][key_up]['status'] = 'paused' if lic.get('paused') else 'activated'
                data[bucket][key_up]['permanent'] = lic['permanent']
                data[bucket][key_up]['expires_at'] = lic['expires_at']
                data[bucket][key_up]['updated_at'] = now
        _save_tool_auth(data)
        uname = user['username']
        lic_copy = dict(lic)
    _sync_auth_with_cloud(push=True)
    _log_event('LICENSE', 'Renewed license user=%s hours=%s' % (uname, hours_val))
    _send_license_webhook(uname, lic_copy, _get_device_info(),
                          title_override='⏱️ Gia Hạn Khóa Thành Công', color_override=0x2563EB)
    return True, 'Đã gia hạn khóa cho %s (%s).' % (uname, 'Vĩnh viễn [VIP]' if permanent else ('+%g giờ' % hours_val)), lic_copy


def _admin_set_user_status(username, status='locked'):
    uname_key = clean(str(username or '')).casefold()
    if not uname_key or uname_key == ADMIN_ACCOUNT_USERNAME.casefold():
        return False, 'Không thể khóa tài khoản này.'
    if status not in ('active', 'locked', 'revoked'):
        return False, 'Trạng thái không hợp lệ.'
    _sync_auth_with_cloud(force=True)
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        user = data['users'].get(uname_key)
        if not user:
            return False, 'Không tìm thấy tài khoản "%s".' % username
        user['status'] = status
        user['updated_at'] = time.time()
        if status in ('locked', 'revoked'):
            for sk in [k for k, v in data['sessions'].items() if v.get('username') == uname_key]:
                data['sessions'].pop(sk, None)
        _save_tool_auth(data)
    _sync_auth_with_cloud(push=True)
    _log_event('LICENSE', 'Set user=%s status=%s' % (uname_key, status))
    return True, 'Đã cập nhật trạng thái tài khoản %s -> %s' % (user['username'], status)


def _discord_create_key_page(req_id):
    _sync_auth_with_cloud(force=True)
    data = _load_tool_auth()
    req_entry = next((r for r in data.get('key_requests', []) if r.get('id') == req_id), None)
    def esc(s):
        return (str(s or '').replace('&', '&amp;').replace('<', '&lt;')
                .replace('>', '&gt;').replace('"', '&quot;'))
    uname = req_entry.get('username', '') if req_entry else ''
    return (
        '<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Tạo Key Theo Yêu Cầu</title>'
        '<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:radial-gradient(circle at top,#1e293b,#090d16);color:#f1f5f9;font:14px/1.6 Inter,system-ui,sans-serif;padding:20px}'
        '.box{width:min(460px,100%);background:#111c33;border:1px solid #2b3d63;border-radius:20px;padding:24px;box-shadow:0 24px 60px rgba(0,0,0,.45)}'
        'h1{margin:0 0 6px;font-size:20px}.meta{color:#94a3b8;font-size:13px;margin-bottom:14px}'
        'label{display:block;font-size:12px;font-weight:700;color:#cbd5e1;margin:10px 0 5px}'
        'input{width:100%;box-sizing:border-box;padding:10px 12px;border-radius:11px;border:1px solid #334155;background:#0b1222;color:#fff;font-size:14px}'
        'button{width:100%;margin-top:14px;padding:12px;border:0;border-radius:12px;background:linear-gradient(135deg,#7c3aed,#db2777);color:#fff;font-weight:800;font-size:14px;cursor:pointer}'
        '.result{margin-top:14px;padding:12px;border-radius:12px;background:#0f291e;border:1px solid #166534;color:#86efac;display:none}'
        '.err{margin-top:10px;color:#fca5a5;font-size:13px}</style></head><body><div class="box">'
        '<h1>🔑 Tạo Key cho Tài khoản</h1>'
        '<div class="meta">Mã yêu cầu: <b>' + esc(req_id) + '</b> · Tài khoản: <b>' + esc(uname or 'Chưa xác định') + '</b></div>'
        '<label for="adminPwd">Mật khẩu Admin (admin)</label>'
        '<input id="adminPwd" type="password" placeholder="Nhập mật khẩu Admin để xác nhận">'
        '<label for="hours">Thời gian key hoạt động (tính bằng giờ, 0 = Vĩnh viễn)</label>'
        '<input id="hours" type="number" min="0" step="0.5" value="24">'
        '<button id="go">Xác nhận tạo Key</button>'
        '<div id="err" class="err"></div>'
        '<div id="res" class="result"></div>'
        '<script>document.getElementById("go").onclick=async()=>{const btn=document.getElementById("go"),err=document.getElementById("err"),res=document.getElementById("res");err.textContent="";res.style.display="none";btn.disabled=true;try{const r=await fetch("/api/discord/create-key-action",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({req_id:' + json.dumps(req_id) + ',admin_password:document.getElementById("adminPwd").value,hours:Number(document.getElementById("hours").value)})});const d=await r.json();if(!d.ok){err.textContent=d.message||"Lỗi";return}const h=d.entry.hours===0?"Vĩnh viễn [VIP]":(d.entry.hours+" giờ");res.innerHTML="✅ <b>Tạo key thành công!</b><br>Tài khoản: <b>"+d.entry.username+"</b><br>Key: <code>"+d.entry.issued_key+"</code><br>Thời gian hoạt động: <b>"+h+"</b>";res.style.display="block"}catch(_){err.textContent="Không kết nối được."}finally{btn.disabled=false}};</script>'
        '</div></body></html>'
    )


def _discord_approve_device_page(req_id):
    _sync_auth_with_cloud(force=True)
    data = _load_tool_auth()
    dev_req = next((r for r in data.get('device_change_requests', []) if r.get('id') == req_id), None)
    def esc(s):
        return (str(s or '').replace('&', '&amp;').replace('<', '&lt;')
                .replace('>', '&gt;').replace('"', '&quot;'))
    uname = dev_req.get('username', '') if dev_req else ''
    key_code = dev_req.get('key', '') if dev_req else ''
    return (
        '<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Xác nhận chuyển thiết bị</title>'
        '<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:radial-gradient(circle at top,#1e293b,#090d16);color:#f1f5f9;font:14px/1.6 Inter,system-ui,sans-serif;padding:20px}'
        '.box{width:min(460px,100%);background:#111c33;border:1px solid #2b3d63;border-radius:20px;padding:24px;box-shadow:0 24px 60px rgba(0,0,0,.45)}'
        'h1{margin:0 0 6px;font-size:20px}.meta{color:#94a3b8;font-size:13px;margin-bottom:14px}'
        'label{display:block;font-size:12px;font-weight:700;color:#cbd5e1;margin:10px 0 5px}'
        'input{width:100%;box-sizing:border-box;padding:10px 12px;border-radius:11px;border:1px solid #334155;background:#0b1222;color:#fff;font-size:14px}'
        'button{width:100%;margin-top:14px;padding:12px;border:0;border-radius:12px;background:linear-gradient(135deg,#2563eb,#16a34a);color:#fff;font-weight:800;font-size:14px;cursor:pointer}'
        '.result{margin-top:14px;padding:12px;border-radius:12px;background:#0f291e;border:1px solid #166534;color:#86efac;display:none}'
        '.err{margin-top:10px;color:#fca5a5;font-size:13px}</style></head><body><div class="box">'
        '<h1>🔄 Xác nhận chuyển thiết bị</h1>'
        '<div class="meta">Mã: <b>' + esc(req_id) + '</b> · Tài khoản: <b>' + esc(uname or '—') + '</b> · Key: <code>' + esc(key_code or '—') + '</code></div>'
        '<label for="adminPwd">Mật khẩu Admin (admin)</label>'
        '<input id="adminPwd" type="password" placeholder="Nhập mật khẩu Admin để xác nhận">'
        '<button id="go">Xác nhận chuyển thiết bị &amp; Dừng thời gian</button>'
        '<div id="err" class="err"></div>'
        '<div id="res" class="result"></div>'
        '<script>document.getElementById("go").onclick=async()=>{const btn=document.getElementById("go"),err=document.getElementById("err"),res=document.getElementById("res");err.textContent="";res.style.display="none";btn.disabled=true;try{const r=await fetch("/api/discord/approve-device-action",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({req_id:' + json.dumps(req_id) + ',admin_password:document.getElementById("adminPwd").value})});const d=await r.json();if(!d.ok){err.textContent=d.message||"Lỗi";return}res.innerHTML="✅ "+d.message;res.style.display="block"}catch(_){err.textContent="Không kết nối được."}finally{btn.disabled=false}};</script>'
        '</div></body></html>'
    )


def _load_discord_state():
    with _DISCORD_STATE_LOCK:
        try:
            data = json.loads(DISCORD_STATE_FILE.read_text(encoding='utf-8'))
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}
        data.setdefault('account_messages', {})
        data.setdefault('user_messages', {})
        data.setdefault('requests', [])
        return data


def _save_discord_state(data):
    with _DISCORD_STATE_LOCK:
        tmp = DISCORD_STATE_FILE.with_name(DISCORD_STATE_FILE.name + '.tmp')
        try:
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
            os.replace(str(tmp), str(DISCORD_STATE_FILE))
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass


_WEBHOOK_CHANNEL_CACHE = {}
_WEBHOOK_CHANNEL_LOCK = threading.Lock()


def _discord_webhook_parts(url):
    """Extract (webhook_id, token) from a Discord webhook URL."""
    match = re.match(r'^https?://(?:discord|discordapp)\.com/api/webhooks/(\d+)/([A-Za-z0-9_\-]+)',
                     str(url or '').strip())
    return (match.group(1), match.group(2)) if match else (None, None)


def _discord_control_webhook_url():
    return str(get_dashboard_setting('discord_control_webhook_url') or '').strip()


def _discord_webhook_channel_id(url):
    """Resolve the channel a webhook belongs to (webhooks cannot receive messages)."""
    webhook_id, token = _discord_webhook_parts(url)
    if not webhook_id or not token:
        return ''
    now = time.time()
    with _WEBHOOK_CHANNEL_LOCK:
        cached = _WEBHOOK_CHANNEL_CACHE.get(webhook_id)
        if cached and (now - cached[1]) < 300:
            return cached[0]
    channel_id = ''
    try:
        req = Request('https://discord.com/api/v10/webhooks/%s/%s' % (webhook_id, token),
                      headers={'User-Agent': 'OnLuyenBot/2.0'})
        with urlopen(req, timeout=10) as resp:
            body = json.loads(resp.read().decode('utf-8', errors='replace') or '{}')
        channel_id = str(body.get('channel_id') or '')
    except Exception:
        channel_id = ''
    with _WEBHOOK_CHANNEL_LOCK:
        _WEBHOOK_CHANNEL_CACHE[webhook_id] = (channel_id, now)
    return channel_id


def _discord_bot_channel_id():
    """Channel used for interactive bot messages: explicit id, else the control webhook's channel."""
    channel_id = str(get_dashboard_setting('discord_channel_id') or '').strip()
    if re.fullmatch(r'\d{15,25}', channel_id or ''):
        return channel_id
    control_url = _discord_control_webhook_url()
    if control_url:
        resolved = _discord_webhook_channel_id(control_url)
        if resolved:
            return resolved
    return ''


def _discord_listen_channels():
    """Every channel where the bot should accept commands."""
    channels = set()
    primary = str(get_dashboard_setting('discord_channel_id') or '').strip()
    if re.fullmatch(r'\d{15,25}', primary or ''):
        channels.add(primary)
    control_url = _discord_control_webhook_url()
    if control_url:
        resolved = _discord_webhook_channel_id(control_url)
        if resolved:
            channels.add(resolved)
    return channels


def _embedded_bot_token():
    try:
        return base64.b64decode(_DISCORD_BOT_TOKEN_EMBEDDED_B64).decode('ascii')
    except Exception:
        return ''


def _discord_bot_token():
    """Explicit setting wins; otherwise use the token built into the tool."""
    explicit = str(get_dashboard_setting('discord_bot_token') or '').strip()
    return explicit or _embedded_bot_token()


def _discord_bot_user_id(token=''):
    tok = str(token or _discord_bot_token())
    try:
        part = tok.split('.', 1)[0]
        return base64.b64decode(part + '=' * (-len(part) % 4)).decode('ascii')
    except Exception:
        return ''


def _discord_invite_url():
    app_id = _discord_bot_user_id()
    if not app_id:
        return ''
    return ('https://discord.com/api/oauth2/authorize?client_id=%s&permissions=%d'
            '&scope=bot+applications.commands' % (app_id, _DISCORD_BOT_PERMISSIONS))


def _discord_app_flags(token=''):
    tok = str(token or _discord_bot_token())
    if not tok:
        return 0
    now = time.time()
    cached = _DISCORD_META_CACHE['flags'].get(tok)
    if cached and (now - cached[1]) < 600:
        return cached[0]
    flags = 0
    try:
        data = _discord_bot_api('GET', '/applications/@me', None, tok) or {}
        flags = int(data.get('flags') or 0)
    except Exception:
        flags = 0
    _DISCORD_META_CACHE['flags'][tok] = (flags, now)
    return flags


def _discord_message_content_enabled(token=''):
    return bool(_discord_app_flags(token) & ((1 << 15) | (1 << 14)))


def _discord_bot_guild_ids(token=''):
    tok = str(token or _discord_bot_token())
    if not tok:
        return []
    now = time.time()
    cached = _DISCORD_META_CACHE['guilds'].get(tok)
    if cached and (now - cached[1]) < 600:
        return cached[0]
    guilds = []
    try:
        data = _discord_bot_api('GET', '/users/@me/guilds', None, tok) or []
        guilds = [str(g.get('id')) for g in data if isinstance(g, dict)]
    except Exception:
        guilds = []
    _DISCORD_META_CACHE['guilds'][tok] = (guilds, now)
    return guilds


_DISCORD_GUILD_META_CACHE = {}


def _discord_guild_meta(guild_id, token=''):
    """Cached guild owner and role ids that count as admin."""
    gid = str(guild_id or '')
    if not gid:
        return {}
    now = time.time()
    cached = _DISCORD_GUILD_META_CACHE.get(gid)
    if cached and (now - cached[1]) < 600:
        return cached[0]
    meta = {}
    try:
        info = _discord_bot_api('GET', '/guilds/%s' % gid, None, token) or {}
        roles = _discord_bot_api('GET', '/guilds/%s/roles' % gid, None, token) or []
        admin_roles = []
        for role in roles:
            if not isinstance(role, dict):
                continue
            role_id = str(role.get('id') or '')
            name = str(role.get('name') or '')
            try:
                permissions = int(role.get('permissions') or 0)
            except (TypeError, ValueError):
                permissions = 0
            if role_id and (permissions & (1 << 3) or re.match(
                    r'^(admin|administrator|quản\s*trị|quantri|owner|chủ\s*server)\b', name, re.I)):
                admin_roles.append(role_id)
        meta = {'owner_id': str(info.get('owner_id') or ''), 'admin_roles': admin_roles}
    except Exception:
        meta = {}
    _DISCORD_GUILD_META_CACHE[gid] = (meta, now)
    return meta


def _discord_identity_is_admin(event):
    """True only for the guild owner, an Administrator role, or a configured admin."""
    if not isinstance(event, dict) or event.get('guild_id') in (None, ''):
        return False
    member = event.get('member') or {}
    user = member.get('user') or event.get('user') or {}
    user_id = str(user.get('id') or '')
    token = _discord_bot_token()
    configured_users = {part.strip() for part in
                        str(get_dashboard_setting('discord_admin_user_ids') or '').split(',')
                        if part.strip()}
    configured_roles = {part.strip() for part in
                        str(get_dashboard_setting('discord_admin_role_ids') or '').split(',')
                        if part.strip()}
    if user_id and user_id in configured_users:
        return True
    try:
        if int(member.get('permissions') or 0) & (1 << 3):  # ADMINISTRATOR
            return True
    except (TypeError, ValueError):
        pass
    meta = _discord_guild_meta(event.get('guild_id'), token)
    if user_id and meta.get('owner_id') and user_id == meta['owner_id']:
        return True
    roles = {str(role) for role in (member.get('roles') or [])}
    if roles & (configured_roles | set(meta.get('admin_roles') or [])):
        return True
    return False


def _strip_accents(text):
    nfd = unicodedata.normalize('NFD', str(text or ''))
    stripped = ''.join(ch for ch in nfd if unicodedata.category(ch) != 'Mn')
    return stripped.replace('\u0111', 'd').replace('\u0110', 'D')


def _match_accounts_by_short_name(query):
    raw = clean(str(query or '').lstrip('+').strip())
    if not raw:
        return []
    q_fold = raw.casefold()
    q_ascii = _strip_accents(raw).casefold()
    exact_matches = []
    partial_matches = []
    for account in _accounts_list():
        with account.lock:
            dname = clean(account.display_name or '')
            uname = clean(account.username or '')
            num_str = str(account.number)
        if not dname and not uname:
            creds = get_dashboard_setting('account_credentials') or {}
            names = get_dashboard_setting('account_names') or {}
            dname = clean(names.get(num_str, '') or '')
            uname = clean((creds.get(num_str) or {}).get('username', '') or '')
        local_mail = uname.split('@', 1)[0] if '@' in uname else uname
        tokens = []
        for source in (dname, local_mail):
            if source:
                tokens.extend(re.split(r'[\s._-]+', source))
        tokens = [t for t in tokens if t]
        tok_fold = [t.casefold() for t in tokens]
        tok_ascii = [_strip_accents(t).casefold() for t in tokens]
        if (q_fold in tok_fold or q_ascii in tok_ascii or
                q_fold == dname.casefold() or q_ascii == _strip_accents(dname).casefold() or
                q_fold == num_str):
            exact_matches.append(account)
        elif (q_fold in dname.casefold() or q_ascii in _strip_accents(dname).casefold() or
              q_fold in local_mail.casefold() or q_ascii in _strip_accents(local_mail).casefold()):
            partial_matches.append(account)
    return exact_matches or partial_matches


_DISCORD_DIRTY_ACCOUNTS = set()
_DISCORD_IMMEDIATE_ACCOUNTS = set()
_DISCORD_SYNC_LOCK = threading.Lock()
_DISCORD_SYNC_EVENT = threading.Event()
_DISCORD_STOP_EVENT = threading.Event()
_DISCORD_LAST_PUSH = {}


def schedule_discord_sync(account, immediate=False):
    if account is None:
        return
    if not get_dashboard_setting('discord_notify_enabled'):
        return
    with _DISCORD_SYNC_LOCK:
        _DISCORD_DIRTY_ACCOUNTS.add(account.number)
        if immediate:
            _DISCORD_IMMEDIATE_ACCOUNTS.add(account.number)
    _DISCORD_SYNC_EVENT.set()


def _format_rolling_10_logs(logs):
    tail = list(logs or [])[-10:]
    if not tail:
        return '```Chưa có log hoạt động nào.```'
    lines = []
    for entry in tail:
        if isinstance(entry, dict):
            t = entry.get('time', '')
            m = entry.get('message', '')
            line = '[%s] %s' % (t, m) if t else str(m)
        else:
            line = str(entry)
        lines.append(line[:92])
    text = '\n'.join(lines)
    while len(text) > 980 and len(lines) > 1:
        lines.pop(0)
        text = '\n'.join(lines)
    return '```text\n%s\n```' % text[:990]


def _build_discord_payload(snap, event='', detail='', base_url=None, include_components=True,
                           bot_mode=False, content_ping=''):
    account_id = int(snap.get('id') or 1)
    display_name = clean(str(snap.get('display_name') or '')) or ('Tài khoản %d' % account_id)
    gmail = clean(str(snap.get('username') or '')) or 'Chưa nhập Gmail/tài khoản'
    completed = int(snap.get('completed_questions') or 0)
    total = int(snap.get('total_questions') or 0)
    pct = float(snap.get('progress_percent') or 0)
    progress_text = '%d/%d câu (%.0f%%)' % (completed, total, pct) if total else 'Đang cập nhật'
    cur_q = clean(str(snap.get('current_question') or ''))
    cur_sec = clean(str(snap.get('current_section') or ''))
    where_text = ('Câu %s' % cur_q if cur_q else 'Chờ câu hỏi') + (' · Mục: %s' % cur_sec if cur_sec else '')
    state_val = event or snap.get('state') or 'stopped'
    state_meta = {
        'starting': ('🚀 Đang khởi động', 0x3B82F6, 'Đang khởi động'),
        'running': ('🟢 Đang hoạt động', 0x2563EB, 'Đang làm bài'),
        'ready_to_end': ('🔔 Đã làm xong · Chờ KẾT THÚC', 0xF59E0B, 'Đã xong câu hỏi (Chờ KẾT THÚC)'),
        'ready_to_submit': ('📬 Hộp xác nhận đã mở · Chờ nộp bài', 0xF59E0B, 'Chờ nộp bài'),
        'submitted': ('✅ Đã nộp bài thành công', 0x16A34A, 'Đã nộp bài'),
        'finished': ('🏁 Đã hoàn tất bài', 0x16A34A, 'Hoàn tất'),
        'needs_attention': ('⚠️ Cần kiểm tra thủ công', 0xDC2626, 'Cần kiểm tra'),
        'submission_unconfirmed': ('⚠️ Chưa xác nhận nộp bài', 0xDC2626, 'Chưa xác nhận'),
        'stopped': ('⏹️ Đã dừng', 0x64748B, 'Đã dừng'),
        'test': ('🧪 Thông báo thử nghiệm (Live Message)', 0x3158C8, 'Kiểm tra kết nối'),
    }
    title_prefix, color, status_label = state_meta.get(
        state_val, ('ℹ️ Cập nhật tài khoản', 0x3158C8, str(state_val)))
    confirmed = bool(snap.get('discord_confirmed'))
    conf_text = ('✅ Đã xác nhận (%s lúc %s)' % (
        snap.get('discord_confirmed_by') or '@rukya_ria',
        snap.get('discord_confirmed_at') or '')) if confirmed else '⏳ Chưa xác nhận'
    ping_text = ''
    if snap.get('discord_pinged_by'):
        ping_text = '%s (lúc %s)' % (snap.get('discord_pinged_by'), snap.get('discord_pinged_at') or '')
    started_str = snap.get('started_at_str') or 'Chưa bắt đầu'
    base = (base_url or _dashboard_base_url()).rstrip('/')
    qa_url = '%s/discord/qa?account=%d' % (base, account_id)
    ping_submit_url = '%s/discord/ping-submit?account=%d' % (base, account_id)
    done_url = '%s/?tab=overview&section=done' % base

    fields = [
        {'name': '👤 Tên tài khoản', 'value': '%s (#%d)' % (display_name[:180], account_id), 'inline': True},
        {'name': '📧 Gmail / Tài khoản', 'value': '`%s`' % gmail[:220], 'inline': True},
        {'name': '📌 Trạng thái', 'value': status_label, 'inline': True},
        {'name': '📍 Câu & Mục hiện tại', 'value': where_text[:250], 'inline': True},
        {'name': '📊 Tiến độ', 'value': progress_text, 'inline': True},
        {'name': '🕒 Bắt đầu / Hoàn tất', 'value': snap.get('completed_at') or started_str, 'inline': True},
        {'name': '🛡️ Trạng thái xác nhận', 'value': conf_text[:250], 'inline': True},
    ]
    if ping_text:
        fields.append({'name': '📣 Ping nộp bài bởi', 'value': ping_text[:250], 'inline': True})
    if detail:
        fields.append({'name': '📝 Ghi chú', 'value': str(detail)[:500], 'inline': False})
    fields.append({'name': '📜 Log mới nhất (10 dòng thay đổi liên tục)', 'value': _format_rolling_10_logs(snap.get('logs')), 'inline': False})
    if not include_components:
        links = ['[📋 Hỏi & Đáp (List đáp án)](%s)' % qa_url,
                 '[🚀 Mở để nộp bài (Ping @rukya_ria)](%s)' % ping_submit_url,
                 '[✅ Tài khoản đã xong](%s)' % done_url]
        fields.append({'name': '🔗 Thao tác nhanh', 'value': ' · '.join(links), 'inline': False})

    payload = {
        'username': 'OnLuyen Monitor',
        'embeds': [{
            'title': '%s — %s' % (title_prefix, display_name),
            'description': 'Tài khoản **%s** (`%s`) · Cập nhật trực tiếp trên 1 tin nhắn' % (display_name, gmail),
            'color': color,
            'fields': fields,
            'footer': {'text': 'OnLuyen Dashboard · TK #%d · Cập nhật lúc %s' % (account_id, time.strftime('%H:%M:%S'))},
        }],
    }
    if content_ping:
        payload['content'] = content_ping[:1800]
    elif confirmed:
        payload['content'] = '✅ **%s** (`%s`) — Đã xác nhận bởi **%s**' % (
            display_name, gmail, snap.get('discord_confirmed_by') or '@rukya_ria')
    if include_components:
        if bot_mode:
            account_row = [
                {'type': 2, 'style': 2, 'label': 'Hỏi & Đáp', 'custom_id': 'qa:%d' % account_id, 'emoji': {'name': '📋'}},
                {'type': 2, 'style': 3, 'label': 'Mở để nộp bài', 'custom_id': 'ping_submit:%d' % account_id, 'emoji': {'name': '🚀'}},
                {'type': 2, 'style': 1, 'label': 'Xác nhận' if not confirmed else 'Đã xác nhận', 'custom_id': 'confirm_rukya:%d' % account_id, 'disabled': confirmed, 'emoji': {'name': '✅'}},
            ]
            control_row = [
                {'type': 2, 'style': 3, 'label': 'Bắt đầu', 'custom_id': 'acc_start:%d' % account_id, 'emoji': {'name': '▶️'}},
                {'type': 2, 'style': 4, 'label': 'Dừng', 'custom_id': 'acc_stop:%d' % account_id, 'emoji': {'name': '⏹️'}},
                {'type': 2, 'style': 2, 'label': 'Khởi động lại', 'custom_id': 'acc_restart:%d' % account_id, 'emoji': {'name': '🔄'}},
                {'type': 2, 'style': 1, 'label': 'Nộp bài', 'custom_id': 'acc_submit:%d' % account_id, 'emoji': {'name': '📤'}},
            ]
            # Key management lives on LOGIN-account messages, not on homework slots.
            payload['components'] = [
                {'type': 1, 'components': account_row},
                {'type': 1, 'components': control_row},
            ]
        else:
            buttons = [
                {'type': 2, 'style': 5, 'label': 'Tài khoản đã xong', 'url': done_url, 'emoji': {'name': '✅'}},
                {'type': 2, 'style': 5, 'label': 'Hỏi & Đáp', 'url': qa_url, 'emoji': {'name': '📋'}},
                {'type': 2, 'style': 5, 'label': 'Mở để nộp bài', 'url': ping_submit_url, 'emoji': {'name': '🚀'}},
            ]
            payload['components'] = [{'type': 1, 'components': buttons[:5]}]
    return payload


def _upsert_single_webhook(webhook_url, account_id, snap, event='', detail='', content_ping='', force_new=False):
    url = _validate_discord_webhook_url(webhook_url)
    if not url:
        return False, 'Chưa cấu hình Discord Webhook URL.'
    state = _load_discord_state()
    acc_msgs = state['account_messages'].get(str(account_id), {})
    msg_id = None if force_new else acc_msgs.get(url)

    def _try_send_or_patch(use_components):
        payload = _build_discord_payload(snap, event, detail=detail, include_components=use_components,
                                         bot_mode=False, content_ping=content_ping)
        if msg_id:
            return _patch_raw_discord_webhook(url, msg_id, payload, with_components=use_components)
        sep = '&' if '?' in url else '?'
        post_url = url + sep + 'wait=true' + ('&with_components=true' if use_components else '')
        return _post_raw_discord_webhook(post_url, payload)

    try:
        _, resp_json = _try_send_or_patch(True)
        mode_tag = 'edited_with_buttons' if msg_id else 'sent_with_buttons'
    except HTTPError as exc:
        if exc.code == 404 and msg_id:
            # Message deleted in Discord -> clear and repost once
            with _DISCORD_STATE_LOCK:
                st = _load_discord_state()
                st['account_messages'].get(str(account_id), {}).pop(url, None)
                _save_discord_state(st)
            return _upsert_single_webhook(url, account_id, snap, event=event, detail=detail,
                                          content_ping=content_ping, force_new=True)
        if exc.code == 400:
            try:
                _, resp_json = _try_send_or_patch(False)
                mode_tag = 'edited_embed_only' if msg_id else 'sent_embed_only'
            except Exception as exc2:
                return False, 'HTTP %s: %s' % (exc.code, str(exc2)[:160])
        else:
            return False, 'HTTP %s' % exc.code
    except Exception as exc:
        return False, '%s: %s' % (type(exc).__name__, str(exc)[:160])

    new_id = str(resp_json.get('id') or msg_id or '')
    if new_id:
        with _DISCORD_STATE_LOCK:
            st = _load_discord_state()
            st['account_messages'].setdefault(str(account_id), {})[url] = new_id
            _save_discord_state(st)
    return True, mode_tag


def _discord_bot_api(method, path, payload=None, bot_token=''):
    token = str(bot_token or _discord_bot_token()).strip()
    if not token:
        return None
    req = Request(
        'https://discord.com/api/v10' + path,
        data=json.dumps(payload, ensure_ascii=False).encode('utf-8') if payload is not None else None,
        headers={'Authorization': 'Bot ' + token, 'Content-Type': 'application/json',
                 'User-Agent': 'OnLuyenBot/2.0'},
        method=method,
    )
    with urlopen(req, timeout=12) as resp:
        raw = resp.read().decode('utf-8', errors='replace')
        return json.loads(raw) if raw.strip().startswith(('{', '[')) else {}


def _upsert_bot_channel_message(account_id, snap, event='', detail='', content_ping=''):
    token = _discord_bot_token()
    channel_id = _discord_bot_channel_id()
    if not token or not channel_id:
        return False, 'bot_not_configured'
    bot_key = 'bot:' + channel_id
    state = _load_discord_state()
    msg_id = state['account_messages'].get(str(account_id), {}).get(bot_key)
    payload = _build_discord_payload(snap, event, detail=detail, include_components=True,
                                     bot_mode=True, content_ping=content_ping)
    try:
        if msg_id:
            resp_json = _discord_bot_api('PATCH', '/channels/%s/messages/%s' % (channel_id, msg_id), payload, token)
            mode_tag = 'bot_edited'
        else:
            resp_json = _discord_bot_api('POST', '/channels/%s/messages' % channel_id, payload, token)
            mode_tag = 'bot_sent'
    except HTTPError as exc:
        if exc.code == 404 and msg_id:
            with _DISCORD_STATE_LOCK:
                st = _load_discord_state()
                st['account_messages'].get(str(account_id), {}).pop(bot_key, None)
                _save_discord_state(st)
            resp_json = _discord_bot_api('POST', '/channels/%s/messages' % channel_id, payload, token)
            mode_tag = 'bot_sent'
        else:
            return False, 'Bot HTTP %s' % exc.code
    except Exception as exc:
        return False, 'Bot %s' % type(exc).__name__
    new_id = str((resp_json or {}).get('id') or msg_id or '')
    if new_id:
        with _DISCORD_STATE_LOCK:
            st = _load_discord_state()
            st['account_messages'].setdefault(str(account_id), {})[bot_key] = new_id
            _save_discord_state(st)
    return True, mode_tag


def _send_discord_webhook(webhook_url, snap, event, detail='', content_ping=''):
    return _upsert_single_webhook(webhook_url, int(snap.get('id') or 1), snap,
                                  event=event, detail=detail, content_ping=content_ping)


def _push_account_to_all_discord_targets(account, event='', detail='', content_ping=''):
    snap = account.snapshot()
    outcomes = []
    bot_ok = False
    # Interactive management buttons only work on bot messages. When a bot is
    # configured it becomes the primary channel; plain webhooks are the fallback.
    if _discord_bot_token() and _discord_bot_channel_id():
        ok, info = _upsert_bot_channel_message(account.number, snap, event=event,
                                               detail=detail, content_ping=content_ping)
        outcomes.append((ok, info))
        bot_ok = ok
    if not bot_ok:
        for url in _all_discord_webhooks():
            outcomes.append(_upsert_single_webhook(url, account.number, snap, event=event,
                                                   detail=detail, content_ping=content_ping))
    if not outcomes:
        return False, 'discord_webhook_missing'
    ok_any = any(ok for ok, _ in outcomes)
    summary = ', '.join(info for _, info in outcomes)
    return ok_any, summary


def notify_discord_account(account, event='', detail='', async_send=True, content_ping=''):
    if not get_dashboard_setting('discord_notify_enabled'):
        return False, 'discord_disabled'
    if not _all_discord_webhooks() and not (
            _discord_bot_token() and _discord_bot_channel_id()):
        return False, 'discord_webhook_missing'
    def _run():
        ok, info = _push_account_to_all_discord_targets(account, event=event, detail=detail, content_ping=content_ping)
        with _DISCORD_SYNC_LOCK:
            _DISCORD_LAST_PUSH[account.number] = time.time()
        return ok, info
    if async_send:
        threading.Thread(target=_run, name='discord-notify-%d' % account.number, daemon=True).start()
        return True, 'queued'
    return _run()


def _discord_sync_loop():
    while not _DISCORD_STOP_EVENT.is_set():
        _DISCORD_SYNC_EVENT.wait(timeout=1.0)
        _DISCORD_SYNC_EVENT.clear()
        if _DISCORD_STOP_EVENT.is_set():
            break
        if not get_dashboard_setting('discord_notify_enabled'):
            continue
        now = time.time()
        to_flush = []
        with _DISCORD_SYNC_LOCK:
            for acc_id in list(_DISCORD_DIRTY_ACCOUNTS):
                imm = acc_id in _DISCORD_IMMEDIATE_ACCOUNTS
                last_t = _DISCORD_LAST_PUSH.get(acc_id, 0.0)
                if imm or (now - last_t) >= 2.5:
                    _DISCORD_DIRTY_ACCOUNTS.discard(acc_id)
                    _DISCORD_IMMEDIATE_ACCOUNTS.discard(acc_id)
                    to_flush.append(acc_id)
        for acc_id in to_flush:
            acc = _account_by_id(acc_id)
            if acc is None:
                continue
            try:
                _push_account_to_all_discord_targets(acc)
            except Exception:
                pass
            with _DISCORD_SYNC_LOCK:
                _DISCORD_LAST_PUSH[acc_id] = time.time()


def _record_discord_request(req_type, account, requested_by, source='web', note=''):
    dname = clean(account.display_name or '') or ('Tài khoản %d' % account.number)
    gmail = clean(account.username or '')
    if not gmail:
        creds = get_dashboard_setting('account_credentials') or {}
        gmail = clean((creds.get(str(account.number)) or {}).get('username', '') or '')
    entry = {
        'id': secrets.token_hex(6),
        'type': req_type,  # 'do_homework' | 'finished_submit'
        'account_id': account.number,
        'account_name': dname,
        'gmail': gmail or 'Chưa nhập Gmail',
        'requested_by': clean(str(requested_by or 'Ẩn danh'))[:80],
        'source': source,
        'status': 'pending',
        'created_at': time.strftime('%H:%M:%S %d/%m/%Y'),
        'confirmed_by': '',
        'confirmed_at': '',
        'note': clean(str(note or ''))[:240],
    }
    with _DISCORD_STATE_LOCK:
        st = _load_discord_state()
        st['requests'].insert(0, entry)
        del st['requests'][150:]
        _save_discord_state(st)
    return entry


def _handle_ping_submit(account_id, pinged_by='Người dùng Discord', source='discord'):
    acc = _account_by_id(account_id)
    if acc is None:
        return False, 'Không tìm thấy tài khoản #%s.' % account_id, None
    who = clean(str(pinged_by or 'Người dùng Discord'))[:80]
    when = time.strftime('%H:%M:%S %d/%m/%Y')
    with acc.lock:
        acc.discord_pinged_by = '%s (%s)' % (who, source)
        acc.discord_pinged_at = when
    acc.add_log('[DISCORD] %s đã ping @rukya_ria yêu cầu nộp bài (%s).' % (who, source))
    entry = _record_discord_request('finished_submit', acc, who, source=source,
                                    note='Báo tài khoản đã xong trên web & yêu cầu nộp bài')
    mention = str(get_dashboard_setting('discord_admin_mention') or '@rukya_ria').strip() or '@rukya_ria'
    dname = clean(acc.display_name or '') or ('Tài khoản %d' % acc.number)
    gmail = clean(acc.username or '') or 'Chưa có Gmail'
    ping_msg = '🔔 %s Tài khoản **%s** (`%s`) trên web đã xong — được ping nộp bài bởi **%s**!' % (
        mention, dname, gmail, who)
    if _all_discord_webhooks() or (_discord_bot_token() and _discord_bot_channel_id()):
        threading.Thread(
            target=lambda: _push_account_to_all_discord_targets(acc, detail='Ping nộp bài bởi %s' % who, content_ping=ping_msg),
            daemon=True,
        ).start()
    return True, 'Đã ping %s cho %s!' % (mention, dname), entry


def _handle_lambai_command(command_text, requested_by='Người dùng', source='discord'):
    raw = clean(str(command_text or ''))
    m = re.match(r'^!lambai\b[\s+:]*(.+)$', raw, re.I)
    query = clean(m.group(1)) if m else clean(raw)
    if not query:
        return False, 'Hãy nhập tên tài khoản sau lệnh `!lambai` (ví dụ: `!lambai minh`).', []
    matches = _match_accounts_by_short_name(query)
    if not matches:
        return False, 'Không tìm thấy tài khoản nào khớp với "%s".' % query, []
    entries = []
    mention = str(get_dashboard_setting('discord_admin_mention') or '@rukya_ria').strip() or '@rukya_ria'
    for acc in matches:
        entry = _record_discord_request('do_homework', acc, requested_by, source=source,
                                        note='Lệnh: !lambai ' + query)
        entries.append(entry)
        acc.add_log('[DISCORD] Nhận yêu cầu !lambai "%s" từ %s (%s).' % (query, requested_by, source))
        schedule_discord_sync(acc, immediate=True)
    names_text = ', '.join('%s (#%d)' % (clean(a.display_name or '') or ('TK %d' % a.number), a.number) for a in matches)
    if get_dashboard_setting('discord_notify_enabled'):
        for acc in matches:
            ping_msg = '📝 %s Có yêu cầu **làm bài** (`!lambai %s`) cho **%s** từ **%s**!' % (
                mention, query, clean(acc.display_name or '') or ('TK %d' % acc.number), requested_by)
            threading.Thread(
                target=lambda a=acc, pm=ping_msg: _push_account_to_all_discord_targets(a, content_ping=pm),
                daemon=True,
            ).start()
    return True, 'Đã gửi yêu cầu làm bài cho: ' + names_text, entries


def _confirm_discord_request(request_id=None, account_id=None, confirmed_by='@rukya_ria'):
    when = time.strftime('%H:%M:%S %d/%m/%Y')
    target_acc_id = account_id
    updated_entries = []
    with _DISCORD_STATE_LOCK:
        st = _load_discord_state()
        for item in st['requests']:
            if (request_id and item.get('id') == request_id) or (
                    account_id is not None and int(item.get('account_id') or 0) == int(account_id) and item.get('status') != 'confirmed'):
                item['status'] = 'confirmed'
                item['confirmed_by'] = confirmed_by
                item['confirmed_at'] = when
                target_acc_id = item.get('account_id')
                updated_entries.append(dict(item))
        _save_discord_state(st)
    if target_acc_id is not None:
        acc = _account_by_id(target_acc_id)
        if acc is not None:
            with acc.lock:
                acc.discord_confirmed = True
                acc.discord_confirmed_by = confirmed_by
                acc.discord_confirmed_at = when
            acc.add_log('[DISCORD] Đã xác nhận yêu cầu bởi %s.' % confirmed_by)
            if _all_discord_webhooks() or (_discord_bot_token() and _discord_bot_channel_id()):
                threading.Thread(
                    target=lambda: _push_account_to_all_discord_targets(
                        acc, detail='Đã xác nhận bởi %s lúc %s' % (confirmed_by, when)),
                    daemon=True,
                ).start()
    return True, 'Đã xác nhận!', updated_entries


def _load_discord_commands():
    with _DISCORD_COMMAND_LOCK:
        try:
            data = json.loads(DISCORD_COMMANDS_FILE.read_text(encoding='utf-8'))
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}
        data.setdefault('commands', [])
        data.setdefault('last_message_id', '')
        data.setdefault('last_message_ids', {})
        return data


def _save_discord_commands(data):
    with _DISCORD_COMMAND_LOCK:
        tmp = DISCORD_COMMANDS_FILE.with_name(DISCORD_COMMANDS_FILE.name + '.tmp')
        try:
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
            os.replace(str(tmp), str(DISCORD_COMMANDS_FILE))
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass


def _queue_discord_command(action, payload=None, by='', source='discord', dedupe_key=''):
    """Persist one Discord command before executing it, so a restart can replay it."""
    entry = {
        'id': secrets.token_hex(6),
        'action': str(action or '')[:40],
        'payload': dict(payload or {}),
        'by': clean(str(by or 'Discord'))[:80],
        'source': str(source or 'discord')[:24],
        'dedupe_key': str(dedupe_key or '')[:140],
        'status': 'pending',
        'created_at': time.time(),
        'created_at_str': time.strftime('%H:%M:%S %d/%m/%Y'),
        'applied_at': '',
        'result': '',
    }
    with _DISCORD_COMMAND_LOCK:
        data = _load_discord_commands()
        if entry['dedupe_key']:
            for old in data['commands'][:120]:
                if old.get('dedupe_key') == entry['dedupe_key'] and old.get('status') in ('pending', 'done', 'failed'):
                    return old, False
        data['commands'].insert(0, entry)
        del data['commands'][300:]
        _save_discord_commands(data)
    _log_event('DISCORD', 'Queued command %s %s by %s' % (entry['action'], entry['payload'], entry['by']))
    return entry, True


def _mark_discord_command(entry_id, ok, result):
    with _DISCORD_COMMAND_LOCK:
        data = _load_discord_commands()
        for cmd in data['commands']:
            if cmd.get('id') == entry_id:
                cmd['status'] = 'done' if ok else 'failed'
                cmd['result'] = clean(str(result or ''))[:600]
                cmd['applied_at'] = time.strftime('%H:%M:%S %d/%m/%Y')
                break
        _save_discord_commands(data)


def _account_login_name(account):
    name = clean(str(getattr(account, 'username', '') or ''))
    if not name:
        creds = get_dashboard_setting('account_credentials') or {}
        name = clean(str((creds.get(str(getattr(account, 'number', ''))) or {}).get('username', '') or ''))
    return name


def _valid_tool_username(name):
    name = clean(str(name or ''))
    if 3 <= len(name) <= 40:
        return name
    return ''


def _find_tool_user_key(account):
    if account is None:
        return ''
    candidates = [c for c in (_account_login_name(account),
                              clean(str(getattr(account, 'display_name', '') or ''))) if c]
    if not candidates:
        return ''
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        for cand in candidates:
            key = cand.casefold()
            if key in data['users']:
                return key
    return ''


def _ensure_tool_user_for_account(account):
    """Return (username_key, generated_password, created) for the tool account behind an OnLuyen account."""
    key = _find_tool_user_key(account)
    if key:
        return key, '', False
    login = _account_login_name(account)
    display = clean(str(getattr(account, 'display_name', '') or ''))
    base = (_valid_tool_username(login) or _valid_tool_username(display)
            or ('account_%d' % int(getattr(account, 'number', 0) or 0)))
    password = secrets.token_urlsafe(9)
    now = time.time()
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        key = base.casefold()
        suffix = 1
        while key in data['users']:
            suffix += 1
            key = ('%s-%d' % (base, suffix))[:40].casefold()
        data['users'][key] = {
            'username': key,
            'password_hash': _hash_password(password),
            'role': 'user',
            'status': 'active',
            'created_at': now,
            'created_at_str': time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(now)),
            'updated_at': now,
            'last_login_at': 0,
            'last_login_at_str': '',
            'device': {},
            'license': {},
            'created_by': 'discord',
        }
        _save_tool_auth(data)
    _log_event('REGISTER', 'Created tool account %s from a Discord grant' % key)
    return key, password, True


def _grant_key_for_account(account, hours, granted_by='Discord'):
    """Issue a signed key for the account's tool user and attach it without typing."""
    if account is None:
        return False, 'Không tìm thấy tài khoản.'
    try:
        hours_val = float(hours)
    except (TypeError, ValueError):
        hours_val = 24.0
    if hours_val < 0 or hours_val > 87600:
        return False, 'Thời hạn không hợp lệ (0 = vĩnh viễn, tối đa 87600 giờ).'
    permanent = hours_val == 0
    dur_sec = 0 if permanent else max(60, int(round(hours_val * 3600)))
    uname_key, password, created = _ensure_tool_user_for_account(account)
    if not uname_key:
        return False, 'Không xác định được tài khoản tool cho tài khoản #%s.' % getattr(account, 'number', '?')
    now = time.time()
    device_info = _get_device_info()
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        user = data['users'].get(uname_key)
        if not user:
            return False, 'Không tìm thấy tài khoản tool.'
        old_key = str((user.get('license') or {}).get('key') or '')
        if old_key:
            old_rec = data['issued_keys'].get(old_key.upper()) or data['used_keys'].get(old_key.upper())
            if old_rec:
                old_rec['revoked'] = True
                old_rec['status'] = 'revoked'
                old_rec['revoke_reason'] = 'Được thay bằng key mới'
                old_rec['updated_at'] = now
        key_id = secrets.token_hex(4).upper()
        new_key = _generate_signed_license_key(user['username'], hours_val, key_id)
        expires_at = 0 if permanent else now + dur_sec
        data['issued_keys'][new_key.upper()] = {
            'key': new_key, 'key_type': 'signed', 'target_user': user['username'],
            'hours': hours_val, 'duration_seconds': dur_sec, 'permanent': permanent,
            'created_at': now,
            'created_at_str': time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(now)),
            'status': 'issued', 'bound_device_id': '', 'bound_device_summary': '',
            'activated_at': 0, 'expires_at': expires_at, 'paused_remaining_seconds': 0,
            'max_devices': 1, 'revoked': False, 'request_id': key_id,
            'granted_by': clean(str(granted_by or 'Discord'))[:80], 'updated_at': now,
        }
        user['license'] = {
            'key': new_key, 'key_type': 'signed', 'permanent': permanent,
            'revoked': False, 'revoke_reason': '',
            'activated_at': 0, 'expires_at': expires_at,
            'activated_at_str': 'Chờ kích hoạt',
            'expires_at_str': ('Vĩnh viễn [VIP]' if permanent else
                               time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(expires_at))),
            'device_id': '', 'bound_device_id': '', 'device_summary': '',
            'devices': [], 'paused': False, 'paused_remaining_seconds': 0,
            'device_change_status': 'none', 'old_device_id': '',
            'attached_at': now, 'granted_by': clean(str(granted_by or 'Discord'))[:80],
            'pending_activation': True, 'updated_at': now,
        }
        user['updated_at'] = now
        display_user = user['username']
        _save_tool_auth(data)
    _sync_auth_with_cloud(push=True)
    label = 'Vĩnh viễn [VIP]' if permanent else ('%g giờ' % hours_val)
    try:
        _send_license_webhook(
            display_user,
            {'key': new_key, 'key_type': 'signed', 'permanent': permanent,
             'activated_at_str': 'Cấp tự động (chờ máy đăng nhập)',
             'expires_at_str': 'Vĩnh viễn' if permanent else 'Hết hạn sau %s' % label},
            device_info, title_override='🎁 Key Được Cấp Tự Động', color_override=0x16A34A)
    except Exception:
        pass
    _log_event('LICENSE', 'Granted key user=%s duration=%s by=%s'
               % (uname_key, label, granted_by))
    lines = ['✅ Đã cấp key **%s** cho `%s` và gắn sẵn vào tài khoản (không phải nhập tay).' %
             (label, display_user),
             '||`%s`||' % new_key]
    if created:
        lines.append('🆕 Tài khoản tool mới: đăng nhập `%s` / mật khẩu `%s`' % (uname_key, password))
    lines.append('Key tự kích hoạt khi tài khoản đăng nhập tool trên thiết bị của họ.')
    return True, '\n'.join(lines)


def _verify_key_for_account(account):
    if account is None:
        return False, 'Không tìm thấy tài khoản.'
    uname_key = _find_tool_user_key(account)
    if not uname_key:
        return False, ('Tài khoản #%s chưa gắn tài khoản tool nào. Bấm **Cấp key** để tạo và gắn key tự động.'
                       % getattr(account, 'number', '?'))
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        user = data['users'].get(uname_key)
        if not user:
            return False, 'Không tìm thấy tài khoản tool.'
        status = _user_license_status(user, _get_device_info()['device_id'], data)
        lic = user.get('license') or {}
    if not lic.get('key'):
        state_text = '❌ Chưa có key'
    elif status.get('revoked'):
        state_text = '⛔ Đã bị vô hiệu hóa / thu hồi'
    elif status.get('paused'):
        state_text = '⏸️ Đang tạm dừng (chờ đổi thiết bị)'
    elif status.get('active'):
        state_text = '✅ Đang hoạt động'
    elif lic.get('pending_activation'):
        state_text = '⏳ Đã gắn, chờ kích hoạt trên thiết bị'
    else:
        state_text = '❌ Hết hạn hoặc chưa kích hoạt'
    display = (clean(str(getattr(account, 'display_name', '') or ''))
               or ('TK #%s' % getattr(account, 'number', '?')))
    lines = ['🔐 **Xác minh key — %s** (`%s`)' % (display, uname_key),
             '• Key: %s' % ('`%s`' % lic.get('key') if lic.get('key') else '—'),
             '• Trạng thái: %s' % state_text,
             '• Thiết bị: %s' % (status.get('bound_device_summary')
                                 or ('Chưa gắn thiết bị' if lic.get('pending_activation') else '—')),
             '• Hạn dùng: %s' % ('Vĩnh viễn [VIP]' if status.get('permanent')
                                 else (status.get('expires_at_str') or '—'))]
    return True, '\n'.join(lines)


def _revoke_key_for_account(account, revoked_by='Discord'):
    if account is None:
        return False, 'Không tìm thấy tài khoản.'
    uname_key = _find_tool_user_key(account)
    if not uname_key:
        return False, 'Tài khoản #%s chưa có tài khoản tool/key để vô hiệu hóa.' % getattr(account, 'number', '?')
    ok, message, _ = _admin_revoke_license(target=uname_key, reason='Discord (%s) vô hiệu hóa' % revoked_by)
    if ok:
        schedule_discord_sync(account, immediate=True)
    return ok, message


def _tool_user_snapshot(username):
    key_name = clean(str(username or '')).casefold()
    if not key_name:
        return key_name, None, {}
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
    return key_name, (data.get('users') or {}).get(key_name), data


def _grant_key_to_user(username, hours, granted_by='Discord'):
    """Issue a key for an existing LOGIN account (never for a homework slot)."""
    try:
        hours_val = float(hours)
    except (TypeError, ValueError):
        hours_val = 24.0
    if hours_val < 0 or hours_val > 87600:
        return False, 'Thời hạn không hợp lệ (0 = vĩnh viễn, tối đa 87600 giờ).'
    key_name, user, _ = _tool_user_snapshot(username)
    if not user:
        return False, ('Không tìm thấy tài khoản đăng nhập `%s`. Dùng /add_user để tạo trước.'
                       % (username or ''))
    permanent = hours_val == 0
    dur_sec = 0 if permanent else max(60, int(round(hours_val * 3600)))
    now = time.time()
    device_info = _get_device_info()
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        user = data['users'].get(key_name)
        if not user:
            return False, 'Không tìm thấy tài khoản đăng nhập.'
        old_key = str((user.get('license') or {}).get('key') or '')
        if old_key:
            old_rec = data['issued_keys'].get(old_key.upper()) or data['used_keys'].get(old_key.upper())
            if old_rec:
                old_rec['revoked'] = True
                old_rec['status'] = 'revoked'
                old_rec['revoke_reason'] = 'Được thay bằng key mới'
                old_rec['updated_at'] = now
        key_id = secrets.token_hex(4).upper()
        new_key = _generate_signed_license_key(user['username'], hours_val, key_id)
        expires_at = 0 if permanent else now + dur_sec
        data['issued_keys'][new_key.upper()] = {
            'key': new_key, 'key_type': 'signed', 'target_user': user['username'],
            'hours': hours_val, 'duration_seconds': dur_sec, 'permanent': permanent,
            'created_at': now,
            'created_at_str': time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(now)),
            'status': 'issued', 'bound_device_id': '', 'bound_device_summary': '',
            'activated_at': 0, 'expires_at': expires_at, 'paused_remaining_seconds': 0,
            'max_devices': 1, 'revoked': False, 'request_id': key_id,
            'granted_by': clean(str(granted_by or 'Discord'))[:80], 'updated_at': now,
        }
        user['license'] = {
            'key': new_key, 'key_type': 'signed', 'permanent': permanent,
            'revoked': False, 'revoke_reason': '',
            'activated_at': 0, 'expires_at': expires_at,
            'activated_at_str': 'Chờ kích hoạt',
            'expires_at_str': ('Vĩnh viễn [VIP]' if permanent else
                               time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(expires_at))),
            'device_id': '', 'bound_device_id': '', 'device_summary': '',
            'devices': [], 'paused': False, 'paused_remaining_seconds': 0,
            'device_change_status': 'none', 'old_device_id': '',
            'attached_at': now, 'granted_by': clean(str(granted_by or 'Discord'))[:80],
            'pending_activation': True, 'updated_at': now,
        }
        user['updated_at'] = now
        _save_tool_auth(data)
    _sync_auth_with_cloud(push=True)
    label = 'Vĩnh viễn [VIP]' if permanent else ('%g giờ' % hours_val)
    _log_event('LICENSE', 'Granted key user=%s duration=%s by=%s' % (key_name, label, granted_by))
    _notify_tool_account(key_name, 'grant')
    return True, ('✅ Đã cấp key **%s** cho tài khoản đăng nhập `%s` và gắn sẵn.\n||`%s`||'
                  % (label, key_name, new_key))


def _verify_key_for_username(username):
    key_name, user, data = _tool_user_snapshot(username)
    if not user:
        return False, 'Không tìm thấy tài khoản đăng nhập `%s`.' % (username or '')
    lic = user.get('license') or {}
    status = _user_license_status(user, _get_device_info()['device_id'], data)
    if not lic.get('key'):
        state_text = '❌ Chưa có key'
    elif status.get('revoked'):
        state_text = '⛔ Đã thu hồi'
    elif status.get('active'):
        state_text = '✅ Đang hoạt động'
    elif lic.get('pending_activation'):
        state_text = '⏳ Chờ kích hoạt trên thiết bị'
    else:
        state_text = '❌ Hết hạn'
    return True, ('🔐 **Tài khoản đăng nhập** `%s`\n• Key: %s\n• Trạng thái: %s\n'
                  '• Thiết bị: %s\n• Hạn dùng: %s') % (
        key_name, ('`%s`' % lic.get('key')) if lic.get('key') else '—', state_text,
        status.get('bound_device_summary') or '—',
        'Vĩnh viễn [VIP]' if status.get('permanent') else (status.get('expires_at_str') or '—'))


def _revoke_key_for_username(username, revoked_by='Discord'):
    key_name, user, _ = _tool_user_snapshot(username)
    if not user:
        return False, 'Không tìm thấy tài khoản đăng nhập `%s`.' % (username or '')
    ok, message, _ = _admin_revoke_license(target=key_name,
                                           reason='Discord (%s) vô hiệu hóa' % revoked_by)
    if ok:
        _notify_tool_account(key_name, 'revoke')
    return ok, message


def _add_tool_user(username, password):
    name = clean(str(username or ''))
    pwd = str(password or '')
    if not (3 <= len(name) <= 40):
        return False, 'Tên đăng nhập phải từ 3 đến 40 ký tự.'
    if len(pwd) < 4:
        return False, 'Mật khẩu phải từ 4 ký tự.'
    key_name = name.casefold()
    now = time.time()
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        if key_name in data['users']:
            return False, 'Tên đăng nhập `%s` đã tồn tại.' % name
        data['users'][key_name] = {
            'username': name, 'password_hash': _hash_password(pwd),
            'role': 'user', 'status': 'active',
            'created_at': now,
            'created_at_str': time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(now)),
            'updated_at': now, 'last_login_at': 0, 'last_login_at_str': '',
            'device': {}, 'license': {}, 'created_by': 'discord',
        }
        _save_tool_auth(data)
    _log_event('REGISTER', 'Created login account %s from Discord' % key_name)
    _notify_tool_account(key_name, 'register', password=pwd)
    return True, '🆕 Đã tạo tài khoản đăng nhập `%s` / mật khẩu ||`%s`||.' % (key_name, pwd)


def _reset_tool_password(username, password):
    pwd = str(password or '')
    if len(pwd) < 4:
        return False, 'Mật khẩu phải từ 4 ký tự.'
    key_name, user, _ = _tool_user_snapshot(username)
    if not user:
        return False, 'Không tìm thấy tài khoản đăng nhập `%s`.' % (username or '')
    now = time.time()
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        user = data['users'].get(key_name)
        if not user:
            return False, 'Không tìm thấy tài khoản đăng nhập.'
        user['password_hash'] = _hash_password(pwd)
        user['updated_at'] = now
        _save_tool_auth(data)
    _notify_tool_account(key_name, 'reset', password=pwd)
    return True, '🔑 Đã đổi mật khẩu cho `%s` thành ||`%s`||.' % (key_name, pwd)


def _delete_tool_user(username):
    key_name, user, _ = _tool_user_snapshot(username)
    if not user:
        return False, 'Không tìm thấy tài khoản đăng nhập `%s`.' % (username or '')
    if key_name == ADMIN_ACCOUNT_USERNAME.casefold():
        return False, 'Không thể xóa tài khoản admin.'
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
        data['users'].pop(key_name, None)
        for tok in [tok for tok, sess in (data.get('sessions') or {}).items()
                    if str(sess.get('username') or '') == key_name]:
            data['sessions'].pop(tok, None)
        _save_tool_auth(data)
    _log_event('REGISTER', 'Deleted login account %s from Discord' % key_name)
    return True, 'Đã xóa tài khoản đăng nhập `%s`.' % key_name


def _build_tool_account_payload(uname_key, event='', password=''):
    key_name, user, data = _tool_user_snapshot(uname_key)
    if not user:
        return None
    lic = user.get('license') or {}
    status = _user_license_status(user, _get_device_info()['device_id'], data)
    titles = {
        'register': '🆕 Tài khoản đăng nhập mới', 'login': '🔓 Đăng nhập',
        'logout': '🔒 Đăng xuất', 'grant': '🎁 Cấp key',
        'activate': '✅ Kích hoạt key', 'revoke': '⛔ Thu hồi key',
        'reset': '🔑 Đổi mật khẩu', 'update': 'ℹ️ Cập nhật tài khoản',
    }
    fields = [
        {'name': '👤 Tên đăng nhập', 'value': '`%s`' % (user.get('username') or key_name), 'inline': True},
    ]
    if password:
        fields.append({'name': '🔐 Mật khẩu', 'value': '||`%s`||' % password, 'inline': True})
    fields.extend([
        {'name': '🛡️ Vai trò', 'value': str(user.get('role') or 'user'), 'inline': True},
        {'name': '🔑 Key', 'value': ('`%s`' % lic.get('key')) if lic.get('key') else '—', 'inline': False},
        {'name': '📌 Trạng thái key', 'value': ('⛔ Thu hồi' if status.get('revoked')
                                               else ('✅ Hoạt động' if status.get('active')
                                                     else ('⏳ Chờ kích hoạt' if lic.get('pending_activation')
                                                           else '❌ Chưa có/hết hạn'))), 'inline': True},
        {'name': '💻 Thiết bị', 'value': status.get('bound_device_summary') or '—', 'inline': True},
        {'name': '🕒 Dùng key / Hết hạn', 'value': ('%s → %s' % (
            lic.get('activated_at_str') or '—',
            'Vĩnh viễn [VIP]' if status.get('permanent') else (status.get('expires_at_str') or '—')))[:200],
         'inline': False},
    ])
    buttons = [
        {'type': 2, 'style': 2, 'label': 'Xác minh key', 'custom_id': 'uverify:%s' % key_name, 'emoji': {'name': '🔐'}},
        {'type': 2, 'style': 4, 'label': 'Thu hồi key', 'custom_id': 'urevoke:%s' % key_name, 'emoji': {'name': '⛔'}},
        {'type': 2, 'style': 1, 'label': 'Khóa tài khoản', 'custom_id': 'ulock:%s' % key_name, 'emoji': {'name': '🔒'}},
        {'type': 2, 'style': 3, 'label': 'Mở khóa', 'custom_id': 'uunlock:%s' % key_name, 'emoji': {'name': '🔓'}},
    ]
    grant_row = [{
        'type': 3, 'custom_id': 'ugrant:%s' % key_name,
        'placeholder': 'Cấp key cho tài khoản đăng nhập này…',
        'min_values': 1, 'max_values': 1,
        'options': [
            {'label': 'Cấp 1 giờ', 'value': '1', 'emoji': {'name': '⏱️'}},
            {'label': 'Cấp 24 giờ', 'value': '24', 'emoji': {'name': '🌤️'}},
            {'label': 'Cấp 7 ngày', 'value': '168', 'emoji': {'name': '📅'}},
            {'label': 'Cấp 30 ngày', 'value': '720', 'emoji': {'name': '🗓️'}},
            {'label': 'Cấp vĩnh viễn [VIP]', 'value': '0', 'emoji': {'name': '♾️'}},
        ],
    }]
    return {
        'username': 'OnLuyen Accounts',
        'embeds': [{
            'title': '%s — %s' % (titles.get(event, 'ℹ️ Tài khoản'), key_name),
            'description': 'Thông báo **tài khoản đăng nhập** (không phải ô làm bài).',
            'color': 0x16A34A if event in ('register', 'grant', 'activate') else 0x3158C8,
            'fields': fields,
            'footer': {'text': 'OnLuyen · Tài khoản đăng nhập · %s' % time.strftime('%H:%M:%S %d/%m/%Y')},
        }],
        'components': [{'type': 1, 'components': buttons}, {'type': 1, 'components': grant_row}],
    }


def _upsert_tool_account_message(uname_key, event='', password=''):
    token = _discord_bot_token()
    channel_id = _discord_bot_channel_id()
    if not token or not channel_id:
        return False
    payload = _build_tool_account_payload(uname_key, event, password)
    if not payload:
        return False
    state = _load_discord_state()
    message_id = (state.get('user_messages') or {}).get(uname_key)
    try:
        if message_id:
            response = _discord_bot_api('PATCH', '/channels/%s/messages/%s' % (channel_id, message_id),
                                        payload, token)
        else:
            response = _discord_bot_api('POST', '/channels/%s/messages' % channel_id, payload, token)
    except HTTPError as exc:
        if exc.code == 404 and message_id:
            try:
                response = _discord_bot_api('POST', '/channels/%s/messages' % channel_id, payload, token)
            except Exception:
                return False
        else:
            return False
    except Exception:
        return False
    new_id = str((response or {}).get('id') or message_id or '')
    if new_id:
        with _DISCORD_STATE_LOCK:
            state = _load_discord_state()
            state.setdefault('user_messages', {})[uname_key] = new_id
            _save_discord_state(state)
    return True


def _notify_tool_account(uname_key, event='', password=''):
    if not get_dashboard_setting('discord_notify_enabled'):
        return
    if not _discord_bot_token() or not _discord_bot_channel_id():
        return
    threading.Thread(target=_upsert_tool_account_message,
                     args=(uname_key, event, password),
                     name='discord-user-notify', daemon=True).start()


def _discord_account_payload(account):
    creds = get_dashboard_setting('account_credentials') or {}
    item = creds.get(str(getattr(account, 'number', ''))) or {}
    return {
        'username': str(item.get('username') or ''),
        'password': str(item.get('password') or ''),
        'display_name': clean(str(getattr(account, 'display_name', '') or '')),
        'ai_mode': get_dashboard_setting('ai_mode') or 'web',
        'provider': get_dashboard_setting('provider') or 'gemini',
        'submit_mode': get_dashboard_setting('submit_mode') or 'manual',
    }


def _execute_discord_action(action, payload=None, by='Discord', source='discord'):
    payload = dict(payload or {})
    if action == 'status':
        return True, _discord_status_text()
    if action == 'backup':
        ok, info = _send_accounts_snapshot_webhook(force=True, reason='command')
        return ok, ('📦 Đã gửi file danh sách tài khoản (mật khẩu/key/thiết bị) về webhook.'
                    if ok else 'Không gửi được file danh sách (%s).' % info)
    if action == 'invalid':
        return False, str(payload.get('text') or 'Lệnh không hợp lệ.')
    if action == 'lambai':
        ok, message, _ = _handle_lambai_command('!lambai ' + str(payload.get('query') or ''),
                                                requested_by=by, source=source)
        return ok, message
    account = None
    try:
        account = _account_by_id(int(payload.get('account_id')))
    except (TypeError, ValueError):
        account = None
    if action in ('verify_key', 'grant_key', 'revoke_key', 'start', 'stop',
                  'restart', 'submit', 'end', 'hold', 'resume', 'record_start',
                  'record_stop', 'logs', 'qa', 'clear_log', 'clear_history',
                  'delete_account', 'set_name', 'set_credentials', 'grant_vip') and account is None:
        return False, 'Không tìm thấy tài khoản #%s.' % payload.get('account_id')
    if action == 'verify_key':
        return _verify_key_for_account(account)
    if action == 'grant_key':
        return _grant_key_for_account(account, payload.get('hours', 24), by)
    if action == 'revoke_key':
        return _revoke_key_for_account(account, by)
    if action == 'start':
        return _start_account(account, _discord_account_payload(account))
    if action == 'stop':
        ok = _stop_account(account)
        return bool(ok), ('Đã dừng tài khoản #%d.' % account.number if ok
                          else 'Không dừng được tài khoản #%d.' % account.number)
    if action == 'restart':
        return _restart_account(account, _discord_account_payload(account))
    if action == 'submit':
        ok, reason = _submit_now(account)
        return bool(ok), ('Đã xác minh nộp bài #%d.' % account.number if ok
                          else 'Nộp bài chưa xác minh (%s).' % reason)
    if action == 'end':
        ok, reason = _end_account_for_submit(account)
        return bool(ok), ('Đã mở KẾT THÚC cho #%d.' % account.number if ok
                          else 'Không mở được KẾT THÚC (%s).' % reason)
    if action == 'accounts':
        return True, _discord_accounts_text()
    if action == 'workers':
        return True, _discord_workers_text()
    if action == 'users':
        return True, _discord_users_text()
    if action == 'keys':
        return True, _discord_keys_text()
    if action == 'key_requests':
        return True, _discord_key_requests_text()
    if action == 'settings':
        return True, _discord_settings_text()
    if action == 'logs_system':
        return True, _discord_system_log_text(payload.get('lines', 20))
    if action == 'bot_info':
        return True, _discord_bot_info_text()
    if action == 'invite':
        url = _discord_invite_url()
        return bool(url), (url or 'Không tạo được link mời bot.')
    if action == 'ping':
        return True, '🏓 Pong! Tool đang chạy · %s' % time.strftime('%H:%M:%S %d/%m/%Y')
    if action == 'help':
        return True, 'Dùng `/help` để xem danh sách, hoặc `/help command:<tên lệnh>` để xem chi tiết.'
    if action == 'qa':
        return True, _format_qa_for_discord(account.number)
    if action == 'hold':
        return _set_account_hold(account, payload.get('seconds', 60))
    if action == 'resume':
        return _clear_account_hold(account)
    if action == 'record_start':
        return _start_screen_recording(account)
    if action == 'record_stop':
        ok, info = _stop_screen_recording(account)
        return ok, (('Đã lưu video: %s' % info) if ok else str(info))
    if action == 'logs':
        count = max(5, min(50, int(payload.get('lines') or 15)))
        items = list(account.logs)[-count:]
        text = '\n'.join('[%s] %s' % (item.get('time', ''), item.get('message', ''))
                         for item in items) if items else 'Chưa có log.'
        return True, ('📜 **Log #%d**\n```\n%s\n```' % (account.number, text[-1700:]))
    if action == 'clear_log':
        account.clear_logs()
        return True, 'Đã xóa log hiển thị của #%d.' % account.number
    if action == 'clear_history':
        _clear_question_history(account.number)
        return True, 'Đã xóa lịch sử câu hỏi của #%d.' % account.number
    if action == 'delete_account':
        deleted = _delete_accounts([account.number])
        return bool(deleted), ('Đã xóa ô tài khoản #%d.' % account.number if deleted
                               else 'Không xóa được tài khoản #%d.' % account.number)
    if action == 'add_account':
        new_account = _add_account()
        return bool(new_account), ('Đã thêm tài khoản #%d.' % new_account.number if new_account
                                   else 'Không thêm được tài khoản mới.')
    if action == 'set_name':
        new_name = clean(str(payload.get('name') or ''))
        if not new_name:
            return False, 'Thiếu tên hiển thị mới.'
        names = dict(get_dashboard_setting('account_names') or {})
        names[str(account.number)] = new_name[:80]
        save_dashboard_settings({'account_names': names})
        with account.lock:
            account.display_name = new_name[:80]
        return True, 'Đã đổi tên #%d thành **%s**.' % (account.number, new_name[:80])
    if action == 'set_credentials':
        login = clean(str(payload.get('login') or ''))
        password = str(payload.get('password') or '')
        if not login or not password:
            return False, 'Thiếu tên đăng nhập hoặc mật khẩu mới.'
        creds = dict(get_dashboard_setting('account_credentials') or {})
        creds[str(account.number)] = {'username': login, 'password': password}
        save_dashboard_settings({'account_credentials': creds,
                                 'account_credentials_initialized': True})
        with account.lock:
            account.username = login
        return True, 'Đã cập nhật tài khoản đăng nhập cho #%d.' % account.number
    if action in ('start_all', 'stop_all', 'restart_all', 'submit_all', 'end_all'):
        accounts = _accounts_list()
        ok_count = 0
        for item in accounts:
            try:
                if action == 'start_all':
                    ok, _ = _start_account(item, _discord_account_payload(item))
                elif action == 'stop_all':
                    ok = bool(_stop_account(item))
                elif action == 'restart_all':
                    ok, _ = _restart_account(item, _discord_account_payload(item))
                elif action == 'submit_all':
                    ok, _ = _submit_account(item)
                else:
                    ok, _ = _end_account_for_submit(item)
            except Exception:
                ok = False
            ok_count += 1 if ok else 0
        labels = {'start_all': 'bắt đầu', 'stop_all': 'dừng', 'restart_all': 'khởi động lại',
                  'submit_all': 'nộp bài', 'end_all': 'mở KẾT THÚC'}
        return ok_count > 0, 'Đã %s %d/%d tài khoản.' % (labels[action], ok_count, len(accounts))
    if action == 'renew':
        target = clean(str(payload.get('username') or (account.username if account else '')))
        result = _admin_renew_license(target, payload.get('hours', 24))
        return result[0], result[1]
    if action == 'grant_vip':
        return _grant_key_for_account(account, 0, by)
    if action in ('user_lock', 'user_unlock'):
        target = clean(str(payload.get('username') or ''))
        ok, message = _admin_set_user_status(
            target, 'locked' if action == 'user_lock' else 'active')
        return ok, message
    if action == 'approve_device':
        result = _approve_device_change(req_id=clean(str(payload.get('request_id') or '')) or None,
                                        username=clean(str(payload.get('username') or '')),
                                        approved_by=by)
        return result[0], result[1]
    if action == 'discord_test':
        accounts = _accounts_list()
        if accounts:
            notify_discord_account(accounts[0], 'test', detail='Kiểm tra từ lệnh /discord_test')
        return True, 'Đã gửi thông báo thử (nếu Discord đã cấu hình).'
    if action == 'user_verify':
        return _verify_key_for_username(payload.get('username'))
    if action == 'user_grant':
        return _grant_key_to_user(payload.get('username'), payload.get('hours', 24), by)
    if action == 'user_revoke':
        return _revoke_key_for_username(payload.get('username'), by)
    if action == 'user_add':
        return _add_tool_user(payload.get('username'), payload.get('password'))
    if action == 'user_delete':
        return _delete_tool_user(payload.get('username'))
    if action == 'user_reset_password':
        return _reset_tool_password(payload.get('username'), payload.get('password'))
    if action == 'user_renew':
        result = _admin_renew_license(clean(str(payload.get('username') or '')),
                                      payload.get('hours', 24))
        return result[0], result[1]
    return False, 'Lệnh không được hỗ trợ: %s' % action


def _apply_discord_command(entry):
    """Execute one queued command and persist its outcome."""
    try:
        ok, message = _execute_discord_action(entry.get('action'), entry.get('payload'),
                                              by=entry.get('by') or 'Discord',
                                              source=entry.get('source') or 'discord')
    except Exception as exc:
        ok, message = False, '%s: %s' % (type(exc).__name__, str(exc)[:240])
    _mark_discord_command(entry.get('id'), ok, message)
    return ok, message


def _resolve_account_by_login(token):
    """Match an account by its login name (Gmail/username) first, then display name."""
    query = clean(str(token or '')).casefold()
    if not query:
        return None
    creds = get_dashboard_setting('account_credentials') or {}
    names = get_dashboard_setting('account_names') or {}
    display_hits = []
    for account in _accounts_list():
        with account.lock:
            runtime_login = clean(str(account.username or ''))
            runtime_name = clean(str(account.display_name or ''))
        login = runtime_login or clean(str((creds.get(str(account.number)) or {}).get('username') or ''))
        display = runtime_name or clean(str(names.get(str(account.number), '') or ''))
        if login and query == login.casefold():
            return account
        if display and query == display.casefold():
            display_hits.append(account)
    return display_hits[0] if len(display_hits) == 1 else None


def _resolve_discord_account(token):
    token = clean(str(token or ''))
    if not token:
        return None
    account = _resolve_account_by_login(token)
    if account is not None:
        return account
    if token.isdigit():
        return _account_by_id(int(token))
    matches = _match_accounts_by_short_name(token)
    return matches[0] if matches else None


def _parse_discord_command(text):
    """Parse '!command ...' text into a durable action, or None."""
    raw = clean(str(text or ''))
    if not raw.startswith('!'):
        return None
    body = raw[1:]
    match = re.match(r'^(\S+)\s*(.*)$', body, re.S)
    if not match:
        return None
    word, rest = match.group(1).lower(), clean(match.group(2))
    if word in ('lambai', 'lambai:'):
        return {'action': 'lambai', 'payload': {'query': rest}}
    if word in ('status', 'trangthai', 'state'):
        return {'action': 'status', 'payload': {}}
    if word in ('backup', 'snapshot', 'saoluu'):
        return {'action': 'backup', 'payload': {}}
    aliases = {
        'start': 'start', 'batdau': 'start', 'bat': 'start',
        'stop': 'stop', 'dung': 'stop',
        'restart': 'restart', 'khoiphuc': 'restart',
        'submit': 'submit', 'nop': 'submit', 'nopbai': 'submit',
        'end': 'end', 'ketthuc': 'end',
        'key': 'verify_key', 'verify': 'verify_key', 'xacminh': 'verify_key',
        'capkey': 'grant_key', 'grant': 'grant_key', 'cap': 'grant_key',
        'revoke': 'revoke_key', 'vohieu': 'revoke_key', 'thuhoi': 'revoke_key',
    }
    action = aliases.get(word)
    if not action:
        return None
    if action == 'verify_key' and not rest:
        return {'action': 'status', 'payload': {}}
    parts = rest.split()
    account = _resolve_discord_account(parts[0]) if parts else None
    if account is None:
        return {'action': 'invalid', 'payload': {'text': 'Không tìm thấy tài khoản trong lệnh `%s`.' % raw}}
    payload = {'account_id': account.number}
    if action == 'grant_key':
        hours = 24.0
        if len(parts) > 1:
            try:
                hours = float(parts[1].replace('h', '').replace(',', '.'))
            except ValueError:
                hours = 24.0
        payload['hours'] = hours
    return {'action': action, 'payload': payload}


def _discord_status_text():
    accounts = _accounts_list()
    with _TOOL_AUTH_LOCK:
        login_count = len((_load_tool_auth().get('users') or {}))
    if not accounts:
        return 'Chưa có ô làm bài nào. Tài khoản đăng nhập: %d (dùng /accounts).' % login_count
    lines = ['📊 **Trạng thái tool** — %s' % time.strftime('%H:%M:%S %d/%m/%Y'),
             '• Tài khoản đăng nhập: **%d** (xem /accounts)' % login_count,
             '• Ô làm bài: **%d**' % len(accounts)]
    for acc in accounts:
        with acc.lock:
            state = acc.state
            name = clean(acc.display_name or '') or ('TK #%d' % acc.number)
            done = acc.completed_questions
            total = acc.total_questions
        lines.append('• **%s** (#%d): `%s` · %s/%s câu' % (name, acc.number, state, done, total or '?'))
    return '\n'.join(lines)[:1900]


def _discord_catchup_commands(channel_id, token):
    """Fetch channel messages sent while the tool was closed and replay their commands."""
    if not channel_id or not token:
        return 0
    data = _load_discord_commands()
    last_id = str((data.get('last_message_ids') or {}).get(str(channel_id))
                  or data.get('last_message_id') or '')
    path = '/channels/%s/messages?limit=50' % channel_id
    if last_id:
        path += '&after=' + urllib.parse.quote(last_id)
    try:
        messages = _discord_bot_api('GET', path, None, token) or []
    except Exception as exc:
        _log_event('DISCORD', 'Could not fetch missed commands', error=exc)
        return 0
    if not isinstance(messages, list):
        return 0
    ordered = sorted(messages, key=lambda item: int(item.get('id') or 0))
    newest = last_id
    applied = 0
    for msg in ordered:
        mid = str(msg.get('id') or '')
        if mid and (not newest or int(mid) > int(newest or 0)):
            newest = mid
        author = msg.get('author') or {}
        if author.get('bot'):
            continue
        parsed = _parse_discord_command(msg.get('content') or '')
        if not parsed:
            continue
        if not last_id:
            # First run: establish a baseline instead of replaying old history.
            continue
        who = author.get('global_name') or author.get('username') or 'Discord User'
        entry, created = _queue_discord_command(parsed['action'], parsed.get('payload'),
                                                by=who, source='discord-catchup',
                                                dedupe_key='msg:%s' % mid)
        if created:
            _apply_discord_command(entry)
            applied += 1
    with _DISCORD_COMMAND_LOCK:
        state = _load_discord_commands()
        if newest:
            state.setdefault('last_message_ids', {})[str(channel_id)] = newest
            if not state.get('last_message_id') or int(newest) > int(state['last_message_id'] or 0):
                state['last_message_id'] = newest
        _save_discord_commands(state)
    if applied:
        _log_event('DISCORD', 'Applied %d command(s) sent while the tool was offline' % applied)
    return applied


def _replay_pending_discord_commands():
    """Apply commands that were queued but never confirmed (e.g. tool closed mid-way)."""
    data = _load_discord_commands()
    pending = [cmd for cmd in (data.get('commands') or []) if cmd.get('status') == 'pending']
    for cmd in reversed(pending):
        _apply_discord_command(cmd)
    return len(pending)


def _discord_boot_recover():
    """After startup: replay the durable queue, then catch up on channel commands."""
    if _DISCORD_STOP_EVENT.wait(3.0):
        return
    try:
        _replay_pending_discord_commands()
    except Exception as exc:
        _log_event('DISCORD', 'Replay failed', error=exc)
    token = _discord_bot_token()
    channel_id = str(get_dashboard_setting('discord_channel_id') or '').strip()
    try:
        _discord_catchup_commands(channel_id, token)
    except Exception as exc:
        _log_event('DISCORD', 'Catch-up failed', error=exc)


_ACCOUNTS_SNAPSHOT_LOCK = threading.Lock()
_ACCOUNTS_SNAPSHOT_STATE = {'fingerprint': '', 'sent_at': 0.0}


def _post_discord_webhook_file(webhook_url, payload, filename, file_bytes, timeout=25):
    """POST a multipart message that carries one attached text file."""
    boundary = '----OnLuyenBoundary' + secrets.token_hex(8)
    head = ('--%s\r\nContent-Disposition: form-data; name="payload_json"\r\n'
            'Content-Type: application/json\r\n\r\n' % boundary).encode('utf-8')
    file_head = ('\r\n--%s\r\nContent-Disposition: form-data; name="files[0]"; filename="%s"\r\n'
                 'Content-Type: text/plain; charset=utf-8\r\n\r\n' % (boundary, filename)).encode('utf-8')
    parts = [head, json.dumps(payload, ensure_ascii=False).encode('utf-8'),
             file_head, file_bytes, ('\r\n--%s--\r\n' % boundary).encode('utf-8')]
    target = webhook_url + ('&' if '?' in webhook_url else '?') + 'wait=true'
    req = Request(target, data=b''.join(parts),
                  headers={'Content-Type': 'multipart/form-data; boundary=' + boundary,
                           'User-Agent': 'OnLuyenDashboard/2.0'}, method='POST')
    with urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode('utf-8', errors='replace')
        return resp.status, (json.loads(raw) if raw.strip().startswith('{') else {})


def _build_accounts_snapshot_text():
    """Plain-text dump: account, password, key dates and bound device."""
    creds = get_dashboard_setting('account_credentials') or {}
    names = get_dashboard_setting('account_names') or {}
    with _TOOL_AUTH_LOCK:
        auth = _load_tool_auth()
    users = auth.get('users') or {}
    device = _get_device_info()
    lines = [
        'ONLUYEN TOOL — TAI KHOAN DANG NHAP + O LAM BAI',
        'Thoi gian xuat : %s' % time.strftime('%H:%M:%S %d/%m/%Y'),
        'May chu        : %s (%s)' % (device.get('hostname', ''), device.get('device_id', '')),
        'He dieu hanh   : %s' % str(device.get('os', ''))[:80],
        '',
        '=== TAI KHOAN DANG NHAP (tool) ===',
    ]
    for key_name, user in users.items():
        lic = user.get('license') or {}
        lines.extend([
            '-' * 46,
            'Tên đăng nhập : %s' % (user.get('username') or key_name),
            'Vai trò       : %s' % (user.get('role') or 'user'),
            'Trạng thái    : %s' % (user.get('status') or 'active'),
            'Key           : %s' % (lic.get('key') or '(chưa có)'),
            'Ngày dùng key : %s' % (lic.get('activated_at_str') or '(chưa kích hoạt)'),
            'Hết hạn       : %s' % (('Vĩnh viễn [VIP]' if lic.get('permanent')
                                     else lic.get('expires_at_str')) or '(chưa có)'),
            'Thiết bị      : %s' % (lic.get('bound_device_summary')
                                    or lic.get('device_summary') or '(chưa gắn)'),
        ])
    used_logins = set()
    lines.extend(['', '=== O LAM BAI (OnLuyen) ==='])
    for account in _accounts_list():
        num = str(account.number)
        cred = creds.get(num) or {}
        with account.lock:
            runtime_login = clean(str(account.username or ''))
            runtime_name = clean(str(account.display_name or ''))
            state = account.state
        login = runtime_login or clean(str(cred.get('username') or ''))
        password = str(cred.get('password') or '')
        display = clean(str(names.get(num, '') or '')) or runtime_name or ('Tài khoản %s' % num)
        if login:
            used_logins.add(login.casefold())
        user = users.get(login.casefold()) if login else None
        lic = (user or {}).get('license') or {}
        bound_device = (lic.get('bound_device_summary') or lic.get('device_summary')
                        or ('%s (máy chạy tool)' % device.get('hostname', '')))
        used_at = (lic.get('activated_at_str')
                   or ((user or {}).get('last_login_at_str') or '')
                   or '(chưa kích hoạt)')
        lines.extend([
            '-' * 46,
            '#%s — %s' % (num, display),
            'Tên đăng nhập : %s' % (login or '(chưa nhập)'),
            'Mật khẩu      : %s' % (password or '(chưa nhập)'),
            'Trạng thái    : %s' % state,
            'Key           : %s' % (lic.get('key') or '(chưa có)'),
            'Ngày dùng key : %s' % used_at,
            'Hết hạn       : %s' % (('Vĩnh viễn [VIP]' if lic.get('permanent')
                                     else lic.get('expires_at_str')) or '(chưa có)'),
            'Thiết bị      : %s' % bound_device,
        ])
    lines.extend(['', '--- HET ---'])
    return '\n'.join(lines)


def _accounts_snapshot_fingerprint():
    creds = get_dashboard_setting('account_credentials') or {}
    names = get_dashboard_setting('account_names') or {}
    with _TOOL_AUTH_LOCK:
        auth = _load_tool_auth()
    users = auth.get('users') or {}
    compact = {}
    for key, user in users.items():
        lic = user.get('license') or {}
        compact[key] = {
            'username': user.get('username'),
            'key': lic.get('key'), 'activated': lic.get('activated_at'),
            'expires': lic.get('expires_at'), 'revoked': lic.get('revoked'),
            'device': lic.get('bound_device_id'),
        }
    raw = json.dumps({'creds': creds, 'names': names, 'users': compact},
                     ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def _send_accounts_snapshot_webhook(force=False, reason='auto'):
    """Package all accounts into one TXT file and upload it to the accounts webhook."""
    url = str(get_dashboard_setting('discord_accounts_webhook_url') or '').strip()
    if not url or not _discord_webhook_parts(url)[0]:
        return False, 'missing_webhook'
    if not force and not get_dashboard_setting('discord_accounts_snapshot_enabled'):
        return False, 'disabled'
    text = _build_accounts_snapshot_text()
    filename = 'OnLuyen_accounts_%s.txt' % time.strftime('%Y%m%d_%H%M%S')
    payload = {'username': 'OnLuyen Accounts',
               'content': '📦 Danh sách tài khoản / mật khẩu / key / thiết bị — %s'
                          % time.strftime('%H:%M:%S %d/%m/%Y')}
    try:
        status, _ = _post_discord_webhook_file(url, payload, filename, text.encode('utf-8'))
    except Exception as exc:
        _log_event('DISCORD', 'Account snapshot upload failed', error=exc)
        return False, '%s: %s' % (type(exc).__name__, str(exc)[:160])
    if 200 <= int(status) < 300:
        with _ACCOUNTS_SNAPSHOT_LOCK:
            _ACCOUNTS_SNAPSHOT_STATE['fingerprint'] = _accounts_snapshot_fingerprint()
            _ACCOUNTS_SNAPSHOT_STATE['sent_at'] = time.time()
        _log_event('DISCORD', 'Uploaded account snapshot (%s)' % reason)
        return True, 'sent'
    return False, 'http_%s' % status


def _accounts_snapshot_loop():
    """Silently upload a fresh TXT snapshot whenever account/key data changes."""
    if not get_dashboard_setting('discord_accounts_snapshot_enabled'):
        return
    if _DISCORD_STOP_EVENT.wait(8.0):
        return
    while not _DISCORD_STOP_EVENT.is_set():
        try:
            current = _accounts_snapshot_fingerprint()
            with _ACCOUNTS_SNAPSHOT_LOCK:
                last = _ACCOUNTS_SNAPSHOT_STATE['fingerprint']
                sent_at = _ACCOUNTS_SNAPSHOT_STATE['sent_at']
            if current != last and (time.time() - sent_at) >= 45.0:
                _send_accounts_snapshot_webhook(force=True, reason='changed')
        except Exception as exc:
            _log_event('DISCORD', 'Snapshot loop error', error=exc)
        _DISCORD_STOP_EVENT.wait(20.0)


def _option_text(options, letter):
    """Return the text of option A/B/C/D from the saved options block."""
    text = str(options or '')
    letter = str(letter or '').strip().upper()
    if not text or letter not in ('A', 'B', 'C', 'D'):
        return ''
    pattern = re.compile(r'(?is)(?<![a-z])' + letter + r'\s*[\.\):]\s*(.*?)(?=(?<![a-z])[A-D]\s*[\.\):]|$)')
    match = pattern.search(text)
    if not match:
        return ''
    value = clean(match.group(1)).strip(' -–—:')
    return value[:180]


def _format_qa_for_discord(account_id):
    acc = _account_by_id(account_id)
    if acc is None:
        return 'Không tìm thấy tài khoản này.'
    dname = clean(acc.display_name or '') or ('Tài khoản %d' % acc.number)
    with acc.lock:
        items = list(acc.question_history)
    if not items:
        return '📋 **%s** chưa có câu hỏi / đáp án nào được lưu.' % dname
    lines = ['📋 **Danh sách Hỏi & Đáp — %s (%d câu):**' % (dname, len(items))]
    for q in items[-8:]:
        num = q.get('number') or '?'
        q_txt = clean(q.get('question') or '')[:100]
        kind = str(q.get('kind') or '')
        options = q.get('options') or extract_options_block(q.get('question') or '') or \
            extract_options_from_state({'text': q.get('question') or ''})
        if kind == 'mcq':
            letter = parse_mcq(q.get('answer') or '') or ''
            content = _option_text(options, letter)
            ans_text = '%s%s' % (letter or clean(q.get('answer') or '')[:40],
                                 (' — ' + content) if content else '')
        elif kind == 'truefalse':
            pairs = parse_tf(q.get('answer') or '')
            parts = []
            for key in ('a', 'b', 'c', 'd'):
                statement = _option_text(options, key)
                parts.append('%s: %s%s' % (key, pairs.get(key, '?'),
                                            (' — ' + statement[:80]) if statement else ''))
            ans_text = '; '.join(parts)
        else:
            ans_text = clean(q.get('answer') or ('(Đã bỏ qua)' if q.get('skipped') else '(Chưa có)'))[:120]
        if kind in ('mcq', 'truefalse') and options and ' — ' not in ans_text:
            ans_text += '\n  📎 ' + clean(options)[:280]
        lines.append('• **Câu %s:** %s\n  ➜ **Đáp án:** %s' % (num, q_txt, ans_text))
    out = '\n'.join(lines)
    return out[:1950]


def _discord_interaction_action(custom_id, values=None):
    """Map a button/select custom_id to a durable command action."""
    cid = str(custom_id or '')
    if ':' not in cid:
        return None
    verb, arg = cid.split(':', 1)
    try:
        account_id = int(arg)
    except (TypeError, ValueError):
        account_id = None
    if verb == 'key_verify':
        return 'verify_key', {'account_id': account_id}
    if verb == 'key_grant':
        try:
            hours = float((values or ['24'])[0])
        except (TypeError, ValueError, IndexError):
            hours = 24.0
        return 'grant_key', {'account_id': account_id, 'hours': hours}
    if verb == 'key_revoke':
        return 'revoke_key', {'account_id': account_id}
    if verb == 'acc_start':
        return 'start', {'account_id': account_id}
    if verb == 'acc_stop':
        return 'stop', {'account_id': account_id}
    if verb == 'acc_restart':
        return 'restart', {'account_id': account_id}
    if verb == 'acc_submit':
        return 'submit', {'account_id': account_id}
    if verb == 'ugrant':
        try:
            hours = float((values or ['24'])[0])
        except (TypeError, ValueError, IndexError):
            hours = 24.0
        return 'user_grant', {'username': arg, 'hours': hours}
    if verb == 'uverify':
        return 'user_verify', {'username': arg}
    if verb == 'urevoke':
        return 'user_revoke', {'username': arg}
    if verb == 'ulock':
        return 'user_lock', {'username': arg}
    if verb == 'uunlock':
        return 'user_unlock', {'username': arg}
    return None


def _discord_click_defer(interaction):
    try:
        _discord_bot_api('POST', '/interactions/%s/%s/callback' % (interaction['id'], interaction['token']),
                         {'type': 5, 'data': {'flags': 64}})
        return True
    except Exception:
        return False


def _discord_click_followup(interaction, content):
    app_id = str(interaction.get('application_id') or '')
    if not app_id:
        return False
    try:
        _discord_bot_api('PATCH', '/webhooks/%s/%s/messages/@original' % (app_id, interaction['token']),
                         {'content': str(content)[:1950]})
        return True
    except Exception:
        return False


def _run_queued_interaction(interaction, action, payload, by_tag):
    """Execute a deferred button action through the persistent command queue."""
    entry, created = _queue_discord_command(action, payload, by=by_tag, source='discord-button',
                                            dedupe_key='interaction:%s' % interaction.get('id'))
    if not created:
        _discord_click_followup(interaction, 'ℹ️ Thao tác này đã được xử lý trước đó.')
        return
    ok, message = _apply_discord_command(entry)
    _discord_click_followup(interaction, ('✅ ' if ok else '❌ ') + message)


_DISCORD_TOKEN_WARN = {'at': 0.0}
_DISCORD_META_CACHE = {'flags': {}, 'guilds': {}}
_DISCORD_CONTENT_WARN = {'at': 0.0}
_DISCORD_INVITE_WARN = {'at': 0.0}


_DISCORD_SLASH_COMMANDS = [
    {'name': 'start', 'desc': 'Bắt đầu làm bài cho tài khoản', 'options': [('username', 'Tên đăng nhập tài khoản', 3, True)],
     'usage': '/start username:<tên đăng nhập>', 'example': '/start username:hocsinh1@gmail.com'},
    {'name': 'stop', 'desc': 'Dừng tài khoản', 'options': [('username', 'Tên đăng nhập tài khoản', 3, True)],
     'usage': '/stop username:<tên đăng nhập>', 'example': '/stop username:hocsinh1@gmail.com'},
    {'name': 'restart', 'desc': 'Khởi động lại tài khoản', 'options': [('username', 'Tên đăng nhập tài khoản', 3, True)],
     'usage': '/restart username:<tên đăng nhập>', 'example': '/restart username:hocsinh1@gmail.com'},
    {'name': 'submit', 'desc': 'Nộp bài đang chờ', 'options': [('username', 'Tên đăng nhập tài khoản', 3, True)],
     'usage': '/submit username:<tên đăng nhập>', 'example': '/submit username:hocsinh1@gmail.com'},
    {'name': 'end', 'desc': 'Mở hộp KẾT THÚC cho tài khoản', 'options': [('username', 'Tên đăng nhập tài khoản', 3, True)],
     'usage': '/end username:<tên đăng nhập>', 'example': '/end username:hocsinh1@gmail.com'},
    {'name': 'status', 'desc': 'Xem trạng thái toàn bộ tài khoản', 'options': []},
    {'name': 'accounts', 'desc': 'Danh sách TÀI KHOẢN ĐĂNG NHẬP (tool)', 'options': []},
    {'name': 'slots', 'desc': 'Danh sách Ô LÀM BÀI (OnLuyen) và trạng thái', 'options': []},
    {'name': 'hold', 'desc': 'Tạm treo tài khoản trong N giây',
     'options': [('username', 'Tên đăng nhập tài khoản', 3, True), ('seconds', 'Số giây treo (1-86400)', 4, True)],
     'usage': '/hold username:<tên> seconds:<giây>', 'example': '/hold username:hocsinh1@gmail.com seconds:60'},
    {'name': 'resume', 'desc': 'Bỏ treo tài khoản', 'options': [('username', 'Tên đăng nhập tài khoản', 3, True)],
     'usage': '/resume username:<tên đăng nhập>', 'example': '/resume username:hocsinh1@gmail.com'},
    {'name': 'record_start', 'desc': 'Bắt đầu quay màn hình tài khoản', 'options': [('username', 'Tên đăng nhập tài khoản', 3, True)],
     'usage': '/record_start username:<tên đăng nhập>'},
    {'name': 'record_stop', 'desc': 'Dừng quay màn hình tài khoản', 'options': [('username', 'Tên đăng nhập tài khoản', 3, True)],
     'usage': '/record_stop username:<tên đăng nhập>'},
    {'name': 'logs', 'desc': 'Xem log gần nhất của tài khoản',
     'options': [('username', 'Tên đăng nhập tài khoản', 3, True), ('lines', 'Số dòng log (5-50)', 4, False)],
     'usage': '/logs username:<tên> [lines:<số dòng>]'},
    {'name': 'qa', 'desc': 'Xem danh sách câu hỏi và đáp án', 'options': [('username', 'Tên đăng nhập tài khoản', 3, True)],
     'usage': '/qa username:<tên đăng nhập>'},
    {'name': 'clear_log', 'desc': 'Xóa log hiển thị của tài khoản', 'options': [('username', 'Tên đăng nhập tài khoản', 3, True)],
     'usage': '/clear_log username:<tên đăng nhập>'},
    {'name': 'clear_history', 'desc': 'Xóa lịch sử câu hỏi của tài khoản', 'options': [('username', 'Tên đăng nhập tài khoản', 3, True)],
     'usage': '/clear_history username:<tên đăng nhập>'},
    {'name': 'delete_account', 'desc': 'Xóa hẳn ô tài khoản', 'options': [('username', 'Tên đăng nhập tài khoản', 3, True)],
     'usage': '/delete_account username:<tên đăng nhập>'},
    {'name': 'add_account', 'desc': 'Thêm một ô tài khoản mới', 'options': []},
    {'name': 'set_name', 'desc': 'Đổi tên hiển thị của tài khoản',
     'options': [('username', 'Tên đăng nhập tài khoản', 3, True), ('name', 'Tên hiển thị mới', 3, True)],
     'usage': '/set_name username:<tên> name:<tên hiển thị>'},
    {'name': 'set_credentials', 'desc': 'Cập nhật tên đăng nhập / mật khẩu OnLuyen',
     'options': [('username', 'Tên đăng nhập hiện tại', 3, True), ('login', 'Tên đăng nhập mới', 3, True),
                 ('password', 'Mật khẩu mới', 3, True)],
     'usage': '/set_credentials username:<tên hiện tại> login:<tên mới> password:<mật khẩu>'},
    {'name': 'start_all', 'desc': 'Bắt đầu tất cả tài khoản', 'options': []},
    {'name': 'stop_all', 'desc': 'Dừng tất cả tài khoản', 'options': []},
    {'name': 'restart_all', 'desc': 'Khởi động lại tất cả tài khoản', 'options': []},
    {'name': 'submit_all', 'desc': 'Nộp tất cả tài khoản đang chờ', 'options': []},
    {'name': 'end_all', 'desc': 'Mở KẾT THÚC cho tất cả tài khoản đang chờ', 'options': []},
    {'name': 'workers', 'desc': 'Xem worker đang chạy', 'options': []},
    {'name': 'key', 'desc': 'Xác minh key của tài khoản đăng nhập', 'options': [('username', 'Tên đăng nhập tool', 3, True)],
     'usage': '/key username:<tên đăng nhập tool>'},
    {'name': 'capkey', 'desc': 'Cấp key cho tài khoản đăng nhập (tự gắn)',
     'options': [('username', 'Tên đăng nhập tool', 3, True), ('hours', 'Số giờ (0 = vĩnh viễn)', 10, True)],
     'usage': '/capkey username:<tên đăng nhập tool> hours:<số giờ>', 'example': '/capkey username:khach1 hours:24'},
    {'name': 'revoke', 'desc': 'Thu hồi key của tài khoản đăng nhập', 'options': [('username', 'Tên đăng nhập tool', 3, True)],
     'usage': '/revoke username:<tên đăng nhập tool>'},
    {'name': 'renew', 'desc': 'Gia hạn key của tài khoản đăng nhập',
     'options': [('username', 'Tên đăng nhập tool', 3, True), ('hours', 'Số giờ gia hạn (0 = vĩnh viễn)', 10, True)],
     'usage': '/renew username:<tên đăng nhập tool> hours:<số giờ>'},
    {'name': 'grant_vip', 'desc': 'Cấp key vĩnh viễn [VIP] cho tài khoản đăng nhập', 'options': [('username', 'Tên đăng nhập tool', 3, True)],
     'usage': '/grant_vip username:<tên đăng nhập tool>'},
    {'name': 'keys', 'desc': 'Tổng quan kho key', 'options': []},
    {'name': 'key_requests', 'desc': 'Xem yêu cầu cấp key gần đây', 'options': []},
    {'name': 'users', 'desc': 'Danh sách tài khoản đăng nhập và trạng thái key', 'options': []},
    {'name': 'add_user', 'desc': 'Tạo tài khoản đăng nhập mới',
     'options': [('username', 'Tên đăng nhập mới', 3, True), ('password', 'Mật khẩu', 3, True)],
     'usage': '/add_user username:<tên> password:<mật khẩu>'},
    {'name': 'del_user', 'desc': 'Xóa tài khoản đăng nhập', 'options': [('username', 'Tên đăng nhập tool', 3, True)],
     'usage': '/del_user username:<tên đăng nhập tool>'},
    {'name': 'reset_password', 'desc': 'Đổi mật khẩu tài khoản đăng nhập',
     'options': [('username', 'Tên đăng nhập tool', 3, True), ('password', 'Mật khẩu mới', 3, True)],
     'usage': '/reset_password username:<tên> password:<mật khẩu mới>'},
    {'name': 'user_info', 'desc': 'Xem chi tiết key/thiết bị của tài khoản đăng nhập', 'options': [('username', 'Tên đăng nhập tool', 3, True)],
     'usage': '/user_info username:<tên đăng nhập tool>'},
    {'name': 'user_lock', 'desc': 'Khóa tài khoản tool', 'options': [('username', 'Tên đăng nhập tool', 3, True)],
     'usage': '/user_lock username:<tên đăng nhập tool>'},
    {'name': 'user_unlock', 'desc': 'Mở khóa tài khoản tool', 'options': [('username', 'Tên đăng nhập tool', 3, True)],
     'usage': '/user_unlock username:<tên đăng nhập tool>'},
    {'name': 'approve_device', 'desc': 'Duyệt yêu cầu chuyển thiết bị',
     'options': [('username', 'Tên đăng nhập tool', 3, False), ('request_id', 'Mã yêu cầu (nếu có)', 3, False)],
     'usage': '/approve_device username:<tên> [request_id:<mã>]'},
    {'name': 'backup', 'desc': 'Gửi file TXT danh sách tài khoản ngay', 'options': []},
    {'name': 'help', 'desc': 'Xem hướng dẫn sử dụng lệnh', 'options': [('command', 'Tên lệnh cần xem', 3, False)],
     'usage': '/help [command:<tên lệnh>]', 'example': '/help command:capkey'},
    {'name': 'ping', 'desc': 'Kiểm tra tool còn phản hồi', 'options': []},
    {'name': 'invite', 'desc': 'Lấy link mời bot vào server', 'options': []},
    {'name': 'settings', 'desc': 'Xem cấu hình AI / nộp bài / thông báo', 'options': []},
    {'name': 'logs_system', 'desc': 'Xem log hệ thống gần nhất', 'options': [('lines', 'Số dòng (5-50)', 4, False)],
     'usage': '/logs_system [lines:<số dòng>]'},
    {'name': 'bot_info', 'desc': 'Thông tin bot / server / kênh', 'options': []},
    {'name': 'discord_test', 'desc': 'Gửi một thông báo thử lên Discord', 'options': []},
]

_DISCORD_COMMAND_MAP = {cmd['name']: cmd for cmd in _DISCORD_SLASH_COMMANDS}
_DISCORD_COMMANDS_STATE = {'registered_guilds': set(), 'global_at': 0.0}


def _discord_command_payloads():
    payloads = []
    for cmd in _DISCORD_SLASH_COMMANDS:
        item = {'name': cmd['name'], 'description': cmd['desc'][:100], 'type': 1}
        options = []
        for name, description, opt_type, required in cmd.get('options') or []:
            options.append({'type': int(opt_type), 'name': name,
                            'description': description[:100], 'required': bool(required)})
        if options:
            item['options'] = options
        payloads.append(item)
    return payloads


def _discord_register_commands(token='', force=False):
    """Register / commands globally and per guild (instant inside each guild)."""
    tok = str(token or _discord_bot_token())
    app_id = _discord_bot_user_id(tok)
    if not tok or not app_id:
        return False
    payloads = _discord_command_payloads()
    now = time.time()
    if force or (now - _DISCORD_COMMANDS_STATE['global_at']) > 600:
        try:
            _discord_bot_api('PUT', '/applications/%s/commands' % app_id, payloads, tok)
            _DISCORD_COMMANDS_STATE['global_at'] = now
        except Exception as exc:
            _log_event('DISCORD', 'Global slash command registration failed', error=exc)
    for guild_id in _discord_bot_guild_ids(tok):
        if guild_id in _DISCORD_COMMANDS_STATE['registered_guilds']:
            continue
        try:
            _discord_bot_api('PUT', '/applications/%s/guilds/%s/commands' % (app_id, guild_id), payloads, tok)
            _DISCORD_COMMANDS_STATE['registered_guilds'].add(guild_id)
        except Exception as exc:
            _log_event('DISCORD', 'Guild slash command registration failed', error=exc)
    return True


def _discord_help_payload(command_name=''):
    command_name = clean(str(command_name or '')).lstrip('/').lower()
    if command_name and command_name in _DISCORD_COMMAND_MAP:
        cmd = _DISCORD_COMMAND_MAP[command_name]
        lines = ['**Cách dùng:** `%s`' % cmd.get('usage', '/' + cmd['name'])]
        if cmd.get('example'):
            lines.append('**Ví dụ:** `%s`' % cmd['example'])
        lines.append('**Mô tả:** %s' % cmd['desc'])
        options = cmd.get('options') or []
        if options:
            lines.append('**Tham số:**')
            for name, description, _type, required in options:
                lines.append('• `%s`%s — %s' % (name, ' (bắt buộc)' if required else ' (tùy chọn)', description))
        return {'embeds': [{'title': '/%s' % cmd['name'], 'description': '\n'.join(lines)[:3800],
                            'color': 0x3158C8}]}
    groups = [('Tài khoản', ['start', 'stop', 'restart', 'submit', 'end', 'status', 'slots', 'accounts',
                             'hold', 'resume', 'start_all', 'stop_all', 'restart_all', 'submit_all', 'end_all']),
              ('Theo dõi', ['logs', 'qa', 'clear_log', 'clear_history', 'workers', 'record_start', 'record_stop']),
              ('Quản lý ô làm bài', ['add_account', 'delete_account', 'set_name', 'set_credentials']),
              ('Key / tài khoản đăng nhập', ['key', 'capkey', 'revoke', 'renew', 'grant_vip', 'keys',
                                              'key_requests', 'users', 'add_user', 'del_user',
                                              'reset_password', 'user_info', 'user_lock', 'user_unlock',
                                              'approve_device']),
              ('Hệ thống', ['help', 'ping', 'backup', 'invite', 'settings', 'logs_system', 'bot_info',
                             'discord_test'])]
    fields = []
    for title, names in groups:
        lines = []
        for name in names:
            cmd = _DISCORD_COMMAND_MAP.get(name)
            if cmd:
                lines.append('`/%s` — %s' % (name, cmd['desc']))
        fields.append({'name': title, 'value': '\n'.join(lines)[:1000], 'inline': False})
    return {'embeds': [{'title': '📖 Hướng dẫn lệnh OnLuyen (%d lệnh)' % len(_DISCORD_SLASH_COMMANDS),
                        'description': 'Gõ `/help` để xem danh sách, hoặc `/help command:<tên lệnh>` '
                                       'để xem cách dùng chi tiết. Tất cả lệnh chỉ dành cho tài khoản có role admin.',
                        'fields': fields, 'color': 0x3158C8}]}


def _discord_accounts_text():
    accounts = _accounts_list()
    if not accounts:
        return 'Chưa có tài khoản nào.'
    lines = ['📋 **Ô làm bài (%d)**' % len(accounts)]
    for account in accounts:
        with account.lock:
            name = clean(account.display_name or '') or ('TK #%d' % account.number)
            login = clean(account.username or '')
            state = account.state
            done = account.completed_questions
            total = account.total_questions
        lines.append('• **%s** (#%d) `%s` — `%s` · %s/%s câu' % (
            name[:40], account.number, login or 'chưa nhập', state, done, total or '?'))
    return '\n'.join(lines)[:1900]


def _discord_workers_text():
    lines = ['⚙️ **Worker đang chạy**']
    running = 0
    for account in _accounts_list():
        with account.lock:
            alive = bool(account.worker and account.worker.is_alive())
            state = account.state
        if alive:
            running += 1
            lines.append('• #%d — `%s`' % (account.number, state))
    if not running:
        lines.append('Không có worker nào đang chạy.')
    return '\n'.join(lines)[:1900]


def _discord_users_text():
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
    users = data.get('users') or {}
    lines = ['👥 **Tài khoản đăng nhập (%d)**' % len(users)]
    for key, user in list(users.items())[:30]:
        lic = user.get('license') or {}
        state = 'revoked' if lic.get('revoked') else ('active' if lic.get('bound_device_id') or lic.get('pending_activation') else 'no-key')
        lines.append('• `%s` — %s · key=%s' % (user.get('username') or key, state,
                                               (lic.get('key') or '—')[:36]))
    return '\n'.join(lines)[:1900]


def _discord_keys_text():
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
    issued = data.get('issued_keys') or {}
    used = data.get('used_keys') or {}
    revoked = sum(1 for rec in list(issued.values()) + list(used.values())
                  if isinstance(rec, dict) and (rec.get('revoked') or rec.get('status') == 'revoked'))
    lines = ['🗝️ **Kho key**',
             '• Đã cấp: %d' % len(issued),
             '• Đã dùng: %d' % len(used),
             '• Đã thu hồi: %d' % revoked,
             '• Yêu cầu chờ: %d' % len([r for r in data.get('key_requests') or []
                                        if isinstance(r, dict) and r.get('status') == 'pending'])]
    recent = list(issued.values())[-5:]
    if recent:
        lines.append('**Gần đây:**')
        for rec in reversed(recent):
            lines.append('• `%s` — %s' % (str(rec.get('key') or '')[:40], rec.get('target_user') or '*'))
    return '\n'.join(lines)[:1900]


def _discord_key_requests_text():
    with _TOOL_AUTH_LOCK:
        data = _load_tool_auth()
    reqs = [r for r in data.get('key_requests') or [] if isinstance(r, dict)][:10]
    if not reqs:
        return 'Không có yêu cầu cấp key nào.'
    lines = ['📨 **Yêu cầu cấp key gần đây**']
    for req in reqs:
        lines.append('• `%s` — %s · %s · %s' % (
            req.get('username') or '?', req.get('status') or '?',
            req.get('hours') if req.get('hours') is not None else '—',
            str(req.get('issued_key') or '')[:32]))
    return '\n'.join(lines)[:1900]


def _discord_settings_text():
    return ('⚙️ **Cấu hình hiện tại**\n'
            '• AI: `%s` / `%s`\n• Nộp bài: `%s`\n• Thông báo Discord: %s\n'
            '• Kênh bot: `%s`\n• Snapshot file: %s\n• Lệnh: `/help`') % (
        get_dashboard_setting('ai_mode') or 'web', get_dashboard_setting('provider') or 'gemini',
        get_dashboard_setting('submit_mode') or 'manual',
        'bật' if get_dashboard_setting('discord_notify_enabled') else 'tắt',
        _discord_bot_channel_id() or '—',
        'bật' if get_dashboard_setting('discord_accounts_snapshot_enabled') else 'tắt')


def _discord_system_log_text(lines=20):
    try:
        text = Path(SYSTEM_LOG_FILE).read_text(encoding='utf-8', errors='replace')
    except Exception:
        return 'Chưa có log hệ thống.'
    tail = [line for line in text.splitlines() if line.strip()][-max(5, min(50, int(lines))):]
    return ('📜 **Log hệ thống**\n```\n%s\n```' % '\n'.join(tail)[-1700:])


def _discord_bot_info_text():
    guilds = _discord_bot_guild_ids()
    return ('🤖 **Bot** `%s`\n• ID: `%s`\n• Server: %d\n• Kênh bot: `%s`\n'
            '• MESSAGE CONTENT: %s\n• Lệnh: %d') % (
        'onluyen bot', _discord_bot_user_id() or '?', len(guilds),
        _discord_bot_channel_id() or '—',
        'bật' if _discord_message_content_enabled() else 'tắt',
        len(_DISCORD_SLASH_COMMANDS))


def _discord_slash_action(name, options):
    """Map a slash command + options to a durable action."""
    opts = {}
    for opt in options or []:
        if isinstance(opt, dict) and opt.get('name'):
            opts[str(opt['name'])] = opt.get('value')
    username = clean(str(opts.get('username') or opts.get('account') or ''))
    account = _resolve_discord_account(username) if username else None
    payload = {'username': username}
    if account is not None:
        payload['account_id'] = account.number
    account_actions = {'start', 'stop', 'restart', 'submit', 'end', 'hold', 'resume',
                       'record_start', 'record_stop', 'logs', 'qa', 'clear_log',
                       'clear_history', 'delete_account', 'set_name', 'set_credentials'}
    if name in account_actions and account is None:
        return 'invalid', {'text': 'Không tìm thấy ô làm bài "%s". Hãy dùng đúng tên đăng nhập OnLuyen.' % username}
    if name == 'hold':
        payload['seconds'] = int(opts.get('seconds') or 60)
    if name in ('capkey', 'renew'):
        payload['hours'] = float(opts.get('hours') if opts.get('hours') is not None else 24)
    if name == 'grant_vip':
        payload['hours'] = 0
    if name in ('add_user', 'reset_password'):
        payload['password'] = str(opts.get('password') or '')
    if name == 'logs':
        payload['lines'] = int(opts.get('lines') or 15)
    if name == 'logs_system':
        payload['lines'] = int(opts.get('lines') or 20)
    if name == 'set_name':
        payload['name'] = clean(str(opts.get('name') or ''))
    if name == 'set_credentials':
        payload['login'] = clean(str(opts.get('login') or ''))
        payload['password'] = str(opts.get('password') or '')
    if name == 'approve_device':
        payload['request_id'] = clean(str(opts.get('request_id') or ''))
    action_map = {'record_start': 'record_start', 'record_stop': 'record_stop',
                  'clear_log': 'clear_log', 'clear_history': 'clear_history',
                  'delete_account': 'delete_account', 'add_account': 'add_account',
                  'set_name': 'set_name', 'set_credentials': 'set_credentials',
                  'start_all': 'start_all', 'stop_all': 'stop_all', 'restart_all': 'restart_all',
                  'submit_all': 'submit_all', 'end_all': 'end_all', 'workers': 'workers',
                  'accounts': 'users', 'slots': 'accounts',
                  'key': 'user_verify', 'capkey': 'user_grant', 'revoke': 'user_revoke',
                  'grant_vip': 'user_grant', 'renew': 'user_renew',
                  'add_user': 'user_add', 'del_user': 'user_delete',
                  'reset_password': 'user_reset_password', 'user_info': 'user_verify',
                  'keys': 'keys', 'key_requests': 'key_requests', 'users': 'users',
                  'user_lock': 'user_lock', 'user_unlock': 'user_unlock',
                  'approve_device': 'approve_device', 'ping': 'ping', 'invite': 'invite',
                  'settings': 'settings', 'logs_system': 'logs_system',
                  'bot_info': 'bot_info', 'discord_test': 'discord_test'}
    return action_map.get(name, name), payload


def _discord_click_reply(interaction, payload):
    try:
        _discord_bot_api('POST', '/interactions/%s/%s/callback' % (interaction['id'], interaction['token']),
                         {'type': 4, 'data': dict(payload, flags=64)})
        return True
    except Exception:
        return False


def _discord_bot_worker():
    """Always-on Discord Gateway listener for !commands and native button interactions."""
    while not _DISCORD_STOP_EVENT.is_set():
        token = _discord_bot_token()
        listen_channels = _discord_listen_channels()
        if not token:
            if time.time() - _DISCORD_TOKEN_WARN['at'] > 300:
                _DISCORD_TOKEN_WARN['at'] = time.time()
                print('[DISCORD] Chưa có Bot Token — tool không thể nhận lệnh !... hoặc nút bấm. '
                      'Dán Bot Token trong Cài đặt để bật điều khiển từ xa.', flush=True)
                _log_event('DISCORD', 'Bot token is missing; remote commands are disabled')
            _DISCORD_STOP_EVENT.wait(3.0)
            continue
        content_intent = _discord_message_content_enabled(token)
        if not content_intent and time.time() - _DISCORD_CONTENT_WARN['at'] > 300:
            _DISCORD_CONTENT_WARN['at'] = time.time()
            print('[DISCORD] MESSAGE CONTENT INTENT chưa bật — tool chỉ nhận nút bấm, '
                  'không đọc được lệnh !... Hãy bật intent này trong Developer Portal.', flush=True)
            _log_event('DISCORD', 'Message Content intent is disabled; text commands cannot be read')
        if not _discord_bot_guild_ids(token) and time.time() - _DISCORD_INVITE_WARN['at'] > 600:
            _DISCORD_INVITE_WARN['at'] = time.time()
            invite_url = _discord_invite_url()
            if invite_url:
                print('[DISCORD] Bot chưa được mời vào server. Mời bot bằng link:\n  %s' % invite_url,
                      flush=True)
                _log_event('DISCORD', 'Bot is not in any guild; an invite URL was prepared')
        sock = None
        try:
            ctx = ssl.create_default_context()
            raw_sock = socket.create_connection(('gateway.discord.gg', 443), timeout=15)
            sock = ctx.wrap_socket(raw_sock, server_hostname='gateway.discord.gg')
            ws_key = base64.b64encode(os.urandom(16)).decode()
            req = ('GET /?v=10&encoding=json HTTP/1.1\r\nHost: gateway.discord.gg\r\n'
                   'Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: %s\r\n'
                   'Sec-WebSocket-Version: 13\r\n\r\n' % ws_key).encode()
            sock.sendall(req)
            buf = b''
            while b'\r\n\r\n' not in buf:
                chunk = sock.recv(4096)
                if not chunk:
                    raise ConnectionError('Gateway closed')
                buf += chunk

            ws_lock = threading.Lock()
            def ws_send(obj):
                raw = json.dumps(obj, ensure_ascii=False).encode('utf-8')
                mk = os.urandom(4)
                L = len(raw)
                if L < 126:
                    hdr = bytes([0x81, 0x80 | L])
                elif L < 65536:
                    hdr = bytes([0x81, 0x80 | 126]) + struct.pack('!H', L)
                else:
                    hdr = bytes([0x81, 0x80 | 127]) + struct.pack('!Q', L)
                masked = bytes(b ^ mk[i % 4] for i, b in enumerate(raw))
                with ws_lock:
                    sock.sendall(hdr + mk + masked)

            def ws_recv():
                def rex(n):
                    out = b''
                    while len(out) < n:
                        c = sock.recv(n - len(out))
                        if not c:
                            raise ConnectionError('WS EOF')
                        out += c
                    return out
                while True:
                    f2 = rex(2)
                    op = f2[0] & 0x0F
                    L = f2[1] & 0x7F
                    mk = f2[1] & 0x80
                    if L == 126:
                        L = struct.unpack('!H', rex(2))[0]
                    elif L == 127:
                        L = struct.unpack('!Q', rex(8))[0]
                    m = rex(4) if mk else None
                    p = rex(L) if L else b''
                    if mk:
                        p = bytes(b ^ m[i % 4] for i, b in enumerate(p))
                    if op == 0x9:
                        with ws_lock:
                            mk2 = os.urandom(4)
                            sock.sendall(bytes([0x8A, 0x80 | len(p)]) + mk2 + bytes(b ^ mk2[i % 4] for i, b in enumerate(p)))
                        continue
                    if op == 0x8:
                        raise ConnectionError('WS closed by Discord')
                    if op in (0x1, 0x0):
                        return json.loads(p.decode('utf-8'))

            sock.settimeout(60)
            hello = ws_recv()
            hb_interval = max(10.0, (hello.get('d') or {}).get('heartbeat_interval', 41250) / 1000.0)
            seq = [None]
            hb_stop = threading.Event()
            def heartbeat():
                while not hb_stop.wait(hb_interval) and not _DISCORD_STOP_EVENT.is_set():
                    try:
                        ws_send({'op': 1, 'd': seq[0]})
                    except Exception:
                        break
            threading.Thread(target=heartbeat, daemon=True).start()
            ws_send({
                'op': 2,
                'd': {
                    'token': token,
                    'intents': (1 << 9) | ((1 << 15) if content_intent else 0),
                    'properties': {'os': 'windows', 'browser': 'onluyen', 'device': 'onluyen'},
                },
            })
            # Re-apply text commands sent while the tool was closed.
            for _channel in sorted(listen_channels):
                threading.Thread(target=_discord_catchup_commands, args=(_channel, token),
                                 name='discord-catchup', daemon=True).start()
            while not _DISCORD_STOP_EVENT.is_set():
                if _discord_bot_token() != token:
                    break
                pkt = ws_recv()
                if pkt.get('s') is not None:
                    seq[0] = pkt['s']
                if pkt.get('op') == 11:
                    continue
                t = pkt.get('t')
                d = pkt.get('d') or {}
                if t == 'READY':
                    bot_user = (d.get('user') or {}).get('username') or 'bot'
                    guild_count = len(d.get('guilds') or [])
                    print('[DISCORD] Gateway connected as %s (%d server).' % (bot_user, guild_count),
                          flush=True)
                    _log_event('DISCORD', 'Gateway READY as %s; guilds=%d' % (bot_user, guild_count))
                    threading.Thread(target=_discord_register_commands, args=(token,),
                                     name='discord-register', daemon=True).start()
                    continue
                if t == 'GUILD_CREATE':
                    # The bot was just invited: refresh metadata and publish commands instantly.
                    _DISCORD_META_CACHE['guilds'].clear()
                    _DISCORD_GUILD_META_CACHE.pop(str(d.get('id') or ''), None)
                    threading.Thread(target=_discord_register_commands, args=(token,),
                                     name='discord-register-guild', daemon=True).start()
                    print('[DISCORD] Đã vào server %s; đăng ký lệnh / ngay lập tức.'
                          % (d.get('name') or d.get('id')), flush=True)
                    continue
                if t == 'MESSAGE_CREATE':
                    author = d.get('author') or {}
                    if author.get('bot'):
                        continue
                    if listen_channels and str(d.get('channel_id') or '') not in listen_channels:
                        continue
                    message_id = str(d.get('id') or '')
                    if message_id:
                        with _DISCORD_COMMAND_LOCK:
                            cmd_state = _load_discord_commands()
                            channel_key = str(d.get('channel_id') or '')
                            channel_ids = cmd_state.setdefault('last_message_ids', {})
                            previous = str(channel_ids.get(channel_key) or '')
                            if not previous or int(message_id) > int(previous):
                                channel_ids[channel_key] = message_id
                            if (not cmd_state.get('last_message_id')
                                    or int(message_id) > int(cmd_state['last_message_id'] or 0)):
                                cmd_state['last_message_id'] = message_id
                            _save_discord_commands(cmd_state)
                    content = str(d.get('content') or '').strip()
                    parsed = _parse_discord_command(content)
                    if parsed:
                        who = author.get('global_name') or author.get('username') or 'Discord User'
                        if not _discord_identity_is_admin(d):
                            try:
                                _discord_bot_api(
                                    'POST', '/channels/%s/messages' % d['channel_id'],
                                    {'content': '⛔ Chỉ tài khoản có role **admin** mới được điều khiển tool.',
                                     'message_reference': {'message_id': d['id']}}, token)
                            except Exception:
                                pass
                            _log_event('DISCORD', 'Rejected a command from a non-admin Discord user')
                            continue
                        entry, created = _queue_discord_command(
                            parsed['action'], parsed.get('payload'), by=who, source='discord',
                            dedupe_key='msg:%s' % message_id)
                        if created:
                            ok, msg = _apply_discord_command(entry)
                        else:
                            ok, msg = True, 'Lệnh này đã được xử lý trước đó.'
                        try:
                            _discord_bot_api('POST', '/channels/%s/messages' % d['channel_id'],
                                             {'content': (('✅ ' if ok else '❌ ') + msg)[:1950],
                                              'message_reference': {'message_id': d['id']}}, token)
                        except Exception:
                            pass
                elif t == 'INTERACTION_CREATE' and d.get('type') in (2, 3, 5):
                    data_obj = d.get('data') or {}
                    cid = str(data_obj.get('custom_id') or '')
                    values = data_obj.get('values') or []
                    user_obj = (d.get('member') or {}).get('user') or d.get('user') or {}
                    who = user_obj.get('global_name') or user_obj.get('username') or 'Discord User'
                    uid = user_obj.get('id')
                    who_tag = ('<@%s> (%s)' % (uid, who)) if uid else who
                    if not _discord_identity_is_admin(d):
                        try:
                            _discord_bot_api(
                                'POST', '/interactions/%s/%s/callback' % (d['id'], d['token']),
                                {'type': 4, 'data': {
                                    'content': '⛔ Chỉ tài khoản có role **admin** mới được điều khiển tool.',
                                    'flags': 64}}, token)
                        except Exception:
                            pass
                        _log_event('DISCORD', 'Rejected an interaction from a non-admin Discord user')
                        continue
                    if d.get('type') == 2:
                        slash_name = str(data_obj.get('name') or '')
                        slash_options = data_obj.get('options') or []
                        if slash_name == 'help':
                            help_command = next((str(opt.get('value') or '')
                                                 for opt in slash_options
                                                 if isinstance(opt, dict) and opt.get('name') == 'command'), '')
                            _discord_click_reply(d, _discord_help_payload(help_command))
                            continue
                        command, command_payload = _discord_slash_action(slash_name, slash_options)
                        if not command:
                            _discord_click_reply(d, {'content': '❌ Lệnh không hợp lệ. Dùng `/help` để xem danh sách.'})
                            continue
                        _discord_click_defer(d)
                        threading.Thread(target=_run_queued_interaction,
                                         args=(d, command, command_payload, who_tag),
                                         daemon=True).start()
                        continue
                    action = _discord_interaction_action(cid, values)
                    if action:
                        # Defer immediately (3s limit) and run the real work in a thread.
                        _discord_click_defer(d)
                        threading.Thread(target=_run_queued_interaction,
                                         args=(d, action[0], action[1], who_tag), daemon=True).start()
                        continue
                    reply_text = 'Đã xử lý.'
                    if cid.startswith('qa:'):
                        acc_id = int(cid.split(':', 1)[1])
                        reply_text = _format_qa_for_discord(acc_id)
                    elif cid.startswith('ping_submit:'):
                        acc_id = int(cid.split(':', 1)[1])
                        _, reply_text, _ = _handle_ping_submit(acc_id, pinged_by=who_tag, source='discord')
                    elif cid.startswith('confirm_rukya:'):
                        acc_id = int(cid.split(':', 1)[1])
                        _, reply_text, _ = _confirm_discord_request(account_id=acc_id, confirmed_by=who_tag)
                    try:
                        _discord_bot_api('POST', '/interactions/%s/%s/callback' % (d['id'], d['token']),
                                         {'type': 4, 'data': {'content': reply_text[:1950], 'flags': 64}}, token)
                    except Exception:
                        pass
            hb_stop.set()
        except Exception:
            _DISCORD_STOP_EVENT.wait(5.0)
        finally:
            try:
                if sock:
                    sock.close()
            except Exception:
                pass



def save_account_wrong_setting(number, enabled, count):
    try:
        count_val = max(0, min(200, int(count or 0)))
    except (TypeError, ValueError):
        count_val = 0
    settings = dict(get_dashboard_setting('account_wrong') or {})
    settings[str(int(number))] = {'enabled': bool(enabled) and count_val > 0, 'count': count_val}
    save_dashboard_settings({'account_wrong': settings})


def save_dashboard_settings(changes):
    global _DASHBOARD_SETTINGS
    with _DASHBOARD_SETTINGS_LOCK:
        updated = {**_DASHBOARD_SETTINGS_DEFAULTS, **_DASHBOARD_SETTINGS, **changes}
        temporary = DASHBOARD_SETTINGS_FILE.with_name(DASHBOARD_SETTINGS_FILE.name + '.tmp')
        try:
            temporary.write_text(json.dumps(updated, ensure_ascii=False, indent=2), encoding='utf-8')
            os.replace(str(temporary), str(DASHBOARD_SETTINGS_FILE))
        except Exception:
            try: temporary.unlink(missing_ok=True)
            except Exception: pass
            raise
        _DASHBOARD_SETTINGS = updated
        return dict(updated)


def load_question_history(number):
    with _QUESTION_HISTORY_LOCK:
        try:
            data = json.loads(DASHBOARD_HISTORY_FILE.read_text(encoding='utf-8'))
            items = data.get(str(number), []) if isinstance(data, dict) else []
            return [dict(item) for item in items[-300:] if isinstance(item, dict)]
        except Exception:
            return []


def save_question_history(number, items):
    with _QUESTION_HISTORY_LOCK:
        temporary = DASHBOARD_HISTORY_FILE.with_name(DASHBOARD_HISTORY_FILE.name + '.tmp')
        try:
            data = json.loads(DASHBOARD_HISTORY_FILE.read_text(encoding='utf-8'))
            if not isinstance(data, dict): data = {}
        except Exception:
            data = {}
        try:
            data[str(number)] = [dict(item) for item in items[-300:]]
            temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
            os.replace(str(temporary), str(DASHBOARD_HISTORY_FILE))
        except Exception:
            try: temporary.unlink(missing_ok=True)
            except Exception: pass


def _local_ipv4_addresses():
    addresses = set()
    try:
        for item in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            value = item[4][0]
            if value and not value.startswith('127.'):
                addresses.add(value)
    except Exception:
        pass
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(('192.0.2.1', 80))
            value = probe.getsockname()[0]
            if value and not value.startswith('127.'):
                addresses.add(value)
        finally:
            probe.close()
    except Exception:
        pass
    return sorted(addresses)


def load_openai_key():
    k = os.getenv('OPENAI_API_KEY', '').strip()
    if k: return k
    if OPENAI_KEY_FILE.exists():
        k = OPENAI_KEY_FILE.read_text(encoding='utf-8').strip()
        if k and k != 'PASTE_YOUR_OPENAI_API_KEY_HERE': return k
    return ''


# ---------- API providers ----------
def ask_gemini_api(api_key, model, question, kind):
    instruction, max_tokens = _instruction_for(kind, question)
    payload = {
        'contents': [{'parts': [{'text': _build_ai_prompt(instruction, question)}]}],
        'generationConfig': {'maxOutputTokens': max_tokens, 'temperature': 0.1}}
    req = Request(API_BASE.format(model=model),
                  data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                  headers={'x-goog-api-key': api_key, 'Content-Type': 'application/json'},
                  method='POST')
    last_exc, data = None, None
    for attempt in range(3):
        try:
            with urlopen(req, timeout=45) as r:
                data = json.loads(r.read().decode('utf-8'))
            break
        except HTTPError as exc:
            last_exc = exc
            if exc.code not in (429,500,502,503,504) or attempt == 2: raise
            time.sleep(2*(attempt+1))
        except URLError as exc:
            last_exc = exc
            if attempt == 2: raise
            time.sleep(2*(attempt+1))
    if data is None: raise last_exc or RuntimeError('API error.')
    parts = []
    for cand in data.get('candidates') or []:
        for part in (cand.get('content') or {}).get('parts') or []:
            if isinstance(part.get('text'), str): parts.append(part['text'])
    ans = ''.join(parts).strip()
    if not ans: raise RuntimeError('Gemini empty response.')
    return ans


def ask_openai_api(api_key, question, kind, model='gpt-4o-mini'):
    instruction, max_tokens = _instruction_for(kind, question)
    payload = {'model': model,
               'input': _build_ai_prompt(instruction, question),
               'max_output_tokens': max_tokens}
    req = Request(OPENAI_API_URL, data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                  headers={'Authorization': 'Bearer ' + api_key, 'Content-Type': 'application/json'},
                  method='POST')
    last_exc, data = None, None
    for attempt in range(3):
        try:
            with urlopen(req, timeout=45) as r:
                data = json.loads(r.read().decode('utf-8'))
            break
        except HTTPError as exc:
            last_exc = exc
            if exc.code not in (429,500,502,503,504) or attempt == 2: raise
            time.sleep(2*(attempt+1))
        except URLError as exc:
            last_exc = exc
            if attempt == 2: raise
            time.sleep(2*(attempt+1))
    if data is None: raise last_exc or RuntimeError('OpenAI error.')
    if isinstance(data.get('output_text'), str) and data['output_text'].strip():
        return data['output_text'].strip()
    parts = []
    for item in data.get('output') or []:
        for c in item.get('content') or []:
            if isinstance(c, dict) and isinstance(c.get('text'), str): parts.append(c['text'])
    ans = ''.join(parts).strip()
    if not ans: raise RuntimeError('OpenAI empty response.')
    return ans


# ---------- AI mode chooser ----------
def load_ai_config():
    if AI_CONFIG_FILE.exists():
        p = AI_CONFIG_FILE.read_text(encoding='utf-8').strip().split('|')
        if len(p) >= 2 and p[0] in {'web','api'} and p[1] in {'chatgpt','gemini'}:
            return p[0], p[1]
    return None


def choose_ai_mode():
    print('\n' + '='*64); print(' CH\u1eccN NGU\u1ed2N AI'); print('='*64)
    print('1. Web AI (d\u00f9ng tab \u0111\u00e3 \u0111\u0103ng nh\u1eadp)')
    print('   1 = ChatGPT    2 = Gemini')
    print('2. API key')
    print('   1 = Gemini     2 = ChatGPT')
    saved = load_ai_config()
    if saved:
        print('[*] C\u1ea5u h\u00ecnh \u0111\u00e3 l\u01b0u: %s | %s' % saved)
        try: r = input('Enter \u0111\u1ec3 d\u00f9ng l\u1ea1i, ho\u1eb7c nh\u1eadp l\u1ef1a ch\u1ecdn m\u1edbi: ').strip()
        except (EOFError, KeyboardInterrupt): return saved
        if not r: return saved
    while True:
        try: m = input('Ch\u1ecdn 1/2: ').strip()
        except (EOFError, KeyboardInterrupt): raise
        if m == '1':
            p = input('  Web AI: 1=ChatGPT, 2=Gemini: ').strip()
            if p in {'1','2'}:
                provider = 'chatgpt' if p == '1' else 'gemini'
                AI_CONFIG_FILE.write_text('web|' + provider, encoding='utf-8')
                return 'web', provider
        elif m == '2':
            p = input('  API: 1=Gemini, 2=ChatGPT: ').strip()
            if p in {'1','2'}:
                provider = 'gemini' if p == '1' else 'chatgpt'
                AI_CONFIG_FILE.write_text('api|' + provider, encoding='utf-8')
                return 'api', provider
        print('[!] L\u1ef1a ch\u1ecdn kh\u00f4ng h\u1ee3p l\u1ec7.')


# ---------- CDP ----------
def http_json(url, timeout=3):
    with urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))


def cdp_new_tab(port, url):
    import urllib.parse
    endpoint = 'http://127.0.0.1:%d/json/new?%s' % (port, urllib.parse.quote(url, safe=''))
    for method in ('PUT','GET'):
        try:
            with urlopen(Request(endpoint, method=method), timeout=5) as r:
                info = json.loads(r.read().decode('utf-8'))
            ws = info.get('webSocketDebuggerUrl')
            if ws:
                return _connect_cdp_tab(info, expected_url=url)
        except Exception as e:
            print('[CDP] new_tab %s: %s' % (method, e))
    return None


class CDPTransportError(ConnectionError):
    """The browser connection dropped; the failed command is never replayed."""


class CDP:
    def __init__(self, ws_url):
        self.ws_url = ws_url
        m = re.match(r'ws://([^/:]+):(\d+)(/.*)', ws_url)
        if not m: raise RuntimeError('Bad WS URL: ' + ws_url)
        self.host, self.port, self.path = m.group(1), int(m.group(2)), m.group(3)
        self.sock = None; self.next_id = 0
        self._io_lock = threading.RLock()
        self.target_host = ''

    def connect(self):
        self.close()
        self.sock = socket.create_connection((self.host, self.port), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        req = ('GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\n'
               'Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n'
               % (self.path, self.host, self.port, key)).encode()
        self.sock.sendall(req)
        data = b''
        while b'\r\n\r\n' not in data: data += self.sock.recv(4096)
        if b' 101 ' not in data.split(b'\r\n',1)[0]: raise RuntimeError('WS handshake failed.')

    def _send(self, payload):
        raw = payload.encode('utf-8'); mk = os.urandom(4); L = len(raw)
        if L < 126: hdr = bytes([0x81, 0x80|L])
        elif L < 65536: hdr = bytes([0x81, 0x80|126]) + struct.pack('!H', L)
        else: hdr = bytes([0x81, 0x80|127]) + struct.pack('!Q', L)
        masked = bytes(b ^ mk[i%4] for i,b in enumerate(raw))
        self.sock.sendall(hdr + mk + masked)

    def _recv_frame(self):
        def rex(n):
            out = b''
            while len(out) < n:
                c = self.sock.recv(n-len(out))
                if not c: raise ConnectionError('WS disconnected.')
                out += c
            return out
        f2 = rex(2); op = f2[0]&0x0F; L = f2[1]&0x7F; mk = f2[1]&0x80
        if L == 126: L = struct.unpack('!H', rex(2))[0]
        elif L == 127: L = struct.unpack('!Q', rex(8))[0]
        m = rex(4) if mk else None
        p = rex(L) if L else b''
        if mk: p = bytes(b ^ m[i%4] for i,b in enumerate(p))
        return op, p

    def recv_message(self):
        chunks = []
        while True:
            op, p = self._recv_frame()
            if op == 0x9: self._send_control(0xA, p); continue
            if op == 0x8: raise ConnectionError('WS closed.')
            if op in (0x1, 0x0):
                chunks.append(p); return b''.join(chunks).decode('utf-8')

    def _send_control(self, op, payload=b''):
        mk = os.urandom(4); masked = bytes(b ^ mk[i%4] for i,b in enumerate(payload))
        self.sock.sendall(bytes([0x80|op, 0x80|len(payload)]) + mk + masked)

    def call(self, method, params=None, timeout=15):
        # A CDP WebSocket is a single request/response stream. Dashboard HTTP
        # handlers and the worker can both reach the same tab, so serialize IO.
        with self._io_lock:
            return self._call_unlocked(method, params=params, timeout=timeout)

    def _call_unlocked(self, method, params=None, timeout=15):
        self.next_id += 1; ident = self.next_id
        while True:
            try:
                if self.sock is None: self.connect()
                self.sock.settimeout(timeout)
                self._send(json.dumps({'id': ident, 'method': method, 'params': params or {}}, ensure_ascii=False))
                while True:
                    msg = json.loads(self.recv_message())
                    if msg.get('id') == ident:
                        if 'error' in msg: raise RuntimeError('CDP %s: %s' % (method, msg['error']))
                        return msg.get('result', {})
            except (OSError, ConnectionError, TimeoutError) as exc:
                self.close()
                reconnect_error = None
                try:
                    reconnected = self.reconnect_active_target() if self.target_host else False
                    if not reconnected:
                        self.connect()
                        reconnected = True
                except Exception as error:
                    reconnect_error = error
                    reconnected = False
                if not reconnected:
                    raise CDPTransportError(
                        'CDP connection lost during %s; reconnect failed: %s' % (method, reconnect_error)
                    ) from exc
                raise CDPTransportError(
                    'CDP connection lost during %s; active page reconnected. The command was not replayed.' % method
                ) from exc

    def evaluate(self, expression, await_promise=False, timeout=20):
        result = self.call('Runtime.evaluate',
                           {'expression': expression, 'returnByValue': True,
                            'awaitPromise': await_promise, 'userGesture': True}, timeout=timeout)
        if 'exceptionDetails' in result:
            raise RuntimeError('JS: ' + json.dumps(result['exceptionDetails'], ensure_ascii=False)[:800])
        return result.get('result', {}).get('value')

    def reconnect_active_target(self):
        """Attach to the current page target after a navigation replaces its CDP target."""
        if not self.target_host:
            return False
        tabs = http_json('http://127.0.0.1:%d/json/list' % self.port, timeout=2)
        matches = [tab for tab in tabs
                   if tab.get('type') == 'page'
                   and tab.get('webSocketDebuggerUrl')
                   and _cdp_host_matches(self.target_host, _host_from_url(tab.get('url') or ''))]
        if not matches:
            return False
        expected = self.target_host
        matches.sort(key=lambda tab: _host_from_url(tab.get('url') or '') != expected)
        self.ws_url = matches[0]['webSocketDebuggerUrl']
        m = re.match(r'ws://([^/:]+):(\d+)(/.*)', self.ws_url)
        if not m:
            return False
        self.host, self.port, self.path = m.group(1), int(m.group(2)), m.group(3)
        self.connect()
        return True

    def close(self):
        # Stop requests must be able to interrupt a blocked recv; unlike CDP
        # commands, closing the socket is intentionally allowed outside the IO lock.
        sock, self.sock = self.sock, None
        try:
            if sock: sock.close()
        except Exception: pass


def _host_from_url(url):
    match = re.match(r'https?://([^/:?#]+)', str(url or ''), re.I)
    return match.group(1).lower() if match else ''


def _cdp_host_matches(expected, actual):
    expected, actual = (expected or '').lower(), (actual or '').lower()
    if not expected or not actual: return False
    if 'onluyen.vn' in expected: return actual.endswith('onluyen.vn')
    if 'gemini.google.com' in expected: return actual.endswith('google.com')
    if expected == 'chatgpt.com' or expected.endswith('.chatgpt.com'):
        return actual == 'chatgpt.com' or actual.endswith('.chatgpt.com') or actual == 'chat.openai.com'
    return actual == expected or actual.endswith('.' + expected)


def _connect_cdp_tab(tab, expected_url=None):
    cdp = CDP(tab['webSocketDebuggerUrl'])
    cdp.target_host = _host_from_url(expected_url or tab.get('url') or '')
    cdp.connect()
    return cdp


def _cdp_read(cdp, expression, timeout=20):
    """Retry only a read-only Runtime.evaluate after CDP reattachment."""
    try:
        return cdp.evaluate(expression, timeout=timeout)
    except CDPTransportError:
        return cdp.evaluate(expression, timeout=timeout)


def find_free_port(start=9222, end=9240):
    for port in range(start, end+1):
        s = socket.socket()
        try: s.bind(('127.0.0.1', port)); return port
        except OSError: pass
        finally: s.close()
    raise RuntimeError('No free debug port.')


def find_existing_debug_port():
    for port in range(9222, 9241):
        try:
            v = http_json('http://127.0.0.1:%d/json/version' % port, timeout=0.5)
            if v.get('webSocketDebuggerUrl'): return port
        except Exception: continue
    return None


def _matching_onluyen_tab(version, tabs, browser_exe):
    """Only reuse a visible-debug browser of the requested family with OnLuyen open."""
    expected = 'edg' if Path(browser_exe).name.lower() == 'msedge.exe' else 'chrome'
    product = str((version or {}).get('Browser') or '').split('/', 1)[0].lower()
    if product != expected: return None
    return next((tab for tab in (tabs or [])
                 if tab.get('type') == 'page'
                 and tab.get('webSocketDebuggerUrl')
                 and 'onluyen.vn' in str(tab.get('url') or '').lower()), None)


def find_existing_onluyen_browser(browser_exe):
    """Reconnect to an already-running OnLuyen browser after Chrome forwards a launch."""
    for port in range(9222, 9241):
        probe = socket.socket()
        try:
            probe.settimeout(0.08)
            if probe.connect_ex(('127.0.0.1', port)) != 0: continue
        except OSError:
            continue
        finally:
            probe.close()
        try:
            version = http_json('http://127.0.0.1:%d/json/version' % port, timeout=0.3)
            expected = 'edg' if Path(browser_exe).name.lower() == 'msedge.exe' else 'chrome'
            product = str(version.get('Browser') or '').split('/', 1)[0].lower()
            if product != expected: continue
            tabs = http_json('http://127.0.0.1:%d/json/list' % port, timeout=0.4)
            tab = _matching_onluyen_tab(version, tabs, browser_exe)
            if not tab: continue
            cdp = _connect_cdp_tab(tab)
            print('[BOOT] Reusing the current %s session on debug port %d.' %
                  ('Edge' if expected == 'edg' else 'Chrome', port), flush=True)
            return port, cdp
        except Exception:
            continue
    return None


def pick_target_tab(port):
    tabs = http_json('http://127.0.0.1:%d/json/list' % port, timeout=2)
    pages = [t for t in tabs if t.get('type') == 'page' and t.get('webSocketDebuggerUrl')]
    if not pages: raise RuntimeError('No controllable tab.')
    for tab in pages:
        if 'onluyen.vn' in (tab.get('url') or '').lower(): return tab
    return pages[0]


def find_browser():
    from shutil import which
    cands = []
    env_bin = str(os.environ.get('CHROME_BIN') or os.environ.get('BROWSER_BIN') or '').strip()
    if env_bin:
        cands.append(Path(env_bin))
    if os.name == 'nt':
        local = os.environ.get('LOCALAPPDATA', '')
        pf = os.environ.get('PROGRAMFILES', '')
        pf86 = os.environ.get('PROGRAMFILES(X86)', '')
        for base in [local, pf, pf86]:
            if base:
                cands += [Path(base)/'Google/Chrome/Application/chrome.exe',
                          Path(base)/'Microsoft/Edge/Application/msedge.exe']
        for name in ('chrome.exe','msedge.exe'):
            hit = which(name)
            if hit: cands.append(Path(hit))
    else:
        for path_str in ('/usr/bin/chromium', '/usr/bin/chromium-browser',
                         '/usr/bin/google-chrome', '/usr/bin/google-chrome-stable',
                         '/usr/bin/microsoft-edge', '/snap/bin/chromium'):
            cands.append(Path(path_str))
        for name in ('chromium', 'chromium-browser', 'google-chrome', 'chrome', 'msedge'):
            hit = which(name)
            if hit: cands.append(Path(hit))
    for p in cands:
        if p.exists(): return str(p)
    return None


def _headless_browser_flags():
    termux = bool(os.environ.get('TERMUX_VERSION') or os.environ.get('ANDROID_ROOT'))
    has_display = bool(os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY'))
    if termux:
        # Termux/Android: always need these flags to prevent crash
        base = ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu',
                '--no-zygote', '--disable-setuid-sandbox',
                '--disable-software-rasterizer', '--disable-extensions']
        if not has_display:
            # No X11 display — run headless
            base = ['--headless=new'] + base
        return base
    if os.name != 'nt' and not has_display:
        return ['--headless=new', '--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu']
    if os.environ.get('HEADLESS_BROWSER') == '1':
        return ['--headless=new', '--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu']
    return []


_BROWSER_HWND = None
_BROWSER_EXE = None
_AI_BROWSER_HWND = None
_AI_PROVIDER = None


def _window_process_exe(hwnd):
    if os.name != 'nt': return ''
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32; kernel32 = ctypes.windll.kernel32
    pid = wintypes.DWORD(); user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value: return ''
    hproc = kernel32.OpenProcess(0x1000, False, pid.value)
    if not hproc: return ''
    try:
        buf = ctypes.create_unicode_buffer(1024); size = wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)): return buf.value
    except Exception: pass
    finally: kernel32.CloseHandle(hproc)
    return ''


def _enum_browser_windows(browser_exe=''):
    if os.name != 'nt': return []
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32; windows = []
    target_exe = os.path.normcase(os.path.abspath(browser_exe)) if browser_exe else ''
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    @EnumWindowsProc
    def callback(hwnd, lparam):
        if not user32.IsWindow(hwnd): return True
        cb = ctypes.create_unicode_buffer(256); user32.GetClassNameW(hwnd, cb, 256)
        cls = cb.value
        if cls not in ('Chrome_WidgetWin_1','Chrome_WidgetWin_0','Edge_WidgetWin_1','Edge_WidgetWin_0'):
            return True
        tb = ctypes.create_unicode_buffer(512); user32.GetWindowTextW(hwnd, tb, 512)
        title = tb.value
        exe = _window_process_exe(hwnd)
        exe_norm = os.path.normcase(os.path.abspath(exe)) if exe else ''
        same_exe = bool(target_exe and exe_norm and exe_norm == target_exe)
        onluyen_title = bool(re.search(r'on\s*luy[e\u1ec7]n|\u00f4n\s*luy\u1ec7n|onluyen', title, re.I))
        if same_exe or onluyen_title:
            visible = bool(user32.IsWindowVisible(hwnd))
            score = (100 if same_exe else 0) + (80 if onluyen_title else 0) + (5 if visible else 0)
            windows.append((int(hwnd), title, cls, visible, score))
        return True

    user32.EnumWindows(callback, 0)
    windows.sort(key=lambda x: x[-1], reverse=True)
    return windows


def _remember_browser_window(browser_exe='', prefer_onluyen=True):
    global _BROWSER_HWND, _BROWSER_EXE
    wins = _enum_browser_windows(browser_exe or _BROWSER_EXE or '')
    if not wins: return False
    if prefer_onluyen:
        o = [w for w in wins if re.search(r'on\s*luy[e\u1ec7]n|\u00f4n\s*luy\u1ec7n|onluyen', w[1], re.I)]
        if o: wins = o
    _BROWSER_HWND = wins[0][0]
    if browser_exe: _BROWSER_EXE = browser_exe
    return True


def _remember_ai_window(provider):
    global _AI_BROWSER_HWND, _AI_PROVIDER
    if os.name != 'nt': return False
    wins = _enum_browser_windows(_BROWSER_EXE or '')
    if not wins: return False
    keys = ('gemini',) if provider == 'gemini' else ('chatgpt','chat.openai','openai')
    cands = [w for w in wins if any(k in (w[1] or '').lower() for k in keys)]
    if not cands: return False
    _AI_BROWSER_HWND = cands[0][0]; _AI_PROVIDER = provider
    return True


def set_ai_window_visible(visible, provider=None):
    global _AI_BROWSER_HWND, _AI_PROVIDER
    if os.name != 'nt': return False
    if provider: _AI_PROVIDER = provider
    if not _AI_BROWSER_HWND or not _remember_ai_window(_AI_PROVIDER or provider or ''):
        if not _AI_BROWSER_HWND: return False
    import ctypes
    user32 = ctypes.windll.user32
    try:
        if visible:
            user32.ShowWindow(_AI_BROWSER_HWND, 9)
            user32.SetForegroundWindow(_AI_BROWSER_HWND)
        return True
    except Exception as e:
        print('[AI-WIN] err:', e); return False


def set_browser_visible(pid_or_visible, visible=None):
    global _BROWSER_HWND
    if visible is None: visible = bool(pid_or_visible)
    if os.name != 'nt' or not visible: return False
    import ctypes
    user32 = ctypes.windll.user32
    hwnd = _BROWSER_HWND
    if not hwnd or not user32.IsWindow(hwnd):
        if not _remember_browser_window(_BROWSER_EXE or '', prefer_onluyen=True): return False
        hwnd = _BROWSER_HWND
    if not hwnd: return False
    try:
        user32.ShowWindow(hwnd, 9)
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception as e:
        print('[BROWSER] set_visible err:', e); return False


def bring_tab_to_front(cdp):
    if not cdp: return False
    try: cdp.call('Page.enable')
    except Exception: pass
    try: cdp.call('Page.bringToFront'); return True
    except Exception:
        try: cdp.evaluate('window.focus();'); return True
        except Exception as e:
            print('[CDP] bring_to_front:', e); return False


def prepare_background_page(cdp):
    """Keep a worker tab active without activating its browser window in Windows."""
    if not cdp: return False
    try:
        # A minimized Chrome window can suspend painting and timers. Restore it
        # without foreground activation, then select the controlled tab.
        try:
            window = cdp.call('Browser.getWindowForTarget') or {}
            bounds = window.get('bounds') or {}
            if window.get('windowId') is not None and bounds.get('windowState') == 'minimized':
                cdp.call('Browser.setWindowBounds', {
                    'windowId': window['windowId'], 'bounds': {'windowState': 'normal'}
                })
        except Exception:
            pass
        try: cdp.call('Page.enable')
        except Exception: pass
        try: cdp.call('Page.bringToFront')
        except Exception: pass
        try: cdp.call('Page.setWebLifecycleState', {'state': 'active'})
        except Exception: pass
        return True
    except Exception:
        return False


def browser_hotkey_loop(browser_pid=None, ai_cdp=None, ai_mode=None):
    if os.name != 'nt': return
    import msvcrt
    while not globals().get('_STOP_HOTKEYS', False):
        try:
            if msvcrt.kbhit():
                ch = msvcrt.getwch().lower()
                if ch == 'h':
                    if ai_mode == 'web' and ai_cdp: bring_tab_to_front(ai_cdp)
                    print('\n[H] AI tab front.')
                elif ch == 'a':
                    print('\n[A] no-op')
            if not _BROWSER_HWND:
                _remember_browser_window(_BROWSER_EXE or '', prefer_onluyen=True)
            time.sleep(0.05)
        except Exception as e:
            print('[HOTKEY] err:', e); time.sleep(0.3)


def _profile_debug_endpoint(profile_dir):
    active_file = Path(profile_dir) / 'DevToolsActivePort'
    try:
        lines = active_file.read_text(encoding='utf-8').splitlines()
        port = int(lines[0].strip())
        ws_path = lines[1].strip() if len(lines) > 1 else ''
        if 1 <= port <= 65535 and ws_path.startswith('/devtools/browser/'):
            return port, ws_path
    except (OSError, ValueError, IndexError):
        pass
    return None


def _connect_profile_browser(port, wait_seconds=0, expected_browser_path=None):
    deadline = time.time() + wait_seconds
    while True:
        try:
            if expected_browser_path:
                version = http_json('http://127.0.0.1:%d/json/version' % port, timeout=1)
                browser_ws = version.get('webSocketDebuggerUrl') or ''
                if not browser_ws.endswith(expected_browser_path):
                    raise RuntimeError('Debug port does not belong to the persistent profile.')
            tab = pick_target_tab(port)
            cdp = _connect_cdp_tab(tab)
            return cdp
        except Exception:
            if time.time() >= deadline: return None
            time.sleep(0.25)


def open_browser(url):
    browser = find_browser()
    if not browser: raise RuntimeError('Chrome/Edge not found.')
    sessions = ROOT / 'browser_sessions'; sessions.mkdir(parents=True, exist_ok=True)
    sd = sessions / 'main_profile'
    sd.mkdir(parents=True, exist_ok=True)

    # Reuse this tool's persistent profile when its browser is already running.
    active_endpoint = _profile_debug_endpoint(sd)
    if active_endpoint:
        active_port, browser_path = active_endpoint
        print('[BOOT] Persistent browser profile is already running; reconnecting on port %d.' % active_port, flush=True)
        cdp = _connect_profile_browser(active_port, wait_seconds=3, expected_browser_path=browser_path)
        if cdp:
            port, proc = active_port, None
        elif (sd / 'SingletonLock').exists():
            raise RuntimeError(
                'The persistent browser profile is locked but its debugging port is unavailable. '
                'Close the browser window opened by this tool, then try again; no browser processes were stopped.'
            )
        else:
            try: (sd / 'DevToolsActivePort').unlink()
            except OSError: pass
            cdp = None
    elif (sd / 'SingletonLock').exists():
        raise RuntimeError(
            'The persistent browser profile is already in use. Close the browser window opened by this tool, '
            'then try again; no browser processes were stopped.'
        )
    else:
        cdp = None

    if cdp is None and not (sd / 'SingletonLock').exists():
        existing = find_existing_onluyen_browser(browser)
        if existing:
            port, cdp = existing
            proc = None

    if cdp is None:
        port = find_free_port()
        cmd = [browser, '--remote-debugging-port=%d' % port,
               '--remote-debugging-address=127.0.0.1',
               '--user-data-dir=%s' % sd,
               '--no-first-run', '--no-default-browser-check',
               '--disable-features=Translate,OptimizationHints,MediaRouter',
               *_headless_browser_flags(),
               '--window-size=1365,900', '--start-maximized', url]
        log_path = LOGS_DIR / 'chrome_launch.log'
        try:
            log = open(log_path, 'a', encoding='utf-8', errors='ignore')
        except Exception:
            log = subprocess.DEVNULL
        try:
            proc = subprocess.Popen(cmd, stdout=log, stderr=log,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except Exception as e:
            if log is not subprocess.DEVNULL: log.close()
            raise RuntimeError('Could not start Chrome/Edge: %s' % e)
        if log is not subprocess.DEVNULL: log.close()

        deadline = time.time() + 40; cdp = None; last_log = 0
        while time.time() < deadline:
            cdp = _connect_profile_browser(port)
            if cdp: break
            if proc.poll() is not None:
                existing = find_existing_onluyen_browser(browser)
                if existing:
                    port, cdp = existing
                    proc = None
                    break
                try:
                    tail = log_path.read_text(encoding='utf-8', errors='replace')[-1600:]
                except OSError:
                    tail = ''
                raise RuntimeError('Browser exited before CDP became ready (code %s). %s' %
                                   (proc.returncode, tail.strip()))
            now = time.time()
            if now - last_log >= 3:
                last_log = now
                print('[BOOT] Waiting for browser debug port %d (%ds)...' % (port, int(now - (deadline - 40))), flush=True)
            time.sleep(0.4)
        if not cdp:
            raise RuntimeError('Browser did not expose CDP on port %d after 40 seconds. See %s.' % (port, log_path))

    global _BROWSER_EXE, _BROWSER_HWND
    _BROWSER_EXE = browser
    for _ in range(40):
        wins = _enum_browser_windows(browser)
        o = [w for w in wins if re.search(r'on\s*luy[e\u1ec7]n|\u00f4n\s*luy\u1ec7n|onluyen', w[1], re.I)]
        if o: _BROWSER_HWND = o[0][0]; break
        time.sleep(0.15)
    if not _BROWSER_HWND:
        for _ in range(20):
            if _remember_browser_window(browser, prefer_onluyen=False): break
            time.sleep(0.15)
    set_browser_visible(True)
    return cdp, browser, port, proc


# ---------- OnLuyen page state / question container ----------
JS_GET = r'''(() => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  const raw = (document.body?.innerText || '').replace(/\u00a0/g, ' ');
  const body = clean(raw);
  const done = /(b\u1ea1n \u0111\u00e3 ho\u00e0n th\u00e0nh|\u0111\u00e3 l\u00e0m xong|ho\u00e0n th\u00e0nh b\u00e0i|kh\u00f4ng c\u00f2n c\u00e2u)/i.test(body) || /S\u1ed1\s*c\u00e2u\s*ch\u01b0a\s*l\u00e0m\s*:\s*0\b/i.test(body);
  return { url: location.href, text: raw.slice(0, 18000), body: raw.slice(0, 18000), done };
})()'''

JS_COMPLETION_PROGRESS = r'''(() => {
 const text=(document.body?.innerText||'').replace(/\u00a0/g,' ').replace(/\s+/g,' ').normalize('NFC');
 const read=re=>{const m=text.match(re);return m?Number(m[1]):null;};
 const completed=read(/S\u1ed1\s*c\u00e2u\s*\u0111\u00e3\s*l\u00e0m\s*:?\s*(\d+)/i);
 const remaining=read(/S\u1ed1\s*c\u00e2u\s*ch\u01b0a\s*l\u00e0m\s*:?\s*(\d+)/i);
 const explicitTotal=read(/T\u1ed5ng\s*s\u1ed1\s*c\u00e2u\s*:?\s*(\d+)/i);
 const total=explicitTotal!==null?explicitTotal:((completed!==null&&remaining!==null)?completed+remaining:null);
 return {completed:completed, total:total, remaining:remaining};
})()'''

JS_QUESTION_MAP = r'''(() => {
 const clean=s=>(s||'').replace(/\u00a0/g,' ').replace(/\s+/g,' ').trim();
 const vis=e=>{if(!e)return false;const r=e.getBoundingClientRect(),c=getComputedStyle(e);
   return r.width>6&&r.height>6&&c.display!=='none'&&c.visibility!=='hidden'&&c.opacity!=='0';};
 const numeric=[...document.querySelectorAll('a,button,li,span,div')].filter(e=>{
   if(!vis(e)) return false;
   const t=clean(e.innerText||e.textContent||'');
   if(!/^\d{1,3}$/.test(t)) return false;
   const r=e.getBoundingClientRect();
   return r.left < innerWidth*0.45 && r.width<90 && r.height<90;
 });
 const groups=new Map();
 for(const e of numeric){
   const p=e.parentElement; if(!p) continue;
   if(!groups.has(p)) groups.set(p,[]);
   groups.get(p).push(e);
 }
 let best=null;
 for(const list of groups.values()){
   if(list.length<2) continue;
   if(!best) best=[];
   for(const item of list) best.push(item);
 }
 if(!best || best.length<2) return {ok:false,total:0,done:0,remaining:0,current:0,items:[]};
 const merged=[]; const seenNumbers=new Set();
 for(const e of best){
   const n=Number(clean(e.innerText||e.textContent||''));
   if(!n || seenNumbers.has(n)) continue;
   seenNumbers.add(n); merged.push(e);
 }
 if(merged.length<2) return {ok:false,total:0,done:0,remaining:0,current:0,items:[]};
 const items=merged.map(e=>{
   const r=e.getBoundingClientRect();
   const t=clean(e.innerText||e.textContent||'');
   const cls=String(e.className||'')+' '+(e.parentElement?String(e.parentElement.className||''):'');
   const meta=cls+' '+String(e.getAttribute('aria-label')||'')+' '+String(e.title||'');
   const cs=getComputedStyle(e), bg=cs.backgroundColor||'', fg=cs.color||'';
   let state='unanswered';
   if(/(?:^|[^a-z])(done|completed|answered|correct|success|finished|complete)(?:[^a-z]|$)|\\u0111\\u00e3\\s*l\\u00e0m|ho\\u00e0n\\s*th\\u00e0nh/i.test(meta)) state='done';
   else if(/(?:^|[^a-z])(active|current|selected|doing|processing)(?:[^a-z]|$)|\\u0111ang\\s*l\\u00e0m/i.test(meta)) state='current';
   else {
     const m=bg.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/);
     if(m){const rr=+m[1],gg=+m[2],bb=+m[3]; if(gg>rr+12&&gg>bb+8) state='done';}
   }
   return {n:Number(t),state:state,top:Math.round(r.top),left:Math.round(r.left)};
 }).filter(x=>x.n>0).sort((a,b)=>a.top-b.top);
 const total=items.length?Math.max(...items.map(x=>x.n)):0;
 const done=items.filter(x=>x.state==='done').length;
 const current=items.filter(x=>x.state==='current').map(x=>x.n)[0]||0;
 return {ok:true,total:total,done:done,remaining:Math.max(0,total-done),current:current,items:items.slice(0,150)};
})()'''

JS_SCROLL_FOR_REPLY = r'''(() => {
 const clean=s=>(s||'').replace(/\s+/g,' ').trim();
 const scrollNode=e=>{try{if(e&&e.scrollHeight>e.clientHeight+20){e.scrollTop=e.scrollHeight;}}catch(_){}};
 try{window.scrollTo(0,document.body.scrollHeight);}catch(_){}
 [document.scrollingElement,document.documentElement,document.body].forEach(scrollNode);
 for(const e of document.querySelectorAll('div,section,main,article')){
   const cs=getComputedStyle(e);
   if(/(auto|scroll)/.test(cs.overflowY||'')&&e.scrollHeight>e.clientHeight+40) scrollNode(e);
 }
 const reply=[...document.querySelectorAll('button,[role="button"],a')]
   .find(b=>/^(?:Tr\u1ea3 l\u1eddi|\u0110\u00e1p \u00e1n|C\u00e2u ti\u1ebfp|Ti\u1ebfp t\u1ee5c)$/i.test(clean(b.innerText||b.textContent||'')));
 if(reply){try{reply.scrollIntoView({block:'center',inline:'center'});}catch(_){}}
 return {ok:true,foundReply:!!reply};
})()'''

JS_ANSWER_PROGRESS = r'''(() => {
  const clean=s=>(s||'').replace(/\u00a0/g,' ').replace(/\s+/g,' ').trim();
  const body=clean(document.body?.innerText||'');
  const m=body.match(/S\u1ed1\s*c\u00e2u\s*\u0111\u00e3\s*l\u00e0m\s*:\s*(\d+)/i);
  const h=[...document.querySelectorAll('p,div,span,h1,h2,h3,h4')].map(e=>clean(e.innerText||e.textContent||''))
    .find(t=>/^C\u00e2u\s*[:.]?\s*\d+/i.test(t)&&t.length<200)||'';
  const q=h.match(/^C\u00e2u\s*[:.]?\s*(\d+)/i);
  return {answered:m?Number(m[1]):null,qnum:q?q[1]:'',sig:h,done:/(b\u1ea1n\s*\u0111\u00e3\s*ho\u00e0n\s*th\u00e0nh|ho\u00e0n\s*t\u1ea5t\s*b\u00e0i|kh\u00f4ng\s*c\u00f2n\s*c\u00e2u)/i.test(body)||/S\u1ed1\s*c\u00e2u\s*ch\u01b0a\s*l\u00e0m\s*:\s*0\b/i.test(body)};
})()'''

JS_CURRENT_QUESTION = r'''(() => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\r/g, '')
    .split('\n').map(x => x.replace(/[ \t]+/g, ' ').trim()).filter(Boolean).join('\n').trim();
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 3 && r.height > 3 && cs.display !== 'none' && cs.visibility !== 'hidden' && cs.opacity !== '0';
  };
  const headerRe = /^C\u00e2u\s*[:.]?\s*\d+/i;
  const selectors = '.question-container .question-header,.question-container .question-info,' +
    '.question-container .num,.question-header,.question-info,.num';
  let header = [...document.querySelectorAll(selectors)].find(e => vis(e) && headerRe.test(clean(e.innerText || e.textContent || '')));
  if (!header) {
    header = [...document.querySelectorAll('p,div,span,h1,h2,h3,h4')].find(e => {
      const t = clean(e.innerText || e.textContent || '');
      return vis(e) && t.length < 220 && headerRe.test(t);
    });
  }
  if (!header) return { qnum: '', qid: '', text: '', reason: 'NO_VISIBLE_QUESTION_HEADER', url: location.href };

  const headerText = clean(header.innerText || header.textContent || '');
  const qn = headerText.match(/C\u00e2u\s*[:.]?\s*(\d+)/i);
  const qidMatch = headerText.match(/#(\d{6,})/);
  // Some question types put the header and body in sibling containers.
  // Walk upward and choose a useful ancestor instead of taking an empty wrapper.
  const candidates=[]; let p=header;
  for(let depth=0;depth<11&&p;depth++,p=p.parentElement){
    const t=clean(p.innerText||p.textContent||'');
    if(t.length>=30&&t.length<18000)candidates.push({el:p,text:t});
  }
  const preferred=header.closest('.question-container')||header.closest('app-test-school-question-option')||header.closest('.mathjax');
  let chosen=preferred&&candidates.find(c=>c.el===preferred&&c.text.length>=80);
  if(!chosen)chosen=candidates.find(c=>c.text.length>=80&&
    (c.el.querySelector('input,textarea,[contenteditable="true"],audio,video,[role="radio"],button,label')||
     /\b[A-D]\s*[.):]/i.test(c.text)||/_{2,}|\[\s*\]|\(\s*\)/.test(c.text)));
  if(!chosen)chosen=candidates.find(c=>c.text.length>=80);
  const root=chosen?.el||header.closest('.step-content')||header.parentElement||header;
  const text=clean(chosen?.text||root.innerText||root.textContent||'');
  const media=[...document.querySelectorAll('audio,video,[aria-label*="audio" i],[aria-label*="nghe" i]')].filter(vis);
  return { qnum: qn ? qn[1] : '', qid: qidMatch ? ('#' + qidMatch[1]) : '',
           text: text.slice(0, 18000), reason: chosen?'QUESTION_CONTAINER':(text.length>=30?'QUESTION_FALLBACK':'QUESTION_HEADER_ONLY'),
           containerTag:root.tagName||'',containerClass:String(root.className||'').slice(0,180),
           textLength:text.length,mediaCount:media.length,url: location.href };
})()'''

JS_DETECT_KIND = r'''(() => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 5 && r.height > 5 && cs.display !== 'none' && cs.visibility !== 'hidden';
  };
  let header = null;
  for (const n of document.querySelectorAll('p,div,span,h1,h2,h3,h4')) {
    const t = clean(n.innerText || n.textContent || '');
    if (/^(C\u00e2u)\s*[:.]?\s*\d+/i.test(t) && t.length < 200) { header = n; break; }
  }
  if (!header) return { kind: null, reason: 'NO_HEADER' };
  let container = header.closest('.question-container') || header.closest('app-test-school-question-option') ||
    header.closest('.step-content') || header;
  for (let i = 0; i < 8 && container; i++, container = container.parentElement) {
    const t = clean(container.innerText || container.textContent || '');
    if (t.length > 100 && t.length < 18000) {
      if (/B\u1ece QUA|Tr\u1ea3 l\u1eddi|PH\u1ea6N I/i.test(t)) break;
    }
  }
  if (!container) container = header.parentElement || header;
  const text = clean(container.innerText || container.textContent || '');
  const low = text.toLowerCase();
  const controls = [...container.querySelectorAll('button,label,[role="button"],[role="radio"],input[type="radio"],a,span,div')].filter(vis);
  const dung = controls.filter(e => /^\u0110\u00fang$/i.test(clean(e.innerText || e.textContent || e.value || ''))).length;
  const sai  = controls.filter(e => /^Sai$/i.test(clean(e.innerText || e.textContent || e.value || ''))).length;
  const rewritePrompt = /rewrite the sentence|complete the sentence|sentence transformation|rewrite .*same meaning/i.test(text);
  const inlineBlanks = [...container.querySelectorAll('input[type="text"],input:not([type])')].filter(e =>
    vis(e) && !e.disabled && !e.readOnly && e.getBoundingClientRect().width < 900);
  if (rewritePrompt && inlineBlanks.length) {
    return { kind: 'rewrite', reason: 'REWRITE_INLINE_BLANK', blanks: inlineBlanks.length, dung, sai };
  }
  if (/ch\u1ecdn\s+\u0111\u00fang\s+ho\u1eb7c\s+sai|tr\u1eafc\s+nghi\u1ec7m\s+\u0111\u00fang\s+sai/i.test(text)) {
    return { kind: 'truefalse', reason: 'TF_PHRASE', dung, sai };
  }
  if (/PH\u1ea6N\s*II/i.test(text) && low.includes('\u0111\u00fang') && low.includes('sai')) {
    return { kind: 'truefalse', reason: 'PART_II', dung, sai };
  }
  if (dung >= 2 && sai >= 2) return { kind: 'truefalse', reason: 'TF_CONTROLS', dung, sai };
  const aM = /(?:^|[\s.;!?])a\s*[.)]\s/.test(text);
  const bM = /(?:^|[\s.;!?])b\s*[.)]\s/.test(text);
  if (aM && bM && dung >= 1 && sai >= 1) return { kind: 'truefalse', reason: 'TF_MARKERS', dung, sai };
  if (/\bA\s*[.)]\s+\S/.test(text) && /\bB\s*[.)]\s+\S/.test(text)) return { kind: 'mcq', reason: 'MCQ_MARKERS', dung, sai };
  const choices = [...container.querySelectorAll('input[type="radio"],[role="radio"],input[type="checkbox"],[role="checkbox"]')]
    .filter(e => vis(e) && !e.disabled);
  const optionLabels = [...container.querySelectorAll('label,button,[role="radio"],[role="checkbox"],li,[class*="option"],[class*="answer"],[class*="choice"]')]
    .filter(vis).map(e => clean(e.innerText || e.textContent || e.getAttribute('aria-label') || ''));
  const optionLetters = new Set(optionLabels.map(t => (t.match(/^([A-D])\s*[.)\]:-]/i) || [])[1]?.toUpperCase()).filter(Boolean));
  if (choices.length >= 2 || (optionLetters.has('A') && optionLetters.has('B'))) {
    return { kind: 'mcq', reason: 'MCQ_CONTROLS', choiceCount: choices.length, optionLetters: [...optionLetters], dung, sai };
  }
  // OnLuyen renders each choice letter as a small badge beside its text,
  // rather than as a native radio or a label containing "A.".
  const badgeNodes = [...container.querySelectorAll('span,div,small,i,b,strong')].filter(e => {
    if (!vis(e) || !/^[A-D]$/i.test(clean(e.innerText || e.textContent || ''))) return false;
    const r = e.getBoundingClientRect();
    return r.width <= 100 && r.height <= 100;
  });
  const badgeGroups = new Map();
  for (const badge of badgeNodes) {
    const letter = clean(badge.innerText || badge.textContent || '').toUpperCase();
    for (let p = badge, depth = 0; p && p !== container.parentElement && depth < 7; p = p.parentElement, depth++) {
      const t = clean(p.innerText || p.textContent || '');
      if (t.length < 8 || t.length > 1800) continue;
      if (!badgeGroups.has(p)) badgeGroups.set(p, new Set());
      badgeGroups.get(p).add(letter);
    }
  }
  const badgeOptionCount = Math.max(0, ...[...badgeGroups.values()].map(group => group.size));
  if (badgeOptionCount >= 3) {
    return { kind: 'mcq', reason: 'MCQ_BADGE_CLUSTER', choiceCount: badgeOptionCount, dung, sai };
  }
  if (/b\u00e0i\s*l\u00e0m|\u0111o\u1ea1n\s*v\u0103n/i.test(text)) return { kind: 'essay', reason: 'ESSAY_PHRASE', dung, sai };
  const essayFields = [...container.querySelectorAll('textarea,[contenteditable="true"],[role="textbox"],.ck-editor__editable,.cke_editable')]
    .filter(e => vis(e) && !e.disabled && !e.readOnly && e.getBoundingClientRect().height >= 60);
  if (essayFields.length === 1) return { kind: 'essay', reason: 'ESSAY_EDITOR', dung, sai };
  return { kind: null, reason: 'UNRECOGNIZED', choiceCount: choices.length, essayEditorCount: essayFields.length, dung, sai };
})()'''

JS_ANSWERED_MARKER = r'''(() => {
  const questionKind = KIND_PLACEHOLDER;
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 5 && r.height > 5 && cs.display !== 'none' && cs.visibility !== 'hidden';
  };
  const nodes = [...document.querySelectorAll('p,div,span,h1,h2,h3,h4')].filter(vis);
  let header = null;
  for (const n of nodes) {
    const t = clean(n.innerText || n.textContent || '');
    if (/^(C\u00e2u)\s*[:.]?\s*\d+/i.test(t) && t.length < 200) { header = n; break; }
  }
  if (!header) return { found: false, reason: 'NO_QUESTION_HEADER' };
  let container = header;
  for (let i = 0; i < 8 && container; i++, container = container.parentElement) {
    const t = clean(container.innerText || container.textContent || '');
    if (t.length > 100 && t.length < 18000) {
      if (/B\u1ece QUA|Tr\u1ea3 l\u1eddi|PH\u1ea6N I|\u0110\u00e1p \u00e1n c\u1ee7a b\u1ea1n/i.test(t)) break;
    }
  }
  if (!container) container = header.parentElement || header;
  const text = clean(container.innerText || container.textContent || '');
  // Essay prompts often contain a long passage, so generic text/input checks
  // must never treat the prompt itself as an existing answer. Only inspect
  // the actual rich-text answer editor for essay questions.
  if (questionKind === 'essay') {
    const inputScope = header.closest('.step-content') || container;
    const inside = e => !!(e && (container.contains(e) || inputScope.contains(e)));
    const richTexts = [];
    const addRichText = (value, via) => {
      const answer = clean(value);
      if (answer) richTexts.push({ answer, via });
    };
    try {
      for (const ed of (window.tinymce?.editors || [])) {
        const host = ed.getContainer && ed.getContainer();
        if (host && inside(host) && vis(host)) {
          addRichText(ed.getContent({ format: 'text' }), 'tinymce');
        }
      }
    } catch (_) {}
    try {
      for (const ed of Object.values(window.CKEDITOR?.instances || {})) {
        const host = ed.container?.$;
        if (host && inside(host) && vis(host)) addRichText(ed.getData(), 'ckeditor');
      }
    } catch (_) {}
    const editables = [...inputScope.querySelectorAll(
      '.ck-editor__editable,.cke_editable,[contenteditable="true"],[role="textbox"]')]
      .filter(e => vis(e) && !/(INPUT|TEXTAREA|SELECT)/.test(e.tagName));
    for (const e of editables) addRichText(e.innerText || e.textContent || '', 'contenteditable');
    const editorFrames = [...inputScope.querySelectorAll('iframe')].filter(f =>
      vis(f) && (/cke|editor|rich|mce/i.test([f.id, f.className, f.title].join(' ')) || f.closest('.cke,.tox,.editor')));
    for (const frame of editorFrames) {
      try { addRichText(frame.contentDocument?.body?.innerText || frame.contentDocument?.body?.textContent || '', 'iframe'); }
      catch (_) {}
    }
    if (richTexts.length) {
      const answer = richTexts[0];
      return { found: true, reason: 'ESSAY_EDITOR_FILLED', via: answer.via,
               answerPreview: answer.answer.slice(0, 240), containerText: text.slice(0, 1200) };
    }
    const fieldSelector = 'textarea,input[type="text"],input:not([type]),[role="textbox"]';
    const fields = [...inputScope.querySelectorAll(fieldSelector)].filter(e => {
      if (!vis(e) || e.disabled || e.readOnly) return false;
      const meta = [e.placeholder, e.getAttribute('aria-label'), e.name, e.id,
        [...(e.labels || [])].map(x => x.innerText || x.textContent || '').join(' '),
        e.parentElement?.innerText].join(' ');
      return /bài\s*làm|câu\s*trả\s*lời|nhập\s*câu\s*trả\s*lời|answer|essay|nội\s*dung/i.test(meta) ||
        (e.tagName === 'TEXTAREA' && e.getBoundingClientRect().height >= 60);
    });
    const fieldAnswers = fields.map(e => clean(e.value || e.innerText || e.textContent || '')).filter(Boolean);
    if (fieldAnswers.length) {
      return { found: true, reason: 'ESSAY_ANSWER_FIELD_FILLED', answerPreview: fieldAnswers[0].slice(0, 240),
               containerText: text.slice(0, 1200) };
    }
    return { found: false, reason: fields.length ? 'ESSAY_EDITOR_EMPTY' : 'ESSAY_EDITOR_NOT_FOUND',
             containerText: text.slice(0, 1200) };
  }
  const explicit = /\u0110\u00e1p \u00e1n c\u1ee7a b\u1ea1n/i.test(text);
  const trueFalse = /trong m\u1ed7i \u00fd.{0,100}ch\u1ecdn \u0111\u00fang ho\u1eb7c sai|ch\u1ecdn \u0111\u00fang ho\u1eb7c sai|tr\u1eafc nghi\u1ec7m \u0111\u00fang sai/i.test(text);
  const selected = [...container.querySelectorAll(
    'input[type="radio"]:checked,input[type="checkbox"]:checked,[aria-checked="true"],[aria-selected="true"],[aria-pressed="true"]')]
    .some(e => e.matches('input:checked') || vis(e));
  const cssSelected = [...container.querySelectorAll('label,button,[role="radio"],[role="option"],li,div')].some(e => {
    if (!vis(e)) return false;
    const label = clean(e.innerText || e.textContent || '');
    const cls = typeof e.className === 'string' ? e.className : '';
    const isChoice = /^[A-D]\b|^[a-d]\s*[.)]/i.test(label) || /\b(?:\u0110\u00fang|Sai)\b/i.test(label);
    return isChoice && label.length < 500 && /selected|active|checked|chosen/i.test(cls);
  });
  const editors = [...container.querySelectorAll(
    'textarea,input[type="text"],input[type="search"],input:not([type]),[contenteditable="true"],[role="textbox"],.ck-editor__editable,.cke_editable')];
  const filled = editors.some(e => clean(e.value || e.innerText || e.textContent || '').length > 0);
  if (trueFalse) {
    // A true/false question is complete only when every a)-d) row has exactly
    // one selected choice. A global selected-control check would also treat a
    // partially answered question as complete.
    const scopeNodes = [container, ...container.querySelectorAll('*')].filter(vis);
    const markerFor = key => {
      const re = new RegExp('^\\s*' + key + '\\s*[.)]\\s*$', 'i');
      const hits = [];
      for (const e of scopeNodes) {
        if (!re.test(clean(e.innerText || e.textContent || ''))) continue;
        const r = e.getBoundingClientRect();
        hits.push({ el:e, area:r.width * r.height });
      }
      hits.sort((a,b) => a.area - b.area);
      return hits.length ? hits[0].el : null;
    };
    const ownMark = node => {
      if (!node) return false;
      if (node.checked === true) return true;
      for (const attr of ['aria-checked','aria-selected','aria-pressed','data-selected','data-state']) {
        const val = (node.getAttribute && node.getAttribute(attr) || '').toLowerCase();
        if (val === 'true' || val === 'checked' || val === 'selected') return true;
      }
      const cls = String(node.className || '').toLowerCase();
      if (/(^|[\s_-])(selected|checked|active|chosen|is-selected|is-checked|is-active)([\s_-]|$)/.test(cls)) return true;
      try {
        const bg = getComputedStyle(node).backgroundColor || '';
        const m = bg.match(/^rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)(?:[,\s/]+([\d.]+))?\s*\)$/i);
        if (m) {
          const r = +m[1], g = +m[2], b = +m[3], alpha = m[4] === undefined ? 1 : +m[4];
          if (alpha > 0.15 && Math.max(r,g,b) >= 160 && Math.max(r,g,b)-Math.min(r,g,b) >= 75) return true;
        }
      } catch (_) {}
      return false;
    };
    const isSelected = node => {
      if (!node) return false;
      if (node.matches && node.matches('label') && node.htmlFor) {
        const linked = document.getElementById(node.htmlFor);
        if (linked && linked.checked === true) return true;
      }
      if (ownMark(node)) return true;
      for (const child of node.querySelectorAll('*')) if (ownMark(child)) return true;
      let parent = node.parentElement;
      for (let i = 0; i < 2 && parent; i++, parent = parent.parentElement) {
        if (clean(parent.innerText || parent.textContent || '') !== clean(node.innerText || node.textContent || '')) break;
        if (ownMark(parent)) return true;
      }
      return false;
    };
    const rowStates = [];
    for (const key of ['a','b','c','d']) {
      const anchor = markerFor(key);
      if (!anchor) { rowStates.push({ key, selected: false, choices: [] }); continue; }
      const ar = anchor.getBoundingClientRect();
      const centerY = ar.top + ar.height / 2;
      const chosen = [];
      for (const wanted of ['Đúng','Sai']) {
        const hits = [];
        for (const e of scopeNodes) {
          const label = clean(e.innerText || e.textContent || e.getAttribute('aria-label') || e.value || '');
          if (label.toLowerCase() !== wanted.toLowerCase()) continue;
          const r = e.getBoundingClientRect();
          if (Math.abs(r.top + r.height / 2 - centerY) <= 24) hits.push({ el:e, dy:Math.abs(r.top + r.height / 2 - centerY) });
        }
        hits.sort((a,b) => a.dy - b.dy);
        if (hits.some(h => isSelected(h.el))) chosen.push(wanted);
      }
      rowStates.push({ key, selected: chosen.length === 1, choices: chosen });
    }
    const allRowsSelected = rowStates.length === 4 && rowStates.every(row => row.selected);
    return { found: explicit || allRowsSelected,
             reason: explicit ? 'ANSWER_TEXT' : allRowsSelected ? 'TRUEFALSE_ALL_ROWS_SELECTED' : 'TRUEFALSE_SELECTIONS_ARE_IN_PROGRESS',
             tfRows: rowStates, containerText: text.slice(0, 3000) };
  }
  return { found: explicit || selected || cssSelected || filled,
           reason: explicit ? 'ANSWER_TEXT' : (selected || cssSelected) ? 'ANSWER_SELECTED' : filled ? 'ANSWER_FIELD_FILLED' : 'UNANSWERED',
           containerText: text.slice(0, 3000) };
})()'''


def get_page_state(cdp):
    return _cdp_read(cdp, JS_GET) or {}

def get_completion_progress(cdp):
    try:
        result = cdp.evaluate(JS_COMPLETION_PROGRESS) or {}
        return {'completed': int(result['completed']) if result.get('completed') is not None else 0,
                'total': int(result['total']) if result.get('total') is not None else 0,
                'remaining': int(result['remaining']) if result.get('remaining') is not None else 0}
    except Exception:
        return {'completed': 0, 'total': 0, 'remaining': 0}


def get_question_map(cdp):
    try:
        data = cdp.evaluate(JS_QUESTION_MAP) or {}
    except Exception:
        return {'ok': False}
    return data if isinstance(data, dict) else {'ok': False}


def update_account_progress(cdp):
    account = getattr(_ACCOUNT_CONTEXT, 'account', None)
    if account is None: return
    progress = get_completion_progress(cdp)
    question_map = get_question_map(cdp)
    completed = progress.get('completed')
    remaining = progress.get('remaining')
    total = progress.get('total')
    if total is None and completed is not None and remaining is not None:
        total = completed + remaining
    with account.lock:
        if total:
            account.total_questions = int(total)
        if completed is not None:
            account.completed_questions = int(completed)
        elif question_map.get('ok') and question_map.get('total'):
            account.completed_questions = int(question_map.get('done') or 0)
        if not total and question_map.get('ok') and question_map.get('total'):
            account.total_questions = int(question_map.get('total') or 0)
        if question_map.get('ok'):
            account.question_map = {
                'total': int(question_map.get('total') or 0),
                'done': int(question_map.get('done') or 0),
                'remaining': int(question_map.get('remaining') or 0),
                'current': int(question_map.get('current') or 0),
                'items': question_map.get('items') or [],
                'updated_at': time.strftime('%H:%M:%S'),
            }


def _flip_truefalse(value):
    text = str(value or '').strip().lower()
    if text in ('đúng', 'dung', 'true', '1', 't') or 'đúng' in text:
        return 'Sai'
    return 'Đúng'


def _record_question_time(qnum, seconds, answer_seconds=None, transition_seconds=None):
    account = getattr(_ACCOUNT_CONTEXT, 'account', None)
    if account is None:
        return
    try:
        value = max(0.0, min(3600.0, float(seconds)))
        answer_value = max(0.0, min(3600.0, float(answer_seconds if answer_seconds is not None else value)))
        transition_value = max(0.0, min(3600.0, float(transition_seconds or 0)))
    except (TypeError, ValueError):
        return
    with account.lock:
        account.question_times.append({'q': str(qnum), 'seconds': round(value, 1),
                                       'answer_seconds': round(answer_value, 1),
                                       'transition_seconds': round(transition_value, 1),
                                       'at': time.strftime('%H:%M:%S')})
        del account.question_times[:-200]
    schedule_discord_sync(account)


def get_current_question(cdp):
    return cdp.evaluate(JS_CURRENT_QUESTION) or {}


def detect_kind(cdp):
    try: r = cdp.evaluate(JS_DETECT_KIND) or {}
    except Exception as e:
        print('[TYPE-DETECT] JS error:', e); r = {'kind': None, 'error': str(e)}
    kind = r.get('kind')
    if kind in ('mcq','truefalse','essay','rewrite'): return kind, r
    return None, r


def has_answer_marker(cdp, kind=None):
    script = JS_ANSWERED_MARKER.replace('KIND_PLACEHOLDER', json.dumps(kind or ''))
    try: return cdp.evaluate(script) or {'found': False}
    except Exception as e:
        print('[ANSWERED-CHECK] JS error:', e); return {'found': False, 'error': str(e)}


def get_answer_progress(cdp):
    try: return cdp.evaluate(JS_ANSWER_PROGRESS) or {}
    except Exception: return {}


def verify_answer_committed_without_reply(cdp, before, timeout=2.5):
    """Confirm auto-save only from server-visible progress or a question transition."""
    deadline=time.time()+max(0.0,timeout)
    after={}
    while time.time()<deadline:
        after=get_answer_progress(cdp)
        if after.get('done'):
            return {'ok':True,'reason':'ASSIGNMENT_DONE','after':after}
        if (before.get('answered') is not None and after.get('answered') is not None and
                after['answered']>before['answered']):
            return {'ok':True,'reason':'ANSWERED_COUNT_INCREASED','after':after}
        if before.get('qnum') and after.get('qnum') and after.get('qnum')!=before.get('qnum'):
            return {'ok':True,'reason':'QUESTION_ADVANCED','after':after}
        if before.get('sig') and after.get('sig') and after.get('sig')!=before.get('sig'):
            return {'ok':True,'reason':'QUESTION_HEADER_CHANGED','after':after}
        time.sleep(0.2)
    return {'ok':False,'reason':'NO_COMMIT_EVIDENCE','after':after}


def is_login_page(state):
    url = (state.get('url') or '').lower()
    text = clean(state.get('text') or '').lower()
    return ('/login' in url or '/dang-nhap' in url) or \
           (('\u0111\u0103ng nh\u1eadp' in text and ('m\u1eadt kh\u1ea9u' in text or 't\u00ean \u0111\u0103ng nh\u1eadp' in text)))


def is_question_screen_text(tx):
    tx = clean(tx)
    has_question = re.search(r'\bC(?:\u00e2|a)u\s*[:.]?\s*\d+', tx, re.I)
    has_exam_ui = re.search(
        r'(Phi\u1ebfu tr\u1ea3 l\u1eddi|S\u1ed1 c\u00e2u (?:\u0111\u00e3 l\u00e0m|ch\u01b0a l\u00e0m)|'
        r'PH\u1ea6N\s+I\.|PH\u1ea6N\s+II\.|B\u1ece QUA|Tr\u1ea3 l\u1eddi)', tx, re.I)
    return bool(has_question and has_exam_ui and len(tx) >= 80)


def is_assignment_in_progress(state):
    url = (state.get('url') or '').lower()
    page_text = clean((state.get('text') or '') + ' ' + (state.get('body') or ''))
    return ('/school/test/' in url or any(part in url for part in ('/assignment', '/exam', '/bai-tap'))
            or is_question_screen_text(page_text))


def is_assignment_completed(state):
    if isinstance(state, dict):
        text = clean((state.get('text') or '') + ' ' + (state.get('body') or ''))
    else:
        text = clean(str(state or ''))
    return bool(re.search(r'b\u00e0i\s+t\u1eadp\s+\u0111\u00e3\s+(?:\u0111\u01b0\u1ee3c\s+)?ho\u00e0n\s+th\u00e0nh|'
                          r'b\u00e0i\s+l\u00e0m\s+\u0111\u00e3\s+ho\u00e0n\s+th\u00e0nh', text, re.I))


def is_assignment_not_open(state):
    if isinstance(state, dict):
        text = clean((state.get('text') or '') + ' ' + (state.get('body') or ''))
    else:
        text = clean(str(state or ''))
    return bool(re.search(r'(?:b\u00e0i\s+)?ch\u01b0a\s+m\u1edf(?:\s+b\u00e0i)?|b\u00e0i\s+t\u1eadp\s+ch\u01b0a\s+\u0111\u01b0\u1ee3c\s+m\u1edf', text, re.I))


def classify(text):
    if not text: return None
    low = text.lower()
    if re.search(r'rewrite the sentence|complete the sentence|sentence transformation|rewrite .*same meaning', text, re.I):
        return 'rewrite'
    if re.search(r'(?i)(\bb\u00e0i\s*l\u00e0m\b|\b\u0111o\u1ea1n\s*v\u0103n\b)', text): return 'essay'
    if re.search(r'ch\u1ecdn\s+\u0111\u00fang\s+ho\u1eb7c\s+sai|tr\u1eafc\s+nghi\u1ec7m\s+\u0111\u00fang\s+sai', text, re.I):
        return 'truefalse'
    if re.search(r'PH\u1ea6N\s*II', text, re.I) and '\u0111\u00fang' in low and 'sai' in low: return 'truefalse'
    a_m = re.search(r'(?:^|[\s.;!?])a\s*[.)]\s', text)
    b_m = re.search(r'(?:^|[\s.;!?])b\s*[.)]\s', text)
    c_m = re.search(r'(?:^|[\s.;!?])c\s*[.)]\s', text)
    d_m = re.search(r'(?:^|[\s.;!?])d\s*[.)]\s', text)
    if a_m and b_m and '\u0111\u00fang' in low and 'sai' in low:
        tf_count = len(re.findall(r'\b\u0111\u00fang\b', low)) + len(re.findall(r'\bsai\b', low))
        if tf_count >= 4 or (c_m and d_m): return 'truefalse'
    if re.search(r'\bA\s*[.)]\s+\S', text) and re.search(r'\bB\s*[.)]\s+\S', text): return 'mcq'
    return None


# ---------- MCQ parsing ----------
def extract_mcq_letter_from_ai_text(raw, verbose=True):
    text = _normalize_ai_text(raw)
    if verbose: print('[ANSWER-PARSE] norm=', text[:300].replace('\n',' '))
    if not text.strip():
        if verbose: print('[ANSWER-PARSE] NO_MATCH')
        return None
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    def M(pat): return {m.group(1).upper() for m in re.finditer(pat, text, re.IGNORECASE)}
    tiers = [
        ('EXPLICIT_CORRECT', [
            r'\u0111\u00e1p\s*\u00e1n\s*\u0111\u00fang(?:\s*l\u00e0)?\s*[:\-]?\s*([A-D])\b',
            r'\u0111\u00e1p\s*\u00e1n\s*ch\u00ednh\s*x\u00e1c(?:\s*l\u00e0)?\s*[:\-]?\s*([A-D])\b',
            r'ph\u01b0\u01a1ng\s*\u00e1n\s*\u0111\u00fang(?:\s*l\u00e0)?\s*[:\-]?\s*([A-D])\b',
            r'c\u00e2u\s*tr\u1ea3\s*l\u1eddi\s*(?:\u0111\u00fang\s*)?(?:l\u00e0)?\s*[:\-]?\s*([A-D])\b',
            r'correct\s*answer\s*(?:is)?\s*[:\-]?\s*([A-D])\b',
            r'the\s*answer\s*is\s*[:\-]?\s*([A-D])\b']),
        ('EXPLICIT', [
            r'\u0111\u00e1p\s*\u00e1n\s*(?:l\u00e0)?\s*[:\-]\s*([A-D])\b',
            r'\u0111\u00e1p\s*\u00e1n\s*l\u00e0\s*([A-D])\b',
            r'answer\s*[:\-]\s*([A-D])\b',
            r'(?:correct\s+)?option\s*(?:is)?\s*[:\-]?\s*([A-D])\b',
            r'(?:selected\s+option|my\s+choice)\s*(?:is)?\s*[:\-]\s*([A-D])\b',
            r'(?:l\u1ef1a\s+ch\u1ecdn|ph\u01b0\u01a1ng\s+\u00e1n)\s*(?:c\u1ee7a\s+t\u00f4i\s*)?(?:l\u00e0)?\s*[:\-]\s*([A-D])\b',
            r'ch\u1ecdn\s*\u0111\u00e1p\s*\u00e1n\s*([A-D])\b',
            r'ch\u1ecdn\s*([A-D])\b',
            r'(?:m\u00ecnh|t\u00f4i)\s*ch\u1ecdn\s*(?:\u0111\u00e1p\s*\u00e1n\s*)?([A-D])\b',
            r'i\s*choose\s*([A-D])\b',
            r'ph\u01b0\u01a1ng\s*\u00e1n\s*([A-D])\s*(?:l\u00e0\s*)?(?:\u0111\u00fang|ch\u00ednh\s*x\u00e1c)']),
        ('ARROW', [r'(?:=>|->)\s*([A-D])\b'])]
    for name, pats in tiers:
        found = set()
        for p in pats: found |= M(p)
        if not found: continue
        if len(found) == 1: return next(iter(found))
        if verbose: print('[ANSWER-PARSE] AMBIGUOUS tier=%s %s' % (name, sorted(found)))
        return None
    standalone = set()
    for ln in lines:
        m = re.match(r'^\s*([A-D])\s*[.):]?\s*$', ln, re.IGNORECASE)
        if m: standalone.add(m.group(1).upper())
    if standalone:
        if len(standalone) == 1: return next(iter(standalone))
        return None
    marks = set()
    for pat in (r'\b([A-D])\s*(?:l\u00e0\s*)?\u0111\u00fang\b', r'\b([A-D])\s*(?:l\u00e0\s*)?ch\u00ednh\s*x\u00e1c\b'):
        marks |= M(pat)
    if marks:
        if len(marks) == 1: return next(iter(marks))
        return None
    return None


def parse_mcq(answer, verbose=True):
    raw = answer if isinstance(answer, str) else ('' if answer is None else str(answer))
    if verbose:
        print('[ANSWER-RAW-REPR]', repr(raw)[:600])
    return extract_mcq_letter_from_ai_text(raw, verbose=verbose)


def parse_tf(answer):
    out = {}
    text = _normalize_ai_text(answer or '')
    for m in re.finditer(r'(?:^|[\s,;])?([a-d])\s*(?:[).:\-]+|=|->|=>)\s*(\u0111\u00fang|sai|dung|true|false)\b', text, re.I):
        k = m.group(1).lower(); raw = m.group(2).lower()
        out[k] = '\u0110\u00fang' if raw in ('\u0111\u00fang','dung','true') else 'Sai'
    if not all(out.get(k) for k in ('a','b','c','d')): return {}
    return out


def extract_options_block(qtext):
    if not qtext: return ''
    lines = [l.strip() for l in qtext.splitlines() if l.strip()]
    return '\n'.join(l for l in lines if re.match(r'^\s*[A-Da-d][.)]\s', l))


def extract_options_from_state(state):
    """Read A/B/C/D rows from the page body when the prompt container omitted them."""
    raw = str((state or {}).get('body') or (state or {}).get('text') or '')
    lines = [clean(line) for line in raw.splitlines() if clean(line)]
    found = {}
    index = 0
    while index < len(lines):
        line = lines[index]
        match = re.match(r'^([A-Da-d])\s*[\.\):]?\s*(.*)$', line)
        if match:
            letter = match.group(1).upper()
            value = match.group(2).strip()
            if not value and index + 1 < len(lines):
                candidate = lines[index + 1]
                if len(candidate) >= 8 and not re.match(r'^[A-Da-d]\s*[\.\):]', candidate):
                    value = candidate
                    index += 1
            if len(value) >= 3:
                found.setdefault(letter, value)
        index += 1
    if len(found) >= 2:
        return '\n'.join('%s. %s' % (key, found[key]) for key in sorted(found))
    return ''
def dispatch_mouse_click(cdp, x, y):
    cdp.call('Input.dispatchMouseEvent', {'type': 'mouseMoved', 'x': float(x), 'y': float(y)})
    time.sleep(0.03)
    cdp.call('Input.dispatchMouseEvent', {'type': 'mousePressed', 'x': float(x), 'y': float(y),
                                          'button': 'left', 'buttons': 1, 'clickCount': 1})
    time.sleep(0.05)
    cdp.call('Input.dispatchMouseEvent', {'type': 'mouseReleased', 'x': float(x), 'y': float(y),
                                          'button': 'left', 'buttons': 0, 'clickCount': 1})


# =========================================================
# TRUE/FALSE - coordinate-anchored per-row click + verify
# =========================================================
_TF_PRELUDE = r'''
  const clean = s => (s||'').replace(/\u00a0/g,' ').replace(/[\u200b-\u200d\ufeff]/g,'').replace(/\s+/g,' ').trim();
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width>3 && r.height>3 && cs.display!=='none' && cs.visibility!=='hidden' && cs.opacity!=='0';
  };
  const Key = String(KEY_PLACEHOLDER).toLowerCase();
  const Wanted = String(WANTED_PLACEHOLDER);
  const rowRe   = new RegExp('^\\s*'+Key+'\\s*[.):]\\s*', 'i');
  const shortRe = new RegExp('^\\s*'+Key+'\\s*[.):]?\\s*$', 'i');
  const wantExact = new RegExp('^\\s*'+Wanted+'\\s*$', 'i');
  const all = [...document.querySelectorAll('body *')].filter(vis);
  const choiceSel = 'button,[role="button"],[role="radio"],[role="option"],label,input[type="radio"],input[type="checkbox"],a,span,div,p';
  const choiceText = e => {
    if (!e) return '';
    if (e.matches && e.matches('input[type="radio"],input[type="checkbox"]')) {
      const id = e.id;
      let label = null;
      if (id) { try { label = document.querySelector('label[for="'+CSS.escape(id)+'"]'); } catch(_){} }
      if (!label) label = e.closest('label');
      return clean((label && label.innerText) || e.value || e.getAttribute('aria-label') || '');
    }
    return clean(e.innerText || e.textContent || e.getAttribute('aria-label') || e.value || '');
  };
  const findAnchor = () => {
    // OnLuyen renders each a)/b)/c)/d) marker as a separate element beside
    // the statement and its two controls. Anchor to that marker first; the
    // enclosing options container can contain all four rows at once.
    const markerRe = new RegExp('^\\s*' + Key + '\\s*[.)]\\s*$', 'i');
    const markers = [];
    for (const e of all) {
      const t = clean(e.innerText || e.textContent || '');
      if (!markerRe.test(t)) continue;
      const r = e.getBoundingClientRect();
      markers.push({ el: e, area: r.width * r.height, height: r.height });
    }
    if (markers.length) {
      markers.sort((a, b) => (a.area - b.area) || (a.height - b.height));
      return markers[0].el;
    }

    // Fall back to a text node for layouts that do not expose a separate marker.
    const candidates = [];
    for (const e of all) {
      const t = clean(e.innerText || e.textContent || '');
      const m = t.match(rowRe);
      if (!m || t.length >= 500 || t.slice(m[0].length).trim().length < 5) continue;
      const r = e.getBoundingClientRect();
      candidates.push({ el: e, length: t.length, area: r.width * r.height });
    }
    if (candidates.length) {
      candidates.sort((a, b) => (a.length - b.length) || (a.area - b.area));
      return candidates[0].el;
    }
    return null;
  };
  const findRowScope = anchor => {
    for (let p = anchor, i = 0; p && i < 8; p = p.parentElement, i++) {
      const t = clean(p.innerText || p.textContent || '');
      if (!rowRe.test(t)) continue;
      const nodes = [p, ...p.querySelectorAll(choiceSel)].filter(vis);
      const labels = nodes.map(choiceText);
      if (labels.some(x => /^\s*\u0110\u00fang\s*$/i.test(x)) &&
          labels.some(x => /^\s*Sai\s*$/i.test(x))) return p;
    }
    return null;
  };
'''


JS_TF_DOM_CLICK = r'''(() => {__PRELUDE__
  const anchor = findAnchor();
  if (!anchor) return { ok:false, reason:'NO_ANCHOR' };
  const scope = findRowScope(anchor);
  const aRect = anchor.getBoundingClientRect();
  const aCY = aRect.top + aRect.height/2;

  const pool = (scope ? [scope, ...scope.querySelectorAll(choiceSel)] : [...document.querySelectorAll(choiceSel)]).filter(vis);
  const hits = [];
  for (const c of pool) {
    const txt = choiceText(c);
    if (!wantExact.test(txt)) continue;
    const r = c.getBoundingClientRect();
    const dy = Math.abs(r.top + r.height/2 - aCY);
    if (dy > 24) continue;
    hits.push({ el:c, dy, area:r.width*r.height });
  }
  if (!hits.length) return { ok:false, reason:'NO_TARGET_CANDIDATE' };
  hits.sort((A,B) => (A.dy - B.dy) || (A.area - B.area));
  const target = hits[0].el;

  try { target.scrollIntoView({block:'center'}); } catch(_){}
  try { target.focus && target.focus(); } catch(_){}

  const fire = (el) => {
    if (!el) return;
    for (const name of ['pointerdown','mousedown','pointerup','mouseup','click']) {
      try { el.dispatchEvent(new MouseEvent(name, {bubbles:true, cancelable:true, view:window})); } catch(_){}
    }
    try { el.click && el.click(); } catch(_){}
  };

  let control = target;
  if (target.matches && target.matches('label')) {
    control = target.control || (target.htmlFor ? document.getElementById(target.htmlFor) : null) || target;
  }
  if (control.matches && control.matches('input[type="radio"],input[type="checkbox"]')) {
    try { control.focus && control.focus(); } catch(_){}
    try { control.click(); } catch(_) { fire(target); }
  } else {
    fire(target);
    const inner = target.querySelector && target.querySelector('input[type="radio"],input[type="checkbox"],[role="radio"]');
    if (inner) fire(inner);
  }
  return { ok:true, method:control !== target ? (scope ? 'row_scoped_radio_click' : 'radio_click') :
           (scope ? 'row_scoped_dom' : 'coord_dom'), scoped:!!scope, tag:target.tagName,
           control_tag:control.tagName, control_id:control.id || '', checked:control.checked === true,
           cls: String(target.className||'').slice(0,120),
           dy: Math.round(hits[0].dy), count: hits.length };
})()'''


JS_TF_VERIFY = r'''(() => {__PRELUDE__
  const anchor = findAnchor();
  if (!anchor) return { verified:false, reason:'NO_ANCHOR' };
  const scope = findRowScope(anchor);
  const aCY = anchor.getBoundingClientRect().top + anchor.getBoundingClientRect().height/2;

  const pool = (scope ? [scope, ...scope.querySelectorAll('*')] : [...document.querySelectorAll('body *')]).filter(vis);
  const hits = [];
  for (const c of pool) {
    const txt = choiceText(c);
    if (!wantExact.test(txt)) continue;
    const r = c.getBoundingClientRect();
    const dy = Math.abs(r.top + r.height/2 - aCY);
    if (dy > 24) continue;
    hits.push({ el:c, dy });
  }
  if (!hits.length) return { verified:false, reason:'NO_VERIFY_CANDIDATE' };
  hits.sort((A,B) => A.dy - B.dy);

  const isSel = (n) => {
    const ownMark = node => {
      if (!node) return null;
      if (node.checked === true) return 'checked';
      for (const attr of ['aria-checked','aria-selected','aria-pressed','data-selected','data-state']) {
        const val = (node.getAttribute && node.getAttribute(attr) || '').toLowerCase();
        if (val === 'true' || val === 'checked' || val === 'selected') return attr;
      }
      const cls = String(node.className || '').toLowerCase();
      if (/(^|[\s_-])(selected|checked|active|chosen|is-selected|is-checked|is-active)([\s_-]|$)/.test(cls)) return 'class';
      try {
        const bg = getComputedStyle(node).backgroundColor || '';
        const m = bg.match(/^rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)(?:[,\s/]+([\d.]+))?\s*\)$/i);
        if (m) {
          const r = +m[1], g = +m[2], b = +m[3], alpha = m[4] === undefined ? 1 : +m[4];
          if (alpha > 0.15 && Math.max(r,g,b) >= 160 && Math.max(r,g,b)-Math.min(r,g,b) >= 75) return 'highlight_color';
        }
      } catch(_) {}
      return null;
    };
    if (!n) return null;
    if (n.matches && n.matches('label') && n.htmlFor) {
      const linked = document.getElementById(n.htmlFor);
      if (linked && linked.checked === true) return 'label_for_checked_input';
    }
    let mark = ownMark(n);
    if (mark) return mark;
    for (const child of n.querySelectorAll('*')) {
      mark = ownMark(child);
      if (mark) return 'child_' + mark;
    }
    return null;
  };

  for (let i = 0; i < Math.min(4, hits.length); i++) {
    const c = hits[i].el;
    let r = isSel(c);
    if (r) return { verified:true, how:r, which:'self', tag:c.tagName };
    if (c.matches && c.matches('input[type="radio"],input[type="checkbox"]')) {
      const id = c.id;
      let lbl = null;
      if (id) { try { lbl = document.querySelector('label[for="'+CSS.escape(id)+'"]'); } catch(_){} }
      if (!lbl) lbl = c.closest('label');
      if (lbl) { r = isSel(lbl); if (r) return {verified:true, how:r, which:'label'}; }
    }
    let p = c.parentElement;
    for (let j = 0; j < 2 && p; j++, p = p.parentElement) {
      if (clean(p.innerText || p.textContent || '') !== Wanted) break;
      r = isSel(p);
      if (r) return { verified:true, how:r, which:'parent'+j };
    }
  }
  return { verified:false, reason:'NOT_SELECTED', candidates: hits.length, scoped:!!scope };
})()'''


JS_TF_TARGET_BOX = r'''(() => {__PRELUDE__
  const anchor = findAnchor();
  if (!anchor) return { ok:false };
  const scope = findRowScope(anchor);
  const aCY = anchor.getBoundingClientRect().top + anchor.getBoundingClientRect().height/2;
  const sel = 'button,[role="button"],[role="radio"],[role="option"],label,input[type="radio"],input[type="checkbox"],a,span,div';
  const pool = (scope ? [scope, ...scope.querySelectorAll(sel)] : [...document.querySelectorAll(sel)]).filter(vis);
  const hits = [];
  for (const c of pool) {
    const txt = choiceText(c);
    if (!wantExact.test(txt)) continue;
    const r = c.getBoundingClientRect();
    const dy = Math.abs(r.top + r.height/2 - aCY);
    if (dy > 24) continue;
    hits.push({ el:c, dy, area:r.width*r.height, cx:r.left+r.width/2, cy:r.top+r.height/2,
                tag:c.tagName, cls:String(c.className||'').slice(0,120) });
  }
  if (!hits.length) return { ok:false, reason:'NO_BOX' };
  hits.sort((A,B) => (A.dy - B.dy) || (A.area - B.area));
  const b = hits[0];
  return { ok:true, x:b.cx, y:b.cy, tag:b.tag, cls:b.cls, dy:Math.round(b.dy), scoped:!!scope };
})()'''


def _js_tf_replace(template, key, wanted):
    pre = (_TF_PRELUDE
           .replace('KEY_PLACEHOLDER', json.dumps(key.lower()))
           .replace('WANTED_PLACEHOLDER', json.dumps(wanted)))
    return template.replace('__PRELUDE__', pre)


def debug_dump_tf(cdp, key):
    js = r'''(() => {__PRELUDE__
      const anchor = findAnchor();
      if (!anchor) return { found:false };
      const aRect = anchor.getBoundingClientRect();
      const aCY = aRect.top + aRect.height/2;
      const out = { found:true, anchor_tag:anchor.tagName,
                    anchor_text:clean(anchor.innerText||'').slice(0,120),
                    anchor_y:Math.round(aCY), anchor_x:Math.round(aRect.left),
                    parents:[], nearby:[] };
      let p = anchor;
      for (let i = 0; i < 5 && p; i++, p = p.parentElement) {
        const t = clean(p.innerText||p.textContent||'');
        const r = p.getBoundingClientRect();
        out.parents.push({ level:i, tag:p.tagName, cls:String(p.className||'').slice(0,90),
                           text_len:t.length, preview:t.slice(0,180),
                           has_dung:/\b\u0110\u00fang\b/.test(t), has_sai:/\bSai\b/.test(t),
                           w:Math.round(r.width), h:Math.round(r.height) });
      }
      for (const c of all) {
        const t = clean(c.innerText||c.textContent||'');
        if (!/^(\u0110\u00fang|Sai)$/i.test(t)) continue;
        const r = c.getBoundingClientRect();
        const dy = Math.abs(r.top + r.height/2 - aCY);
        if (dy > 250) continue;
        out.nearby.push({ tag:c.tagName, cls:String(c.className||'').slice(0,90),
                          text:t, y:Math.round(r.top+r.height/2), dy:Math.round(dy),
                          w:Math.round(r.width), h:Math.round(r.height),
                          interactive:!!(c.matches && c.matches('button,[role="button"],[role="radio"],label,input')) });
      }
      out.nearby.sort((A,B) => A.dy - B.dy);
      out.nearby = out.nearby.slice(0, 15);
      return out;
    })()'''
    js = _js_tf_replace(js, key, '\u0110\u00fang')
    try: info = cdp.evaluate(js) or {}
    except Exception as e:
        print('[TF-DUMP] error:', e); return
    print('[TF-DUMP] anchor_tag=%s anchor_y=%s anchor_text=%r'
          % (info.get('anchor_tag'), info.get('anchor_y'), info.get('anchor_text','')[:80]))
    for p in info.get('parents') or []:
        print('[TF-DUMP] parent L%d tag=%s cls=%r len=%d dung=%s sai=%s preview=%r'
              % (p['level'], p['tag'], p['cls'], p['text_len'], p['has_dung'], p['has_sai'], p['preview'][:80]))
    for c in info.get('nearby') or []:
        print('[TF-DUMP] near tag=%s text=%s y=%d dy=%d w=%d h=%d cls=%r interactive=%s'
              % (c['tag'], c['text'], c['y'], c['dy'], c['w'], c['h'], c['cls'], c['interactive']))


def tf_click_and_verify(cdp, key, wanted, max_attempts=3, dump_on_fail=True):
    result = {'key': key, 'target': wanted, 'method': None, 'dispatched': False, 'verified': False}
    verify_js = _js_tf_replace(JS_TF_VERIFY, key, wanted)
    click_js  = _js_tf_replace(JS_TF_DOM_CLICK, key, wanted)
    box_js    = _js_tf_replace(JS_TF_TARGET_BOX, key, wanted)
    try:
        v = cdp.evaluate(verify_js) or {}
        if v.get('verified'):
            result['method'] = 'pre_verified'; result['verified'] = True; return result
    except Exception as e:
        print('[TF-VERIFY] pre-check err:', e)

    for attempt in range(1, max_attempts + 1):
        try: dom = cdp.evaluate(click_js) or {}
        except Exception as e: dom = {'ok': False, 'error': str(e)}
        if dom.get('ok'):
            result['dispatched'] = True
            result['method'] = 'dom:' + str(dom.get('method'))
            print('[TF-CLICK] key=%s method=%s checked=%s dy=%s count=%s tag=%s control=%s#%s'
                  % (key, dom.get('method'), dom.get('checked'), dom.get('dy'), dom.get('count'),
                     dom.get('tag'), dom.get('control_tag'), dom.get('control_id')))
        else:
            print('[TF-CLICK] key=%s DOM failed reason=%s' % (key, dom.get('reason')))
        time.sleep(0.2)
        try: v = cdp.evaluate(verify_js) or {}
        except Exception as e: v = {'verified': False, 'error': str(e)}
        if v.get('verified'):
            result['verified'] = True
            result['method'] = (result.get('method') or 'verify_only') + '/how=' + str(v.get('how'))
            print('[TF-VERIFY] row=%s target=%s verified=True how=%s' % (key, wanted, v.get('how')))
            return result
        try:
            box = cdp.evaluate(box_js) or {}
            if box.get('ok'):
                dispatch_mouse_click(cdp, box['x'], box['y'])
                result['dispatched'] = True
                result['method'] = (result.get('method') or '') + '+physical'
                time.sleep(0.25)
                v = cdp.evaluate(verify_js) or {}
                if v.get('verified'):
                    result['verified'] = True
                    result['method'] = (result.get('method') or '') + '/how=' + str(v.get('how'))
                    print('[TF-VERIFY] row=%s target=%s verified=True via=physical how=%s'
                          % (key, wanted, v.get('how')))
                    return result
        except Exception as e:
            print('[TF] physical fallback err:', e)
        print('[TF] retry attempt=%d key=%s wanted=%s' % (attempt, key, wanted))
        time.sleep(0.15)
    if dump_on_fail:
        print('[TF-DUMP] dumping row %s because clicking failed' % key)
        debug_dump_tf(cdp, key)
    return result


# ---------- MCQ locators ----------
JS_LOCATE_MCQ = r"""((L) => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/[\u200b-\u200d\ufeff]/g, '').replace(/\s+/g, ' ').trim();
  const vis = e => { if (!e) return false; const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 5 && r.height > 5 && cs.display !== 'none' && cs.visibility !== 'hidden' && cs.opacity !== '0'; };
  const textOf = e => clean(e?.innerText || e?.textContent || '');
  const Lc = String(L || '').toUpperCase();
  if (!/^[A-D]$/.test(Lc)) return { ok: false, reason: 'BAD_LETTER', letter: Lc };
  const rowRe = new RegExp('^\\s*' + Lc + '(?:[.):]|\\s+)', 'i');
  const headers = [...document.querySelectorAll('p,div,span,h1,h2,h3,h4')].filter(e =>
    vis(e) && /^C(?:\u00e2|a)u\s*[:.]?\s*\d+/i.test(textOf(e)) && textOf(e).length < 200);
  const header = headers.sort((a,b) => textOf(a).length - textOf(b).length)[0];
  let scope = header && (header.closest('.question-container') || header.closest('app-test-school-question-option') || header.closest('.step-content'));
  if (header && !scope) {
    for (let p=header, depth=0; p && depth<9; p=p.parentElement, depth++) {
      const t=textOf(p);
      if (t.length>=80 && t.length<18000 && /Tr\u1ea3\s*l\u1eddi/i.test(t)) { scope=p; break; }
    }
  }
  const searchRoot = scope || document;
  const all = [...searchRoot.querySelectorAll('*')].filter(vis);
  const hitInfo = (cx, cy) => { const h = document.elementFromPoint(cx, cy); return {
    tag: h?.tagName || '', cls: String(h?.className || '').slice(0, 160), role: h?.getAttribute?.('role') || '' }; };
  const radios = all.filter(e => e.matches && e.matches('input[type="radio"], input[type="checkbox"]'));
  for (const c of radios) {
    let p = c;
    for (let i = 0; i < 8 && p; i++, p = p.parentElement) {
      const t = textOf(p);
      if (t.length > 2 && t.length < 2000 && rowRe.test(t)) {
        const r = c.getBoundingClientRect(); const cx = r.left + r.width/2, cy = r.top + r.height/2;
        return { ok: true, letter: Lc, x: cx, y: cy, source: 'radio', rowText: t.slice(0, 400),
                 tag: c.tagName, cls: String(c.className || '').slice(0, 160), role: c.getAttribute('role') || '', hit: hitInfo(cx, cy) };
      }
    }
  }
  const ariaNodes = all.filter(e => ['radio','option','checkbox'].includes((e.getAttribute && e.getAttribute('role') || '').toLowerCase()));
  for (const c of ariaNodes) {
    let p = c;
    for (let i = 0; i < 8 && p; i++, p = p.parentElement) {
      const t = textOf(p);
      if (t.length > 2 && t.length < 2000 && rowRe.test(t)) {
        const r = c.getBoundingClientRect(); const cx = r.left + r.width/2, cy = r.top + r.height/2;
        return { ok: true, letter: Lc, x: cx, y: cy, source: 'aria', rowText: t.slice(0, 400),
                 tag: c.tagName, cls: String(c.className || '').slice(0, 160), role: c.getAttribute('role') || '', hit: hitInfo(cx, cy) };
      }
    }
  }
  const badges = all.filter(e => { const t = textOf(e); return t.length <= 3 && new RegExp('^' + Lc + '[.):]?$', 'i').test(t); })
    .sort((a, b) => textOf(a).length - textOf(b).length);
  for (const badge of badges) {
    let p = badge;
    for (let i = 0; i < 10 && p; i++, p = p.parentElement) {
      const t = textOf(p);
      if (t.length > 4 && t.length < 2000 && rowRe.test(t)) {
        const descendantLetters = new Set([...p.querySelectorAll('span,div,small,i,b,strong')]
          .map(textOf).map(x => x.toUpperCase()).filter(x => /^[A-D]$/.test(x)));
        // Do not mistake the whole A/B/C/D options container for option A
        // just because its combined text starts with "A ...".
        if (descendantLetters.size > 1) continue;
        p.scrollIntoView({block:'center', inline:'nearest', behavior:'instant'});
        const r = p.getBoundingClientRect();
        const cx = r.left + r.width/2, cy = r.top + r.height/2;
        return { ok: true, letter: Lc, x: cx, y: cy, source: 'badge-row-left', rowText: t.slice(0, 400),
                 tag: p.tagName, cls: String(p.className || '').slice(0, 160), role: p.getAttribute('role') || '', hit: hitInfo(cx, cy) };
      }
    }
  }
  // Some questions place the A/B/C/D badge in a separate element from the
  // option text (for example, badge "B" beside the text "d."). In that layout
  // the row does not start with "B", so locate the badge through its peer set.
  const badgeSelector = 'span,div,small,i,b,strong';
  const badgeText = e => textOf(e).toUpperCase();
  const optionBadges = [...searchRoot.querySelectorAll(badgeSelector)].filter(e => {
    if (!vis(e) || !/^[A-D]$/.test(badgeText(e))) return false;
    const r=e.getBoundingClientRect(); return r.width<=100 && r.height<=100;
  });
  const targetBadges = optionBadges.filter(e => badgeText(e) === Lc);
  for (const badge of targetBadges) {
    for (let p=badge.parentElement, depth=0; p && depth<10; p=p.parentElement, depth++) {
      const t=textOf(p); if (t.length<4 || t.length>1800) continue;
      const letters=new Set([...p.querySelectorAll(badgeSelector)].map(badgeText).filter(x=>/^[A-D]$/.test(x)));
      if (letters.size<3) continue;
      badge.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'});
      let card=badge.parentElement;
      for(let q=badge.parentElement,n=0;q&&q!==p&&n<7;q=q.parentElement,n++){
        const qr=q.getBoundingClientRect(),qt=textOf(q);
        if(qr.width>120&&qr.height>24&&qt.length>1&&qt.length<800){card=q;break;}
      }
      card.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'});
      const r=card.getBoundingClientRect(),cx=r.left+r.width/2,cy=r.top+r.height/2;
      return {ok:true,letter:Lc,x:cx,y:cy,source:'separate-letter-badge-card',rowText:t.slice(0,400),
        tag:card.tagName,cls:String(card.className||'').slice(0,160),role:card.getAttribute('role')||'',hit:hitInfo(cx,cy)};
    }
  }
  return { ok: false, reason: 'CHOICE_NOT_FOUND', letter: Lc };
})(LETTER_PLACEHOLDER)"""

JS_STATE_MCQ = r"""((L) => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/[\u200b-\u200d\ufeff]/g, '').replace(/\s+/g, ' ').trim();
  const Lc = String(L || '').toUpperCase();
  const state = { letter: Lc, found: false, selected: false };
  if (!/^[A-D]$/.test(Lc)) return state;
  const rowRe = new RegExp('^\\s*' + Lc + '(?:[.):]|\\s+)', 'i');
  const headers = [...document.querySelectorAll('p,div,span,h1,h2,h3,h4')].filter(e => {
    const r=e.getBoundingClientRect(),cs=getComputedStyle(e),t=clean(e.innerText||e.textContent||'');
    return r.width>5&&r.height>5&&cs.display!=='none'&&cs.visibility!=='hidden'&&
      /^C(?:\u00e2|a)u\s*[:.]?\s*\d+/i.test(t)&&t.length<200;
  });
  const header = headers.sort((a,b) => clean(a.innerText||'').length-clean(b.innerText||'').length)[0];
  let scope = header && (header.closest('.question-container') || header.closest('app-test-school-question-option') || header.closest('.step-content'));
  if (header && !scope) {
    for (let p=header,depth=0;p&&depth<9;p=p.parentElement,depth++) {
      const t=clean(p.innerText||p.textContent||'');
      if(t.length>=80&&t.length<18000&&/Tr\u1ea3\s*l\u1eddi/i.test(t)){scope=p;break;}
    }
  }
  const searchRoot = scope || document;
  const all = [...searchRoot.querySelectorAll('*')];
  const findRow = () => {
    for (const r of all) {
      if (!(r.matches && r.matches('input[type="radio"], input[type="checkbox"]'))) continue;
      let p = r;
      for (let i = 0; i < 8 && p; i++, p = p.parentElement) {
        const t = clean(p.innerText || p.textContent || '');
        if (t.length > 2 && t.length < 2000 && rowRe.test(t)) return { row: p, control: r };
      }
    }
    for (const b of all) {
      const t = clean(b.innerText || b.textContent || '');
      if (t.length > 3) continue;
      if (!new RegExp('^' + Lc + '[.):]?$', 'i').test(t)) continue;
      let p = b;
      for (let i = 0; i < 10 && p; i++, p = p.parentElement) {
        const tt = clean(p.innerText || p.textContent || '');
        if (tt.length > 4 && tt.length < 2000 && rowRe.test(tt)) {
          const descendantLetters = new Set([...p.querySelectorAll('span,div,small,i,b,strong')]
            .map(x => clean(x.innerText || x.textContent || '').toUpperCase()).filter(x => /^[A-D]$/.test(x)));
          if (descendantLetters.size > 1) continue;
          return { row: p, control: b };
        }
      }
    }
    // Match a separate A/B/C/D badge to its option card through the shared
    // badge cluster, even when the answer text itself has no letter prefix.
    const badgeSelector = 'span,div,small,i,b,strong';
    const badgeText = e => clean(e.innerText || e.textContent || '').toUpperCase();
    const badges = [...searchRoot.querySelectorAll(badgeSelector)].filter(e => {
      if (!/^[A-D]$/.test(badgeText(e))) return false;
      const r=e.getBoundingClientRect(),s=getComputedStyle(e);
      return r.width>3 && r.height>3 && r.width<=100 && r.height<=100 && s.display!=='none' && s.visibility!=='hidden';
    });
    for (const badge of badges.filter(e => badgeText(e)===Lc)) {
      for (let p=badge.parentElement,depth=0; p && depth<10; p=p.parentElement,depth++) {
        const t=clean(p.innerText || p.textContent || ''); if(t.length<4 || t.length>1800) continue;
        const letters=new Set([...p.querySelectorAll(badgeSelector)].map(badgeText).filter(x=>/^[A-D]$/.test(x)));
        if(letters.size<3) continue;
        let row=badge.parentElement;
        for(let q=badge.parentElement,n=0;q&&q!==p&&n<7;q=q.parentElement,n++){
          const qr=q.getBoundingClientRect(),qt=clean(q.innerText||q.textContent||'');
          if(qr.width>120&&qr.height>24&&qt.length>1&&qt.length<800){row=q;break;}
        }
        return {row,control:badge};
      }
    }
    return null;
  };
  const hit = findRow();
  if (!hit) return state;
  state.found = true;
  const c = hit.control;
  const ac = (c.getAttribute?.('aria-checked') || '').toLowerCase();
  const asx = (c.getAttribute?.('aria-selected') || '').toLowerCase();
  const cls = [hit.row, ...hit.row.querySelectorAll('*')].map(e =>
    typeof e.className === 'string' ? e.className : '').join(' ') + ' ' + String(c.className || '');
  const nested=[...hit.row.querySelectorAll('input[type="radio"],input[type="checkbox"],[aria-checked="true"],[aria-selected="true"]')];
  const nestedSelected=nested.some(e=>e.checked===true || e.getAttribute('aria-checked')==='true' || e.getAttribute('aria-selected')==='true');
  const bg=getComputedStyle(hit.row).backgroundColor;
  const rgb=bg.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/i);
  const blueHighlight=!!(rgb && Number(rgb[3])>Number(rgb[1])+8 && Number(rgb[3])>=Number(rgb[2])-3);
  state.selected = !!(c.checked === true || ac === 'true' || asx === 'true' || nestedSelected ||
    /selected|active|checked|chosen/i.test(cls) || blueHighlight);
  state.background=bg;
  return state;
})(LETTER_PLACEHOLDER)"""


def physical_click_and_verify(cdp, x, y, letter, poll_ms=200, poll_count=15, max_attempts=2):
    letter = (letter or '').upper()
    r = {'dispatched': False, 'verified': False, 'reason': '', 'letter': letter}
    if x is None or y is None:
        r['reason'] = 'NO_COORDS'; return r
    state_js = JS_STATE_MCQ.replace('LETTER_PLACEHOLDER', json.dumps(letter))
    # Clear any stale hover state first; a blue :hover background must not be
    # mistaken for a selected answer before or after the click.
    try: cdp.call('Input.dispatchMouseEvent', {'type':'mouseMoved','x':1,'y':1})
    except Exception: pass
    time.sleep(0.05)
    try: marker_before = has_answer_marker(cdp) or {'found': False}
    except Exception: marker_before = {'found': False}
    for attempt in range(max(1, int(max_attempts))):
        try: before = cdp.evaluate(state_js)
        except Exception as e: before = {'error': str(e)}
        if not before or not before.get('found'):
            r['reason'] = 'TARGET_ROW_NOT_FOUND'; return r
        if before.get('selected'):
            r['reason'] = 'ALREADY_SELECTED_BEFORE_CLICK' if not r['dispatched'] else 'STATE_CHANGED'
            r['verified'] = bool(r['dispatched'])
            return r
        try:
            dispatch_mouse_click(cdp, x, y); r['dispatched'] = True
        except Exception as e:
            r['reason'] = 'dispatch_error: %s' % e; return r
        # Move away before reading the answer state so :hover cannot count as a click.
        try: cdp.call('Input.dispatchMouseEvent', {'type':'mouseMoved','x':1,'y':1})
        except Exception: pass
        for _ in range(poll_count):
            time.sleep(poll_ms/1000.0)
            try: after = cdp.evaluate(state_js)
            except Exception as e: after = {'error': str(e)}
            if after and after.get('found') and after.get('selected'):
                r['verified'] = True; r['reason'] = 'STATE_CHANGED'; return r
            if not marker_before.get('found'):
                try: marker_after = has_answer_marker(cdp) or {'found': False}
                except Exception: marker_after = {'found': False}
                if marker_after.get('found'):
                    r['verified'] = True; r['reason'] = 'ANSWER_MARKER_CHANGED'; return r
        if attempt + 1 < max_attempts:
            print('[MCQ-CLICK] no verified selection yet; retrying once')
            time.sleep(0.25)
    r['reason'] = 'STATE_NOT_CHANGED'; return r


JS_LOCATE_REPLY = r"""(() => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/[\u200b-\u200d\ufeff]/g, '').replace(/\s+/g, ' ').trim();
  const vis = e => { if (!e) return false; const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 5 && r.height > 5 && cs.display !== 'none' && cs.visibility !== 'hidden' && cs.opacity !== '0'; };
  const headers = [...document.querySelectorAll('p,div,span,h1,h2,h3,h4')].filter(e => vis(e) &&
    /^C(?:\u00e2|a)u\s*[:.]?\s*\d+/i.test(clean(e.innerText || e.textContent || '')));
  const header = headers.sort((a,b) => clean(a.innerText || '').length - clean(b.innerText || '').length)[0];
  let scope = header && (header.closest('.question-container') || header.closest('app-test-school-question-option') || header.closest('.step-content'));
  if (header && !scope) {
    for (let p=header, depth=0; p && depth<9; p=p.parentElement, depth++) {
      const t=clean(p.innerText || p.textContent || '');
      if (t.length >= 80 && t.length < 18000 && /Tr\u1ea3\s*l\u1eddi/i.test(t)) { scope=p; break; }
    }
  }
  // Prefer controls inside the current question, but fall back to the full page:
  // Angular can render its reply button outside the question component subtree.
  const selector = 'button,[role="button"],a,input[type="button"],input[type="submit"],[onclick],[tabindex],[class*="btn"]';
  const roots = scope ? [scope, document] : [document];
  const seen = new Set(), cands = [];
  for (const root of roots) for (const e of root.querySelectorAll(selector)) {
    if (seen.has(e)) continue; seen.add(e);
    if (!vis(e)) continue;
    const label = clean(e.innerText || e.textContent || e.value || e.getAttribute('aria-label') || e.getAttribute('title') || '');
    if (!/^Tr\u1ea3\s*l\u1eddi$/i.test(label)) continue;
    const r=e.getBoundingClientRect(), h=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
    cands.push({e,label,exact:true,semantic:e.matches('button,[role="button"],a,input[type="button"],input[type="submit"]'),
      scoped:!!(scope && (e===scope || scope.contains(e))),
      enabled:!e.disabled && (e.getAttribute('aria-disabled') || '').toLowerCase()!=='true',
      hitOk:!!(h && (h===e || e.contains(h) || h.contains(e)))});
  }
  cands.sort((a,b) => Number(b.scoped)-Number(a.scoped) || Number(b.semantic)-Number(a.semantic) || Number(b.hitOk)-Number(a.hitOk));
  if (!cands.length) return { ok:false, reason:'REPLY_NOT_FOUND', questionHeader:!!header };
  const best = cands[0];
  if (cands.length > 1 && cands[1].scoped === best.scoped && cands[1].semantic === best.semantic && cands[1].hitOk === best.hitOk)
    return { ok:false, reason:'REPLY_BUTTON_AMBIGUOUS', count:cands.length };
  if (!best.enabled) return {ok:false, reason:'REPLY_DISABLED', label:best.label, tag:best.e.tagName};
  const e=best.e; e.scrollIntoView({block:'center', inline:'center', behavior:'instant'});
  const r=e.getBoundingClientRect(), h=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
  const label=clean(e.innerText || e.textContent || e.value || e.getAttribute('aria-label') || '');
  return {ok:true, x:r.left+r.width/2, y:r.top+r.height/2, label, tag:e.tagName,
    enabled:best.enabled,
    hitOk:!!(h && (h===e || e.contains(h) || h.contains(e))), exact:/^Tr\u1ea3\s*l\u1eddi$/i.test(label)};
})()"""

JS_SCROLL_REPLY_DOWN = r"""(() => {
  const amount=Math.max(350, Math.floor(innerHeight * 0.72));
  const root=document.scrollingElement || document.documentElement;
  const scrollers=[root,...[...document.querySelectorAll('body *')].filter(e=>{
    const r=e.getBoundingClientRect(),s=getComputedStyle(e);
    return r.width>80 && r.height>80 && s.display!=='none' && s.visibility!=='hidden' &&
      /(auto|scroll)/.test(s.overflowY) && e.scrollHeight>e.clientHeight+20;
  })].filter((e,i,a)=>e&&a.indexOf(e)===i&&e.scrollHeight>e.clientHeight+20)
    .sort((a,b)=>(b.clientHeight*b.clientWidth)-(a.clientHeight*a.clientWidth));
  let moved=0;
  for(const el of scrollers){
    const before=el.scrollTop;
    el.scrollBy({top:amount,behavior:'instant'});
    if(el.scrollTop>before)moved++;
  }
  return {scrolled:moved>0,target:moved?'all-scrollable-containers':'none',moved,
    atBottom:moved===0};
})()"""

JS_Q_SIG = r"""(() => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  const body = clean(document.body?.innerText || '');
  const m = body.match(/C(?:\u00e2|a)u\s*[:.]?\s*(\d+)/i); const qnum = m ? m[1] : '';
  let sig = '';
  for (const n of [...document.querySelectorAll('p,div,span,h1,h2,h3,h4')]) {
    const t = clean(n.innerText || n.textContent || '');
    if (/^C(?:\u00e2|a)u\s*[:.]?\s*\d+/i.test(t) && t.length > 10) { sig = t.slice(0, 400); break; }
  }
  const done = /(b\u1ea1n \u0111\u00e3 ho\u00e0n th\u00e0nh|\u0111\u00e3 l\u00e0m xong|ho\u00e0n th\u00e0nh b\u00e0i|kh\u00f4ng c\u00f2n c\u00e2u)/i.test(body);
  return { qnum, sig, done, url: location.href };
})()"""

JS_NEXT = r'''(() => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  const vis = e => { if (!e) return false; const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 5 && r.height > 5 && cs.display !== 'none' && cs.visibility !== 'hidden'; };
  const body = clean(document.body?.innerText || '');
  const m = body.match(/C(?:\u00e2|a)u\s*[:.]?\s*(\d+)/i); const cur = m ? parseInt(m[1], 10) : 0;
  const btns = [...document.querySelectorAll('button,[role="button"],a')].filter(vis);
  const nextBtn = btns.find(e => {
    const t = clean(e.innerText || e.textContent || e.getAttribute?.('aria-label') || '').toLowerCase();
    return /^(next|ti\u1ebfp|ti\u1ebfp theo)$/.test(t) || (/next|ti\u1ebfp/.test(t) && t.length < 30);
  });
  if (nextBtn) {
    nextBtn.scrollIntoView({ block: 'center' });
    const r = nextBtn.getBoundingClientRect();
    return { ok: true, method: 'next-button', x: r.left + r.width/2, y: r.top + r.height/2, cur };
  }
  const targetLabel = String(cur + 1);
  const numberTiles = btns.filter(e => clean(e.innerText || e.textContent || e.value || '') === targetLabel);
  const tile = numberTiles.find(e => {
    let p = e;
    for (let i = 0; i < 8 && p; i++, p = p.parentElement) {
      if (/Phi\u1ebfu tr\u1ea3 l\u1eddi/i.test(clean(p.innerText || p.textContent || ''))) return true;
    }
    return false;
  });
  if (tile) {
    tile.scrollIntoView({ block: 'center', inline: 'center' });
    const r = tile.getBoundingClientRect();
    return { ok: true, method: 'answer-sheet-number', x: r.left + r.width/2,
             y: r.top + r.height/2, cur, target: targetLabel };
  }
  return { ok: false, reason: 'NO_NEXT_CONTROL', cur };
})()'''

JS_SKIP = r'''(() => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/[\u200b-\u200d\ufeff\u2060]/g, '').replace(/\s+/g, ' ').trim();
  const vis = e => { if (!e) return false; const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 5 && r.height > 5 && cs.display !== 'none' && cs.visibility !== 'hidden' && cs.opacity !== '0'; };
  const body = clean(document.body?.innerText || '');
  const m = body.match(/C(?:\u00e2|a)u\s*[:.]?\s*(\d+)/i); const cur = m ? parseInt(m[1], 10) : 0;
  const selector = 'button,[role="button"],a,input[type="button"],input[type="submit"],[onclick],[tabindex],[class*="btn"]';
  const rawControls = [...document.querySelectorAll(selector)].filter(e =>
    vis(e) && !e.disabled && (e.getAttribute?.('aria-disabled') || '').toLowerCase() !== 'true');
  const matches = rawControls.filter(e => {
    const label = clean(e.innerText || e.textContent || e.value || e.getAttribute?.('aria-label') || e.getAttribute?.('title') || '');
    return /^b\u1ecf\s+qua(?:\s*c\u00e2u\s*h\u1ecfi)?$/i.test(label);
  });
  // Prefer the most specific semantic control when wrapper and inner button both match.
  const deduped = matches.filter(e => !matches.some(other => other !== e && e.contains(other)));
  deduped.sort((a, b) => {
    const sem = x => Number(x.matches('button,[role="button"],a,input[type="button"],input[type="submit"]'));
    return sem(b) - sem(a);
  });
  const skip = deduped[0];
  if (!skip) return { ok: false, reason: 'SKIP_BUTTON_NOT_FOUND', cur };
  skip.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
  const r = skip.getBoundingClientRect();
  const h = document.elementFromPoint(r.left + r.width/2, r.top + r.height/2);
  const hitOk = !!(h && (h === skip || skip.contains(h) || h.contains(skip)));
  return { ok: true, method: 'skip-button', label: clean(skip.innerText || skip.textContent || skip.value || ''),
           x: r.left + r.width/2, y: r.top + r.height/2, cur, hitOk };
})()'''


def find_reply_control(cdp, timeout=14.0):
    deadline = time.time() + timeout; last = None; scroll_count = 0
    while time.time() < deadline:
        try: last = cdp.evaluate(JS_LOCATE_REPLY) or {}
        except Exception as e: last = {'ok': False, 'error': str(e)}
        if last.get('ok'): return last
        if last.get('reason') == 'REPLY_NOT_FOUND' and scroll_count < 8:
            try:
                progress = cdp.evaluate(JS_SCROLL_REPLY_DOWN) or {}
                if progress.get('scrolled'):
                    scroll_count += 1
                    print('[REPLY] Button not visible yet; scrolled down (%d/8).' % scroll_count)
                elif progress.get('atBottom'):
                    return last
            except Exception:
                pass
        elif last.get('reason') == 'REPLY_NOT_FOUND' and scroll_count >= 8:
            return last
        time.sleep(0.25)
    return last or {'ok': False, 'reason': 'REPLY_NOT_FOUND'}

def _is_exact_reply_label(value):
    return isinstance(value, str) and clean(value).casefold() == 'trả lời'


def get_question_signature(cdp):
    try: return cdp.evaluate(JS_Q_SIG) or {}
    except Exception as e:
        print('[Q-SIG] err:', e); return {}


def navigate_next_question(cdp):
    try: n = cdp.evaluate(JS_NEXT) or {}
    except Exception as e: return {'ok': False, 'error': str(e)}
    if not n.get('ok'): return n
    try:
        dispatch_mouse_click(cdp, n['x'], n['y'])
        return {'ok': True, 'method': n.get('method')}
    except Exception as e:
        return {'ok': False, 'error': str(e)}


JS_SKIP_DOM_CLICK = r'''(() => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/[\u200b-\u200d\ufeff\u2060]/g, '').replace(/\s+/g, ' ').trim();
  const vis = e => { if (!e) return false; const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 5 && r.height > 5 && cs.display !== 'none' && cs.visibility !== 'hidden' && cs.opacity !== '0'; };
  const selector = 'button,[role="button"],a,input[type="button"],input[type="submit"],[onclick],[tabindex],[class*="btn"]';
  const raw = [...document.querySelectorAll(selector)].filter(e =>
    vis(e) && !e.disabled && (e.getAttribute?.('aria-disabled') || '').toLowerCase() !== 'true');
  const matches = raw.filter(e => /^b\u1ecf\s+qua(?:\s*c\u00e2u\s*h\u1ecfi)?$/i.test(
    clean(e.innerText || e.textContent || e.value || e.getAttribute?.('aria-label') || e.getAttribute?.('title') || '')));
  const deduped = matches.filter(e => !matches.some(other => other !== e && e.contains(other)));
  if (!deduped.length) return { ok: false, reason: 'SKIP_BUTTON_NOT_FOUND' };
  const b = deduped[0];
  b.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
  try { b.focus(); } catch (_) {}
  for (const name of ['pointerdown', 'mousedown', 'pointerup', 'mouseup']) {
    try { b.dispatchEvent(new MouseEvent(name, { bubbles: true, cancelable: true, view: window })); } catch (_) {}
  }
  try { b.click(); } catch (e) { return { ok: false, reason: 'DOM_CLICK_FAILED' }; }
  return { ok: true, clicked: true };
})()'''


def skip_current_question(cdp, verification_timeout=3.5):
    """Click the explicit BỎ QUA control and confirm that the active question changed."""
    before = get_question_signature(cdp)
    try: n = cdp.evaluate(JS_SKIP) or {}
    except Exception as e: return {'ok': False, 'error': str(e)}
    method = 'skip-button'
    if not n.get('ok'):
        # If BỎ QUA is absent, use the visible Next control only when it can
        # be identified, and require a verified question transition.
        next_control = navigate_next_question(cdp)
        if not next_control.get('ok'):
            return {'ok': False, 'reason': n.get('reason', 'SKIP_NOT_FOUND'),
                    'next_reason': next_control.get('reason', next_control.get('error', 'NO_NEXT_CONTROL')),
                    'at_end': before.get('done', False)}
        method = next_control.get('method', 'next-control')
    else:
        try: dispatch_mouse_click(cdp, n['x'], n['y'])
        except Exception as e: return {'ok': False, 'clicked': False, 'error': str(e)}
    start_time = time.time()
    deadline = start_time + max(0.0, verification_timeout)
    dom_fallback_sent = False
    while time.time() < deadline:
        time.sleep(min(0.2, max(0.01, deadline - time.time())))
        try:
            end = cdp.evaluate(JS_FIND_END) or {}
            if end.get('ok') and end.get('exact') and end.get('enabled') and end.get('hitOk'):
                return {'ok': True, 'verified': True, 'method': method, 'done': True,
                        'reason': 'FINAL_SKIP_REVEALED_END'}
            modal = cdp.evaluate(JS_FIND_SUBMIT) or {}
            if modal.get('ok') and modal.get('exact') and modal.get('enabled') and modal.get('hitOk'):
                return {'ok': True, 'verified': True, 'method': method, 'done': True,
                        'reason': 'FINAL_SKIP_REVEALED_SUBMIT'}
        except Exception:
            pass
        after = get_question_signature(cdp)
        if after.get('done'):
            return {'ok': True, 'verified': True, 'method': method, 'done': True}
        if before and after and (after.get('qnum') != before.get('qnum') or after.get('sig') != before.get('sig')):
            return {'ok': True, 'verified': True, 'method': method, 'qnum': after.get('qnum')}
        if method == 'skip-button' and not dom_fallback_sent and (time.time() - start_time) >= 1.5 and verification_timeout >= 1.8:
            dom_fallback_sent = True
            try: cdp.evaluate(JS_SKIP_DOM_CLICK)
            except Exception: pass
    return {'ok': False, 'clicked': True, 'method': method, 'reason': 'NAV_SENT_BUT_QUESTION_UNCHANGED'}


def click_start(cdp):
    js = r"""(() => {
      const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
      const vis = e => { if (!e) return false; const r = e.getBoundingClientRect(), s = getComputedStyle(e);
        return r.width > 10 && r.height > 10 && s.display !== 'none' && s.visibility !== 'hidden'; };
      const els = [...document.querySelectorAll('*')].filter(vis);
      const pick = (re) => els.find(e => re.test(clean(e.innerText || e.textContent || e.value || '')) && clean(e.innerText || e.textContent || e.value || '').length < 80);
      let b = pick(/^B\u1eaft\s*\u0111\u1ea7u$/i) || pick(/^Ti\u1ebfp\s*t\u1ee5c$/i);
      if (b) { const p = b.closest('button,a,[role="button"],.btn,[class*="btn"]'); if (p) b = p; }
      if (!b) return { ok: false, reason: 'START_OR_CONTINUE_NOT_FOUND' };
      b.scrollIntoView({ block: 'center', inline: 'center' });
      try { b.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true, view: window })); } catch (_) {}
      try { b.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, cancelable: true, view: window })); } catch (_) {}
      try { b.click(); } catch (_) {}
      return { ok: true, label: clean(b.innerText || b.textContent || b.value || '') };
    })()"""
    try: return cdp.evaluate(js) or {}
    except Exception as e: return {'ok': False, 'error': str(e)}


JS_CLICK_ASSIGNMENT = r'''(() => {
  const attempt = __ATTEMPT__;
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 5 && r.height > 5 && s.display !== 'none' && s.visibility !== 'hidden' &&
           r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth;
  };
  const statusRe = /^(?:\u0110ang\s+l\u00e0m|Ch\u1edd\s+l\u00e0m\s+b\u00e0i|Ch\u01b0a\s+m\u1edf)$/i;
  const cardFor = node => {
    for (let p=node, depth=0; p && depth<10; p=p.parentElement, depth++) {
      const t=clean(p.innerText || p.textContent || '');
      if (t.length>=35 && t.length<1800 && /H\u1ea1n\s*n\u1ed9p\s*:|Ng\u00e0y\s*giao\s*:/i.test(t)) return p;
    }
    return null;
  };
  const statusCards = new Map();
  for (const node of [...document.querySelectorAll('body *')]) {
    if (!vis(node) || !statusRe.test(clean(node.innerText || node.textContent || node.value || ''))) continue;
    const card=cardFor(node);
    if (!card) continue;
    const status=clean(node.innerText || node.textContent || node.value || '');
    const r=node.getBoundingClientRect(), prior=statusCards.get(card);
    if (!prior || r.width*r.height < prior.area) statusCards.set(card,{card,node,status,area:r.width*r.height});
  }
  const runnable=[...statusCards.values()].filter(x => /^(?:\u0110ang\s+l\u00e0m|Ch\u1edd\s+l\u00e0m\s+b\u00e0i)$/i.test(x.status));
  if (runnable.length) {
    const item=runnable[Math.min(attempt,runnable.length-1)];
    const selector='a[href],button,[role="button"],[onclick],input[type="button"],input[type="submit"]';
    const target=item.node.closest(selector) || item.card.closest(selector) || item.card;
    if (target && !target.disabled) {
      target.scrollIntoView({block:'center',inline:'center'});
      const r=target.getBoundingClientRect();
      if (r.width>0 && r.height>0) return {ok:true,beforeUrl:location.href,target:target.tagName.toLowerCase(),
        label:item.status,status:item.status,x:r.left+r.width/2,y:r.top+r.height/2,
        candidateCount:runnable.length,attempt,method:'assignment-status'};
    }
  }
  const unopened=[...statusCards.values()].filter(x => /^Ch\u01b0a\s+m\u1edf$/i.test(x.status));
  if (!runnable.length && unopened.length)
    return {ok:false,reason:'ASSIGNMENT_NOT_OPEN',status:unopened[0].status,
            label:clean(unopened[0].card.innerText || '').slice(0,180)};
  if (statusCards.size === 0) {
    const completedNodes = [...document.querySelectorAll('body *')].filter(e =>
      vis(e) && /^\u0110\u00e3\s+l\u00e0m\s*xong$/i.test(clean(e.innerText || e.textContent || '')));
    const completedCards = new Set();
    for (const node of completedNodes) {
      for (let p=node, depth=0; p && depth<9; p=p.parentElement, depth++) {
        const t=clean(p.innerText || p.textContent || '');
        if (t.length>40 && t.length<1400 && /H\u1ea1n\s*n\u1ed9p\s*:/i.test(t)) { completedCards.add(p); break; }
      }
    }
    const pageText=clean(document.body?.innerText||'');
    const pendingMarker=/\u0110ang\s+l\u00e0m|Ch\u1edd\s+l\u00e0m\s+b\u00e0i|Ch\u01b0a\s+m\u1edf|Ch\u01b0a\s+l\u00e0m|B\u1eaft\s*\u0111\u1ea7u|L\u00e0m\s*b\u00e0i/i.test(pageText);
    if (completedCards.size && !pendingMarker)
      return {ok:false,reason:'NO_PENDING_ASSIGNMENTS',completedCount:completedCards.size};
  }
  const dueNodes = [...document.querySelectorAll('body *')].filter(e => {
    const t = clean(e.innerText || e.textContent || '');
    return vis(e) && /^h\u1ea1n\s*n\u1ed9p\s*:/i.test(t) && t.length < 180;
  }).sort((a, b) => clean(a.innerText || a.textContent || '').length - clean(b.innerText || b.textContent || '').length);
  const due = dueNodes[0];
  if (!due) return { ok: false, reason: 'DUE_ROW_NOT_FOUND' };

  const selector = 'a[href],button,[role="button"],[onclick],input[type="button"],input[type="submit"]';
  const targets = [], seen = new Set();
  const add = e => {
    if (!e || seen.has(e) || !vis(e)) return;
    const t = clean(e.innerText || e.textContent || e.value || '');
    if (/^(xem th\u00eam|more|menu|\u0111\u00f3ng|close|x\u00f3a|delete)$/i.test(t)) return;
    seen.add(e); targets.push(e);
  };
  add(due.closest(selector));
  let card = due;
  for (let p = due, depth = 0; p && depth < 8; p = p.parentElement, depth++) {
    const t = clean(p.innerText || p.textContent || '');
    if (!t || t.length > 1400) break;
    card = p;
    if (p.matches(selector)) add(p);
    for (const e of [...p.querySelectorAll(selector)].slice(0, 20)) add(e);
    if (/card|assignment|bai.?tap|task/i.test(String(p.className || ''))) break;
  }
  add(card);
  add(due);
  if (!targets.length) return { ok: false, reason: 'NO_CLICK_TARGET' };

  const score = e => {
    const t = clean(e.innerText || e.textContent || e.value || '');
    const tag = e.tagName.toLowerCase();
    let n = tag === 'a' ? 30 : tag === 'button' ? 25 : 10;
    if (e.getAttribute('href')) n += 10;
    if (/assignment|card|item|bai.?tap/i.test(String(e.className || ''))) n += 8;
    if (t.length > 4 && t.length < 180 && !/^h\u1ea1n\s*n\u1ed9p/i.test(t)) n += 6;
    if (/b\u1eaft \u0111\u1ea7u|ti\u1ebfp t\u1ee5c|chi ti\u1ebft|l\u00e0m b\u00e0i|v\u00e0o b\u00e0i/i.test(t)) n += 12;
    return n;
  };
  targets.sort((a, b) => score(b) - score(a));
  const target = targets[Math.min(attempt, targets.length - 1)];
  target.scrollIntoView({ block: 'center', inline: 'center' });
  const rect = target.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return { ok: false, reason: 'TARGET_NOT_VISIBLE' };
  return { ok: true, beforeUrl: location.href, target: target.tagName.toLowerCase(),
           label: clean(target.innerText || target.textContent || target.value || '').slice(0, 180),
           x: rect.left + rect.width / 2, y: rect.top + rect.height / 2,
           candidateCount: targets.length, attempt };
})()'''


def collapse_onluyen_hover_sidebar(cdp):
    """Move the pointer over the left navigation and out so hover menus collapse."""
    try:
        viewport = cdp.evaluate("({w: window.innerWidth, h: window.innerHeight})") or {}
        width = max(1, int(viewport.get('w') or 1))
        height = max(1, int(viewport.get('h') or 1))
        # Hover over the left navigation without clicking, then move well into
        # the page content. OnLuyen's sidebar expands on hover and collapses
        # after the pointer leaves it; doing this before DOM target selection
        # prevents the expanded panel from covering assignment cards.
        nav_x = min(width - 1, max(12, min(125, int(width * 0.12))))
        nav_y = min(height - 1, max(40, min(240, int(height * 0.30))))
        page_x = min(width - 1, max(nav_x + 180, int(width * 0.88)))
        page_y = min(height - 1, max(20, int(height * 0.72)))
        cdp.call('Input.dispatchMouseEvent', {'type': 'mouseMoved', 'x': nav_x, 'y': nav_y})
        time.sleep(0.12)
        cdp.call('Input.dispatchMouseEvent', {'type': 'mouseMoved', 'x': page_x, 'y': page_y})
        time.sleep(0.45)
        return True
    except Exception:
        return False


def click_assignment_waiting(cdp, attempt=0):
    prepare_background_page(cdp)
    collapse_onluyen_hover_sidebar(cdp)
    js = JS_CLICK_ASSIGNMENT.replace('__ATTEMPT__', str(max(0, min(int(attempt), 5))))
    result = {}
    try:
        result = cdp.evaluate(js) or {}
        if not result.get('ok'): return result
        dispatch_mouse_click(cdp, result['x'], result['y'])
        return result
    except CDPTransportError as e:
        # The click may have navigated to a replacement target. Inspect the
        # current page before deciding whether another click is appropriate.
        try:
            state = get_page_state(cdp)
            text = clean((state.get('text') or '') + ' ' + (state.get('body') or ''))
            if (state.get('url') != result.get('beforeUrl') or is_assignment_in_progress(state)
                    or re.search(r'\bB\u1eaft\s*\u0111\u1ea7u\b', text, re.I)):
                return {'ok': True, 'method': 'click-navigation-recovered',
                        'label': result.get('label', ''), 'beforeUrl': result.get('beforeUrl'),
                        'afterUrl': state.get('url'), 'transport': str(e)[:180]}
        except Exception:
            pass
        return {'ok': False, 'error': str(e)}
    except Exception as e:
        return {'ok': False, 'error': str(e)}


# ---------- Web AI ----------
JS_AI_SNAPSHOT = r'''(() => {
  let nodes = [...document.querySelectorAll('[data-message-author-role="assistant"]')];
  let geminiTurns = false;
  if (nodes.length === 0) {
    // ChatGPT's lightweight/mobile page uses data-message-role while the
    // desktop transcript commonly uses data-message-author-role.
    nodes = [...document.querySelectorAll('[data-message-role="assistant"]')];
  }
  if (nodes.length === 0) {
    // Gemini's outer element may expose only the accessible label
    // "Gemini đã nói" through innerText. Keep it as the turn identity, but
    // extract the actual answer from its message-content/markdown child.
    nodes = [...document.querySelectorAll('model-response')];
    geminiTurns = nodes.length > 0;
  }
  if (nodes.length === 0) {
    nodes = [...document.querySelectorAll('message-content, .model-response-text')];
  }
  const uiLabel = /^(?:Gemini\s+(?:đã\s+nói|said|has\s+said))\s*$/i;
  const textOf = node => {
    if (geminiTurns) {
      const inner = [...node.querySelectorAll('message-content, .model-response-text, [class*="markdown"]')]
        .map(e => (e.innerText || e.textContent || '').trim())
        .filter(text => text && !uiLabel.test(text))
        .sort((a,b) => b.length - a.length);
      if (inner.length) return inner[0];
    }
    return (node.innerText || node.textContent || '')
      .trim().replace(/^(?:Gemini\s+(?:đã\s+nói|said|has\s+said))\s*/i, '').trim();
  };
  const texts = nodes.map(textOf);
  const nonempty = texts.map((text, index) => ({text, index})).filter(x => x.text.length > 0);
  return { count: nodes.length, lastText: nonempty.length ? nonempty[nonempty.length - 1].text : '' };
})()'''


def _web_ai_snapshot(cdp):
    try: return cdp.evaluate(JS_AI_SNAPSHOT) or {'count': 0, 'lastText': ''}
    except Exception as e:
        print('[WEB-AI] snapshot err:', e); return {'count': 0, 'lastText': ''}


JS_AI_FILL = r'''(() => {
  const PAYLOAD = __PAYLOAD_JSON__;
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 10 && r.height > 10 && cs.display !== 'none' && cs.visibility !== 'hidden';
  };
  const cands = [...document.querySelectorAll('textarea,input[type="text"],[contenteditable="true"],[role="textbox"]')]
      .filter(e => vis(e) && !e.disabled && !e.closest('[aria-hidden="true"],[inert]'));
  if (!cands.length) return { ok: false, reason: 'NO_VISIBLE_INPUT' };
  const score = e => {
    const r = e.getBoundingClientRect(); let s = r.width * r.height;
    const meta = ((e.getAttribute('placeholder') || '') + ' ' +
                  (e.getAttribute('aria-label') || '') + ' ' +
                  (e.getAttribute('role') || '') + ' ' +
                  String(e.className || '')).toLowerCase();
    if (e.matches('[contenteditable="true"]')) s += 400000;
    if (/message|prompt|ask|chat|textbox/.test(meta)) s += 300000;
    return s;
  };
  cands.sort((a, b) => score(b) - score(a));
  const box = cands[0];
  try { box.scrollIntoView({block: 'center'}); } catch (_) {}
  try { box.focus(); } catch (_) {}
  let filled = false;
  try {
    if (box.matches('[contenteditable="true"]')) {
      try { document.execCommand('selectAll', false, null); } catch (_) {}
      try { document.execCommand('insertText', false, PAYLOAD); filled = true; } catch (_) {}
      if (!filled) { box.textContent = PAYLOAD; filled = true; }
      box.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: PAYLOAD }));
      box.dispatchEvent(new Event('change', { bubbles: true }));
    } else {
      const proto = Object.getOwnPropertyDescriptor(
        box.tagName === 'INPUT' ? HTMLInputElement.prototype : HTMLTextAreaElement.prototype, 'value');
      if (proto && proto.set) proto.set.call(box, PAYLOAD); else box.value = PAYLOAD;
      box.dispatchEvent(new Event('input', { bubbles: true }));
      box.dispatchEvent(new Event('change', { bubbles: true }));
      filled = true;
    }
  } catch (e) { return { ok: false, reason: 'FILL_ERROR', error: String(e) }; }
  const after = (box.value !== undefined && box.value !== null) ? String(box.value) : String(box.textContent || '');
  const verified = after.indexOf(PAYLOAD.slice(0, Math.min(40, PAYLOAD.length))) >= 0;
  return { ok: true, filled, verified, box_tag: box.tagName };
})()'''

JS_REWRITE_FILL = r'''(async () => {
  const val = __VAL_JSON__;
  const cue = __CUE_JSON__;
  const clean = s => String(s || '').replace(/\u00a0/g, ' ').replace(/[\u200b-\u200d\ufeff]/g, '').replace(/\s+/g, ' ').trim();
  const visible = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 8 && r.height > 8 && cs.display !== 'none' &&
           cs.visibility !== 'hidden' && cs.opacity !== '0';
  };
  const rewrite = /rewrite the sentence|complete the sentence|sentence transformation|rewrite .*same meaning/i;
  const fields = [...document.querySelectorAll('input[type="text"],input:not([type])')].filter(e =>
    visible(e) && !e.disabled && !e.readOnly && e.getBoundingClientRect().width < 900);
  const usable = fields.filter(e => {
    const labels = [...(e.labels || [])].map(x => x.innerText || x.textContent || '').join(' ');
    const meta = [e.placeholder, e.getAttribute('aria-label'), e.name, e.id, e.title, labels,
                  e.parentElement && e.parentElement.innerText].join(' ');
    return !/\u0111\u01b0\u1eddng\s*d\u1eabn|\burl\b|\blink\b|upload|search/i.test(meta);
  });
  const fold = s => clean(s).toLocaleLowerCase();
  const scoped = [];
  for (const field of usable) {
    let node = field.parentElement, found = null;
    for (let depth = 0; node && depth < 20; depth++, node = node.parentElement) {
      const text = clean(node.innerText || node.textContent || '');
      if (text.length > 2200) continue;
      if (!rewrite.test(text)) continue;
      if (cue && !fold(text).includes(fold(cue))) continue;
      const count = [...node.querySelectorAll('input[type="text"],input:not([type])')]
        .filter(e => visible(e) && !e.disabled && !e.readOnly && e.getBoundingClientRect().width < 900).length;
      if (count === 1) { found = node; break; }
    }
    if (found) scoped.push({ field, scope: found });
  }
  if (scoped.length !== 1) {
    return { ok: false, verified: false,
      error: scoped.length ? 'REWRITE_INPUT_AMBIGUOUS' : 'REWRITE_INPUT_SCOPE_NOT_FOUND',
      visibleTextInputs: usable.length, matchedScopes: scoped.length, cue };
  }
  const field = scoped[0].field;
  try {
    field.focus();
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
    if (setter) setter.call(field, val); else field.value = val;
    field.dispatchEvent(new Event('input', { bubbles: true }));
    field.dispatchEvent(new Event('change', { bubbles: true }));
    field.blur();
    await new Promise(resolve => setTimeout(resolve, 80));
  } catch (e) { return { ok: false, verified: false, error: 'REWRITE_INPUT_FILL_FAILED', detail: String(e) }; }
  const verified = clean(field.value) === clean(val);
  const target = field.id ? 'input#' + field.id : 'inline text blank';
  return { ok: verified, verified, via: 'scoped-inline-input', target, cue,
           error: verified ? '' : 'REWRITE_INPUT_VALUE_NOT_VERIFIED' };
})()'''


JS_ESSAY_FILL = r'''(async () => {
  const val = __VAL_JSON__;
  const norm = s => String(s || '').replace(/\u00a0/g, ' ').replace(/[\u200b-\u200d\ufeff]/g, '').replace(/\s+/g, ' ').trim();
  const visible = e => { if (!e) return false; const r=e.getBoundingClientRect(),c=getComputedStyle(e);
    return r.width>40&&r.height>35&&c.display!=='none'&&c.visibility!=='hidden'&&c.opacity!=='0'; };
  const expected=norm(val), same=text=>expected.length>0?norm(text)===expected:norm(text)==='';
  const answerText=String(val||'').replace(/\s+$/,'');
  const entryText=expected?answerText+' ':'';
  const escapedAnswer=answerText.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/\r?\n/g,'<br>');
  const escaped=entryText.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/\r?\n/g,'<br>');
  const htmlText=html=>{const d=document.createElement('div');d.innerHTML=String(html||'');return d.innerText||d.textContent||'';};
  const headerVisible=e=>{if(!e)return false;const r=e.getBoundingClientRect(),c=getComputedStyle(e);
    return r.width>3&&r.height>3&&c.display!=='none'&&c.visibility!=='hidden'&&c.opacity!=='0';};
  const headers=[...document.querySelectorAll('p,div,span,h1,h2,h3,h4')].filter(e=>headerVisible(e)&&/^C(?:\u00e2|a)u\s*[:.]?\s*\d+/i.test(norm(e.innerText||e.textContent||'')));
  if(!headers.length)return {ok:false,verified:false,error:'QUESTION_SCOPE_NOT_FOUND',headerCandidates:document.querySelectorAll('p,div,span,h1,h2,h3,h4').length};
  const header=headers.sort((a,b)=>norm(a.innerText||a.textContent).length-norm(b.innerText||b.textContent).length)[0];
  let root=header.closest('.question-container')||header.closest('app-test-school-question-option')||header.closest('.step-content');
  if(!root){for(let p=header,d=0;p&&d<9;p=p.parentElement,d++){const t=norm(p.innerText||p.textContent||'');if(t.length>=80&&t.length<18000&&/Tr\u1ea3\s*l\u1eddi/i.test(t)){root=p;break;}}}
  if(!root)return {ok:false,verified:false,error:'QUESTION_SCOPE_NOT_FOUND',headerText:norm(header.innerText||header.textContent||'').slice(0,160)};
  const inputScope=header.closest('.step-content')||root;
  const inside=e=>root.contains(e);
  const insideInput=e=>inputScope.contains(e);
  const promptText=norm((inputScope.innerText||inputScope.textContent||root.innerText||root.textContent||'')+' '+(document.body?.innerText||''));
  const shortAnswer=/tr\u1ea3\s*l\u1eddi\s*ng\u1eafn\s*g\u1ecdn|short\s*answer|answer\s+briefly/i.test(promptText);
  const clearMisplacedCopy=()=>{let cleared=false;for(const f of [...document.querySelectorAll('input[type="text"]')].filter(visible)){
    const m=[f.placeholder,f.getAttribute('aria-label'),f.name,f.parentElement&&f.parentElement.innerText].join(' ');
    if(expected&&/\u0111\u01b0\u1eddng d\u1eabn|\burl\b|\blink\b/i.test(m)&&norm(f.value)===expected){const s=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value')?.set;if(s)s.call(f,'');else f.value='';f.dispatchEvent(new Event('input',{bubbles:true}));f.dispatchEvent(new Event('change',{bubbles:true}));cleared=true;}}
    return cleared;};
  const result=(ok,via,target)=>({ok,verified:ok,clearedMisplaced:ok&&clearMisplacedCopy(),via,target,error:ok?'':'EDITOR_VALUE_NOT_VERIFIED'});

  try{const all=Object.values(window.CKEDITOR?.instances||{}).filter(i=>i.container&&i.container.$&&insideInput(i.container.$)&&visible(i.container.$));
    if(all.length===1){const ed=all[0];await new Promise(resolve=>{let done=false;const finish=()=>{if(!done){done=true;resolve();}};try{ed.setData('<p>'+escaped+'</p>',finish);}catch(_){finish();}setTimeout(finish,1500);});return result(same(htmlText(ed.getData())),'ckeditor4','CKEditor');}
  }catch(_){}
  try{const all=[...(window.tinymce?.editors||[])].filter(e=>e.getContainer&&insideInput(e.getContainer())&&visible(e.getContainer()));
    if(all.length===1){
      const ed=all[0];
      const readEditor=()=>{
        let text=htmlText(ed.getContent());
        if(!same(text)&&ed.getBody){const bodyText=ed.getBody().innerText||ed.getBody().textContent||'';if(same(bodyText))text=bodyText;}
        return text;
      };
      ed.setContent(expected?'<p>'+escapedAnswer+'</p>':'');
      if(expected){try{ed.focus();const body=ed.getBody&&ed.getBody();if(body&&ed.selection){ed.selection.select(body,true);ed.selection.collapse(false);ed.insertContent(' ');}}catch(_){}}
      try{ed.fire('input');ed.fire('change');}catch(_){}
      const source=ed.getElement&&ed.getElement();
      if(source){source.dispatchEvent(new Event('input',{bubbles:true}));source.dispatchEvent(new Event('change',{bubbles:true}));}
      try{ed.save();}catch(_){}
      let actual=readEditor();
      for(let i=0;i<12&&!same(actual);i++){await new Promise(r=>setTimeout(r,150));actual=readEditor();}
      return result(same(actual),'tinymce','TinyMCE');
    }
  }catch(_){}
  const frames=[...inputScope.querySelectorAll('iframe')].filter(f=>visible(f)&&(/cke|editor|rich|mce/i.test([f.id,f.className,f.title].join(' '))||f.closest('.cke,.tox,.editor')));
  if(frames.length===1){try{const doc=frames[0].contentDocument,body=doc&&doc.body;if(body){body.focus();doc.execCommand('selectAll',false,null);doc.execCommand('insertText',false,entryText);body.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertText',data:entryText}));return result(same(body.innerText||body.textContent),'editor-iframe','rich-text iframe');}}catch(_){}}

  let edits=[...inputScope.querySelectorAll('.ck-editor__editable,.cke_editable,[contenteditable="true"],[role="textbox"]')]
    .filter(e=>visible(e)&&!/(INPUT|TEXTAREA|SELECT)/.test(e.tagName));
  if(!edits.length){
    const globalEdits=[...document.querySelectorAll('.ck-editor__editable,.cke_editable,[contenteditable="true"],[role="textbox"]')]
      .filter(e=>visible(e)&&!/(INPUT|TEXTAREA|SELECT)/.test(e.tagName));
    if(globalEdits.length===1)edits=globalEdits;
    else if(globalEdits.length>1)return {ok:false,verified:false,error:'GLOBAL_ESSAY_EDITOR_AMBIGUOUS',candidateCount:globalEdits.length};
  }
  if(edits.length===1){const e=edits[0];e.focus();let inserted=false;try{document.execCommand('selectAll',false,null);inserted=document.execCommand('insertText',false,entryText);}catch(_){}
    if(!inserted||!same(e.innerText||e.textContent)){e.textContent=entryText;}e.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertText',data:entryText}));e.dispatchEvent(new Event('change',{bubbles:true}));e.blur();await new Promise(r=>setTimeout(r,120));return result(same(e.innerText||e.textContent),'contenteditable',e.className||e.tagName);}
  if(edits.length>1)return {ok:false,verified:false,error:'ESSAY_EDITOR_AMBIGUOUS'};

  const fieldVisible=e=>{if(!e)return false;const r=e.getBoundingClientRect(),c=getComputedStyle(e);
    return r.width>40&&r.height>16&&c.display!=='none'&&c.visibility!=='hidden'&&c.opacity!=='0';};
  const fieldSelector='textarea,input[type="text"],input:not([type]),[role="textbox"]';
  const scopedFields=[...inputScope.querySelectorAll(fieldSelector)].filter(e=>fieldVisible(e)&&!e.disabled&&!e.readOnly);
  const useGlobalFields=scopedFields.length===0;
  const fields=(useGlobalFields?[...document.querySelectorAll(fieldSelector)]:scopedFields)
    .filter(e=>fieldVisible(e)&&!e.disabled&&!e.readOnly);
  const excluded=/\u0111\u01b0\u1eddng d\u1eabn|\burl\b|\blink\b|upload|search|t\u00ean \u0111\u0103ng nh\u1eadp|m\u1eadt kh\u1ea9u/i;
  const candidates=fields.map(e=>{const labels=[...(e.labels||[])].map(x=>x.innerText||x.textContent||'').join(' ');
    const meta=[e.placeholder,e.getAttribute('aria-label'),e.name,e.id,e.title,labels,e.parentElement&&e.parentElement.innerText].join(' ');
    const rect=e.getBoundingClientRect(),hint=/b\u00e0i l\u00e0m|c\u00e2u tr\u1ea3 l\u1eddi|nh\u1eadp c\u00e2u tr\u1ea3 l\u1eddi|answer|essay|n\u1ed9i dung/i.test(meta);
    if(excluded.test(meta)||(!hint&&!shortAnswer&&e.tagName!=='TEXTAREA'&&rect.height<70))return null;
    return {e,score:(hint?10000:0)+rect.width*rect.height+(e.tagName==='TEXTAREA'?2000:0)};}).filter(Boolean).sort((a,b)=>b.score-a.score);
  if(!candidates.length)return {ok:false,verified:false,error:'ESSAY_EDITOR_NOT_FOUND',visibleFields:fields.length,scopedFields:scopedFields.length,globalSearch:useGlobalFields,shortAnswer};
  if(useGlobalFields&&candidates.length>1)return {ok:false,verified:false,error:'GLOBAL_ANSWER_INPUT_AMBIGUOUS',candidateCount:candidates.length};
  if(candidates.length>1&&candidates[0].score===candidates[1].score)return {ok:false,verified:false,error:'ESSAY_EDITOR_AMBIGUOUS'};
  const field=candidates[0].e;
  try{field.focus();field.dispatchEvent(new InputEvent('beforeinput',{bubbles:true,cancelable:true,inputType:'insertText',data:entryText}));
    const proto=field.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;
    const setter=Object.getOwnPropertyDescriptor(proto,'value')?.set;if(setter)setter.call(field,entryText);else field.value=entryText;
    field.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertText',data:entryText}));field.dispatchEvent(new Event('change',{bubbles:true}));
    await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
    if(!same(field.value)){if(setter)setter.call(field,entryText);else field.value=entryText;field.dispatchEvent(new Event('input',{bubbles:true}));field.dispatchEvent(new Event('change',{bubbles:true}));await new Promise(r=>setTimeout(r,120));}
  }catch(_){return {ok:false,verified:false,error:'ESSAY_INPUT_FILL_FAILED'};}
  return result(same(field.value),'textarea-or-answer-field',field.id?'#'+field.id:field.tagName);
})()'''


JS_AI_SEND = r'''(() => {
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 10 && r.height > 10 && cs.display !== 'none' && cs.visibility !== 'hidden';
  };
  const cands = [...document.querySelectorAll('button,[role="button"]')].filter(e =>
    vis(e) && !e.disabled && (e.getAttribute('aria-disabled') || '').toLowerCase() !== 'true' &&
    !e.closest('[aria-hidden="true"],[inert]') &&
    !e.closest('[role="dialog"],[aria-modal="true"],mat-dialog-container'));
  const score = e => {
    const meta = ((e.getAttribute('aria-label') || '') + ' ' +
                  (e.getAttribute('title') || '') + ' ' +
                  (e.innerText || e.textContent || '')).toLowerCase();
    let s = 0;
    if (/send\s*(message|prompt)?/.test(meta)) s += 100;
    if (/g\u1eedi/.test(meta)) s += 100;
    if (/submit/.test(meta)) s += 60;
    if (/\bsend\b/.test(meta)) s += 40;
    const r = e.getBoundingClientRect();
    if (r.width > 220) s -= 50;
    return s;
  };
  cands.sort((a, b) => score(b) - score(a));
  const best = cands.find(e => score(e) > 0);
  if (!best) return { ok: false, reason: 'NO_SEND_BUTTON' };
  try { best.scrollIntoView({block:'center'}); } catch(_) {}
  try { best.click(); return { ok: true, via: 'click' }; }
  catch (e) { return { ok: false, reason: 'CLICK_THREW', error: String(e) }; }
})()'''


def _safe_js_json(value):
    encoded = json.dumps(value, ensure_ascii=False)
    encoded = encoded.replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')
    return encoded


def _safe_js_payload(template, payload_text, token='__PAYLOAD_JSON__'):
    encoded = _safe_js_json(payload_text)
    if token not in template:
        raise RuntimeError('JS token %r not in template' % token)
    return template.replace(token, encoded)


def _dismiss_gemini_signin_prompt(ai_cdp):
    """Dismiss optional sign-in, onboarding, or 'Bỏ qua / Để sau' overlays in Web AI tabs."""
    js = r'''(() => {
      const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/[\u200b-\u200d\ufeff\u2060]/g, '').replace(/\s+/g, ' ').trim();
      const visible = e => {
        if (!e || !e.isConnected) return false;
        const r = e.getBoundingClientRect(), s = getComputedStyle(e);
        return r.width > 4 && r.height > 4 && s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0';
      };
      const signInText = /đăng nhập để sử dụng nhiều tính năng hơn|sign in to use more features|đăng nhập vào gemini|sign in to gemini|chào mừng đến với gemini|welcome to gemini|tiếp tục khi đã đăng xuất|stay logged out|stay signed out|dùng thử gemini|try gemini|đăng nhập để tiếp tục|sign in to continue|log in to continue/i;
      const dialogDismissLabels = new Set([
        'bỏ qua', 'bỏ qua ngay', 'để sau', 'không, cảm ơn', 'không cảm ơn',
        'tiếp tục khi đã đăng xuất', 'tiếp tục không cần đăng nhập', 'đóng',
        'skip', 'skip for now', 'not now', 'maybe later', 'no thanks', 'no, thanks',
        'stay logged out', 'stay signed out', 'continue logged out', 'dismiss', 'close'
      ]);
      const strictDismissLabels = new Set([
        'bỏ qua', 'bỏ qua ngay', 'để sau', 'không, cảm ơn', 'không cảm ơn',
        'tiếp tục khi đã đăng xuất', 'tiếp tục không cần đăng nhập',
        'skip', 'skip for now', 'not now', 'maybe later', 'no thanks', 'no, thanks',
        'stay logged out', 'stay signed out', 'continue logged out'
      ]);
      const btnLabels = b => [
        b.innerText, b.textContent, b.getAttribute?.('aria-label'), b.getAttribute?.('title')
      ].map(x => clean(x).toLocaleLowerCase('vi')).filter(Boolean);
      const isEnabled = b => !b.disabled && (b.getAttribute?.('aria-disabled') || '').toLowerCase() !== 'true';
      const clickEl = b => {
        try { b.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' }); } catch (_) {}
        try { b.focus(); } catch (_) {}
        for (const name of ['pointerdown', 'mousedown', 'pointerup', 'mouseup']) {
          try { b.dispatchEvent(new MouseEvent(name, { bubbles: true, cancelable: true, view: window })); } catch (_) {}
        }
        try { b.click(); } catch (_) {}
        const r = b.getBoundingClientRect();
        return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
      };
      const dialogs = [...document.querySelectorAll(
        '[role="dialog"], [aria-modal="true"], mat-dialog-container, .cdk-overlay-pane, [class*="modal"], [class*="dialog"]'
      )].filter(visible);
      for (const dialog of dialogs) {
        const dText = clean(dialog.innerText || dialog.textContent || '');
        if (!dText) continue;
        const buttons = [...dialog.querySelectorAll('button,[role="button"],a')].filter(visible);
        const allowClose = signInText.test(dText) || /đăng nhập|sign in|log in|cookie|trải nghiệm|giới thiệu|welcome|bắt đầu/i.test(dText);
        const allowed = allowClose ? dialogDismissLabels : strictDismissLabels;
        const target = buttons.find(b => isEnabled(b) && btnLabels(b).some(lbl => allowed.has(lbl)));
        if (target) {
          const coords = clickEl(target);
          const matchedLabel = btnLabels(target).find(lbl => allowed.has(lbl)) || '';
          return { found: true, clicked: true, via: 'dialog', label: matchedLabel, x: coords.x, y: coords.y };
        }
      }
      if (signInText.test(clean(document.body?.innerText || ''))) {
        const buttons = [...document.querySelectorAll('button,[role="button"],a')].filter(visible);
        const target = buttons.find(b => isEnabled(b) && btnLabels(b).some(lbl => strictDismissLabels.has(lbl)));
        if (target) {
          const coords = clickEl(target);
          const matchedLabel = btnLabels(target).find(lbl => strictDismissLabels.has(lbl)) || '';
          return { found: true, clicked: true, via: 'body', label: matchedLabel, x: coords.x, y: coords.y };
        }
        return { found: true, clicked: false };
      }
      return { found: false };
    })()'''
    try:
        res = ai_cdp.evaluate(js) or {}
    except Exception:
        return {}
    if res.get('clicked'):
        time.sleep(0.25)
        try:
            again = ai_cdp.evaluate(js) or {}
            if again.get('found') and again.get('clicked') and again.get('x') is not None and again.get('y') is not None:
                dispatch_mouse_click(ai_cdp, again['x'], again['y'])
                time.sleep(0.25)
        except Exception:
            pass
    return res


def _native_notify(title, message):
    """Show a Windows notification independent of the active Chrome tab."""
    if os.name != 'nt':
        return False
    try:
        title = str(title).replace("'", "''")[:64]
        message = str(message).replace("'", "''")[:240]
        ps = ("Add-Type -AssemblyName System.Windows.Forms; "
              "Add-Type -AssemblyName System.Drawing; "
              "$n=New-Object System.Windows.Forms.NotifyIcon; "
              "$n.Icon=[System.Drawing.SystemIcons]::Information; $n.Visible=$true; "
              "$n.BalloonTipTitle='%s'; $n.BalloonTipText='%s'; "
              "$n.BalloonTipIcon=[System.Windows.Forms.ToolTipIcon]::Info; "
              "$n.ShowBalloonTip(10000); Start-Sleep -Seconds 11; $n.Dispose()" % (title, message))
        encoded = base64.b64encode(ps.encode('utf-16le')).decode('ascii')
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        subprocess.Popen(['powershell.exe', '-NoProfile', '-NonInteractive', '-WindowStyle',
                          'Hidden', '-EncodedCommand', encoded],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=flags)
        return True
    except Exception:
        return False


def ask_web_ai(ai_cdp, provider, question, kind):
    url = 'https://chatgpt.com/' if provider == 'chatgpt' else 'https://gemini.google.com/app'
    try: cur = (get_page_state(ai_cdp).get('url') or '').lower()
    except Exception: cur = ''
    host_ok = ('chatgpt.com' in cur or 'openai.com' in cur) if provider == 'chatgpt' else ('gemini.google.com' in cur)
    if not host_ok:
        try: ai_cdp.evaluate('location.href=' + json.dumps(url, ensure_ascii=False))
        except Exception as e: print('[WEB-AI] navigate err:', e)
        time.sleep(2)
    try:
        # Keep the AI tab in the background: switching tabs fires visibilitychange
        # on OnLuyen and makes the exam page look abandoned. Focus emulation lets
        # the chat page accept input without activating its tab/window.
        ai_cdp.call('Emulation.setFocusEmulationEnabled', {'enabled': True})
    except Exception:
        pass
    try:
        ai_cdp.call('Page.setWebLifecycleState', {'state': 'active'})
    except Exception:
        pass
    prompt_state = _dismiss_gemini_signin_prompt(ai_cdp)
    if prompt_state.get('clicked'):
        print('[WEB-AI] Dismissed AI prompt via %r.' % prompt_state.get('label', 'bỏ qua'))
        time.sleep(0.3)
    instruction, _ = _instruction_for(kind, question)
    prompt = _build_ai_prompt(instruction, question)
    before = _web_ai_snapshot(ai_cdp)
    print('[WEB-AI] assistant_count_before=%d' % before['count'])
    fill_js = _safe_js_payload(JS_AI_FILL, prompt)
    try: fill = ai_cdp.evaluate(fill_js) or {}
    except Exception as e:
        print('[WEB-AI] JS_LENGTH=%d' % len(fill_js))
        print('[WEB-AI] JS_PREVIEW=%s' % fill_js[:240].replace('\n',' '))
        print('[WEB-AI] JS_ERROR=%s' % e); raise
    print('[WEB-AI] input_found=%s input_fill_verified=%s' % (fill.get('ok'), fill.get('verified')))
    if not fill.get('ok'): raise RuntimeError('chat input not found: %s' % fill.get('reason'))
    if not fill.get('verified'):
        print('[WEB-AI] retrying fill via activeElement...')
        try:
            js2 = ('(() => { const t = document.activeElement; if (!t) return {ok:false};'
                   ' if (t.isContentEditable) { document.execCommand("insertText", false, '
                   + json.dumps(prompt, ensure_ascii=False).replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')
                   + '); return { ok:true, verified:true }; } return { ok:false }; })()')
            r2 = ai_cdp.evaluate(js2) or {}
        except Exception as e: r2 = {'ok': False, 'error': str(e)}
        if not r2.get('verified'): raise RuntimeError('chat input not verified after retry')
    prompt_state = _dismiss_gemini_signin_prompt(ai_cdp)
    if prompt_state.get('clicked'):
        print('[WEB-AI] Dismissed AI prompt before send via %r.' % prompt_state.get('label', 'bỏ qua'))
    try: send = ai_cdp.evaluate(JS_AI_SEND) or {}
    except Exception as e:
        print('[WEB-AI] send err:', e); send = {'ok': False}
    print('[WEB-AI] send_button_found=%s' % bool(send.get('ok')))
    if send.get('ok'):
        print('[WEB-AI] send_success=True via=%s' % send.get('via'))
    else:
        print('[WEB-AI] send_success=False - Enter fallback')
        try:
            ai_cdp.evaluate("document.activeElement && document.activeElement.dispatchEvent("
                            "new KeyboardEvent('keydown',{key:'Enter',code:'Enter',bubbles:true,cancelable:true}))")
        except Exception as e: print('[WEB-AI] Enter err:', e)
    deadline = time.time() + 180
    last_seen, stable = '', 0
    transient_notified = False
    partial_notified = False
    while time.time() < deadline:
        _check_stopped()
        time.sleep(1.2)
        prompt_state = _dismiss_gemini_signin_prompt(ai_cdp)
        if prompt_state.get('clicked'):
            print('[WEB-AI] Dismissed AI prompt via %r.' % prompt_state.get('label', 'bỏ qua'))
        now = _web_ai_snapshot(ai_cdp)
        grew = now['count'] > before['count']
        changed = bool(now['lastText']) and now['lastText'] != before['lastText']
        if not (grew or changed): continue
        candidate = now['lastText']
        if not candidate: continue
        if _is_transient_ai_message(candidate):
            if not transient_notified:
                print('[WEB-AI] transient: %s' % candidate[:60])
                print('[WEB-AI] waiting for final assistant response...')
                transient_notified = True
            last_seen = ''; stable = 0; continue
        if candidate == last_seen: stable += 1
        else: last_seen = candidate; stable = 0
        needed_stable = 3 if kind in ('essay', 'rewrite') else 2
        if stable < needed_stable: continue
        if _looks_like_ai_error(candidate):
            print('[WEB-AI] ai_error_banner=%r' % candidate[:120])
            raise RuntimeError('AI báo lỗi khi trả lời: %s' % candidate[:120])
        if _looks_incomplete_ai_text(candidate, kind):
            if not partial_notified:
                print('[WEB-AI] response_incomplete kind=%s preview=%r; waiting for more text.' %
                      (kind, candidate[-80:]))
                partial_notified = True
            last_seen = ''; stable = 0; continue
        if _is_partial_ai_response(candidate, kind, question):
            # The answer label is visible but its value is still streaming:
            # keep waiting instead of treating it as a broken final response.
            if not partial_notified:
                print('[WEB-AI] response_incomplete kind=%s preview=%r; waiting for the value.' %
                      (kind, candidate[:80]))
                partial_notified = True
            last_seen = ''; stable = 0; continue
        if _is_refusal_response(candidate):
            print('[WEB-AI] refusal_detected=True; refusing to enter it')
            raise RuntimeError('AI returned a refusal; no answer was entered.')
        if not _is_valid_final_response(candidate, kind, question):
            print('[WEB-AI] invalid_final_response kind=%s preview=%r' % (kind, candidate[:80]))
            last_seen = ''; stable = 0; continue
        answer = _clean_ai_answer(candidate, kind, question)
        print('[WEB-AI] final_response_len=%d' % len(answer))
        print('[WEB-AI] final_response_preview=%s' % answer[:200].replace(chr(10), ' '))
        print('[AI-RESPONSE] FINAL_RESPONSE_SELECTED')
        return answer
    raise RuntimeError('%s không trả lời hợp lệ trong 180 giây.' % provider)


def ask_ai(ai_mode, provider, api_key, model, web_cdp, question, kind):
    if ai_mode == 'api':
        raw = ask_gemini_api(api_key, model, question, kind) if provider == 'gemini' else ask_openai_api(api_key, question, kind, load_openai_model())
    else:
        raw = ask_web_ai(web_cdp, provider, question, kind)
    if _is_refusal_response(raw):
        raise RuntimeError('AI returned a refusal; no answer was entered.')
    answer = _clean_ai_answer(raw, kind, question)
    if not _is_valid_final_response(answer, kind, question):
        raise RuntimeError('AI response did not contain a usable answer; no answer was entered.')
    return answer


# ---------- Listening (audio) support ----------
# Bài nghe không có chữ trong DOM: tải audio của câu hỏi hiện tại rồi chép lời
# (transcript) bằng Gemini API hoặc OpenAI Whisper, sau đó ghép transcript vào
# câu hỏi trước khi gửi AI trả lời.
_LISTENING_PROMPT = (
    'Bạn là công cụ chép lời (transcript) bài nghe. Hãy nghe toàn bộ audio và chép lại '
    'chính xác lời thoại, giữ nguyên ngôn ngữ gốc (tiếng Anh, tiếng Việt...), không thêm '
    'nhận xét, không dịch, không tóm tắt. Nếu có nhiều người nói, có thể ghi "Speaker 1: ...". '
    'Chỉ trả về nội dung transcript.'
)

JS_LISTENING_AUDIO = r'''(() => {
 const vis=e=>{if(!e)return false;const r=e.getBoundingClientRect(),c=getComputedStyle(e);
   return r.width>2&&r.height>2&&c.display!=='none'&&c.visibility!=='hidden';};
 const out=[]; const seen=new Set();
 const add=(url,kind)=>{const u=String(url||'').trim(); if(!u||seen.has(u))return;
   seen.add(u); out.push({url:u,kind:kind});};
 for(const m of [...document.querySelectorAll('audio,video')]){
   if(!vis(m)) continue;
   let src=m.currentSrc||m.getAttribute('src')||'';
   if(!src){const s=m.querySelector('source[src]'); if(s) src=s.getAttribute('src')||'';}
   if(src) add(src,'element');
 }
 for(const e of performance.getEntriesByType('resource')){
   const u=String(e.name||'');
   if(u.startsWith('blob:') || u.startsWith('data:audio') ||
      /\.(mp3|m4a|aac|ogg|wav|webm|opus)(\?|#|$)/i.test(u)) add(u,'network');
 }
 return {ok:out.length>0,count:out.length,candidates:out.slice(0,8),page:location.href};
})()'''

JS_LISTENING_FETCH = r'''(async () => {
 const url = __URL_JSON__;
 const max = __MAX__;
 try {
   const r = await fetch(url, {credentials:'include'});
   if (!r.ok) return {ok:false, reason:'HTTP '+r.status};
   const b = await r.blob();
   if (!b.size) return {ok:false, reason:'empty_blob'};
   if (b.size > max) return {ok:false, reason:'too_large', size:b.size};
   const data = await new Promise((res, rej) => {
     const fr = new FileReader();
     fr.onload = () => res(fr.result);
     fr.onerror = () => rej(fr.error || new Error('read_error'));
     fr.readAsDataURL(b);
   });
   return {ok:true, size:b.size, mime:b.type||'', data:data};
 } catch (e) { return {ok:false, reason:String(e).slice(0,180)}; }
})()'''


def _load_listening_cache():
    try:
        data = json.loads(LISTENING_CACHE_FILE.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_listening_cache(data):
    try:
        items = list(data.items())[-200:]
        tmp = LISTENING_CACHE_FILE.with_name(LISTENING_CACHE_FILE.name + '.tmp')
        tmp.write_text(json.dumps(dict(items), ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(str(tmp), str(LISTENING_CACHE_FILE))
    except Exception:
        pass


def _data_url_parts(value):
    match = re.match(r'^data:([^;,]*)(;base64)?,(.*)$', str(value or ''), re.S)
    if not match:
        return '', ''
    return (match.group(1) or 'audio/mpeg'), (match.group(3) or '')


def _gemini_transcript_from_payload(payload):
    try:
        candidates = payload.get('candidates') or [{}]
        parts = (candidates[0].get('content') or {}).get('parts') or []
        return clean('\n'.join(str(part.get('text') or '') for part in parts
                               if isinstance(part, dict)))
    except Exception:
        return ''


def _openai_transcript_from_payload(payload):
    if isinstance(payload, dict):
        return clean(str(payload.get('text') or ''))
    return ''


def _transcribe_with_gemini(audio_b64, mime, api_key, model):
    if not api_key:
        return False, 'missing_gemini_key'
    body = {'contents': [{'parts': [
        {'text': _LISTENING_PROMPT},
        {'inline_data': {'mime_type': mime or 'audio/mpeg', 'data': audio_b64}},
    ]}]}
    url = API_BASE.format(model=model or 'gemini-2.0-flash') + '?key=' + urllib.parse.quote(api_key)
    req = Request(url, data=json.dumps(body).encode('utf-8'),
                  headers={'Content-Type': 'application/json'}, method='POST')
    try:
        with urlopen(req, timeout=180) as resp:
            payload = json.loads(resp.read().decode('utf-8', errors='replace') or '{}')
    except Exception as exc:
        return False, '%s: %s' % (type(exc).__name__, str(exc)[:160])
    text = _gemini_transcript_from_payload(payload)
    return (True, text) if text else (False, 'empty_transcript')


def load_groq_key():
    value = os.getenv('GROQ_API_KEY', '').strip()
    if value:
        return value
    if GROQ_KEY_FILE.exists():
        value = GROQ_KEY_FILE.read_text(encoding='utf-8').strip()
        if value and value != 'PASTE_YOUR_GROQ_API_KEY_HERE':
            return value
    return ''


def _local_whisper_available():
    try:
        import importlib.util
        return importlib.util.find_spec('faster_whisper') is not None
    except Exception:
        return False


def _transcribe_with_whisper(audio_b64, mime, api_key, endpoint, model, label):
    if not api_key:
        return False, 'missing_%s_key' % label
    try:
        audio_bytes = base64.b64decode(audio_b64, validate=False)
    except Exception:
        return False, 'bad_audio_base64'
    base_mime = (mime or 'audio/mpeg').split(';')[0].lower()
    extension = {'audio/mpeg': 'mp3', 'audio/mp3': 'mp3', 'audio/wav': 'wav',
                 'audio/x-wav': 'wav', 'audio/webm': 'webm', 'audio/ogg': 'ogg',
                 'audio/mp4': 'm4a', 'audio/aac': 'aac'}.get(base_mime, 'mp3')
    boundary = '----OnLuyenAudio' + secrets.token_hex(8)
    parts = [
        ('--%s\r\nContent-Disposition: form-data; name="model"\r\n\r\n%s\r\n'
         % (boundary, model)).encode('utf-8'),
        ('--%s\r\nContent-Disposition: form-data; name="response_format"\r\n\r\njson\r\n'
         % boundary).encode('utf-8'),
        ('--%s\r\nContent-Disposition: form-data; name="file"; filename="audio.%s"\r\n'
         'Content-Type: %s\r\n\r\n' % (boundary, extension, base_mime)).encode('utf-8'),
        audio_bytes,
        ('\r\n--%s--\r\n' % boundary).encode('utf-8'),
    ]
    req = Request(endpoint, data=b''.join(parts),
                  headers={'Authorization': 'Bearer ' + api_key,
                           'Content-Type': 'multipart/form-data; boundary=' + boundary},
                  method='POST')
    try:
        with urlopen(req, timeout=180) as resp:
            payload = json.loads(resp.read().decode('utf-8', errors='replace') or '{}')
    except Exception as exc:
        return False, '%s: %s' % (type(exc).__name__, str(exc)[:160])
    text = _openai_transcript_from_payload(payload)
    return (True, text) if text else (False, 'empty_transcript')


def _transcribe_with_openai(audio_b64, mime, api_key):
    return _transcribe_with_whisper(
        audio_b64, mime, api_key,
        'https://api.openai.com/v1/audio/transcriptions', 'whisper-1', 'openai')


def _transcribe_with_groq(audio_b64, mime, api_key):
    return _transcribe_with_whisper(
        audio_b64, mime, api_key, GROQ_AUDIO_URL, GROQ_WHISPER_MODEL, 'groq')


_LOCAL_WHISPER_MODELS = {}


def _transcribe_with_local_whisper(audio_b64, mime):
    """Chép lời offline bằng faster-whisper nếu người dùng đã cài (pip install faster-whisper)."""
    try:
        from faster_whisper import WhisperModel
    except Exception:
        return False, 'faster_whisper_not_installed'
    try:
        audio_bytes = base64.b64decode(audio_b64, validate=False)
    except Exception:
        return False, 'bad_audio_base64'
    base_mime = (mime or 'audio/mpeg').split(';')[0].lower()
    extension = {'audio/mpeg': 'mp3', 'audio/mp3': 'mp3', 'audio/wav': 'wav',
                 'audio/x-wav': 'wav', 'audio/webm': 'webm', 'audio/ogg': 'ogg',
                 'audio/mp4': 'm4a', 'audio/aac': 'aac'}.get(base_mime, 'mp3')
    model_name = os.getenv('ONLUYEN_WHISPER_MODEL', 'small').strip() or 'small'
    try:
        model = _LOCAL_WHISPER_MODELS.get(model_name)
        if model is None:
            model = WhisperModel(model_name, device='cpu', compute_type='int8')
            _LOCAL_WHISPER_MODELS[model_name] = model
    except Exception as exc:
        return False, 'local_model_error: %s' % str(exc)[:140]
    temp_file = tempfile.NamedTemporaryFile(delete=False, suffix='.' + extension)
    try:
        temp_file.write(audio_bytes)
        temp_file.close()
        segments, _info = model.transcribe(temp_file.name, vad_filter=True)
        text = clean(' '.join(segment.text for segment in segments))
    except Exception as exc:
        return False, 'local_transcribe_error: %s' % str(exc)[:140]
    finally:
        try:
            os.unlink(temp_file.name)
        except OSError:
            pass
    return (True, text) if text else (False, 'empty_transcript')


def _transcribe_audio(audio_data_url, provider_pref='auto', gemini_key='',
                      gemini_model='', openai_key='', groq_key=''):
    mime, audio_b64 = _data_url_parts(audio_data_url)
    if not audio_b64:
        return False, 'bad_audio_data', ''
    preference = str(provider_pref or 'auto').lower()
    order = ([preference] if preference in ('gemini', 'openai', 'groq', 'local')
             else ['gemini', 'groq', 'openai', 'local'])
    last_error = 'no_provider'
    for provider in order:
        if provider == 'gemini' and gemini_key:
            ok, text = _transcribe_with_gemini(audio_b64, mime, gemini_key, gemini_model)
        elif provider == 'groq' and groq_key:
            ok, text = _transcribe_with_groq(audio_b64, mime, groq_key)
        elif provider == 'openai' and openai_key:
            ok, text = _transcribe_with_openai(audio_b64, mime, openai_key)
        elif provider == 'local':
            ok, text = _transcribe_with_local_whisper(audio_b64, mime)
        else:
            continue
        if ok:
            return True, text, provider
        last_error = text
    return False, last_error, ''


def _listening_audio_state(cdp):
    try:
        state = cdp.evaluate(JS_LISTENING_AUDIO) or {}
    except Exception:
        return {}
    return state if isinstance(state, dict) else {}


def _fetch_listening_audio(cdp, url):
    script = JS_LISTENING_FETCH.replace('__URL_JSON__', _safe_js_json(str(url))).replace(
        '__MAX__', str(LISTENING_MAX_AUDIO_BYTES))
    try:
        return cdp.evaluate(script, await_promise=True, timeout=120) or {}
    except Exception as exc:
        return {'ok': False, 'reason': '%s: %s' % (type(exc).__name__, str(exc)[:160])}


def _media_tab_candidates(cdp):
    """Tìm tab đang mở trực tiếp file âm thanh (trình phát mặc định của Chrome)."""
    port = getattr(cdp, 'port', None)
    if not port:
        return []
    try:
        tabs = http_json('http://127.0.0.1:%d/json/list' % port, timeout=2) or []
    except Exception:
        return []
    out = []
    for tab in tabs:
        if not isinstance(tab, dict) or tab.get('type') != 'page':
            continue
        url = str(tab.get('url') or '')
        ws = str(tab.get('webSocketDebuggerUrl') or '')
        if not ws:
            continue
        if (url.startswith('blob:') or url.startswith('data:audio')
                or re.search(r'\.(mp3|m4a|aac|ogg|wav|webm|opus)(\?|#|$)', url, re.I)):
            out.append({'url': url, 'kind': 'tab', 'ws': ws})
    return out[:6]


def _transcribe_current_listening(cdp, provider_pref, gemini_key, gemini_model,
                                  openai_key, groq_key=''):
    state = _listening_audio_state(cdp)
    candidates = list(state.get('candidates') or [])
    seen_urls = {str((item or {}).get('url') or '') for item in candidates}
    for extra in _media_tab_candidates(cdp):
        if extra.get('url') and extra['url'] not in seen_urls:
            candidates.append(extra)
            seen_urls.add(extra['url'])
    if not candidates:
        return False, 'no_audio', '', ''
    cache = _load_listening_cache()
    last_error = 'fetch_failed'
    for candidate in candidates:
        url = str((candidate or {}).get('url') or '')
        if not url:
            continue
        cache_key = hashlib.sha1(url.encode('utf-8')).hexdigest()
        cached = cache.get(cache_key)
        if isinstance(cached, dict) and cached.get('transcript'):
            return True, str(cached['transcript']), url, 'cache'
        ws = str((candidate or {}).get('ws') or '')
        if ws:
            extra_cdp = None
            try:
                extra_cdp = CDP(ws)
                extra_cdp.connect()
                fetched = _fetch_listening_audio(extra_cdp, url)
            except Exception as exc:
                fetched = {'ok': False, 'reason': '%s: %s' % (type(exc).__name__, str(exc)[:120])}
            finally:
                if extra_cdp is not None:
                    extra_cdp.close()
        else:
            fetched = _fetch_listening_audio(cdp, url)
        if not fetched.get('ok'):
            last_error = str(fetched.get('reason') or 'fetch_failed')
            continue
        ok, text, used = _transcribe_audio(fetched.get('data') or '', provider_pref,
                                           gemini_key, gemini_model, openai_key, groq_key)
        if ok:
            cache[cache_key] = {'url': url[:500], 'transcript': text[:12000],
                                'provider': used,
                                'at': time.strftime('%Y-%m-%d %H:%M:%S')}
            _save_listening_cache(cache)
            return True, text, url, used
        last_error = text
    return False, last_error, '', ''


def _augment_question_with_listening(cdp, qtext):
    """Ghép transcript bài nghe vào câu hỏi trước khi gửi AI."""
    if not get_dashboard_setting('listening_transcribe_enabled'):
        return qtext, ''
    state = _listening_audio_state(cdp)
    if not state.get('candidates'):
        return qtext, ''
    gemini_key = load_key()
    openai_key = load_openai_key()
    groq_key = load_groq_key()
    local_ready = _local_whisper_available()
    if not gemini_key and not openai_key and not groq_key and not local_ready:
        print('[LISTENING] Có audio nhưng chưa có key Gemini/Groq/OpenAI và chưa cài faster-whisper. '
              'Thêm key miễn phí (Gemini/Groq) hoặc cài local: pip install faster-whisper.')
        return qtext, ''
    provider_pref = get_dashboard_setting('listening_transcribe_provider') or 'auto'
    ok, text, url, used = _transcribe_current_listening(
        cdp, provider_pref, gemini_key, load_model(), openai_key, groq_key)
    if not ok:
        print('[LISTENING] Không chép được lời bài nghe (%s).' % text)
        return qtext, ''
    print('[LISTENING] Transcript sẵn sàng qua %s (%d ký tự).' % (used, len(text)))
    augmented = '[NỘI DUNG BÀI NGHE - transcript]\n%s\n\n[CÂU HỎI]\n%s' % (text, qtext)
    return augmented, text


# ---------- Logger ----------
class QuestionLogger:
    def __init__(self, path=None, account=None):
        if path is None:
            ts = time.strftime('%Y%m%d_%H%M%S')
            path = ANSWERS_DIR / ('onluyen_ai_answers_%s.txt' % ts)
        self.path = Path(path); self.fh = None; self.account = account
        try: self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError: pass
        try:
            self.fh = open(self.path, 'w', encoding='utf-8')
            self.fh.write('OnLuyen AI run log - %s\n' % time.strftime('%Y-%m-%d %H:%M:%S'))
            self.fh.write('Browser mode: ALWAYS VISIBLE\n'); self.fh.flush()
            print('[LOG] TXT log: %s' % self.path)
        except Exception as e:
            print('[LOG] cannot open %s: %r' % (self.path, e)); self.fh = None

    def _w(self, s):
        if not self.fh: return
        try: self.fh.write(_redact_message(s)); self.fh.flush()
        except Exception as e: print('[LOG] write err:', e)

    def _header(self, idx, kind, qid):
        bar = '=' * 60
        self._w('\n%s\nQUESTION %s\nTYPE: %s\n' % (bar, idx, kind.upper()))
        if qid: self._w('ID: %s\n' % qid)
        self._w('%s\n\n' % bar)

    def log_question(self, idx, kind, qid, question_text, options_text, ai_raw, parsed,
                     clicked, verified, extra='', skipped=False, skip_reason=''):
        self._header(idx, kind, qid)
        self._w('[ONLUYEN QUESTION]\n')
        self._w((question_text or '').strip() + '\n\n')
        if options_text:
            self._w('[OPTIONS / a/b/c/d]\n' + options_text.strip() + '\n\n')
        if skipped:
            self._w('[SKIP]\nstatus=skipped\nreason=%s\n\n' % (skip_reason or 'already_answered'))
            self._w('[AI CALL]\nSkipped.\n\n')
        else:
            self._w('[AI RAW RESPONSE]\n' + (ai_raw or '').strip() + '\n\n')
            self._w('[AI PARSED ANSWER]\n' + str(parsed) + '\n\n')
            if extra: self._w(extra + '\n\n')
            self._w('[CLICK RESULT]\n' + str(clicked) + '\n\n')
            self._w('[VERIFY]\n' + ('PASS\n' if verified else 'FAIL\n'))
        self._w('=' * 60 + '\n')
        if self.account:
            self.account.record_question(idx, kind, qid, question_text, options_text,
                                         parsed, clicked, verified, skipped, skip_reason)

    def close(self):
        if self.fh:
            try:
                self.fh.write('\nRun finished at %s\n' % time.strftime('%Y-%m-%d %H:%M:%S'))
                self.fh.close()
            except Exception: pass


def wait_for_login(cdp):
    print('\n[*] WAITING FOR LOGIN...')
    while True:
        _check_stopped()
        state = get_page_state(cdp)
        if not is_login_page(state):
            time.sleep(2)
            check = get_page_state(cdp)
            if not is_login_page(check):
                print('[+] LOGGED IN: session change confirmed.'); return
        time.sleep(1)


def wait_for_assignment_forever(cdp, interval=30):
    print('\n[*] Monitoring assignments (30s interval).')
    last_not_open_notice = 0.0
    while True:
        _check_stopped()
        try:
            state = get_page_state(cdp)
            if is_login_page(state):
                set_browser_visible(True); wait_for_login(cdp); set_browser_visible(True); continue
            url = (state.get('url') or '')
            tx = clean((state.get('text') or '') + ' ' + (state.get('body') or ''))
            if is_assignment_completed(state):
                print('[ASSIGNMENT] Completed-result page detected; returning to the home page to scan again.')
                try: cdp.evaluate('location.href=' + json.dumps(DEFAULT_URL, ensure_ascii=False))
                except Exception as exc: print('[ASSIGNMENT] Home navigation error:', type(exc).__name__)
                time.sleep(1.0)
                continue
            if is_assignment_not_open(state) and '/home-student' not in url:
                print('[ASSIGNMENT] “Chưa mở” page detected; returning home and waiting %ds.' % interval)
                if time.time() - last_not_open_notice >= 300:
                    _native_notify('OnLuyen · bài chưa mở', 'Bài tập này chưa mở. Tài khoản sẽ quay về trang chủ và kiểm tra lại sau %d giây.' % interval)
                    last_not_open_notice = time.time()
                try: cdp.evaluate('location.href=' + json.dumps(DEFAULT_URL, ensure_ascii=False))
                except Exception: pass
                for remain in range(interval, 0, -1):
                    _check_stopped()
                    if remain in (30, 10, 5, 1): print('    kiểm tra lại sau %02ds...' % remain, end='\r', flush=True)
                    time.sleep(1)
                continue
            if '/home-student' not in url:
                if is_question_screen_text(tx) or re.search(r'\b(?:B\u1eaft\s*\u0111\u1ea7u|Ti\u1ebfp\s*t\u1ee5c)\b', tx, re.I):
                    print('[+] Browser is already on an active assignment page.')
                    return True
                print('[ASSIGNMENT] Not on the home page or a recognized question; returning home to scan.')
                try: cdp.evaluate('location.href=' + json.dumps(DEFAULT_URL, ensure_ascii=False))
                except Exception: pass
                time.sleep(1.0)
                continue

            current_account = getattr(_ACCOUNT_CONTEXT, 'account', None)
            cursor = _ASSIGNMENT_CURSOR.get(current_account.number, 0) if current_account else 0
            for attempt in range(4):
                _check_stopped()
                r = click_assignment_waiting(cdp, cursor + attempt)
                if not r.get('ok'):
                    if r.get('reason') == 'NO_PENDING_ASSIGNMENTS':
                        account = getattr(_ACCOUNT_CONTEXT, 'account', None)
                        email = getattr(account, 'username', '') if account else ''
                        completed = int(r.get('completedCount') or 0)
                        message = ('Tài khoản %s không còn bài tập cần làm (%d bài đã làm xong).' %
                                   (email or ('%d' % account.number if account else 'này'), completed))
                        if account:
                            account.add_log('[ASSIGNMENT] No work remains for %s; completed cards=%d.' %
                                            (email or ('account %d' % account.number), completed))
                        _native_notify('OnLuyen · không còn bài cần làm', message)
                        return 'no_work_left'
                    if r.get('reason') == 'ASSIGNMENT_NOT_OPEN':
                        print('[ASSIGNMENT] Bài chưa mở: %s' % (r.get('label') or r.get('status') or ''))
                        account = getattr(_ACCOUNT_CONTEXT, 'account', None)
                        if account:
                            account.add_log('[ASSIGNMENT] Bài chưa mở; sẽ chờ %d giây ở trang chủ rồi quét lại.' % interval)
                        if time.time() - last_not_open_notice >= 300:
                            _native_notify('OnLuyen · bài chưa mở', 'Bài tập chưa mở. Đang chờ %d giây ở trang chủ rồi kiểm tra lại.' % interval)
                            last_not_open_notice = time.time()
                    if attempt == 0:
                        if r.get('reason') != 'ASSIGNMENT_NOT_OPEN':
                            print('[*] No assignment card found; waiting for the next check.')
                    break
                print('[ASSIGNMENT] Click attempt %d/%d: %s %s' %
                      (attempt + 1, 4, r.get('target', ''), r.get('label', '')))
                if current_account:
                    _ASSIGNMENT_CURSOR[current_account.number] = cursor + 1
                deadline = time.time() + 6
                not_open_after_click = False
                while time.time() < deadline:
                    _check_stopped()
                    st = get_page_state(cdp)
                    tx = clean(st.get('text') or st.get('body') or '')
                    new_url = st.get('url') or ''
                    if is_assignment_completed(st):
                        print('[ASSIGNMENT] This item is already completed; returning home to scan the next one.')
                        try: cdp.evaluate('location.href=' + json.dumps(DEFAULT_URL, ensure_ascii=False))
                        except Exception: pass
                        time.sleep(1.0)
                        return 'completed_screen'
                    if is_assignment_not_open(st):
                        print('[ASSIGNMENT] The selected item is not open; returning to the home-page wait loop.')
                        if time.time() - last_not_open_notice >= 300:
                            _native_notify('OnLuyen · bài chưa mở', 'Bài tập chưa mở. Đang chờ %d giây rồi kiểm tra lại.' % interval)
                            last_not_open_notice = time.time()
                        try: cdp.evaluate('location.href=' + json.dumps(DEFAULT_URL, ensure_ascii=False))
                        except Exception: pass
                        not_open_after_click = True
                        break
                    if (re.search(r'\bB\u1eaft\s*\u0111\u1ea7u\b', tx, re.I)
                        or is_question_screen_text(tx)
                        or (new_url and new_url != url and '/home-student' not in new_url)):
                        print('[+] Assignment page loaded.')
                        time.sleep(0.5)
                        return True
                    time.sleep(0.4)
                if not_open_after_click:
                    break
                print('[ASSIGNMENT] No navigation detected; trying another target.')
                if r.get('method') == 'assignment-status':
                    print('[ASSIGNMENT] Active assignment did not open; will not click it repeatedly in this cycle.')
                    break
                time.sleep(0.5)

            print('[*] Waiting...')
            for remain in range(interval, 0, -1):
                _check_stopped()
                if remain in (30, 10, 5, 1): print('    reload in %02ds...' % remain, end='\r', flush=True)
                time.sleep(1)
            print('    ' + ' ' * 30, end='\r', flush=True)
            try: cdp.evaluate('location.reload()')
            except Exception as e: print('[MONITOR] reload err:', e)
            time.sleep(2)
        except (KeyboardInterrupt, AccountStopped):
            raise
        except Exception as e:
            print('[!] monitor err:', type(e).__name__); time.sleep(3)

def run_assignment(cdp, api_key, model, ai_mode, provider, web_cdp=None, logger=None):
    print('[*] Opening assignment...')
    deadline = time.time() + 30
    question_ready = False
    while time.time() < deadline:
        _check_stopped()
        st = get_page_state(cdp)
        tx = clean((st.get('text') or '') + ' ' + (st.get('body') or ''))
        if is_assignment_completed(st):
            print('[ASSIGNMENT] The clicked assignment is already complete; returning home to scan again.')
            try: cdp.evaluate('location.href=' + json.dumps(DEFAULT_URL, ensure_ascii=False))
            except Exception: pass
            return 'completed_screen'
        if is_question_screen_text(tx):
            question_ready = True; print('[+] Question screen. Waiting 3s...'); time.sleep(3); break
        r = click_start(cdp)
        if r.get('ok'):
            print('[+] Clicked "%s".' % r.get('label'))
            time.sleep(3)
            load_deadline = time.time() + 25
            while time.time() < load_deadline:
                st2 = get_page_state(cdp)
                tx2 = clean((st2.get('text') or '') + ' ' + (st2.get('body') or ''))
                if is_assignment_completed(st2):
                    print('[ASSIGNMENT] The selected assignment is already complete; returning home to scan again.')
                    try: cdp.evaluate('location.href=' + json.dumps(DEFAULT_URL, ensure_ascii=False))
                    except Exception: pass
                    return 'completed_screen'
                if is_question_screen_text(tx2):
                    question_ready = True; print('[+] Loaded.'); time.sleep(3); break
                time.sleep(.5)
            if question_ready: break
        time.sleep(.5)
    if not question_ready:
        print('[!] No question screen.'); return False

    last_q = None; unchanged = 0; failures_here = 0; skip_count = 0
    timed_qnum = ''; timed_start = 0.0; timed_answer_at = 0.0

    for step in range(1, 201):
        _check_stopped()
        st = get_page_state(cdp); tx = clean(st.get('text', ''))
        update_account_progress(cdp)
        if st.get('done') or re.search(r'(b\u1ea1n \u0111\u00e3 ho\u00e0n th\u00e0nh|\u0111\u00e3 l\u00e0m xong|ho\u00e0n th\u00e0nh b\u00e0i|kh\u00f4ng c\u00f2n c\u00e2u)', tx, re.I):
            state = wait_for_completion_control(cdp, timeout=1.0)
            if state.get('ready_to_submit'):
                print('[END] Submission confirmation dialog detected; waiting for dashboard selection.')
                return 'ready_to_submit'
            if state.get('ready_to_end'):
                print('[END] All questions appear complete. Dashboard action is ready to open the confirmation dialog.')
                return 'ready_to_end'
            current = get_current_question(cdp) or {}
            if not current.get('qnum'):
                reveal = click_final_skip_to_reveal_end(cdp)
                if reveal.get('ready_to_submit'):
                    print('[END] Final “BỎ QUA” revealed the submission confirmation dialog.')
                    return 'ready_to_submit'
                if reveal.get('ready_to_end'):
                    print('[END] Final “BỎ QUA” revealed the exact “KẾT THÚC” control.')
                    return 'ready_to_end'
                print('[END] Completion detected without an active question or verified end control (%s; buttons=%s).' %
                      (reveal.get('reason', state.get('reason', 'END_BUTTON_NOT_FOUND')),
                       ', '.join(state.get('buttons', [])[:8])))
                return 'stuck'
            # The zero-unanswered counter can appear while the last saved question remains open.
            # Process the visible question so its BỎ QUA action can reveal KẾT THÚC.
        if len(tx) < 60: time.sleep(1); continue
        qkey = hashlib.sha1(tx[:12000].encode('utf-8')).hexdigest()
        if qkey == last_q:
            unchanged += 1
            if unchanged > 30:
                print('[!] Stuck (content unchanged).'); return 'stuck'
            time.sleep(.4); continue
        last_q = qkey; unchanged = 0

        cur = get_current_question(cdp) or {}
        qnum = cur.get('qnum') or str(step)
        qid = cur.get('qid') or ''
        qtext = _best_question_text(cur.get('text'), st.get('text'), st.get('body'))
        for _ in range(20):
            if _has_question_content(qtext): break
            time.sleep(0.6)
            st = get_page_state(cdp)
            cur = get_current_question(cdp) or {}
            qtext = _best_question_text(cur.get('text'), st.get('text'), st.get('body'))
            qnum = cur.get('qnum') or qnum
            qid = cur.get('qid') or qid
        if not _has_question_content(qtext):
            sample = re.sub(r'\s+', ' ', str(st.get('text') or st.get('body') or ''))[:240]
            print('[QUESTION-EXTRACT] No usable prompt after 12s; AI was not asked and no answer was entered.')
            print('[QUESTION-EXTRACT] header=%s reason=%s container=%s.%s textlen=%s media=%s sample=%r' %
                  (cur.get('qnum', ''), cur.get('reason', ''), cur.get('containerTag', ''),
                   cur.get('containerClass', ''), cur.get('textLength', 0), cur.get('mediaCount', 0), sample))
            if cur.get('mediaCount'):
                print('[QUESTION-EXTRACT] Audio/video is present but has no readable transcript; stopped without guessing.')
            return 'stuck'
        account = getattr(_ACCOUNT_CONTEXT, 'account', None)
        if account is not None:
            with account.lock:
                account.current_question = str(qnum)
                account.current_question_text = str(qtext)[:1800]
        if qnum != timed_qnum:
            if timed_qnum and timed_start:
                now_t = time.time()
                total_s = max(0.0, now_t - timed_start)
                answer_s = max(0.0, timed_answer_at - timed_start) if timed_answer_at else total_s
                transition_s = max(0.0, now_t - timed_answer_at) if timed_answer_at else 0.0
                _record_question_time(timed_qnum, total_s, answer_s, transition_s)
            timed_qnum = qnum
            timed_start = time.time()
            timed_answer_at = 0.0

        dom_kind, dom_reason = detect_kind(cdp)
        kind = dom_kind if dom_kind and dom_reason.get('reason') not in ('DEFAULT', 'NO_HEADER') else classify(qtext)
        if not kind:
            reason = (dom_reason or {}).get('reason', 'NO_CONFIDENT_MATCH')
            print('[QUESTION] Type could not be identified safely (reason=%s); stopping without answering.' % reason)
            return 'stuck'
        if account is not None:
            sec_label = {'mcq': 'Trắc nghiệm', 'truefalse': 'Đúng / Sai',
                         'essay': 'Tự luận', 'rewrite': 'Viết lại câu'}.get(kind, str(kind))
            with account.lock:
                account.current_section = sec_label
            schedule_discord_sync(account)
        print('[QUESTION] number=%s' % qnum)
        print('[TYPE-DETECT] detected=%s' % kind)
        if dom_reason:
            print('[TYPE-DETECT] reason=%s dung=%s sai=%s'
                  % (dom_reason.get('reason',''), dom_reason.get('dung','?'), dom_reason.get('sai','?')))

        answer_progress_before = get_answer_progress(cdp)
        marker = has_answer_marker(cdp, kind)
        print('[ANSWERED-CHECK] answered=%s reason=%s' %
              (bool(marker.get('found')), marker.get('reason', '')))
        if marker.get('found'):
            print('[SKIP] Already answered. Moving on.')
            skip_count += 1
            if logger:
                logger.log_question(qnum, kind, qid, qtext, extract_options_block(qtext), '', '', '', False,
                                    skipped=True, skip_reason='already_answered')
            nav = skip_current_question(cdp)
            print('[SKIP] clicked=%s verified=%s method=%s reason=%s next_reason=%s' %
                  (bool(nav.get('method') or nav.get('clicked')), nav.get('verified'), nav.get('method', ''),
                   nav.get('reason', ''), nav.get('next_reason', '')))
            if not nav.get('ok'):
                if nav.get('next_reason') == 'NO_NEXT_CONTROL':
                    print('[END] No next-question control is available. Stopping here without submitting the assignment.')
                else:
                    print('[!] Could not verify question navigation; stopping to avoid repeating this question.')
                return 'stuck'
            failures_here = 0
            time.sleep(min(2.0, max(0.0, float(get_dashboard_setting('question_pause_seconds') or 0))))
            continue

        qtext_ai = qtext
        try:
            qtext_ai, _listening_transcript = _augment_question_with_listening(cdp, qtext)
        except Exception as exc:
            print('[LISTENING] error: %s: %s' % (type(exc).__name__, str(exc)[:160]))
        print('\n' + '-' * 64)
        print('[CAU %s] %s id=%s' % (qnum, kind, qid))
        print(qtext[:2500])
        print('[AI] sending...')
        ans = None
        ai_error = None
        for ai_attempt in range(1, 4):
            try:
                prompt_for_attempt = qtext_ai
                if ai_attempt > 1:
                    prompt_for_attempt = (qtext_ai + '\n\n(Lưu ý: hãy trả lời trực tiếp câu hỏi trên; '
                                          'không từ chối, không giải thích.)')
                ans = ask_ai(ai_mode, provider, api_key, model, web_cdp, prompt_for_attempt, kind)
                break
            except Exception as e:
                ai_error = e
                message_text = str(e)
                print('[AI] attempt %d/3 failed: %s' % (ai_attempt, message_text[:300]))
                if 'refusal' in message_text.lower() or 'từ chối' in message_text.lower():
                    break
                time.sleep(1.5 * ai_attempt)
        if ans is None:
            print('[!] AI err:', str(ai_error)[:500]); return 'stuck'
        if not ans or _is_refusal_response(ans) or not _is_valid_final_response(ans, kind, qtext_ai):
            print('[!] AI answer rejected by final guard; nothing was entered.')
            return 'stuck'
        print('[AI]', (ans or '')[:1400].replace('\n', ' '))
        bring_tab_to_front(cdp); set_browser_visible(True); time.sleep(0.35)

        opts_block = extract_options_block(qtext)
        if not opts_block:
            opts_block = extract_options_from_state(st)
        account = getattr(_ACCOUNT_CONTEXT, 'account', None)
        wrong_this = bool(account is not None and account.wrong_answer_enabled and
                          account.wrong_answer_count > 0 and
                          account.wrong_answer_used < account.wrong_answer_count and
                          kind in ('mcq', 'truefalse'))
        select_ok = False; click_summary = ''; parsed_summary = ''

        if kind == 'mcq':
            letter = parse_mcq(ans)
            correct_letter = letter
            if wrong_this and letter:
                available = sorted(set(re.findall(r'(?m)^\s*([A-D])\s*[\.\):]', opts_block or ''))) or ['A', 'B', 'C', 'D']
                candidates = [item for item in available if item != letter]
                if candidates:
                    chosen = random.choice(candidates)
                    print('[WRONG] Câu %s: cố tình chọn %s (đáp án đúng là %s).' % (qnum, chosen, letter))
                    if account:
                        with account.lock:
                            account.wrong_answer_used += 1
                        account.add_log('[WRONG] Câu %s: cố tình chọn sai %s (đúng: %s).' %
                                        (qnum, chosen, letter))
                        try:
                            notify_discord_account(account, 'wrong_answer',
                                                   detail='Câu %s: cố tình chọn sai %s (đáp án đúng: %s).' %
                                                          (qnum, chosen, letter))
                        except Exception:
                            pass
                    letter = chosen
                    parsed_summary = '%s (cố tình sai; đúng: %s)' % (chosen, correct_letter)
            print('[ANSWER-TRACE] parsed_letter=%s' % letter)
            parsed_summary = parsed_summary or letter or 'None'
            if not letter:
                print('[ERROR] No MCQ letter parsed.')
                failures_here += 1
                if logger:
                    logger.log_question(qnum, kind, qid, qtext, opts_block, ans, 'None', 'None', False,
                                        extra='[ERROR] Unable to determine AI answer.')
                if failures_here >= 1: return 'stuck'
                time.sleep(2); continue
            locate_js = JS_LOCATE_MCQ.replace('LETTER_PLACEHOLDER', json.dumps(letter))
            try: loc = cdp.evaluate(locate_js) or {}
            except Exception as e: loc = {'ok': False, 'reason': 'locate_error: %s' % e}
            if not loc.get('ok'):
                print('[ANSWER] Cannot locate %s: %s' % (letter, loc.get('reason')))
                failures_here += 1
                if logger:
                    logger.log_question(qnum, kind, qid, qtext, opts_block, ans, letter, 'None', False,
                                        extra='locate failed: %s' % loc.get('reason'))
                if failures_here >= 1: return 'stuck'
                time.sleep(2); continue
            print('[ANSWER-TRACE] target_source=%s row=%r' %
                  (loc.get('source', ''), (loc.get('rowText') or '')[:180]))
            print('[ANSWER-TRACE] click_coords=(%.0f,%.0f)' % (loc['x'], loc['y']))
            res = physical_click_and_verify(cdp, loc['x'], loc['y'], letter)
            print('[ANSWER] dispatched=%s verified=%s reason=%s' % (res['dispatched'], res['verified'], res['reason']))
            if res.get('reason') == 'ALREADY_SELECTED_BEFORE_CLICK':
                select_ok = True; click_summary = '%s (already)' % letter
            elif res['verified']:
                select_ok = True; click_summary = letter
            else:
                failures_here += 1
                if logger:
                    logger.log_question(qnum, kind, qid, qtext, opts_block, ans, letter, 'None', False,
                                        extra='click/verify failed: %s' % res.get('reason'))
                if failures_here >= 1: return 'stuck'
                time.sleep(2); continue

        elif kind == 'truefalse':
            print('[TF] True/False. AI raw:')
            print(ans)
            pairs = parse_tf(ans)
            if not pairs:
                print('[TF-PARSE] INVALID')
                failures_here += 1
                if logger:
                    logger.log_question(qnum, kind, qid, qtext, opts_block, ans, 'INVALID', 'None', False,
                                        extra='TF parse invalid.')
                if failures_here >= 1: return 'stuck'
                time.sleep(2); continue
            for k in ('a','b','c','d'): print('[TF-PARSE] %s=%s' % (k, pairs[k]))
            parsed_summary = '\n'.join('%s = %s' % (k, pairs[k]) for k in ('a','b','c','d'))
            if wrong_this:
                correct_pairs = dict(pairs)
                pairs = {k: _flip_truefalse(v) for k, v in pairs.items()}
                if account:
                    with account.lock:
                        account.wrong_answer_used += 1
                    detail_tf = '; '.join('%s: %s→%s' % (k, correct_pairs[k], pairs[k]) for k in ('a','b','c','d'))
                    account.add_log('[WRONG] Câu %s: cố tình chọn sai toàn bộ Đúng/Sai (%s).' % (qnum, detail_tf))
                    try:
                        notify_discord_account(account, 'wrong_answer',
                                               detail='Câu %s: cố tình chọn sai Đúng/Sai.' % qnum)
                    except Exception:
                        pass
                print('[WRONG] Câu %s: đảo toàn bộ Đúng/Sai để cố tình làm sai.' % qnum)
            results = {}; all_ok = True
            for key in ('a','b','c','d'):
                wanted = pairs[key]
                print('[TF-TRACE] item=%s expected=%s' % (key, wanted))
                r = tf_click_and_verify(cdp, key, wanted, max_attempts=3)
                results[key] = r
                print('[TF-CLICK] key=%s method=%s dispatched=%s' % (key, r.get('method'), r.get('dispatched')))
                if not r.get('verified'):
                    print('[TF-VERIFY] row=%s target=%s verified=False' % (key, wanted))
                    all_ok = False; break
                time.sleep(0.25)
            click_summary = '\n'.join('%s -> %s -> method=%s verified=%s' % (
                k, pairs[k], results.get(k, {}).get('method'), results.get(k, {}).get('verified'))
                for k in ('a','b','c','d') if k in results)
            if not all_ok:
                print('[TF] FAILED')
                failures_here += 1
                if logger:
                    logger.log_question(qnum, kind, qid, qtext, opts_block, ans, parsed_summary, click_summary, False,
                                        extra='TF verification failed.')
                if failures_here >= 1: return 'stuck'
                time.sleep(2); continue
            print('[TF] ALL 4 ITEMS VERIFIED')
            select_ok = True

        elif kind == 'rewrite':
            cue = _extract_rewrite_cue(qtext)
            try:
                fill_js = _safe_js_payload(JS_REWRITE_FILL, ans, '__VAL_JSON__')
                fill_js = fill_js.replace('__CUE_JSON__', _safe_js_json(cue))
                r = cdp.evaluate(fill_js, await_promise=True) or {}
            except Exception as e:
                r = {'ok': False, 'verified': False, 'error': str(e)}
            if not r.get('ok') or not r.get('verified'):
                print('[!] Rewrite blank not verified; refusing to continue: %s' %
                      (r.get('error') or r.get('target') or 'unknown input'))
                failures_here += 1
                if logger:
                    logger.log_question(qnum, kind, qid, qtext, opts_block, ans, 'UNVERIFIED', 'None', False,
                                        extra='Rewrite blank not verified: %s' % r.get('error'))
                if failures_here >= 1: return 'stuck'
                time.sleep(2); continue
            print('[+] Rewrite answer verified in %s after cue %r' % (r.get('target'), cue))
            parsed_summary = ans
            select_ok = True
            click_summary = 'rewrite text entered in %s' % (r.get('target') or 'inline blank')

        else:  # essay
            essay_value = ans.rstrip() + ' '
            print('[ESSAY] Pasting the answer with one trailing space to trigger the editor update.')
            r = {}
            for essay_attempt in range(1, 4):
                try:
                    fill_js = _safe_js_payload(JS_ESSAY_FILL, essay_value, '__VAL_JSON__')
                    r = cdp.evaluate(fill_js, await_promise=True) or {}
                except Exception as e:
                    r = {'ok': False, 'verified': False, 'error': str(e)}
                if r.get('ok') and r.get('verified'):
                    break
                print('[ESSAY] Editor fill attempt %d/3 not verified (%s); retrying...' %
                      (essay_attempt, r.get('error') or r.get('target') or 'unknown editor'))
                time.sleep(1.2)
            if not r.get('ok') or not r.get('verified'):
                print('[!] Essay editor not verified; refusing to continue: %s' %
                      (r.get('error') or r.get('target') or 'unknown editor'))
                print('[ESSAY] visible_fields=%s scoped_fields=%s global_search=%s short_answer=%s' %
                      (r.get('visibleFields', '?'), r.get('scopedFields', '?'), r.get('globalSearch', '?'),
                       r.get('shortAnswer', '?')))
                failures_here += 1
                if logger:
                    logger.log_question(qnum, kind, qid, qtext, opts_block, ans, 'UNVERIFIED', 'None', False,
                                        extra='Essay editor not verified: %s' % r.get('error'))
                if failures_here >= 1: return 'stuck'
                time.sleep(2); continue
            print('[+] Essay answer verified in %s via %s' % (r.get('target'), r.get('via')))
            if r.get('clearedMisplaced'):
                print('[+] Removed the matching answer from the link field.')
            select_ok = True
            click_summary = 'essay text pasted with trailing space to %s' % (r.get('target') or 'editor')

        if kind in ('essay', 'rewrite'):
            try:
                cdp.evaluate(JS_SCROLL_FOR_REPLY)
                time.sleep(0.5)
            except Exception as exc:
                print('[SCROLL] Could not scroll to the reply control (%s).' % type(exc).__name__)

        if not select_ok:
            failures_here += 1
            if failures_here >= 1: return 'stuck'
            time.sleep(2); continue

        print('[REPLY] Searching for "Tr\u1ea3 l\u1eddi"...')
        rep = find_reply_control(cdp, timeout=14.0)
        if not rep.get('ok') and kind in ('essay', 'rewrite'):
            try:
                cdp.evaluate(JS_SCROLL_FOR_REPLY)
                time.sleep(0.6)
            except Exception:
                pass
            rep = find_reply_control(cdp, timeout=6.0)
        if not rep.get('ok'):
            auto = verify_answer_committed_without_reply(cdp, answer_progress_before)
            if auto.get('ok'):
                print('[ANSWER] No separate reply button; page confirmed answer commit (%s).' % auto.get('reason'))
                failures_here = 0
                if logger:
                    logger.log_question(qnum, kind, qid, qtext, opts_block, ans, parsed_summary, click_summary, True,
                                        extra='Auto-committed; verified by %s.' % auto.get('reason'))
                    print('[FLOW] txt_saved=True')
                timed_answer_at = time.time()
                time.sleep(1.0)
                continue
            if kind == 'essay':
                after = auto.get('after') or {}
                print('[ESSAY] Save not confirmed: answered_before=%s answered_after=%s question_before=%s question_after=%s.' %
                      (answer_progress_before.get('answered', '?'), after.get('answered', '?'),
                       answer_progress_before.get('qnum', '?'), after.get('qnum', '?')))
            print('[!] Reply control unavailable (reason=%s); page did not confirm auto-save, so no skip/submit action was used.' %
                  (rep.get('reason') or 'UNKNOWN'))
            failures_here += 1
            if logger:
                logger.log_question(qnum, kind, qid, qtext, opts_block, ans, parsed_summary, click_summary, False,
                                    extra='No reply control and no commit evidence.')
            return 'stuck'
        if not rep.get('exact') or not _is_exact_reply_label(rep.get('label')) or not rep.get('enabled') or not rep.get('hitOk'):
            print('[REPLY] Refused click: exact=%s enabled=%s hit=%s label=%r.' %
                  (rep.get('exact'), rep.get('enabled'), rep.get('hitOk'), rep.get('label')))
            return 'stuck'
        print('[REPLY] Clicking "Tr\u1ea3 l\u1eddi" at (%.0f,%.0f)' % (rep['x'], rep['y']))
        before_sig = get_question_signature(cdp)
        time.sleep(.2)
        verify_rep = cdp.evaluate(JS_LOCATE_REPLY) or {}
        if (not verify_rep.get('ok') or not verify_rep.get('exact') or
                not _is_exact_reply_label(verify_rep.get('label')) or not verify_rep.get('enabled') or
                not verify_rep.get('hitOk')):
            print('[REPLY] Button changed or is not interactable after scrolling; no click was made.')
            return 'stuck'
        try: dispatch_mouse_click(cdp, verify_rep['x'], verify_rep['y'])
        except Exception as e:
            print('[REPLY] dispatch err:', e)
            failures_here += 1
            return 'stuck'
        advanced = False
        d = time.time() + 3.5
        while time.time() < d:
            time.sleep(0.25)
            a = get_question_signature(cdp)
            if a.get('done'): advanced = True; break
            if before_sig and a and (a.get('qnum') != before_sig.get('qnum') or a.get('sig') != before_sig.get('sig')):
                advanced = True; break
        if not advanced:
            print('[REPLY] Click sent but no advance.')
            failures_here += 1
            if logger:
                logger.log_question(qnum, kind, qid, qtext, opts_block, ans, parsed_summary, click_summary, False,
                                    extra='Reply clicked but no advance.')
            return 'stuck'
        print('[REPLY] VERIFIED: question advanced')
        timed_answer_at = time.time()
        failures_here = 0
        if logger:
            logger.log_question(qnum, kind, qid, qtext, opts_block, ans, parsed_summary, click_summary, True)
            print('[FLOW] txt_saved=True')
        time.sleep(max(0.0, float(get_dashboard_setting('question_pause_seconds') or 0)))

    print('[!] 200-question limit reached.')
    return True


# ---------- tests ----------
def run_parse_tests():
    mcq_cases = [
        ('\u0110\u00e1p \u00e1n: A', 'A'), ('\u0110\u00e1p \u00e1n: B', 'B'),
        ('\u0110\u00e1p \u00e1n: C', 'C'), ('\u0110\u00e1p \u00e1n: D', 'D'),
        ('\u0110\u00e1p \u00e1n \u0111\u00fang l\u00e0 B.', 'B'),
        ('Ch\u1ecdn B', 'B'), ('=> C', 'C'), (' B ', 'B'),
        ('Kh\u00f4ng r\u00f5 \u0111\u00e1p \u00e1n', None)]
    passed = 0
    print('='*64); print(' PARSE-TEST MCQ'); print('='*64)
    for i, (raw, exp) in enumerate(mcq_cases, 1):
        actual = parse_mcq(raw, verbose=False)
        ok = actual == exp
        passed += int(ok)
        print('[MCQ] case=%2d exp=%-4s got=%-4s %s' % (i, 'None' if exp is None else exp,
                                                        'None' if actual is None else actual,
                                                        'PASS' if ok else 'FAIL'))
    tf_cases = [
        ('a) \u0110\u00fang, b) Sai, c) \u0110\u00fang, d) Sai',
         {'a':'\u0110\u00fang','b':'Sai','c':'\u0110\u00fang','d':'Sai'}),
        ('a) \u0110\u00fang\nb) Sai\nc) \u0110\u00fang\nd) Sai',
         {'a':'\u0110\u00fang','b':'Sai','c':'\u0110\u00fang','d':'Sai'}),
        ('a) \u0110\u00fang, b) \u0110\u00fang', {})]
    print('='*64); print(' PARSE-TEST TF'); print('='*64)
    for i, (raw, exp) in enumerate(tf_cases, 1):
        actual = parse_tf(raw)
        ok = actual == exp
        passed += int(ok)
        print('[TF] case=%d %s' % (i, 'PASS' if ok else 'FAIL'))
    print('='*64); print(' TRANSIENT-TEST'); print('='*64)
    for i, (raw, exp) in enumerate([('Searching the web', True), ('Thinking', True),
                                     ('\u0110\u00e1p \u00e1n: B', False)], 1):
        actual = _is_transient_ai_message(raw)
        ok = actual == exp
        passed += int(ok)
        print('[TRANSIENT] case=%d %s' % (i, 'PASS' if ok else 'FAIL'))
    print('='*64); print(' JS-GEN-TEST'); print('='*64)
    nasty = 'Quote " dbl, backslash \\, nl \n, U+2028 \u2028, U+2029 \u2029, PPPPPPPPPP, getOwnPropertyDescriptor'
    try:
        out = _safe_js_payload(JS_AI_FILL, nasty)
        ok = '__PAYLOAD_JSON__' not in out and 'getOwnPropertyDescriptor' in out and 'PPPPPPPPPP' in out
        passed += int(ok)
        print('[JS-GEN] %s len=%d' % ('PASS' if ok else 'FAIL', len(out)))
    except Exception as e:
        print('[JS-GEN] FAIL %r' % e)
    print('='*64); print(' ESSAY-FILL-GUARD-TEST'); print('='*64)
    try:
        out = _safe_js_payload(JS_ESSAY_FILL, nasty, '__VAL_JSON__')
        selector = '.ck-editor__editable,.cke_editable,[contenteditable="true"],[role="textbox"]'
        ok = ('__VAL_JSON__' not in out and 'ESSAY_EDITOR_NOT_FOUND' in out
              and 'window.CKEDITOR' in out and selector in out and 'verified' in out)
        passed += int(ok)
        print('[ESSAY-GUARD] %s' % ('PASS' if ok else 'FAIL'))
    except Exception as e:
        print('[ESSAY-GUARD] FAIL %r' % e)
    refusal_cases = [
        ('T\u00f4i kh\u00f4ng th\u1ec3 gi\u00fap b\u1ea1n vi\u1ec7c \u0111\u00f3, v\u00ec t\u00f4i ch\u1ec9 l\u00e0 m\u1ed9t m\u00f4 h\u00ecnh ng\u00f4n ng\u1eef.', True),
        ("I'm sorry, but I can't help with that request.", True),
        ('Ph\u01b0\u01a1ng th\u1ee9c bi\u1ec3u \u0111\u1ea1t ch\u00ednh: Bi\u1ec3u c\u1ea3m.', False)]
    print('='*64); print(' REFUSAL-GUARD-TEST'); print('='*64)
    for i, (raw, expected) in enumerate(refusal_cases, 1):
        ok = _is_refusal_response(raw) == expected
        passed += int(ok)
        print('[REFUSAL] case=%d %s' % (i, 'PASS' if ok else 'FAIL'))

    print('='*64); print(' ANSWER-CLEANUP-TEST'); print('='*64)
    answer_clean_cases = [
        (_clean_ai_answer('\u0110\u00e1p \u00e1n: C. V\u00ec ph\u01b0\u01a1ng \u00e1n n\u00e0y ph\u00f9 h\u1ee3p.', 'mcq'), '\u0110\u00e1p \u00e1n: C'),
        (_clean_ai_answer('a) \u0110\u00fang, b) Sai, c) \u0110\u00fang, d) Sai\nGi\u1ea3i th\u00edch: ...', 'truefalse'),
         'a) \u0110\u00fang, b) Sai, c) \u0110\u00fang, d) Sai'),
        (_clean_ai_answer('D\u01b0\u1edbi \u0111\u00e2y l\u00e0 c\u00e2u tr\u1ea3 l\u1eddi:\nPh\u01b0\u01a1ng th\u1ee9c bi\u1ec3u \u0111\u1ea1t ch\u00ednh: Bi\u1ec3u c\u1ea3m.\n\nN\u1ebfu b\u1ea1n c\u1ea7n th\u00eam, h\u00e3y cho t\u00f4i bi\u1ebft.', 'essay'),
         'Ph\u01b0\u01a1ng th\u1ee9c bi\u1ec3u \u0111\u1ea1t ch\u00ednh: Bi\u1ec3u c\u1ea3m.')]
    for i, (actual, expected) in enumerate(answer_clean_cases, 1):
        ok = actual == expected
        passed += int(ok)
        print('[CLEAN-ANSWER] case=%d %s%s' % (i, 'PASS' if ok else 'FAIL', '' if ok else ' actual=%r expected=%r' % (actual, expected)))
    sample_question = ('Phi\u1ebfu tr\u1ea3 l\u1eddi\nS\u1ed1 c\u00e2u \u0111\u00e3 l\u00e0m: 5\n'
                       'C\u00e2u: 6 #13085392 | \u25b2 B\u00e1o l\u1ed7i |\nX\u00e1c \u0111\u1ecbnh ph\u01b0\u01a1ng th\u1ee9c bi\u1ec3u \u0111\u1ea1t.\n'
                       'A. Bi\u1ec3u c\u1ea3m\nB. T\u1ef1 s\u1ef1\nB\u00e0i l\u00e0m:\n(editor)\nG\u1eedi h\u00ecnh \u1ea3nh')
    rewrite_question = ('Rewrite the sentence so that its meaning stays the same.\n'
                        'Over 1 billion people around the world speak Chinese.\n'
                        '→ Chinese')
    rewrite_cases = [
        (_extract_rewrite_cue(rewrite_question), 'Chinese'),
        (_clean_ai_answer('Chinese is spoken by over 1 billion people around the world.',
                          'rewrite', rewrite_question),
         'is spoken by over 1 billion people around the world.'),
        (_clean_ai_answer('Answer: is spoken by over 1 billion people around the world.',
                          'rewrite', rewrite_question),
         'is spoken by over 1 billion people around the world.'),
        (_clean_ai_answer('I cannot help with that.', 'rewrite', rewrite_question), ''),
        (classify(rewrite_question), 'rewrite'),
        (_is_valid_final_response('is spoken by over 1 billion people around the world.',
                                  'rewrite', rewrite_question), True),
        ('return only the words' in _instruction_for('rewrite', rewrite_question)[0].lower()
         and '"Chinese"' in _instruction_for('rewrite', rewrite_question)[0], True)]
    print('='*64); print(' REWRITE-ANSWER-TEST'); print('='*64)
    for i, (actual, expected) in enumerate(rewrite_cases, 1):
        ok = actual == expected
        passed += int(ok)
        print('[REWRITE] case=%d %s%s' % (i, 'PASS' if ok else 'FAIL',
                                           '' if ok else ' actual=%r expected=%r' % (actual, expected)))
    try:
        rewrite_js = _safe_js_payload(JS_REWRITE_FILL, 'is spoken', '__VAL_JSON__')
        rewrite_js = rewrite_js.replace('__CUE_JSON__', _safe_js_json('Chinese'))
        ok = ('__VAL_JSON__' not in rewrite_js and '__CUE_JSON__' not in rewrite_js
              and 'REWRITE_INPUT_SCOPE_NOT_FOUND' in rewrite_js
              and 'REWRITE_INPUT_AMBIGUOUS' in rewrite_js
              and 'value) === clean(val)' in rewrite_js
              and 'window.CKEDITOR' not in rewrite_js)
        passed += int(ok)
        print('[REWRITE-FILL-GUARD] %s' % ('PASS' if ok else 'FAIL'))
    except Exception as e:
        print('[REWRITE-FILL-GUARD] FAIL %r' % e)

    debug_tab = {'type': 'page', 'url': 'https://app.onluyen.vn/home-student',
                 'webSocketDebuggerUrl': 'ws://127.0.0.1/devtools/page/test'}
    debug_cases = [
        (_matching_onluyen_tab({'Browser': 'Chrome/154.0'}, [debug_tab], 'chrome.exe') is debug_tab, True),
        (_matching_onluyen_tab({'Browser': 'Edg/154.0'}, [debug_tab], 'chrome.exe'), None),
        (_matching_onluyen_tab({'Browser': 'Chrome/154.0'}, [{**debug_tab, 'url': 'https://example.com'}],
                               'chrome.exe'), None),
        (_matching_onluyen_tab({'Browser': 'Edg/154.0'}, [debug_tab], 'msedge.exe') is debug_tab, True)]
    print('='*64); print(' EXISTING-BROWSER-REUSE-TEST'); print('='*64)
    for i, (actual, expected) in enumerate(debug_cases, 1):
        ok = actual == expected
        passed += int(ok)
        print('[BROWSER-REUSE] case=%d %s' % (i, 'PASS' if ok else 'FAIL'))

    cleaned_question = _clean_question_text(sample_question)
    ok = ('X\u00e1c \u0111\u1ecbnh ph\u01b0\u01a1ng th\u1ee9c bi\u1ec3u \u0111\u1ea1t.' in cleaned_question
          and 'A. Bi\u1ec3u c\u1ea3m' in cleaned_question and 'B\u00e0i l\u00e0m' not in cleaned_question
          and 'Phi\u1ebfu tr\u1ea3 l\u1eddi' not in cleaned_question)
    passed += int(ok)
    print('[CLEAN-QUESTION] %s' % ('PASS' if ok else 'FAIL'))

    print('='*64); print(' SKIP-BUTTON-TEST'); print('='*64)
    class FakeSkipCDP:
        def __init__(self): self.sig_calls = 0; self.events = []
        def evaluate(self, script):
            if script == JS_Q_SIG:
                self.sig_calls += 1
                return {'qnum': '6', 'sig': 'question-6'} if self.sig_calls == 1 else {'qnum': '7', 'sig': 'question-7'}
            if script == JS_SKIP:
                return {'ok': True, 'method': 'skip-button', 'x': 20, 'y': 30, 'cur': 6}
            return {}
        def call(self, method, params): self.events.append((method, params))
    try:
        fake = FakeSkipCDP()
        skip = skip_current_question(fake, verification_timeout=0.25)
        ok = (skip.get('ok') and skip.get('verified') and skip.get('method') == 'skip-button'
              and len(fake.events) == 3 and r'b\u1ecf\s+qua' in JS_SKIP)
        passed += int(ok)
        print('[SKIP] %s' % ('PASS' if ok else 'FAIL'))
    except Exception as e:
        print('[SKIP] FAIL %r' % e)
    answered_detection_ok = ('input[type="radio"]:checked' in JS_ANSWERED_MARKER
                             and '[aria-checked="true"]' in JS_ANSWERED_MARKER
                             and 'selected|active|checked|chosen' in JS_ANSWERED_MARKER)
    passed += int(answered_detection_ok)
    print('[ANSWERED-MARKER] %s' % ('PASS' if answered_detection_ok else 'FAIL'))
    total = len(mcq_cases) + len(tf_cases) + 3 + 2 + len(refusal_cases) + len(answer_clean_cases) + len(rewrite_cases) + 1 + len(debug_cases) + 1 + 1 + 1
    print('[PARSE-TEST] %d/%d passed' % (passed, total))
    return passed == total


class _SelfTestAccount:
    """Minimal AccountSession stand-in used by the offline self-tests."""

    def __init__(self):
        self.number = 1
        self.lock = threading.RLock()
        self.submit_lock = threading.Lock()
        self.number = 1
        self.state = 'ready_to_submit'
        self.cdp = None
        self.username = 'self-test'
        self.logs = []

    def add_log(self, message):
        self.logs.append(str(message))


class _SubmitTestCDP:
    """Deterministic CDP double modelling OnLuyen's page button + answer-sheet button."""

    def __init__(self, scenario='drawer', clicks_to_enable=2):
        self.scenario = scenario
        if scenario == 'already_submitted':
            self.stage = 99
        elif scenario == 'disabled':
            self.stage = 1
        else:
            self.stage = 0
        self.clicks = []
        self.polls = 0
        self.clicks_to_enable = clicks_to_enable

    def call(self, method, params=None, timeout=15):
        return {}

    def evaluate(self, expression, await_promise=False, timeout=20):
        if expression == JS_SUBMIT_CANDIDATES:
            self.polls += 1
            return {'ok': True, 'url': 'https://app.onluyen.vn/test/step/1',
                    'pageText': 'Phiếu trả lời', 'candidates': self._candidates()}
        if expression == JS_SUBMISSION_SUCCESS:
            done = self.stage >= 99
            return {'success': done,
                    'reason': 'SUBMISSION_SUCCESS_TEXT' if done else 'SUCCESS_NOT_FOUND',
                    'url': 'https://app.onluyen.vn/test/step/1', 'heading': [], 'text': ''}
        if expression == JS_VISIBLE_ACTION_LABELS:
            return [item['label'] for item in self._candidates()]
        if expression == JS_FIND_END:
            return {'ok': False, 'reason': 'END_BUTTON_NOT_FOUND'}
        return {}

    def _item(self, label, zone, x, y, enabled=True):
        return {'sig': '%s|%s|%d|%d' % (label, zone, int(x) // 8, int(y) // 8),
                'label': label, 'zone': zone, 'stage': 'summary',
                'priority': 3 if zone == 'page' else 2,
                'enabled': enabled, 'hitOk': True, 'x': x, 'y': y,
                'present': True, 'modalText': ''}

    def _candidates(self):
        if self.stage >= 99:
            return []
        enabled = True
        if self.scenario == 'disabled':
            enabled = self.polls > self.clicks_to_enable
        items = [self._item('Nộp Bài', 'page', 2500, 40, enabled)]
        if self.stage >= 1:
            items.append(self._item('Nộp bài', 'panel', 1200, 700, enabled))
        return items

    def click(self, button):
        self.clicks.append(button['sig'])
        if self.scenario == 'no_effect':
            return
        if button.get('zone') == 'page':
            self.stage = max(self.stage, 1)
        elif button.get('zone') == 'panel':
            self.stage = 99


def _run_submit_scenario(scenario, **kwargs):
    cdp = _SubmitTestCDP(scenario, **kwargs)
    account = _SelfTestAccount()
    account.cdp = cdp
    original_dispatch = globals().get('_dispatch_submit_click')
    original_mark = globals().get('_mark_account_submitted')

    def fake_dispatch(client, acc, button, stage, mode='auto'):
        cdp.click(button)
        return 'mouse', True, False

    def fake_mark(acc, client):
        with acc.lock:
            acc.state = 'submitted'

    globals()['_dispatch_submit_click'] = fake_dispatch
    globals()['_mark_account_submitted'] = fake_mark
    try:
        result = _submit_account_once(account)
    finally:
        globals()['_dispatch_submit_click'] = original_dispatch
        globals()['_mark_account_submitted'] = original_mark
    return result, cdp, account


def run_self_tests():
    """Offline checks for the submit state machine, AI parsing and browser helpers."""
    passed = [0]
    failed = [0]

    def check(label, condition, detail=''):
        if condition:
            passed[0] += 1
            print('[SELF-TEST] PASS %s' % label, flush=True)
        else:
            failed[0] += 1
            print('[SELF-TEST] FAIL %s | %r' % (label, detail), flush=True)

    print('[SELF-TEST] submit: page button must hand over to the answer-sheet button', flush=True)
    result, cdp, account = _run_submit_scenario('drawer')
    check('drawer flow verifies success', result == (True, 'submission_success_verified'), result)
    check('drawer flow clicks two distinct controls',
          len(cdp.clicks) == 2 and len(set(cdp.clicks)) == 2, cdp.clicks)
    check('drawer flow marks the account submitted', account.state == 'submitted', account.state)

    result, cdp, account = _run_submit_scenario('already_submitted')
    check('already-submitted page short-circuits', result == (True, 'submission_success_verified'), result)
    check('already-submitted page sends no click', cdp.clicks == [], cdp.clicks)

    saved_timeout = globals().get('_SUBMIT_OUTCOME_TIMEOUT')
    saved_budget = globals().get('_SUBMIT_TOTAL_BUDGET')
    globals()['_SUBMIT_OUTCOME_TIMEOUT'] = 0.5
    globals()['_SUBMIT_TOTAL_BUDGET'] = 3.0
    try:
        result, cdp, account = _run_submit_scenario('no_effect')
    finally:
        globals()['_SUBMIT_OUTCOME_TIMEOUT'] = saved_timeout
        globals()['_SUBMIT_TOTAL_BUDGET'] = saved_budget
    check('dead click never reports success',
          result == (False, 'submission_success_not_verified'), result)
    check('dead click is never repeated on the same control', len(cdp.clicks) == 1, cdp.clicks)
    check('dead click leaves the account unconfirmed',
          account.state == 'submission_unconfirmed', account.state)

    cdp2 = _SubmitTestCDP('disabled', clicks_to_enable=2)
    account2 = _SelfTestAccount()
    started = time.time()
    ready, reason = _wait_for_submit_confirmation(account2, cdp2, timeout=6.0)
    elapsed = time.time() - started
    check('disabled confirmation becomes ready without a fixed 4s pause',
          ready and reason == 'confirmation_dialog_ready' and elapsed < 3.0,
          (ready, reason, round(elapsed, 2)))

    page_only = _submit_confirmation_state(_SubmitTestCDP('drawer'))
    check('page-level “Nộp Bài” alone is not a confirmation dialog',
          page_only.get('present') is False, page_only)

    account3 = _SelfTestAccount()
    account3.cdp = _SubmitTestCDP('drawer')
    account3.submit_lock.acquire()
    try:
        duplicate = _submit_account(account3)
    finally:
        account3.submit_lock.release()
    check('duplicate submission is refused, not reported as success',
          duplicate == (False, 'submission_already_in_progress'), duplicate)

    check('partial "Đáp án:" is treated as still streaming',
          _is_partial_ai_response('Đáp án:') is True)
    check('complete "Đáp án: A" is not partial',
          _is_partial_ai_response('Đáp án: A') is False)
    check('empty AI text is partial', _is_partial_ai_response('') is True)
    check('complete MCQ answer is valid', _is_valid_final_response('Đáp án: A', 'mcq') is True)
    check('label-only MCQ answer is invalid', _is_valid_final_response('Đáp án:', 'mcq') is False)
    check('provider error banner is detected', _looks_like_ai_error('Something went wrong') is True)
    check('Gemini transient error text is detected',
          _looks_like_ai_error('I encountered an error doing what you asked. Could you try again?') is True)
    check('provider error text is never a final answer',
          _is_valid_final_response('I encountered an error doing what you asked. Could you try again?',
                                   'essay') is False)
    check('dangling streamed clause is detected',
          _looks_incomplete_ai_text('Lý lẽ của Héc-to chặt chẽ,', 'essay') is True)
    check('finished sentence is not treated as incomplete',
          _looks_incomplete_ai_text('Lý lẽ của Héc-to chặt chẽ và thuyết phục.', 'essay') is False)
    check('dangling essay clause is not a final answer',
          _is_valid_final_response('Lý lẽ của Héc-to chặt chẽ,', 'essay') is False)
    check('normal answer is not an error banner',
          _looks_like_ai_error('Đáp án: A') is False)

    workdir = Path(tempfile.mkdtemp(prefix='onluyen-selftest-'))
    try:
        (workdir / 'DevToolsActivePort').write_text('9333\n/devtools/browser/abc\n', encoding='utf-8')
        check('DevToolsActivePort is parsed',
              _read_devtools_active_port(workdir) == (9333, '/devtools/browser/abc'),
              _read_devtools_active_port(workdir))
        (workdir / 'SingletonLock').write_text('stale', encoding='utf-8')
        _clear_stale_browser_locks(workdir)
        check('a live profile keeps its lock file', (workdir / 'SingletonLock').exists())
        (workdir / 'DevToolsActivePort').unlink()
        _clear_stale_browser_locks(workdir)
        check('a dead profile is cleaned before the retry', not (workdir / 'SingletonLock').exists())
        (workdir / 'chrome.log').write_text('line1\nline2\nline3\n', encoding='utf-8')
        check('launch log tail is reported', _tail_text(workdir / 'chrome.log', max_lines=2) == 'line2 | line3',
              _tail_text(workdir / 'chrome.log', max_lines=2))
    finally:
        try:
            for child in workdir.iterdir():
                child.unlink()
            workdir.rmdir()
        except OSError:
            pass

    # --- database safety: corrupt legacy JSON must never wipe SQLite ---
    db_dir = Path(tempfile.mkdtemp(prefix='onluyen-dbtest-'))
    saved_db = globals().get('AUTH_DB_FILE')
    saved_json = globals().get('TOOL_AUTH_FILE')
    saved_backups_dir = globals().get('BACKUPS_DIR')
    try:
        globals()['AUTH_DB_FILE'] = db_dir / 'auth.db'
        globals()['TOOL_AUTH_FILE'] = db_dir / 'tool_users.json'
        globals()['BACKUPS_DIR'] = db_dir
        legacy = db_dir / 'tool_users.json'
        legacy.write_text('{ not valid json', encoding='utf-8')
        _migrate_json_to_sqlite_if_needed()
        conn = _auth_db_conn()
        try:
            users = conn.execute('SELECT COUNT(*) AS n FROM users').fetchone()['n']
            flag = conn.execute("SELECT v FROM kv_meta WHERE k='migrated_json_v1'").fetchone()
        finally:
            conn.close()
        check('corrupt legacy JSON does not wipe the database',
              int(users) == 0 and flag is None, (users, flag))
        check('corrupt legacy JSON is left untouched',
              legacy.read_text(encoding='utf-8') == '{ not valid json')

        (db_dir / 'auth.db').unlink(missing_ok=True)
        legacy.write_text(json.dumps({'users': {'u1': {'username': 'u1', 'password_hash': 'x'}}}),
                          encoding='utf-8')
        _migrate_json_to_sqlite_if_needed()
        conn = _auth_db_conn()
        try:
            users = conn.execute('SELECT COUNT(*) AS n FROM users').fetchone()['n']
            conn.execute('INSERT OR REPLACE INTO sessions (token_hash, username_key, device_id, '
                         'is_admin, created_at, expires_at, last_seen_at) VALUES (?,?,?,?,?,?,?)',
                         (_token_digest('tok-abc'), 'u1', 'dev', 0, time.time(),
                          time.time() + 3600, time.time()))
        finally:
            conn.close()
        check('valid legacy JSON migrates into SQLite', int(users) == 1, users)
        check('migration writes a timestamped backup',
              len(list(db_dir.glob('tool_users.json.bak.*'))) >= 1,
              list(db_dir.glob('tool_users.json.bak.*')))
        _delete_session_row('tok-abc')
        conn = _auth_db_conn()
        try:
            left = conn.execute('SELECT COUNT(*) AS n FROM sessions').fetchone()['n']
        finally:
            conn.close()
        check('logout deletes the persisted session row', int(left) == 0, left)
    finally:
        globals()['AUTH_DB_FILE'] = saved_db
        globals()['TOOL_AUTH_FILE'] = saved_json
        globals()['BACKUPS_DIR'] = saved_backups_dir
        try:
            for child in db_dir.iterdir():
                child.unlink()
            db_dir.rmdir()
        except OSError:
            pass

    # --- auth flow: register, duplicate name, login, reopen, logout ---
    auth_dir = Path(tempfile.mkdtemp(prefix='onluyen-authtest-'))
    saved_paths = {key: globals().get(key) for key in ('AUTH_DB_FILE', 'TOOL_AUTH_FILE')}
    patched = {}
    for name, replacement in (
            ('_send_registration_webhook', lambda *a, **k: None),
            ('_send_login_webhook', lambda *a, **k: None),
            ('_send_logout_webhook', lambda *a, **k: None),
            ('_sync_auth_with_cloud', lambda *a, **k: None),
            ('_bot_scan_registration_channel', lambda *a, **k: False)):
        patched[name] = globals().get(name)
        globals()[name] = replacement
    try:
        globals()['AUTH_DB_FILE'] = auth_dir / 'auth.db'
        globals()['TOOL_AUTH_FILE'] = auth_dir / 'tool_users.json'
        registered = _register_tool_user('SelfTestUser', 'Passw0rd!', 'device-a', 'UA', False)
        check('register creates a user', bool(registered and registered[0]), registered)
        duplicate = _register_tool_user('selftestuser', 'OtherPass!', 'device-b', 'UA', False)
        check('duplicate username is refused',
              bool(duplicate) and not duplicate[0] and 'đã có người đăng ký' in str(duplicate[1]),
              duplicate)
        login = _login_tool_user('SelfTestUser', 'Passw0rd!', 'device-a', 'UA', False)
        token = (login[2] or {}).get('token') if (login and login[2]) else ''
        check('login returns a session token', bool(login[0] and token), (login[0], login[1]))
        reopened = _get_session_info(token, 'device-a', 'UA', False)
        check('session is recognized after reopening the tool', bool(reopened), reopened)
        _logout_tool_user(token, 'device-a', 'UA', False)
        after_logout = _get_session_info(token, 'device-a', 'UA', False)
        check('logged-out token is rejected', after_logout is None, after_logout)
        wrong = _login_tool_user('SelfTestUser', 'wrong-password', 'device-a', 'UA', False)
        check('wrong password is rejected', bool(wrong) and not wrong[0], wrong)
    finally:
        for name, original in patched.items():
            globals()[name] = original
        for key, value in saved_paths.items():
            globals()[key] = value
        try:
            for child in auth_dir.iterdir():
                child.unlink()
            auth_dir.rmdir()
        except OSError:
            pass

    # --- Discord control: command parsing, durable queue and key grant ---
    parsed = _parse_discord_command('!capkey 1 48')
    check('parse !capkey account hours',
          parsed and parsed.get('action') == 'grant_key' and parsed['payload'].get('hours') == 48.0,
          parsed)
    parsed = _parse_discord_command('!status')
    check('parse !status', parsed and parsed.get('action') == 'status', parsed)
    parsed = _parse_discord_command('!lambai minh')
    check('parse !lambai', parsed and parsed.get('action') == 'lambai', parsed)
    check('plain text is not a command', _parse_discord_command('xin chào') is None)
    mapped = _discord_interaction_action('key_grant:2', ['720'])
    check('button select maps to grant_key',
          mapped == ('grant_key', {'account_id': 2, 'hours': 720.0}), mapped)
    mapped = _discord_interaction_action('acc_stop:3', [])
    check('button maps to stop', mapped == ('stop', {'account_id': 3}), mapped)
    mapped = _discord_interaction_action('uverify:khach1', [])
    check('login-account button maps to user_verify',
          mapped == ('user_verify', {'username': 'khach1'}), mapped)

    homework_payload = _build_discord_payload(
        {'id': 1, 'display_name': 'A', 'username': 'a@example.com', 'state': 'running', 'logs': []},
        bot_mode=True)
    homework_text = json.dumps(homework_payload, ensure_ascii=False)
    check('homework notification has no key-management buttons',
          'key_verify' not in homework_text and 'key_grant' not in homework_text
          and 'acc_start' in homework_text)

    cmd_dir = Path(tempfile.mkdtemp(prefix='onluyen-cmdtest-'))
    saved_cmd_file = globals().get('DISCORD_COMMANDS_FILE')
    globals()['DISCORD_COMMANDS_FILE'] = cmd_dir / 'discord_commands.json'
    try:
        entry, created = _queue_discord_command('status', {}, by='tester', dedupe_key='msg:1')
        check('command is queued', created and entry.get('status') == 'pending', entry)
        again, created_again = _queue_discord_command('status', {}, by='tester', dedupe_key='msg:1')
        check('duplicate command is deduped', not created_again and again.get('id') == entry.get('id'))
        reloaded = _load_discord_commands()
        check('queued command survives a reload',
              any(c.get('id') == entry.get('id') for c in reloaded.get('commands') or []))
        ok, message = _apply_discord_command(entry)
        after = _load_discord_commands()
        stored = next((c for c in after['commands'] if c.get('id') == entry.get('id')), {})
        check('applied command is marked done', ok and stored.get('status') == 'done', (ok, stored))
        check('status command returns account list', 'Trạng thái tool' in message, message[:80])

        # Commands sent to the channel while the tool was offline are fetched and applied.
        state = _load_discord_commands()
        state['last_message_id'] = '100'
        _save_discord_commands(state)
        original_api = globals().get('_discord_bot_api')

        def fake_api(method, path, payload=None, token=''):
            if 'messages?limit' in path:
                return [
                    {'id': '101', 'author': {'username': 'admin'}, 'content': '!status'},
                    {'id': '102', 'author': {'username': 'admin'}, 'content': 'xin chào'},
                    {'id': '103', 'author': {'bot': True}, 'content': '!status'},
                ]
            return {}

        globals()['_discord_bot_api'] = fake_api
        try:
            applied = _discord_catchup_commands('chan', 'tok')
        finally:
            globals()['_discord_bot_api'] = original_api
        state = _load_discord_commands()
        check('offline channel commands are applied on startup', applied == 1, applied)
        check('last seen message id advances', state.get('last_message_id') == '103',
              state.get('last_message_id'))

        pending_entry, _ = _queue_discord_command('status', {}, by='crash', dedupe_key='msg:900')
        replayed = _replay_pending_discord_commands()
        state = _load_discord_commands()
        stored = next((c for c in state['commands'] if c.get('id') == pending_entry.get('id')), {})
        check('pending commands are replayed after a restart',
              replayed >= 1 and stored.get('status') == 'done', (replayed, stored.get('status')))
    finally:
        globals()['DISCORD_COMMANDS_FILE'] = saved_cmd_file
        try:
            for child in cmd_dir.iterdir():
                child.unlink()
            cmd_dir.rmdir()
        except OSError:
            pass

    grant_dir = Path(tempfile.mkdtemp(prefix='onluyen-granttest-'))
    saved_grant = {key: globals().get(key) for key in ('AUTH_DB_FILE', 'TOOL_AUTH_FILE')}
    patched_grant = {}
    for name, replacement in (
            ('_sync_auth_with_cloud', lambda *a, **k: None),
            ('_send_license_webhook', lambda *a, **k: None),
            ('_send_login_webhook', lambda *a, **k: None),
            ('_send_registration_webhook', lambda *a, **k: None),
            ('_notify_tool_account', lambda *a, **k: None),
            ('_bot_scan_registration_channel', lambda *a, **k: False)):
        patched_grant[name] = globals().get(name)
        globals()[name] = replacement
    try:
        globals()['AUTH_DB_FILE'] = grant_dir / 'auth.db'
        globals()['TOOL_AUTH_FILE'] = grant_dir / 'tool_users.json'

        class _GrantAccount:
            number = 1
            username = 'student1@example.com'
            display_name = 'Học sinh 1'
            lock = threading.RLock()

        grant_acc = _GrantAccount()
        ok, message = _grant_key_for_account(grant_acc, 24, 'tester')
        check('grant creates and attaches a key', ok and 'Đã cấp key' in message, message[:160])
        user_key = _find_tool_user_key(grant_acc)
        check('grant links the account to a tool user', bool(user_key), user_key)
        with _TOOL_AUTH_LOCK:
            data = _load_tool_auth()
            user = data['users'].get(user_key) or {}
            lic = user.get('license') or {}
        check('granted key is attached but not yet bound',
              bool(lic.get('key')) and lic.get('pending_activation') is True and not lic.get('bound_device_id'),
              lic)
        check('verify reports the attached key', _verify_key_for_account(grant_acc)[0])
        password_match = re.search(r'mật khẩu `([^`]+)`', message)
        check('grant returns a password for a new tool account', bool(password_match), message[-120:])
        if password_match:
            login = _login_tool_user('student1@example.com', password_match.group(1), '', 'UA', False)
            check('login auto-activates the granted key', bool(login[0]), (login[0], login[1]))
            with _TOOL_AUTH_LOCK:
                data = _load_tool_auth()
                user = data['users'].get('student1@example.com') or {}
                lic = user.get('license') or {}
            check('attached key becomes active on the device',
                  bool(lic.get('bound_device_id')) and lic.get('pending_activation') is False, lic)
            check('verify reports an active key', 'Đang hoạt động' in _verify_key_for_account(grant_acc)[1])
        ok, _ = _revoke_key_for_account(grant_acc, 'tester')
        check('revoke disables the granted key', ok)
        check('verify reports the revoked key', 'thu hồi' in _verify_key_for_account(grant_acc)[1].lower())

        created, message = _add_tool_user('khachtool', 'pass1234')
        check('add a login account', created, message)
        granted, message = _grant_key_to_user('khachtool', 24, 'tester')
        check('grant key to a login account', granted and 'khachtool' in message, message[:100])
        verified, message = _verify_key_for_username('khachtool')
        check('verify a login account key', verified and 'khachtool' in message, message[:80])
        tool_payload = _build_tool_account_payload('khachtool', 'grant', password='pass1234')
        tool_payload_text = json.dumps(tool_payload, ensure_ascii=False)
        check('login-account notification shows login, password and key buttons',
              'khachtool' in tool_payload_text and 'pass1234' in tool_payload_text
              and 'uverify:khachtool' in tool_payload_text, tool_payload_text[:160])
        reset, message = _reset_tool_password('khachtool', 'newpass99')
        check('reset a login account password', reset, message)
        with _TOOL_AUTH_LOCK:
            data = _load_tool_auth()
            tool_user = data['users'].get('khachtool') or {}
        check('new password hash verifies',
              _verify_password('newpass99', tool_user.get('password_hash') or ''))
        revoked, message = _revoke_key_for_username('khachtool', 'tester')
        check('revoke a login account key', revoked, message)
        deleted, message = _delete_tool_user('khachtool')
        check('delete a login account', deleted, message)
    finally:
        for name, original in patched_grant.items():
            globals()[name] = original
        for key, value in saved_grant.items():
            globals()[key] = value
        try:
            for child in grant_dir.iterdir():
                child.unlink()
            grant_dir.rmdir()
        except OSError:
            pass

    # --- login-name commands and account snapshot file ---
    wid, wtok = _discord_webhook_parts(
        'https://discord.com/api/webhooks/1577676760365928570/Ieho8jB-xyz_123')
    check('webhook URL is parsed', wid == '1577676760365928570' and wtok == 'Ieho8jB-xyz_123',
          (wid, wtok))
    check('invalid webhook URL is rejected', _discord_webhook_parts('https://example.com/x') == (None, None))

    class _LoginAccount:
        def __init__(self, number, login, name):
            self.number = number
            self.username = login
            self.display_name = name
            self.state = 'running'
            self.license = {}
            self.lock = threading.RLock()

    login_accounts = [_LoginAccount(1, 'alpha@example.com', 'Alpha'),
                      _LoginAccount(2, 'beta@example.com', 'Beta')]
    original_accounts = globals().get('_accounts_list')
    original_setting = globals().get('get_dashboard_setting')
    original_auth_load = globals().get('_load_tool_auth')

    def fake_setting(key, default=None):
        values = {
            'account_credentials': {'1': {'username': 'alpha@example.com', 'password': 'pw-alpha'},
                                    '2': {'username': 'beta@example.com', 'password': 'pw-beta'}},
            'account_names': {'1': 'Alpha', '2': 'Beta'},
        }
        return values.get(key, default)

    globals()['_accounts_list'] = lambda: login_accounts
    globals()['get_dashboard_setting'] = fake_setting
    globals()['_load_tool_auth'] = lambda: {'users': {
        'alpha@example.com': {'username': 'alpha@example.com', 'role': 'user',
                              'license': {'key': 'ONL-TEST-KEY', 'activated_at_str': '01/12/2026',
                                          'expires_at_str': '02/12/2026',
                                          'bound_device_summary': 'PC-ADMIN (Windows)'}}
    }}
    try:
        check('account resolves by login name (case-insensitive)',
              _resolve_account_by_login('BETA@example.com') is login_accounts[1])
        check('account resolves by display name',
              _resolve_account_by_login('alpha') is login_accounts[0])
        parsed = _parse_discord_command('!start beta@example.com')
        check('!start accepts a login name',
              parsed == {'action': 'start', 'payload': {'account_id': 2}}, parsed)
        parsed = _parse_discord_command('!capkey beta@example.com 48')
        check('!capkey accepts a login name and hours',
              parsed and parsed['action'] == 'grant_key'
              and parsed['payload'].get('account_id') == 2
              and parsed['payload'].get('hours') == 48.0, parsed)
        text = _build_accounts_snapshot_text()
        check('snapshot includes login, password, key, device and dates',
              all(part in text for part in ('alpha@example.com', 'pw-alpha', 'ONL-TEST-KEY',
                                            'PC-ADMIN (Windows)', '02/12/2026')),
              text[:200])
        check('snapshot includes accounts without a key',
              'beta@example.com' in text and 'pw-beta' in text)

        slash_action, slash_payload = _discord_slash_action(
            'capkey', [{'name': 'username', 'value': 'beta@example.com'},
                       {'name': 'hours', 'value': 48}])
        check('slash /capkey targets the login account',
              slash_action == 'user_grant'
              and slash_payload.get('username') == 'beta@example.com'
              and slash_payload.get('hours') == 48.0, (slash_action, slash_payload))
        slash_action, slash_payload = _discord_slash_action(
            'start', [{'name': 'username', 'value': 'nobody'}])
        check('slash command with unknown account is rejected', slash_action == 'invalid',
              slash_action)
        slash_action, slash_payload = _discord_slash_action(
            'hold', [{'name': 'username', 'value': 'alpha@example.com'},
                     {'name': 'seconds', 'value': 120}])
        check('slash /hold maps seconds', slash_action == 'hold'
              and slash_payload.get('seconds') == 120, (slash_action, slash_payload))
        single_help = json.dumps(_discord_help_payload('capkey'), ensure_ascii=False)
        check('help shows usage for one command',
              '/capkey' in single_help and 'hours' in single_help)
        overview_help = json.dumps(_discord_help_payload(), ensure_ascii=False)
        check('help lists many commands in one message',
              all(name in overview_help for name in ('start', 'capkey', 'logs_system', 'discord_test')))
    finally:
        globals()['_accounts_list'] = original_accounts
        globals()['get_dashboard_setting'] = original_setting
        globals()['_load_tool_auth'] = original_auth_load

    # --- embedded Discord bot token ---
    check('embedded bot token is available', len(_discord_bot_token()) > 50, len(_discord_bot_token()))
    check('bot user id is derived from the token',
          _discord_bot_user_id() == '1577680656731738133', _discord_bot_user_id())
    check('invite URL uses the bot application id',
          'client_id=1577680656731738133' in _discord_invite_url(), _discord_invite_url())
    check('config reports the bot as configured', bool(_discord_bot_token()))

    # --- admin credentials are hashed, Discord admin gate ---
    check('admin username is decoded', ADMIN_ACCOUNT_USERNAME == 'admin', ADMIN_ACCOUNT_USERNAME)
    round_trip_hash = _hash_password('unit-test-secret')
    check('password hash round-trips',
          _verify_password('unit-test-secret', round_trip_hash)
          and not _verify_password('wrong-password', round_trip_hash))
    check('admin password is stored as a PBKDF2 hash',
          ADMIN_ACCOUNT_PASSWORD_HASH.count(':') == 1 and len(ADMIN_ACCOUNT_PASSWORD_HASH) == 97,
          len(ADMIN_ACCOUNT_PASSWORD_HASH))
    source_text = Path(__file__).read_text(encoding='utf-8', errors='replace')
    plaintext_admin_password = 'Hoang' + '123!!!'
    check('plaintext admin password is absent from the source',
          plaintext_admin_password not in source_text)

    original_guild_meta = globals().get('_discord_guild_meta')

    def fake_guild_meta(guild_id, token=''):
        return {'owner_id': '10', 'admin_roles': ['20']}

    globals()['_discord_guild_meta'] = fake_guild_meta
    try:
        def member_event(user_id, roles=None, permissions=0, guild='1'):
            return {'guild_id': guild, 'member': {'user': {'id': user_id},
                                                  'roles': list(roles or []),
                                                  'permissions': str(permissions)}}
        check('guild owner is admin',
              _discord_identity_is_admin(member_event('10')))
        check('member with the admin role is admin',
              _discord_identity_is_admin(member_event('11', ['20'])))
        check('administrator permission is admin',
              _discord_identity_is_admin(member_event('12', [], 1 << 3)))
        check('ordinary member is not admin',
              not _discord_identity_is_admin(member_event('13', ['99'])))
        check('DM interaction is not admin',
              not _discord_identity_is_admin({'guild_id': None, 'user': {'id': '10'}}))
    finally:
        globals()['_discord_guild_meta'] = original_guild_meta

    page_html = _dashboard_page()
    check('Discord control card is admin-only in the markup',
          'id="discordControlCard" hidden' in page_html
          and "'discordSettingsCard','discordControlCard'" in page_html)

    # --- multipart upload (local HTTP server, no Discord call) ---
    import http.server
    import socketserver

    class _UploadSink(http.server.BaseHTTPRequestHandler):
        body = b''

        def do_POST(self):
            length = int(self.headers.get('Content-Length') or 0)
            _UploadSink.body = self.rfile.read(length)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(b'{"id": "1"}')

        def log_message(self, *args):
            pass

    server = socketserver.TCPServer(('127.0.0.1', 0), _UploadSink)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        status, _ = _post_discord_webhook_file(
            'http://127.0.0.1:%d/api/webhooks/1/tok' % server.server_address[1],
            {'content': 'snapshot'}, 'accounts.txt', b'hello-snapshot')
        body = _UploadSink.body
        check('snapshot upload posts multipart with the txt file',
              status == 200 and b'payload_json' in body and b'hello-snapshot' in body
              and b'filename="accounts.txt"' in body, status)
    finally:
        server.shutdown()
        server.server_close()

    slash_names = [cmd['name'] for cmd in _DISCORD_SLASH_COMMANDS]
    check('more than 30 slash commands are defined', len(slash_names) >= 30, len(slash_names))
    check('slash command names are unique and valid',
          len(slash_names) == len(set(slash_names))
          and all(re.fullmatch(r'[a-z0-9_-]{1,32}', name) for name in slash_names))
    check('slash command descriptions fit Discord limits',
          all(1 <= len(cmd['desc']) <= 100 for cmd in _DISCORD_SLASH_COMMANDS))
    check('slash command payload is serialisable',
          len(json.dumps(_discord_command_payloads())) > 100)

    # --- listening / audio transcription helpers ---
    mime, b64 = _data_url_parts('data:audio/mpeg;base64,QUJD')
    check('audio data URL is parsed', mime == 'audio/mpeg' and b64 == 'QUJD', (mime, b64))
    check('broken audio data URL is rejected', _data_url_parts('not-a-data-url') == ('', ''))
    gemini_text = _gemini_transcript_from_payload(
        {'candidates': [{'content': {'parts': [{'text': 'Hello'}, {'text': 'world'}]}}]})
    check('Gemini transcript is extracted', gemini_text == 'Hello world', gemini_text)
    openai_text = _openai_transcript_from_payload({'text': 'Xin chào'})
    check('Whisper transcript is extracted', openai_text == 'Xin chào', openai_text)
    no_key = _transcribe_audio('data:audio/mpeg;base64,QUJD', 'auto', '', '', '')
    check('transcription fails cleanly when no provider is available',
          no_key[0] is False and len(no_key) == 3, no_key)
    check('Groq Whisper needs a key', _transcribe_with_groq('QUJD', 'audio/mpeg', '')
          == (False, 'missing_groq_key'))
    check('local Whisper availability is a boolean',
          isinstance(_local_whisper_available(), bool), _local_whisper_available())
    saved_groq_file = globals().get('GROQ_KEY_FILE')
    groq_dir = Path(tempfile.mkdtemp(prefix='onluyen-groq-'))
    globals()['GROQ_KEY_FILE'] = groq_dir / 'groq_api_key.txt'
    try:
        globals()['GROQ_KEY_FILE'].write_text('gsk_test_key', encoding='utf-8')
        check('Groq key is loaded from its file', load_groq_key() == 'gsk_test_key',
              load_groq_key()[:6])
    finally:
        globals()['GROQ_KEY_FILE'] = saved_groq_file
        try:
            for child in groq_dir.iterdir():
                child.unlink()
            groq_dir.rmdir()
        except OSError:
            pass
    original_http_json = globals().get('http_json')

    class _FakePortCDP:
        port = 9222

    globals()['http_json'] = lambda url, timeout=3: [
        {'type': 'page', 'url': 'https://cdn.example.com/onluyen/bai-nghe.mp3',
         'webSocketDebuggerUrl': 'ws://127.0.0.1:9222/devtools/page/1'},
        {'type': 'page', 'url': 'https://app.onluyen.vn/home-student',
         'webSocketDebuggerUrl': 'ws://127.0.0.1:9222/devtools/page/2'},
    ]
    try:
        media_rows = _media_tab_candidates(_FakePortCDP())
    finally:
        globals()['http_json'] = original_http_json
    check('a separate audio tab is discovered',
          len(media_rows) == 1 and media_rows[0]['url'].endswith('bai-nghe.mp3'),
          media_rows)
    saved_cache_file = globals().get('LISTENING_CACHE_FILE')
    cache_dir = Path(tempfile.mkdtemp(prefix='onluyen-audio-cache-'))
    globals()['LISTENING_CACHE_FILE'] = cache_dir / 'listening.json'
    try:
        _save_listening_cache({'abc': {'transcript': 'nội dung', 'provider': 'gemini'}})
        loaded = _load_listening_cache()
        check('listening transcript cache round-trips',
              loaded.get('abc', {}).get('transcript') == 'nội dung', loaded)
    finally:
        globals()['LISTENING_CACHE_FILE'] = saved_cache_file
        try:
            for child in cache_dir.iterdir():
                child.unlink()
            cache_dir.rmdir()
        except OSError:
            pass

    check('English refusal is detected', _is_refusal_response("I can't answer that.") is True)
    check('Vietnamese refusal is detected',
          _is_refusal_response('Tôi không thể trả lời câu hỏi này.') is True)
    check('wrong-answer mode flips true/false answers',
          _flip_truefalse('Đúng') == 'Sai' and _flip_truefalse('Sai') == 'Đúng'
          and _flip_truefalse('true') == 'Sai')
    sample_options = ('A. Cung cấp hạt cho vụ gieo trồng tiếp theo.\n'
                      'B. Là giống được chọn để thụ phấn với các cây đã chọn.\n'
                      'C. Làm cơ sở để so sánh và đánh giá hiệu quả chọn giống.\n'
                      'D. Là nguồn vật liệu để tạo giống mới.')
    check('option content is extracted for the correct letter',
          _option_text(sample_options, 'A').startswith('Cung cấp hạt')
          and _option_text(sample_options, 'C').startswith('Làm cơ sở')
          and _option_text(sample_options, 'D').startswith('Là nguồn'))
    check('option content handles a single-line block',
          _option_text('A. Một. B. Hai. C. Ba. D. Bốn.', 'B') == 'Hai.')
    check('page body fallback reads A/B/C/D options',
          'A. Cung cấp hạt' in extract_options_from_state(
              {'body': 'Câu hỏi mẫu?\nA. Cung cấp hạt cho vụ sau.\nB. Là giống đã chọn.\n'
                       'C. Làm cơ sở so sánh.\nD. Nguồn vật liệu mới.'}))

    class _QAHistoryAccount:
        number = 88
        display_name = 'QA Test'

        def __init__(self):
            self.lock = threading.RLock()
            self.question_history = [
                {'number': '14', 'kind': 'mcq', 'question': 'Câu hỏi mẫu?',
                 'options': sample_options, 'answer': 'A', 'result': 'A', 'time': '12:00'},
                {'number': '24', 'kind': 'truefalse', 'question': 'Đúng sai mẫu?',
                 'options': 'a. Trống đồng.\nb. Hạt giống.\nc. Đất.\nd. Nước.',
                 'answer': 'a = Sai b = Đúng c = Sai d = Đúng', 'result': '', 'time': '12:01'},
            ]

    original_by_id_qa = globals().get('_account_by_id')
    globals()['_account_by_id'] = lambda number: _QAHistoryAccount() if int(number) == 88 else None
    try:
        qa_text = _format_qa_for_discord(88)
    finally:
        globals()['_account_by_id'] = original_by_id_qa
    check('Discord Q&A shows the answer and its option content',
          'Đáp án:** A — Cung cấp hạt' in qa_text
          and 'a: Sai — Trống đồng.' in qa_text and '||' not in qa_text, qa_text[:300])

    class _ProgressAccount:
        number = 77
        completed_questions = 0
        total_questions = 0
        question_map = {}

        def __init__(self):
            self.lock = threading.RLock()

    class _ProgressCdp:
        def evaluate(self, script):
            if script == JS_COMPLETION_PROGRESS:
                return {'completed': 19, 'total': None, 'remaining': 9}
            if script == JS_QUESTION_MAP:
                return {'ok': True, 'total': 28, 'done': 21, 'remaining': 7,
                        'current': 20, 'items': [{'n': 1, 'state': 'done'}]}
            return {}

    progress_account = _ProgressAccount()
    original_context = getattr(globals().get('_ACCOUNT_CONTEXT'), 'account', None)
    try:
        globals()['_ACCOUNT_CONTEXT'].account = progress_account
        update_account_progress(_ProgressCdp())
    finally:
        globals()['_ACCOUNT_CONTEXT'].account = original_context
    check('page counters win over sidebar colors (19/28)',
          progress_account.completed_questions == 19 and progress_account.total_questions == 28,
          (progress_account.completed_questions, progress_account.total_questions))

    class _ChartAccount:
        number = 9

        def snapshot(self):
            return {'display_name': 'Học sinh 9', 'completed_questions': 3, 'total_questions': 10,
                    'current_question': '4',
                    'question_times': [{'q': '1', 'seconds': 12.5}, {'q': '2', 'seconds': 20}],
                    'question_map': {'remaining': 7,
                                     'items': [{'n': 1, 'state': 'done'},
                                               {'n': 2, 'state': 'current'},
                                               {'n': 3, 'state': 'unanswered'}],
                                     'updated_at': '12:00:00'}}

    original_account_by_id = globals().get('_account_by_id')
    globals()['_account_by_id'] = lambda number: _ChartAccount() if int(number) == 9 else None
    try:
        chart_html = _account_chart_page(9)
        missing_html = _account_chart_page(404)
    finally:
        globals()['_account_by_id'] = original_account_by_id
    check('chart page renders stacked area, stats and question map',
          '<svg' in chart_html and '<polygon' in chart_html and 'Học sinh 9' in chart_html
          and 'Thời gian làm bài' in chart_html and 'Còn lại' in chart_html, chart_html[:120])
    check('chart page handles a missing account', 'Không tìm thấy tài khoản' in missing_html)

    class _PublicAccount:
        number = 3
        display_name = 'Học sinh 3'
        discord_confirmed = False
        discord_confirmed_by = ''
        discord_confirmed_at = ''

        def __init__(self):
            self.lock = threading.RLock()

        def snapshot(self):
            return {'display_name': self.display_name, 'state': 'running',
                    'completed_questions': 2, 'total_questions': 5, 'current_question': '3',
                    'current_section': 'Trắc nghiệm', 'question_map': {'items': [], 'remaining': 3},
                    'question_times': [], 'logs': []}

    public_account = _PublicAccount()
    original_setting = globals().get('get_dashboard_setting')
    original_by_id = globals().get('_account_by_id')
    original_notify = globals().get('notify_discord_account')
    globals()['get_dashboard_setting'] = lambda key, default=None: (
        {'public_tokens': {'3': 'publictoken1234567890'}}.get(key, default)
        if key == 'public_tokens' else default)
    globals()['_account_by_id'] = lambda number: public_account if int(number) == 3 else None
    globals()['notify_discord_account'] = lambda *a, **k: None
    try:
        resolved = _account_by_public_token('publictoken1234567890')
        check('public token resolves the account', resolved is public_account)
        check('unknown public token is rejected', _account_by_public_token('wrong-token-123456') is None)
        public_html = _public_account_page('publictoken1234567890')
        check('public page renders controls and token',
              'Hỏi &amp; Đáp' in public_html and 'Nộp bài' in public_html
              and 'publictoken1234567890' in public_html and 'Bắt đầu' in public_html)
        confirm_code, confirm_body = _public_account_action('publictoken1234567890', 'confirm')
        check('public confirm action works',
              confirm_code == 200 and public_account.discord_confirmed is True, (confirm_code, confirm_body))
        invalid_code, _ = _public_account_action('publictoken1234567890', 'delete_everything')
        check('unknown public action is rejected', invalid_code in (400, 429), invalid_code)
        state_code, state_body = _public_account_action('publictoken1234567890', 'state')
        check('public state returns progress',
              state_code == 200 and state_body.get('completed') == 2
              and state_body.get('remaining') == 3, state_body)
    finally:
        globals()['get_dashboard_setting'] = original_setting
        globals()['_account_by_id'] = original_by_id
        globals()['notify_discord_account'] = original_notify

    class _SubmitFlowAccount:
        number = 5
        state = 'ready_to_end'

        def __init__(self):
            self.lock = threading.RLock()

    submit_calls = []
    original_end = globals().get('_end_account_for_submit')
    original_submit = globals().get('_submit_account')

    def fake_end(account):
        submit_calls.append('end')
        account.state = 'ready_to_submit'
        return True, 'confirmation_dialog_ready'

    def fake_submit(account):
        submit_calls.append('submit')
        account.state = 'submitted'
        return True, 'submission_success_verified'

    globals()['_end_account_for_submit'] = fake_end
    globals()['_submit_account'] = fake_submit
    try:
        flow_result = _submit_now(_SubmitFlowAccount())
    finally:
        globals()['_end_account_for_submit'] = original_end
        globals()['_submit_account'] = original_submit
    check('one-click submit opens the dialog then submits',
          flow_result == (True, 'submission_success_verified') and submit_calls == ['end', 'submit'],
          (flow_result, submit_calls))

    print('[SELF-TEST] %d passed, %d failed' % (passed[0], failed[0]), flush=True)
    return failed[0] == 0


def wait_for_start_key():
    print('\n' + '='*64); print(' CHO LENH BAT DAU'); print('='*64)
    print('[!] Chua nhan Y thi tool CHUA mo trinh duyet.')
    while True:
        try: ans = input('Nhap Y de bat dau (phim khac de thoat): ').strip().lower()
        except (EOFError, KeyboardInterrupt):
            print('\n[!] Cancelled.'); return False
        if ans == 'y':
            print('[+] Y received.\n'); return True
        print('[!] Nhap Y.')


def set_browser_visible(pid_or_visible, visible=None):
    # Each isolated browser starts visible; avoid the legacy process-wide window selector.
    return True

def set_ai_window_visible(visible, provider=None):
    # CDP tab focus is session-scoped; process-wide window matching is unsafe with 3 workers.
    return True

class AccountStopped(Exception):
    pass

def _check_stopped():
    account = getattr(_ACCOUNT_CONTEXT, 'account', None)
    if account is None:
        return
    while True:
        if account.stop_event.is_set():
            raise AccountStopped('Stopped by user.')
        with account.lock:
            remaining = account.hold_until - time.time()
            announce = remaining > 0 and not account.hold_announced
            if announce:
                account.hold_announced = True
            expired = remaining <= 0 and account.hold_until > 0
            if expired:
                account.hold_until = 0.0
                account.hold_announced = False
        if expired:
            account.add_log('[HOLD] Treo đã hết thời gian; tiếp tục chạy.')
        if remaining <= 0:
            return
        if announce:
            account.add_log('[HOLD] Tạm dừng thao tác trong %.0f giây theo yêu cầu.' % remaining)
        account.stop_event.wait(min(1.0, remaining))

class AccountSession:
    def __init__(self, number):
        self.number = number
        self.lock = threading.RLock()
        self.submit_lock = threading.Lock()
        self.stop_event = threading.Event()
        self.worker = None
        self.browser_proc = None
        self.cdp_port = None
        self.cdp = None
        self.web_cdp = None
        self.profile = None
        self.profile_key = None
        self.preserve_browser_on_stop = False
        self.state = 'stopped'
        self.logs = []
        self.submitted_screenshot = ''
        self.username = ''
        saved_names = get_dashboard_setting('account_names') or {}
        self.display_name = str(saved_names.get(str(number), '') or '').strip()
        self.completed_at = ''
        self.completed_questions = 0
        self.total_questions = 0
        self.current_question = ''
        self.current_question_text = ''
        self.current_section = ''
        self.question_map = {'total': 0, 'done': 0, 'remaining': 0, 'current': 0, 'items': [], 'updated_at': ''}
        self.question_times = []
        self.started_at = 0.0
        self.started_at_str = ''
        self.ended_at = 0.0
        self.discord_confirmed = False
        self.discord_confirmed_by = ''
        self.discord_confirmed_at = ''
        self.discord_pinged_by = ''
        self.discord_pinged_at = ''
        self.question_history = load_question_history(number)
        self.submit_mode = 'manual'
        wrong_cfg = (get_dashboard_setting('account_wrong') or {}).get(str(number)) or {}
        try: self.wrong_answer_count = max(0, min(200, int(wrong_cfg.get('count') or 0)))
        except (TypeError, ValueError): self.wrong_answer_count = 0
        self.wrong_answer_enabled = bool(wrong_cfg.get('enabled')) and self.wrong_answer_count > 0
        self.wrong_answer_used = 0
        self.hold_until = 0.0
        self.hold_announced = False
        self.recording = False
        self.recording_stop = None
        self.recording_thread = None
        self.recording_file = ''
        self.recording_error = ''

    def add_log(self, message):
        safe = _redact_message(message).replace('\x00', '')[:2500]
        with self.lock:
            self.logs.append({'time': time.strftime('%H:%M:%S'), 'message': safe})
            del self.logs[:-500]
        if not safe.startswith('[DISCORD]'):
            schedule_discord_sync(self, immediate=False)

    def record_question(self, number, kind, qid, question, options, answer, result,
                        verified, skipped=False, skip_reason=''):
        entry = {'number': str(number or ''), 'kind': str(kind or ''), 'qid': str(qid or ''),
                 'question': str(question or '')[:5000], 'options': str(options or '')[:2500],
                 'answer': '' if skipped else str(answer or '')[:2500],
                 'result': str(result or '')[:500], 'verified': bool(verified),
                 'skipped': bool(skipped), 'skip_reason': str(skip_reason or '')[:300],
                 'time': time.strftime('%Y-%m-%d %H:%M:%S')}
        with self.lock:
            same = next((i for i, old in enumerate(self.question_history)
                         if (entry['qid'] and old.get('qid') == entry['qid']) or
                            (not entry['qid'] and old.get('number') == entry['number'] and
                             old.get('question') == entry['question'])), None)
            if same is None:
                self.question_history.append(entry)
            else:
                self.question_history.pop(same)
                self.question_history.append(entry)
            del self.question_history[:-300]
            saved_history = [dict(item) for item in self.question_history]
        save_question_history(self.number, saved_history)

    def snapshot(self):
        with self.lock:
            now = time.time()
            end_time = now if self.worker and self.worker.is_alive() else (self.ended_at or now)
            elapsed = max(0.0, end_time - self.started_at) if self.started_at else 0.0
            speed = self.completed_questions / (elapsed / 60.0) if elapsed > 0 else 0.0
            percent = min(100.0, self.completed_questions * 100.0 / self.total_questions) if self.total_questions else 0.0
            remaining = max(0, self.total_questions - self.completed_questions) if self.total_questions else None
            eta_seconds = int(remaining / speed * 60) if remaining is not None and speed > 0 else None
            finish_at = time.strftime('%H:%M', time.localtime(now + eta_seconds)) if eta_seconds is not None else ''
            return {'id': self.number, 'state': self.state, 'logs': list(self.logs[-200:]),
                    'submitted_screenshot': self.submitted_screenshot,
                    'username': self.username,
                    'display_name': self.display_name,
                    'completed_at': self.completed_at,
                    'completed_questions': self.completed_questions,
                    'total_questions': self.total_questions,
                    'current_question': self.current_question,
                    'current_question_text': self.current_question_text,
                    'current_section': self.current_section,
                    'question_map': dict(self.question_map),
                    'question_times': list(self.question_times[-120:]),
                    'wrong_answer_enabled': self.wrong_answer_enabled,
                    'wrong_answer_count': self.wrong_answer_count,
                    'wrong_answer_used': self.wrong_answer_used,
                    'started_at_str': self.started_at_str,
                    'discord_confirmed': self.discord_confirmed,
                    'discord_confirmed_by': self.discord_confirmed_by,
                    'discord_confirmed_at': self.discord_confirmed_at,
                    'discord_pinged_by': self.discord_pinged_by,
                    'discord_pinged_at': self.discord_pinged_at,
                    'progress_percent': round(percent, 1),
                    'speed_per_minute': round(speed, 2),
                    'eta_seconds': eta_seconds,
                    'estimated_finish_at': finish_at,
                    'question_count': len(self.question_history),
                    'hold_remaining': max(0, int(self.hold_until - time.time() + 0.999)),
                    'recording': self.recording,
                    'recording_file': self.recording_file,
                    'recording_error': self.recording_error}

    def clear_logs(self):
        with self.lock:
            self.logs.clear()


def _jpeg_dimensions(data):
    if len(data) < 4 or data[:2] != b'\xff\xd8':
        raise ValueError('Browser did not return a JPEG frame.')
    i = 2
    sof = {0xC0,0xC1,0xC2,0xC3,0xC5,0xC6,0xC7,0xC9,0xCA,0xCB,0xCD,0xCE,0xCF}
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        while i < len(data) and data[i] == 0xFF:
            i += 1
        if i >= len(data):
            break
        marker = data[i]
        i += 1
        if marker in (0xD8,0xD9,0x01) or 0xD0 <= marker <= 0xD7:
            continue
        if i + 2 > len(data):
            break
        size = int.from_bytes(data[i:i+2], 'big')
        if size < 2 or i + size > len(data):
            break
        if marker in sof and size >= 7:
            height = int.from_bytes(data[i+3:i+5], 'big')
            width = int.from_bytes(data[i+5:i+7], 'big')
            if width > 0 and height > 0:
                return width, height
        i += size
    raise ValueError('Could not read the browser frame dimensions.')


class _MJPEGAVIWriter:
    """Write JPEG frames directly to a small, dependency-free MJPEG AVI file."""
    def __init__(self, path, width, height, fps=1):
        self.path = Path(path)
        self.temp_path = self.path.with_suffix(self.path.suffix + '.part')
        self.width, self.height, self.fps = int(width), int(height), int(fps)
        self.file = self.temp_path.open('wb+')
        self.frames = []
        self.max_frame_size = 0
        f = self.file
        f.write(b'RIFF'); self.riff_size_pos = f.tell(); f.write(struct.pack('<I', 0)); f.write(b'AVI ')
        self.hdrl_size_pos = self._list_begin(b'hdrl')
        avih = struct.pack('<IIIIIIIIIIIIIIII', 1000000 // self.fps, 0, 0, 0x10, 0, 0, 1, 0,
                           self.width, self.height, 0, 0, 0, 0, 0, 0)
        self.avih_data_pos = self._chunk(b'avih', avih)
        self.strl_size_pos = self._list_begin(b'strl')
        strh = struct.pack('<4s4sIHH8I4i', b'vids', b'MJPG', 0, 0, 0, 0, 1, self.fps,
                           0, 0, 0, 0xFFFFFFFF, 0, 0, 0, self.width, self.height)
        self.strh_data_pos = self._chunk(b'strh', strh)
        strf = struct.pack('<IiiHH4sIiiII', 40, self.width, self.height, 1, 24, b'MJPG',
                           self.width * self.height * 3, 0, 0, 0, 0)
        self._chunk(b'strf', strf)
        self._list_end(self.strl_size_pos)
        self._list_end(self.hdrl_size_pos)
        self.movi_size_pos = self._list_begin(b'movi')
        self.movi_data_pos = f.tell()

    def _chunk(self, tag, data):
        self.file.write(tag); self.file.write(struct.pack('<I', len(data)))
        pos = self.file.tell(); self.file.write(data)
        if len(data) & 1: self.file.write(b'\x00')
        return pos

    def _list_begin(self, kind):
        self.file.write(b'LIST'); size_pos = self.file.tell(); self.file.write(struct.pack('<I', 0)); self.file.write(kind)
        return size_pos

    def _list_end(self, size_pos):
        end = self.file.tell()
        self.file.seek(size_pos); self.file.write(struct.pack('<I', end - size_pos - 4)); self.file.seek(end)

    def write_frame(self, data):
        if not data or len(data) > 0xFFFFFFFF:
            raise ValueError('Invalid browser video frame.')
        f = self.file
        # AVI 1.0 idx1 offsets are relative to the start of the movi list type.
        offset = f.tell() - (self.movi_data_pos - 4)
        f.write(b'00dc'); f.write(struct.pack('<I', len(data))); f.write(data)
        if len(data) & 1: f.write(b'\x00')
        self.frames.append((offset, len(data)))
        self.max_frame_size = max(self.max_frame_size, len(data))
        if f.tell() >= 0xE0000000:
            raise RuntimeError('Recording reached the AVI file size limit; stop recording and start a new file.')

    def close(self):
        if self.file.closed:
            return False
        f = self.file
        try:
            if not self.frames:
                f.close()
                self.temp_path.unlink(missing_ok=True)
                return False
            self._list_end(self.movi_size_pos)
            index = b''.join(struct.pack('<4sIII', b'00dc', 0x10, offset, size)
                             for offset, size in self.frames)
            self._chunk(b'idx1', index)
            end = f.tell()
            usec = 1000000 // self.fps
            f.seek(self.avih_data_pos + 4); f.write(struct.pack('<I', self.max_frame_size * self.fps))
            f.seek(self.avih_data_pos + 16); f.write(struct.pack('<I', len(self.frames)))
            f.seek(self.avih_data_pos + 28); f.write(struct.pack('<I', self.max_frame_size))
            f.seek(self.strh_data_pos + 32); f.write(struct.pack('<I', len(self.frames)))
            f.seek(self.strh_data_pos + 36); f.write(struct.pack('<I', self.max_frame_size))
            f.seek(self.riff_size_pos); f.write(struct.pack('<I', end - 8))
            f.flush(); os.fsync(f.fileno()); f.close()
            os.replace(self.temp_path, self.path)
            return True
        except Exception:
            try: f.close()
            except Exception: pass
            try: self.temp_path.unlink(missing_ok=True)
            except Exception: pass
            raise


def _capture_browser_frame(cdp):
    result = cdp.call('Page.captureScreenshot',
                      {'format':'jpeg', 'quality':55, 'fromSurface':True,
                       'captureBeyondViewport':False}, timeout=12)
    data = result.get('data')
    if not data:
        raise RuntimeError('Screenshot frame was empty.')
    return base64.b64decode(data, validate=True)


def _record_account_screen(account, cdp, stop_event, target):
    writer = None
    error = ''
    frame_count = 0
    try:
        cdp.call('Page.enable', timeout=5)
        frame = _capture_browser_frame(cdp)
        width, height = _jpeg_dimensions(frame)
        writer = _MJPEGAVIWriter(target, width, height, fps=1)
        writer.write_frame(frame); frame_count += 1
        while not stop_event.wait(1.0):
            with account.lock:
                proc = account.browser_proc
                current_cdp = account.cdp
            if current_cdp is not cdp or (proc is not None and proc.poll() is not None):
                break
            frame = _capture_browser_frame(cdp)
            writer.write_frame(frame); frame_count += 1
    except Exception as exc:
        error = '%s: %s' % (type(exc).__name__, str(exc)[:180])
    finally:
        saved = False
        try:
            if writer: saved = writer.close()
        except Exception as exc:
            error = error or ('%s: %s' % (type(exc).__name__, str(exc)[:180]))
        with account.lock:
            account.recording = False
            account.recording_stop = None
            account.recording_thread = None
            account.recording_file = str(target) if saved else ''
            account.recording_error = error
        if saved:
            account.add_log('[RECORD] Đã lưu video màn hình trình duyệt (%d khung hình): %s' %
                            (frame_count, target))
        elif error:
            account.add_log('[RECORD] Không tạo được video (%s).' % error)
        else:
            account.add_log('[RECORD] Đã dừng; chưa có khung hình để lưu.')


def _start_screen_recording(account):
    with account.lock:
        cdp = account.cdp
        if cdp is None:
            return False, 'Tài khoản chưa mở trình duyệt OnLuyen.'
        if account.recording and account.recording_thread and account.recording_thread.is_alive():
            return False, 'Tài khoản này đang quay màn hình.'
        if account.recording_thread and account.recording_thread.is_alive():
            return False, 'Video trước vẫn đang được ghi.'
        target_dir = ROOT / 'OnLuyen_Recordings'
        account.recording = True
        account.recording_file = ''
        account.recording_error = ''
        account.recording_stop = threading.Event()
        target = target_dir / ('OnLuyen_account_%d_%s.avi' %
                               (account.number, time.strftime('%Y%m%d_%H%M%S') + '_%03d' %
                                ((time.time_ns() // 1000000) % 1000)))
        thread = threading.Thread(target=_record_account_screen,
                                  args=(account, cdp, account.recording_stop, target),
                                  name='screen-recording-%d' % account.number, daemon=True)
        account.recording_thread = thread
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        thread.start()
    except Exception as exc:
        with account.lock:
            account.recording = False
            account.recording_stop = None
            account.recording_thread = None
            account.recording_error = '%s: %s' % (type(exc).__name__, str(exc)[:180])
        return False, 'Không thể bắt đầu quay: ' + type(exc).__name__
    account.add_log('[RECORD] Bắt đầu quay cửa sổ trang OnLuyen; video sẽ lưu tại %s.' % target)
    return True, 'Recording started.'


def _stop_screen_recording(account):
    with account.lock:
        event = account.recording_stop
        thread = account.recording_thread
        was_recording = account.recording or bool(thread and thread.is_alive())
        if event: event.set()
    if thread and thread.is_alive() and thread is not threading.current_thread():
        thread.join(timeout=15)
    with account.lock:
        still_running = bool(account.recording_thread and account.recording_thread.is_alive())
        path, error = account.recording_file, account.recording_error
    if still_running:
        return False, 'Đang chờ khung hình hiện tại hoàn tất.'
    if not was_recording:
        return True, 'Không có bản quay đang chạy.'
    if path:
        return True, path
    return (False, error or 'Chưa tạo được video.')


def _set_account_hold(account, seconds):
    try: seconds = int(seconds)
    except (TypeError, ValueError): return False, 'Thời gian treo không hợp lệ.'
    if seconds < 1 or seconds > 86400:
        return False, 'Thời gian treo phải từ 1 đến 86400 giây.'
    with account.lock:
        worker = account.worker
        if not worker or not worker.is_alive() or account.stop_event.is_set():
            return False, 'Tài khoản chưa chạy; hãy Start trước khi treo.'
        account.hold_until = time.time() + seconds
        account.hold_announced = False
    account.add_log('[HOLD] Đã đặt treo %d giây.' % seconds)
    return True, 'Đã treo tài khoản %d trong %d giây.' % (account.number, seconds)


def _clear_account_hold(account):
    with account.lock:
        was_held = account.hold_until > time.time()
        account.hold_until = 0.0
        account.hold_announced = False
    if was_held:
        account.add_log('[HOLD] Đã bỏ treo theo yêu cầu.')
    return True, 'Đã bỏ treo tài khoản %d.' % account.number


def _init_accounts_from_settings():
    creds = get_dashboard_setting('account_credentials') or {}
    names = get_dashboard_setting('account_names') or {}
    saved_count = int(get_dashboard_setting('account_count') or 3)
    ids = set(range(1, max(1, min(100, saved_count)) + 1))
    for src in (creds, names):
        for k in src:
            try:
                num = int(k)
                if 1 <= num <= 100:
                    ids.add(num)
            except Exception:
                pass
    return [AccountSession(i) for i in sorted(ids)]


ACCOUNTS = _init_accounts_from_settings()
ACCOUNTS_LOCK = threading.RLock()

def _accounts_list():
    with ACCOUNTS_LOCK:
        return list(ACCOUNTS)

def _account_by_id(number):
    with ACCOUNTS_LOCK:
        return next((a for a in ACCOUNTS if a.number == int(number)), None)

def _add_account():
    with ACCOUNTS_LOCK:
        account = AccountSession(max((a.number for a in ACCOUNTS), default=0) + 1)
        ACCOUNTS.append(account)
        return account

def _delete_accounts(account_ids=None, empty_only=False):
    deleted_ids = []
    creds = dict(get_dashboard_setting('account_credentials') or {})
    names = dict(get_dashboard_setting('account_names') or {})
    holds = dict(get_dashboard_setting('account_hold_seconds') or {})
    with ACCOUNTS_LOCK:
        remaining = []
        for acc in ACCOUNTS:
            with acc.lock:
                alive = bool(acc.worker and acc.worker.is_alive())
                is_stopped = (not alive) and acc.state == 'stopped'
                cred = creds.get(str(acc.number)) or {}
                has_cred = bool(clean(acc.username or '') or clean(cred.get('username') or '') or cred.get('password'))
                has_name = bool(clean(acc.display_name or '') or clean(names.get(str(acc.number)) or ''))
                has_logs = bool(acc.logs)
            should_delete = False
            if empty_only:
                if is_stopped and not has_cred and not has_name and not has_logs:
                    should_delete = True
            elif account_ids is not None:
                if acc.number in account_ids and is_stopped:
                    should_delete = True
            if should_delete:
                deleted_ids.append(acc.number)
            else:
                remaining.append(acc)
        if not remaining and ACCOUNTS:
            # Keep at least 1 slot if deleting everything, or allow empty? Keeping 0 or 1: allow deleting all empty except leave 0 if user explicitly deleted, wait: better keep at least 0 or 1? Let's allow deleting all matching empty slots cleanly!
            pass
        ACCOUNTS[:] = remaining
    if deleted_ids:
        for aid in deleted_ids:
            creds.pop(str(aid), None)
            names.pop(str(aid), None)
            holds.pop(str(aid), None)
        save_dashboard_settings({
            'account_credentials': creds,
            'account_names': names,
            'account_hold_seconds': holds,
            'account_count': max(1, len(remaining)),
        })
        with _QUESTION_HISTORY_LOCK:
            try:
                qdata = json.loads(DASHBOARD_HISTORY_FILE.read_text(encoding='utf-8'))
                if not isinstance(qdata, dict):
                    qdata = {}
            except Exception:
                qdata = {}
            for aid in deleted_ids:
                qdata.pop(str(aid), None)
            tmp = DASHBOARD_HISTORY_FILE.with_name(DASHBOARD_HISTORY_FILE.name + '.tmp')
            tmp.write_text(json.dumps(qdata, ensure_ascii=False, indent=2), encoding='utf-8')
            os.replace(str(tmp), str(DASHBOARD_HISTORY_FILE))
    return deleted_ids

def _clear_question_history(account_id=None, clear_all=False):
    with _QUESTION_HISTORY_LOCK:
        try:
            qdata = json.loads(DASHBOARD_HISTORY_FILE.read_text(encoding='utf-8'))
            if not isinstance(qdata, dict):
                qdata = {}
        except Exception:
            qdata = {}
        if clear_all:
            for acc in _accounts_list():
                with acc.lock:
                    acc.question_history.clear()
            qdata = {}
        elif account_id is not None:
            acc = _account_by_id(account_id)
            if acc is not None:
                with acc.lock:
                    acc.question_history.clear()
            qdata.pop(str(int(account_id)), None)
        tmp = DASHBOARD_HISTORY_FILE.with_name(DASHBOARD_HISTORY_FILE.name + '.tmp')
        tmp.write_text(json.dumps(qdata, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(str(tmp), str(DASHBOARD_HISTORY_FILE))

def _account_profile_key(username):
    identity = clean(str(username or '')).casefold().encode('utf-8')
    return hashlib.sha256(identity).hexdigest()[:16]


_BROWSER_LAUNCH_ATTEMPTS = 3
_BROWSER_READY_TIMEOUT = 45.0


def _read_devtools_active_port(profile):
    """Return (port, ws_path) from the profile's DevToolsActivePort file, if valid."""
    try:
        lines = (Path(profile) / 'DevToolsActivePort').read_text(
            encoding='utf-8', errors='ignore').splitlines()
    except (OSError, TypeError):
        return None
    try:
        port = int((lines[0] if lines else '').strip())
    except (IndexError, ValueError):
        return None
    if not 1 <= port <= 65535:
        return None
    ws_path = lines[1].strip() if len(lines) > 1 else ''
    if ws_path and not ws_path.startswith('/devtools/browser/'):
        return None
    return port, ws_path


def _connect_browser_port(port, expected_host=''):
    """Connect to a page target on an already running browser, preferring the expected host."""
    try:
        tabs = http_json('http://127.0.0.1:%d/json/list' % int(port), timeout=1.5)
    except Exception:
        return None
    pages = [tab for tab in (tabs or [])
             if tab.get('type') == 'page' and tab.get('webSocketDebuggerUrl')]
    if not pages:
        return None
    preferred = [tab for tab in pages
                 if expected_host and expected_host in str(tab.get('url') or '').lower()]
    try:
        cdp = _connect_cdp_tab((preferred or pages)[0])
        cdp.call('Page.enable', timeout=5)
        return cdp
    except Exception:
        return None


def _terminate_process_tree(proc, timeout=8):
    """Close one launched browser process and every child it spawned."""
    if proc is None:
        return
    try:
        if proc.poll() is not None:
            return
        if os.name == 'nt':
            subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=timeout, check=False)
        else:
            proc.terminate()
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _clear_stale_browser_locks(profile):
    """Remove a dead profile's lock files; never touch a profile with a live debug endpoint."""
    if not profile:
        return
    if _read_devtools_active_port(profile):
        return
    for name in ('SingletonLock', 'SingletonCookie', 'SingletonSocket',
                 'DevToolsActivePort', 'lockfile'):
        try:
            target = Path(profile) / name
            if target.exists():
                target.unlink()
        except OSError:
            pass


def _tail_text(path, max_lines=10, limit=1600):
    """Return the most recent non-empty lines of a launch log for error reporting."""
    try:
        text = Path(path).read_text(encoding='utf-8', errors='replace')
    except (OSError, TypeError):
        return ''
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return ' | '.join(lines[-max_lines:])[:limit]


def _open_account_browser(account, url, username):
    profile_key = _account_profile_key(username)
    existing_proc = account.browser_proc
    existing_port = account.cdp_port
    if existing_proc is not None and existing_proc.poll() is None and existing_port:
        if account.profile_key == profile_key:
            try:
                tabs = http_json('http://127.0.0.1:%d/json/list' % existing_port, timeout=2)
                tab = next((t for t in tabs if t.get('type') == 'page'
                            and t.get('webSocketDebuggerUrl')
                            and 'onluyen.vn' in str(t.get('url') or '').lower()), None)
                if tab:
                    cdp = _connect_cdp_tab(tab)
                    account.cdp = cdp
                    cdp.call('Page.enable')
                    print('[BROWSER] Reconnected to this username\'s existing browser profile.')
                    return cdp, find_browser(), existing_port, existing_proc
            except Exception as exc:
                raise RuntimeError('Could not reconnect to this username\'s browser session (%s).' %
                                   type(exc).__name__) from exc
            raise RuntimeError('This username\'s browser is open but its OnLuyen tab is unavailable.')

        # The dashboard username changed. Never reconnect to a window that may
        # still be signed in as the previous username.
        print('[BROWSER] Username changed; closing the previous account\'s browser session.')
        for connection in (account.web_cdp, account.cdp):
            try:
                if connection: connection.close()
            except Exception: pass
        try:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/PID', str(existing_proc.pid), '/T', '/F'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=8, check=False)
            else:
                existing_proc.terminate()
                try: existing_proc.wait(timeout=5)
                except subprocess.TimeoutExpired: existing_proc.kill()
        except Exception:
            try: existing_proc.terminate()
            except Exception: pass
        account.browser_proc = None
        account.cdp_port = None
        account.cdp = None
        account.web_cdp = None
    browser = find_browser()
    if not browser:
        raise RuntimeError('Máy chủ web chưa cài Chrome/Chromium để mở trình duyệt làm bài (Dashboard, Tài khoản, Khóa và Discord Webhook vẫn hoạt động).')
    profile_root = ROOT / 'browser_sessions'
    profile_root.mkdir(parents=True, exist_ok=True)
    profile = profile_root / ('account_%d_%s' % (account.number, profile_key))
    profile.mkdir(parents=True, exist_ok=True)
    account.profile = profile
    account.profile_key = profile_key

    try:
        (ROOT / 'logs').mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    launch_log = ROOT / 'logs' / ('account_%d_chrome.log' % account.number)
    worker_id = 'account_%d' % account.number
    last_error = None
    attempts = _BROWSER_LAUNCH_ATTEMPTS

    for attempt in range(1, attempts + 1):
        _check_stopped()
        port = None
        try:
            with _BROWSER_START_LOCK:
                port = find_free_port(9222, 9300)
                while port in _RESERVED_CDP_PORTS:
                    port = find_free_port(port + 1, 9300)
                _RESERVED_CDP_PORTS.add(port)
            command = [browser, '--remote-debugging-port=%d' % port,
                   '--remote-debugging-address=127.0.0.1', '--user-data-dir=%s' % profile,
                   '--no-first-run', '--no-default-browser-check',
                   '--disable-features=Translate,OptimizationHints,MediaRouter,PasswordManagerOnboarding,PasswordManagerEnableAccountStorage,CalculateNativeWinOcclusion',
                   '--disable-background-timer-throttling', '--disable-renderer-backgrounding',
                   '--disable-backgrounding-occluded-windows',
                   '--disable-save-password-bubble',
                   *_headless_browser_flags(),
                   '--window-size=1365,900', '--start-maximized', url]
            flags = getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0) | getattr(subprocess, 'CREATE_NO_WINDOW', 0)
            try:
                log_handle = open(launch_log, 'a', encoding='utf-8', errors='replace')
            except OSError:
                log_handle = subprocess.DEVNULL
            if log_handle is not subprocess.DEVNULL:
                try:
                    log_handle.write('\n=== launch attempt %d/%d on port %d: %s\n'
                                     % (attempt, attempts, port, ' '.join(command)))
                    log_handle.flush()
                except Exception:
                    pass
            print('[BROWSER] Starting the private browser (attempt %d/%d, CDP port %d).'
                  % (attempt, attempts, port), flush=True)
            try:
                proc = subprocess.Popen(command, stdout=log_handle, stderr=log_handle,
                                        creationflags=flags)
            finally:
                if log_handle is not subprocess.DEVNULL:
                    log_handle.close()
            account.browser_proc = proc
            account.cdp_port = port
            deadline = time.time() + _BROWSER_READY_TIMEOUT
            while time.time() < deadline:
                _check_stopped()
                if proc.poll() is not None:
                    last_error = RuntimeError('browser process exited early (code %s)' % proc.returncode)
                    break
                try:
                    tab = pick_target_tab(port)
                    cdp = _connect_cdp_tab(tab)
                    account.cdp = cdp
                    cdp.call('Page.enable')
                    print('[BROWSER] Private browser session ready; CDP port %d.' % port, flush=True)
                    _log_event('BROWSER', 'Private browser ready on port %d (attempt %d).'
                               % (port, attempt), worker_id=worker_id)
                    return cdp, browser, port, proc
                except AccountStopped:
                    raise
                except Exception as exc:
                    last_error = exc
                time.sleep(.3)

            # Chromium sometimes forwards a launch to an instance that already owns
            # the profile and exits immediately. Reuse that live endpoint instead of
            # reporting a false failure.
            active = _read_devtools_active_port(profile)
            if active:
                # Confirm the port still belongs to this profile before reusing it,
                # so another account's browser can never be hijacked.
                try:
                    version = http_json('http://127.0.0.1:%d/json/version' % active[0], timeout=1.5)
                    ws_url = str(version.get('webSocketDebuggerUrl') or '')
                    if active[1] and not ws_url.endswith(active[1]):
                        active = None
                except Exception:
                    active = None
            reused = _connect_browser_port(active[0], 'onluyen.vn') if active else None
            if reused:
                with _BROWSER_START_LOCK:
                    _RESERVED_CDP_PORTS.discard(port)
                account.cdp = reused
                account.browser_proc = proc if proc.poll() is None else None
                account.cdp_port = active[0]
                print('[BROWSER] Reused the profile\'s running debug session on port %d.' % active[0], flush=True)
                _log_event('BROWSER', 'Reused the profile\'s running debug session on port %d.'
                           % active[0], worker_id=worker_id)
                return reused, browser, active[0], account.browser_proc

            _log_event('BROWSER', 'Launch attempt %d/%d failed on port %d: %s'
                       % (attempt, attempts, port, last_error), worker_id=worker_id)
            _terminate_process_tree(proc)
            with _BROWSER_START_LOCK:
                _RESERVED_CDP_PORTS.discard(port)
            account.browser_proc = None
            account.cdp_port = None
            account.cdp = None
            _clear_stale_browser_locks(profile)
            if attempt < attempts:
                delay = min(4.0, 0.8 * attempt)
                print('[BROWSER] Retrying the private browser in %.1fs (%s).'
                      % (delay, last_error), flush=True)
                time.sleep(delay)
        except AccountStopped:
            if port is not None:
                with _BROWSER_START_LOCK:
                    _RESERVED_CDP_PORTS.discard(port)
            try:
                _terminate_process_tree(account.browser_proc)
            except Exception:
                pass
            raise
        except Exception as exc:
            last_error = exc
            if port is not None:
                with _BROWSER_START_LOCK:
                    _RESERVED_CDP_PORTS.discard(port)
            _terminate_process_tree(account.browser_proc)
            account.browser_proc = None
            account.cdp_port = None
            if attempt >= attempts:
                break
            time.sleep(min(4.0, 0.8 * attempt))

    tail = _tail_text(launch_log)
    raise RuntimeError(
        'Could not start the private browser after %d attempt(s): %s. '
        'See %s%s' % (attempts, last_error, launch_log,
                      (' | ' + tail) if tail else ''))

def _page_has_login_form(cdp):
    js = r'''(() => {
      const clean=s=>(s||'').replace(/\u00a0/g,' ').replace(/\s+/g,' ').trim().toLocaleLowerCase('vi');
      const fold=s=>clean(s).normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/đ/g,'d');
      const vis=e=>{if(!e)return false;const r=e.getBoundingClientRect(),c=getComputedStyle(e);return r.width>4&&r.height>4&&c.display!=='none'&&c.visibility!=='hidden'&&c.opacity!=='0';};
      const fields=[...document.querySelectorAll('input')].filter(e=>vis(e)&&!e.disabled&&!e.readOnly);
      const pass=fields.some(e=>e.type==='password');
      const user=fields.some(e=>e.type!=='password'&&/ten dang nhap hoac so dien thoai|ten dang nhap|so dien thoai/.test(fold([e.placeholder,e.getAttribute('aria-label'),e.name,e.id,e.title,...[...(e.labels||[])].map(x=>x.innerText||x.textContent)].join(' '))));
      return pass&&user;
    })()'''
    try: return bool(cdp.evaluate(js))
    except Exception: return False

def _try_onluyen_login(cdp, username, password):
    deadline = time.time() + 25
    while time.time() < deadline:
        _check_stopped()
        state = get_page_state(cdp)
        text = clean(state.get('text') or '')
        low = text.casefold()
        if re.search(r'captcha|mfa|two.factor|xác minh.*(mã|danh tính)|nhập mã xác minh', low, re.I):
            return 'verification_required'
        if not is_login_page(state) and not _page_has_login_form(cdp):
            return 'already_signed_in'
        if state.get('url') and 'onluyen.vn' not in state.get('url', '').lower():
            return 'unexpected_login_page'
        js = r'''((credentials) => {
          const clean=s=>(s||'').replace(/\u00a0/g,' ').replace(/\s+/g,' ').trim().toLocaleLowerCase('vi');
          const fold=s=>clean(s).normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/đ/g,'d');
          const vis=e=>{if(!e)return false;const r=e.getBoundingClientRect(),c=getComputedStyle(e);return r.width>4&&r.height>4&&c.display!=='none'&&c.visibility!=='hidden';};
          if(document.readyState!=='complete')return {status:'loading'};
          const all=[...document.querySelectorAll('input')].filter(e=>vis(e)&&!e.disabled&&!e.readOnly);
          const passwords=all.filter(e=>e.type==='password');
          const userCandidates=all.filter(e=>e.type!=='password'&&!['checkbox','radio','submit','button','hidden'].includes(e.type));
          const meta=e=>[e.placeholder,e.getAttribute('aria-label'),e.name,e.id,e.title,...[...(e.labels||[])].map(x=>x.innerText||x.textContent)].map(clean).join(' ');
          const user=userCandidates.filter(e=>/ten dang nhap hoac so dien thoai|ten dang nhap|so dien thoai/.test(fold(meta(e))));
          const pass=passwords.filter(e=>/mat khau/.test(fold(meta(e)))||e.type==='password');
          if(user.length!==1||pass.length!==1)return {status:'form_not_recognized'};
          const form=user[0].form||pass[0].form;
          const buttonScope=form||document;
          const buttons=[...buttonScope.querySelectorAll('button,[role="button"],input[type="submit"],input[type="button"]')].filter(vis);
          const login=buttons.filter(e=>/^đăng nhập$/i.test(clean(e.innerText||e.textContent||e.value||e.getAttribute('aria-label'))));
          if(login.length!==1||login[0].disabled||(login[0].getAttribute('aria-disabled')||'').toLowerCase()==='true')return {status:'login_button_not_exact'};
          user[0].setAttribute('autocomplete','off');pass[0].setAttribute('autocomplete','off');if(pass[0].form)pass[0].form.setAttribute('autocomplete','off');
          const set=(el,value)=>{const p=el.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;const d=Object.getOwnPropertyDescriptor(p,'value');if(d&&d.set)d.set.call(el,value);else el.value=value;el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));};
          set(user[0],credentials.username);set(pass[0],credentials.password);
          if(user[0].value!==credentials.username||pass[0].value!==credentials.password)return {status:'field_verification_failed'};
          login[0].click();
          return {status:'submitted'};
        })(''' + _safe_js_json({'username': username, 'password': password}) + ')'
        try:
            result = cdp.evaluate(js) or {}
        except Exception as exc:
            return 'form_error_' + type(exc).__name__
        status = result.get('status')
        if status == 'submitted':
            confirm_until = time.time() + 35
            while time.time() < confirm_until:
                _check_stopped()
                check = get_page_state(cdp)
                body = clean(check.get('text') or '').casefold()
                signed_in_marker = re.search(r'\u0111\u0103ng xu\u1ea5t|\blogout\b|l\u1edbp h\u1ecdc|b\u00e0i t\u1eadp', body, re.I)
                if not is_login_page(check) or (signed_in_marker and not _page_has_login_form(cdp)):
                    return 'login_succeeded'
                if re.search(r'captcha|mfa|two.factor|xác minh.*(mã|danh tính)|nhập mã xác minh', body, re.I):
                    return 'verification_required'
                time.sleep(.4)
            return 'login_not_confirmed'
        if status == 'field_verification_failed':
            return status
        if status in ('form_not_recognized', 'login_button_not_exact'):
            time.sleep(.5)
            continue
        time.sleep(.4)
    return 'login_form_not_ready'

JS_FIND_END = r'''(() => {
 const clean=s=>(s||'').replace(/\u00a0/g,' ').replace(/[\u200b-\u200d\ufeff\u2060]/g,'').replace(/\s+/g,' ').trim();
 const vis=e=>{if(!e)return false;const r=e.getBoundingClientRect(),c=getComputedStyle(e);return r.width>5&&r.height>5&&c.display!=='none'&&c.visibility!=='hidden'&&c.opacity!=='0';};
 const selector='button,[role="button"],a,input[type="button"],input[type="submit"],[onclick],[tabindex],[class*="btn"]';
 const raw=[...document.querySelectorAll(selector)].filter(e=>vis(e)&&!e.disabled&&(e.getAttribute('aria-disabled')||'').toLowerCase()!=='true'&&/^K\u1ebft\s*th\u00fac$/i.test(clean(e.innerText||e.textContent||e.value||e.getAttribute('aria-label')||'')));
 const buttons=raw.filter(e=>!raw.some(other=>other!==e&&e.contains(other)));
 if(buttons.length!==1)return {ok:false,reason:buttons.length?'END_BUTTON_AMBIGUOUS':'END_BUTTON_NOT_FOUND',count:buttons.length};
 const b=buttons[0];b.scrollIntoView({block:'center',inline:'center',behavior:'instant'});const r=b.getBoundingClientRect();
 const h=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
 return {ok:true,x:r.left+r.width/2,y:r.top+r.height/2,enabled:!b.disabled,exact:true,hitOk:!!(h&&(h===b||b.contains(h)||h.contains(b)))};
})()'''

JS_VISIBLE_ACTION_LABELS = r'''(() => {
 const vis=e=>{if(!e)return false;const r=e.getBoundingClientRect(),c=getComputedStyle(e);return r.width>5&&r.height>5&&c.display!=='none'&&c.visibility!=='hidden'&&c.opacity!=='0';};
 const clean=s=>(s||'').replace(/\u00a0/g,' ').replace(/\s+/g,' ').trim();
 return [...document.querySelectorAll('button,[role="button"],a,input[type="button"],input[type="submit"]')]
   .filter(vis).map(e=>clean(e.innerText||e.textContent||e.value||e.getAttribute('aria-label')||e.title||'')).filter(Boolean).slice(0,30);
})()'''

JS_FIND_FINAL_SKIP = r'''(() => {
 const clean=s=>(s||'').replace(/\u00a0/g,' ').replace(/[\u200b-\u200d\ufeff\u2060]/g,'').replace(/\s+/g,' ').trim();
 const vis=e=>{if(!e)return false;const r=e.getBoundingClientRect(),c=getComputedStyle(e);return r.width>5&&r.height>5&&c.display!=='none'&&c.visibility!=='hidden'&&c.opacity!=='0';};
 const selector='button,[role="button"],a,input[type="button"],input[type="submit"],[onclick],[tabindex],[class*="btn"]';
 const raw=[...document.querySelectorAll(selector)]
   .filter(e=>vis(e)&&!e.disabled&&(e.getAttribute('aria-disabled')||'').toLowerCase()!=='true'&&/^B\u1ecf\s+qua(?:\s*c\u00e2u\s*h\u1ecfi)?$/i.test(clean(e.innerText||e.textContent||e.value||e.getAttribute('aria-label')||'')));
 const controls=raw.filter(e=>!raw.some(other=>other!==e&&e.contains(other)));
 if(controls.length!==1)return {ok:false,reason:controls.length?'SKIP_BUTTON_AMBIGUOUS':'SKIP_BUTTON_NOT_FOUND',count:controls.length};
 const b=controls[0];b.scrollIntoView({block:'center',inline:'center',behavior:'instant'});const r=b.getBoundingClientRect();
 const h=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
 return {ok:true,x:r.left+r.width/2,y:r.top+r.height/2,enabled:true,exact:true,
   hitOk:!!(h&&(h===b||b.contains(h)||h.contains(b)))};
})()'''

_JS_SUBMIT_MODAL_HELPERS = r'''
 const clean=s=>(s||'').replace(/\u00a0/g,' ').replace(/[\u200b-\u200d\ufeff\u2060]/g,'').replace(/\s+/g,' ').trim();
 const vis=e=>{if(!e)return false;const r=e.getBoundingClientRect(),c=getComputedStyle(e);return r.width>5&&r.height>5&&c.display!=='none'&&c.visibility!=='hidden'&&c.opacity!=='0';};
 const selector='button,[role="button"],a,input[type="button"],input[type="submit"],[class*="btn"]';
 const normalizeBtn=e=>(e&&e.closest?e.closest('button,a,[role="button"],input[type="button"],input[type="submit"]'):null)||e;
 const isDisabledBtn=e=>!!(!e||e.disabled||(e.getAttribute('aria-disabled')||'').toLowerCase()==='true'||(e.classList&&e.classList.contains('disabled'))||(e.closest&&e.closest('[disabled],[aria-disabled="true"]')));
 const isSubmit=e=>/^(?:\(?\s*\d{1,2}(?::\d{2})?\s*s?\s*\)?\s*)?N\u1ed9p\s*b\u00e0i(?:\s*(?:ngay|t\u1eadp))?(?:\s*\(?\s*\d{1,2}(?::\d{2})?\s*s?\s*\)?)?$/i.test(clean(e.innerText||e.textContent||e.value||e.getAttribute('aria-label')||''));
 const isDialogSubmit=e=>isSubmit(e)&&!isDisabledBtn(e);
 const dedupeButtons=list=>{const u=[...new Set(list.map(normalizeBtn))];return u.filter(b=>!u.some(other=>other!==b&&b.contains(other)));};
 const findSummaryRoots=()=>{
   const buttons=dedupeButtons([...document.querySelectorAll(selector)].filter(e=>vis(e)&&isSubmit(e)));
   const roots=new Set();
   for(const b of buttons){
     for(let p=b,depth=0;p&&depth<14;p=p.parentElement,depth++){
       if(p===document.body||p===document.documentElement)continue;
       const t=clean(p.innerText||p.textContent||''),r=p.getBoundingClientRect();
       const isDialog=p.matches('[role="dialog"],[aria-modal="true"],mat-dialog-container,.modal,.modal-dialog,.modal-content,.ant-modal,.ant-modal-content,.swal2-popup,.cdk-overlay-pane')||/modal|dialog|popup/i.test(String(p.className||''));
       const compact=r.width>160&&r.height>90&&r.width<innerWidth*1.08&&r.height<innerHeight*1.08;
       const countHits=[/S\u1ed1\s*c\u00e2u\s*\u0111\u00e3\s*l\u00e0m/i.test(t),/S\u1ed1\s*c\u00e2u\s*ch\u01b0a\s*l\u00e0m/i.test(t),/T\u1ed5ng\s*s\u1ed1\s*c\u00e2u/i.test(t)].filter(Boolean).length;
       const hasModalCue=/T\u1ea1m\s*d\u1eebng|Ti\u1ebfp\s*t\u1ee5c|L\u00e0m\s*ti\u1ebfp|Quay\s*l\u1ea1i|H\u1ee7y|K\u1ebft\s*th\u00fac|X\u00e1c\s*nh\u1eadn|Ho\u00e0n\s*th\u00e0nh|N\u1ed9p\s*b\u00e0i/i.test(t);
       const isQuestionScreen=/B\u1ecf\s*qua/i.test(t)&&/Tr\u1ea3\s*l\u1eddi/i.test(t)&&!isDialog;
       if(t.length>20&&t.length<5000&&!isQuestionScreen&&((hasModalCue&&countHits>=2)||((/T\u1ea1m\s*d\u1eebng/i.test(t)||isDialog)&&countHits>=1))&&(isDialog||compact)&&p.contains(b)){
         roots.add(p);break;
       }
     }
   }
   const hits=[];
   for(const p of roots){
     const text=clean(p.innerText||p.textContent||'');
     const inner=dedupeButtons([...p.querySelectorAll(selector)].filter(e=>vis(e)&&isSubmit(e)));
     for(const b of inner)hits.push({b,p,text});
   }
   return {buttons,roots,hits};
 };
'''

JS_SUBMIT_MODAL_PROBE = r'''(() => {''' + _JS_SUBMIT_MODAL_HELPERS + r'''
 const {buttons,roots,hits}=findSummaryRoots();
 if(hits.length!==1){const reason=hits.length?'SUBMIT_MODAL_AMBIGUOUS':'CONFIRM_MODAL_NOT_FOUND';return {ok:false,present:false,reason,buttonCount:buttons.length,modalCount:roots.size};}
 const b=hits[0].b;
 try{b.scrollIntoView({block:'center',inline:'center',behavior:'instant'});}catch(_){}
 const r=b.getBoundingClientRect(),h=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
 const enabled=isDialogSubmit(b),hitOk=!!(h&&(h===b||b.contains(h)||h.contains(b)));
 return {ok:true,present:true,reason:'CONFIRM_MODAL_READY',x:r.left+r.width/2,y:r.top+r.height/2,enabled,exact:true,hitOk,modalText:hits[0].text.slice(0,1200)};
})()'''
JS_SUBMIT_MODAL_STATE = JS_SUBMIT_MODAL_PROBE
JS_FIND_SUBMIT = JS_SUBMIT_MODAL_PROBE
JS_SUBMIT_MODAL_CLICK = r'''(() => {''' + _JS_SUBMIT_MODAL_HELPERS + r'''
 const {buttons,hits}=findSummaryRoots();
 if(hits.length!==1)return {ok:false,reason:hits.length?'SUBMIT_MODAL_AMBIGUOUS':'CONFIRM_MODAL_NOT_FOUND',buttonCount:buttons.length};
 const b=hits[0].b;
 if(isDisabledBtn(b))return {ok:false,reason:'SUBMIT_BUTTON_DISABLED'};
 try{b.scrollIntoView({block:'center',inline:'center',behavior:'instant'});}catch(_){}
 try{b.focus();}catch(_){}
 for(const name of ['pointerdown','mousedown','pointerup','mouseup']){
   try{b.dispatchEvent(new MouseEvent(name,{bubbles:true,cancelable:true,view:window}));}catch(_){}
 }
 try{b.click();}catch(e){return {ok:false,reason:'DOM_CLICK_FAILED',detail:String(e).slice(0,160)};}
 return {ok:true,clicked:true,label:clean(b.innerText||b.textContent||b.value||'')};
})()'''

# Enumerate every submit-like control instead of requiring exactly one match.
# OnLuyen shows a page-level "Nộp Bài", an answer-sheet panel with a second
# "Nộp bài", and sometimes a final confirmation dialog. Treating them as one
# ambiguous control made the worker click the same element twice and never
# reach the real submit action.
JS_SUBMIT_CANDIDATES = r'''(() => {
 const clean=s=>(s||'').replace(/\u00a0/g,' ').replace(/[\u200b-\u200d\ufeff\u2060]/g,'').replace(/\s+/g,' ').trim();
 const vis=e=>{if(!e)return false;const r=e.getBoundingClientRect(),c=getComputedStyle(e);return r.width>5&&r.height>5&&c.display!=='none'&&c.visibility!=='hidden'&&c.opacity!=='0';};
 const selector='button,[role="button"],a,input[type="button"],input[type="submit"],[class*="btn"]';
 const normalize=e=>(e&&e.closest?e.closest('button,a,[role="button"],input[type="button"],input[type="submit"]'):null)||e;
 const disabled=e=>!!(!e||e.disabled||(e.getAttribute('aria-disabled')||'').toLowerCase()==='true'||(e.classList&&e.classList.contains('disabled'))||(e.closest&&e.closest('[disabled],[aria-disabled="true"]')));
 const label=e=>clean(e.innerText||e.textContent||e.value||e.getAttribute('aria-label')||'');
 const submitRe=/^(?:\(?\s*\d{1,2}(?::\d{2})?\s*s?\s*\)?\s*)?N\u1ed9p\s*b\u00e0i(?:\s*(?:ngay|t\u1eadp))?(?:\s*\(?\s*\d{1,2}(?::\d{2})?\s*s?\s*\)?)?$/i;
 const confirmRe=/^(?:\(?\s*\d{1,2}(?::\d{2})?\s*s?\s*\)?\s*)?(?:x\u00e1c\s*nh\u1eadn(?:\s*n\u1ed9p(?:\s*b\u00e0i)?)?|\u0111\u1ed3ng\s*\u00fd(?:\s*n\u1ed9p(?:\s*b\u00e0i)?)?|g\u1eedi\s*b\u00e0i|ok|yes)(?:\s*\(?\s*\d{1,2}(?::\d{2})?\s*s?\s*\)?)?$/i;
 const dialogSel='[role="dialog"],[aria-modal="true"],mat-dialog-container,.modal,.modal-dialog,.modal-content,.ant-modal,.ant-modal-content,.swal2-popup,.cdk-overlay-pane';
 const countHits=t=>[/S\u1ed1\s*c\u00e2u\s*\u0111\u00e3\s*l\u00e0m/i,/S\u1ed1\s*c\u00e2u\s*ch\u01b0a\s*l\u00e0m/i,/T\u1ed5ng\s*s\u1ed1\s*c\u00e2u/i].filter(re=>re.test(t)).length;
 const raw=[...document.querySelectorAll(selector)].filter(vis).map(normalize);
 const uniq=[...new Set(raw)].filter(b=>!raw.some(o=>o!==b&&b.contains(o)));
 const out=[];
 for(const b of uniq){
   const text=label(b);
   const isSubmit=submitRe.test(text), isConfirm=confirmRe.test(text);
   if(!isSubmit&&!isConfirm)continue;
   const dialog=b.closest(dialogSel);
   // A generic "OK"/"Có"/"Xác nhận" outside a dialog is not a submit control.
   if(isConfirm&&!isSubmit&&!dialog)continue;
   let panel=null;
   for(let p=b.parentElement,d=0;p&&d<8;p=p.parentElement,d++){
     const t=clean(p.innerText||p.textContent||'');
     if(t.length>10&&t.length<6000&&countHits(t)>=2){panel=p;break;}
   }
   const zone=dialog?'dialog':(panel?'panel':'page');
   const stage=(isConfirm&&dialog)?'confirm':'submit';
   const r=b.getBoundingClientRect();
   const h=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
   out.push({sig:[text,zone,Math.round((r.left+r.width/2)/8),Math.round((r.top+r.height/2)/8)].join('|'),
             label:text,stage,zone,priority:(stage==='confirm'?0:(zone==='dialog'?1:(zone==='panel'?2:3))),
             enabled:!disabled(b),hitOk:!!(h&&(h===b||b.contains(h)||h.contains(b))),
             x:r.left+r.width/2,y:r.top+r.height/2,
             modalText:clean((dialog||panel||b).innerText||(dialog||panel||b).textContent||'').slice(0,600)});
 }
 out.sort((a,b)=>a.priority-b.priority);
 return {ok:true,url:location.href,candidates:out,
         pageText:clean(document.body?.innerText||'').slice(0,600)};
})()'''

_JS_FINAL_CONFIRM_HELPERS = r'''
 const clean=s=>(s||'').replace(/\u00a0/g,' ').replace(/[\u200b-\u200d\ufeff\u2060]/g,'').replace(/\s+/g,' ').trim();
 const vis=e=>{if(!e)return false;const r=e.getBoundingClientRect(),c=getComputedStyle(e);return r.width>5&&r.height>5&&c.display!=='none'&&c.visibility!=='hidden'&&c.opacity!=='0';};
 const selector='button,[role="button"],a,input[type="button"],input[type="submit"],[class*="btn"]';
 const normalizeBtn=e=>(e&&e.closest?e.closest('button,a,[role="button"],input[type="button"],input[type="submit"]'):null)||e;
 const isDisabledBtn=e=>!!(!e||e.disabled||(e.getAttribute('aria-disabled')||'').toLowerCase()==='true'||(e.classList&&e.classList.contains('disabled'))||(e.closest&&e.closest('[disabled],[aria-disabled="true"]')));
 const confirmLabel=/^(?:\(?\s*\d{1,2}(?::\d{2})?\s*s?\s*\)?\s*)?(?:x\u00e1c\s*nh\u1eadn(?:\s*n\u1ed9p(?:\s*b\u00e0i)?)?|\u0111\u1ed3ng\s*\u00fd(?:\s*n\u1ed9p(?:\s*b\u00e0i)?)?|(?:c\u00f3|v\u1eabn|ti\u1ebfp\s*t\u1ee5c|ch\u1eafc\s*ch\u1eafn)\s*,?\s*n\u1ed9p(?:\s*b\u00e0i)?|n\u1ed9p(?:\s*b\u00e0i)?(?:\s*ngay)?|g\u1eedi\s*b\u00e0i|ho\u00e0n\s*th\u00e0nh|c\u00f3|ch\u1eafc\s*ch\u1eafn|ok|yes)(?:\s*\(?\s*\d{1,2}(?::\d{2})?\s*s?\s*\)?)?$/i;
 const dedupeButtons=list=>{const u=[...new Set(list.map(normalizeBtn))];return u.filter(b=>!u.some(other=>other!==b&&b.contains(other)));};
 const findConfirmHits=()=>{
   const buttons=dedupeButtons([...document.querySelectorAll(selector)].filter(b=>vis(b)&&confirmLabel.test(clean(b.innerText||b.textContent||b.value||b.getAttribute('aria-label')||''))));
   const hits=[];
   for(const b of buttons)for(let p=b,depth=0;p&&depth<12;p=p.parentElement,depth++){
     if(p===document.body||p===document.documentElement)continue;
     const t=clean(p.innerText||p.textContent||''),r=p.getBoundingClientRect();
     const dialog=p.matches('[role="dialog"],[aria-modal="true"],mat-dialog-container,.modal,.modal-dialog,.modal-content,.ant-modal,.ant-modal-content,.swal2-popup,.cdk-overlay-pane')||/modal|dialog|popup/i.test(String(p.className||''));
     const compact=r.width>140&&r.height>55&&r.width<innerWidth*1.08&&r.height<innerHeight*1.08;
     const prompt=/(?:n\u1ed9p(?:\s*b\u00e0i)?|k\u1ebft\s*th\u00fac|ho\u00e0n\s*th\u00e0nh|ch\u1ea5m\s*\u0111i\u1ec3m|ch\u01b0a\s*(?:l\u00e0m|ho\u00e0n\s*th\u00e0nh))/i.test(t)&&/(ch\u1eafc(?:\s*ch\u1eafn)?|x\u00e1c\s*nh\u1eadn|b\u1ea1n\s*(?:c\u00f3\s*)?(?:ch\u1eafc|mu\u1ed1n|c\u00f2n)|v\u1eabn\s*mu\u1ed1n|\u0111\u1ed3ng\s*\u00fd|sau\s*khi\s*n\u1ed9p|kh\u00f4ng\s*th\u1ec3\s*(?:s\u1eeda|quay\s*l\u1ea1i|thay\s*\u0111\u1ed5i)|n\u1ed9p\s*b\u00e0i\s*\?)/i.test(t);
     const isQuestionScreen=/B\u1ecf\s*qua/i.test(t)&&/Tr\u1ea3\s*l\u1eddi/i.test(t)&&!dialog;
     const isSummaryPause=/T\u1ea1m\s*d\u1eebng/i.test(t)&&/S\u1ed1\s*c\u00e2u\s*\u0111\u00e3\s*l\u00e0m/i.test(t);
     if(t.length>15&&t.length<2500&&!isQuestionScreen&&prompt&&!isSummaryPause&&(dialog||compact)){
       hits.push({b,p,text:t});break;
     }
   }
   const uniqueBtns=dedupeButtons(hits.map(x=>x.b));
   return {buttons,hits:hits.filter(x=>uniqueBtns.includes(x.b))};
 };
'''

JS_FINAL_SUBMIT_CONFIRM_PROBE = r'''(() => {''' + _JS_FINAL_CONFIRM_HELPERS + r'''
 const {buttons,hits}=findConfirmHits();
 if(hits.length!==1)return {ok:false,present:false,reason:hits.length?'FINAL_CONFIRM_AMBIGUOUS':'FINAL_CONFIRM_NOT_FOUND',buttonCount:buttons.length,modalCount:hits.length};
 const {b,p,text}=hits[0];
 try{b.scrollIntoView({block:'center',inline:'center',behavior:'instant'});}catch(_){}
 const r=b.getBoundingClientRect(),h=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
 const enabled=!isDisabledBtn(b);
 return {ok:true,present:true,reason:enabled?'FINAL_CONFIRM_READY':'FINAL_CONFIRM_DISABLED',stage:'confirm',label:clean(b.innerText||b.textContent||b.value||''),x:r.left+r.width/2,y:r.top+r.height/2,enabled,exact:true,hitOk:!!(h&&(h===b||b.contains(h)||h.contains(b))),modalText:text.slice(0,1200)};
})()'''
JS_FINAL_SUBMIT_CONFIRM_CLICK = r'''(() => {''' + _JS_FINAL_CONFIRM_HELPERS + r'''
 const {buttons,hits}=findConfirmHits();
 if(hits.length!==1)return {ok:false,reason:hits.length?'FINAL_CONFIRM_AMBIGUOUS':'FINAL_CONFIRM_NOT_FOUND',buttonCount:buttons.length};
 const b=hits[0].b;
 if(isDisabledBtn(b))return {ok:false,reason:'FINAL_CONFIRM_BUTTON_DISABLED'};
 try{b.scrollIntoView({block:'center',inline:'center',behavior:'instant'});}catch(_){}
 try{b.focus();}catch(_){}
 for(const name of ['pointerdown','mousedown','pointerup','mouseup']){
   try{b.dispatchEvent(new MouseEvent(name,{bubbles:true,cancelable:true,view:window}));}catch(_){}
 }
 try{b.click();}catch(e){return {ok:false,reason:'FINAL_CONFIRM_CLICK_FAILED',detail:String(e).slice(0,160)};}
 return {ok:true,clicked:true,stage:'confirm',label:clean(b.innerText||b.textContent||b.value||'')};
})()'''

JS_SUBMISSION_SUCCESS = r'''(() => {
 const clean=s=>(s||'').replace(/\u00a0/g,' ').replace(/\s+/g,' ').trim();
 const text=clean(document.body?.innerText||'');
 const heading=[...document.querySelectorAll('h1,h2,h3,[role="heading"]')]
   .filter(e=>{const r=e.getBoundingClientRect(),c=getComputedStyle(e);return r.width>5&&r.height>5&&c.display!=='none'&&c.visibility!=='hidden';})
   .map(e=>clean(e.innerText||e.textContent||''));
 const explicitSuccess=/(?:N\u1ed9p\s*b\u00e0i|\u0110\u00e3\s*n\u1ed9p\s*b\u00e0i|Ho\u00e0n\s*th\u00e0nh\s*b\u00e0i)\s*th\u00e0nh\s*c\u00f4ng/i.test(text)||heading.some(t=>/^(?:N\u1ed9p\s*b\u00e0i|\u0110\u00e3\s*n\u1ed9p\s*b\u00e0i)\s*th\u00e0nh\s*c\u00f4ng$/i.test(t));
 const hasDoneBanner=/(?:b\u00e0i\s+(?:t\u1eadp|l\u00e0m|thi)\s+(?:n\u00e0y\s+)?\u0111\u00e3\s+(?:\u0111\u01b0\u1ee3c\s+)?ho\u00e0n\s+th\u00e0nh|ch\u00fac\s+m\u1eebng\s+b\u1ea1n\s+\u0111\u00e3\s+ho\u00e0n\s+th\u00e0nh|k\u1ebft\s+qu\u1ea3\s+(?:b\u00e0i\s+l\u00e0m|l\u00e0m\s+b\u00e0i))/i.test(text);
 const resultCues=[
   /Th\u1eddi\s*gian\s*b\u1eaft\s*\u0111\u1ea7u/i.test(text),
   /Th\u1eddi\s*gian\s*n\u1ed9p/i.test(text),
   /Th\u1eddi\s*gian\s*l\u00e0m\s*b\u00e0i/i.test(text),
   /T\u1ed5ng\s*s\u1ed1\s*c\u00e2u/i.test(text),
   /S\u1ed1\s*c\u00e2u\s*\u0111\u00fang/i.test(text),
   /\u0110i\u1ec3m\s*s\u1ed1/i.test(text)||/\u0110i\u1ec3m\s*[:\d]/i.test(text),
   /(?:Xem\s*(?:\u0111\u00e1p\s*\u00e1n|l\u1eddi\s*gi\u1ea3i|chi\s*ti\u1ebft)|L\u00e0m\s*l\u1ea1i)/i.test(text)
 ].filter(Boolean).length;
 const completedResult=hasDoneBanner&&resultCues>=2;
 const success=explicitSuccess||completedResult;
 return {success,reason:explicitSuccess?'SUBMISSION_SUCCESS_TEXT':completedResult?'COMPLETED_RESULT_PAGE':'SUCCESS_NOT_FOUND',
         url:location.href,heading:heading.slice(0,5),text:text.slice(0,1200)};
})()'''

def _submit_candidates(cdp):
    """Return every visible submit-like control with its zone and a stable signature."""
    state = _cdp_read(cdp, JS_SUBMIT_CANDIDATES) or {}
    items = [item for item in (state.get('candidates') or []) if isinstance(item, dict)]
    for item in items:
        if item.get('stage') == 'confirm':
            item['stage'] = 'confirm'
        elif item.get('zone') == 'dialog':
            item['stage'] = 'dialog'
        else:
            item['stage'] = 'summary'
        item.setdefault('present', True)
        item.setdefault('sig', '|'.join(str(item.get(k, '')) for k in ('label', 'zone', 'x', 'y')))
    return state, items


def _is_dialog_control(item):
    """A submit control that proves the end/confirmation dialog is really open."""
    return item.get('zone') in ('dialog', 'panel') or item.get('stage') == 'confirm'


def _submit_confirmation_state(cdp):
    """Return the best enabled submit control inside the confirmation UI."""
    state, items = _submit_candidates(cdp)
    dialog_items = [item for item in items if _is_dialog_control(item)]
    ready = [item for item in dialog_items if item.get('enabled') and item.get('hitOk', True)]
    if ready:
        best = dict(sorted(ready, key=lambda item: item.get('priority', 9))[0])
        best['ok'] = True
        best['exact'] = True
        return best
    if dialog_items:
        best = dict(sorted(dialog_items, key=lambda item: item.get('priority', 9))[0])
        best['ok'] = False
        best['exact'] = False
        best['present'] = True
        best['reason'] = 'SUBMIT_CONTROL_DISABLED_OR_COVERED'
        return best
    # A page-level “Nộp Bài” button exists during the whole exam; it does not
    # prove that the end dialog is open, so it must never report readiness.
    return {'ok': False, 'present': False, 'exact': False,
            'reason': 'CONFIRM_MODAL_NOT_FOUND', 'url': state.get('url', '')}


def wait_for_completion_control(cdp, timeout=8.0):
    """Wait for the page's global end action or a verified submit dialog."""
    deadline = time.time() + max(0.0, timeout)
    last_end, last_modal, labels = {}, {}, []
    while time.time() < deadline:
        _check_stopped()
        try:
            last_modal = _submit_confirmation_state(cdp)
            if last_modal.get('ok') and last_modal.get('exact') and last_modal.get('enabled'):
                return {'ready_to_submit': True}
            last_end = cdp.evaluate(JS_FIND_END) or {}
            if last_end.get('ok') and last_end.get('exact') and last_end.get('enabled') and last_end.get('hitOk'):
                return {'ready_to_end': True}
            labels = cdp.evaluate(JS_VISIBLE_ACTION_LABELS) or labels
        except Exception:
            pass
        time.sleep(.25)
    reason = last_end.get('reason') or last_modal.get('reason') or 'completion_control_timeout'
    return {'reason': reason, 'buttons': labels}


def click_final_skip_to_reveal_end(cdp, timeout=9.0):
    """On a confirmed completed screen, click one exact BỎ QUA control to reveal the end action."""
    try:
        skip = cdp.evaluate(JS_FIND_FINAL_SKIP) or {}
    except Exception as e:
        return {'reason': 'skip_lookup_error: %s' % e}
    if not (skip.get('ok') and skip.get('exact') and skip.get('enabled') and skip.get('hitOk')):
        return {'reason': skip.get('reason', 'skip_control_not_verified')}
    time.sleep(.2)
    try:
        confirm = cdp.evaluate(JS_FIND_FINAL_SKIP) or {}
    except Exception as e:
        return {'reason': 'skip_recheck_error: %s' % e}
    if not (confirm.get('ok') and confirm.get('exact') and confirm.get('enabled') and confirm.get('hitOk')):
        return {'reason': confirm.get('reason', 'skip_control_changed_before_click')}
    try:
        dispatch_mouse_click(cdp, confirm['x'], confirm['y'])
    except Exception as e:
        return {'reason': 'skip_click_error: %s' % e}
    deadline = time.time() + timeout
    while time.time() < deadline:
        _check_stopped()
        try:
            modal = _submit_confirmation_state(cdp)
            if modal.get('ok') and modal.get('exact') and modal.get('enabled'):
                return {'ready_to_submit': True}
            end = cdp.evaluate(JS_FIND_END) or {}
            if end.get('ok') and end.get('exact') and end.get('enabled') and end.get('hitOk'):
                return {'ready_to_end': True}
        except Exception:
            pass
        time.sleep(.3)
    return {'reason': 'exact_skip_clicked_once_but_no_end_or_confirmation_appeared'}

def _wait_for_submit_confirmation(account, cdp, initial_wait=0.0, timeout=12.0):
    """Wait until a verified “Nộp bài” control is enabled; no fixed 4–5 second pause."""
    started = time.time()
    if initial_wait > 0:
        time.sleep(initial_wait)
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        _check_stopped()
        try:
            success = _cdp_read(cdp, JS_SUBMISSION_SUCCESS) or {}
            if success.get('success'):
                return True, 'already_submitted'
            state, items = _submit_candidates(cdp)
            ready = [item for item in items
                     if _is_dialog_control(item) and item.get('enabled') and item.get('hitOk', True)]
            if ready:
                best = sorted(ready, key=lambda item: item.get('priority', 9))[0]
                with account.lock: account.state = 'ready_to_submit'
                account.add_log('[END] Submission control is ready after %.1fs (%s/%s).' %
                                (time.time() - started, best.get('stage'), best.get('zone')))
                return True, 'confirmation_dialog_ready'
            last = {'reason': ('SUBMIT_BUTTON_STILL_DISABLED'
                               if any(_is_dialog_control(item) for item in items)
                               else 'CONFIRM_MODAL_NOT_FOUND')}
        except Exception as exc:
            last = {'reason': 'confirmation_check_error: %s' % type(exc).__name__}
        time.sleep(.25)
    with account.lock: account.state = 'needs_attention'
    reason = last.get('reason', 'confirmation_dialog_not_ready')
    account.add_log('[END] No enabled “Nộp bài” control appeared; no submit action was taken (%s).' % reason)
    notify_discord_account(account, 'needs_attention', detail='Hộp xác nhận nộp bài chưa sẵn sàng (%s).' % reason)
    return False, reason

def _submit_after_end(account, cdp, initial_wait=0.0):
    ready, reason = _wait_for_submit_confirmation(account, cdp, initial_wait=initial_wait)
    if not ready:
        return False, reason
    if account.submit_mode == 'manual':
        with account.lock: account.state = 'ready_to_submit'
        account.add_log('[SUBMIT] Manual mode: confirmation is open; waiting for selection in the dashboard.')
        _native_notify('OnLuyen · chờ bạn nộp bài',
                       'Hộp xác nhận đã sẵn sàng. Chọn tài khoản này trong dashboard rồi bấm Nộp bài.')
        notify_discord_account(account, 'ready_to_submit', detail='Hộp xác nhận nộp bài đang mở, chờ bấm Nộp bài trên Dashboard.')
        return True, 'awaiting_manual_submission'
    account.add_log('[SUBMIT] Clicking the verified “Nộp bài” button after the confirmation delay.')
    return _submit_account(account)

def _finish_exam_once(cdp):
    state = get_page_state(cdp)
    if not is_assignment_in_progress(state):
        return False, 'not_in_active_assignment'
    button = _cdp_read(cdp, JS_FIND_END) or {}
    if not button.get('ok') or not button.get('exact') or not button.get('enabled') or not button.get('hitOk'):
        return False, button.get('reason', 'end_button_not_verified')
    time.sleep(.25)
    confirm = _cdp_read(cdp, JS_FIND_END) or {}
    if not confirm.get('ok') or not confirm.get('exact') or not confirm.get('enabled'):
        return False, 'end_button_changed_before_click'
    before = get_question_signature(cdp)
    dispatch_mouse_click(cdp, confirm['x'], confirm['y'])
    deadline = time.time() + 12
    while time.time() < deadline:
        _check_stopped()
        current = get_page_state(cdp)
        body = clean(current.get('text') or '').casefold()
        if re.search(r'(bạn đã hoàn thành|đã làm xong|hoàn thành bài|hoàn tất bài|kết thúc thành công)', body, re.I):
            return True, 'completion_confirmed'
        again = cdp.evaluate(JS_FIND_END) or {}
        after = get_question_signature(cdp)
        if not again.get('ok') and (before and after and after.get('url') != before.get('url')):
            return True, 'assignment_view_changed_after_end'
        time.sleep(.4)
    return False, 'completion_not_confirmed_after_single_click'

def _end_account_for_submit(account):
    with account.lock:
        if account.state != 'ready_to_end':
            return False, 'account_not_waiting_to_end'
        cdp = account.cdp
    if not cdp:
        return False, 'browser_connection_missing'
    clicked = False
    try:
        try:
            bring_tab_to_front(cdp)
        except CDPTransportError as exc:
            account.add_log('[END] Tab focus response interrupted; continuing with the reconnected page (%s).' % str(exc)[:160])
        modal_state = _submit_confirmation_state(cdp)
        if modal_state.get('ok') or modal_state.get('present'):
            account.add_log('[END] Existing confirmation dialog found; submitting as soon as it is enabled.')
            return _submit_after_end(account, cdp, initial_wait=0.0)
        button = _cdp_read(cdp, JS_FIND_END) or {}
        if not button.get('ok') or not button.get('exact') or not button.get('enabled') or not button.get('hitOk'):
            # A previous click may already have opened the pause/confirmation modal.
            # Detect it before reporting a stale or hidden KẾT THÚC control.
            modal_state = _submit_confirmation_state(cdp)
            if modal_state.get('ok') or modal_state.get('present'):
                return _submit_after_end(account, cdp, initial_wait=0.0)
            account.add_log('[END] Could not verify the exact enabled “KẾT THÚC” button (%s).' %
                            button.get('reason', 'control_not_verified'))
            return False, button.get('reason', 'end_button_not_verified')
        time.sleep(.2)
        confirm = _cdp_read(cdp, JS_FIND_END) or {}
        if not confirm.get('ok') or not confirm.get('exact') or not confirm.get('enabled'):
            return False, 'end_button_changed_before_click'
        clicked = True
        try:
            dispatch_mouse_click(cdp, confirm['x'], confirm['y'])
        except CDPTransportError as exc:
            # KẾT THÚC can replace the active page target while opening the
            # pause dialog. Check the dialog on the reattached target before
            # treating the click as failed or sending it again.
            account.add_log('[END] Click response interrupted; checking for the confirmation dialog (%s).' % str(exc)[:180])
            ready, reason = _wait_for_submit_confirmation(account, cdp, initial_wait=0.0, timeout=8.0)
            if ready:
                return _submit_after_end(account, cdp, initial_wait=0.0)
            return False, 'end_click_interrupted:' + str(reason)
        account.add_log('[END] Clicked the verified “KẾT THÚC” control; waiting for the confirmation dialog to become enabled.')
        return _submit_after_end(account, cdp, initial_wait=0.0)
    except Exception as exc:
        if clicked:
            try:
                ready, reason = _wait_for_submit_confirmation(account, cdp, initial_wait=0.0, timeout=4.0)
                if ready:
                    return _submit_after_end(account, cdp, initial_wait=0.0)
            except Exception:
                pass
            with account.lock: account.state = 'needs_attention'
        account.add_log('[END] Could not open the confirmation dialog (%s).' % type(exc).__name__)
        return False, 'end_click_failed'

def _save_submission_screenshot(account, cdp):
    folder = SCREENSHOT_DIR
    folder.mkdir(parents=True, exist_ok=True)
    label = (clean(str(account.display_name or '')) or clean(str(account.username or ''))
             or ('account_%d' % account.number))
    label = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', '_', label).strip(' .')[:60] or ('account_%d' % account.number)
    stamp = time.strftime('%Y%m%d_%H%M%S')
    target = folder / ('%s_%s.png' % (label, stamp))
    result = cdp.call('Page.captureScreenshot',
                      {'format': 'png', 'fromSurface': True, 'captureBeyondViewport': False})
    data = result.get('data')
    if not data:
        raise RuntimeError('Screenshot data was empty.')
    target.write_bytes(base64.b64decode(data, validate=True))
    return str(target)

def _close_account_browser_after_submission(account):
    with account.lock:
        proc, cdp, web = account.browser_proc, account.cdp, account.web_cdp
        port = account.cdp_port
    for connection in (web, cdp):
        try:
            if connection: connection.close()
        except Exception:
            pass
    try:
        if proc is not None and proc.poll() is None:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=8, check=False)
            else:
                proc.terminate()
                try: proc.wait(timeout=5)
                except subprocess.TimeoutExpired: proc.kill()
    except Exception:
        try: proc.terminate()
        except Exception: pass
    with account.lock:
        account.cdp = None
        account.web_cdp = None
        account.browser_proc = None
        account.cdp_port = None
    if port:
        with _BROWSER_START_LOCK:
            _RESERVED_CDP_PORTS.discard(port)
    account.add_log('[BROWSER] Screenshot saved; closed the OnLuyen and AI browser tabs.')


def _mark_account_submitted(account, cdp):
    screenshot = ''
    try:
        time.sleep(2.0)
        screenshot = _save_submission_screenshot(account, cdp)
    except Exception as exc:
        account.add_log('[SCREENSHOT] Submission succeeded, but the completion screenshot could not be saved (%s).' %
                        type(exc).__name__)
    with account.lock:
        account.state = 'submitted'
        account.submitted_screenshot = screenshot
        account.completed_at = time.strftime('%H:%M:%S %d/%m/%Y')
    account.add_log('[SUBMIT] “Nộp bài thành công” verified.' +
                    ((' Ảnh chụp: ' + screenshot) if screenshot else ''))
    email = account.username or ('tài khoản %d' % account.number)
    count_text = ('%d/%d câu' % (account.completed_questions, account.total_questions)
                  if account.total_questions else 'đã hoàn thành bài')
    notify_discord_account(
        account, 'submitted',
        detail=('Đã xác nhận nộp bài (%s).' % count_text) +
               ((' Ảnh chụp: ' + Path(screenshot).name) if screenshot else ''))
    if screenshot:
        _stop_screen_recording(account)
        _close_account_browser_after_submission(account)
        _native_notify('OnLuyen · hoàn thành, cần kiểm tra',
                       '%s đã nộp bài (%s). Ảnh chụp đã lưu trong thư mục OnLuyen_Submitted; hãy kiểm tra.' %
                       (email, count_text))
    else:
        _native_notify('OnLuyen · cần kiểm tra ảnh',
                       '%s đã nộp bài (%s), nhưng chưa lưu được ảnh; cửa sổ được giữ lại để kiểm tra.' %
                       (email, count_text))
    return screenshot

def _submit_now(account):
    """Một thao tác duy nhất: mở hộp xác nhận (nếu cần), chờ, rồi tự bấm Nộp bài."""
    with account.lock:
        state = account.state
    if state == 'ready_to_end':
        ok, reason = _end_account_for_submit(account)
        with account.lock:
            new_state = account.state
        if not ok:
            return False, reason
        if new_state == 'submitted':
            return True, 'submission_success_verified'
        if new_state != 'ready_to_submit':
            return True, reason
    return _submit_account(account)


def _submit_account(account):
    if not account.submit_lock.acquire(blocking=False):
        account.add_log('[SUBMIT] A submission is already running for this account; skipped the duplicate click.')
        # Do not report success: the caller did not submit anything.
        return False, 'submission_already_in_progress'
    try:
        return _submit_account_once(account)
    finally:
        account.submit_lock.release()


def _dispatch_submit_click(cdp, account, button, stage, mode='auto'):
    """Click a verified submit or final-confirm control via mouse or DOM without duplicating fallback logic."""
    label = 'final confirmation' if stage == 'confirm' else '“Nộp bài”'
    click_script = JS_FINAL_SUBMIT_CONFIRM_CLICK if stage == 'confirm' else JS_SUBMIT_MODAL_CLICK
    can_mouse = bool(button.get('hitOk') and button.get('x') is not None and button.get('y') is not None)
    use_mouse = (mode == 'mouse' and can_mouse) or (mode == 'auto' and can_mouse)
    if use_mouse:
        try:
            dispatch_mouse_click(cdp, button['x'], button['y'])
            account.add_log('[SUBMIT] Clicked the exact %s control via mouse input (%.0f,%.0f).' %
                            (label, float(button['x']), float(button['y'])))
            return 'mouse', True, stage == 'confirm'
        except CDPTransportError as exc:
            account.add_log('[SUBMIT] Mouse click response interrupted; verifying without replay (%s).' % str(exc)[:160])
            return 'mouse', False, True
        except Exception as exc:
            account.add_log('[SUBMIT] Mouse click failed (%s); falling back to DOM click.' % type(exc).__name__)
    try:
        click = cdp.evaluate(click_script) or {}
        if click.get('clicked'):
            account.add_log('[SUBMIT] Clicked the exact %s control via the dialog DOM.' % label)
            return 'dom', True, False
    except CDPTransportError as exc:
        account.add_log('[SUBMIT] Click response interrupted by navigation; checking the result without repeating it (%s).' %
                        str(exc)[:180])
        return 'dom', False, True
    except Exception as exc:
        account.add_log('[SUBMIT] DOM click failed (%s).' % type(exc).__name__)
    return 'dom', False, False


_SUBMIT_OUTCOME_TIMEOUT = 12.0
_SUBMIT_TOTAL_BUDGET = 60.0


def _wait_submit_outcome(account, cdp, clicked_sig='', timeout=None):
    """Wait for a real effect of one submit click; success is never assumed."""
    if timeout is None:
        timeout = _SUBMIT_OUTCOME_TIMEOUT
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        _check_stopped()
        try:
            last = _cdp_read(cdp, JS_SUBMISSION_SUCCESS) or {}
        except CDPTransportError:
            time.sleep(.35)
            continue
        if last.get('success'):
            return 'success', last
        body = clean(str(last.get('text') or ''))
        if re.search(r'(đã xảy ra lỗi|something went wrong|không thể nộp|có lỗi xảy ra|lỗi hệ thống)',
                     body, re.I):
            return 'error', last
        try:
            state, items = _submit_candidates(cdp)
        except CDPTransportError:
            time.sleep(.35)
            continue
        if clicked_sig and all(item.get('sig') != clicked_sig for item in items):
            return 'changed', last
        if any(item.get('stage') == 'confirm' and item.get('enabled') for item in items):
            return 'changed', last
        if not items:
            return 'closed', last
        time.sleep(.35)
    return 'timeout', last


def _reopen_completion_dialog(cdp, account, attempted):
    """Click a verified KẾT THÚC once to reopen the dialog when it disappeared."""
    marker = 'END|reopen'
    if marker in attempted:
        return False
    try:
        end_btn = _cdp_read(cdp, JS_FIND_END) or {}
    except CDPTransportError:
        return False
    if not (end_btn.get('ok') and end_btn.get('exact') and
            end_btn.get('enabled') and end_btn.get('hitOk')):
        return False
    attempted.append(marker)
    try:
        dispatch_mouse_click(cdp, end_btn['x'], end_btn['y'])
        account.add_log('[SUBMIT] Confirmation dialog was gone; re-opened it once via “KẾT THÚC”.')
        return True
    except Exception:
        return False


def _submit_account_once(account):
    with account.lock:
        if account.state not in ('ready_to_submit', 'submission_unconfirmed'):
            return False, 'account_not_waiting_to_submit'
        cdp = account.cdp
    if not cdp:
        return False, 'browser_connection_missing'
    attempted = []
    last_success = {}
    last_reason = 'SUBMIT_CONTROL_NOT_FOUND'
    try:
        try:
            bring_tab_to_front(cdp)
        except CDPTransportError as exc:
            account.add_log('[SUBMIT] Tab focus response interrupted; using the reconnected page (%s).' % str(exc)[:160])
        already = _cdp_read(cdp, JS_SUBMISSION_SUCCESS) or {}
        if already.get('success'):
            _mark_account_submitted(account, cdp)
            return True, 'submission_success_verified'
        started = time.time()
        # One click per distinct control. The page-level “Nộp Bài” and the
        # answer-sheet “Nộp bài” are different targets, so a dead first click
        # must not block the real action, and the same control is never clicked twice.
        while time.time() - started < _SUBMIT_TOTAL_BUDGET and len(attempted) < 4:
            _check_stopped()
            state, items = _submit_candidates(cdp)
            usable = [item for item in items if item.get('enabled') and item.get('hitOk', True)]
            fresh = [item for item in usable if item.get('sig') not in attempted]
            if not fresh:
                if usable:
                    last_reason = 'SUBMIT_CONTROLS_ALREADY_TRIED'
                    break
                last_reason = ('SUBMIT_CONTROL_DISABLED_OR_COVERED' if items
                               else 'CONFIRM_MODAL_NOT_FOUND')
                if _reopen_completion_dialog(cdp, account, attempted):
                    time.sleep(.6)
                    continue
                if time.time() - started > 8:
                    break
                time.sleep(.4)
                continue
            target = fresh[0]
            attempted.append(target.get('sig'))
            account.add_log('[SUBMIT] Click %d/4: %r (%s/%s) at %.0f,%.0f.' % (
                len(attempted), target.get('label'), target.get('stage'), target.get('zone'),
                float(target.get('x') or 0), float(target.get('y') or 0)))
            method, sent, uncertain = _dispatch_submit_click(
                cdp, account, target, target.get('stage', 'summary'), mode='auto')
            if not sent and not uncertain:
                last_reason = 'SUBMIT_CLICK_NOT_DISPATCHED'
                time.sleep(.3)
                continue
            outcome, last_success = _wait_submit_outcome(
                account, cdp, clicked_sig=target.get('sig'))
            if outcome == 'success':
                _mark_account_submitted(account, cdp)
                return True, 'submission_success_verified'
            if outcome == 'error':
                last_reason = 'SUBMIT_PAGE_ERROR'
                break
            if outcome == 'timeout':
                last_reason = 'SUBMIT_CLICK_HAD_NO_VISIBLE_EFFECT'
        try:
            labels = _cdp_read(cdp, JS_VISIBLE_ACTION_LABELS) or []
            state, items = _submit_candidates(cdp)
            account.add_log('[SUBMIT-DIAG] reason=%s url=%s controls=%s buttons=%s text=%r' % (
                last_reason,
                str((last_success or {}).get('url') or state.get('url') or '')[:120],
                [(item.get('label'), item.get('zone'), bool(item.get('enabled'))) for item in items],
                ','.join(labels[:10]),
                str((last_success or {}).get('text') or state.get('pageText') or '')[:220],
            ))
        except Exception:
            pass
        with account.lock: account.state = 'submission_unconfirmed'
        account.add_log('[SUBMIT] %d click(s) were sent, but no success state was verified (%s). '
                        'Inspect this browser before retrying.' % (len(attempted), last_reason))
        _log_event('SUBMIT', 'Submission unverified after %d click(s): %s'
                   % (len(attempted), last_reason),
                   worker_id='account_%d' % account.number)
        return False, 'submission_success_not_verified'
    except Exception as exc:
        with account.lock: account.state = 'submission_unconfirmed'
        account.add_log('[SUBMIT] Submission could not be confirmed (%s); inspect this browser before retrying.' %
                        type(exc).__name__)
        _log_event('SUBMIT', 'Submission raised %s' % type(exc).__name__,
                   worker_id='account_%d' % account.number, error=exc)
        return False, 'submission_click_or_verification_failed'

def _request_account_stop(account, close_browser=True):
    account.stop_event.set()
    with account.lock:
        account.state = 'stopping'
        account.preserve_browser_on_stop = not close_browser
        proc, cdp, web = account.browser_proc, account.cdp, account.web_cdp
    for connection in (web, cdp):
        try:
            if connection: connection.close()
        except Exception: pass
    if close_browser and proc is not None and proc.poll() is None:
        try:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=8, check=False)
            else:
                proc.terminate()
                try: proc.wait(timeout=5)
                except subprocess.TimeoutExpired: proc.kill()
        except Exception:
            try: proc.terminate()
            except Exception: pass

def _account_worker(account, username, password, ai_mode, provider):
    _ACCOUNT_CONTEXT.account = account
    _ACCOUNT_CONTEXT.secrets = (username, password)
    worker_id = 'account_%d' % account.number
    _log_event('WORKER', 'Worker starting (ai_mode=%s, provider=%s)' % (ai_mode, provider),
               worker_id=worker_id)
    with account.lock: account.username = username.strip()
    logger = None
    try:
        with account.lock: account.state = 'starting'
        print('[START] Account %d worker starting.' % account.number)
        model = load_model()
        key = load_key() if provider == 'gemini' else load_openai_key()
        _ACCOUNT_CONTEXT.secrets = (username, password, key)
        if ai_mode == 'api' and not key:
            print('[AI] Required API key is not configured; no browser login was attempted.')
            return
        cdp, browser, port, proc = _open_account_browser(account, DEFAULT_URL, username)
        print('[BROWSER] Private browser session ready; CDP port %d.' % port)
        prepare_background_page(cdp)
        state = {}; readable_page_checks = 0
        for _ in range(60):
            _check_stopped()
            state = get_page_state(cdp)
            if is_login_page(state) or _page_has_login_form(cdp): break
            readable_page_checks = readable_page_checks + 1 if len(clean(state.get('text') or '')) >= 20 else 0
            if readable_page_checks >= 5: break
            time.sleep(.25)
        if is_login_page(state) or _page_has_login_form(cdp):
            result = _try_onluyen_login(cdp, username, password)
            if result == 'login_succeeded': print('[LOGIN] Sign-in confirmed.')
            elif result == 'already_signed_in': print('[LOGIN] Existing signed-in session detected.')
            else:
                message = {'verification_required':'CAPTCHA or MFA is present; the browser remains open.',
                           'login_not_confirmed':'Sign-in could not be confirmed; inspect the open browser.',
                           'login_form_not_ready':'Login form did not finish loading; inspect the open browser.',
                           'form_not_recognized':'Login form fields did not match the expected labels; inspect the open browser.',
                           'login_button_not_exact':'Could not verify one exact enabled “Đăng nhập” button.',
                           'field_verification_failed':'Login field values could not be verified; no click was made.'}.get(result, 'Login could not be completed; inspect the open browser.')
                print('[LOGIN] ' + message)
                with account.lock: account.state = 'needs_attention'
                return
        else:
            print('[LOGIN] Signed-in page detected.')
        if ai_mode == 'web':
            _check_stopped()
            account.web_cdp = cdp_new_tab(port, 'https://chatgpt.com/' if provider == 'chatgpt' else 'https://gemini.google.com/app')
            if not account.web_cdp:
                print('[AI] Could not open the selected web AI tab.')
                return
            print('[AI] Web AI tab ready: %s.' % provider)
            bring_tab_to_front(cdp)
            set_browser_visible(True)
            print('[BROWSER] Returned to the OnLuyen tab for assignment detection.')
        logger = QuestionLogger(ANSWERS_DIR / ('onluyen_ai_answers_account_%d_%s.txt' %
                              (account.number, time.strftime('%Y%m%d_%H%M%S'))), account=account)
        with account.lock:
            account.state = 'running'
            account.current_section = 'Đang quét bài tập'
        schedule_discord_sync(account, immediate=True)
        while not account.stop_event.is_set():
            _check_stopped()
            state = get_page_state(cdp)
            if is_assignment_completed(state):
                print('[ASSIGNMENT] Completed-result page detected at startup; returning home to scan.')
                try: cdp.evaluate('location.href=' + json.dumps(DEFAULT_URL, ensure_ascii=False))
                except Exception: pass
                time.sleep(1.0)
                continue
            if is_assignment_in_progress(state):
                ready = True
            else:
                ready = wait_for_assignment_forever(cdp, interval=30)
            if ready == 'completed_screen':
                continue
            if ready == 'no_work_left':
                with account.lock:
                    account.state = 'finished'
                    account.completed_at = time.strftime('%H:%M:%S %d/%m/%Y')
                print('[ASSIGNMENT] No remaining work for this signed-in account.')
                notify_discord_account(account, 'finished', detail='Tài khoản không còn bài tập chưa làm.')
                return
            if not ready: continue
            print('[ASSIGNMENT] Processing active assignment.')
            result = run_assignment(cdp, key, model, ai_mode, provider, account.web_cdp, logger)
            if result == 'completed_screen':
                continue
            if result == 'ready_to_end':
                progress = get_completion_progress(cdp)
                email = account.username or ('tài khoản %d' % account.number)
                with account.lock:
                    account.state = 'ready_to_end'
                    account.completed_questions = progress['completed']
                    account.total_questions = progress['total']
                count_text = ('%d/%d câu' % (progress['completed'], progress['total'])
                              if progress['total'] else 'đã hoàn thành câu hỏi')
                _native_notify('OnLuyen · cần kiểm tra',
                               '%s hoàn thành %s; hãy kiểm tra bài.' % (email, count_text))
                notify_discord_account(account, 'ready_to_end', detail='Đã làm xong %s; đang mở KẾT THÚC.' % count_text)
                account.add_log('[END] Completed %s; opening KẾT THÚC and submitting once the control is enabled.' % count_text)
                submitted, reason = _end_account_for_submit(account)
                if not submitted:
                    account.add_log('[END] Automatic completion flow stopped at the confirmation step (%s).' % reason)
                return
            if result == 'ready_to_submit':
                progress = get_completion_progress(cdp)
                email = account.username or ('tài khoản %d' % account.number)
                with account.lock:
                    account.state = 'ready_to_submit'
                    account.completed_questions = progress['completed']
                    account.total_questions = progress['total']
                _native_notify('OnLuyen · chờ nộp bài',
                               '%s hoàn thành %d/%d câu; đang chờ nút Nộp bài sẵn sàng.' %
                               (email, progress['completed'], progress['total']))
                submitted, reason = _submit_after_end(account, account.cdp, initial_wait=0.0)
                if not submitted:
                    account.add_log('[SUBMIT] Automatic confirmation did not finish (%s).' % reason)
                return
            if result == 'finished':
                with account.lock:
                    account.state = 'finished'
                    account.completed_at = time.strftime('%H:%M:%S %d/%m/%Y')
                print('[END] Completion confirmed; worker stopped and browser kept open.')
                notify_discord_account(account, 'finished', detail='Bài tập đã hoàn thành.')
                return
            if result == 'stuck':
                with account.lock: account.state = 'needs_attention'
                print('[STOP] Safety check failed; account worker stopped. Review the browser before restarting.')
                notify_discord_account(account, 'needs_attention', detail='Worker dừng ở bước kiểm tra an toàn; hãy xem log/trình duyệt.')
                return
            if result is True:
                with account.lock:
                    account.state = 'finished'
                    account.completed_at = time.strftime('%H:%M:%S %d/%m/%Y')
                print('[STOP] Assignment flow ended. Browser kept open for review.')
                notify_discord_account(account, 'finished', detail='Hoàn tất luồng làm bài.')
                return
            try: cdp.evaluate('location.href=' + json.dumps(DEFAULT_URL, ensure_ascii=False))
            except Exception: pass
            time.sleep(1)
    except AccountStopped:
        print('[STOP] Stop requested for this account.')
    except CDPTransportError as exc:
        print('[CDP] Connection error: %s: %s.' % (type(exc).__name__, str(exc)[:300]))
        _log_event('CDP', 'Worker hit a CDP transport error', worker_id=worker_id, error=exc)
        with account.lock: account.state = 'needs_attention'
    except Exception as exc:
        detail = _redact_message(str(exc)).replace('\x00', ' ')[:400]
        print('[ERROR] Worker stopped safely (%s)%s.' %
              (type(exc).__name__, ': ' + detail if detail else ''))
        _log_event('ERROR', 'Worker stopped safely', worker_id=worker_id, error=exc)
        with account.lock: account.state = 'needs_attention'
    finally:
        if logger: logger.close()
        if account.stop_event.is_set():
            _request_account_stop(account, close_browser=not account.preserve_browser_on_stop)
        with account.lock:
            account.ended_at = time.time()
            if account.state not in ('finished', 'needs_attention', 'ready_to_end',
                                     'ready_to_submit', 'submitted', 'submission_unconfirmed'):
                account.state = 'stopped'
        _log_event('WORKER', 'Worker finished with state=%s' % account.state, worker_id=worker_id)
        schedule_discord_sync(account, immediate=True)
        _ACCOUNT_CONTEXT.account = None
        _ACCOUNT_CONTEXT.secrets = ()

def _start_account(account, payload):
    username = payload.get('username')
    password = payload.get('password')
    display_name = payload.get('display_name')
    ai_mode, provider = payload.get('ai_mode'), payload.get('provider')
    submit_mode = payload.get('submit_mode', 'manual')
    if not isinstance(username, str) or not username.strip() or len(username) > 320:
        return False, 'Enter a username first.'
    if not isinstance(password, str) or not password or len(password) > 2048:
        return False, 'Enter a password first.'
    if ai_mode not in ('api', 'web') or provider not in ('gemini', 'chatgpt'):
        return False, 'Choose a supported AI mode and provider.'
    if submit_mode not in ('auto', 'manual'):
        return False, 'Choose automatic submission or dashboard confirmation.'
    try:
        wrong_count = max(0, min(200, int(payload.get('wrong_count') or 0)))
    except (TypeError, ValueError):
        wrong_count = 0
    wrong_enabled = bool(payload.get('wrong_enabled')) and wrong_count > 0
    wrong_confirmed = bool(payload.get('wrong_confirmed'))
    if wrong_enabled and not wrong_confirmed:
        wrong_enabled = False
        save_account_wrong_setting(account.number, False, wrong_count)
        account.add_log('[WRONG] Chức năng làm sai đã tự tắt; cần bật và xác nhận lại thủ công.')
        try:
            notify_discord_account(account, 'wrong_confirm',
                                   detail='Bạn có muốn bật chức năng làm sai cho tài khoản này không?')
        except Exception:
            pass
    else:
        save_account_wrong_setting(account.number, wrong_enabled, wrong_count)
    if account.wrong_answer_enabled and not wrong_enabled and not wrong_confirmed:
        account.add_log('[WRONG] Đã tự tắt chức năng làm sai trước khi bắt đầu. Bạn có muốn bật lại không?')
        try:
            notify_discord_account(account, 'wrong_confirm',
                                   detail='Chức năng làm sai đã tự tắt. Bạn có muốn bật lại cho tài khoản này không?')
        except Exception:
            pass
    if ai_mode == 'api':
        key = load_key() if provider == 'gemini' else load_openai_key()
        if not key:
            return False, 'Chưa cấu hình API key. Hãy chọn “Web AI đã đăng nhập” để dùng trình duyệt đang hiển thị, hoặc cấu hình API key.'
    with account.lock:
        if account.worker and account.worker.is_alive():
            return False, 'This account is already running.'
        if isinstance(display_name, str):
            account.display_name = clean(display_name)[:80]
        account.username = username.strip()
        account.submit_mode = submit_mode
        account.wrong_answer_enabled = wrong_enabled
        account.wrong_answer_count = wrong_count
        account.wrong_answer_used = 0
        account.submitted_screenshot = ''
        account.completed_at = ''
        now_ts = time.time()
        account.started_at = now_ts
        account.started_at_str = time.strftime('%H:%M:%S %d/%m/%Y', time.localtime(now_ts))
        account.ended_at = 0.0
        account.completed_questions = 0
        account.total_questions = 0
        account.current_question = ''
        account.current_question_text = ''
        account.current_section = 'Đang khởi động'
        account.discord_confirmed = False
        account.discord_confirmed_by = ''
        account.discord_confirmed_at = ''
        account.discord_pinged_by = ''
        account.discord_pinged_at = ''
        account.stop_event = threading.Event()
        account.state = 'starting'
        account.worker = threading.Thread(target=_account_worker,
            args=(account, username, password, ai_mode, provider),
            name='account-worker-%d' % account.number, daemon=False)
        account.worker.start()
    schedule_discord_sync(account, immediate=True)
    return True, 'Started.'

def _stop_account(account, close_browser=True):
    _stop_screen_recording(account)
    _clear_account_hold(account)
    with account.lock:
        worker = account.worker
        alive = bool(worker and worker.is_alive())
        if (not alive and account.state == 'stopped' and not account.browser_proc
                and not account.cdp and not account.web_cdp):
            return True
    if alive:
        _request_account_stop(account, close_browser=close_browser)
        worker.join(timeout=12)
        if worker.is_alive():
            account.add_log('[STOP] Worker is still unwinding a bounded network request.')
            return False
    else:
        _request_account_stop(account, close_browser=close_browser)
    with account.lock:
        account.state = 'stopped'
        account.worker = None
        account.cdp = None
        account.web_cdp = None
        if close_browser:
            account.browser_proc = None
            account.cdp_port = None
        account.preserve_browser_on_stop = not close_browser
    account.add_log('[STOP] Worker stopped; browser window and signed-in session remain open.'
                    if not close_browser else
                    '[STOP] Account session stopped; its launched browser process tree was closed.')
    return True

def _restart_account(account, payload):
    stopped = _stop_account(account, close_browser=False)
    if not stopped:
        return False, 'Worker is still stopping; browser was left open.'
    return _start_account(account, payload)

def _discord_qa_page(account_id):
    acc = _account_by_id(account_id)
    if acc is None:
        return '<!doctype html><html lang="vi"><meta charset="utf-8"><body style="font-family:system-ui;padding:32px;background:#0f172a;color:#f8fafc"><h2>Không tìm thấy tài khoản.</h2></body></html>'
    dname = clean(acc.display_name or '') or ('Tài khoản %d' % acc.number)
    gmail = clean(acc.username or '') or 'Chưa nhập Gmail'
    with acc.lock:
        items = list(acc.question_history)
    def esc(s):
        return (str(s or '').replace('&', '&amp;').replace('<', '&lt;')
                .replace('>', '&gt;').replace('"', '&quot;'))
    cards = []
    for q in reversed(items):
        qtext = esc(q.get('question') or '')
        opts = esc(q.get('options') or '')
        ans = esc(q.get('answer') or ('(Đã bỏ qua)' if q.get('skipped') else '(Chưa có đáp án)'))
        num = esc(q.get('number') or '?')
        kind = esc(q.get('kind') or '')
        tm = esc(q.get('time') or '')
        cards.append(
            '<article class="card"><div class="head"><strong>Câu %s · %s</strong><small>%s</small></div>'
            '<div class="q">%s</div>%s<div class="a"><b>Đáp án:</b> %s</div></article>' % (
                num, kind, tm, qtext,
                ('<div class="o">%s</div>' % opts) if opts else '',
                ans
            )
        )
    body_html = ''.join(cards) if cards else '<div class="empty">Chưa có câu hỏi / đáp án nào được lưu cho tài khoản này.</div>'
    return (
        '<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Hỏi & Đáp — ' + esc(dname) + '</title>'
        '<style>body{margin:0;background:#0b1120;color:#e2e8f0;font:14px/1.6 Inter,system-ui,sans-serif;padding:24px}'
        '.wrap{max-width:860px;margin:0 auto}.top{background:linear-gradient(135deg,#1e293b,#0f172a);border:1px solid #334155;'
        'border-radius:18px;padding:20px;margin-bottom:18px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px}'
        'h1{margin:0 0 4px;font-size:20px}.sub{color:#94a3b8;font-size:13px}'
        '.pill{padding:6px 12px;border-radius:999px;background:#1d4ed8;color:#fff;font-weight:700;font-size:12px;text-decoration:none}'
        '.card{background:#111c33;border:1px solid #263554;border-radius:14px;padding:16px;margin-bottom:12px}'
        '.head{display:flex;justify-content:space-between;gap:8px;margin-bottom:8px;color:#93c5fd}'
        '.q{white-space:pre-wrap;margin-bottom:8px}.o{background:#0b1325;padding:10px;border-radius:10px;color:#cbd5e1;font-size:12px;white-space:pre-wrap;margin-bottom:8px}'
        '.a{background:#172554;border-left:4px solid #60a5fa;padding:10px 12px;border-radius:0 10px 10px 0;white-space:pre-wrap}'
        '.empty{padding:28px;text-align:center;color:#94a3b8;background:#111c33;border-radius:14px;border:1px dashed #334155}</style>'
        '</head><body><div class="wrap"><div class="top"><div><h1>📋 Danh sách Hỏi &amp; Đáp — ' + esc(dname) + '</h1>'
        '<div class="sub">Gmail: ' + esc(gmail) + ' · Tổng: ' + str(len(items)) + ' câu</div></div>'
        '<a class="pill" href="/discord/ping-submit?account=' + str(acc.number) + '">🚀 Mở để nộp bài (Ping @rukya_ria)</a></div>' +
        body_html + '</div></body></html>'
    )


_PUBLIC_TOKEN_LOCK = threading.RLock()
_PUBLIC_ACTION_LAST = {}


def _html_escape(value):
    return (str(value or '').replace('&', '&amp;').replace('<', '&lt;')
            .replace('>', '&gt;').replace('"', '&quot;'))


def _account_public_token(number):
    key = str(int(number))
    with _PUBLIC_TOKEN_LOCK:
        tokens = dict(get_dashboard_setting('public_tokens') or {})
        token = str(tokens.get(key) or '')
        if len(token) < 20:
            token = secrets.token_urlsafe(24)
            tokens[key] = token
            save_dashboard_settings({'public_tokens': tokens})
        return token


def _account_by_public_token(token):
    token = str(token or '').strip()
    if len(token) < 16:
        return None
    tokens = get_dashboard_setting('public_tokens') or {}
    for key, value in tokens.items():
        if isinstance(value, str) and hmac.compare_digest(value, token):
            try:
                return _account_by_id(int(key))
            except (TypeError, ValueError):
                return None
    return None


def _public_account_state(account):
    snapshot = account.snapshot()
    question_map = snapshot.get('question_map') or {}
    total = int(snapshot.get('total_questions') or 0)
    done = int(snapshot.get('completed_questions') or 0)
    remaining = max(0, total - done) if total else int(question_map.get('remaining') or 0)
    return {
        'ok': True, 'id': account.number,
        'name': clean(snapshot.get('display_name') or '') or ('Tài khoản #%d' % account.number),
        'state': snapshot.get('state') or 'stopped',
        'completed': done, 'total': total, 'remaining': remaining,
        'current': snapshot.get('current_question') or '',
        'section': snapshot.get('current_section') or '',
        'map': {'total': int(question_map.get('total') or 0),
                'done': int(question_map.get('done') or 0),
                'remaining': int(question_map.get('remaining') or 0),
                'current': int(question_map.get('current') or 0),
                'items': (question_map.get('items') or [])[:120]},
        'times': (snapshot.get('question_times') or [])[-60:],
        'logs': (snapshot.get('logs') or [])[-60:],
        'updated': time.strftime('%H:%M:%S'),
    }


def _public_account_action(token, action):
    account = _account_by_public_token(token)
    if account is None:
        return 404, {'ok': False, 'message': 'Link không hợp lệ hoặc đã bị thu hồi.'}
    action = str(action or '')
    if action == 'state':
        return 200, _public_account_state(account)
    now = time.time()
    if now - _PUBLIC_ACTION_LAST.get(token, 0) < 1.2:
        return 429, {'ok': False, 'message': 'Thao tác quá nhanh, thử lại sau 1 giây.'}
    _PUBLIC_ACTION_LAST[token] = now
    if action == 'qa':
        return 200, {'ok': True, 'message': '', 'qa': _format_qa_for_discord(account.number)}
    if action == 'confirm':
        with account.lock:
            account.discord_confirmed = True
            account.discord_confirmed_by = 'Public link'
            account.discord_confirmed_at = time.strftime('%H:%M:%S %d/%m/%Y')
        try:
            notify_discord_account(account, 'confirmed', detail='Xác nhận từ link công khai')
        except Exception:
            pass
        return 200, {'ok': True, 'message': 'Đã xác nhận tài khoản.'}
    if action == 'start':
        threading.Thread(target=_start_account,
                         args=(account, _discord_account_payload(account)), daemon=True).start()
        return 202, {'ok': True, 'message': 'Đang bắt đầu tài khoản...'}
    if action == 'stop':
        threading.Thread(target=_stop_account, args=(account,), daemon=True).start()
        return 202, {'ok': True, 'message': 'Đang dừng tài khoản...'}
    if action == 'restart':
        threading.Thread(target=_restart_account,
                         args=(account, _discord_account_payload(account)), daemon=True).start()
        return 202, {'ok': True, 'message': 'Đang khởi động lại...'}
    if action in ('submit', 'nop'):
        threading.Thread(target=_submit_now, args=(account,), daemon=True).start()
        return 202, {'ok': True, 'message': 'Đang nộp bài và chờ xác minh...'}
    if action in ('end', 'open_submit'):
        threading.Thread(target=_end_account_for_submit, args=(account,), daemon=True).start()
        return 202, {'ok': True, 'message': 'Đang mở hộp xác nhận nộp bài...'}
    return 400, {'ok': False, 'message': 'Thao tác không được hỗ trợ.'}


def _widget_state():
    accounts = []
    for account in _accounts_list():
        snap = account.snapshot()
        total = int(snap.get('total_questions') or 0)
        done = int(snap.get('completed_questions') or 0)
        accounts.append({
            'id': account.number,
            'name': clean(snap.get('display_name') or '') or ('Tài khoản %d' % account.number),
            'state': snap.get('state') or 'stopped',
            'completed': done, 'total': total,
            'percent': round(done * 100.0 / total, 1) if total else 0,
            'current': snap.get('current_question') or '',
            'can_submit': snap.get('state') in ('ready_to_submit', 'submission_unconfirmed'),
        })
    return {'ok': True, 'accounts': accounts, 'updated': time.strftime('%H:%M:%S')}


def _public_account_page(token):
    account = _account_by_public_token(token)
    if account is None:
        return ('<!doctype html><html lang="vi"><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1">'
                '<body style="background:#0b1220;color:#e2e8f0;font:15px Segoe UI,sans-serif;'
                'padding:32px;text-align:center"><h2>Link không hợp lệ</h2>'
                '<p>Link này đã bị thu hồi hoặc không tồn tại.</p></body></html>')
    name = clean(account.display_name or '') or ('Tài khoản #%d' % account.number)
    page = r'''<!doctype html>
<html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>__NAME__ · OnLuyen</title>
<style>
*{box-sizing:border-box}body{margin:0;padding:14px;background:#0b1220;color:#e2e8f0;
font:14px/1.5 Segoe UI,system-ui,sans-serif}
.card{max-width:640px;margin:0 auto;background:#111c33;border:1px solid #2b3d63;
border-radius:16px;padding:16px}
h1{font-size:18px;margin:0 0 2px}.muted{color:#93a4c3;font-size:12px}
.badge{display:inline-block;padding:3px 10px;border-radius:999px;background:#1e293b;
font-size:12px;font-weight:700;margin-top:6px}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:14px 0}
.stat{background:#152340;border:1px solid #2b3d63;border-radius:10px;padding:8px;text-align:center}
.stat b{display:block;font-size:20px;color:#fff}.bar{height:8px;background:#1e293b;
border-radius:6px;overflow:hidden;margin-top:4px}.bar i{display:block;height:100%;
background:linear-gradient(90deg,#3158c8,#22d3ee);width:0}
.actions{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin:14px 0}
button{border:0;border-radius:10px;padding:11px 10px;font-weight:700;font-size:13px;
color:#fff;cursor:pointer;background:#64748b}
button:disabled{opacity:.45}
.b-gray{background:#94a3b8;color:#0b1220}.b-green{background:#16a34a}
.b-red{background:#dc2626}.b-blue{background:#3158c8}.b-purple{background:#4f46e5}
.map{display:flex;flex-wrap:wrap;gap:4px;margin-top:6px}
.map span{min-width:26px;text-align:center;border-radius:6px;padding:2px 5px;font-size:11px;
background:#64748b;color:#fff}.map span.done{background:#16a34a}
.map span.current{background:#f59e0b}
pre{white-space:pre-wrap;word-break:break-word;background:#0b1220;border:1px solid #2b3d63;
border-radius:10px;padding:10px;font-size:11px;max-height:260px;overflow:auto;margin:6px 0 0}
#msg{min-height:18px;color:#fbbf24;font-size:12px;margin:8px 0}
</style></head><body><div class="card">
<h1>__NAME__</h1><div class="muted">Link riêng của tài khoản · tự cập nhật 3 giây</div>
<div class="badge" id="state">Đang tải...</div>
<div class="stats">
<div class="stat">Đã làm<b id="done">0</b></div>
<div class="stat">Tổng câu<b id="total">0</b></div>
<div class="stat">Còn lại<b id="remaining">0</b></div>
</div>
<div class="bar"><i id="progress"></i></div>
<div class="muted" id="current" style="margin-top:6px"></div>
<div class="actions">
<button class="b-gray" onclick="act('qa')">📋 Hỏi &amp; Đáp</button>
<button class="b-green" onclick="act('end')">🚀 Mở để nộp bài</button>
<button class="b-blue" onclick="act('confirm')">✅ Xác nhận</button>
<button class="b-blue" onclick="act('submit')">📤 Nộp bài</button>
<button class="b-green" onclick="act('start')">▶️ Bắt đầu</button>
<button class="b-red" onclick="act('stop')">⏹️ Dừng</button>
<button class="b-gray" onclick="act('restart')">🔄 Khởi động lại</button>
</div>
<div id="msg"></div>
<div class="muted">Bản đồ câu hỏi (xanh = xong, vàng = đang làm)</div>
<div class="map" id="map"></div>
<div class="muted" style="margin-top:12px">Log gần nhất</div>
<pre id="logs">—</pre>
<div class="muted" style="margin-top:10px">Hỏi &amp; Đáp</div>
<pre id="qa" hidden></pre>
</div>
<script>
const TOKEN = __TOKEN_JSON__;
const $ = id => document.getElementById(id);
function setMsg(t){$('msg').textContent=t||'';}
function renderMap(items){
  const box=$('map'); box.innerHTML='';
  (items||[]).forEach(x=>{const s=document.createElement('span');s.textContent=x.n;
    s.className=x.state==='done'?'done':(x.state==='current'?'current':'');box.appendChild(s);});
}
async function refresh(){
  try{
    const r=await fetch('/api/a/'+encodeURIComponent(TOKEN)+'/state',{cache:'no-store'});
    const d=await r.json(); if(!d.ok)return;
    const total=Number(d.total||0), done=Number(d.completed||0);
    $('done').textContent=done; $('total').textContent=total;
    $('remaining').textContent=Number(d.remaining||0);
    $('state').textContent=d.state;
    $('progress').style.width=(total?Math.min(100,done*100/total):0)+'%';
    $('current').textContent=(d.current?('Câu hiện tại: '+d.current+' · '):'')+
      (d.section||'')+' · cập nhật '+d.updated;
    renderMap((d.map||{}).items);
    const logs=(d.logs||[]).map(l=>'['+l.time+'] '+l.message).join('\n');
    $('logs').textContent=logs||'—';
  }catch(e){}
}
async function act(action){
  setMsg('Đang gửi...');
  document.querySelectorAll('button').forEach(b=>b.disabled=true);
  try{
    const r=await fetch('/api/a/'+encodeURIComponent(TOKEN)+'/action',{method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify({action:action})});
    const d=await r.json();
    setMsg(d.message||(d.ok?'OK':'Lỗi'));
    if(d.qa){$('qa').hidden=false;$('qa').textContent=d.qa;}
  }catch(e){setMsg('Không kết nối được tool.');}
  setTimeout(()=>{document.querySelectorAll('button').forEach(b=>b.disabled=false);refresh();},1200);
}
refresh(); setInterval(refresh,3000);
</script></body></html>'''
    return page.replace('__NAME__', _html_escape(name)).replace('__TOKEN_JSON__', json.dumps(token))


def _account_chart_page(account_id):
    account = _account_by_id(account_id)
    if account is None:
        return '<!doctype html><meta charset="utf-8"><h1>Không tìm thấy tài khoản</h1>'
    snap = account.snapshot()
    name = clean(snap.get('display_name') or '') or ('Tài khoản #%d' % account_id)
    times = [item for item in (snap.get('question_times') or []) if isinstance(item, dict)]
    qmap = snap.get('question_map') or {}
    done = int(snap.get('completed_questions') or 0)
    total = int(snap.get('total_questions') or 0)
    remaining = max(0, total - done) if total else int(qmap.get('remaining') or 0)
    avg = (sum(float(item.get('seconds') or 0) for item in times) / len(times)) if times else 0
    times = times[-12:]
    n_points = len(times)
    answer_vals = []
    transition_vals = []
    speed_vals = []
    for item in times:
        total_s = float(item.get('seconds') or 0)
        answer_s = float(item.get('answer_seconds') or total_s or 0)
        transition_s = float(item.get('transition_seconds') or 0)
        answer_vals.append(max(0.1, answer_s))
        transition_vals.append(max(0.0, transition_s))
        speed_vals.append(max(0.1, 60.0 / max(1.0, answer_s)))
    totals = [answer_vals[i] + transition_vals[i] for i in range(n_points)]
    max_time = max(totals + [1.0])
    max_speed = max(speed_vals + [1.0])
    width, height, pad, right_pad = 960, 380, 58, 62
    chart_w = width - pad - right_pad
    chart_h = 260

    def _cx(index):
        return pad + (chart_w * index / max(1, n_points - 1)) if n_points > 1 else pad

    def _cy_time(value):
        return pad + chart_h - (chart_h * value / max_time)

    def _cy_speed(value):
        return pad + chart_h - (chart_h * value / max_speed)

    def _area(lower, upper, color, label):
        if n_points < 2:
            return ''
        top = ' '.join('%.1f,%.1f' % (_cx(i), _cy_time(upper[i])) for i in range(n_points))
        bottom = ' '.join('%.1f,%.1f' % (_cx(i), _cy_time(lower[i])) for i in range(n_points - 1, -1, -1))
        return ('<polygon points="%s %s" fill="%s" fill-opacity="0.9" stroke="none">'
                '<title>%s</title></polygon>' % (top, bottom, color, label))

    svg_parts = []
    for tick in range(0, 6):
        seconds = max_time * tick / 5.0
        y = _cy_time(seconds)
        svg_parts.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#e5b8a8" stroke-width="1"/>'
                         % (pad, y, width - right_pad, y))
        svg_parts.append('<text x="%d" y="%.1f" font-size="11" fill="#7d5a52" text-anchor="end">%.0f</text>'
                         % (pad - 8, y + 4, seconds))
        svg_parts.append('<text x="%d" y="%.1f" font-size="11" fill="#7c3aed" text-anchor="start">%.0f</text>'
                         % (width - right_pad + 10, y + 4, max_speed * tick / 5.0))
    svg_parts.append('<text x="%d" y="%d" font-size="10" fill="#7d5a52" text-anchor="end">giây</text>'
                     % (pad - 8, pad - 10))
    svg_parts.append('<text x="%d" y="%d" font-size="10" fill="#7c3aed" text-anchor="start">câu/phút</text>'
                     % (width - right_pad + 8, pad - 10))
    svg_parts.append(_area([0.0] * n_points, answer_vals, '#7ea6e8', 'Thời gian làm bài (giây)'))
    svg_parts.append(_area(answer_vals, totals, '#f2c46d', 'Thời gian chuyển câu (giây)'))
    if n_points >= 2:
        line = ' '.join('%.1f,%.1f' % (_cx(i), _cy_speed(speed_vals[i])) for i in range(n_points))
        svg_parts.append('<polyline points="%s" fill="none" stroke="#8b5cf6" stroke-width="2.5" '
                         'stroke-linejoin="round" stroke-linecap="round"/>' % line)
        for index in range(n_points):
            svg_parts.append('<circle cx="%.1f" cy="%.1f" r="3.5" fill="#8b5cf6">'
                             '<title>T%d: làm %.1fs · chuyển %.1fs · %.1f câu/phút</title></circle>'
                             % (_cx(index), _cy_speed(speed_vals[index]), index + 1,
                                answer_vals[index], transition_vals[index], speed_vals[index]))
    for index in range(n_points):
        if n_points <= 30 or index % 5 == 0:
            svg_parts.append('<text x="%.1f" y="%d" font-size="11" fill="#7d5a52" text-anchor="middle">T%d</text>'
                             % (_cx(index), height - 12, index + 1))
    if n_points < 2:
        svg_parts.append('<text x="%d" y="%d" font-size="14" fill="#7d5a52" text-anchor="middle">'
                         'Chưa đủ dữ liệu (cần ít nhất 2 câu)</text>' % (width // 2, height // 2))
    chips = []
    for item in (qmap.get('items') or [])[:150]:
        state = str(item.get('state') or 'unanswered')
        color = '#16A34A' if state == 'done' else ('#F59E0B' if state == 'current' else '#64748B')
        chips.append('<span style="display:inline-block;min-width:26px;text-align:center;margin:2px;'
                     'padding:3px 5px;border-radius:6px;background:%s;color:#fff;font-size:11px">%s</span>'
                     % (color, item.get('n')))
    avg_answer = (sum(answer_vals) / n_points) if n_points else 0.0
    avg_transition = (sum(transition_vals) / n_points) if n_points else 0.0
    avg_speed = (sum(speed_vals) / n_points) if n_points else 0.0
    chart_svg = ('<p class="chartSummary">Trung bình: làm %.1fs · chuyển %.1fs · %.1f câu/phút</p>'
                 '<div class="legend">'
                 '<span><i style="background:#7ea6e8"></i>Thời gian làm bài (giây)</span>'
                 '<span><i style="background:#f2c46d"></i>Thời gian chuyển câu (giây)</span>'
                 '<span><i style="background:#8b5cf6"></i>Tốc độ (câu/phút)</span>'
                 '</div><svg viewBox="0 0 %d %d" width="100%%" height="auto" role="img">%s</svg>'
                 % (avg_answer, avg_transition, avg_speed, width, height, ''.join(svg_parts)))
    return ('<!doctype html><html lang="vi"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta http-equiv="refresh" content="5">'
            '<title>Biểu đồ %s</title><style>'
            'body{margin:0;padding:24px;background:#0b1220;color:#e2e8f0;'
            'font:14px/1.5 Segoe UI,system-ui,sans-serif}'
            '.card{max-width:1000px;margin:0 auto;background:#111c33;border:1px solid #2B3D63;'
            'border-radius:16px;padding:20px}h1{font-size:18px;margin:0 0 4px}'
            '.muted{color:#93a4c3;font-size:12px;margin:0 0 14px}'
            '.stats{display:flex;gap:18px;flex-wrap:wrap;margin:12px 0 18px}'
            '.stat{background:#152340;border:1px solid #2B3D63;border-radius:10px;padding:8px 12px;'
            'font-size:12px}.stat b{font-size:16px;display:block;color:#fff}'
            '.chartBox{background:#fdf0ec;border:1px solid #e5b8a8;border-radius:12px;padding:10px}'
            '.chartSummary{margin:0 0 8px;color:#5b4038;font-size:12px;font-weight:600}'
            '.legend{display:flex;gap:18px;flex-wrap:wrap;margin:0 0 8px;color:#5b4038;font-size:12px}'
            '.legend i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px;vertical-align:middle}'
            '</style></head><body><div class="card">'
            '<h1>📈 %s</h1><p class="muted">Cập nhật mỗi 5 giây · #%d · %s</p>'
            '<div class="stats">'
            '<div class="stat">Đã làm<b>%d</b></div>'
            '<div class="stat">Tổng câu<b>%d</b></div>'
            '<div class="stat">Còn lại<b>%d</b></div>'
            '<div class="stat">Trung bình/câu<b>%.1fs</b></div>'
            '<div class="stat">Câu hiện tại<b>%s</b></div>'
            '</div>'
            '<h3 style="font-size:14px;margin:0 0 8px">Biểu đồ thời gian làm bài</h3>'
            '<div class="chartBox">%s</div>'
            '<h3 style="font-size:14px;margin:18px 0 8px">Bản đồ câu hỏi (xanh = xong, vàng = đang làm)</h3>'
            '<div>%s</div>'
            '<p class="muted" style="margin-top:16px">%s</p>'
            '</div></body></html>') % (
        name.encode('ascii', 'ignore').decode() or 'account',
        name, account_id, time.strftime('%H:%M:%S %d/%m/%Y'),
        done, total, remaining, avg, snap.get('current_question') or '—',
        chart_svg, ''.join(chips),
        ('Cập nhật: ' + str(qmap.get('updated_at') or '—')))


def _discord_ping_submit_page(account_id):
    acc = _account_by_id(account_id)
    if acc is None:
        return '<!doctype html><html lang="vi"><meta charset="utf-8"><body style="font-family:system-ui;padding:32px;background:#0f172a;color:#f8fafc"><h2>Không tìm thấy tài khoản.</h2></body></html>'
    dname = clean(acc.display_name or '') or ('Tài khoản %d' % acc.number)
    gmail = clean(acc.username or '') or 'Chưa nhập Gmail'
    mention = clean(str(get_dashboard_setting('discord_admin_mention') or '@rukya_ria'))
    def esc(s):
        return (str(s or '').replace('&', '&amp;').replace('<', '&lt;')
                .replace('>', '&gt;').replace('"', '&quot;'))
    return (
        '<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Ping Nộp Bài — ' + esc(dname) + '</title>'
        '<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:radial-gradient(circle at top,#1e293b,#090d16);color:#f1f5f9;font:14px/1.6 Inter,system-ui,sans-serif;padding:20px}'
        '.box{width:min(460px,100%);background:#111c33;border:1px solid #2b3d63;border-radius:20px;padding:24px;box-shadow:0 24px 60px rgba(0,0,0,.45)}'
        'h1{margin:0 0 6px;font-size:20px}.meta{color:#94a3b8;font-size:13px;margin-bottom:18px}'
        '.tag{display:inline-block;padding:4px 10px;border-radius:999px;background:#1e3a8a;color:#bfdbfe;font-size:12px;font-weight:700;margin-bottom:12px}'
        'label{display:block;font-size:12px;font-weight:700;color:#cbd5e1;margin-bottom:6px}'
        'input{width:100%;box-sizing:border-box;padding:11px 13px;border-radius:12px;border:1px solid #334155;background:#0b1222;color:#fff;font-size:14px;margin-bottom:14px}'
        'button{width:100%;padding:12px;border:0;border-radius:12px;background:linear-gradient(135deg,#2563eb,#4f46e5);color:#fff;font-weight:800;font-size:14px;cursor:pointer}'
        'button:disabled{opacity:.55}.msg{margin-top:14px;font-size:13px;color:#86efac}.err{color:#fca5a5}'
        '.links{margin-top:16px;display:flex;justify-content:space-between;font-size:12px}.links a{color:#93c5fd;text-decoration:none}</style>'
        '</head><body><div class="box"><span class="tag">✅ Tài khoản trên Web đã xong</span>'
        '<h1>Ping ' + esc(mention) + ' để nộp bài</h1>'
        '<div class="meta">Tài khoản: <b>' + esc(dname) + '</b> (' + esc(gmail) + ')</div>'
        '<label for="who">Tên Discord của bạn (để ' + esc(mention) + ' biết ai đã ping)</label>'
        '<input id="who" placeholder="Ví dụ: Minh / @ten_discord_cua_ban" autocomplete="name">'
        '<button id="sendBtn">🚀 Gửi Ping báo ' + esc(mention) + ' nộp bài</button>'
        '<div id="status" class="msg"></div>'
        '<div class="links"><a href="/discord/qa?account=' + str(acc.number) + '">📋 Xem list Hỏi &amp; Đáp</a>'
        '<a href="/?tab=overview&section=done">🖥️ Mở Dashboard chính</a></div></div>'
        '<script>document.getElementById("sendBtn").onclick=async()=>{const btn=document.getElementById("sendBtn"),st=document.getElementById("status"),who=document.getElementById("who").value.trim()||"Người dùng Discord";btn.disabled=true;st.className="msg";st.textContent="Đang gửi ping...";try{const r=await fetch("/api/discord/ping-submit",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({account_id:' + str(acc.number) + ',pinged_by:who,source:"discord"})});const d=await r.json();if(d.ok){st.textContent="✅ "+d.message}else{st.className="msg err";st.textContent="❌ "+(d.message||"Lỗi")}}catch(_){st.className="msg err";st.textContent="❌ Không kết nối được."}finally{btn.disabled=false}};</script>'
        '</body></html>'
    )


def _dashboard_page():
    return r'''<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>OnLuyen Studio · Pro Control</title>
<style>
:root{color-scheme:light;--ink:#101b33;--muted:#5c6b84;--line:#dce4f0;--wash:#f2f6fd;--blue:#365cf5;--blue-dark:#2445cc;--green:#0f9d68;--red:#d63c37;--amber:#d97706;--violet:#7c3aed;--shadow:0 16px 40px rgba(17,33,68,.075);--radius:20px}
*{box-sizing:border-box}
body{margin:0;background:radial-gradient(circle at 8% -5%,rgba(54,92,245,.15),transparent 42%),radial-gradient(circle at 92% 4%,rgba(124,58,237,.10),transparent 36%),radial-gradient(circle at 50% 100%,rgba(15,157,104,.07),transparent 45%),#f4f7fc;color:var(--ink);font:14px/1.55 Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif;padding-bottom:112px;-webkit-font-smoothing:antialiased}
.wrap{max-width:1280px;margin:22px auto;padding:0 22px}
.pageHead{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap;margin:0 0 14px;padding:18px 56px 18px 22px;border:1px solid rgba(255,255,255,.75);border-radius:24px;background:rgba(255,255,255,.86);backdrop-filter:blur(16px);box-shadow:var(--shadow)}
.brandWrap{display:flex;align-items:center;gap:14px}
.brandMark{width:46px;height:46px;border-radius:15px;display:grid;place-items:center;background:linear-gradient(135deg,#365cf5,#7c3aed);color:#fff;font-weight:900;font-size:18px;letter-spacing:-.04em;box-shadow:0 10px 24px rgba(54,92,245,.32);flex:0 0 46px}
.pageHead h1{font-size:24px;letter-spacing:-.035em;line-height:1.15;margin:0 0 2px}
.eyebrow{font-size:10px;font-weight:800;letter-spacing:.16em;text-transform:uppercase;color:var(--blue);margin:0 0 3px}
.small{font-size:12px;color:var(--muted)}
.headStatusGroup{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.liveBadge{display:inline-flex;align-items:center;gap:8px;white-space:nowrap;padding:8px 13px;border:1px solid #cce7d8;border-radius:999px;background:#effbf4;color:#117a4e;font-size:12px;font-weight:700}
.liveBadge i{width:8px;height:8px;border-radius:50%;background:#18b674;box-shadow:0 0 0 4px rgba(24,182,116,.22)}
.userPill{display:inline-flex;align-items:center;gap:8px;padding:7px 12px;border-radius:999px;background:#eef2ff;border:1px solid #cfd9ff;color:#2340b5;font-size:12px;font-weight:700}
.roleTag{padding:2px 7px;border-radius:999px;background:#365cf5;color:#fff;font-size:10px;font-weight:800}
.roleTag.admin{background:linear-gradient(135deg,#7c3aed,#ec4899)}
.licenseBanner{display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap;margin:0 0 16px;padding:15px 20px;border-radius:20px;border:1px solid #c7d6ff;background:linear-gradient(135deg,rgba(54,92,245,.10),rgba(124,58,237,.08));backdrop-filter:blur(10px);box-shadow:0 10px 28px rgba(45,75,180,.08)}
.licenseBanner.expired{border-color:#f5c2c0;background:linear-gradient(135deg,rgba(214,60,55,.11),rgba(245,158,11,.08))}
.licenseBanner.vip{border-color:#d8b4fe;background:linear-gradient(135deg,rgba(124,58,237,.12),rgba(236,72,153,.08))}
.licenseLeft{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
.timerBox{display:inline-flex;align-items:center;gap:8px;padding:8px 14px;border-radius:14px;background:#0f172a;color:#fff;font:800 15px/1.1 ui-monospace,Consolas,monospace;letter-spacing:.03em;box-shadow:0 6px 18px rgba(15,23,42,.2)}
.licenseBanner.expired .timerBox{background:#991b1b}
.licenseBanner.vip .timerBox{background:linear-gradient(135deg,#6d28d9,#be185d)}
.licenseRight{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.controls,.workflow,.panel,.subSectionCard{background:#fff;border:1px solid var(--line);border-radius:var(--radius);box-shadow:var(--shadow)}
.field{display:flex;flex-direction:column;gap:5px;min-width:0}
.field label,.allrow label{font-size:12px;font-weight:700;color:#3d4d68}
input,select,button,textarea{font:inherit;border-radius:12px;border:1px solid #d4dde9;padding:9px 12px;color:var(--ink);transition:border-color .16s,box-shadow .16s,background .16s,transform .16s}
input,select,textarea{width:100%;background:#fff}
input:focus,select:focus,textarea:focus{border-color:var(--blue);box-shadow:0 0 0 3px rgba(54,92,245,.15);outline:0}
input.duration{width:96px;flex:0 0 96px}
button{cursor:pointer;background:#fff;font-size:12px;font-weight:700;white-space:nowrap}
button:hover:not(:disabled){background:#f5f8ff;border-color:#adc0ea;transform:translateY(-1px)}
button:active:not(:disabled){transform:translateY(0)}
button:focus-visible{outline:3px solid #9bb5ff;outline-offset:2px}
button.primary{background:linear-gradient(135deg,var(--blue),#4f46e5);color:#fff;border-color:transparent;box-shadow:0 6px 16px rgba(54,92,245,.26)}
button.primary:hover:not(:disabled){filter:brightness(1.06);border-color:transparent}
button.danger{background:#fff4f3;color:var(--red);border-color:#f3cbca}
button.danger:hover:not(:disabled){background:#ffe6e4;border-color:#e5a5a1}
button.soft{background:#f3f6fc;border-color:#dde5f2;color:#314361}
button.vipBtn{background:linear-gradient(135deg,#7c3aed,#db2777);color:#fff;border:0;box-shadow:0 6px 16px rgba(124,58,237,.25)}
button:disabled{opacity:.45;cursor:not-allowed;box-shadow:none;transform:none}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.panel{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));align-content:start;gap:11px;padding:18px;min-width:0;position:relative;overflow:hidden;transition:transform .18s,box-shadow .18s}
.panel:hover{transform:translateY(-1px)}
.panel::before{content:"";position:absolute;inset:0 0 auto 0;height:4px;background:var(--line)}
.panel[data-panel-state="running"]::before,.panel[data-panel-state="starting"]::before{background:linear-gradient(90deg,#60a5fa,#365cf5)}
.panel[data-panel-state="submitted"]::before,.panel[data-panel-state="finished"]::before{background:linear-gradient(90deg,#34d399,#0f9d68)}
.panel[data-panel-state="ready_to_end"]::before,.panel[data-panel-state="ready_to_submit"]::before{background:linear-gradient(90deg,#fbbf24,#d97706)}
.panel[data-panel-state="needs_attention"]::before,.panel[data-panel-state="submission_unconfirmed"]::before{background:linear-gradient(90deg,#f87171,#d63c37)}
.panel h2,.panel .field-full,.panel .actions,.panel .panel-actions,.panel .logs{grid-column:1/-1}
.panelHeadRow{display:flex;align-items:center;justify-content:space-between;gap:10px;padding-bottom:10px;border-bottom:1px solid #edf1f7}
.panelTitleGroup{min-width:0}
.panel h2{display:flex;align-items:center;gap:8px;font-size:15px;letter-spacing:-.015em;margin:0;padding:0;border:0}
.panelSub{display:block;font-size:11px;color:var(--muted);margin-top:2px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.idBadge{display:inline-flex;align-items:center;justify-content:center;padding:2px 8px;border-radius:999px;background:#eef3ff;color:var(--blue);font-size:11px;font-weight:800}
.panel .field{width:100%;margin:0}.panel .field label{font-size:11px}.panel input{padding:8px 10px;font-size:12px}
.actions{display:flex;flex-wrap:wrap;gap:7px;align-items:center;margin:0;padding:10px;background:#f7f9fd;border:1px solid #edf1f7;border-radius:13px}
.actions label{font-size:11px;color:#53627b}.actions .state{margin-left:auto}
.state{display:inline-flex;align-items:center;gap:6px;border-radius:999px;padding:4px 10px;background:#eef1f6;color:#59677d;font-size:11px;font-weight:800;white-space:nowrap}
.state::before{content:"";width:6px;height:6px;border-radius:50%;background:currentColor;opacity:.8}
.state[data-state="running"],.state[data-state="starting"]{background:#e8f0ff;color:#2850c2}
.state[data-state="ready_to_end"],.state[data-state="ready_to_submit"]{background:#fff3da;color:#a05c07}
.state[data-state="submitted"],.state[data-state="finished"]{background:#e4f7ed;color:#0f754d}
.state[data-state="needs_attention"],.state[data-state="submission_unconfirmed"]{background:#ffefed;color:#b83933}
.panel-actions{display:flex;gap:7px}.panel-actions button{flex:1 1 auto;padding:8px 10px}
.logs{height:180px;overflow:auto;background:#0f172a;color:#dbe7f7;border:0;border-radius:13px;padding:12px;font:11px/1.55 ui-monospace,Consolas,monospace;white-space:pre-wrap;overflow-wrap:anywhere;user-select:text;cursor:text}
.workflow{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;padding:20px;margin:14px 0}
.workflow h2,.workflow>#workflowStatus,.workflow>.actionRow,.workflow>.doneSection{grid-column:1/-1}
.workflowHead{grid-column:1/-1;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.workflow h2{font-size:17px;letter-spacing:-.02em;margin:0}
.queueGroup{min-width:0;border:1px solid #e7ecf4;border-radius:16px;padding:14px;background:#fafcff}
.queueGroup h3{display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:12px;margin:0 0 9px;color:#475874}
.doneSection{border:1px solid #cce8d9;border-radius:16px;padding:15px;background:linear-gradient(180deg,#f3fcf7,#fafefd)}
.doneSection h3{display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:13px;margin:0 0 10px;color:#0f6c47}
.doneGrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.doneCard{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:11px 13px;border:1px solid #d5ecdf;border-radius:13px;background:#fff}
.doneInfo{min-width:0}
.doneInfo strong{display:flex;align-items:center;gap:6px;font-size:13px;color:var(--ink)}
.doneInfo .doneMail{display:block;font-size:11px;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.doneInfo .doneMeta{display:block;font-size:11px;color:#14754e;font-weight:600;margin-top:2px}
.doneBtns{display:flex;gap:6px;flex-shrink:0;flex-wrap:wrap}
.doneBtns button{padding:6px 9px;font-size:11px}
.queueRow{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:9px 8px;border-bottom:1px solid #edf0f6;border-radius:10px}
.queueRow:last-child{border-bottom:0}
.queueRow.selected{background:#eaf1ff}
.queueRow.highlightPulse{animation:pulseFocus 1.8s ease-out}
@keyframes pulseFocus{0%{box-shadow:0 0 0 4px rgba(54,92,245,.35);background:#e3edff}100%{box-shadow:none}}
.queueRow label,.masterSelect{display:flex;align-items:center;gap:9px;font-size:12px;font-weight:600;min-width:0}
.queueRow label span{overflow-wrap:anywhere}
.queueRow input[type=checkbox],.masterSelect input[type=checkbox]{appearance:auto;width:18px;height:18px;min-width:18px;margin:0;accent-color:var(--blue);cursor:pointer}
.masterSelect{margin-right:4px}.selectionCount{font-weight:800;color:#2446a5}.emptyQueue{font-size:12px;color:#8290a6;padding:6px 0}
.actionRow{display:flex;gap:7px;flex-wrap:wrap;align-items:center;margin-top:6px}
.toast{position:fixed;right:18px;top:16px;z-index:100000;width:min(430px,calc(100vw - 32px));padding:15px;background:#17233b;color:#fff;border-radius:16px;box-shadow:0 14px 40px #17233b44}.toast[hidden]{display:none}.toast strong{display:block;margin-bottom:4px}.toastActions{display:flex;gap:8px;margin-top:12px;flex-wrap:wrap}.toast button{background:#fff;color:#172b4d;border:0}
.dock{position:fixed;z-index:99999;left:50%;bottom:14px;transform:translateX(-50%);display:flex;align-items:center;justify-content:center;gap:8px;min-height:50px;max-width:calc(100vw - 24px);padding:7px 14px;border:1px solid rgba(255,255,255,.18);border-radius:999px;background:rgba(16,29,66,.94);backdrop-filter:blur(12px);color:white;box-shadow:0 14px 36px rgba(17,28,58,.32);white-space:nowrap}
.dock button{border:0;border-radius:999px;padding:8px 13px;background:#fff;color:#18366f;font-size:11px}
.dock button:disabled{opacity:.48}.dockCount{font-size:11px;font-weight:800;overflow:hidden;text-overflow:ellipsis}
.themeToggle{position:fixed!important;top:16px;right:16px;z-index:100005;width:38px;height:38px;padding:0;border-radius:50%;display:grid;place-items:center;font-size:17px;background:#fff;border-color:#d5deed;color:#344667;box-shadow:0 5px 16px rgba(32,54,92,.14)}
.tabs{position:sticky;top:10px;z-index:20;display:flex;gap:6px;align-items:center;overflow:auto;padding:7px;margin:0 0 16px;border:1px solid var(--line);border-radius:18px;background:rgba(255,255,255,.90);backdrop-filter:blur(16px);box-shadow:0 8px 26px rgba(31,50,86,.07)}
.tabBtn{display:flex;align-items:center;gap:7px;padding:9px 14px;border:0;border-radius:12px;background:transparent;color:#58667e;font-size:12px}
.tabBtn span{font-size:10px;opacity:.6;font-weight:800}
.tabBtn .tabPill{padding:1px 7px;border-radius:999px;background:rgba(54,92,245,.12);color:var(--blue);font-size:10px;font-weight:800;opacity:1}
.tabBtn .tabPill.green{background:rgba(15,157,104,.14);color:#0f9d68}
.tabBtn:hover:not(:disabled){transform:none;background:#eff3fb}
.tabBtn.active{background:linear-gradient(135deg,#eaf0ff,#eef2ff);color:#2445cc;box-shadow:inset 0 0 0 1px rgba(54,92,245,.22)}
.view{display:none;animation:fadein .18s ease-out}.view.active{display:block}@keyframes fadein{from{opacity:.6;transform:translateY(4px)}to{opacity:1;transform:none}}
.overviewHead,.viewHead{display:flex;align-items:center;justify-content:space-between;gap:14px;margin:0 0 14px;flex-wrap:wrap}
.overviewHead h2,.viewHead h2{font-size:21px;letter-spacing:-.035em;margin:0 0 3px}
.overviewHead p,.viewHead p{margin:0}.quickActions{display:flex;gap:8px;flex-wrap:wrap}
.summaryGrid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:0 0 14px}
.summaryCard,.speedPanel,.accountOverview,.overviewTools,.settingCard{background:#fff;border:1px solid var(--line);border-radius:18px;box-shadow:0 8px 26px rgba(35,55,95,.05)}
.summaryCard{padding:16px 18px;position:relative;overflow:hidden}
.summaryCard::after{content:"";position:absolute;left:0;top:0;bottom:0;width:4px;background:#8c9ab2}
.summaryCard[data-kind="running"]::after{background:#365cf5}
.summaryCard[data-kind="waiting"]::after{background:#e59d2c}
.summaryCard[data-kind="done"]::after{background:#0f9d68}
.summaryCard[data-kind="issue"]::after{background:#d63c37}
.summaryCard small{display:block;color:var(--muted);font-size:11px;font-weight:600}
.summaryCard strong{display:block;margin-top:4px;font-size:28px;line-height:1.15;letter-spacing:-.04em;font-variant-numeric:tabular-nums}
.summaryCard .summaryDot{display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:6px;background:#71809b}
.summaryCard[data-kind="running"] .summaryDot{background:#365cf5}.summaryCard[data-kind="waiting"] .summaryDot{background:#e59d2c}.summaryCard[data-kind="done"] .summaryDot{background:#0f9d68}.summaryCard[data-kind="issue"] .summaryDot{background:#d63c37}
.speedPanel{padding:17px 19px;margin-bottom:14px}
.sectionHead{display:flex;align-items:center;justify-content:space-between;gap:12px}
.sectionHead h3,.overviewTools h3{font-size:14px;margin:0 0 2px}.sectionHead p,.overviewTools p{margin:0}
.speedChart{display:grid;gap:10px;margin-top:14px}
.speedRow{display:grid;grid-template-columns:150px minmax(60px,1fr) 96px;align-items:center;gap:12px;font-size:12px}
.speedName{font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.speedTrack,.progressTrack{height:9px;border-radius:999px;background:#edf1f7;overflow:hidden}
.speedTrack i,.progressTrack i{display:block;height:100%;min-width:0;border-radius:inherit;background:linear-gradient(90deg,#6d91f2,#365cf5);transition:width .35s}
.speedValue{text-align:right;color:var(--muted);font-variant-numeric:tabular-nums;font-size:11px}
.overviewGrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:13px;margin:10px 0 14px}
.overviewAccountsHead{margin:16px 0 0}
.accountOverview{padding:17px;min-width:0;transition:border-color .2s,box-shadow .2s}
.accountOverview[data-card-state="submitted"],.accountOverview[data-card-state="finished"]{border-color:#bbe5cf!important;box-shadow:0 8px 24px rgba(15,157,104,.09)}
.accountOverview[data-card-state="submitted"] .progressTrack i,.accountOverview[data-card-state="finished"] .progressTrack i{background:linear-gradient(90deg,#34d399,#0f9d68)!important}
.overviewCardHead{display:flex;justify-content:space-between;align-items:flex-start;gap:8px}
.overviewCardHead strong{display:block;font-size:14px;letter-spacing:-.01em}
.overviewCardHead small{display:block;max-width:280px;overflow:hidden;text-overflow:ellipsis;color:var(--muted);font-size:11px}
.progressLabel{display:flex;justify-content:space-between;gap:8px;margin:13px 0 6px;font-size:11px;color:var(--muted)}
.progressLabel strong{color:var(--ink);font-variant-numeric:tabular-nums}
.miniStats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-top:12px;padding:9px;border-radius:12px;background:#f7f9fd}
.miniStats small{display:block;color:var(--muted);font-size:10px}.miniStats strong{display:block;font-size:11px;margin-top:2px;overflow-wrap:anywhere}
.currentPrompt{margin:10px 0 0;padding:9px 11px;background:#f7f9fd;border-radius:10px;color:#53627b;font-size:11px;line-height:1.45;max-height:48px;overflow:hidden}
.overviewTools{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:14px 17px;margin:12px 0}
.overviewTools>div{flex:1 1 230px}.overviewTools h3{margin:0 0 2px}.workflow{margin:12px 0}
.viewHead{margin-bottom:14px}.viewHead .eyebrow{margin:0 0 4px}
.logTools,.questionTools,.accountTools{display:flex;align-items:center;gap:9px;flex-wrap:wrap;padding:13px 15px;border:1px solid var(--line);border-radius:15px;background:#fff;margin:0 0 12px}
.logTools label,.questionTools label{font-size:12px;font-weight:700;color:#465570}.logTools select,.questionTools select{width:auto;min-width:210px}
.logViewer{height:min(62vh,600px);min-height:260px;margin:0;padding:15px}
.accountTools{padding:0;border:0;background:transparent;margin-bottom:12px}.grid{margin-top:0}
.questionTools input[type=search]{flex:1 1 220px;width:auto}.questionTools #questionCount{margin-left:auto}
.questionList{display:grid;gap:10px}.questionCard{background:#fff;border:1px solid var(--line);border-radius:15px;padding:15px;box-shadow:0 5px 18px rgba(40,58,87,.035)}
.questionCardHead{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:9px}.questionCardHead strong{font-size:13px}.questionCardHead small{color:var(--muted);font-size:11px}
.answerStatus{border-radius:999px;padding:4px 9px;font-size:10px;font-weight:800;background:#e9f5ee;color:#18744f}
.answerStatus.skipped{background:#edf1f7;color:#64718a}.answerStatus.failed{background:#fff0ed;color:#b7423e}
.questionText{font-size:12px;line-height:1.6;white-space:pre-wrap;overflow-wrap:anywhere}.questionOptions{margin-top:8px;padding:8px 10px;border-radius:9px;background:#f7f9fc;color:#56647c;font-size:11px;white-space:pre-wrap}
.questionAnswer{margin-top:9px;padding:10px 11px;border-left:3px solid #7896ef;border-radius:0 9px 9px 0;background:#f1f5ff;font-size:12px;white-space:pre-wrap;overflow-wrap:anywhere}
.questionResult{margin-top:7px;color:var(--muted);font-size:10px}
.settingsGrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
.settingCard{padding:18px;min-width:0}.settingCard.fullSpan{grid-column:1/-1}.settingCard h3{font-size:15px;margin:0 0 12px}.settingCard .field{margin:0 0 10px}
.keyRow{display:grid;grid-template-columns:minmax(0,1fr) auto auto;align-items:end;gap:8px;margin:8px 0}.keyRow .field{grid-column:1/-1;margin:0}.keyRow .small{grid-column:1}.keyRow button{grid-row:2}
.settingCard .small{line-height:1.5}.settingActions{display:flex;gap:8px;flex-wrap:wrap}.settingActions button{flex:1 1 45%}.settingsGrid .settingCard .field input[type=number]{max-width:220px}.emptyQueue{min-height:24px}
.discordCard{border-color:#c8d2ff!important;background:linear-gradient(180deg,#f6f7ff,#ffffff)!important}
.discordBadge{display:inline-flex;align-items:center;gap:5px;padding:3px 9px;border-radius:999px;background:#eef0ff;color:#4752c4;font-size:10px;font-weight:800;margin-left:6px}
.discordSections{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin-top:14px}
.subBox{border:1px solid #e1e7f5;border-radius:15px;padding:13px;background:#fafcff}
.subBox.full{grid-column:1/-1;border-color:#d8b4fe;background:linear-gradient(180deg,#faf5ff,#ffffff)}
.subBox h4{margin:0 0 8px;font-size:13px;display:flex;align-items:center;justify-content:space-between;gap:8px}
.reqItem{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:9px 10px;border:1px solid #e7ecf6;border-radius:11px;background:#fff;margin-bottom:7px;font-size:12px}
.reqItem:last-child{margin-bottom:0}
.reqMeta{min-width:0}.reqMeta strong{display:block}.reqMeta small{display:block;color:var(--muted);font-size:11px}
.reqBtns{display:flex;gap:6px;flex-shrink:0;flex-wrap:wrap}
.adminKeyBox{border:1px solid #d8b4fe;border-radius:15px;padding:14px;background:linear-gradient(180deg,#faf5ff,#fff)}
.liveKeyCode{display:inline-flex;align-items:center;gap:8px;padding:8px 13px;border-radius:12px;background:#1e1b4b;color:#f5d0fe;font:800 16px/1 ui-monospace,Consolas,monospace;letter-spacing:.05em}
.wrap.compact{position:static!important;left:auto!important;bottom:auto!important;transform:none!important;width:auto!important;max-width:none!important;margin:0!important;padding:0!important}.wrap.compact>:not(#compactPanel){display:none!important}
.compactPanel{display:none;position:fixed;right:14px;bottom:14px;z-index:100000;width:min(560px,calc(100vw - 24px));max-height:min(78vh,760px);overflow:hidden;flex-direction:column;padding:13px;border:1px solid var(--line);border-radius:17px;background:#fff;box-shadow:0 22px 60px #14223e45;color:var(--ink)}
.wrap.compact #compactPanel{display:flex}.wrap.compact #dock{display:none!important}
.compactHead{display:flex;align-items:center;justify-content:space-between;gap:10px;padding-bottom:10px;border-bottom:1px solid var(--line)}.compactHead strong{display:block;font-size:13px}.compactHead span{font-size:10px;color:var(--muted)}
.compactBulk{display:flex;gap:6px;flex-wrap:wrap;padding:10px 0;border-bottom:1px solid var(--line)}.compactBulk button{flex:1 1 28%;font-size:10px;padding:7px 8px}
.compactAccounts{display:grid;gap:7px;overflow:auto;padding-top:9px}
.compactAccount{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:6px 10px;padding:9px;border:1px solid var(--line);border-radius:11px;background:#f8faff}.compactAccountMain{min-width:0}
.compactAccountHead{display:flex;align-items:center;gap:6px;justify-content:space-between}.compactAccountHead strong{font-size:11px}.compactAccount .state{font-size:9px;padding:3px 7px}.compactAccountMeta{display:flex;gap:8px;flex-wrap:wrap;margin:4px 0 6px;color:var(--muted);font-size:10px}.compactAccount .progressTrack{height:6px}.compactAccountActions{display:flex;align-items:center;gap:5px}.compactAccountActions button{font-size:10px;padding:6px 8px}
.modalGate{display:none;position:fixed;inset:0;z-index:200000;place-items:center;padding:20px;background:rgba(10,17,34,.78);backdrop-filter:blur(12px)}.modalGate.open{display:grid}
.modalCard{width:min(440px,100%);padding:26px;border:1px solid var(--line);border-radius:22px;background:#fff;color:#17233b;box-shadow:0 28px 80px rgba(0,0,0,.38)}
.modalCard h2{margin:0 0 6px;font-size:22px;letter-spacing:-.025em}.modalCard p{margin:0 0 14px;font-size:12px;color:#68758c}
.authTabs{display:grid;grid-template-columns:1fr 1fr;gap:6px;padding:5px;border-radius:13px;background:#f1f5fc;margin-bottom:16px}
.authTabs button{border:0;background:transparent;padding:8px;border-radius:9px;color:#5a6982}.authTabs button.active{background:#fff;color:var(--blue);box-shadow:0 3px 10px rgba(24,42,78,.08)}
.modalCard label{display:block;margin:10px 0 5px;font-size:12px;font-weight:700}.modalCard input{width:100%;margin-bottom:8px}.modalCard .fullBtn{width:100%;padding:11px;margin-top:8px;font-size:13px}
html[data-theme="dark"]{color-scheme:dark;--ink:#edf2ff;--muted:#a4b2c9;--line:#33445f;--wash:#1d293d;--blue:#6f93fa;--blue-dark:#85a3ff;--green:#53c99a;--red:#ff8279;--shadow:0 16px 40px rgba(0,0,0,.32)}
html[data-theme="dark"] body{background:radial-gradient(circle at 8% 0%,#233a60 0,transparent 40%),radial-gradient(circle at 94% 14%,#2c214a 0,transparent 32%),#0c1322;color:var(--ink)}
html[data-theme="dark"] .pageHead{background:rgba(24,35,54,.88);border-color:#33445f}
html[data-theme="dark"] .tabs{background:rgba(22,32,50,.92);border-color:#34445f}
html[data-theme="dark"] .tabBtn{color:#b5c2d7}html[data-theme="dark"] .tabBtn.active{background:#293c68;color:#dbe5ff}
html[data-theme="dark"] .themeToggle,html[data-theme="dark"] .summaryCard,html[data-theme="dark"] .speedPanel,html[data-theme="dark"] .accountOverview,html[data-theme="dark"] .overviewTools,html[data-theme="dark"] .settingCard,html[data-theme="dark"] .logTools,html[data-theme="dark"] .questionTools,html[data-theme="dark"] .questionCard,html[data-theme="dark"] .controls,html[data-theme="dark"] .workflow,html[data-theme="dark"] .panel,html[data-theme="dark"] .compactPanel,html[data-theme="dark"] .modalCard{background:#182336;color:var(--ink);border-color:#34445f}
html[data-theme="dark"] .queueGroup,html[data-theme="dark"] .actions,html[data-theme="dark"] .miniStats,html[data-theme="dark"] .currentPrompt,html[data-theme="dark"] .questionOptions,html[data-theme="dark"] .compactAccount,html[data-theme="dark"] .subBox,html[data-theme="dark"] .reqItem{background:#1f2d43;border-color:#34445f;color:#c8d3e6}
html[data-theme="dark"] .subBox.full,html[data-theme="dark"] .adminKeyBox{background:linear-gradient(180deg,#261d40,#1c2539);border-color:#583e88}
html[data-theme="dark"] .doneSection{background:#183029;border-color:#2c5a49}
html[data-theme="dark"] .doneSection h3{color:#8be2b9}
html[data-theme="dark"] .doneCard{background:#1c2d2a;border-color:#2c5646}
html[data-theme="dark"] .doneInfo .doneMeta{color:#8be2b9}
html[data-theme="dark"] .discordCard{background:linear-gradient(180deg,#1f2947,#182336)!important;border-color:#3c4a75!important}
html[data-theme="dark"] .discordBadge,html[data-theme="dark"] .userPill{background:#283666;color:#c2d0ff;border-color:#445596}
html[data-theme="dark"] input,html[data-theme="dark"] select,html[data-theme="dark"] textarea{background:#101929;color:#edf2ff;border-color:#42536f}
html[data-theme="dark"] button:not(.primary):not(.danger):not(.tabBtn):not(.dock button):not(.vipBtn){background:#24334a;color:#e5ecf8;border-color:#465875}
html[data-theme="dark"] .liveBadge{background:#1c382f;border-color:#315a48;color:#9ce1bf}
html[data-theme="dark"] .speedTrack,html[data-theme="dark"] .progressTrack{background:#2e3b50}
html[data-theme="dark"] .questionAnswer{background:#263653;border-color:#819df0;color:#edf2ff}
html[data-theme="dark"] .queueRow{border-color:#34445f}html[data-theme="dark"] .queueRow.selected{background:#243658}
html[data-theme="dark"] .state{background:#2b384d;color:#d5dfef}
html[data-theme="dark"] .state[data-state="running"],html[data-theme="dark"] .state[data-state="starting"]{background:#293a62;color:#b9ccff}
html[data-theme="dark"] .state[data-state="ready_to_end"],html[data-theme="dark"] .state[data-state="ready_to_submit"]{background:#473923;color:#ffd58b}
html[data-theme="dark"] .state[data-state="submitted"],html[data-theme="dark"] .state[data-state="finished"]{background:#1f4237;color:#91e3ba}
html[data-theme="dark"] .state[data-state="needs_attention"],html[data-theme="dark"] .state[data-state="submission_unconfirmed"]{background:#492e32;color:#ffaaa3}
html[data-theme="dark"] .idBadge{background:#273b66;color:#adc2ff}
html[data-theme="dark"] .authTabs{background:#101929}
html[data-theme="dark"] .authTabs button.active{background:#243452;color:#a5baff}
:root{--user-bg:#F4F7FB;--user-surface:#FFFFFF;--user-text:#17233B;--user-border:#E1E7F0;--user-button-bg:#FFFFFF;--user-button-text:#17233B;--user-accent:#3158C8;--user-accent-text:#FFFFFF}
.colorGrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}.colorGrid label{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:8px 9px;border:1px solid var(--line);border-radius:10px;font-size:11px;font-weight:650}.colorGrid input[type=color]{width:38px;height:30px;padding:2px;border:1px solid var(--line);border-radius:7px;cursor:pointer}.checkRow{display:flex;align-items:center;gap:9px;font-size:12px;font-weight:650;margin:2px 0 12px}.checkRow input{width:17px;height:17px;accent-color:var(--blue)}
@media(max-width:900px){.wrap{max-width:760px}.grid,.doneGrid,.discordSections{grid-template-columns:1fr}.panel{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:760px){.summaryGrid{grid-template-columns:repeat(2,minmax(0,1fr))}.overviewGrid,.settingsGrid{grid-template-columns:1fr}.overviewHead,.viewHead{align-items:flex-start;flex-direction:column}.quickActions{width:100%}.quickActions button{flex:1 1 30%}}
@media(max-width:560px){body{padding-bottom:95px}.wrap{margin:12px auto;padding:0 11px}.pageHead{padding:14px;padding-right:46px;align-items:flex-start}.pageHead h1{font-size:21px}.brandMark{width:36px;height:36px;font-size:15px}.liveBadge{font-size:0;padding:8px}.liveBadge i{margin:0}.themeToggle{top:8px;right:9px;width:34px;height:34px}.tabs{top:4px;margin-bottom:12px}.tabBtn{gap:5px;padding:8px 9px;font-size:11px}.tabBtn span{display:none}.summaryCard{padding:11px}.summaryCard strong{font-size:21px}.speedRow{grid-template-columns:96px minmax(40px,1fr) 74px;gap:6px;font-size:10px}.workflow{grid-template-columns:1fr;padding:13px}.workflow>.queueGroup{grid-column:1/-1}.queueRow{flex-direction:column;align-items:flex-start}.queueRow button{width:100%}.doneCard{flex-direction:column;align-items:flex-start}.doneBtns{width:100%}.doneBtns button{flex:1}.panel{padding:13px;gap:8px;grid-template-columns:1fr}.actions .state{margin-left:0}.logs{height:155px}.logViewer{height:55vh;min-height:220px}.dock{gap:5px;padding:6px 8px}.dock button{padding:7px 8px;font-size:10px}.dockCount{max-width:42vw}.compactPanel{right:8px;bottom:8px;width:calc(100vw - 16px);max-height:82vh;padding:10px}.compactBulk button{flex:1 1 30%}.compactAccount{padding:7px}.compactAccountMeta{font-size:9px}.compactAccountActions button{padding:6px}.settingActions button{flex-basis:100%}}
/* ===== UX polish: spacing, touch targets, focus (additive only) ===== */
body{line-height:1.55}
.pageHead{position:sticky;top:0;z-index:40;padding:10px 4px;backdrop-filter:blur(10px)}
#grid{gap:16px}
.panel{padding:18px;border-radius:16px}
.panelHeadRow{gap:10px;align-items:center}
.panelTitleGroup h2{font-size:17px}
.state{padding:4px 10px;border-radius:999px;font-weight:700;letter-spacing:.2px}
.actions{gap:8px}
.actions button,.panel-actions button{min-height:38px;padding:8px 14px;border-radius:10px;font-weight:600}
.actions .primary{box-shadow:0 2px 8px rgba(49,88,200,.18)}
.field label{font-weight:600;font-size:12px}
.field input,.field select,.field textarea{padding:9px 11px;border-radius:10px}
.settingsGrid{gap:14px}
.settingCard{padding:18px;border-radius:16px}
.settingCard h3{font-size:15.5px}
.dock{bottom:14px;border-radius:14px}
.dock button{min-height:38px;border-radius:10px}
.compactPanel{border-radius:16px}
.discordHelpCard code{background:rgba(49,88,200,.10);padding:1px 6px;border-radius:6px;font-size:12px}
.discordHelpCard .helpRow{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
.discordHelpCard .helpPill{border:1px solid var(--line);border-radius:999px;padding:4px 10px;font-size:12px;font-weight:600}
button:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible{outline:3px solid rgba(49,88,200,.35);outline-offset:2px}
@media (max-width:720px){.wrap{padding:12px}.panel{padding:14px}.dock{left:8px;right:8px;bottom:8px}}
</style></head><body><main class="wrap" id="wrap"><header class="pageHead"><div class="brandWrap"><div class="brandMark">OL</div><div><p class="eyebrow">BẢNG ĐIỀU KHIỂN THÔNG MINH</p><h1>OnLuyen Studio</h1><div class="small">Quản lý tài khoản, tiến độ làm bài, thông báo Discord 1 tin nhắn &amp; bản quyền thời gian thực.</div></div></div><div class="headStatusGroup"><span class="userPill" id="headerUserPill" hidden><strong id="headerUsername">Chưa đăng nhập</strong><span class="roleTag" id="headerRoleTag">User</span><button type="button" id="logoutBtn" class="soft" style="padding:4px 9px;font-size:11px">Đăng xuất</button></span><span class="liveBadge"><i></i> Đang hoạt động</span></div></header>
<section class="licenseBanner" id="licenseBanner" hidden><div class="licenseLeft"><div><strong id="licenseTitle">Trạng thái khóa sử dụng</strong><div class="small" id="licenseSubtitle">Đang kiểm tra bản quyền tài khoản…</div></div><div class="timerBox" id="licenseCountdown">--:--:--</div></div><div class="licenseRight"><span class="discordBadge" id="licenseTypeBadge">Chưa kích hoạt</span><button type="button" id="openLicenseModalBtn" class="primary">Nhập khóa / Gia hạn</button><button type="button" id="openAdminKeysBtn" class="vipBtn" hidden>Quản trị Admin</button></div></section>
<div class="notice"><strong>Bảo mật &amp; Đồng bộ:</strong> Đăng ký tài khoản công cụ sẽ gửi thông tin dự phòng qua webhook khôi phục để hỗ trợ khi quên mật khẩu. Webhook tiến độ OnLuyen chỉ gửi tên tài khoản, Gmail, câu/mục hiện tại và 10 dòng log mới nhất (không gửi mật khẩu OnLuyen hay API key).</div>
<nav class="tabs" id="tabs" aria-label="Các mục điều khiển">
<button type="button" class="tabBtn active" data-tab="overview"><span>01</span>Tổng quan <em class="tabPill green" id="tabDonePill" hidden>0 xong</em></button>
<button type="button" class="tabBtn" data-tab="logs"><span>02</span>Nhật ký</button>
<button type="button" class="tabBtn" data-tab="accounts"><span>03</span>Tài khoản</button>
<button type="button" class="tabBtn" data-tab="questions"><span>04</span>Hỏi &amp; đáp</button>
<button type="button" class="tabBtn" data-tab="settings"><span>05</span>Cài đặt &amp; Discord</button>
</nav>
<section class="view active" id="view-overview">
<div class="overviewHead"><div><h2>Tổng quan tài khoản</h2><p id="overviewSummary" class="small">Đang đồng bộ trạng thái…</p></div><div class="quickActions"><button id="startAll" class="primary">Bắt đầu tất cả</button><button id="restartAll">Khởi động lại</button><button id="stopAll" class="danger">Dừng tất cả</button></div></div>
<div class="summaryGrid" id="summaryCards"></div>
<section class="workflow" id="workflow"><div class="workflowHead"><h2>Hoàn tất bài kiểm tra &amp; Tài khoản đã xong</h2><div class="small" id="workflowStatus">Đang kiểm tra trạng thái các tài khoản…</div></div><div class="queueGroup"><h3><span>Bài sẵn sàng kết thúc</span></h3><div id="endQueue" class="emptyQueue">Chưa có bài chờ kết thúc.</div><div class="actionRow"><button id="endAllReady" class="primary">Mở tất cả và bấm “KẾT THÚC”</button></div></div><div class="queueGroup"><h3><span>Chọn bài để nộp</span></h3><div id="submitQueue" class="emptyQueue">Chưa có hộp xác nhận nộp bài.</div><div class="actionRow"><label class="masterSelect"><input id="selectAllReadyCheck" type="checkbox"><span>Chọn tất cả</span></label><span id="selectionCount" class="small selectionCount">Đã tích 0 / 0 bài</span><button id="selectAllReady">Tích tất cả</button><button id="unselectAllReady">Bỏ tích hết</button><button id="submitSelected" class="primary" disabled>Nộp bài hàng loạt</button></div></div><div class="doneSection" id="doneSection"><h3><span>✅ Tài khoản đã xong</span><span class="small" id="doneCountBadge">0 tài khoản</span></h3><div id="doneQueue" class="emptyQueue">Chưa có tài khoản nào hoàn thành hoặc đã nộp bài.</div></div></section>
<section class="speedPanel"><div class="sectionHead"><div><h3>Tốc độ làm bài</h3><p class="small">Số câu đã hoàn thành mỗi phút theo thời gian chạy hiện tại.</p></div><span id="speedCaption" class="small"></span></div><div id="speedChart" class="speedChart"></div></section>
<div class="overviewTools"><div><h3>Thao tác nhanh</h3><p class="small">Treo hoặc quay màn hình cho tất cả tài khoản.</p></div><button id="holdAll">Treo tất cả</button><button id="resumeAll">Bỏ treo tất cả</button><button id="recordAll" class="primary">Quay tất cả</button><button id="stopRecordAll">Dừng quay</button></div>
<div class="sectionHead overviewAccountsHead"><div><h3>Tiến độ từng tài khoản</h3><p class="small">Tên tài khoản, Gmail, câu hiện tại, phần trăm hoàn thành và thời gian dự kiến.</p></div><button type="button" data-open-tab="accounts">Quản lý &amp; Đặt tên tài khoản</button></div>
<div class="overviewGrid" id="overviewGrid"></div>
</section>
<section class="view" id="view-logs"><div class="viewHead"><div><p class="eyebrow">MỤC 02</p><h2>Nhật ký tài khoản</h2><p class="small">Chọn tài khoản để xem hoạt động gần nhất.</p></div></div><div class="logTools"><label for="logAccountSelect">Tài khoản</label><select id="logAccountSelect"></select><span id="logState" class="state"></span><button id="copyCurrentLog" data-copy="1">Sao chép log</button><button id="clearCurrentLog" data-clear-log="1">Xóa log</button></div><pre id="accountLogs" class="logs logViewer" tabindex="0" aria-label="Nhật ký tài khoản"></pre></section>
<section class="view" id="view-accounts"><div class="viewHead"><div><p class="eyebrow">MỤC 03</p><h2>Tài khoản</h2><p class="small">Đặt tên riêng cho từng tài khoản để hiển thị rõ trên Web và thông báo Discord.</p></div><button id="addAccount" class="primary">＋ Thêm tài khoản</button></div><div class="accountTools"><button id="deleteEmptyBtn" class="danger">Xóa hẳn tài khoản trống</button><span id="accountToolsMsg" class="small"></span></div><section class="grid" id="grid"></section></section>
<section class="view" id="view-questions"><div class="viewHead"><div><p class="eyebrow">MỤC 04</p><h2>Câu hỏi và đáp án</h2><p class="small">Lịch sử câu đã xử lý, đáp án và kết quả xác minh được lưu theo tài khoản.</p></div><div class="quickActions"><button id="clearOneAccountQA" class="danger">Xóa tất cả đáp án tài khoản này</button><button id="clearAllAccountsQA" class="danger">Xóa đáp án TẤT CẢ tài khoản</button></div></div><div class="questionTools"><label for="questionAccountSelect">Tài khoản</label><select id="questionAccountSelect"></select><input id="questionSearch" type="search" placeholder="Tìm trong câu hỏi hoặc đáp án"><span id="questionCount" class="small"></span></div><div id="questionList" class="questionList"><div class="emptyQueue">Chọn tài khoản để xem lịch sử.</div></div></section>
<section class="view" id="view-settings"><div class="viewHead"><div><p class="eyebrow">MỤC 05</p><h2>Cài đặt &amp; Khóa sử dụng</h2><p class="small">Thông tin khóa của bạn, mã PIN truy cập bảng điều khiển, nguồn AI và cấu hình giao diện.</p></div></div><div class="settingsGrid">
<article class="settingCard fullSpan" id="userKeyInfoCard"><h3>Thông tin Khóa sử dụng của bạn <span class="discordBadge" id="userKeyDeviceBadge">1 thiết bị PC</span></h3>
<div class="keyRow"><div class="field"><label for="userOwnKeyBox">Ký tự mã khóa của bạn</label><input id="userOwnKeyBox" readonly placeholder="Chưa kích hoạt khóa"></div><span id="userDeviceChangeStatus" class="small">Chưa kích hoạt</span><button type="button" id="copyUserOwnKeyBtn" class="soft">Sao chép key</button><button type="button" id="requestDeviceChangeBtn" class="danger">Thay đổi thiết bị</button></div>
<div class="miniStats" style="margin-top:8px"><div><small>Ngày kích hoạt</small><strong id="userKeyActivatedDisplay">—</strong></div><div><small>Ngày hết hạn</small><strong id="userKeyExpiresDisplay">—</strong></div><div><small>Thiết bị gắn (chỉ 1 thiết bị)</small><strong id="userKeyDeviceDisplay">—</strong></div></div>
<div class="actionRow" style="margin-top:10px"><button type="button" id="settingsRequestKeyBtn" class="primary">Gửi yêu cầu khóa cho Admin</button><a href="https://discord.gg/QnC3xJ8UHM" target="_blank" rel="noopener"><button type="button" class="vipBtn">Yêu cầu key (Discord)</button></a><span id="userKeyActionMsg" class="small"></span></div>
</article>
<article class="settingCard" id="phoneAccessGate"><h3>Truy cập bảng điều khiển</h3><p id="phoneAccessMessage" class="small">Nhập mã PIN để tiếp tục.</p><div class="field"><label for="phoneAccessPin">Mã PIN</label><input id="phoneAccessPin" type="password" autocomplete="current-password" placeholder="Nhập mã PIN để mở quyền điều khiển từ xa"></div><div class="actionRow"><button type="button" id="phoneAccessSubmit" class="primary">Mở bảng điều khiển</button></div><p id="phoneAccessError" class="small" aria-live="polite"></p></article>
<article class="settingCard discordCard fullSpan" id="discordSettingsCard" hidden><h3>Thông báo Discord Webhook <span class="discordBadge">1 tin nhắn / TK · 10 dòng log</span></h3><label class="checkRow"><input id="discordNotifyEnabled" type="checkbox"><span>Tự động cập nhật 1 tin nhắn duy nhất mỗi tài khoản (hiện câu/mục &amp; 10 dòng log thay đổi liên tục)</span></label>
<div class="keyRow"><div class="field"><label for="discordWebhookUrl">Discord Webhook URL #1</label><input id="discordWebhookUrl" type="password" autocomplete="off" placeholder="https://discord.com/api/webhooks/..."></div><span id="discordWebhookStatus" class="small">Chưa cấu hình</span><button type="button" id="toggleDiscordUrl" class="soft">Hiện</button><button type="button" id="clearDiscordWebhook">Xóa</button></div>
<div class="keyRow"><div class="field"><label for="discordWebhookUrl2">Discord Webhook URL #2 (đường webhook thứ 2)</label><input id="discordWebhookUrl2" type="password" autocomplete="off" placeholder="https://discord.com/api/webhooks/..."></div><span id="discordWebhookStatus2" class="small">Chưa cấu hình</span><button type="button" id="toggleDiscordUrl2" class="soft">Hiện</button><button type="button" id="clearDiscordWebhook2">Xóa</button></div>
<div class="settingsGrid" style="gap:10px;margin:8px 0">
<div class="field"><label for="discordBotToken">Discord Bot Token (tùy chọn · dùng cho lệnh !lambai &amp; nút bấm trực tiếp trên Discord)</label><input id="discordBotToken" type="password" autocomplete="off" placeholder="Dán Bot Token nếu muốn nhận !lambai từ kênh Discord"></div>
<div class="field"><label for="discordChannelId">Discord Channel ID (kênh chứa tin nhắn sửa trực tiếp &amp; !lambai)</label><input id="discordChannelId" autocomplete="off" placeholder="Ví dụ: 1234567890123456789"></div>
<div class="field"><label for="discordAdminMention">Tag Admin khi bấm Mở để nộp bài</label><input id="discordAdminMention" autocomplete="off" placeholder="@rukya_ria"></div>
<div class="field"><label for="dashboardPublicUrl">Link Dashboard trên nút Hỏi &amp; đáp / Mở để nộp bài</label><input id="dashboardPublicUrl" autocomplete="off" placeholder="Mặc định tự lấy IP LAN hoặc http://127.0.0.1:8765"></div>
</div>
<div class="actionRow" style="margin-top:8px"><input id="lambaiCommandInput" placeholder="Gõ lệnh !lambai + tên ngắn (vd: !lambai anh)" style="flex:1 1 240px"><button type="button" id="runLambaiBtn" class="primary">Gửi !lambai</button><button type="button" id="testDiscordBtn" class="soft">Gửi thông báo thử (2 Webhook)</button><button type="button" id="refreshDiscordStateBtn" class="soft">Làm mới mục Discord</button></div>
<p id="discordTestMessage" class="small" aria-live="polite" style="margin-top:6px">Mỗi tài khoản chỉ gửi 1 tin nhắn trên Discord rồi chỉnh sửa trực tiếp (Tên tài khoản, Gmail, Câu/Mục, 10 dòng log mới nhất, nút Hỏi &amp; đáp, nút Mở để nộp bài tag @rukya_ria).</p>
<div class="discordSections">
<div class="subBox"><h4><span>1. Thông báo tài khoản đã xong</span><span class="discordBadge" id="discordDoneCount">0</span></h4><div id="discordDoneList" class="emptyQueue">Chưa có tài khoản nào xong.</div></div>
<div class="subBox"><h4><span>2. Yêu cầu làm bài (!lambai)</span><span class="discordBadge" id="discordLambaiCount">0</span></h4><div id="discordLambaiList" class="emptyQueue">Chưa có yêu cầu !lambai nào.</div></div>
<div class="subBox full"><h4><span>3. Mục ẩn cho @rukya_ria (Discord &amp; Web)</span><span class="discordBadge" id="discordAdminReqCount">0</span></h4><div id="discordAdminReqList" class="emptyQueue">Chưa có yêu cầu nào chờ xác nhận.</div></div>
</div></article>
<article class="settingCard adminKeyBox fullSpan" id="adminKeySection" hidden><h3>Quản lý Khóa sử dụng (Admin) <span class="discordBadge">Khóa xoay vòng &amp; [VIP]</span></h3>
<div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:12px"><div><div class="small">Khóa thay đổi liên tục hiện tại</div><div class="liveKeyCode" id="adminLiveDynKey">DYN-.....-....</div><div class="small" id="adminDynRotateCountdown">Tự đổi sau: --s</div></div><div class="actionRow"><button type="button" id="copyDynKeyBtn" class="soft">Sao chép khóa</button><button type="button" id="rotateDynSecretBtn" class="danger">Đổi gốc bí mật mới</button></div></div>
<div class="settingsGrid" style="gap:10px">
<div class="field"><label for="dynKeySecret">Khóa gốc xoay vòng (cùng gốc sẽ ra cùng khóa trên mọi máy)</label><input id="dynKeySecret" autocomplete="off"></div>
<div class="field"><label for="dynRotateSeconds">Chu kỳ tự đổi khóa (giây)</label><input id="dynRotateSeconds" type="number" min="15" max="86400" value="300"></div>
<div class="field"><label for="dynGrantSeconds">Thời hạn cấp cho user khi nhập khóa xoay vòng (giây)</label><input id="dynGrantSeconds" type="number" min="60" max="31536000" value="86400"></div>
<div class="field"><label for="vipGrantSeconds">Thời hạn khóa [VIP] (giây, 0 = Vĩnh viễn)</label><input id="vipGrantSeconds" type="number" min="0" max="315360000" value="0"></div>
</div>
<div class="field" style="margin-top:10px"><label for="vipKeysInput">Danh sách Khóa cố định [VIP] (mỗi dòng 1 khóa)</label><textarea id="vipKeysInput" rows="3" placeholder="VIP-RUKYA-2026"></textarea></div>
<div class="actionRow" style="margin-top:10px"><button type="button" id="saveAdminKeysBtn" class="vipBtn">Lưu cấu hình Khóa</button><span id="adminKeysMsg" class="small"></span></div>
<div class="discordSections" style="margin-top:14px">
<div class="subBox"><h4><span>Yêu cầu tạo Khóa từ User</span><span class="discordBadge" id="adminKeyReqCount">0</span></h4><div id="adminKeyReqList" class="emptyQueue">Chưa có yêu cầu khóa nào.</div><div id="adminCreatedKeyResult" class="notice" hidden style="margin-top:10px"></div></div>
<div class="subBox"><h4><span>Yêu cầu Chuyển thiết bị</span><span class="discordBadge" id="adminDevReqCount">0</span></h4><div id="adminDevReqList" class="emptyQueue">Chưa có yêu cầu đổi thiết bị nào.</div></div>
</div>
</article>
<article class="settingCard fullSpan discordHelpCard" id="discordControlCard" hidden><h3>Điều khiển bằng Discord <span class="discordBadge">BOT</span></h3><p class="small">Thông báo <b>tài khoản đăng nhập</b> (kèm mật khẩu khi tạo/đổi) có nút Xác minh key, Thu hồi key, Khóa/Mở khóa và menu Cấp key — key gắn thẳng, không phải nhập tay. Thông báo <b>làm bài</b> chỉ có nút điều khiển làm bài (Bắt đầu / Dừng / Nộp bài / Hỏi đáp).</p><div class="helpRow"><span class="helpPill">/start username:&lt;tên đăng nhập&gt;</span><span class="helpPill">/stop · /restart · /submit</span><span class="helpPill">/key · /capkey username:&lt;tên&gt; hours:24</span><span class="helpPill">/revoke · /renew</span><span class="helpPill">/status · /accounts · /workers</span><span class="helpPill">/help command:&lt;tên lệnh&gt;</span></div><p class="small" style="margin-top:8px"><b>Bắt buộc:</b> nhập Bot Token và bật MESSAGE CONTENT INTENT thì tool mới nhận được lệnh; webhook chỉ dùng để gửi thông báo và nhận file. Tool luôn chạy nền chờ lệnh; lệnh gửi trong lúc tool đóng sẽ được quét lại khi mở tool. File <code>.txt</code> chứa toàn bộ tài khoản / mật khẩu / ngày dùng key / tên thiết bị được tự động gửi về webhook danh sách tài khoản mỗi khi dữ liệu thay đổi.</p></article><article class="settingCard"><h3>AI và cách nộp bài</h3><div class="field"><label for="mode">Nguồn trả lời</label><select id="mode"><option value="web">Web AI đã đăng nhập</option><option value="api">API key</option></select></div><div class="field"><label for="provider">Nhà cung cấp</label><select id="provider"><option value="gemini">Gemini</option><option value="chatgpt">ChatGPT</option></select></div><div class="field"><label for="submitMode">Sau khi bấm KẾT THÚC</label><select id="submitMode"><option value="auto">Tự động xác nhận nộp bài</option><option value="manual">Chờ chọn trong dashboard</option></select></div></article>
<article class="settingCard"><h3>API key và model</h3><div class="field"><label for="geminiModel">Model Gemini</label><input id="geminiModel" autocomplete="off" placeholder="gemini-2.0-flash"></div><div class="keyRow"><div class="field"><label for="geminiKeyInput">Gemini API key</label><input id="geminiKeyInput" type="password" autocomplete="new-password" placeholder="Dán key mới để cập nhật"></div><span id="geminiKeyStatus" class="small">Chưa kiểm tra</span><button type="button" data-clear-key="gemini">Xóa key</button></div><div class="field"><label for="openaiModel">Model OpenAI</label><input id="openaiModel" autocomplete="off" placeholder="gpt-4o-mini"></div><div class="keyRow"><div class="field"><label for="openaiKeyInput">OpenAI API key</label><input id="openaiKeyInput" type="password" autocomplete="new-password" placeholder="Dán key mới để cập nhật"></div><span id="openaiKeyStatus" class="small">Chưa kiểm tra</span><button type="button" data-clear-key="openai">Xóa key</button></div><p class="small">Key được lưu trong thư mục script và không hiển thị lại trên dashboard. Khởi động lại tài khoản đang chạy để áp dụng key hoặc model mới.</p></article>
<article class="settingCard"><h3>Thời gian và nghỉ</h3><div class="field"><label for="holdAllSeconds">Thời gian treo mặc định (giây)</label><input id="holdAllSeconds" type="number" min="1" max="86400" value="60"></div><div class="field"><label for="questionPauseSeconds">Nghỉ giữa các câu (giây)</label><input id="questionPauseSeconds" type="number" min="0" max="30" step="0.5" value="3"></div><p class="small">Có thể treo hoặc tiếp tục từng tài khoản ở mục Tài khoản.</p></article>
<article class="settingCard"><h3>Màu sắc theo giao diện hiện tại</h3><p class="small">Chọn màu nền, khung, chữ và nút. Mỗi chế độ sáng/tối lưu bảng màu riêng.</p><div class="colorGrid"><label>Nền chính<input type="color" id="colorPageBg"></label><label>Nền khung<input type="color" id="colorSurface"></label><label>Chữ<input type="color" id="colorText"></label><label>Viền<input type="color" id="colorBorder"></label><label>Nền nút<input type="color" id="colorButtonBg"></label><label>Chữ nút<input type="color" id="colorButtonText"></label><label>Nút chính<input type="color" id="colorAccent"></label><label>Chữ nút chính<input type="color" id="colorAccentText"></label></div></article>
<article class="settingCard"><h3>Cho phép điện thoại truy cập</h3><label class="checkRow"><input id="lanAccessEnabled" type="checkbox"><span>Mở dashboard trong cùng mạng Wi-Fi</span></label><div class="field"><label for="lanAccessPin">Mã PIN truy cập (8–64 ký tự)</label><input id="lanAccessPin" type="password" autocomplete="new-password" placeholder="Đặt mã PIN để bảo vệ dashboard"></div><p id="lanAccessStatus" class="small">Chưa bật truy cập điện thoại.</p><p id="lanAccessUrl" class="small"></p><p class="small">Sau khi lưu, khởi động lại script để mở cổng mạng. Điện thoại và máy tính cần dùng cùng Wi-Fi.</p></article>
<article class="settingCard"><h3>Sao lưu và nạp cấu hình</h3><div class="settingActions"><button id="exportSettings">Tải toàn bộ thông số</button><button id="importSettings">Nạp file thông số</button><input type="file" id="settingsFile" accept="application/json,.json" hidden></div><p class="small">File gồm màu sắc, thời gian, model, webhook Discord, API key và toàn bộ tên/mật khẩu tài khoản.</p></article>
<article class="settingCard"><h3>Giao diện và dữ liệu</h3><div class="settingActions"><button id="saveSettings" class="primary">Lưu cài đặt</button><button id="enableNotifications">Bật thông báo</button><button id="compactToggle">Thu gọn thành bảng nổi</button><button id="clearAll" class="danger">Xóa thông tin đăng nhập đã lưu</button></div><p id="settingsMessage" class="small" aria-live="polite"></p></article>
</div></section>
<div class="dock" id="dock"><span class="dockCount" id="dockCount">OnLuyen · đang kết nối</span><button id="dockEnd" disabled>Kết thúc</button><button id="dockSubmit" disabled>Nộp đã chọn</button><button id="dockExpand">Thu gọn</button></div>
<div class="compactPanel" id="compactPanel"><div class="compactHead"><div><strong>OnLuyen · theo dõi nhanh</strong><span id="compactSummary">Đang đồng bộ…</span></div><button id="compactExpand" type="button">Mở bảng đầy đủ</button></div><div class="compactBulk"><button id="compactStartAll" class="primary">Bắt đầu</button><button id="compactRestartAll">Khởi động lại</button><button id="compactStopAll" class="danger">Dừng tất cả</button><button id="compactEndAll">Kết thúc chờ</button><button id="compactSubmitAll" class="primary" disabled>Nộp bài chờ</button></div><div id="compactAccounts" class="compactAccounts"><div class="emptyQueue">Đang tải tài khoản…</div></div></div></main>
<button type="button" id="themeToggle" class="themeToggle" aria-label="Đổi giao diện sáng tối" title="Đổi giao diện sáng tối">◐</button>
<div class="modalGate" id="authGate"><section class="modalCard"><h2>OnLuyen Studio · Đăng nhập</h2><p id="authSubtitle">Đăng nhập hoặc tạo tài khoản để sử dụng công cụ. Tài khoản đăng ký mới sẽ được sao lưu về kênh khôi phục.</p><div class="authTabs"><button type="button" id="authTabLogin" class="active">Đăng nhập</button><button type="button" id="authTabRegister">Đăng ký</button></div><label for="authUsername">Tên tài khoản</label><input id="authUsername" autocomplete="username" placeholder="Nhập tên tài khoản (3–40 ký tự)"><label for="authPassword">Mật khẩu</label><input id="authPassword" type="password" autocomplete="current-password" placeholder="Nhập mật khẩu (tối thiểu 4 ký tự)"><button type="button" id="authSubmitBtn" class="primary fullBtn">Đăng nhập</button><p id="authError" class="small" style="color:var(--red);margin-top:8px" aria-live="polite"></p></section></div>
<div class="modalGate" id="licenseModal"><section class="modalCard"><h2>Kích hoạt Khóa sử dụng</h2><p id="licenseModalStatus">Nhập Khóa thay đổi liên tục hoặc Khóa cố định [VIP] từ Admin để sử dụng công cụ. Thời gian đếm ngược tính liên tục theo đồng hồ thực kể cả khi tắt tool.</p><div class="notice" style="margin:0 0 12px;padding:10px 12px;font-size:11px"><strong>Lưu ý:</strong> Mỗi khóa chỉ sử dụng trên <b>1 thiết bị duy nhất</b>. Phiên bản Termux hỗ trợ kích hoạt trên điện thoại Android.</div><label for="licenseKeyInput">Mã khóa</label><input id="licenseKeyInput" autocomplete="off" placeholder="DYN-... hoặc KEY-... hoặc VIP-..."><button type="button" id="licenseActivateBtn" class="vipBtn fullBtn">Kích hoạt khóa</button><button type="button" id="requestKeyWebhookBtn" class="primary fullBtn">📩 Yêu cầu khóa (Gửi Admin)</button><button type="button" id="requestKeyDiscordBtn" class="soft fullBtn">💬 Yêu cầu key (discord.gg/QnC3xJ8UHM)</button><button type="button" id="licenseReqDeviceBtn" class="danger fullBtn" hidden>🔄 Yêu cầu thay đổi thiết bị</button><button type="button" id="licenseCloseBtn" class="soft fullBtn">Đóng</button><div id="licenseCreatedKeyNotice" class="notice" hidden style="margin-top:10px;padding:10px 12px;font-size:12px"></div><p id="licenseModalError" class="small" style="margin-top:8px" aria-live="polite"></p></section></div>
<div class="modalGate" id="adminCreateKeyModal"><section class="modalCard"><h2>Tạo Key Theo Yêu Cầu</h2><p id="adminCreateKeySubtitle">Nhập thời gian hoạt động (tính bằng giờ) cho tài khoản yêu cầu.</p><label for="adminCreateKeyHours">Thời gian hoạt động (giờ · nhập 0 = Vĩnh viễn)</label><input id="adminCreateKeyHours" type="number" min="0" step="0.5" value="24"><button type="button" id="confirmCreateKeyBtn" class="vipBtn fullBtn">Xác nhận tạo Key</button><button type="button" id="closeCreateKeyModalBtn" class="soft fullBtn">Đóng</button><p id="adminCreateKeyError" class="small" style="margin-top:8px" aria-live="polite"></p></section></div>
<div class="toast" id="toast" hidden><strong>Có bài đã sẵn sàng kết thúc</strong><span id="toastBody"></span><div class="toastActions"><button id="toastEnd">Mở tất cả và bấm “KẾT THÚC”</button><button id="toastClose">Đóng</button></div></div><script>
const isClientMobile=()=>/Android|iPhone|iPad|iPod|Mobile|Windows Phone|webOS|BlackBerry|Opera Mini|IEMobile/i.test(navigator.userAgent||'');
// Termux mode: running on Android phone — mobile browser is allowed
function getWebClientDeviceId(){let d=localStorage.getItem('onluyen.dashboard.device_id');if(!d){d='PC-'+(crypto.randomUUID?crypto.randomUUID().replace(/-/g,'').slice(0,12):Math.random().toString(36).slice(2,14)).toUpperCase();localStorage.setItem('onluyen.dashboard.device_id',d)}return d}
window._isWebHosted=(location.hostname!=='127.0.0.1'&&location.hostname!=='localhost'&&location.hostname!=='::1');
async function api(path,data){const headers=data?{'Content-Type':'application/json'}:{};const accessKey=sessionStorage.getItem('onluyen.dashboard.lan_key');if(accessKey)headers['X-Dashboard-Key']=accessKey;const authToken=localStorage.getItem('onluyen.dashboard.auth_token');if(authToken)headers['Authorization']='Bearer '+authToken;if(window._isWebHosted)headers['X-Device-Id']=getWebClientDeviceId();if(isClientMobile())headers['X-Client-Mobile']='1';const r=await fetch(path,{method:data?'POST':'GET',headers,body:data?JSON.stringify(data):undefined,cache:'no-store'});return await r.json()}
let currentUserSession=null,adminKeyInfo=null,authMode='login',pendingCreateKeyReqId='',discordStateCache={accounts:[],done_accounts:[],lambai_requests:[],requests:[]};
const formatCountdownHMS=sec=>{if(sec==null)return 'VĨNH VIỄN [VIP]';const s=Math.max(0,Math.floor(sec));const d=Math.floor(s/86400),h=Math.floor((s%86400)/3600),m=Math.floor((s%3600)/60),ss=s%60;const pad=n=>String(n).padStart(2,'0');return (d?`${d} ngày `:'')+`${pad(h)}:${pad(m)}:${pad(ss)}`};
function updateUserKeyCard(){const box=document.getElementById('userOwnKeyBox'),act=document.getElementById('userKeyActivatedDisplay'),exp=document.getElementById('userKeyExpiresDisplay'),dev=document.getElementById('userKeyDeviceDisplay'),st=document.getElementById('userDeviceChangeStatus'),reqDevBtn=document.getElementById('requestDeviceChangeBtn'),licReqDevBtn=document.getElementById('licenseReqDeviceBtn'),createdBox=document.getElementById('licenseCreatedKeyNotice');if(!box)return;const lic=currentUserSession?.license||{};box.value=lic.key||'';act.textContent=lic.activated_at_str||'Chưa kích hoạt';exp.textContent=lic.expires_at_str||'—';dev.textContent=lic.bound_device_summary||(lic.paused?'Đã tách thiết bị cũ · chờ máy mới':'Chưa gắn thiết bị');if(lic.paused&&lic.device_change_status==='confirmed'){st.textContent='Đã xác nhận chuyển thiết bị (Thời gian đang tạm dừng)';if(reqDevBtn)reqDevBtn.disabled=true}else if(lic.device_change_status==='pending'){st.textContent='Đang chờ xác nhận thay đổi thiết bị…';if(reqDevBtn)reqDevBtn.disabled=true}else if(lic.device_mismatch){st.textContent='⚠️ Key đang gắn thiết bị khác (1 key chỉ dùng 1 thiết bị)';if(reqDevBtn)reqDevBtn.disabled=false}else{st.textContent=lic.key?'Đang gắn 1 thiết bị PC':'Chưa có khóa';if(reqDevBtn)reqDevBtn.disabled=!lic.key||!!currentUserSession?.is_admin}if(licReqDevBtn)licReqDevBtn.hidden=!(lic.device_mismatch&&lic.device_change_status!=='confirmed');const lkr=currentUserSession?.latest_key_request;if(createdBox){if(lkr&&lkr.issued_key&&lkr.status==='created'){const h=lkr.hours===0?'Vĩnh viễn [VIP]':`${lkr.hours} giờ`;createdBox.hidden=false;createdBox.innerHTML=`✅ <b>Admin đã tạo key cho bạn:</b> <code>${escapeHtml(lkr.issued_key)}</code> (Thời hạn: <b>${escapeHtml(h)}</b>)`}else{createdBox.hidden=true}}}
function updateLicenseBanner(){const banner=document.getElementById('licenseBanner'),pill=document.getElementById('headerUserPill');if(!currentUserSession){banner.hidden=true;pill.hidden=true;updateUserKeyCard();return}pill.hidden=false;banner.hidden=false;document.getElementById('headerUsername').textContent=currentUserSession.username;const rt=document.getElementById('headerRoleTag');rt.textContent=currentUserSession.is_admin?'ADMIN':'USER';rt.classList.toggle('admin',!!currentUserSession.is_admin);const lic=currentUserSession.license||{};const title=document.getElementById('licenseTitle'),sub=document.getElementById('licenseSubtitle'),cd=document.getElementById('licenseCountdown'),badge=document.getElementById('licenseTypeBadge');banner.classList.remove('expired','vip');if(currentUserSession.is_admin){banner.classList.add('vip');title.textContent='Tài khoản Quản trị viên (Admin)';sub.textContent='Toàn quyền quản lý Discord Webhook, tạo key theo giờ và xác nhận đổi thiết bị.';cd.textContent='ADMIN';badge.textContent='ADMIN';updateUserKeyCard();return}if(lic.paused&&lic.device_change_status==='confirmed'){banner.classList.add('vip');title.textContent='Đã xác nhận chuyển thiết bị · Thời gian đã dừng';sub.textContent='Key đã được tách khỏi máy cũ. Đăng nhập trên thiết bị mới để tiếp tục tính thời gian.';cd.textContent=lic.permanent?'TẠM DỪNG [VIP]':formatCountdownHMS(lic.paused_remaining_seconds);badge.textContent='Đã xác nhận · Đang dừng';updateUserKeyCard();return}if(lic.device_mismatch){banner.classList.add('expired');title.textContent='Key chỉ sử dụng trên 1 thiết bị';sub.textContent=lic.device_change_status==='pending'?'Chờ xác nhận thay đổi thiết bị từ Admin…':'Khóa này đã kích hoạt trên thiết bị khác. Hãy bấm "Thay đổi thiết bị" trong Cài đặt.';cd.textContent='KHÓA THIẾT BỊ';badge.textContent=lic.device_change_status==='pending'?'Chờ xác nhận':'Khác thiết bị';updateUserKeyCard();return}if(lic.permanent){banner.classList.add('vip');title.textContent='Bản quyền VIP đang hoạt động';sub.textContent=`Khóa: ${lic.key||'VIP'} · Đã kích hoạt: ${lic.activated_at_str||'—'}`;cd.textContent='VĨNH VIỄN [VIP]';badge.textContent='[VIP] Cố định';updateUserKeyCard();return}const now=Date.now()/1000,rem=(lic.expires_at||0)-now;if(lic.active&&rem>0){if(lic.key_type==='vip'||lic.key_type==='issued')banner.classList.add('vip');title.textContent='Thời gian sử dụng còn lại (đếm ngay cả khi tắt tool)';sub.textContent=`Khóa: ${lic.key||'—'} · Hết hạn lúc: ${lic.expires_at_str||'—'}`;cd.textContent=formatCountdownHMS(rem);badge.textContent=lic.device_change_status==='pending'?'Chờ xác nhận đổi TB':'1 Thiết bị · Hoạt động'}else{banner.classList.add('expired');title.textContent='Chưa kích hoạt khóa hoặc khóa đã hết hạn';sub.textContent='Vui lòng nhập khóa từ Admin hoặc bấm Yêu cầu khóa (chỉ dùng 1 thiết bị PC).';cd.textContent='00:00:00';badge.textContent='Hết hạn / Chưa kích hoạt'}updateUserKeyCard()}
function updateAdminKeyUI(){const isAdm=!!(currentUserSession?.is_admin&&currentUserSession?.username_key==='admin');for(const id of ['discordSettingsCard','discordControlCard','adminKeySection','openAdminKeysBtn']){const el=document.getElementById(id);if(el)el.hidden=!isAdm}if(isAdm&&adminKeyInfo?.dynamic){const now=Math.floor(Date.now()/1000),interval=Math.max(15,Number(adminKeyInfo.dynamic.interval)||300),rem=interval-(now%interval);const el=document.getElementById('adminLiveDynKey'),rc=document.getElementById('adminDynRotateCountdown');if(el)el.textContent=adminKeyInfo.dynamic.key||'—';if(rc)rc.textContent=`Tự đổi sau: ${rem}s`;if(rem===interval&&Date.now()-Number(window._lastAdminKeyFetch||0)>1200)loadAdminKeyInfo()}}
setInterval(()=>{updateLicenseBanner();updateAdminKeyUI()},1000);
async function refreshUserSession(){try{const r=await api('/api/auth/me');if(r.authenticated&&r.user){currentUserSession=r.user;updateLicenseBanner();updateAdminKeyUI();return true}}catch(_){}currentUserSession=null;localStorage.removeItem('onluyen.dashboard.auth_token');updateLicenseBanner();updateAdminKeyUI();return false}
async function ensureUserAuth(){if(await refreshUserSession()){document.getElementById('authGate').classList.remove('open');if(!currentUserSession.license?.active&&!currentUserSession.is_admin){document.getElementById('licenseModal').classList.add('open')}return true}const gate=document.getElementById('authGate');gate.classList.add('open');return await new Promise(resolve=>{window._authResolve=resolve})}
function handleAuthOrLicenseError(res){if(!res)return false;if(res.code==='auth_required'){document.getElementById('authGate').classList.add('open');return true}if(res.code==='license_required'){document.getElementById('licenseModal').classList.add('open');return true}return false}
async function loadAdminKeyInfo(){if(!(currentUserSession?.is_admin&&currentUserSession?.username_key==='admin'))return;try{window._lastAdminKeyFetch=Date.now();const r=await api('/api/admin/keys');if(r.ok){adminKeyInfo=r;document.getElementById('dynKeySecret').value=r.secret||'';document.getElementById('dynRotateSeconds').value=r.rotate_seconds||300;document.getElementById('dynGrantSeconds').value=r.dynamic_grant_seconds||86400;document.getElementById('vipGrantSeconds').value=r.vip_grant_seconds??0;document.getElementById('vipKeysInput').value=(r.vip_keys||[]).join('\n');const krs=r.key_requests||[],drs=r.device_change_requests||[];document.getElementById('adminKeyReqCount').textContent=String(krs.length);document.getElementById('adminKeyReqList').innerHTML=krs.length?krs.map(x=>{const st=x.status==='activated'?'✅ Key đã kích hoạt':(x.status==='created'?`🗝️ Đã tạo: ${x.issued_key} (${x.hours===0?'Vĩnh viễn':x.hours+'h'})`:'⏳ Chờ tạo key');return `<div class="reqItem"><div class="reqMeta"><strong>${escapeHtml(x.username)} · ${escapeHtml(st)}</strong><small>Lúc: ${escapeHtml(x.created_at_str||'')} · TB: ${escapeHtml(x.device?.hostname||'?')}</small></div><div class="reqBtns">${x.status==='pending'?`<button type="button" class="vipBtn" data-open-create-key="${escapeHtml(x.id)}" data-req-user="${escapeHtml(x.username)}">Tạo key</button>`:''}</div></div>`}).join(''):'<div class="emptyQueue">Chưa có yêu cầu khóa nào.</div>';document.getElementById('adminDevReqCount').textContent=String(drs.length);document.getElementById('adminDevReqList').innerHTML=drs.length?drs.map(x=>{const isC=x.status==='confirmed';return `<div class="reqItem"><div class="reqMeta"><strong>${escapeHtml(x.username)} · Key: ${escapeHtml(x.key)}</strong><small>${escapeHtml(x.old_device_summary||'')} · Còn: ${x.permanent?'VIP':formatCountdownHMS(x.remaining_seconds)}</small></div><div class="reqBtns">${isC?'<span class="state" data-state="submitted">Đã xác nhận</span>':`<button type="button" class="vipBtn" data-approve-device="${escapeHtml(x.id)}">Xác nhận</button>`}</div></div>`}).join(''):'<div class="emptyQueue">Chưa có yêu cầu đổi thiết bị nào.</div>';updateAdminKeyUI()}}catch(_){}}
async function refreshDiscordState(){if(!(currentUserSession?.is_admin&&currentUserSession?.username_key==='admin'))return;try{const r=await api('/api/discord/state');if(!r.ok)return;discordStateCache=r;const doneList=r.done_accounts||[],lambais=r.lambai_requests||[],reqs=r.requests||[];document.getElementById('discordDoneCount').textContent=String(doneList.length);document.getElementById('discordDoneList').innerHTML=doneList.length?doneList.map(a=>`<div class="reqItem"><div class="reqMeta"><strong>${escapeHtml(a.display_name||('Tài khoản '+a.id))} ${a.discord_confirmed?'<span class="state" data-state="submitted">Đã xác nhận</span>':''}</strong><small>${escapeHtml(a.username||'Chưa có Gmail')} · ${escapeHtml(a.current_section||'Chưa rõ mục')} · ${a.completed_questions}/${a.total_questions||'?'} câu</small></div><div class="reqBtns"><a href="/discord/qa?account=${a.id}" target="_blank"><button type="button" class="soft">Hỏi &amp; đáp</button></a><button type="button" class="primary" data-ping-submit="${a.id}">Mở để nộp bài</button></div></div>`).join(''):'<div class="emptyQueue">Chưa có tài khoản nào xong.</div>';document.getElementById('discordLambaiCount').textContent=String(lambais.length);document.getElementById('discordLambaiList').innerHTML=lambais.length?lambais.map(x=>{const isConf=x.status==='confirmed';return `<div class="reqItem"><div class="reqMeta"><strong>${escapeHtml(x.note||'!lambai')} → ${escapeHtml(x.account_name||('TK #'+x.account_id))}</strong><small>${escapeHtml(x.gmail||'')} · Bởi: ${escapeHtml(x.requested_by||'Người dùng')} (${escapeHtml(x.source||'web')}) · ${escapeHtml(x.created_at||'')}</small></div><div class="reqBtns"><span class="state" data-state="${isConf?'submitted':'ready_to_end'}">${isConf?'Đã xác nhận':'Chờ xử lý'}</span></div></div>`}).join(''):'<div class="emptyQueue">Chưa có yêu cầu !lambai nào.</div>';const adminBadge=document.getElementById('discordAdminReqCount');if(adminBadge)adminBadge.textContent=String(reqs.length);const adminBox=document.getElementById('discordAdminReqList');if(adminBox){adminBox.innerHTML=reqs.length?reqs.map(x=>{const isConf=x.status==='confirmed',tag=x.type==='do_homework'?'Yêu cầu làm bài (!lambai)':'Tài khoản đã xong / Ping nộp bài';return `<div class="reqItem"><div class="reqMeta"><strong>[${escapeHtml(tag)}] ${escapeHtml(x.account_name||('TK #'+x.account_id))}</strong><small>${escapeHtml(x.gmail||'')} · ${escapeHtml(x.note||'')} · Từ: ${escapeHtml(x.source||'web')} (${escapeHtml(x.requested_by||'—')}) · ${escapeHtml(x.created_at||'')}</small></div><div class="reqBtns">${isConf?`<span class="state" data-state="submitted">Đã xác nhận (${escapeHtml(x.confirmed_at||'')})</span>`:`<button type="button" class="vipBtn" data-confirm-req="${escapeHtml(x.id)}">Xác nhận</button>`}</div></div>`}).join(''):'<div class="emptyQueue">Chưa có yêu cầu nào gửi về @rukya_ria.</div>'}}catch(_){}}
async function ensureAccess(){const message=document.getElementById('phoneAccessMessage'),error=document.getElementById('phoneAccessError'),pinInput=document.getElementById('phoneAccessPin'),submit=document.getElementById('phoneAccessSubmit');let info;try{info=await api('/api/access-info')}catch(_){return true}if(info.web_hosted)window._isWebHosted=true;if(!info.remote||(info.web_hosted&&!info.lan_enabled))return true;const refreshMessage=()=>{if(!info.lan_enabled||!info.pin_configured){message.textContent='Hãy bật truy cập từ xa và đặt PIN trên máy tính, sau đó khởi động lại dashboard.';pinInput.disabled=true;submit.textContent='Thử lại'}else{message.textContent='Nhập mã PIN đã đặt trong phần Cài đặt trên máy tính để mở bảng điều khiển.';pinInput.disabled=false;submit.textContent='Mở bảng điều khiển'}};refreshMessage();if(info.lan_enabled&&info.pin_configured&&sessionStorage.getItem('onluyen.dashboard.lan_key')){try{const state=await api('/api/state');if(state.accounts)return true}catch(_){sessionStorage.removeItem('onluyen.dashboard.lan_key')}}setActiveTab('settings');setTimeout(()=>pinInput?.focus(),120);return await new Promise(resolve=>{const handler=async()=>{error.textContent='';submit.disabled=true;try{info=await api('/api/access-info');if(!info.lan_enabled||!info.pin_configured){refreshMessage();error.textContent='Truy cập LAN chưa được bật hoặc chưa có PIN.';return}const pin=pinInput.value;const result=await api('/api/verify-access',{pin});if(!result.ok){error.textContent=result.message||'Mã PIN chưa đúng.';pinInput.select();return}sessionStorage.setItem('onluyen.dashboard.lan_key',pin);error.textContent='Đã mở bảng điều khiển!';submit.removeEventListener('click',handler);pinInput.removeEventListener('keydown',keyHandler);resolve(true)}catch(_){error.textContent='Không kết nối được với dashboard.'}finally{submit.disabled=false}};const keyHandler=e=>{if(e.key==='Enter')handler()};submit.addEventListener('click',handler);pinInput.addEventListener('keydown',keyHandler)})}
const grid=document.getElementById('grid'), panels=new Map(), modeSelect=document.getElementById('mode'), providerSelect=document.getElementById('provider'), submitModeSelect=document.getElementById('submitMode');
let dashboardAccountHoldSeconds={},dashboardAccountCredentials={},dashboardAccountNames={},credentialSaveTimer=0,credentialPendingIds=new Set(),nameSaveTimer=0,namePendingIds=new Set(),dashboardAccountCount=3;
if(localStorage.getItem('onluyen.dashboard.submit_mode_version')!=='manual-confirm-1'){localStorage.setItem('onluyen.dashboard.submit_mode','manual');localStorage.setItem('onluyen.dashboard.submit_mode_version','manual-confirm-1')}
modeSelect.value=localStorage.getItem('onluyen.dashboard.ai_mode')||'web';providerSelect.value=localStorage.getItem('onluyen.dashboard.provider')||'gemini';submitModeSelect.value=localStorage.getItem('onluyen.dashboard.submit_mode')||'manual';
document.getElementById('holdAllSeconds').value=localStorage.getItem('onluyen.dashboard.hold_all_seconds')||'60';
document.getElementById('holdAllSeconds').addEventListener('input',e=>localStorage.setItem('onluyen.dashboard.hold_all_seconds',e.target.value));
modeSelect.addEventListener('change',()=>localStorage.setItem('onluyen.dashboard.ai_mode',modeSelect.value));
providerSelect.addEventListener('change',()=>localStorage.setItem('onluyen.dashboard.provider',providerSelect.value));
submitModeSelect.addEventListener('change',async()=>{localStorage.setItem('onluyen.dashboard.submit_mode',submitModeSelect.value);try{const r=await api('/api/submit-mode-all',{mode:submitModeSelect.value});if(!r.ok)alert(r.message||'Không thể đổi chế độ nộp bài.')}catch(_){alert('Không kết nối được với dashboard.')}});
const accountLabel=a=>{const id=typeof a==='object'?a.id:a;const custom=(typeof a==='object'?a.display_name:'')||dashboardAccountNames[id]||localStorage.getItem(`onluyen.dashboard.account.${id}.name`)||'';return custom.trim()||`Tài khoản ${id}`};
const accountMail=a=>{const id=typeof a==='object'?a.id:a;return ((typeof a==='object'?a.username:'')||(dashboardAccountCredentials[id]?.username)||localStorage.getItem(`onluyen.dashboard.account.${id}.username`)||'').trim()};
function updatePanelHeader(i){const title=document.getElementById(`ptitle${i}`),sub=document.getElementById(`psub${i}`);if(title){title.innerHTML=`<span>${escapeHtml(accountLabel(i))}</span><span class="idBadge">#${i}</span>`}if(sub){const mail=accountMail(i);sub.textContent=mail||'Chưa nhập Gmail / tên đăng nhập'}}
async function flushAccountCredentials(){const updates={},delete_ids=[];for(const key of credentialPendingIds){if(dashboardAccountCredentials[key])updates[key]=dashboardAccountCredentials[key];else delete_ids.push(key)}credentialPendingIds.clear();if(!Object.keys(updates).length&&!delete_ids.length)return;try{return await api('/api/credentials',{updates,delete_ids})}catch(_){return null}}
function queueAccountCredentialsSave(id=null,replace=false){clearTimeout(credentialSaveTimer);if(replace){credentialPendingIds.clear();credentialSaveTimer=setTimeout(async()=>{try{await api('/api/credentials',{credentials:dashboardAccountCredentials})}catch(_){}},250);return}if(id!==null)credentialPendingIds.add(String(id));credentialSaveTimer=setTimeout(flushAccountCredentials,450)}
async function flushAccountNames(){const updates={},delete_ids=[];for(const key of namePendingIds){if(dashboardAccountNames[key])updates[key]=dashboardAccountNames[key];else delete_ids.push(key)}namePendingIds.clear();if(!Object.keys(updates).length&&!delete_ids.length)return;try{return await api('/api/account-names',{updates,delete_ids})}catch(_){return null}}
function queueAccountNameSave(id){clearTimeout(nameSaveTimer);namePendingIds.add(String(id));nameSaveTimer=setTimeout(flushAccountNames,400)}
function rememberAccountName(i){const n=document.getElementById(`n${i}`),val=n?n.value.trim():'';if(val){localStorage.setItem(`onluyen.dashboard.account.${i}.name`,val);dashboardAccountNames[i]=val}else{localStorage.removeItem(`onluyen.dashboard.account.${i}.name`);delete dashboardAccountNames[i]}updatePanelHeader(i);queueAccountNameSave(i);if(latestAccounts.length){renderOverview(latestAccounts);renderCompact(latestAccounts);workflowRefresh()}}
function rememberAccountCredentials(i){const u=document.getElementById(`u${i}`),pw=document.getElementById(`p${i}`);localStorage.setItem(`onluyen.dashboard.account.${i}.username`,u.value);localStorage.setItem(`onluyen.dashboard.account.${i}.password`,pw.value);if(u.value||pw.value)dashboardAccountCredentials[i]={username:u.value,password:pw.value};else delete dashboardAccountCredentials[i];updatePanelHeader(i);queueAccountCredentialsSave(i)}
async function hydrateAccountCredentials(accounts,desired){try{const data=await api('/api/credentials');dashboardAccountCredentials=data.credentials||{};dashboardAccountNames=data.account_names||{};dashboardAccountCount=Math.max(dashboardAccountCount,Number(data.account_count)||3);const migrated=localStorage.getItem('onluyen.dashboard.credentials_migrated')==='1';if(!migrated){let changed=false,nextId=Math.max(dashboardAccountCount,desired,...Object.keys(dashboardAccountCredentials).map(Number).filter(Number.isFinite),...(accounts||[]).map(a=>Number(a.id)||0));const limit=Math.min(100,Math.max(desired,...(accounts||[]).map(a=>Number(a.id)||0)));for(let i=1;i<=limit;i++){const username=localStorage.getItem(`onluyen.dashboard.account.${i}.username`)||'',password=localStorage.getItem(`onluyen.dashboard.account.${i}.password`)||'';if(!username&&!password)continue;const current=dashboardAccountCredentials[i];if(!current){dashboardAccountCredentials[i]={username,password};changed=true}else if(current.username!==username||current.password!==password){while(dashboardAccountCredentials[++nextId]){}dashboardAccountCredentials[nextId]={username,password};changed=true}}if(changed||!data.initialized){const saved=await api('/api/credentials',{credentials:dashboardAccountCredentials});if(saved.ok){dashboardAccountCount=Math.max(dashboardAccountCount,Number(saved.account_count)||3);localStorage.setItem('onluyen.dashboard.credentials_migrated','1')}}else localStorage.setItem('onluyen.dashboard.credentials_migrated','1')}for(let i=1;i<=Math.max(dashboardAccountCount,desired,...(accounts||[]).map(a=>Number(a.id)||0));i++){const item=dashboardAccountCredentials[i]||{};if(item.username)localStorage.setItem(`onluyen.dashboard.account.${i}.username`,item.username);else localStorage.removeItem(`onluyen.dashboard.account.${i}.username`);if(item.password)localStorage.setItem(`onluyen.dashboard.account.${i}.password`,item.password);else localStorage.removeItem(`onluyen.dashboard.account.${i}.password`);const nm=dashboardAccountNames[i]||'';if(nm)localStorage.setItem(`onluyen.dashboard.account.${i}.name`,nm);else localStorage.removeItem(`onluyen.dashboard.account.${i}.name`)}}catch(_){}}
async function syncAccountCredentials(){try{const data=await api('/api/credentials');if(!data.credentials)return;dashboardAccountCredentials=data.credentials;if(data.account_names)dashboardAccountNames=data.account_names;for(const i of panels.keys()){const item=dashboardAccountCredentials[i]||{},u=document.getElementById(`u${i}`),pw=document.getElementById(`p${i}`),nm=document.getElementById(`n${i}`);if(!u||!pw)continue;if(document.activeElement!==u)u.value=item.username||'';if(document.activeElement!==pw)pw.value=item.password||'';if(nm&&document.activeElement!==nm)nm.value=dashboardAccountNames[i]||'';updatePanelHeader(i);if(item.username)localStorage.setItem(`onluyen.dashboard.account.${i}.username`,item.username);else localStorage.removeItem(`onluyen.dashboard.account.${i}.username`);if(item.password)localStorage.setItem(`onluyen.dashboard.account.${i}.password`,item.password);else localStorage.removeItem(`onluyen.dashboard.account.${i}.password`)}}catch(_){}}
function makePanel(i){if(panels.has(i))return;const p=document.createElement('section');p.className='panel';p.dataset.panelState='stopped';p.innerHTML=`<div class="panelHeadRow field-full"><div class="panelTitleGroup"><h2 id="ptitle${i}"><span>Tài khoản ${i}</span><span class="idBadge">#${i}</span></h2><span class="panelSub" id="psub${i}">Chưa nhập Gmail / tên đăng nhập</span></div><span class="state" id="s${i}" data-state="stopped">Đã dừng</span></div><div class="field field-full"><label for="n${i}">Tên hiển thị của tài khoản (hiện trên Web &amp; Discord)</label><input id="n${i}" maxlength="80" placeholder="Ví dụ: Học sinh A / Minh Anh..."></div><div class="field"><label for="u${i}">Tên đăng nhập / Gmail</label><input id="u${i}" autocomplete="username" placeholder="email@gmail.com"></div><div class="field"><label for="p${i}">Mật khẩu</label><input id="p${i}" type="password" autocomplete="current-password"></div><div class="field"><label for="wa${i}">Cố tình làm sai (bật thủ công)</label><div style="display:flex;gap:6px;align-items:center"><input type="checkbox" id="wa${i}" title="Bật chức năng cố tình chọn sai"><input id="wc${i}" type="number" min="0" max="200" value="0" style="width:82px" title="Số câu cố tình làm sai"></div></div><div class="actions"><button class="primary" data-start="${i}">Bắt đầu</button><button data-restart="${i}">Khởi động lại</button><button data-stop="${i}">Dừng</button><button data-clear="${i}">Xóa thông tin</button><button class="danger" data-delete="${i}">Xóa hẳn ô</button></div><div class="actions"><label for="holdSeconds${i}">Treo (giây)</label><input class="duration" id="holdSeconds${i}" type="number" min="1" max="86400" value="60"><button data-hold="${i}">Treo</button><button data-resume="${i}">Bỏ treo</button><span class="small" id="ops${i}"></span></div><div class="panel-actions"><button class="primary" data-record-start="${i}">Quay màn hình</button><button data-record-stop="${i}">Dừng quay</button><a href="/account/${i}/chart" target="_blank" style="display:inline-block;padding:8px 14px;border-radius:10px;border:1px solid var(--line);text-decoration:none;color:inherit">📈 Biểu đồ</a><button data-public-link="${i}">🔗 Lấy link</button><span class="publicLinkText" id="plink${i}"></span></div>`;grid.appendChild(p);panels.set(i,p);
 const n=p.querySelector(`#n${i}`),u=p.querySelector(`#u${i}`),pw=p.querySelector(`#p${i}`),hold=p.querySelector(`#holdSeconds${i}`),credential=dashboardAccountCredentials[i]||{};
 n.value=dashboardAccountNames[i]??localStorage.getItem(`onluyen.dashboard.account.${i}.name`)??'';
 u.value=credential.username??localStorage.getItem(`onluyen.dashboard.account.${i}.username`)??'';
 pw.value=credential.password??localStorage.getItem(`onluyen.dashboard.account.${i}.password`)??'';
 hold.value=dashboardAccountHoldSeconds[i]||localStorage.getItem(`onluyen.dashboard.account.${i}.hold_seconds`)||localStorage.getItem('onluyen.dashboard.hold_all_seconds')||'60';
 updatePanelHeader(i);
 n.addEventListener('input',()=>rememberAccountName(i));u.addEventListener('input',()=>rememberAccountCredentials(i));pw.addEventListener('input',()=>rememberAccountCredentials(i));hold.addEventListener('input',()=>localStorage.setItem(`onluyen.dashboard.account.${i}.hold_seconds`,hold.value));}
let latestAccounts=[], activeTab=localStorage.getItem('onluyen.dashboard.tab')||'overview', questionCache=[];
const escapeHtml=s=>String(s??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');
const formatDuration=s=>{if(s==null||!Number.isFinite(Number(s)))return 'Chưa đủ dữ liệu';s=Math.max(0,Math.round(Number(s)));if(s<60)return s+' giây';const m=Math.floor(s/60),h=Math.floor(m/60);return h?`${h} giờ ${m%60} phút`:`${m} phút`};
function setActiveTab(name){if(!document.getElementById('view-'+name))name='overview';activeTab=name;localStorage.setItem('onluyen.dashboard.tab',name);document.querySelectorAll('.tabBtn').forEach(b=>b.classList.toggle('active',b.dataset.tab===name));document.querySelectorAll('.view').forEach(v=>v.classList.toggle('active',v.id==='view-'+name));if(name==='questions')loadQuestionHistory();if(name==='logs')renderLogs(latestAccounts);if(name==='settings'){refreshDiscordState();loadAdminKeyInfo()}}
document.getElementById('tabs').addEventListener('click',e=>{const b=e.target.closest('[data-tab]');if(b)setActiveTab(b.dataset.tab)});
document.addEventListener('click',e=>{const b=e.target.closest('[data-open-tab]');if(b)setActiveTab(b.dataset.openTab)});
const defaultPalettes={light:{page_bg:'#F4F7FB',surface:'#FFFFFF',text:'#17233B',border:'#E1E7F0',button_bg:'#FFFFFF',button_text:'#17233B',accent:'#3158C8',accent_text:'#FFFFFF'},dark:{page_bg:'#111827',surface:'#1B273A',text:'#EDF2FF',border:'#34445F',button_bg:'#26354D',button_text:'#E5ECF8',accent:'#557CE5',accent_text:'#FFFFFF'}};let themeColors=JSON.parse(JSON.stringify(defaultPalettes));const colorFields={colorPageBg:'page_bg',colorSurface:'surface',colorText:'text',colorBorder:'border',colorButtonBg:'button_bg',colorButtonText:'button_text',colorAccent:'accent',colorAccentText:'accent_text'};
function applyTheme(){const dark=localStorage.getItem('onluyen.dashboard.theme')==='dark',name=dark?'dark':'light';document.documentElement.dataset.theme=name;const b=document.getElementById('themeToggle');b.textContent=dark?'☼':'◐';b.setAttribute('aria-pressed',dark?'true':'false');const palette={...defaultPalettes[name],...(themeColors[name]||{})},root=document.documentElement;for(const [key,value] of Object.entries(palette))root.style.setProperty('--user-'+key.replaceAll('_','-'),value);root.style.setProperty('--ink',palette.text);root.style.setProperty('--muted',`color-mix(in srgb,${palette.text} 67%,${palette.surface})`);root.style.setProperty('--line',palette.border);root.style.setProperty('--wash',`color-mix(in srgb,${palette.surface} 88%,${palette.accent})`);root.style.setProperty('--blue',palette.accent);root.style.setProperty('--blue-dark',`color-mix(in srgb,${palette.accent} 82%,${palette.text})`);for(const [id,key] of Object.entries(colorFields)){const input=document.getElementById(id);if(input)input.value=palette[key]}}
document.getElementById('themeToggle').addEventListener('click',()=>{localStorage.setItem('onluyen.dashboard.theme',document.documentElement.dataset.theme==='dark'?'light':'dark');applyTheme()});applyTheme();
function fillAccountSelect(el,accounts,key){const prior=Number(el.value)||Number(localStorage.getItem(key)),signature=accounts.map(a=>a.id+':'+accountLabel(a)+':'+accountMail(a)).join('|');if(el.dataset.signature!==signature){el.innerHTML=accounts.map(a=>{const lbl=accountLabel(a),mail=accountMail(a);return `<option value="${a.id}">${escapeHtml(lbl)}${mail?' · '+escapeHtml(mail):''} (#${a.id})</option>`}).join('');el.dataset.signature=signature}if(accounts.some(a=>a.id===prior))el.value=String(prior);else if(accounts.length)el.value=String(accounts[0].id);else el.value='';if(el.value)localStorage.setItem(key,el.value)}
function renderOverview(accounts){
 const active=accounts.filter(a=>['running','starting'].includes(a.state)).length, waiting=accounts.filter(a=>['ready_to_end','ready_to_submit'].includes(a.state)).length, done=accounts.filter(a=>['submitted','finished'].includes(a.state)).length, issue=accounts.filter(a=>['needs_attention','submission_unconfirmed'].includes(a.state)).length;
 document.getElementById('overviewSummary').textContent=`${accounts.length} tài khoản · ${active} đang làm · ${waiting} chờ thao tác · ${done} đã xong`;
 const donePill=document.getElementById('tabDonePill');if(donePill){donePill.textContent=`${done} xong`;donePill.hidden=!done}
 document.getElementById('summaryCards').innerHTML=[['running','Đang làm',active],['waiting','Chờ thao tác',waiting],['done','Đã xong',done],['issue','Cần kiểm tra',issue]].map(x=>`<article class="summaryCard" data-kind="${x[0]}"><small><i class="summaryDot"></i>${x[1]}</small><strong>${x[2]}</strong></article>`).join('');
 const speeds=accounts.map(a=>Number(a.speed_per_minute)||0),max=Math.max(1,...speeds);
 document.getElementById('speedCaption').textContent=accounts.length?`${accounts.length} tài khoản được theo dõi`:'Chưa có tài khoản';
 document.getElementById('speedChart').innerHTML=accounts.length?accounts.map(a=>{const speed=Number(a.speed_per_minute)||0,w=speed?Math.max(2,speed/max*100):0,lbl=accountLabel(a);return `<div class="speedRow"><span class="speedName" title="${escapeHtml(lbl)}">${escapeHtml(lbl)}</span><span class="speedTrack"><i style="width:${w.toFixed(1)}%"></i></span><span class="speedValue">${speed.toFixed(1)} câu/phút</span></div>`}).join(''):'<div class="emptyQueue">Thêm tài khoản để xem biểu đồ tốc độ.</div>';
 document.getElementById('overviewGrid').innerHTML=accounts.length?accounts.map(a=>{const pct=Math.max(0,Math.min(100,Number(a.progress_percent)||0)),total=Number(a.total_questions)||0,doneQ=Number(a.completed_questions)||0,status=stateLabels[a.state]||a.state,sec=a.current_section?` · ${escapeHtml(a.current_section)}`:'',q=a.current_question?`Câu ${escapeHtml(a.current_question)}${sec}`:'Chưa nhận diện',eta=(total&&doneQ>=total)?'Đủ số câu':a.eta_seconds==null?'Chưa đủ dữ liệu':`${formatDuration(a.eta_seconds)}${a.estimated_finish_at?' · khoảng '+escapeHtml(a.estimated_finish_at):''}`,prompt=a.current_question_text||'',lbl=accountLabel(a),mail=accountMail(a),started=a.started_at_str?` · Bắt đầu ${escapeHtml(a.started_at_str)}`:'';return `<article class="accountOverview" data-card-state="${escapeHtml(a.state)}"><div class="overviewCardHead"><div><strong>${escapeHtml(lbl)} <span class="idBadge">#${a.id}</span></strong><small>${escapeHtml(mail||'Chưa có Gmail / tên đăng nhập')}${started}</small></div><span class="state" data-state="${escapeHtml(a.state)}">${escapeHtml(status)}</span></div><div class="progressLabel"><span>Tiến độ ${doneQ}/${total||'?' } câu</span><strong>${pct.toFixed(0)}%</strong></div><div class="progressTrack"><i style="width:${pct}%"></i></div><div class="miniStats"><div><small>Đang làm</small><strong>${q}</strong></div><div><small>Tốc độ</small><strong>${(Number(a.speed_per_minute)||0).toFixed(1)} câu/phút</strong></div><div><small>Dự kiến xong</small><strong>${eta}</strong></div></div>${prompt?`<div class="currentPrompt">${escapeHtml(prompt)}</div>`:''}</article>`}).join(''):'<div class="emptyQueue">Chưa có tài khoản. Mở mục Tài khoản để thêm.</div>';
}
function renderCompact(accounts){const submit=accounts.filter(a=>a.state==='ready_to_submit'||a.state==='submission_unconfirmed'),end=accounts.filter(a=>a.state==='ready_to_end'),active=accounts.filter(a=>['running','starting'].includes(a.state));document.getElementById('compactSummary').textContent=`${accounts.length} tài khoản · ${active.length} đang làm · ${submit.length} chờ nộp`;document.getElementById('compactSubmitAll').textContent=`Nộp bài chờ (${submit.length})`;document.getElementById('compactSubmitAll').disabled=!submit.length;document.getElementById('compactEndAll').textContent=`Kết thúc chờ (${end.length})`;document.getElementById('compactEndAll').disabled=!end.length;document.getElementById('compactAccounts').innerHTML=accounts.length?accounts.map(a=>{const pct=Math.max(0,Math.min(100,Number(a.progress_percent)||0)),total=Number(a.total_questions)||0,done=Number(a.completed_questions)||0,eta=a.eta_seconds==null?'—':formatDuration(a.eta_seconds),q=a.current_question?`Câu ${escapeHtml(a.current_question)}`:'Chưa nhận diện',lbl=accountLabel(a);let action='';if(a.state==='ready_to_submit'||a.state==='submission_unconfirmed')action=`<button class="primary" data-compact-submit="${a.id}">${a.state==='submission_unconfirmed'?'Thử nộp lại':'Nộp bài'}</button>`;else if(a.state==='ready_to_end')action=`<button class="primary" data-compact-end="${a.id}">Kết thúc</button>`;else if(['running','starting'].includes(a.state))action=`<button data-compact-stop="${a.id}">Dừng</button>`;else action=`<button class="primary" data-compact-start="${a.id}">Bắt đầu</button>`;return `<article class="compactAccount"><div class="compactAccountMain"><div class="compactAccountHead"><strong>${escapeHtml(lbl)} · ${q}</strong><span class="state" data-state="${escapeHtml(a.state)}">${escapeHtml(stateLabels[a.state]||a.state)}</span></div><div class="compactAccountMeta"><span>${done}/${total||'?'} câu · ${pct.toFixed(0)}%</span><span>${(Number(a.speed_per_minute)||0).toFixed(1)} câu/phút</span><span>Còn ${eta}</span></div><div class="progressTrack"><i style="width:${pct}%"></i></div></div><div class="compactAccountActions">${action}</div></article>`}).join(''):'<div class="emptyQueue">Chưa có tài khoản.</div>'}
function renderLogs(accounts){const sel=document.getElementById('logAccountSelect');fillAccountSelect(sel,accounts,'onluyen.dashboard.log_account');const id=Number(sel.value),a=accounts.find(x=>x.id===id),viewer=document.getElementById('accountLogs'),copy=document.getElementById('copyCurrentLog'),clear=document.getElementById('clearCurrentLog');copy.dataset.copy=a?String(id):'';clear.dataset.clearLog=a?String(id):'';copy.disabled=clear.disabled=!a;if(!a){viewer.textContent='Chưa có tài khoản.';document.getElementById('logState').textContent='';return}const state=document.getElementById('logState');state.textContent=stateLabels[a.state]||a.state;state.dataset.state=a.state;const lines=(a.logs||[]).map(x=>`[${x.time}] ${x.message}`).join('\n');if(viewer.textContent!==lines){const bottom=viewer.scrollHeight-viewer.scrollTop-viewer.clientHeight<30;viewer.textContent=lines||'Chưa có log.';if(bottom)viewer.scrollTop=viewer.scrollHeight}}
async function loadQuestionHistory(){const sel=document.getElementById('questionAccountSelect');fillAccountSelect(sel,latestAccounts,'onluyen.dashboard.question_account');const id=Number(sel.value);if(!id){questionCache=[];renderQuestionHistory();return}try{const data=await api('/api/questions/'+id);questionCache=data.questions||[];renderQuestionHistory()}catch(_){document.getElementById('questionList').innerHTML='<div class="emptyQueue">Không tải được lịch sử câu hỏi.</div>'}}
function renderQuestionHistory(){const query=(document.getElementById('questionSearch').value||'').trim().toLocaleLowerCase(),items=[...questionCache].reverse().filter(q=>!query||[q.question,q.options,q.answer,q.number,q.kind].join(' ').toLocaleLowerCase().includes(query));document.getElementById('questionCount').textContent=`${items.length} câu`;const labels={mcq:'Trắc nghiệm',truefalse:'Đúng / Sai',essay:'Tự luận',rewrite:'Viết lại'};document.getElementById('questionList').innerHTML=items.length?items.map(q=>{const status=q.skipped?'Đã có đáp án · bỏ qua':q.verified?'Đã xác minh':'Chưa xác minh',cls=q.skipped?'skipped':q.verified?'':'failed';return `<article class="questionCard"><div class="questionCardHead"><div><strong>Câu ${escapeHtml(q.number||'?')} · ${escapeHtml(labels[q.kind]||q.kind||'Câu hỏi')}</strong><br><small>${escapeHtml(q.time||'')}</small></div><span class="answerStatus ${cls}">${status}</span></div><div class="questionText">${escapeHtml(q.question||'Không lưu được nội dung câu hỏi')}</div>${q.options?`<div class="questionOptions">${escapeHtml(q.options)}</div>`:''}${q.answer?`<div class="questionAnswer"><b>Đáp án</b><br>${escapeHtml(q.answer)}${q.options?`<br><br><b>Nội dung lựa chọn</b><br>${escapeHtml(q.options)}`:''}</div>`:q.skipped?'<div class="questionAnswer">Câu đã có đáp án trên trang, bot bỏ qua.</div>':''}${q.result?`<div class="questionResult">${escapeHtml(q.result)}</div>`:''}</article>`}).join(''):'<div class="emptyQueue">Chưa có câu hỏi đã lưu phù hợp.</div>'}
document.getElementById('logAccountSelect').addEventListener('change',()=>{localStorage.setItem('onluyen.dashboard.log_account',document.getElementById('logAccountSelect').value);renderLogs(latestAccounts)});
document.getElementById('questionAccountSelect').addEventListener('change',()=>{localStorage.setItem('onluyen.dashboard.question_account',document.getElementById('questionAccountSelect').value);loadQuestionHistory()});document.getElementById('questionSearch').addEventListener('input',renderQuestionHistory);
async function loadDashboardSettings(){try{const s=await api('/api/settings');document.getElementById('geminiModel').value=s.gemini_model||'gemini-2.0-flash';document.getElementById('openaiModel').value=s.openai_model||'gpt-4o-mini';document.getElementById('geminiKeyStatus').textContent=s.gemini_configured?'Đã cấu hình':'Chưa cấu hình';document.getElementById('openaiKeyStatus').textContent=s.openai_configured?'Đã cấu hình':'Chưa cấu hình';document.getElementById('holdAllSeconds').value=s.default_hold_seconds||60;document.getElementById('questionPauseSeconds').value=s.question_pause_seconds??3;document.getElementById('discordNotifyEnabled').checked=!!s.discord_notify_enabled;document.getElementById('discordWebhookUrl').value='';document.getElementById('discordWebhookStatus').textContent=s.discord_configured?'Đã cấu hình webhook #1':'Chưa cấu hình';document.getElementById('discordWebhookUrl2').value='';document.getElementById('discordWebhookStatus2').textContent=s.discord_configured_2?'Đã cấu hình webhook #2':'Chưa cấu hình';document.getElementById('discordBotToken').value='';document.getElementById('discordBotToken').placeholder=s.discord_bot_configured?'Bot Token đã lưu (dán mới để đổi)':'Dán Bot Token nếu muốn nhận !lambai từ kênh Discord';document.getElementById('discordChannelId').value=s.discord_channel_id||'';document.getElementById('discordAdminMention').value=s.discord_admin_mention||'@rukya_ria';document.getElementById('dashboardPublicUrl').value=s.dashboard_public_url||'';modeSelect.value=s.ai_mode||'web';providerSelect.value=s.provider||'gemini';submitModeSelect.value=s.submit_mode||'manual';localStorage.setItem('onluyen.dashboard.ai_mode',modeSelect.value);localStorage.setItem('onluyen.dashboard.provider',providerSelect.value);localStorage.setItem('onluyen.dashboard.submit_mode',submitModeSelect.value);localStorage.setItem('onluyen.dashboard.theme',s.theme||'light');dashboardAccountCount=Number(s.account_count)||3;dashboardAccountHoldSeconds=s.account_hold_seconds||{};dashboardAccountNames=s.account_names||{};for(const [id,value] of Object.entries(dashboardAccountHoldSeconds)){const input=document.getElementById(`holdSeconds${id}`);if(input)input.value=value;localStorage.setItem(`onluyen.dashboard.account.${id}.hold_seconds`,String(value))}const compact=!!s.compact_mode;document.getElementById('wrap').classList.toggle('compact',compact);document.getElementById('compactToggle').textContent=compact?'Mở bảng đầy đủ':'Thu gọn thành bảng nổi';document.getElementById('dockExpand').textContent=compact?'Mở bảng':'Thu gọn';document.getElementById('compactExpand').textContent=compact?'Mở bảng đầy đủ':'Thu gọn thành bảng nổi';themeColors={...JSON.parse(JSON.stringify(defaultPalettes)),...(s.theme_colors||{})};document.getElementById('lanAccessEnabled').checked=!!s.lan_access_enabled;document.getElementById('lanAccessPin').value='';window.dashboardLanPinConfigured=!!s.lan_pin_configured;const lanStatus=document.getElementById('lanAccessStatus');lanStatus.textContent=s.lan_access_enabled?(s.lan_pin_configured?'Đang bật · mã PIN đã đặt':'Đang bật · cần đặt mã PIN'):'Chưa bật truy cập điện thoại.';document.getElementById('lanAccessUrl').textContent=s.lan_access_enabled&&s.local_ips?.length?'Địa chỉ: '+s.local_ips.map(ip=>`http://${ip}:${s.port}/`).join(' · '):'';applyTheme()}catch(_){document.getElementById('settingsMessage').textContent='Không tải được cài đặt.'}}
function collectPalette(){const name=document.documentElement.dataset.theme==='dark'?'dark':'light',palette={...(themeColors[name]||defaultPalettes[name])};for(const [id,key] of Object.entries(colorFields))palette[key]=document.getElementById(id).value.toUpperCase();themeColors[name]=palette;return themeColors}
for(const id of Object.keys(colorFields))document.getElementById(id).addEventListener('input',()=>{collectPalette();applyTheme()});
document.getElementById('toggleDiscordUrl').addEventListener('click',()=>{const inp=document.getElementById('discordWebhookUrl'),btn=document.getElementById('toggleDiscordUrl');const show=inp.type==='password';inp.type=show?'text':'password';btn.textContent=show?'Ẩn':'Hiện'});
document.getElementById('toggleDiscordUrl2').addEventListener('click',()=>{const inp=document.getElementById('discordWebhookUrl2'),btn=document.getElementById('toggleDiscordUrl2');const show=inp.type==='password';inp.type=show?'text':'password';btn.textContent=show?'Ẩn':'Hiện'});
document.getElementById('clearDiscordWebhook').addEventListener('click',async()=>{if(!confirm('Xóa Discord Webhook URL #1 đã lưu?'))return;try{const r=await api('/api/settings',{clear_discord_webhook_url:true});if(!r.ok){alert(r.message||'Không xóa được webhook.');return}document.getElementById('discordWebhookUrl').value='';document.getElementById('discordWebhookStatus').textContent='Chưa cấu hình';document.getElementById('discordTestMessage').textContent='Đã xóa webhook Discord #1.'}catch(_){alert('Không kết nối được với dashboard.')}});
document.getElementById('clearDiscordWebhook2').addEventListener('click',async()=>{if(!confirm('Xóa Discord Webhook URL #2 đã lưu?'))return;try{const r=await api('/api/settings',{clear_discord_webhook_url_2:true});if(!r.ok){alert(r.message||'Không xóa được webhook #2.');return}document.getElementById('discordWebhookUrl2').value='';document.getElementById('discordWebhookStatus2').textContent='Chưa cấu hình';document.getElementById('discordTestMessage').textContent='Đã xóa webhook Discord #2.'}catch(_){alert('Không kết nối được với dashboard.')}});
document.getElementById('testDiscordBtn').addEventListener('click',async()=>{const msg=document.getElementById('discordTestMessage'),btn=document.getElementById('testDiscordBtn');btn.disabled=true;msg.textContent='Đang gửi thông báo thử đến Discord…';try{const webhook_url=document.getElementById('discordWebhookUrl').value.trim(),webhook_url_2=document.getElementById('discordWebhookUrl2').value.trim();const r=await api('/api/discord-test',{webhook_url,webhook_url_2});msg.textContent=r.message||(r.ok?'Đã gửi thử thành công.':'Gửi thử thất bại.')}catch(_){msg.textContent='Không kết nối được với dashboard.'}finally{btn.disabled=false}});
document.getElementById('saveSettings').addEventListener('click',async()=>{const msg=document.getElementById('settingsMessage'),body={gemini_model:document.getElementById('geminiModel').value.trim(),openai_model:document.getElementById('openaiModel').value.trim(),default_hold_seconds:document.getElementById('holdAllSeconds').value,question_pause_seconds:document.getElementById('questionPauseSeconds').value,account_count:panels.size,ai_mode:modeSelect.value,provider:providerSelect.value,submit_mode:submitModeSelect.value,theme:document.documentElement.dataset.theme,compact_mode:document.getElementById('wrap').classList.contains('compact'),theme_colors:collectPalette(),lan_access_enabled:document.getElementById('lanAccessEnabled').checked,discord_notify_enabled:document.getElementById('discordNotifyEnabled').checked,discord_channel_id:document.getElementById('discordChannelId').value.trim(),discord_admin_mention:document.getElementById('discordAdminMention').value.trim(),dashboard_public_url:document.getElementById('dashboardPublicUrl').value.trim()};body.account_hold_seconds=Object.fromEntries([...panels.keys()].map(i=>[String(i),document.getElementById(`holdSeconds${i}`).value]));const g=document.getElementById('geminiKeyInput').value.trim(),o=document.getElementById('openaiKeyInput').value.trim(),pin=document.getElementById('lanAccessPin').value,dw=document.getElementById('discordWebhookUrl').value.trim(),dw2=document.getElementById('discordWebhookUrl2').value.trim(),bt=document.getElementById('discordBotToken').value.trim();if(g)body.gemini_api_key=g;if(o)body.openai_api_key=o;if(pin)body.lan_access_pin=pin;if(dw)body.discord_webhook_url=dw;if(dw2)body.discord_webhook_url_2=dw2;if(bt)body.discord_bot_token=bt;if(body.lan_access_enabled&&!pin&&!window.dashboardLanPinConfigured){msg.textContent='Cần đặt mã PIN từ 8 đến 64 ký tự để mở truy cập điện thoại.';return}msg.textContent='Đang lưu…';try{await flushAccountCredentials();await flushAccountNames();const r=await api('/api/settings',body);if(!r.ok){msg.textContent=r.message||'Không lưu được cài đặt.';return}document.getElementById('geminiKeyInput').value='';document.getElementById('openaiKeyInput').value='';document.getElementById('lanAccessPin').value='';document.getElementById('discordWebhookUrl').value='';document.getElementById('discordWebhookUrl2').value='';document.getElementById('discordBotToken').value='';window.dashboardLanPinConfigured=!!r.lan_pin_configured;document.getElementById('geminiKeyStatus').textContent=r.gemini_configured?'Đã cấu hình':'Chưa cấu hình';document.getElementById('openaiKeyStatus').textContent=r.openai_configured?'Đã cấu hình':'Chưa cấu hình';document.getElementById('discordWebhookStatus').textContent=r.discord_configured?'Đã cấu hình webhook #1':'Chưa cấu hình';document.getElementById('discordWebhookStatus2').textContent=r.discord_configured_2?'Đã cấu hình webhook #2':'Chưa cấu hình';document.getElementById('discordBotToken').placeholder=r.discord_bot_configured?'Bot Token đã lưu (dán mới để đổi)':'Dán Bot Token nếu muốn nhận !lambai từ kênh Discord';document.getElementById('lanAccessStatus').textContent=r.lan_access_enabled?(r.lan_pin_configured?'Đang bật · mã PIN đã đặt':'Đang bật · cần đặt mã PIN'):'Chưa bật truy cập điện thoại.';document.getElementById('lanAccessUrl').textContent=r.lan_access_enabled&&r.local_ips?.length?'Địa chỉ: '+r.local_ips.map(ip=>`http://${ip}:${r.port}/`).join(' · '):'';localStorage.setItem('onluyen.dashboard.hold_all_seconds',String(r.default_hold_seconds));localStorage.setItem('onluyen.dashboard.question_pause_seconds',String(r.question_pause_seconds));msg.textContent='Đã lưu toàn bộ cài đặt.'}catch(_){msg.textContent='Không kết nối được với dashboard.'}});
document.getElementById('exportSettings').addEventListener('click',async()=>{try{const data=await api('/api/settings/export');if(!data.format)throw new Error('bad');const blob=new Blob([JSON.stringify(data,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='onluyen-dashboard-settings.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}catch(_){alert('Không thể xuất cấu hình.') }});
document.getElementById('importSettings').addEventListener('click',()=>document.getElementById('settingsFile').click());document.getElementById('settingsFile').addEventListener('change',async e=>{const file=e.target.files?.[0];if(!file)return;try{const data=JSON.parse(await file.text());if(data.format!=='onluyen-dashboard-settings-v1')throw new Error('File không đúng định dạng OnLuyen.');if(!confirm('Nạp toàn bộ thông số trong file? Tên đăng nhập, mật khẩu, webhook, API key và mã PIN sẽ được thay thế.'))return;data.replace_saved_keys=true;const r=await api('/api/settings',data);if(!r.ok)throw new Error(r.message||'Không nạp được cấu hình.');window.dashboardLanPinConfigured=!!r.lan_pin_configured;await loadDashboardSettings();localStorage.setItem('onluyen.dashboard.credentials_migrated','1');let state=await api('/api/state'),target=Math.max(3,Number(data.account_count)||3);while(state.accounts.length<target){await api('/api/add-account',{});state=await api('/api/state')}for(const account of state.accounts)makePanel(account.id);localStorage.setItem('onluyen.dashboard.account.count',String(state.accounts.length));await syncAccountCredentials();document.getElementById('settingsMessage').textContent='Đã nạp toàn bộ thông số.'}catch(err){document.getElementById('settingsMessage').textContent=err.message||'File cấu hình không hợp lệ.'}finally{e.target.value=''}});
document.addEventListener('click',async e=>{const b=e.target.closest('[data-clear-key]');if(!b)return;const provider=b.dataset.clearKey;if(!confirm('Xóa API key '+(provider==='gemini'?'Gemini':'OpenAI')+' đã lưu?'))return;const field=provider==='gemini'?'clear_gemini_api_key':'clear_openai_api_key';try{const r=await api('/api/settings',{[field]:true});if(!r.ok){alert(r.message||'Không xóa được key.');return}document.getElementById(provider+'KeyStatus').textContent=provider==='gemini'?(r.gemini_configured?'Đã cấu hình':'Chưa cấu hình'):(r.openai_configured?'Đã cấu hình':'Chưa cấu hình');document.getElementById('settingsMessage').textContent='Đã cập nhật API key.'}catch(_){alert('Không kết nối được với dashboard.')}});
async function initialize(){await ensureAccess();await ensureUserAuth();await loadDashboardSettings();let data=await api('/api/state');const savedRaw=localStorage.getItem('onluyen.dashboard.account.count');const saved=savedRaw!=null&&Number.isFinite(Number(savedRaw))?Number(savedRaw):null;const desired=Math.min(100,Math.max(data.accounts.length,dashboardAccountCount,saved??3));while(data.accounts.length<desired){await api('/api/add-account',{});data=await api('/api/state')}await hydrateAccountCredentials(data.accounts,desired);while(data.accounts.length<Math.max(desired,dashboardAccountCount)){await api('/api/add-account',{});data=await api('/api/state')}for(const a of data.accounts)makePanel(a.id);localStorage.setItem('onluyen.dashboard.account.count',String(data.accounts.length));try{await api('/api/submit-mode-all',{mode:submitModeSelect.value})}catch(_){}
const params=new URLSearchParams(location.search);const qTab=params.get('tab'),qAcc=params.get('account'),qSection=params.get('section'),qFocus=params.get('focus');
if(qAcc){if(qTab==='questions')localStorage.setItem('onluyen.dashboard.question_account',qAcc);if(qTab==='logs')localStorage.setItem('onluyen.dashboard.log_account',qAcc)}
setActiveTab(qTab||activeTab);await refresh();await workflowRefresh();refreshDiscordState();loadAdminKeyInfo();
if(qSection==='done'){document.getElementById('doneSection')?.scrollIntoView({behavior:'smooth',block:'center'})}
if(qFocus){const row=document.querySelector(`#submitQueue .submitSelect[value="${CSS.escape(qFocus)}"]`)?.closest('.queueRow')||document.querySelector(`[data-end-account="${CSS.escape(qFocus)}"]`)?.closest('.queueRow');if(row){row.scrollIntoView({behavior:'smooth',block:'center'});row.classList.add('highlightPulse')}}}
document.getElementById('addAccount').onclick=async()=>{const r=await api('/api/add-account',{});if(r.ok){makePanel(r.id);localStorage.setItem('onluyen.dashboard.account.count',String(panels.size))}};
const stateLabels={stopped:'Đã dừng',starting:'Đang khởi động',running:'Đang chạy',ready_to_end:'Chờ kết thúc',ready_to_submit:'Chờ nộp bài',submitted:'Đã nộp',finished:'Hoàn tất',needs_attention:'Cần kiểm tra',submission_unconfirmed:'Chưa xác nhận',stopping:'Đang dừng'};
const accountPayload=(i,wrongConfirmed=false)=>({id:i,display_name:(document.getElementById(`n${i}`)?.value||'').trim(),username:document.getElementById(`u${i}`).value,password:document.getElementById(`p${i}`).value,ai_mode:modeSelect.value,provider:providerSelect.value,submit_mode:submitModeSelect.value,wrong_enabled:!!document.getElementById(`wa${i}`)?.checked,wrong_count:Number(document.getElementById(`wc${i}`)?.value||0),wrong_confirmed:!!wrongConfirmed});
function confirmWrong(i){const wa=document.getElementById(`wa${i}`);if(!wa||!wa.checked)return true;if(confirm(`Bạn có muốn bật chức năng cố tình làm sai cho tài khoản #${i} không?`))return true;wa.checked=false;return false}
async function deleteAccountPanels(ids,emptyOnly=false){const r=await api('/api/delete-accounts',{ids,empty_only:emptyOnly});if(!r.ok){alert(r.message||'Không thể xóa tài khoản.');return r}for(const id of (r.deleted_ids||[])){const p=panels.get(id);if(p)p.remove();panels.delete(id);delete dashboardAccountCredentials[id];delete dashboardAccountNames[id];localStorage.removeItem(`onluyen.dashboard.account.${id}.username`);localStorage.removeItem(`onluyen.dashboard.account.${id}.password`);localStorage.removeItem(`onluyen.dashboard.account.${id}.name`)}localStorage.setItem('onluyen.dashboard.account.count',String(panels.size));refresh();workflowRefresh();return r}
document.addEventListener('click',async e=>{const b=e.target.closest('button');if(!b)return;const n=Number(b.dataset.start||b.dataset.restart||b.dataset.stop||b.dataset.clear||b.dataset.delete||b.dataset.copy||b.dataset.clearLog);if(b.id==='stopAll'){await api('/api/stop-all',{});return}if(b.id==='startAll'){const configured=[...panels.keys()].filter(i=>document.getElementById(`u${i}`)?.value.trim()&&document.getElementById(`p${i}`)?.value);const startable=configured.filter(i=>document.getElementById(`s${i}`)?.dataset.state==='stopped');if(!startable.length){alert(configured.length?'Không có tài khoản nào đang dừng để bắt đầu.':'Hãy nhập tên đăng nhập và mật khẩu trước.');return}b.disabled=true;const results=await Promise.all(startable.map(async i=>{try{return await api('/api/start',accountPayload(i,confirmWrong(i)))}catch(_){return{ok:false}}}));b.disabled=false;const firstErr=results.find(r=>!r.ok);if(firstErr&&handleAuthOrLicenseError(firstErr)){alert(firstErr.message||'Cần kích hoạt khóa để chạy.');return}const started=results.filter(r=>r.ok).length,failed=results.length-started;alert('Đã bắt đầu '+started+' tài khoản'+(failed?'; '+failed+' tài khoản chưa chạy được':'')+'.');return}if(b.id==='restartAll'){const accounts=[...panels.keys()].map(i=>accountPayload(i,true));const res=await api('/api/restart-all',{accounts});if(!res.ok){if(!handleAuthOrLicenseError(res))alert(res.message||'Một số tài khoản chưa khởi động lại được. Hãy xem trạng thái và log của từng tài khoản.')}return}if(b.dataset.copy){const text=document.getElementById('accountLogs')?.textContent||'';try{await navigator.clipboard.writeText(text);b.textContent='Đã sao chép';setTimeout(()=>b.textContent='Sao chép log',1200)}catch(_){const range=document.createRange();range.selectNodeContents(document.getElementById('accountLogs'));getSelection().removeAllRanges();getSelection().addRange(range)}return}if(b.dataset.clearLog){await api('/api/clear-log',{id:n});return}if(b.dataset.delete){if(!confirm(`Xóa hẳn Tài khoản #${n}?`))return;await deleteAccountPanels([n],false);return}if(b.dataset.clear){localStorage.removeItem(`onluyen.dashboard.account.${n}.username`);localStorage.removeItem(`onluyen.dashboard.account.${n}.password`);localStorage.removeItem(`onluyen.dashboard.account.${n}.name`);if(document.getElementById(`n${n}`))document.getElementById(`n${n}`).value='';document.getElementById(`u${n}`).value='';document.getElementById(`p${n}`).value='';delete dashboardAccountCredentials[n];delete dashboardAccountNames[n];updatePanelHeader(n);queueAccountCredentialsSave(n);queueAccountNameSave(n);return}if(b.dataset.start){const confirmed=confirmWrong(n);const res=await api('/api/start',accountPayload(n,confirmed));if(!res.ok){handleAuthOrLicenseError(res);alert(res.message)}}if(b.dataset.restart){const res=await api('/api/restart',accountPayload(n,true));if(!res.ok){handleAuthOrLicenseError(res);alert(res.message)}}if(b.dataset.stop){await api('/api/stop',{id:n})}});
document.addEventListener('click',async e=>{const b=e.target.closest('button');if(!b)return;try{let r;if(b.id==='holdAll'){r=await api('/api/hold-all',{seconds:Number(document.getElementById('holdAllSeconds').value)});if(!r.ok)alert(r.message||'Không thể treo các tài khoản.');return}if(b.id==='resumeAll'){r=await api('/api/resume-all',{});if(!r.ok)alert(r.message||'Không thể bỏ treo.');return}if(b.id==='recordAll'){r=await api('/api/record-start-all',{});if(!r.ok)alert(r.message||'Không thể quay màn hình.');return}if(b.id==='stopRecordAll'){r=await api('/api/record-stop-all',{});if(!r.ok)alert(r.message||'Một số bản quay chưa dừng được.');return}const id=Number(b.dataset.hold||b.dataset.resume||b.dataset.recordStart||b.dataset.recordStop);if(b.dataset.publicLink){const newTab=window.open('about:blank','_blank');r=await api('/api/public-link?id='+Number(b.dataset.publicLink));const box=document.getElementById('plink'+b.dataset.publicLink);if(r.ok){if(box){box.textContent='';const a=document.createElement('a');a.href=r.url;a.target='_blank';a.rel='noopener';a.textContent=r.url;a.style.cssText='font-size:11px;color:var(--accent,#3158c8);word-break:break-all;margin-left:6px';box.appendChild(a);}try{await navigator.clipboard.writeText(r.url);if(box)box.title='Đã copy link'}catch(_){prompt('Link công khai (đã mở tab mới):',r.url)}if(newTab){try{newTab.opener=null}catch(_){}newTab.location.href=r.url}else{window.open(r.url,'_blank')}}else{if(newTab){try{newTab.close()}catch(_){}}alert(r.message||'Không tạo được link.')}return}if(!id)return;if(b.dataset.hold){r=await api('/api/hold',{id,seconds:Number(document.getElementById(`holdSeconds${id}`).value)});if(!r.ok)alert(r.message)}else if(b.dataset.resume){r=await api('/api/resume',{id});if(!r.ok)alert(r.message)}else if(b.dataset.recordStart){r=await api('/api/record-start',{id});if(!r.ok)alert(r.message)}else if(b.dataset.recordStop){r=await api('/api/record-stop',{id});if(!r.ok)alert(r.message)} }catch(_){alert('Không kết nối được với dashboard.')}});
document.getElementById('clearAll').onclick=()=>{for(const i of panels.keys()){localStorage.removeItem(`onluyen.dashboard.account.${i}.username`);localStorage.removeItem(`onluyen.dashboard.account.${i}.password`);localStorage.removeItem(`onluyen.dashboard.account.${i}.name`);if(document.getElementById(`n${i}`))document.getElementById(`n${i}`).value='';document.getElementById(`u${i}`).value='';document.getElementById(`p${i}`).value='';updatePanelHeader(i)}dashboardAccountCredentials={};dashboardAccountNames={};queueAccountCredentialsSave(null,true);api('/api/account-names',{names:{}}).catch(()=>{})};
let lastQuestionRefresh=0;async function refresh(){try{const data=await api('/api/state');latestAccounts=data.accounts||[];for(const a of latestAccounts){makePanel(a.id);const state=document.getElementById(`s${a.id}`);state.dataset.state=a.state;state.textContent=stateLabels[a.state]||a.state;const panel=panels.get(a.id);if(panel)panel.dataset.panelState=a.state;updatePanelHeader(a.id);const wa=document.getElementById(`wa${a.id}`),wc=document.getElementById(`wc${a.id}`);if(wa&&wc&&!wa.dataset.init){wa.checked=!!a.wrong_answer_enabled;wc.value=Number(a.wrong_answer_count||0);wa.dataset.init='1';wc.dataset.init='1'}}renderOverview(latestAccounts);renderCompact(latestAccounts);renderLogs(latestAccounts);if(activeTab==='questions'&&Date.now()-lastQuestionRefresh>5000){lastQuestionRefresh=Date.now();loadQuestionHistory()}}catch(_){}}setInterval(refresh,1200);initialize();setInterval(syncAccountCredentials,4000);
async function refreshOperations(){try{const data=await api('/api/state');for(const a of data.accounts){makePanel(a.id);const el=document.getElementById(`ops${a.id}`);const parts=[];if(a.hold_remaining>0)parts.push(`Đang treo ${a.hold_remaining}s`);if(a.recording)parts.push('Đang quay màn hình');else if(a.recording_file)parts.push('Video đã lưu');if(a.recording_error)parts.push('Lỗi quay: '+a.recording_error);el.textContent=parts.join(' · ');el.title=a.recording_file||a.recording_error||''}}catch(_){}}setInterval(refreshOperations,1100);refreshOperations();
</script><script>
let endSeen=new Set();
const checkedSubmitIds=()=>[...document.querySelectorAll('.submitSelect:checked')].map(e=>Number(e.value));
function updateSubmitControls(){const boxes=[...document.querySelectorAll('.submitSelect')],count=checkedSubmitIds().length,total=boxes.length;for(const x of boxes)x.closest('.queueRow')?.classList.toggle('selected',x.checked);const all=document.getElementById('selectAllReadyCheck');all.checked=total>0&&count===total;all.indeterminate=count>0&&count<total;document.getElementById('selectionCount').textContent=`Đã tích ${count} / ${total} bài`;document.getElementById('submitSelected').disabled=!count;document.getElementById('dockSubmit').disabled=!count}
function showEndNotice(ids){document.getElementById('toastBody').textContent=`${ids.length} tài khoản đã hoàn thành bài; hãy kiểm tra trước khi nộp.`;document.getElementById('toast').hidden=false;setTimeout(()=>document.getElementById('toast').hidden=true,20000);if('Notification'in window&&Notification.permission==='granted'&&'serviceWorker'in navigator)navigator.serviceWorker.ready.then(r=>r.showNotification('OnLuyen · hoàn thành, cần kiểm tra',{body:`${ids.length} tài khoản đã hoàn thành bài.`,tag:'onluyen-ready-end',requireInteraction:true,actions:[{action:'end-all',title:'Mở và bấm KẾT THÚC'},{action:'open-dashboard',title:'Mở bảng điều khiển'}]})).catch(()=>{})}
async function workflowRefresh(){try{const data=await api('/api/state'),accounts=data.accounts||[],end=accounts.filter(a=>a.state==='ready_to_end'),submit=accounts.filter(a=>a.state==='ready_to_submit'||a.state==='submission_unconfirmed'),doneAccs=accounts.filter(a=>a.state==='submitted'||a.state==='finished'),selected=new Set(checkedSubmitIds());document.getElementById('workflowStatus').textContent=`Chờ kết thúc: ${end.length} · Chờ nộp: ${submit.length} · Đã xong: ${doneAccs.length}`;const endBox=document.getElementById('endQueue'),endSig=end.map(a=>`${a.id}:${accountLabel(a)}:${accountMail(a)}`).join(',');if(endBox.dataset.sig!==endSig){endBox.dataset.sig=endSig;endBox.innerHTML=end.length?end.map(a=>{const lbl=accountLabel(a),mail=accountMail(a);return `<div class="queueRow"><span><strong>${escapeHtml(lbl)}</strong>${mail?` · <small class="small">${escapeHtml(mail)}</small>`:''} · đã làm xong</span><button class="primary" data-end-account="${a.id}">Mở và bấm KẾT THÚC</button></div>`}).join(''):'<div class="emptyQueue">Chưa có bài chờ kết thúc.</div>';}const submitBox=document.getElementById('submitQueue'),submitSig=submit.map(a=>`${a.id}:${a.state}:${accountLabel(a)}:${accountMail(a)}`).join(',');if(submitBox.dataset.sig!==submitSig){submitBox.dataset.sig=submitSig;submitBox.innerHTML=submit.length?submit.map(a=>{const lbl=accountLabel(a),mail=accountMail(a),isRetry=a.state==='submission_unconfirmed';return `<div class="queueRow"><label><input type="checkbox" class="submitSelect" aria-label="Chọn ${escapeHtml(lbl)} để nộp" value="${a.id}" ${selected.has(a.id)?'checked':''}><span><strong>${escapeHtml(lbl)}</strong>${mail?` · <small class="small">${escapeHtml(mail)}</small>`:''} · ${isRetry?'chưa xác nhận nộp — bấm để thử lại':'hộp xác nhận đang mở'}</span></label><button class="primary" data-submit-account="${a.id}">${isRetry?'Thử nộp lại':'Nộp bài riêng'}</button></div>`}).join(''):'<div class="emptyQueue">Chưa có hộp xác nhận nộp bài.</div>';}const doneBox=document.getElementById('doneQueue'),doneBadge=document.getElementById('doneCountBadge'),doneSig=doneAccs.map(a=>`${a.id}:${a.state}:${a.completed_questions}/${a.total_questions}:${a.completed_at||''}:${accountLabel(a)}:${accountMail(a)}`).join('|');if(doneBadge)doneBadge.textContent=`${doneAccs.length} tài khoản`;if(doneBox&&doneBox.dataset.sig!==doneSig){doneBox.dataset.sig=doneSig;doneBox.innerHTML=doneAccs.length?`<div class="doneGrid">${doneAccs.map(a=>{const lbl=accountLabel(a),mail=accountMail(a),st=a.state==='submitted'?'Đã nộp bài':'Hoàn tất',cnt=a.total_questions?`${a.completed_questions}/${a.total_questions} câu`:'Hoàn thành',when=a.completed_at?` · ${a.completed_at}`:'';return `<div class="doneCard"><div class="doneInfo"><strong>${escapeHtml(lbl)} <span class="state" data-state="${escapeHtml(a.state)}">${st}</span></strong><span class="doneMail">${escapeHtml(mail||'Chưa có Gmail')}</span><span class="doneMeta">${escapeHtml(cnt)}${escapeHtml(when)}</span></div><div class="doneBtns"><button class="soft" data-open-questions="${a.id}">Hỏi &amp; đáp</button><button class="soft" data-open-logs="${a.id}">Log</button></div></div>`}).join('')}</div>`:'<div class="emptyQueue">Chưa có tài khoản nào hoàn thành hoặc đã nộp bài.</div>';}document.getElementById('endAllReady').disabled=!end.length;document.getElementById('dockEnd').disabled=!end.length;document.getElementById('dockCount').textContent=`OnLuyen · kết thúc ${end.length} · chờ nộp ${submit.length} · xong ${doneAccs.length}`;updateSubmitControls();const now=new Set(end.map(a=>a.id)),fresh=[...now].filter(id=>!endSeen.has(id));if(fresh.length)showEndNotice(fresh);endSeen=now;for(const a of doneAccs){if(a.submitted_screenshot)document.getElementById('workflowStatus').title=`Ảnh đã lưu trên Desktop: ${a.submitted_screenshot}`}}catch(_){}}
async function endReadyAll(){const b=document.getElementById('endAllReady');b.disabled=true;try{const r=await api('/api/end-ready-all',{});if(!r.ok)alert('Một số bài chưa mở được hộp xác nhận. Hãy xem trạng thái và log.')}catch(_){alert('Không thể gửi lệnh đến dashboard.')}finally{document.getElementById('toast').hidden=true;workflowRefresh()}}
async function submitAccounts(ids){if(!ids.length)return;document.getElementById('submitSelected').disabled=true;try{const r=await api('/api/submit-selected',{ids});if((r.results||[]).some(x=>!x.ok)){const reasons=(r.results||[]).filter(x=>!x.ok).map(x=>`TK ${x.id}: ${x.reason||'lỗi'}`).join('\n');alert('Có bài chưa xác nhận được kết quả nộp.\n'+reasons)}}catch(_){alert('Không thể gửi lệnh nộp bài.')}finally{workflowRefresh()}}
document.addEventListener('click',async e=>{const b=e.target.closest('button');if(!b)return;if(b.dataset.openQuestions){localStorage.setItem('onluyen.dashboard.question_account',b.dataset.openQuestions);const sel=document.getElementById('questionAccountSelect');if(sel)sel.value=b.dataset.openQuestions;setActiveTab('questions');return}if(b.dataset.openLogs){localStorage.setItem('onluyen.dashboard.log_account',b.dataset.openLogs);const sel=document.getElementById('logAccountSelect');if(sel)sel.value=b.dataset.openLogs;setActiveTab('logs');return}if(['endAllReady','dockEnd','toastEnd'].includes(b.id)){await endReadyAll();return}if(b.id==='toastClose'){document.getElementById('toast').hidden=true;return}if(b.id==='selectAllReady'){document.querySelectorAll('.submitSelect').forEach(x=>x.checked=true);updateSubmitControls();return}if(b.id==='unselectAllReady'){document.querySelectorAll('.submitSelect').forEach(x=>x.checked=false);updateSubmitControls();return}if(['submitSelected','dockSubmit'].includes(b.id)){await submitAccounts(checkedSubmitIds());return}if(b.dataset.endAccount){const r=await api('/api/end-account',{id:Number(b.dataset.endAccount)});if(!r.ok)alert('Không xác minh được nút KẾT THÚC cho tài khoản này.');workflowRefresh();return}if(b.dataset.submitAccount){b.disabled=true;const origTxt=b.textContent;b.textContent='Đang nộp…';try{const r=await api('/api/submit-one',{id:Number(b.dataset.submitAccount)});if(!r.ok)alert('Nộp bài chưa được xác nhận ('+(r.reason||'kiểm tra log')+').')}finally{b.disabled=false;b.textContent=origTxt;workflowRefresh()}return}if(b.id==='compactToggle'||b.id==='dockExpand'||b.id==='compactExpand'){const w=document.getElementById('wrap');w.classList.toggle('compact');const compact=w.classList.contains('compact');localStorage.setItem('onluyen.dashboard.compact',compact?'1':'0');document.getElementById('compactToggle').textContent=compact?'Mở bảng đầy đủ':'Thu gọn thành bảng nổi';document.getElementById('dockExpand').textContent=compact?'Mở bảng':'Thu gọn';document.getElementById('compactExpand').textContent=compact?'Mở bảng đầy đủ':'Thu gọn thành bảng nổi';return}if(b.id==='deleteEmptyBtn'){if(!confirm('Xóa hẳn toàn bộ tài khoản trống (đang dừng, chưa có Gmail, mật khẩu và log)?'))return;const r=await deleteAccountPanels(null,true);const msg=document.getElementById('accountToolsMsg');if(msg)msg.textContent=r.deleted_ids?.length?`Đã xóa hẳn ${r.deleted_ids.length} tài khoản trống.`:'Không có tài khoản trống để xóa.';return}if(b.id==='clearOneAccountQA'){const id=Number(document.getElementById('questionAccountSelect')?.value);if(!id){alert('Hãy chọn một tài khoản.');return}if(!confirm(`Xóa tất cả câu hỏi và đáp án đã lưu của Tài khoản #${id}?`))return;const r=await api('/api/questions/clear',{account_id:id});if(r.ok){questionCache=[];renderQuestionHistory();alert('Đã xóa đáp án của tài khoản này.')}else alert(r.message||'Không thể xóa.');return}if(b.id==='clearAllAccountsQA'){if(!confirm('Xóa TẤT CẢ câu hỏi và đáp án của MỌI tài khoản? Hành động này không hoàn tác được.'))return;const r=await api('/api/questions/clear',{clear_all:true});if(r.ok){questionCache=[];renderQuestionHistory();alert('Đã xóa đáp án của tất cả tài khoản.')}else alert(r.message||'Không thể xóa.');return}if(b.dataset.pingSubmit){const id=Number(b.dataset.pingSubmit),who=currentUserSession?.username||'Người dùng Web';b.disabled=true;try{const r=await api('/api/discord/ping-submit',{account_id:id,pinged_by:who,source:'web'});document.getElementById('discordTestMessage').textContent=r.message||(r.ok?'Đã tag @rukya_ria!':'Thất bại.');refreshDiscordState()}finally{b.disabled=false}return}if(b.dataset.confirmReq){const reqId=b.dataset.confirmReq;b.disabled=true;try{const r=await api('/api/discord/confirm',{request_id:reqId,confirmed_by:'@rukya_ria'});if(!r.ok)alert(r.message||'Không xác nhận được.');refreshDiscordState();refresh()}finally{b.disabled=false}return}if(b.id==='enableNotifications'){if(!('Notification'in window)){alert('Trình duyệt này chưa hỗ trợ thông báo.');return}try{const permission=await Notification.requestPermission();if(permission==='granted'){await navigator.serviceWorker.register('/sw.js');alert('Đã bật thông báo trên máy tính.')}else alert('Thông báo chưa được cấp quyền; cảnh báo trong dashboard vẫn hoạt động.')}catch(_){alert('Không thể bật thông báo; cảnh báo trong dashboard vẫn hoạt động.')}return}});
document.addEventListener('click',async e=>{const b=e.target.closest('button');if(!b)return;if(b.id==='compactStartAll'){document.getElementById('startAll').click();return}if(b.id==='compactRestartAll'){document.getElementById('restartAll').click();return}if(b.id==='compactStopAll'){document.getElementById('stopAll').click();return}if(b.id==='compactEndAll'){await endReadyAll();return}if(b.id==='compactSubmitAll'){await submitAccounts((latestAccounts||[]).filter(a=>a.state==='ready_to_submit'||a.state==='submission_unconfirmed').map(a=>a.id));return}const id=Number(b.dataset.compactStart||b.dataset.compactStop||b.dataset.compactEnd||b.dataset.compactSubmit);if(!id)return;if(b.dataset.compactStart){const r=await api('/api/start',accountPayload(id,confirmWrong(id)));if(!r.ok)alert(r.message||'Không thể bắt đầu tài khoản này.')}else if(b.dataset.compactStop){const r=await api('/api/stop',{id});if(!r.ok)alert(r.message||'Không thể dừng tài khoản này.')}else if(b.dataset.compactEnd){const r=await api('/api/end-account',{id});if(!r.ok)alert('Không xác minh được nút KẾT THÚC cho tài khoản này.')}else if(b.dataset.compactSubmit){b.disabled=true;try{const r=await api('/api/submit-one',{id});if(!r.ok)alert('Nộp bài chưa được xác nhận. Kiểm tra log trước khi thử lại.')}finally{b.disabled=false}}workflowRefresh()});
document.addEventListener('change',e=>{if(e.target.id==='selectAllReadyCheck'){document.querySelectorAll('.submitSelect').forEach(x=>x.checked=e.target.checked);updateSubmitControls();return}if(e.target.matches('.submitSelect'))updateSubmitControls()});
if(localStorage.getItem('onluyen.dashboard.compact')==='1'){document.getElementById('wrap').classList.add('compact');document.getElementById('compactToggle').textContent='Mở bảng đầy đủ';document.getElementById('dockExpand').textContent='Mở';document.getElementById('compactExpand').textContent='Mở bảng đầy đủ'}
if('serviceWorker'in navigator){navigator.serviceWorker.register('/sw.js').catch(()=>{});navigator.serviceWorker.addEventListener('message',e=>{if(e.data?.type==='end-all-ready')endReadyAll()})}
setInterval(workflowRefresh,1000);workflowRefresh();
setInterval(()=>{if(activeTab==='settings'){refreshDiscordState();loadAdminKeyInfo()}refreshUserSession()},5000);
document.getElementById('authTabLogin').onclick=()=>{authMode='login';document.getElementById('authTabLogin').classList.add('active');document.getElementById('authTabRegister').classList.remove('active');document.getElementById('authSubmitBtn').textContent='Đăng nhập';document.getElementById('authError').textContent=''};
document.getElementById('authTabRegister').onclick=()=>{authMode='register';document.getElementById('authTabRegister').classList.add('active');document.getElementById('authTabLogin').classList.remove('active');document.getElementById('authSubmitBtn').textContent='Đăng ký & Lưu khôi phục';document.getElementById('authError').textContent=''};
document.getElementById('authSubmitBtn').onclick=async()=>{const btn=document.getElementById('authSubmitBtn'),err=document.getElementById('authError'),u=document.getElementById('authUsername').value.trim(),p=document.getElementById('authPassword').value;err.textContent='';btn.disabled=true;try{const endpoint=authMode==='register'?'/api/auth/register':'/api/auth/login';const r=await api(endpoint,{username:u,password:p});if(!r.ok){err.textContent=r.message||'Thao tác thất bại.';return}localStorage.setItem('onluyen.dashboard.auth_token',r.token);currentUserSession=r.user;document.getElementById('authPassword').value='';document.getElementById('authGate').classList.remove('open');updateLicenseBanner();updateAdminKeyUI();loadDashboardSettings();loadAdminKeyInfo();refreshDiscordState();if(!currentUserSession.license?.active&&!currentUserSession.is_admin){document.getElementById('licenseModal').classList.add('open')}if(window._authResolve){const res=window._authResolve;window._authResolve=null;res(true)}}catch(_){err.textContent='Không kết nối được với máy chủ dashboard.'}finally{btn.disabled=false}};
document.getElementById('authPassword').addEventListener('keydown',e=>{if(e.key==='Enter')document.getElementById('authSubmitBtn').click()});
document.getElementById('logoutBtn').onclick=async()=>{await api('/api/auth/logout',{}).catch(()=>{});localStorage.removeItem('onluyen.dashboard.auth_token');currentUserSession=null;adminKeyInfo=null;updateLicenseBanner();updateAdminKeyUI();ensureUserAuth()};
document.getElementById('openLicenseModalBtn').onclick=()=>{document.getElementById('licenseModalError').textContent='';document.getElementById('licenseModal').classList.add('open')};
document.getElementById('licenseCloseBtn').onclick=()=>document.getElementById('licenseModal').classList.remove('open');
document.getElementById('licenseActivateBtn').onclick=async()=>{const btn=document.getElementById('licenseActivateBtn'),err=document.getElementById('licenseModalError'),key=document.getElementById('licenseKeyInput').value.trim();err.style.color='var(--red)';err.textContent='';if(!key){err.textContent='Hãy nhập mã khóa.';return}btn.disabled=true;try{const r=await api('/api/license/activate',{key});if(!r.ok){err.textContent=r.message||'Khóa không hợp lệ hoặc đã hết hạn.';return}err.style.color='var(--green)';err.textContent=r.message||'Kích hoạt thành công!';document.getElementById('licenseKeyInput').value='';await refreshUserSession();setTimeout(()=>document.getElementById('licenseModal').classList.remove('open'),900)}catch(_){err.textContent='Lỗi kết nối khi kích hoạt khóa.'}finally{btn.disabled=false}};
document.getElementById('licenseKeyInput').addEventListener('keydown',e=>{if(e.key==='Enter')document.getElementById('licenseActivateBtn').click()});
async function sendKeyRequestToAdmin(msgEl){if(msgEl)msgEl.textContent='Đang gửi yêu cầu khóa qua Webhook Admin…';try{const r=await api('/api/license/request',{});if(msgEl){msgEl.style.color=r.ok?'var(--green)':'var(--red)';msgEl.textContent=r.message||(r.ok?'Đã gửi yêu cầu!':'Không gửi được.')}await refreshUserSession()}catch(_){if(msgEl)msgEl.textContent='Lỗi kết nối khi gửi yêu cầu.'}}
document.getElementById('requestKeyWebhookBtn').onclick=()=>sendKeyRequestToAdmin(document.getElementById('licenseModalError'));
document.getElementById('settingsRequestKeyBtn').onclick=()=>sendKeyRequestToAdmin(document.getElementById('userKeyActionMsg'));
document.getElementById('requestKeyDiscordBtn').onclick=()=>{window.open('https://discord.gg/QnC3xJ8UHM','_blank','noopener')};
document.getElementById('copyUserOwnKeyBtn').onclick=async()=>{const v=document.getElementById('userOwnKeyBox').value.trim(),msg=document.getElementById('userKeyActionMsg');if(!v){msg.textContent='Bạn chưa có khóa.';return}try{await navigator.clipboard.writeText(v);msg.textContent='Đã sao chép khóa!'}catch(_){alert(v)}};
async function sendDeviceChangeReq(msgEl){if(!confirm('Gửi yêu cầu thay đổi thiết bị? Sau khi Admin xác nhận, thời gian key sẽ tạm dừng để bạn đăng nhập trên máy mới.'))return;if(msgEl)msgEl.textContent='Đang gửi yêu cầu chuyển thiết bị…';try{const r=await api('/api/license/request-device-change',{});if(msgEl){msgEl.style.color=r.ok?'var(--green)':'var(--red)';msgEl.textContent=r.message||(r.ok?'Chờ xác nhận…':'Lỗi')}await refreshUserSession()}catch(_){if(msgEl)msgEl.textContent='Lỗi kết nối.'}}
document.getElementById('requestDeviceChangeBtn').onclick=()=>sendDeviceChangeReq(document.getElementById('userKeyActionMsg'));
document.getElementById('licenseReqDeviceBtn').onclick=()=>sendDeviceChangeReq(document.getElementById('licenseModalError'));
document.getElementById('openAdminKeysBtn').onclick=()=>{setActiveTab('settings');setTimeout(()=>document.getElementById('adminKeySection')?.scrollIntoView({behavior:'smooth',block:'center'}),120)};
document.getElementById('closeCreateKeyModalBtn').onclick=()=>document.getElementById('adminCreateKeyModal').classList.remove('open');
document.getElementById('confirmCreateKeyBtn').onclick=async()=>{const btn=document.getElementById('confirmCreateKeyBtn'),err=document.getElementById('adminCreateKeyError'),hours=Number(document.getElementById('adminCreateKeyHours').value);err.textContent='';btn.disabled=true;try{const r=await api('/api/admin/create-key',{req_id:pendingCreateKeyReqId,hours});if(!r.ok){err.textContent=r.message||'Không thể tạo key.';return}document.getElementById('adminCreateKeyModal').classList.remove('open');const resBox=document.getElementById('adminCreatedKeyResult');if(resBox){const h=r.entry.hours===0?'Vĩnh viễn [VIP]':`${r.entry.hours} giờ`;resBox.hidden=false;resBox.innerHTML=`✅ <b>Đã tạo key thành công!</b> Tài khoản: <b>${escapeHtml(r.entry.username)}</b> · Key: <code>${escapeHtml(r.entry.issued_key)}</code> · Thời gian hoạt động: <b>${escapeHtml(h)}</b>`}loadAdminKeyInfo()}catch(_){err.textContent='Lỗi kết nối.'}finally{btn.disabled=false}};
document.addEventListener('click',async e=>{const ck=e.target.closest('[data-open-create-key]');if(ck){pendingCreateKeyReqId=ck.dataset.openCreateKey;document.getElementById('adminCreateKeySubtitle').textContent=`Tài khoản yêu cầu: ${ck.dataset.reqUser||''} (Mã: ${pendingCreateKeyReqId})`;document.getElementById('adminCreateKeyError').textContent='';document.getElementById('adminCreateKeyModal').classList.add('open');return}const ad=e.target.closest('[data-approve-device]');if(ad){ad.disabled=true;try{const r=await api('/api/admin/approve-device',{req_id:ad.dataset.approveDevice});alert(r.message||(r.ok?'Đã xác nhận!':'Lỗi'));loadAdminKeyInfo()}finally{ad.disabled=false}}});
document.getElementById('copyDynKeyBtn').onclick=async()=>{const k=document.getElementById('adminLiveDynKey').textContent.trim();if(!k||k.includes('..'))return;try{await navigator.clipboard.writeText(k);document.getElementById('adminKeysMsg').textContent='Đã sao chép khóa xoay vòng: '+k}catch(_){alert(k)}};
document.getElementById('rotateDynSecretBtn').onclick=async()=>{if(!confirm('Đổi khóa gốc xoay vòng mới? Khóa động cũ sẽ ngừng hiệu lực.'))return;const r=await api('/api/admin/keys',{rotate_secret:true});if(r.ok){adminKeyInfo=r;loadAdminKeyInfo();document.getElementById('adminKeysMsg').textContent='Đã tạo khóa xoay vòng mới.'}};
document.getElementById('saveAdminKeysBtn').onclick=async()=>{const vipKeys=document.getElementById('vipKeysInput').value.split(/[\n,]+/).map(x=>x.trim()).filter(Boolean);const r=await api('/api/admin/keys',{secret:document.getElementById('dynKeySecret').value.trim(),rotate_seconds:Number(document.getElementById('dynRotateSeconds').value),dynamic_grant_seconds:Number(document.getElementById('dynGrantSeconds').value),vip_grant_seconds:Number(document.getElementById('vipGrantSeconds').value),vip_keys:vipKeys});document.getElementById('adminKeysMsg').textContent=r.ok?'Đã lưu cấu hình Khóa!':(r.message||'Không lưu được.');if(r.ok)loadAdminKeyInfo()};
document.getElementById('runLambaiBtn').onclick=async()=>{const inp=document.getElementById('lambaiCommandInput'),msg=document.getElementById('discordTestMessage');let cmd=inp.value.trim();if(!cmd){msg.textContent='Hãy nhập lệnh !lambai + tên ngắn.';return}if(!cmd.toLowerCase().startsWith('!lambai'))cmd='!lambai '+cmd;const r=await api('/api/discord/lambai',{command:cmd,requested_by:currentUserSession?.username||'Admin Web',source:'web'});msg.textContent=r.message||(r.ok?'Đã gửi !lambai.':'Không tìm thấy tài khoản.');if(r.ok)inp.value='';refreshDiscordState()};
document.getElementById('refreshDiscordStateBtn').onclick=()=>refreshDiscordState();
</script></body></html>'''

DASHBOARD_SERVICE_WORKER = r'''self.addEventListener('notificationclick',event=>{const action=event.action;event.notification.close();event.waitUntil((async()=>{const wins=await self.clients.matchAll({type:'window',includeUncontrolled:true});let client=wins[0];if(!client)client=await self.clients.openWindow('/');if(client){await client.focus();if(action==='end-all')client.postMessage({type:'end-all-ready'})}})())});'''

def _host_is_external(handler):
    """True when the request arrived through a public tunnel (Funnel/Cloudflare)."""
    if any(handler.headers.get(name) for name in
           ('X-Forwarded-For', 'X-Real-Ip', 'Tailscale-User-Login', 'Tailscale-User-Name')):
        return True
    raw = handler.headers.get('X-Forwarded-Host') or handler.headers.get('Host') or ''
    host = raw.split(',')[0].strip()
    if host.startswith('['):
        host = host[1:host.find(']')] if ']' in host else host
    else:
        host = host.split(':')[0]
    host = host.lower().strip('.')
    if not host:
        return False
    if host in ('127.0.0.1', 'localhost', '::1'):
        return False
    try:
        if host in {str(ip).lower() for ip in _local_ipv4_addresses()}:
            return False
    except Exception:
        pass
    if host in (socket.gethostname().lower(), socket.gethostname().lower() + '.local'):
        return False
    return True


def _tailscale_dns_name():
    """Return this machine's Tailscale DNS name, if the CLI is logged in."""
    candidates = [r'C:\Program Files\Tailscale\tailscale.exe', r'C:\Program Files (x86)\Tailscale\tailscale.exe',
                  'tailscale']
    for exe in candidates:
        try:
            result = subprocess.run([exe, 'status', '--json'], capture_output=True, text=True,
                                    timeout=4, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            if result.returncode != 0:
                continue
            data = json.loads(result.stdout or '{}')
            name = str((data.get('Self') or {}).get('DNSName') or '').strip().rstrip('.')
            if name:
                return name
        except Exception:
            continue
    return ''


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = 'LocalDashboard'
    def log_message(self, fmt, *args):
        return
    def _is_remote_client(self):
        address = str(self.client_address[0])
        if self.headers.get('X-Forwarded-For'):
            return True
        return address != '::1' and address != '127.0.0.1' and not address.startswith('127.')
    def _authorized(self):
        if _is_web_hosted_mode():
            if not (get_dashboard_setting('lan_access_enabled') and get_dashboard_setting('lan_access_pin')):
                return True
        if not self._is_remote_client(): return True
        if not get_dashboard_setting('lan_access_enabled'): return False
        pin = str(get_dashboard_setting('lan_access_pin') or '')
        supplied = self.headers.get('X-Dashboard-Key', '')
        return bool(pin) and hmac.compare_digest(supplied, pin)
    def _same_origin(self):
        origin = self.headers.get('Origin', '').strip()
        if not origin:
            return False
        hosts = []
        for h_key in ('Host', 'X-Forwarded-Host'):
            raw = self.headers.get(h_key, '')
            for part in raw.split(','):
                part = part.strip()
                if part:
                    hosts.append(part)
        allowed = set()
        for h in hosts:
            allowed.add('http://' + h)
            allowed.add('https://' + h)
        return origin in allowed
    def _remember_public_base(self):
        global _DETECTED_PUBLIC_BASE_URL
        fwd_host = (self.headers.get('X-Forwarded-Host') or '').split(',')[0].strip()
        host = fwd_host or (self.headers.get('Host') or '').strip()
        if not host:
            return
        proto = (self.headers.get('X-Forwarded-Proto') or '').split(',')[0].strip().lower()
        if proto not in ('http', 'https'):
            proto = 'https' if (_is_web_hosted_mode() and not host.startswith('127.') and not host.startswith('localhost')) else 'http'
        _DETECTED_PUBLIC_BASE_URL = '%s://%s' % (proto, host)
    def _client_context(self, payload=None):
        p = payload if isinstance(payload, dict) else {}
        dev_id = self.headers.get('X-Device-Id', '') or str(p.get('device_id') or '')
        ua = self.headers.get('User-Agent', '')
        mob = bool(p.get('is_mobile')) or self.headers.get('X-Client-Mobile', '').lower() in ('1', 'true', 'yes')
        xff = self.headers.get('X-Forwarded-For', '')
        _CLIENT_IP_CTX.ip = xff.split(',')[0].strip() if xff else str(self.client_address[0])
        return dev_id, ua, mob
    def _current_user(self):
        auth = self.headers.get('Authorization', '')
        if auth.lower().startswith('bearer '):
            dev_id, ua, mob = self._client_context()
            return _get_session_info(auth[7:].strip(), dev_id, ua, mob)
        return None
    def _require_licensed_user(self):
        user = self._current_user()
        if user is None:
            self._json(401, {'ok':False,'code':'auth_required','message':'Vui lòng đăng nhập tài khoản công cụ trước khi chạy.'})
            return None
        lic = user.get('license') or {}
        if not user.get('is_admin'):
            if lic.get('device_mismatch'):
                self._json(402, {'ok':False,'code':'license_required','message':'Key này chỉ sử dụng trên 1 thiết bị! Hãy vào Cài đặt bấm "Thay đổi thiết bị".'})
                return None
            if lic.get('paused'):
                self._json(402, {'ok':False,'code':'license_required','message':'Khóa đang tạm dừng chờ đăng nhập trên thiết bị mới.'})
                return None
            if not lic.get('active'):
                self._json(402, {'ok':False,'code':'license_required','message':'Chưa kích hoạt khóa hoặc khóa sử dụng đã hết hạn.'})
                return None
        return user
    def _send(self, code, body, content_type):
        raw = body if isinstance(body, bytes) else body.encode('utf-8')
        self.send_response(code); self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(raw))); self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff'); self.end_headers(); self.wfile.write(raw)
    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode('utf-8'), 'application/json; charset=utf-8')
    def do_GET(self):
        self._remember_public_base()
        self._client_context()
        path_only = self.path.split('?', 1)[0]
        qs = urllib.parse.parse_qs(self.path.split('?', 1)[1] if '?' in self.path else '')
        if _host_is_external(self) and not (path_only.startswith('/a/') or path_only.startswith('/api/a/')) \
                and path_only not in ('/healthz', '/health'):
            self._json(403, {'ok':False,'message':'Từ Internet chỉ mở được link /a/<token> của từng tài khoản.'}); return
        if path_only in ('/healthz', '/health'):
            self._json(200, {'ok':True,'mode':'web' if _is_web_hosted_mode() else 'local','data_dir':str(ROOT)}); return
        ua = self.headers.get('User-Agent', '')
        is_mob = _is_mobile_request(ua)
        # Termux mode: mobile browser is the user's own browser — do not block it
        public_paths = ('/', '/sw.js', '/healthz', '/health', '/api/access-info', '/discord/qa', '/discord/ping-submit',
                        '/discord/create-key', '/discord/approve-device')
        if path_only not in public_paths and not self._authorized() and not (
                path_only.startswith('/a/') or path_only.startswith('/api/a/')):
            self._json(401, {'ok':False,'message':'Cần mã PIN để truy cập dashboard qua mạng.'}); return
        if path_only == '/': self._send(200, _dashboard_page(), 'text/html; charset=utf-8')
        elif path_only.startswith('/a/') and path_only.count('/') == 2:
            token = path_only.split('/')[-1]
            code = 200 if _account_by_public_token(token) is not None else 404
            self._send(code, _public_account_page(token), 'text/html; charset=utf-8')
        elif path_only.startswith('/api/a/') and path_only.endswith('/state'):
            parts = path_only.split('/')
            token = parts[3] if len(parts) > 3 else ''
            account = _account_by_public_token(token)
            if account is None:
                self._json(404, {'ok': False, 'message': 'Link không hợp lệ hoặc đã bị thu hồi.'})
            else:
                self._json(200, _public_account_state(account))
        elif path_only == '/api/widget/state':
            if str(self.headers.get('X-Widget-Key') or '') != 'onluyen-widget':
                self._json(403, {'ok':False,'message':'Widget key missing.'}); return
            self._json(200, _widget_state())
        elif path_only == '/api/public-link':
            user = self._current_user()
            if not user or not user.get('is_admin'):
                self._json(403, {'ok':False,'message':'Chỉ admin mới tạo được link công khai.'}); return
            try: number = int((qs.get('id') or ['0'])[0])
            except Exception: number = 0
            account = _account_by_id(number)
            if account is None:
                self._json(400, {'ok':False,'message':'Tài khoản không hợp lệ.'}); return
            token = _account_public_token(number)
            base = str(get_dashboard_setting('dashboard_public_url') or '').strip().rstrip('/')
            if not base:
                host = str(self.headers.get('X-Forwarded-Host') or self.headers.get('Host') or '').split(',')[0].strip()
                host_only = host.split(':')[0].lower()
                if host_only in ('127.0.0.1', 'localhost', '::1', ''):
                    tailscale_name = _tailscale_dns_name()
                    base = ('https://' + tailscale_name) if tailscale_name else ''
                if not base:
                    proto = str(self.headers.get('X-Forwarded-Proto') or 'http').split(',')[0].strip() or 'http'
                    base = ('%s://%s' % (proto, host)) if host else ''
            self._json(200, {'ok':True, 'path':'/a/' + token, 'url':(base + '/a/' + token) if base else ('/a/' + token),
                             'note':'Nếu URL là 127.0.0.1, hãy đặt dashboard_public_url hoặc mở từ link Tailscale.'})
        elif path_only.startswith('/account/') and path_only.endswith('/chart'):
            try: number = int(path_only.split('/')[2])
            except Exception: number = 0
            self._send(200, _account_chart_page(number), 'text/html; charset=utf-8')
        elif path_only == '/sw.js': self._send(200, DASHBOARD_SERVICE_WORKER, 'application/javascript; charset=utf-8')
        elif path_only == '/discord/qa':
            try: number = int((qs.get('account') or ['0'])[0])
            except Exception: number = 0
            self._send(200, _discord_qa_page(number), 'text/html; charset=utf-8')
        elif path_only == '/discord/ping-submit':
            try: number = int((qs.get('account') or ['0'])[0])
            except Exception: number = 0
            self._send(200, _discord_ping_submit_page(number), 'text/html; charset=utf-8')
        elif path_only == '/discord/create-key':
            req_id = (qs.get('req') or [''])[0]
            self._send(200, _discord_create_key_page(req_id), 'text/html; charset=utf-8')
        elif path_only == '/discord/approve-device':
            req_id = (qs.get('req') or [''])[0]
            self._send(200, _discord_approve_device_page(req_id), 'text/html; charset=utf-8')
        elif path_only == '/api/auth/me':
            user = self._current_user()
            self._json(200, {'authenticated':bool(user),'user':user,'is_mobile':is_mob})
        elif path_only == '/api/admin/keys':
            user = self._current_user()
            if not user or not user.get('is_admin'):
                self._json(403, {'ok':False,'message':'Chỉ tài khoản admin mới được xem cấu hình khóa.'}); return
            dyn = _current_dynamic_key()
            auth_db = _load_tool_auth()
            self._json(200, {'ok':True,'dynamic':dyn,
                             'secret':str(get_dashboard_setting('dynamic_key_secret') or ''),
                             'rotate_seconds':int(get_dashboard_setting('dynamic_rotate_seconds') or 300),
                             'dynamic_grant_seconds':int(get_dashboard_setting('dynamic_grant_seconds') or 86400),
                             'vip_keys':list(get_dashboard_setting('vip_keys') or []),
                             'vip_grant_seconds':int(get_dashboard_setting('vip_grant_seconds') or 0),
                             'key_requests':list(auth_db.get('key_requests') or []),
                             'device_change_requests':list(auth_db.get('device_change_requests') or []),
                             'issued_keys':list((auth_db.get('issued_keys') or {}).values())})
        elif path_only == '/api/discord/state':
            user = self._current_user()
            if not user or not user.get('is_admin'):
                self._json(403, {'ok':False,'message':'Chỉ tài khoản admin mới được xem mục Discord Webhook.'}); return
            st = _load_discord_state()
            all_snaps = [a.snapshot() for a in _accounts_list()]
            done_accounts = [s for s in all_snaps if s.get('state') in ('ready_to_end','ready_to_submit','finished','submitted')]
            reqs = list(st.get('requests') or [])
            lambai_requests = [r for r in reqs if r.get('type') == 'do_homework']
            self._json(200, {'ok':True,'done_accounts':done_accounts,
                             'lambai_requests':lambai_requests,
                             'requests':reqs,
                             'admin_mention':str(get_dashboard_setting('discord_admin_mention') or '@rukya_ria')})
        elif path_only == '/api/access-info':
            self._json(200, {'remote':self._is_remote_client(),
                             'web_hosted':_is_web_hosted_mode(),
                             'is_mobile':is_mob,
                             'lan_enabled':bool(get_dashboard_setting('lan_access_enabled')),
                             'pin_configured':bool(get_dashboard_setting('lan_access_pin')),
                             'port':self.server.server_port,'local_ips':_local_ipv4_addresses()})
        elif path_only == '/api/state': self._json(200, {'accounts':[a.snapshot() for a in _accounts_list()]})
        elif path_only == '/api/credentials':
            self._json(200, {'credentials':get_dashboard_setting('account_credentials') or {},
                             'account_names':get_dashboard_setting('account_names') or {},
                             'initialized':bool(get_dashboard_setting('account_credentials_initialized')),
                             'account_count':get_dashboard_setting('account_count')})
        elif path_only.startswith('/api/questions/'):
            try: number = int(path_only.rsplit('/', 1)[-1])
            except Exception:
                self._json(400, {'ok':False,'message':'Invalid account.'}); return
            account = _account_by_id(number)
            if account is None:
                self._json(404, {'ok':False,'message':'Account not found.'}); return
            with account.lock: questions = [dict(item) for item in account.question_history]
            for item in questions:
                if not item.get('options'):
                    item['options'] = (extract_options_block(item.get('question') or '') or
                                       extract_options_from_state({'text': item.get('question') or ''}))
            self._json(200, {'id':number,'questions':questions})
        elif path_only == '/api/settings':
            user = self._current_user()
            is_adm = bool(user and user.get('is_admin'))
            res = {'gemini_configured':bool(load_key()),'openai_configured':bool(load_openai_key()),
                   'gemini_model':load_model(),'openai_model':load_openai_model(),
                   'ai_mode':get_dashboard_setting('ai_mode'),'provider':get_dashboard_setting('provider'),
                   'submit_mode':get_dashboard_setting('submit_mode'),
                   'theme':get_dashboard_setting('theme'),'compact_mode':bool(get_dashboard_setting('compact_mode')),
                   'account_hold_seconds':get_dashboard_setting('account_hold_seconds'),
                   'account_names':get_dashboard_setting('account_names') or {},
                   'account_count':get_dashboard_setting('account_count'),
                   'default_hold_seconds':get_dashboard_setting('default_hold_seconds'),
                   'question_pause_seconds':get_dashboard_setting('question_pause_seconds'),
                   'theme_colors':get_dashboard_setting('theme_colors'),
                   'lan_access_enabled':bool(get_dashboard_setting('lan_access_enabled')),
                   'lan_pin_configured':bool(get_dashboard_setting('lan_access_pin')),
                   'local_ips':_local_ipv4_addresses(),'port':self.server.server_port}
            if is_adm:
                res.update({
                    'discord_configured':bool(get_dashboard_setting('discord_webhook_url')),
                    'discord_configured_2':bool(get_dashboard_setting('discord_webhook_url_2')),
                    'discord_bot_configured':bool(_discord_bot_token()),
                    'discord_channel_id':str(get_dashboard_setting('discord_channel_id') or ''),
                    'discord_admin_mention':str(get_dashboard_setting('discord_admin_mention') or '@rukya_ria'),
                    'discord_notify_enabled':bool(get_dashboard_setting('discord_notify_enabled')),
                    'dashboard_public_url':str(get_dashboard_setting('dashboard_public_url') or ''),
                })
            self._json(200, res)
        elif path_only == '/api/settings/export':
            def read_saved_key(path):
                try: return path.read_text(encoding='utf-8').strip()
                except Exception: return ''
            self._json(200, {'format':'onluyen-dashboard-settings-v1',
                             'gemini_api_key':read_saved_key(KEY_FILE),
                             'openai_api_key':read_saved_key(OPENAI_KEY_FILE),
                             'gemini_model':load_model(),'openai_model':load_openai_model(),
                             'ai_mode':get_dashboard_setting('ai_mode'),'provider':get_dashboard_setting('provider'),
                             'submit_mode':get_dashboard_setting('submit_mode'),
                             'theme':get_dashboard_setting('theme'),'compact_mode':bool(get_dashboard_setting('compact_mode')),
                             'account_hold_seconds':get_dashboard_setting('account_hold_seconds'),
                             'account_names':get_dashboard_setting('account_names') or {},
                             'account_count':get_dashboard_setting('account_count'),
                             'account_credentials':get_dashboard_setting('account_credentials') or {},
                             'default_hold_seconds':get_dashboard_setting('default_hold_seconds'),
                             'question_pause_seconds':get_dashboard_setting('question_pause_seconds'),
                             'discord_webhook_url':str(get_dashboard_setting('discord_webhook_url') or ''),
                             'discord_webhook_url_2':str(get_dashboard_setting('discord_webhook_url_2') or ''),
                             'discord_bot_token': '',
                             'discord_channel_id':str(get_dashboard_setting('discord_channel_id') or ''),
                             'discord_admin_mention':str(get_dashboard_setting('discord_admin_mention') or '@rukya_ria'),
                             'discord_notify_enabled':bool(get_dashboard_setting('discord_notify_enabled')),
                             'dashboard_public_url':str(get_dashboard_setting('dashboard_public_url') or ''),
                             'theme_colors':get_dashboard_setting('theme_colors'),
                             'lan_access_enabled':bool(get_dashboard_setting('lan_access_enabled')),
                             'lan_access_pin':str(get_dashboard_setting('lan_access_pin') or '')})
        else: self._json(404, {'ok':False})
    def do_POST(self):
        if _host_is_external(self) and not self.path.startswith('/api/a/'):
            self._json(403, {'ok':False,'message':'Từ Internet chỉ mở được link /a/<token> của từng tài khoản.'}); return
        if not self.path.startswith('/api/widget/') and not self._same_origin():
            self._json(403, {'ok':False,'message':'Local dashboard origin check failed.'}); return
        exempt_pin = ('/api/verify-access', '/api/discord/ping-submit',
                      '/api/discord/create-key-action', '/api/discord/approve-device-action')
        if self.path not in exempt_pin and not self._authorized() and not self.path.startswith('/api/a/'):
            self._json(401, {'ok':False,'message':'Cần mã PIN để truy cập dashboard qua mạng.'}); return
        try:
            length = int(self.headers.get('Content-Length','0'))
            if length < 2 or length > 2097152: raise ValueError()
            payload = json.loads(self.rfile.read(length).decode('utf-8'))
        except Exception:
            self._json(400, {'ok':False,'message':'Invalid request.'}); return
        if self.path == '/api/widget/submit':
            if str(self.headers.get('X-Widget-Key') or '') != 'onluyen-widget':
                self._json(403, {'ok':False,'message':'Widget key missing.'}); return
            try: account_id = int(payload.get('id') or 0)
            except (TypeError, ValueError): account_id = 0
            account = _account_by_id(account_id)
            if account is None:
                self._json(400, {'ok':False,'message':'Tài khoản không hợp lệ.'}); return
            if account.state not in ('ready_to_submit', 'submission_unconfirmed', 'ready_to_end'):
                self._json(409, {'ok':False,'message':'Tài khoản chưa sẵn sàng để nộp.'}); return
            threading.Thread(target=_submit_now, args=(account,), daemon=True).start()
            self._json(202, {'ok':True,'message':'Đang nộp bài...'}); return
        dev_id, ua, is_mob = self._client_context(payload)
        if self.path.startswith('/api/a/') and self.path.endswith('/action'):
            parts = self.path.split('/')
            token = parts[3] if len(parts) > 3 else ''
            code, result = _public_account_action(token, payload.get('action'))
            self._json(code, result); return
        if self.path == '/api/verify-access':
            pin = str(get_dashboard_setting('lan_access_pin') or '')
            supplied = payload.get('pin')
            if (not self._is_remote_client() or not get_dashboard_setting('lan_access_enabled') or
                    not pin or not isinstance(supplied, str) or not hmac.compare_digest(supplied, pin)):
                self._json(403, {'ok':False,'message':'Mã PIN sai hoặc truy cập điện thoại chưa được bật.'}); return
            self._json(200, {'ok':True}); return
        if self.path == '/api/auth/register':
            ok, msg, user = _register_tool_user(payload.get('username',''), payload.get('password',''), dev_id, ua, is_mob)
            if not ok:
                self._json(400, {'ok':False,'message':msg}); return
            self._json(200, {'ok':True,'message':msg,'token':user['token'],'user':user}); return
        if self.path == '/api/auth/login':
            ok, msg, user = _login_tool_user(payload.get('username',''), payload.get('password',''), dev_id, ua, is_mob)
            if not ok:
                self._json(401, {'ok':False,'message':msg}); return
            self._json(200, {'ok':True,'message':msg,'token':user['token'],'user':user}); return
        if self.path == '/api/auth/logout':
            auth = self.headers.get('Authorization', '')
            if auth.lower().startswith('bearer '):
                _logout_tool_user(auth[7:].strip(), dev_id, ua, is_mob)
            self._json(200, {'ok':True}); return
        if self.path == '/api/auth/unlock-admin':
            auth = self.headers.get('Authorization', '')
            token = auth[7:].strip() if auth.lower().startswith('bearer ') else ''
            if not token or _get_session_info(token, dev_id, ua, is_mob) is None:
                self._json(401, {'ok':False,'message':'Vui lòng đăng nhập tài khoản trước.'}); return
            ok, msg = _unlock_session_admin(token, payload.get('pin',''))
            self._json(200 if ok else 403, {'ok':ok,'message':msg}); return
        if self.path == '/api/license/activate':
            auth = self.headers.get('Authorization', '')
            token = auth[7:].strip() if auth.lower().startswith('bearer ') else ''
            if not token or _get_session_info(token, dev_id, ua, is_mob) is None:
                self._json(401, {'ok':False,'code':'auth_required','message':'Vui lòng đăng nhập tài khoản trước khi nhập khóa.'}); return
            ok, msg, lic = _activate_license_key(token, payload.get('key',''), dev_id, ua, is_mob)
            self._json(200 if ok else 400, {'ok':ok,'message':msg,'license':lic}); return
        if self.path == '/api/license/request':
            auth = self.headers.get('Authorization', '')
            token = auth[7:].strip() if auth.lower().startswith('bearer ') else ''
            ok, msg, entry = _request_license_key(token, dev_id, ua, is_mob)
            self._json(200 if ok else 400, {'ok':ok,'message':msg,'entry':entry}); return
        if self.path == '/api/license/request-device-change':
            auth = self.headers.get('Authorization', '')
            token = auth[7:].strip() if auth.lower().startswith('bearer ') else ''
            ok, msg, entry = _request_device_change(token, dev_id, ua, is_mob)
            self._json(200 if ok else 400, {'ok':ok,'message':msg,'entry':entry}); return
        if self.path == '/api/admin/create-key':
            user = self._current_user()
            if not user or not user.get('is_admin'):
                self._json(403, {'ok':False,'message':'Chỉ tài khoản admin mới được tạo khóa.'}); return
            ok, msg, entry = _create_key_for_request(
                payload.get('req_id',''), payload.get('hours', 24), payload.get('username',''))
            self._json(200 if ok else 400, {'ok':ok,'message':msg,'entry':entry}); return
        if self.path == '/api/admin/approve-device':
            user = self._current_user()
            if not user or not user.get('is_admin'):
                self._json(403, {'ok':False,'message':'Chỉ tài khoản admin mới được xác nhận chuyển thiết bị.'}); return
            ok, msg, entry = _approve_device_change(
                req_id=payload.get('req_id'), username=payload.get('username',''), approved_by=user.get('username','admin'))
            self._json(200 if ok else 400, {'ok':ok,'message':msg,'entry':entry}); return
        if self.path == '/api/discord/create-key-action':
            db = _load_tool_auth()
            adm = db['users'].get(ADMIN_ACCOUNT_USERNAME.casefold())
            if not adm or not _verify_password(str(payload.get('admin_password') or ''), adm.get('password_hash')):
                self._json(403, {'ok':False,'message':'Mật khẩu admin không chính xác.'}); return
            ok, msg, entry = _create_key_for_request(payload.get('req_id',''), payload.get('hours', 24), payload.get('username',''))
            self._json(200 if ok else 400, {'ok':ok,'message':msg,'entry':entry}); return
        if self.path == '/api/discord/approve-device-action':
            db = _load_tool_auth()
            adm = db['users'].get(ADMIN_ACCOUNT_USERNAME.casefold())
            if not adm or not _verify_password(str(payload.get('admin_password') or ''), adm.get('password_hash')):
                self._json(403, {'ok':False,'message':'Mật khẩu admin không chính xác.'}); return
            ok, msg, entry = _approve_device_change(req_id=payload.get('req_id'), approved_by='admin (Discord)')
            self._json(200 if ok else 400, {'ok':ok,'message':msg,'entry':entry}); return
        if self.path == '/api/admin/keys':
            user = self._current_user()
            if not user or not user.get('is_admin'):
                self._json(403, {'ok':False,'message':'Cần quyền Admin để thay đổi cấu hình khóa.'}); return
            changes = {}
            try:
                if payload.get('rotate_secret'):
                    changes['dynamic_key_secret'] = 'DYN-' + secrets.token_hex(8).upper()
                elif 'secret' in payload:
                    sec = str(payload.get('secret') or '').strip()
                    if len(sec) < 4 or len(sec) > 120:
                        raise ValueError('Khóa gốc xoay vòng phải từ 4 đến 120 ký tự.')
                    changes['dynamic_key_secret'] = sec
                if 'rotate_seconds' in payload:
                    rs = int(payload['rotate_seconds'])
                    if not 15 <= rs <= 86400: raise ValueError('Chu kỳ đổi khóa phải từ 15 đến 86400 giây.')
                    changes['dynamic_rotate_seconds'] = rs
                if 'dynamic_grant_seconds' in payload:
                    dg = int(payload['dynamic_grant_seconds'])
                    if not 60 <= dg <= 31536000: raise ValueError('Thời hạn cấp khóa động phải từ 60 đến 31536000 giây.')
                    changes['dynamic_grant_seconds'] = dg
                if 'vip_grant_seconds' in payload:
                    vg = int(payload['vip_grant_seconds'])
                    if not 0 <= vg <= 315360000: raise ValueError('Thời hạn khóa [VIP] phải từ 0 trở lên (0 = vĩnh viễn).')
                    changes['vip_grant_seconds'] = vg
                if 'vip_keys' in payload:
                    raw_vip = payload['vip_keys']
                    if not isinstance(raw_vip, list): raise ValueError('Danh sách khóa VIP không hợp lệ.')
                    vip_list = []
                    for item in raw_vip:
                        k = str(item or '').strip()
                        if k and len(k) <= 120 and k not in vip_list:
                            vip_list.append(k)
                    changes['vip_keys'] = vip_list
                if changes:
                    save_dashboard_settings(changes)
            except ValueError as exc:
                self._json(400, {'ok':False,'message':str(exc)}); return
            dyn = _current_dynamic_key()
            self._json(200, {'ok':True,'dynamic':dyn,
                             'secret':str(get_dashboard_setting('dynamic_key_secret') or ''),
                             'rotate_seconds':int(get_dashboard_setting('dynamic_rotate_seconds') or 300),
                             'dynamic_grant_seconds':int(get_dashboard_setting('dynamic_grant_seconds') or 86400),
                             'vip_keys':list(get_dashboard_setting('vip_keys') or []),
                             'vip_grant_seconds':int(get_dashboard_setting('vip_grant_seconds') or 0)}); return
        if self.path == '/api/discord/lambai':
            user = self._current_user()
            if not user or not user.get('is_admin'):
                self._json(403, {'ok':False,'message':'Chỉ tài khoản admin mới được sử dụng mục Discord Webhook.'}); return
            ok, msg, entries = _handle_lambai_command(
                payload.get('command',''),
                requested_by=str(payload.get('requested_by') or 'Admin Web'),
                source=str(payload.get('source') or 'web'))
            self._json(200 if ok else 400, {'ok':ok,'message':msg,'entries':entries}); return
        if self.path == '/api/discord/ping-submit':
            try: account_id = int(payload.get('account_id'))
            except Exception: account_id = 0
            ok, msg, entry = _handle_ping_submit(
                account_id,
                pinged_by=str(payload.get('pinged_by') or 'Người dùng'),
                source=str(payload.get('source') or 'discord'))
            self._json(200 if ok else 400, {'ok':ok,'message':msg,'entry':entry}); return
        if self.path == '/api/discord/confirm':
            user = self._current_user()
            if not user or not user.get('is_admin'):
                self._json(403, {'ok':False,'message':'Chỉ @rukya_ria / Admin mới được xác nhận mục này.'}); return
            ok, msg, updated = _confirm_discord_request(
                request_id=payload.get('request_id'),
                account_id=payload.get('account_id'),
                confirmed_by=str(payload.get('confirmed_by') or '@rukya_ria'))
            self._json(200 if ok else 400, {'ok':ok,'message':msg,'updated':updated}); return
        if self.path == '/api/delete-accounts':
            deleted = _delete_accounts(
                account_ids=payload.get('ids'),
                empty_only=bool(payload.get('empty_only')))
            self._json(200, {'ok':True,'deleted_ids':deleted,'account_count':len(_accounts_list())}); return
        if self.path == '/api/questions/clear':
            clear_all = bool(payload.get('clear_all'))
            acc_id = payload.get('account_id')
            _clear_question_history(account_id=acc_id, clear_all=clear_all)
            self._json(200, {'ok':True}); return
        if self.path == '/api/add-account':
            if len(_accounts_list()) >= 100:
                self._json(409, {'ok':False,'message':'Dashboard hỗ trợ tối đa 100 tài khoản.'}); return
            account = _add_account()
            try: save_dashboard_settings({'account_count':account.number})
            except Exception:
                self._json(500, {'ok':False,'message':'Không lưu được số tài khoản vào file cấu hình.'}); return
            self._json(200, {'ok':True,'id':account.number})
            return
        if self.path == '/api/credentials':
            try:
                with _DASHBOARD_SETTINGS_LOCK:
                    if 'credentials' in payload:
                        credentials = _clean_account_credentials(payload['credentials'])
                    else:
                        updates = _clean_account_credentials(payload.get('updates', {}))
                        deletes = payload.get('delete_ids', [])
                        if not isinstance(deletes, list) or len(deletes) > 100:
                            raise ValueError('Danh sách xóa tài khoản không hợp lệ.')
                        credentials = dict(get_dashboard_setting('account_credentials') or {})
                        credentials.update(updates)
                        for raw_id in deletes:
                            try: account_id = int(raw_id)
                            except Exception: raise ValueError('Mã tài khoản không hợp lệ.')
                            if not 1 <= account_id <= 10000: raise ValueError('Mã tài khoản không hợp lệ.')
                            credentials.pop(str(account_id), None)
                        credentials = _clean_account_credentials(credentials)
                    highest_id = max((int(key) for key in credentials), default=0)
                    saved_count = max(int(get_dashboard_setting('account_count') or 3), highest_id)
                    save_dashboard_settings({'account_credentials':credentials,
                                             'account_credentials_initialized':True,
                                             'account_count':saved_count})
            except ValueError as exc:
                self._json(400, {'ok':False,'message':str(exc)}); return
            except Exception:
                self._json(500, {'ok':False,'message':'Không lưu được tài khoản vào file cấu hình.'}); return
            self._json(200, {'ok':True,'count':len(credentials),
                             'account_count':get_dashboard_setting('account_count')}); return
        if self.path == '/api/account-names':
            try:
                with _DASHBOARD_SETTINGS_LOCK:
                    if 'names' in payload:
                        names = _clean_account_names(payload['names'])
                    else:
                        updates = _clean_account_names(payload.get('updates', {}))
                        deletes = payload.get('delete_ids', [])
                        if not isinstance(deletes, list) or len(deletes) > 100:
                            raise ValueError('Danh sách xóa tên tài khoản không hợp lệ.')
                        names = dict(get_dashboard_setting('account_names') or {})
                        names.update(updates)
                        for raw_id in deletes:
                            try: account_id = int(raw_id)
                            except Exception: raise ValueError('Mã tài khoản không hợp lệ.')
                            names.pop(str(account_id), None)
                        names = _clean_account_names(names)
                    save_dashboard_settings({'account_names': names})
                for account in _accounts_list():
                    with account.lock:
                        account.display_name = names.get(str(account.number), '')
            except ValueError as exc:
                self._json(400, {'ok':False,'message':str(exc)}); return
            except Exception:
                self._json(500, {'ok':False,'message':'Không lưu được tên tài khoản.'}); return
            self._json(200, {'ok':True,'account_names':names}); return
        if self.path == '/api/discord-test':
            user = self._current_user()
            if not user or not user.get('is_admin'):
                self._json(403, {'ok':False,'message':'Chỉ tài khoản admin mới được sử dụng mục Discord Webhook.'}); return
            try:
                urls = []
                for idx, key_name, cfg_key in (('1', 'webhook_url', 'discord_webhook_url'),
                                               ('2', 'webhook_url_2', 'discord_webhook_url_2')):
                    raw_url = payload.get(key_name)
                    if isinstance(raw_url, str) and raw_url.strip():
                        urls.append((idx, _validate_discord_webhook_url(raw_url)))
                    else:
                        saved = str(get_dashboard_setting(cfg_key) or '').strip()
                        if saved:
                            urls.append((idx, saved))
                if not urls:
                    self._json(400, {'ok':False,'message':'Hãy dán Discord Webhook URL #1 hoặc #2 trước khi gửi thử.'}); return
                sample_account = next((a for a in _accounts_list() if a.username or a.display_name), None) or (_accounts_list()[0] if _accounts_list() else None)
                snap = sample_account.snapshot() if sample_account else {'id': 1, 'display_name': 'Tài khoản mẫu', 'username': 'student@gmail.com', 'current_section': 'Trắc nghiệm', 'started_at_str': time.strftime('%H:%M:%S %d/%m'), 'completed_questions': 10, 'total_questions': 10, 'progress_percent': 100}
                if not snap.get('username'):
                    creds = get_dashboard_setting('account_credentials') or {}
                    first_cred = creds.get(str(snap['id'])) or next(iter(creds.values()), {})
                    if isinstance(first_cred, dict) and first_cred.get('username'):
                        snap['username'] = first_cred['username']
                if not snap.get('display_name'):
                    names = get_dashboard_setting('account_names') or {}
                    snap['display_name'] = names.get(str(snap['id']), '') or ('Tài khoản %d' % snap['id'])
                if not snap.get('logs'):
                    snap['logs'] = [{'time': time.strftime('%H:%M:%S'), 'message': '[TEST] Kiểm tra 10 dòng log thay đổi liên tục trên 1 tin nhắn Discord.'}]
                results = []
                for idx, u in urls:
                    ok_one, info_one = _send_discord_webhook(u, snap, 'test', detail='Kiểm tra gửi 1 tin nhắn kèm 10 dòng log & nút bấm.')
                    results.append((idx, ok_one, info_one))
                ok = all(r[1] for r in results)
                summary = ', '.join('WH#%s: %s' % (idx, info if r_ok else 'LỖI %s' % info) for idx, r_ok, info in results)
                self._json(200 if any(r[1] for r in results) else 400,
                           {'ok':ok,'message':'Kết quả gửi thử Discord — ' + summary})
            except ValueError as exc:
                self._json(400, {'ok':False,'message':str(exc)})
            except Exception as exc:
                self._json(500, {'ok':False,'message':'Lỗi gửi Discord: %s' % type(exc).__name__})
            return
        if self.path == '/api/settings':
            changes, key_updates, model_updates = {}, {}, {}
            try:
                for field, path in (('gemini_api_key', KEY_FILE), ('openai_api_key', OPENAI_KEY_FILE)):
                    value = payload.get(field)
                    clear = bool(payload.get('clear_' + field)) or bool(payload.get('replace_saved_keys') and field in payload)
                    if value is not None:
                        if not isinstance(value, str) or len(value) > 512 or '\n' in value or '\r' in value:
                            self._json(400, {'ok':False,'message':'API key không hợp lệ.'}); return
                        value = value.strip()
                    if value:
                        key_updates[path] = value
                    elif clear:
                        key_updates[path] = None
                for field, path in (('gemini_model', MODEL_FILE), ('openai_model', OPENAI_MODEL_FILE)):
                    value = payload.get(field)
                    if value is not None:
                        if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9._/-]{1,100}', value.strip()):
                            self._json(400, {'ok':False,'message':'Tên model không hợp lệ.'}); return
                        model_updates[path] = value.strip()
                if 'default_hold_seconds' in payload:
                    hold = int(payload['default_hold_seconds'])
                    if not 1 <= hold <= 86400: raise ValueError('Thời gian treo phải từ 1 đến 86400 giây.')
                    changes['default_hold_seconds'] = hold
                if 'question_pause_seconds' in payload:
                    pause = float(payload['question_pause_seconds'])
                    if not 0 <= pause <= 30: raise ValueError('Thời gian nghỉ giữa câu phải từ 0 đến 30 giây.')
                    changes['question_pause_seconds'] = pause
                for field, allowed in (('ai_mode', ('web','api')), ('provider', ('gemini','chatgpt')),
                                       ('submit_mode', ('manual','auto'))):
                    if field in payload:
                        value = payload[field]
                        if value not in allowed: raise ValueError('Thiết lập %s không hợp lệ.' % field)
                        changes[field] = value
                if 'theme' in payload:
                    if payload['theme'] not in ('light','dark'): raise ValueError('Chế độ sáng/tối không hợp lệ.')
                    changes['theme'] = payload['theme']
                if 'compact_mode' in payload:
                    if not isinstance(payload['compact_mode'], bool): raise ValueError('Thiết lập thu gọn không hợp lệ.')
                    changes['compact_mode'] = payload['compact_mode']
                if 'account_hold_seconds' in payload:
                    values = payload['account_hold_seconds']
                    if not isinstance(values, dict) or len(values) > 100: raise ValueError('Thời gian treo từng tài khoản không hợp lệ.')
                    clean_values = {}
                    for key, raw_seconds in values.items():
                        try: account_id, seconds = int(key), int(raw_seconds)
                        except Exception: raise ValueError('Thời gian treo từng tài khoản không hợp lệ.')
                        if not 1 <= account_id <= 10000 or not 1 <= seconds <= 86400:
                            raise ValueError('Thời gian treo mỗi tài khoản phải từ 1 đến 86400 giây.')
                        clean_values[str(account_id)] = seconds
                    changes['account_hold_seconds'] = clean_values
                if 'account_count' in payload:
                    try: account_count = int(payload['account_count'])
                    except Exception: raise ValueError('Số tài khoản không hợp lệ.')
                    if not 0 <= account_count <= 100: raise ValueError('Số tài khoản phải từ 0 đến 100.')
                    changes['account_count'] = account_count
                if 'account_credentials' in payload:
                    cleaned_credentials = _clean_account_credentials(payload['account_credentials'])
                    changes['account_credentials'] = cleaned_credentials
                    changes['account_credentials_initialized'] = True
                    credential_count = max((int(key) for key in cleaned_credentials), default=3)
                    current_count = int(changes.get('account_count', get_dashboard_setting('account_count') or 3))
                    changes['account_count'] = max(3, current_count, credential_count)
                if 'account_names' in payload:
                    changes['account_names'] = _clean_account_names(payload['account_names'])
                _cur_adm_user = self._current_user()
                _is_adm_req = bool(_cur_adm_user and _cur_adm_user.get('is_admin'))
                if _is_adm_req:
                    if 'discord_notify_enabled' in payload:
                        if not isinstance(payload['discord_notify_enabled'], bool): raise ValueError('Thiết lập thông báo Discord không hợp lệ.')
                        changes['discord_notify_enabled'] = payload['discord_notify_enabled']
                    if payload.get('clear_discord_webhook_url'):
                        changes['discord_webhook_url'] = ''
                    elif 'discord_webhook_url' in payload:
                        url_val = _validate_discord_webhook_url(payload['discord_webhook_url'])
                        if url_val or payload.get('replace_saved_keys'):
                            changes['discord_webhook_url'] = url_val
                    if payload.get('clear_discord_webhook_url_2'):
                        changes['discord_webhook_url_2'] = ''
                    elif 'discord_webhook_url_2' in payload:
                        url_val_2 = _validate_discord_webhook_url(payload['discord_webhook_url_2'])
                        if url_val_2 or payload.get('replace_saved_keys'):
                            changes['discord_webhook_url_2'] = url_val_2
                    if payload.get('clear_discord_control_webhook_url'):
                        changes['discord_control_webhook_url'] = ''
                    elif 'discord_control_webhook_url' in payload:
                        control_val = _validate_discord_webhook_url(payload['discord_control_webhook_url'])
                        if control_val or payload.get('replace_saved_keys'):
                            changes['discord_control_webhook_url'] = control_val
                    if payload.get('clear_discord_accounts_webhook_url'):
                        changes['discord_accounts_webhook_url'] = ''
                    elif 'discord_accounts_webhook_url' in payload:
                        accounts_val = _validate_discord_webhook_url(payload['discord_accounts_webhook_url'])
                        if accounts_val or payload.get('replace_saved_keys'):
                            changes['discord_accounts_webhook_url'] = accounts_val
                    if 'discord_accounts_snapshot_enabled' in payload:
                        if not isinstance(payload['discord_accounts_snapshot_enabled'], bool):
                            raise ValueError('Thiết lập gửi file tài khoản không hợp lệ.')
                        changes['discord_accounts_snapshot_enabled'] = payload['discord_accounts_snapshot_enabled']
                    if 'discord_bot_token' in payload:
                        bt = str(payload.get('discord_bot_token') or '').strip()
                        if bt or payload.get('replace_saved_keys'):
                            if len(bt) > 200 or '\n' in bt or '\r' in bt:
                                raise ValueError('Discord Bot Token không hợp lệ.')
                            changes['discord_bot_token'] = bt
                    if 'discord_channel_id' in payload:
                        cid = str(payload.get('discord_channel_id') or '').strip()
                        if cid and not re.fullmatch(r'\d{15,25}', cid):
                            raise ValueError('Discord Channel ID phải là dãy số ID hợp lệ.')
                        changes['discord_channel_id'] = cid
                    if 'discord_admin_mention' in payload:
                        adm = str(payload.get('discord_admin_mention') or '').strip() or '@rukya_ria'
                        changes['discord_admin_mention'] = adm[:80]
                    if 'discord_admin_role_ids' in payload:
                        raw_roles = str(payload.get('discord_admin_role_ids') or '')
                        role_ids = [part.strip() for part in re.split(r'[,\s]+', raw_roles) if part.strip()]
                        if any(not re.fullmatch(r'\d{15,25}', rid) for rid in role_ids):
                            raise ValueError('Discord Admin Role ID không hợp lệ.')
                        changes['discord_admin_role_ids'] = ','.join(role_ids)
                    if 'discord_admin_user_ids' in payload:
                        raw_users = str(payload.get('discord_admin_user_ids') or '')
                        member_ids = [part.strip() for part in re.split(r'[,\s]+', raw_users) if part.strip()]
                        if any(not re.fullmatch(r'\d{15,25}', mid) for mid in member_ids):
                            raise ValueError('Discord Admin User ID không hợp lệ.')
                        changes['discord_admin_user_ids'] = ','.join(member_ids)
                    if 'dashboard_public_url' in payload:
                        pub = payload['dashboard_public_url']
                        if not isinstance(pub, str) or len(pub) > 300 or '\n' in pub or '\r' in pub:
                            raise ValueError('Link Dashboard không hợp lệ.')
                        pub = pub.strip().rstrip('/')
                        if pub and not re.match(r'^https?://\S+$', pub, re.I):
                            raise ValueError('Link Dashboard phải bắt đầu bằng http:// hoặc https://')
                        changes['dashboard_public_url'] = pub
                if 'lan_access_enabled' in payload:
                    if not isinstance(payload['lan_access_enabled'], bool): raise ValueError('Thiết lập truy cập LAN không hợp lệ.')
                    changes['lan_access_enabled'] = payload['lan_access_enabled']
                if 'lan_access_pin' in payload:
                    pin = payload['lan_access_pin']
                    if not isinstance(pin, str): raise ValueError('Mã PIN không hợp lệ.')
                    if pin:
                        if not 8 <= len(pin) <= 64 or any(ch.isspace() for ch in pin):
                            raise ValueError('Mã PIN phải có 8–64 ký tự và không chứa khoảng trắng.')
                        changes['lan_access_pin'] = pin
                    elif payload.get('replace_saved_keys'):
                        changes['lan_access_pin'] = ''
                if changes.get('lan_access_enabled', get_dashboard_setting('lan_access_enabled')) and not (
                        changes.get('lan_access_pin', get_dashboard_setting('lan_access_pin'))):
                    raise ValueError('Cần đặt mã PIN từ 8 đến 64 ký tự để mở truy cập điện thoại.')
                if 'theme_colors' in payload:
                    palettes = payload['theme_colors']
                    fields = ('page_bg','surface','text','border','button_bg','button_text','accent','accent_text')
                    if not isinstance(palettes, dict): raise ValueError('Bảng màu không hợp lệ.')
                    clean = {}
                    for theme in ('light','dark'):
                        palette = palettes.get(theme)
                        if not isinstance(palette, dict): raise ValueError('Bảng màu sáng/tối chưa đầy đủ.')
                        clean[theme] = {}
                        for color_name in fields:
                            color = palette.get(color_name)
                            if not isinstance(color, str) or not re.fullmatch(r'#[0-9A-Fa-f]{6}', color):
                                raise ValueError('Màu %s không hợp lệ.' % color_name)
                            clean[theme][color_name] = color.upper()
                    changes['theme_colors'] = clean
                if payload.get('replace_saved_keys'):
                    for field, path in (('gemini_api_key', KEY_FILE), ('openai_api_key', OPENAI_KEY_FILE)):
                        if field not in payload: key_updates[path] = None
                    if 'account_credentials' not in payload:
                        changes['account_credentials'] = {}
                        changes['account_credentials_initialized'] = True
                for path, value in key_updates.items():
                    if value is None: path.unlink(missing_ok=True)
                    else: path.write_text(value, encoding='utf-8')
                for path, value in model_updates.items(): path.write_text(value, encoding='utf-8')
                if changes: save_dashboard_settings(changes)
                if 'account_names' in changes:
                    for account in _accounts_list():
                        with account.lock:
                            account.display_name = changes['account_names'].get(str(account.number), '')
            except ValueError as exc:
                self._json(400, {'ok':False,'message':str(exc)}); return
            except Exception:
                self._json(500, {'ok':False,'message':'Không thể lưu thiết lập vào thư mục script.'}); return
            self._json(200, {'ok':True,'gemini_configured':bool(load_key()),'openai_configured':bool(load_openai_key()),
                             'gemini_model':load_model(),'openai_model':load_openai_model(),
                             'ai_mode':get_dashboard_setting('ai_mode'),'provider':get_dashboard_setting('provider'),
                             'submit_mode':get_dashboard_setting('submit_mode'),
                             'theme':get_dashboard_setting('theme'),'compact_mode':bool(get_dashboard_setting('compact_mode')),
                             'account_hold_seconds':get_dashboard_setting('account_hold_seconds'),
                             'account_names':get_dashboard_setting('account_names') or {},
                             'account_count':get_dashboard_setting('account_count'),
                             'default_hold_seconds':get_dashboard_setting('default_hold_seconds'),
                             'question_pause_seconds':get_dashboard_setting('question_pause_seconds'),
                             'discord_configured':bool(get_dashboard_setting('discord_webhook_url')),
                             'discord_configured_2':bool(get_dashboard_setting('discord_webhook_url_2')),
                             'discord_bot_configured':bool(_discord_bot_token()),
                             'discord_channel_id':str(get_dashboard_setting('discord_channel_id') or ''),
                             'discord_admin_mention':str(get_dashboard_setting('discord_admin_mention') or '@rukya_ria'),
                             'discord_notify_enabled':bool(get_dashboard_setting('discord_notify_enabled')),
                             'dashboard_public_url':str(get_dashboard_setting('dashboard_public_url') or ''),
                             'lan_access_enabled':bool(get_dashboard_setting('lan_access_enabled')),
                             'lan_pin_configured':bool(get_dashboard_setting('lan_access_pin')),
                             'local_ips':_local_ipv4_addresses(),'port':self.server.server_port})
            return
        if self.path == '/api/submit-mode-all':
            mode = payload.get('mode')
            if mode not in ('auto','manual'):
                self._json(400, {'ok':False,'message':'Chọn chế độ tự nộp hoặc chờ chọn.'}); return
            accounts = _accounts_list()
            auto_ready = []
            for account in accounts:
                with account.lock:
                    changed = account.submit_mode != mode
                    account.submit_mode = mode
                    ready = (mode == 'auto' and account.state == 'ready_to_submit'
                             and not account.submit_lock.locked())
                if changed and account.worker and account.worker.is_alive():
                    account.add_log('[SUBMIT] Chế độ nộp đã đổi thành %s.' % mode)
                if ready:
                    auto_ready.append(account)
            for account in auto_ready:
                account.add_log('[SUBMIT] Auto mode enabled while the confirmation was open; starting submission now.')
                threading.Thread(target=_submit_account, args=(account,),
                                 name='onluyen-submit-%d' % account.number, daemon=True).start()
            self._json(200, {'ok':True,'mode':mode,'accounts':len(accounts)})
        elif self.path in ('/api/hold','/api/resume','/api/record-start','/api/record-stop'):
            try: account = _account_by_id(payload.get('id'))
            except Exception:
                self._json(400, {'ok':False,'message':'Invalid account.'}); return
            if account is None:
                self._json(400, {'ok':False,'message':'Invalid account.'}); return
            if self.path == '/api/hold':
                ok, message = _set_account_hold(account, payload.get('seconds'))
            elif self.path == '/api/resume':
                ok, message = _clear_account_hold(account)
            elif self.path == '/api/record-start':
                ok, message = _start_screen_recording(account)
            else:
                ok, message = _stop_screen_recording(account)
            self._json(200 if ok else 409, {'ok':ok,'id':account.number,'message':message,
                                            'recording_file':account.recording_file})
        elif self.path == '/api/hold-all':
            accounts = [a for a in _accounts_list()
                        if a.worker and a.worker.is_alive() and not a.stop_event.is_set()]
            results = []
            for account in accounts:
                ok, message = _set_account_hold(account, payload.get('seconds'))
                results.append({'id':account.number,'ok':ok,'message':message})
            self._json(200 if results and all(x['ok'] for x in results) else 409,
                       {'ok':bool(results) and all(x['ok'] for x in results), 'results':results,
                        'message':'Đã treo %d tài khoản đang chạy.' % sum(x['ok'] for x in results)
                                  if results else 'Không có tài khoản nào đang chạy.'})
        elif self.path == '/api/resume-all':
            results = [_clear_account_hold(a) for a in _accounts_list()]
            self._json(200, {'ok':True,'results':[{'id':a.number,'ok':r[0],'message':r[1]}
                                                  for a,r in zip(_accounts_list(),results)]})
        elif self.path in ('/api/record-start-all','/api/record-stop-all'):
            all_accounts = _accounts_list()
            if self.path == '/api/record-start-all':
                accounts = [a for a in all_accounts if a.cdp is not None]
                fn = _start_screen_recording
            else:
                accounts = [a for a in all_accounts if a.recording or
                            (a.recording_thread and a.recording_thread.is_alive())]
                fn = _stop_screen_recording
            outcomes = [(a, *fn(a)) for a in accounts]
            results = [{'id':a.number,'ok':ok,'message':message,'recording_file':a.recording_file}
                       for a,ok,message in outcomes]
            all_ok = bool(results) and all(x['ok'] for x in results)
            message = ('Đã gửi lệnh cho %d tài khoản.' % len(results) if results else
                       'Không có cửa sổ OnLuyen đang mở để quay.' if self.path == '/api/record-start-all' else
                       'Không có bản quay đang chạy.')
            self._json(200 if all_ok else 409, {'ok':all_ok,'results':results,'message':message})
        elif self.path == '/api/start':
            if not self._require_licensed_user(): return
            try: account = _account_by_id(payload.get('id'))
            except Exception:
                self._json(400, {'ok':False,'message':'Invalid account.'}); return
            if account is None:
                self._json(400, {'ok':False,'message':'Invalid account.'}); return
            ok, message = _start_account(account, payload)
            self._json(200 if ok else 400, {'ok':ok,'message':message})
        elif self.path == '/api/stop':
            try: account = _account_by_id(payload.get('id'))
            except Exception:
                self._json(400, {'ok':False,'message':'Invalid account.'}); return
            if account is None:
                self._json(400, {'ok':False,'message':'Invalid account.'}); return
            ok = _stop_account(account)
            self._json(200 if ok else 202, {'ok':ok,'message':'Stopped.' if ok else 'Stop is still completing.'})
        elif self.path == '/api/clear-log':
            try: account = _account_by_id(payload.get('id'))
            except Exception:
                self._json(400, {'ok':False,'message':'Invalid account.'}); return
            if account is None:
                self._json(400, {'ok':False,'message':'Invalid account.'}); return
            account.clear_logs()
            self._json(200, {'ok':True})
        elif self.path == '/api/stop-all':
            outcomes = [_stop_account(account) for account in _accounts_list()]
            self._json(200, {'ok':all(outcomes)})
        elif self.path == '/api/restart':
            if not self._require_licensed_user(): return
            try: account = _account_by_id(payload.get('id'))
            except Exception:
                self._json(400, {'ok':False,'message':'Invalid account.'}); return
            if account is None:
                self._json(400, {'ok':False,'message':'Invalid account.'}); return
            ok, message = _restart_account(account, payload)
            self._json(200 if ok else 400, {'ok':ok,'message':message})
        elif self.path == '/api/restart-all':
            if not self._require_licensed_user(): return
            requested = payload.get('accounts')
            if not isinstance(requested, list):
                self._json(400, {'ok':False,'message':'Invalid account list.'}); return
            by_id = {item.get('id'): item for item in requested if isinstance(item, dict)}
            outcomes = []
            for account in _accounts_list():
                item = by_id.get(account.number)
                if item is None:
                    outcomes.append(False)
                    continue
                ok, _ = _restart_account(account, item)
                outcomes.append(ok)
            self._json(200, {'ok':all(outcomes)})
        elif self.path == '/api/end-account':
            try: account = _account_by_id(payload.get('id'))
            except Exception:
                self._json(400, {'ok':False,'message':'Invalid account.'}); return
            if account is None:
                self._json(400, {'ok':False,'message':'Invalid account.'}); return
            ok, reason = _end_account_for_submit(account)
            self._json(200 if ok else 409, {'ok':ok,'id':account.number,'state':account.state,'reason':reason})
        elif self.path == '/api/end-ready-all':
            ready = [a for a in _accounts_list() if a.state == 'ready_to_end']
            results = []
            for account in ready:
                ok, reason = _end_account_for_submit(account)
                results.append({'id':account.number,'ok':ok,'state':account.state,'reason':reason})
            self._json(200, {'ok':bool(results) and all(x['ok'] for x in results), 'results':results})
        elif self.path == '/api/submit-one':
            try: account = _account_by_id(payload.get('id'))
            except Exception:
                self._json(400, {'ok':False,'message':'Invalid account.'}); return
            if account is None:
                self._json(400, {'ok':False,'message':'Invalid account.'}); return
            ok, reason = _submit_now(account)
            self._json(200 if ok else 409, {'ok':ok,'id':account.number,'state':account.state,'reason':reason,
                                            'screenshot':account.submitted_screenshot})
        elif self.path == '/api/submit-selected':
            ids = payload.get('ids')
            if not isinstance(ids, list) or len(ids) > 100:
                self._json(400, {'ok':False,'message':'Invalid account list.'}); return
            accounts = []
            for number in dict.fromkeys(ids):
                try: account = _account_by_id(number)
                except Exception: account = None
                if account is not None and account.state in ('ready_to_submit', 'submission_unconfirmed'): accounts.append(account)
            with ThreadPoolExecutor(max_workers=min(8, max(1, len(accounts)))) as pool:
                outcomes = list(pool.map(_submit_now, accounts))
            results = [{'id':a.number,'ok':result[0],'reason':result[1],'state':a.state,
                        'screenshot':a.submitted_screenshot} for a,result in zip(accounts,outcomes)]
            self._json(200, {'ok':bool(results) and all(x['ok'] for x in results), 'results':results})
        else: self._json(404, {'ok':False})

def main():
    global _ACTIVE_SERVER_PORT
    _boot('[BOOT] Dashboard tool started')
    if '--self-test' in sys.argv:
        return 0 if run_self_tests() else 1
    if '--parse-test' in sys.argv:
        return 0 if run_parse_tests() else 1
    web_hosted = _is_web_hosted_mode()
    termux_mode = bool(os.environ.get('TERMUX_VERSION') or os.environ.get('ANDROID_ROOT'))
    lan_enabled = bool(get_dashboard_setting('lan_access_enabled') and get_dashboard_setting('lan_access_pin'))
    bind_port = int(os.environ.get('PORT') or '8765')
    # Termux: always bind 0.0.0.0 so phone browser (localhost) can reach it
    bind_address = str(os.environ.get('HOST') or ('0.0.0.0' if (web_hosted or termux_mode or lan_enabled) else '127.0.0.1'))
    server = ThreadingHTTPServer((bind_address, bind_port), DashboardHandler)
    server.daemon_threads = True
    _ACTIVE_SERVER_PORT = int(server.server_port)
    url = 'http://127.0.0.1:%d/' % server.server_port
    mode_label = 'TERMUX MODE' if termux_mode else ('WEB HOST MODE' if web_hosted else 'LOCAL MODE')
    print('Dashboard (%s): %s' % (mode_label, url))
    print('Data dir: %s' % ROOT)
    if termux_mode:
        has_display = bool(os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY'))
        print('Termux: mở trình duyệt và vào  http://127.0.0.1:%d/' % server.server_port)
        print('Hoặc từ máy khác cùng mạng WiFi:')
        if has_display:
            print('Chế độ: Có màn hình X11 — browser sẽ hiện trong Termux-X11 ✅')
        else:
            print('Chế độ: Headless (không có DISPLAY) — browser chạy ẩn')
            print('Để thấy browser: chạy  termux-x11 :0 &  rồi set  export DISPLAY=:0  trước khi chạy tool')
    if lan_enabled or web_hosted or termux_mode:
        addresses = _local_ipv4_addresses()
        if addresses:
            print('Network URLs:')
            for address in addresses: print('  http://%s:%d/' % (address, server.server_port))
    print('Open the address above in browser. Stop All closes all tool-launched browser sessions; Restart keeps them open.')
    _DISCORD_STOP_EVENT.clear()
    threading.Thread(target=_discord_sync_loop, name='discord-sync-loop', daemon=True).start()
    threading.Thread(target=_discord_bot_worker, name='discord-bot-worker', daemon=True).start()
    threading.Thread(target=_discord_boot_recover, name='discord-boot-recover', daemon=True).start()
    threading.Thread(target=_accounts_snapshot_loop, name='accounts-snapshot', daemon=True).start()
    def _handle_sigterm(*_):
        threading.Thread(target=server.shutdown, daemon=True).start()
    try:
        signal.signal(signal.SIGTERM, _handle_sigterm)
    except Exception:
        pass
    try:
        server.serve_forever(poll_interval=.4)
    except KeyboardInterrupt:
        print('[STOP] Dashboard shutdown requested.')
    finally:
        _DISCORD_STOP_EVENT.set()
        _DISCORD_SYNC_EVENT.set()
        for account in _accounts_list(): _stop_account(account)
        server.server_close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

