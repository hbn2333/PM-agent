"""Two-grid COMSOL check of a single copper-foam / PCM charging interval."""

from hashlib import sha256
import json
from math import isclose, isfinite
import os
from pathlib import Path
import re
import subprocess
from time import monotonic
from uuid import uuid4
import zipfile

from scripts.verify_comsol import BASE


SOURCE = Path(__file__).with_name('PmPcm.java')
OUTPUT = SOURCE.parents[1]/'.runtime'/'pcm-transient'
COMPILER = BASE/'bin/win64/comsolcompile.exe'
JAVA = BASE/'java/win64/jre/bin/java.exe'
N = 512
GRIDS = (24, 48)
TOL = .005
FIELDS = {
    'area': (1e-6, 1e6), 'thickness': (.01, 1e4), 'fraction': (0, 1),
    'eps_a': (1e-5, .9999999), 'eps_b': (1e-5, .9999999),
    'k_a': (.001, 2000), 'k_b': (.001, 2000), 'density': (1, 5e4),
    'latent': (.01, 1e4), 'utilization': (1e-6, 1), 'delta': (.001, 1e3),
    'hours': (1/3600, 1e4), 'charge_kw': (1e-6, 1e8), 'htc': (.01, 1e7),
    'pcm_cp': (1, 1e5)
}
HEADERS = ['时间 h', '热端功率 kW', '累计输入 kWh', '潜热 kWh', '显热 kWh', '可用潜热 kWh']
WARNINGS = [
    '单次充热，A 面朝热源，背面绝热，初温取相变下界。假设相变区间宽度和热源相对下界温差均等于板内设计温差。',
    '假设线性熔化、理想层间接触、铜骨架体积热容 3.45 MJ/(m³·K)。可用潜热按已熔潜热乘可用比例作保守对照。',
    '未计流动、自然对流和壳体，未验证放热、出口温度和整件循环。'
]


def available():
    return COMPILER.is_file() and JAVA.is_file() and SOURCE.is_file() and (BASE/'plugins').is_dir()


def validate(inputs):
    if (not isinstance(inputs,dict) or not FIELDS.keys() <= inputs.keys()
            or inputs.keys() - FIELDS.keys() - {'source'}):
        raise ValueError('请核对充热窗口、板型与热物性输入，不接受其他参数。')
    for k, (lo,hi) in FIELDS.items():
        x = inputs[k]
        if type(x) not in (int,float) or not lo <= x <= hi:
            raise ValueError(f'{k} 超出本模型的数值范围 [{lo:.6g}, {hi:.6g}]。')
    if inputs['fraction'] not in (0,1) and not .0001 <= inputs['fraction'] <= .9999:
        raise ValueError('层厚占比过小，请核对是否应使用均匀板。')
    if 'source' in inputs and (not isinstance(inputs['source'],str) or len(inputs['source']) > 200):
        raise ValueError('请使用 200 字以内的充热输入说明。')
    return inputs.copy()


def _render(p):
    # There are no model paths, expressions or Java identifiers in the input schema.
    validate(p)
    values = [p['area'], p['thickness']/1000, p['fraction'], p['eps_a'], p['eps_b'],
              p['k_a'], p['k_b'], p['density'], p['latent']*1000, p['delta'],
              p['hours']*3600, p['charge_kw']*1000, p['htc'], p['pcm_cp']]
    code = SOURCE.read_text(encoding='utf-8')
    token = '/*PM_INPUTS_SI*/'
    if code.count(token) != 1:
        raise ValueError('充热模型参数位置无效。')
    return code.replace(token, ','.join(str(float(x)) for x in values))


def _read(log):
    """Require exactly two complete ordered histories and explicit Java completion."""
    lines = [line.strip() for line in log.splitlines() if line.startswith('PMPCM')]
    if len(lines)!=2*(N+2)+1 or lines[-1]!='PMPCM_END':
        raise ValueError('缺少双网格充热记录或完成标记。')
    histories = []
    pos = 0
    for cells in GRIDS:
        if lines[pos] != f'PMPCM_SHAPE 4 {N+1}':
            raise ValueError('COMSOL 时序列数或样点数错误。')
        pos += 1
        rows = []
        for i in range(N+1):
            entry = lines[pos].split()
            pos += 1
            if len(entry)!=7 or entry[:3]!=['PMPCM',str(cells),str(i)]:
                raise ValueError('COMSOL 样点编号或网格标识异常。')
            row = list(map(float,entry[3:]))
            if not all(map(isfinite,row)) or row[0] != (i/N)**2:
                raise ValueError('COMSOL 输出包含非有限值或时间点不符。')
            rows.append(row)
        histories.append(rows)
    return histories


def _integrate(p, data):
    """Boundary quadrature versus volume integrals, on every emitted COMSOL sample."""
    volume = p['area']*p['thickness']/1000
    eps = p['eps_a']*p['fraction']+p['eps_b']*(1-p['fraction'])
    latent_max = volume*eps*p['density']*p['latent']/3600
    sensible_max = volume*(eps*p['density']*p['pcm_cp']+(1-eps)*3450000)*p['delta']/3.6e6
    cap = min(p['charge_kw'],p['htc']*p['delta']*p['area']/1000)
    prev_t = prev_kw = absorbed = max_gap = 0.
    rows = []
    for i,(tau,q,l,s) in enumerate(data):
        h = tau*p['hours']
        kw = q*p['area']/1000
        latent = volume*l/3.6e6
        sensible = volume*s/3.6e6
        if (not i and (not isclose(kw,cap) or latent or sensible)):
            raise ValueError('初始功率或初始储热量不符。')
        if not -cap*1e-7 <= kw <= cap*1.00001:
            raise ValueError('热端功率方向或量级越界。')
        kw = max(0.,kw)  # Suppress roundoff on the final approach to equilibrium.
        if not 0 <= latent <= latent_max*1.0001 or not 0 <= sensible <= sensible_max*1.0001:
            raise ValueError('显热或潜热超过模型可容纳的范围。')
        absorbed += (prev_kw+kw)*(h-prev_t)/2
        max_gap = max(max_gap,abs(absorbed-latent-sensible))
        prev_t,prev_kw = h,kw
        if i%(N//16)==0:
            rows.append([h,kw,absorbed,latent,sensible,latent*p['utilization']])
    if absorbed<=0 or rows[-1][-1]<=0 or max_gap>TOL*absorbed:
        raise ValueError('热端累计输入与板内显热、潜热收支未通过 0.5% 核查。')
    return rows,max_gap/absorbed


def _audit(inputs, log):
    (coarse,err0),(fine,err1) = [_integrate(inputs,data) for data in _read(log)]
    hours,_,absorbed,latent,sensible,usable = fine[-1]
    error = abs(coarse[-1][-1]-usable)/usable
    if error > TOL:
        raise ValueError('加密网格后可用潜热变化超过 0.5%，暂停判断。')
    return dict(hours=hours, input_kwh=absorbed, latent_kwh=latent, sensible_kwh=sensible,
                usable_kwh=usable, headers=HEADERS, rows=fine, coarse_usable_kwh=coarse[-1][-1],
                balance_error=max(err0,err1), refinement_error=error, elements_per_layer=list(GRIDS),
                sample_count=N+1, warnings=WARNINGS)


def _execute(folder, args, name, timeout):
    env = os.environ.copy()
    env['PATH'] = os.pathsep.join([str(BASE/'lib/win64'),str(BASE/'bin/win64'),env.get('PATH','')])
    with (folder/name).open('wb') as log:
        proc = subprocess.run(args, cwd=folder, env=env, timeout=timeout, stdin=subprocess.DEVNULL,
                              stdout=log, stderr=subprocess.STDOUT,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if proc.returncode != 0:
        raise ValueError(f'COMSOL 运行未完成，请检查 {name}。')


def run(inputs, run_id=None):
    p=validate(inputs)
    if run_id is None:
        run_id=uuid4().hex
    if not isinstance(run_id,str) or not re.fullmatch('[0-9a-f]{32}',run_id):
        raise ValueError('实验编号无效。')
    if not available():
        raise ValueError('本机缺少 COMSOL 编译器、运行时或充热模型。')
    folder = OUTPUT/run_id
    try:
        folder.mkdir(parents=True)
    except FileExistsError:
        raise ValueError('该充热实验目录已存在。') from None
    start=monotonic()
    result=dict(ok=False,run_id=run_id,inputs=p,source=p.get('source',''),status='failed')
    try:
        java = _render(p).encode('utf-8')
        (folder/'PmPcm.java').write_bytes(java)
        result['model_sha256']=sha256(java).hexdigest()
        _execute(folder,[COMPILER,'PmPcm.java'],'compile.log',60)
        if not (folder/'PmPcm.class').is_file():
            raise ValueError('未生成充热模型，请检查 compile.log。')
        (folder/'tmp').mkdir()
        _execute(folder,[JAVA,'-XX:ActiveProcessorCount=1','-Xmx2g',
                         f'-Djava.io.tmpdir={folder/"tmp"}','-cp',
                         '.'+os.pathsep+str(BASE/'plugins'/'*'),'PmPcm'],'console.log',150)
        with zipfile.ZipFile(folder/'result.mph') as model:
            if not {'model.xml','mesh1.mphbin','solution1.mphbin'} <= set(model.namelist()) or model.testzip():
                raise ValueError('COMSOL 模型缺少求解结果或文件校验失败。')
        result.update(_audit(p,(folder/'console.log').read_text(encoding='utf-8',errors='replace')))
        result.update(ok=True,status='estimate',detail=(
            f"COMSOL 充热 {p['hours']:.5g} h，累计输入 {result['input_kwh']:.5g} kWh，"
            f"潜热 {result['latent_kwh']:.5g} kWh，保守可用 {result['usable_kwh']:.5g} kWh。"))
    except subprocess.TimeoutExpired:
        result.update(detail='COMSOL 编译或计算超时，未采纳结果。')
    except (ArithmeticError,OSError,ValueError,zipfile.BadZipFile) as e:
        result.update(detail=f'COMSOL 充热复核中断。{e}')
    result['seconds']=round(monotonic()-start,3)
    (folder/'summary.json').write_text(json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2),
                                       encoding='utf-8')
    return result
