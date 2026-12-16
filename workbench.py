"""Local design records, version-specific conversations, and fixed solver checks."""
import json
import re
import sqlite3
import subprocess
import sys
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import codex_bridge
from plugin_host import CHECKS, EXPERIMENTS, SCRIPTS, evaluate_design

ROOT = Path(__file__).resolve().parent
RUNS = ROOT / '.runtime'
BUSY = threading.Lock()
CONSULTING = threading.Lock()
# Serialize a consultation's registration and write-back with a committed deletion.
# The Codex call itself holds neither this lock nor a database transaction.
_CHAT_GUARD = threading.Lock()
_ACTIVE_CHATS = {}
LATEST = object()
_LIFECYCLE = """CASE WHEN f.deleted_at IS NOT NULL THEN 'deleted'
                     WHEN f.completed THEN 'completed' ELSE 'active' END"""
_TRANSITIONS = {
    'complete': ('active',), 'reopen': ('completed',),
    'delete': ('active','completed'), 'restore': ('deleted',),
}
FIELDS = {
    'research': {'topic','question','inputs','origin'},
    'storage': {'periods', 'efficiency', 'limit', 'capacity'},
    'cooling': {'load', 'inlet', 'max_temp', 'flow', 'pump', 'other', 'candidates'},
    'carbon': {'load', 'limit', 'hot_area', 'kx', 'ky', 'kz'},
}


class Conflict(ValueError):
    pass


class _ActiveChat:
    """Only this request's callback can update its in-memory status."""

    def __init__(self, revision):
        self.revision = revision
        self.cancel = threading.Event()
        self.stop = threading.Event()
        self.rounds = None
        self.status = dict(phase='connecting', attempt=1,
                           max_attempts=1+len(codex_bridge.RETRY_DELAYS), detail='')

    def on_status(self, status):
        with _CHAT_GUARD:
            if not self.cancel.is_set():
                self.status = {k: status[k] for k in ('phase', 'attempt', 'max_attempts', 'detail')}

    def compute_status(self, phase, run, detail):
        with _CHAT_GUARD:
            if not self.cancel.is_set():
                self.status = dict(phase=phase,run=run,detail=detail)


def dump(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False)


def _text(value, limit, required=False):
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError(f'请填写有效内容，长度不超过 {limit} 字')
    return value.strip()


# A saved revision pins the object, operating point, readings and source together.
# Limits and requested capacities/powers can change without changing that point.
_CONDITIONS = ('material', 'axis', 'fluid', 'flow_l_min', 'velocity_m_s', 'viscosity_mpa_s',
               'path_model', 'density_kg_m3', 'thermal_model', 'htc_w_m2k',
               'area_cm2', 'length_mm', 'structure', 'pitch_mm', 'ratio', 'load_kw', 'inlet_c', 'goal')
_EVIDENCE = {
    'measured_match': ('measured_kpa', 'resistance_k_w', 'available_kwh',
                       'available_charge_kw', 'available_discharge_kw'),
    'darcy': ('k_m2',),
    'ideal_darcy': (),
    'loop_reference': (),
}


def _revision_spec(db, data, spec, source):
    """Compare with the pinned edit/copy baseline before evaluating the new version."""
    confirmed = data.get('reconfirm', [])
    if not isinstance(confirmed, list) or any(not isinstance(k, str) or k not in _EVIDENCE for k in confirmed):
        raise ValueError('请逐项重新确认实测工况或达西适用性。')
    if 'copy_from' in data:
        ref = data['copy_from']
        if (data.get('id') is not None or not isinstance(ref, dict) or ref.keys() != {'id', 'revision'}
                or not isinstance(ref['id'], str) or type(ref['revision']) is not int
                or not 1 <= ref['revision'] < 2**63):
            raise ValueError('请核对副本所引用的研究版本。')
    elif data.get('id') is not None:
        ref = data  # Store.save already checked the current revision in this transaction.
    else:
        return spec
    row = db.execute('SELECT spec,source FROM designs WHERE id=? AND revision=?',
                     (ref['id'], ref['revision'])).fetchone()
    if not row:
        raise ValueError('找不到副本所引用的研究版本。')
    before = json.loads(row['spec'])
    if before.get('kind') != 'research' or not isinstance(spec.get('inputs'), dict):
        return spec
    old, new = before['inputs'], spec['inputs'].copy()
    if (source == row['source'] and before.get('origin') == spec.get('origin')
            and before.get('topic') == spec.get('topic')
            and all(old.get(k) == new.get(k) for k in _CONDITIONS)):
        return spec
    for flag, keys in _EVIDENCE.items():
        if flag in confirmed or old.get(flag) != 'yes' or new.get(flag) != 'yes':
            continue
        readings = [k for k in keys if k in new]
        # One checkbox covers several measured quantities. Replacing only one
        # cannot silently vouch for another that still belongs to the old point.
        if not readings or any(old.get(k) == new[k] for k in readings):
            new[flag] = 'unknown'
    return dict(spec, inputs=new)


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS designs (
                id TEXT, revision INTEGER, name TEXT, source TEXT, spec TEXT, result TEXT,
                created TEXT, review TEXT DEFAULT '', messages TEXT DEFAULT '[]', thread TEXT,
                PRIMARY KEY(id,revision))""")
            # One optional record per project. Absence means active, including older databases.
            db.execute("""CREATE TABLE IF NOT EXISTS project_flags (
                id TEXT PRIMARY KEY, completed INTEGER NOT NULL DEFAULT 0, deleted_at TEXT)""")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _current(db, key, rev=LATEST, *, allow_deleted=False):
        if not isinstance(key, str) or not re.fullmatch('[0-9a-f]{32}', key):
            raise ValueError('任务编号无效')
        row = db.execute(f"""SELECT d.*, {_LIFECYCLE} lifecycle FROM designs d
                             LEFT JOIN project_flags f ON f.id=d.id
                             WHERE d.id=? ORDER BY revision DESC LIMIT 1""",(key,)).fetchone()
        if not row:
            raise ValueError('未找到任务')
        if rev is not LATEST and (type(rev) is not int or row['revision'] != rev):
            raise Conflict('该任务已有更新，请刷新后重试。')
        # Explicit revision checks authorize writes. Reads still resolve old references.
        if rev is not LATEST and row['lifecycle']=='deleted' and not allow_deleted:
            raise Conflict('该研究已移入回收站，请先恢复。')
        return row

    def list(self, *, trash=False):
        with self.connect() as db:
            return [dict(row) for row in db.execute(f"""SELECT d.id, name, revision, created,
                {_LIFECYCLE} lifecycle, f.deleted_at,
                json_extract(spec,'$.kind') kind, json_extract(result,'$.status') status
                FROM designs d LEFT JOIN project_flags f ON f.id=d.id
                WHERE (f.deleted_at IS NOT NULL)=? AND revision=(SELECT MAX(revision) FROM designs
                WHERE id=d.id) ORDER BY f.deleted_at DESC,d.rowid DESC""",(trash,))]

    def _check_idle(self, db, key):
        # Lab and Research create their own tables when installed on this store.
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'experiments' in tables and db.execute(
                "SELECT 1 FROM experiments WHERE project=? AND state='running' LIMIT 1",(key,)).fetchone():
            raise Conflict('该研究还有实验正在运行，请在实验结束后再删除。')
        if 'studies' in tables and db.execute(
                "SELECT 1 FROM studies WHERE project=? AND json_extract(state,'$.status')='running' LIMIT 1",
                (key,)).fetchone():
            raise Conflict('该研究正在等待实验结果，请先在研究计划中检查进度。')

    def lifecycle(self, key, revision, action, expected):
        """Change organizational flags without modifying any design, result or evidence."""
        if not isinstance(action,str) or action not in _TRANSITIONS:
            raise ValueError('未知的项目管理操作。')
        with _CHAT_GUARD:
            result = self._set_lifecycle(key, revision, action, expected)
            if action == 'delete':
                # Cancel only after commit, including when another tab initiated deletion.
                chat = _ACTIVE_CHATS.pop((self.path.resolve(), key), None)
                if chat is not None:
                    chat.cancel.set()
                    chat.stop.set()
                    CONSULTING.release()
            return result

    def _set_lifecycle(self, key, revision, action, expected):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = self._current(db,key,revision,allow_deleted=True)
            if expected != row['lifecycle']:
                raise Conflict('研究状态已更新，请刷新后重试。')
            if expected not in _TRANSITIONS[action]:
                raise ValueError('当前研究状态不支持此操作。')
            if action=='delete':
                self._check_idle(db,key)
            db.execute('INSERT OR IGNORE INTO project_flags(id) VALUES(?)',(key,))
            if action in ('complete','reopen'):
                db.execute('UPDATE project_flags SET completed=? WHERE id=?',(action=='complete',key))
            else:
                # A restore clears only the deletion time, preserving the former completed flag.
                stamp = datetime.now().isoformat() if action=='delete' else None
                db.execute('UPDATE project_flags SET deleted_at=? WHERE id=?',(stamp,key))
            return dict(id=key,lifecycle=self._current(db,key)['lifecycle'])

    def get(self, key, revision=None):
        with self.connect() as db:
            latest = self._current(db, key)
            row = latest if revision is None else db.execute(
                'SELECT * FROM designs WHERE id=? AND revision=?', (key, revision)).fetchone()
            if not row:
                raise ValueError('找不到该设计版本')
            public = dict(row)
            del public['thread']
            for field in ['spec', 'result', 'messages']:
                public[field] = json.loads(public[field])
            public['latest'] = latest['revision']
            public['lifecycle'] = latest['lifecycle']
            if public['revision'] == public['latest'] and public['spec'].get('kind') == 'research':
                from agent_core.decisions import current_result
                public['result'] = current_result(db, public['spec'], row['source'], public['result'])
            public['history'] = [dict(r) for r in db.execute("""SELECT revision, name, created,
                review, source, json_extract(result,'$.summary') summary FROM designs
                WHERE id=? AND revision<? ORDER BY revision DESC""", (key, latest['revision']))]
            return public

    def save(self, data):
        name = _text(data.get('name'), 80, True)
        source = _text(data.get('source',''), 500)
        spec = data.get('spec')
        if not isinstance(spec, dict) or len(dump(spec)) > 45000:
            raise ValueError('请检查设计表，单个任务最多 45000 字。')
        kind = spec.get('kind')
        if kind not in FIELDS or spec.keys() - FIELDS[kind] - {'kind', 'evidence'}:
            raise ValueError('设计字段与任务类型不匹配')
        for k, allowed in [('periods', {'hours','supply','demand'}),
                           ('candidates', {'name','resistance','drop'})]:
            if k in spec and (not isinstance(spec[k], list) or len(spec[k]) > 168):
                raise ValueError('每次最多 168 行')
            if any(not isinstance(row,dict) or row.keys()-allowed for row in spec.get(k,[])):
                raise ValueError('输入数据列与模板不一致')
        if (spec.get('evidence') in ('tested','filled') or spec.get('candidates')) and not source:
            raise ValueError('请注明整件数据来源与工况')
        if kind!='research':
            result=evaluate_design(spec)
        rev = 1
        key = data.get('id')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if kind=='research' and 'origin' in spec:
                ref=spec['origin']
                if (not isinstance(ref,dict) or ref.keys()!={'id','revision'}
                        or not isinstance(ref['id'],str) or type(ref['revision']) is not int
                        or not 1 <= ref['revision'] < 2**63
                        or ref['id']==key or not db.execute(
                            'SELECT 1 FROM designs WHERE id=? AND revision=?',
                            (ref['id'],ref['revision'])).fetchone()):
                    raise ValueError('请引用本机其他研究的已有版本。')
            if key is None:
                key = uuid.uuid4().hex
            else:
                rev = self._current(db, key, data.get('revision', -1))['revision'] + 1
            if kind=='research':
                from agent_core import decisions
                spec=_revision_spec(db,data,spec,source)
                result=decisions.evaluate(db,spec,source)
            db.execute('''INSERT INTO designs (id,revision,name,source,spec,result,created)
                        VALUES(?,?,?,?,?,?,?)''', (key, rev, name, source, dump(spec),
                        dump(result), datetime.now().isoformat(timespec='seconds')))
        return self.get(key, rev)

    def review(self, key, revision, note):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            self._current(db, key, revision)
            db.execute('UPDATE designs SET review=? WHERE id=? AND revision=?',
                       (_text(note, 1000, True), key, revision))
        return self.get(key, revision)

    def ask_status(self, key, revision):
        slot = (self.path.resolve(), key)
        with _CHAT_GUARD:
            chat = _ACTIVE_CHATS.get(slot)
            if chat is None or chat.revision != revision:
                return dict(phase='idle')
            if chat.rounds:
                return dict(chat.status,builder=True,rounds=chat.rounds)
            return chat.status.copy()

    def stop_compute(self,key,revision):
        with _CHAT_GUARD:
            chat=_ACTIVE_CHATS.get((self.path.resolve(),key))
            if not chat or type(revision) is not int or chat.revision!=revision or not chat.rounds:
                raise ValueError('该版本当前没有正在进行的自主建模任务。')
            chat.stop.set()
            return dict(requested=True)

    def consult(self, key, revision, question, *, lab=None, compute=False, request_id=None, rounds=None):
        if type(compute) is not bool or (lab is not None and lab.store is not self):
            raise ValueError('请确认当前项目的本机计算授权。')
        if request_id is not None and (not compute or not isinstance(request_id,str)
                                       or not re.fullmatch('[a-f0-9]{32}',request_id)):
            raise ValueError('本机计算请求编号无效。')
        question = _text(question, 8000, True)
        chat = _ActiveChat(revision)
        slot = (self.path.resolve(), key)
        with _CHAT_GUARD:
            with self.connect() as db:
                row = self._current(db, key, revision)
                if request_id:
                    previous=next((m for m in json.loads(row['messages']) if m.get('request_id')==request_id),None)
                    if previous:
                        if previous['question']!=question:
                            raise ValueError('同一计算请求不能更改问题。')
                        return self.get(key,revision)
                context = {k: json.loads(row[k]) for k in ['spec','result']}
                if context['spec'].get('kind') == 'research':
                    from agent_core.decisions import current_result
                    context['result'] = current_result(db, context['spec'], row['source'], context['result'])
            context['source'] = row['source']
            capability=context['result'].get('compute')
            if compute and (not capability or lab is None):
                raise ValueError('本次咨询没有可用的本机求解器。')
            builder=capability and capability['plugin']=='comsol-model'
            if builder and compute:
                if rounds is None:
                    rounds=capability['defaults']['rounds']
                if type(rounds) is not int or not 1<=rounds<=5:
                    raise ValueError('自主建模每次可授权 1 至 5 轮求解。')
                chat.rounds=rounds
            elif rounds is not None:
                raise ValueError('求解轮数仅用于已授权的 COMSOL 自主建模。')
            if not CONSULTING.acquire(blocking=False):
                raise Conflict('当前咨询仍在进行，请稍后重试。')
            _ACTIVE_CHATS[slot] = chat
        try:
            try:
                if lab is not None and capability:
                    from agent_core.computation import consult
                    def launch(request,iteration=1):
                        # Serialize with lifecycle changes through experiment registration only.
                        with _CHAT_GUARD:
                            if chat.cancel.is_set() or chat.stop.is_set():
                                raise codex_bridge.ConsultationCancelled()
                            if request_id:
                                # A disconnected browser may retry before final chat write-back.
                                # Derive the run key on the server and never reuse a different project's record.
                                suffix='' if iteration==1 else f'/{iteration}'
                                token=uuid.uuid5(uuid.NAMESPACE_URL,f'pm-agent/{key}/{revision}/{request_id}{suffix}').hex
                                with self.connect() as db:
                                    known=db.execute("SELECT 1 FROM experiments WHERE run=? AND project=? AND revision=?",
                                                     (token,key,revision)).fetchone()
                                if known:
                                    return lab.read(token)
                                return lab.start(request,chat_run=token)
                            return lab.start(request)
                    if builder:
                        from agent_core.modeling import consult as build
                        answer=build(lab,key,revision,question,context,row['thread'],chat,compute,launch)
                    else:
                        answer=consult(lab,key,revision,question,context,row['thread'],chat,compute,launch)
                else:
                    answer = codex_bridge.ask(question, context, row['thread'],
                                              cancel=chat.cancel, on_status=chat.on_status)
            except RuntimeError:
                if chat.cancel.is_set():
                    return dict(cancelled=True)
                raise
            with _CHAT_GUARD:
                # A restore can happen before a late answer arrives. The event is per request.
                if chat.cancel.is_set():
                    return dict(cancelled=True)
                messages = json.loads(row['messages'])
                message=dict(question=question, answer=answer['text'])
                if request_id:
                    message['request_id']=request_id
                if 'run' in answer:
                    message['run']=answer['run']
                if answer.get('runs'):
                    message['runs']=answer['runs']
                messages.append(message)
                with self.connect() as db:
                    db.execute('UPDATE designs SET messages=?,thread=? WHERE id=? AND revision=?',
                               (dump(messages), answer['thread_id'], key, revision))
                return self.get(key, revision)
        finally:
            with _CHAT_GUARD:
                if _ACTIVE_CHATS.get(slot) is chat:
                    del _ACTIVE_CHATS[slot]
                    CONSULTING.release()


def _summary(tool):
    path = RUNS / tool / 'summary.json'
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        return {'ok': data.get('ok') is True, 'detail': str(data.get('detail','')),
                'warnings': _warnings(tool, data),
                'updated': datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec='seconds')}
    except (OSError, ValueError):
        return None


def _warnings(tool, data):
    if data.get('warnings'):
        return data['warnings']
    if tool == 'mass' and any(f.get('negative_count', 0) for f in
                              data.get('mpi', {}).get('four_phase', {}).values()):
        return ['四相算例存在负浓度采样，不能用于确认瞬态有效性。']
    return []


def registry():
    rows = []
    for file in sorted((ROOT/'tools').glob('*.json')):
        for record in json.loads(file.read_text(encoding='utf-8-sig')):
            rows.append(dict(record, present=Path(record['path']).is_file()))
    return rows


def checks():
    return [{'category':c, 'id':k, 'last':_summary(k),
             'installed': SCRIPTS[k].is_file()}
            for c,k in CHECKS.items()]


def run_check(tool):
    if not isinstance(tool, str) or tool not in CHECKS.values():
        raise ValueError('仅允许内置小算例')
    return run_solver(tool)


def run_solver(tool):
    if not isinstance(tool, str) or tool not in SCRIPTS:
        raise ValueError('未登记的执行入口')
    if not BUSY.acquire(blocking=False):
        raise Conflict('本机已经在运行基准检查。')
    try:
        if tool == 'lbm':
            cmd = ['powershell.exe', '-NoProfile', '-NonInteractive', '-File', str(SCRIPTS[tool])]
        else:
            cmd = [sys.executable, '-X', 'utf8', str(SCRIPTS[tool])]
        file = RUNS / tool / 'summary.json'
        before = file.stat().st_mtime_ns if file.exists() else None
        proc = subprocess.run(cmd, cwd=ROOT, timeout=210, capture_output=True,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        after = _summary(tool)
        fresh = file.is_file() and file.stat().st_mtime_ns != before
        if proc.returncode or not after or not after['ok'] or not fresh:
            reason = after['detail'] if after and fresh else '未生成有效摘要，请检查本机路径和依赖。'
            raise RuntimeError(reason)
        raw = json.loads(file.read_text(encoding='utf-8-sig'))
        if tool in EXPERIMENTS:
            return dict(raw, status='comparison')
        # Keep the full measurements even after a later run replaces summary.json.
        return dict(raw, **after, status='warning' if after['warnings'] else 'benchmark',
                    findings=after['warnings'])
    except subprocess.TimeoutExpired:
        raise RuntimeError('小算例超时。请检查本地运行目录。') from None
    finally:
        BUSY.release()
