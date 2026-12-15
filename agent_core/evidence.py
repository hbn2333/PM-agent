"""Read-only selection of input claims. Derived checks run through the existing Lab."""
import json
from hashlib import sha256
from math import isfinite


TAG = 'Agent 对照 · '


def digest(value):
    return sha256(json.dumps(value,allow_nan=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def _complete(record):
    data=record['inputs']
    return (not record['result'].get('missing') and record['result'].get('cases')
            and isinstance(data.get('source'),str)
            and all(type(data.get(key)) in (int,float) and isfinite(data[key]) and 0<data[key]<1
                    for key in ('fraction','eps_a','eps_b'))
            and type(data.get('utilization')) in (int,float) and 0<data['utilization']<=1)


class Evidence:
    def __init__(self,lab):
        self.lab=lab

    def plate(self):
        spec=self.lab.host.lookup('copper-pcm')
        if not spec['enabled'] or spec['origin']!='builtin':
            raise ValueError('泡沫铜部件插件不可用。')
        return spec['fingerprint']

    def records(self,key,rev,fp):
        with self.lab.store.connect() as db:
            rows=db.execute("""SELECT run,started,inputs,result FROM experiments
                WHERE project=? AND revision=? AND state='finished'
                AND json_extract(plugin,'$.id')='copper-pcm'
                AND json_extract(plugin,'$.fingerprint')=? ORDER BY rowid DESC""",(key,rev,fp))
            for r in rows:
                yield dict(run=r['run'],started=r['started'],inputs=json.loads(r['inputs']),
                           result=json.loads(r['result']))

    def sources(self,key,rev):
        fp=self.plate()
        return [dict(run=r['run'],started=r['started'],source=r['inputs']['source'],
                     fraction=r['inputs']['fraction'],utilization=r['inputs']['utilization'])
                for r in self.records(key,rev,fp)
                if _complete(r) and not r['inputs']['source'].startswith(TAG)]

    def baseline(self,key,rev,run,fp):
        r=self.lab.read(run)
        if (r['project']!=key or r['revision']!=rev or r['state']!='finished'
                or r['plugin']['id']!='copper-pcm' or r['plugin']['fingerprint']!=fp
                or not _complete(r) or r['inputs']['source'].startswith(TAG)):
            raise ValueError('请选择同一项目、本版本、参数完整且插件一致的初筛记录。')
        return r

    def execute(self,s,action,fraction=None):
        key,rev,fp=s['project'],s['revision'],s['fingerprint']
        if self.plate()!=fp:
            raise ValueError('插件已变更，请重新初筛。')
        base=self.baseline(key,rev,s['seed'],fp)
        if digest([base['inputs'],base['result']])!=s['seed_digest']:
            raise ValueError('初筛记录已变化，请重新建立研究。')
        if action=='baseline':
            return base,True
        if action not in ('challenge','adjust'):
            raise ValueError('未登记的部件动作。')
        params=base['inputs'].copy()
        if s['lower'] is not None:
            params['utilization']=s['lower']
        if action=='adjust':
            params['fraction']=fraction
        params['source']=f"{TAG}{s['seed']} · 假设试算"
        for r in self.records(key,rev,fp):
            if r['inputs']==params:
                return r,True
        record=self.lab.start(dict(id=key,revision=rev,plugin='copper-pcm',inputs=params,fingerprint=fp))
        if record['state']!='finished':
            raise ValueError(record['result'].get('detail','初筛插件执行未完成。'))
        return record,False
