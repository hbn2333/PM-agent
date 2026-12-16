"""Build PM-Agent from a fixed source list. Never walk the runtime tree."""
import argparse
import ast
from hashlib import sha256
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
NAME = 'pm-agent-4.2'
PLUGINS = ('axis-projection', 'series-layers', 'foam-pressure', 'round-tube', 'surface-resistance')

# Keep the release list explicit. Even a valid .py, .md or .csv in one of
# these directories may be a private experiment added after the release.
GROUPS = {
    '': """
        README.md carbon.py codex_bridge.py copper.py design.py diagnostics.py evidence.py lab.py
        launch.py plugin_host.py requirements.txt server.py start.cmd templates.json workbench.py topics.py
    """,
    'agent_core/': """
        __init__.py advisor.py contrast_guard.py coupled.py evidence.py exploration.py mesoscale.py computation.py modeling.py
        flow_advisor.py flow_cost.py flow_pair.py flow_questions.py flow_review.py heat_review.py
        hotspot_audit.py hotspot_trial.py hypothesis_advisor.py hypothesis_history.py
        hypothesis_variants.py ideal_pressure.py inquiry.py ltne.py next_test.py orchestrator.py
        paired.py planner.py pressure.py refinement.py replay.py retiming.py reviewer.py
        contracts.py extensions.py decisions.py storage_replay.py routing.py solver_memory.py supply_limits.py voxel_probe.py window_estimate.py
    """,
    'web/': """
        app.js builder.js builder.css comparison.css comparison.js conjugate.css conjugate.js comsol.css comsol.js copper.css copper.js
        entry.css entry.js project.css project.js
        evidence.css evidence.js exploration.css exploration.js favicon.svg fields.js index.html
        inquiry.js investigation.js lab.css lab.js ltne.css ltne.js memory.css memory.js pilot.js
        markdown.js markdown.css rbc.js vendor/katex.min.js vendor/markdown-it.min.js vendor/LICENSES.txt
        pore.css pore.js refinement.css refinement.js research.css research.js style.css
        thermal-trial.css thermal-trial.js
    """,
    'scripts/': """
        PmBuilder.java comsol_model.py model_spec.py
        PmConjugate.java PmPcm.java PmMacro.java comsol_macro.py local_compute.py rbc.py rbc_mpi.cpp channel_case.py cht_reference.py conjugate.py debug_flow.py
        poiseuille.py poiseuille_mpi.cpp kelvin_mpi.py kelvin_mpi.cpp scalar.py scalar_mpi.cpp lbm_mpi.hpp
        debug_mass.py flow_pilot.py hotspot.py kelvin.py kelvin_heat.py ltne_solver.py
        ltne_study.py mass_followup.py pcm_transient.py pore_engine.py pore_flow.cpp pore_study.py structures.py
        robin_slab.cpp thermal_plate.py verify_comsol.py verify_convection.py verify_flow.py
        verify_lbm.ps1 verify_mass.py verify_robin.py
    """,
    'docs/': """
        agent-core.md channel-case.md comsol-41.md modeling-42.md copper-cht.md copper.md debug-flow.md debug-mass.md
        diagnostics.md evidence.md experiment-design.md flow-comparison.md flow-pilot.md
        flow-refinement.md foam-pressure.md hotspot-trial.md install.md kelvin.md
        local-convection.md local-flow.md local-lbm.md local-mass.md mass-followup.md mesoscale-40.md
        open-inquiry.md pcm-transient.md plugins.md pore-engine.md pore-study.md
        research-memory.md robin.md v1.md research-29.md research-30.md extension-31.md model-review-29.md prototypes/pm-agent.html
        superpowers/plans/2026-12-15-pm-29.md superpowers/specs/2026-12-15-pm-29-design.md
        superpowers/plans/2026-12-14-adaptive-debug.md superpowers/plans/2026-12-14-agent-core.md
        superpowers/plans/2026-12-14-plugins-and-lbm.md superpowers/plans/2026-12-14-workbench.md
        superpowers/specs/2026-12-14-system-first-design.md
    """,
    'tests/': """
        test_entry_ui.cjs test_library_ui.cjs test_project_ui.cjs test_independent.py
        test_macro41.py test_comsol_macro.py test_comsol_ui.cjs
        test_model_spec.py test_comsol_model.py test_modeling.py test_builder_ui.cjs
        test_local_compute.py test_rbc.py test_rbc_ui.cjs test_meso4.py test_poiseuille.py test_scalar.py test_kelvin_mpi.py
        test_contract_ui.cjs test_contracts31.py test_extension31.py test_round_tube31.py test_decisions30.py test_storage_replay.py test_revision30.py test_topics.py test_physics29.py test_geometry29.py
        test_agent_advisor.py test_agent_core.py test_agent_heat_review.py test_agent_pressure.py
        test_agent_replay.py test_agent_reviewer.py test_agent_tools.py test_carbon.py
        test_channel_case.py test_chat_ui.cjs test_check_local.py test_cht_reference.py test_codex_bridge.py
        test_comparison_ui.cjs test_component_flow.py test_conjugate.py test_conjugate_ui.cjs
        test_contrast_guard.py test_copper.py test_copper_ui.cjs test_debug_flow.py
        test_debug_mass.py test_design.py test_diagnostics.py test_evidence.py test_exploration.py
        test_flow_advisor.py test_flow_pair.py test_flow_pilot.py test_flow_questions.py
        test_flow_review.py test_foam_pressure.py test_hotspot.py test_hotspot_audit.py
        test_hotspot_plugin.py test_hypothesis_advisor.py test_hypothesis_history.py
        test_hypothesis_variants.py test_ideal_pressure.py test_inquiry.py test_inquiry_ui.cjs
        test_kelvin.py test_kelvin_heat.py test_lab.py test_launch.py test_lifecycle_ui.cjs test_ltne_solver.py test_ltne_study.py
        test_ltne_ui.cjs test_markdown_ui.cjs test_mass_followup.py test_memory_ui.cjs test_package_v1.py
        test_paired.py test_pcm_transient.py test_plugins.py test_pore_engine.py
        test_pore_refinement.py test_pore_study.py test_pore_ui.cjs test_refinement.py
        test_refinement_ui.cjs test_research_memory.py test_research_ui.cjs test_retiming.py
        test_robin.py test_solver_memory.py test_supply_limits.py test_thermal_plate.py
        test_thermal_trial_ui.cjs test_ui.cjs test_verify_mass.py test_voxel_probe.py
        test_window_estimate.py test_workbench.py test_workflows.py
    """,
    'tools/': 'check_local.py convection.json flow.json ltne_report.cjs mass.json package_v1.py package_release.py review_model_29.py thermal.json',
    'examples/': 'cooling.csv monitor-drift.csv monitor-transient.csv monitor.csv storage.csv',
    **{f'plugins/{key}/': 'plugin.json run.py' for key in PLUGINS},
}
FILES = sorted(prefix + name for prefix, group in GROUPS.items() for name in group.split())


def _source(root, name):
    path = root
    for part in name.split('/'):
        path = path / part
        info = path.lstat()
        attributes = getattr(info, 'st_file_attributes', 0)
        if (part.startswith('.') or stat.S_ISLNK(info.st_mode)
                or attributes & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_REPARSE_POINT)):
            raise ValueError(f'不打包隐藏文件或链接目录 {name}')
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f'需要普通文件 {name}')
    data = path.read_bytes()
    try:
        data.decode('utf-8')
    except UnicodeError:
        raise ValueError(f'不是 UTF-8 文本 {name}') from None
    if b'\0' in data:
        raise ValueError(f'文件中含二进制数据 {name}')
    return data


def _verify_plugins(files):
    # Read the host's public digest constants without executing any project code.
    tree = ast.parse(files['plugin_host.py'])
    digests = next((ast.literal_eval(node.value) for node in tree.body
                    if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
                    and node.targets[0].id == 'SHIPPED'), {})
    for key in PLUGINS:
        body = b'\0'.join(files[f'plugins/{key}/{name}'] for name in ('plugin.json', 'run.py'))
        if sha256(body).hexdigest() != digests.get(key):
            raise ValueError(f'随附插件 {key} 与分发指纹不符')


def build(root, output):
    root, output = Path(root).resolve(), Path(output)
    if output.suffix.lower() != '.zip':
        raise ValueError('输出文件名须以 .zip 结尾')
    files = {name: _source(root, name) for name in FILES}
    _verify_plugins(files)
    manifest = ''.join(f'{sha256(data).hexdigest()}  {name}\n' for name, data in files.items())
    files['SHA256SUMS'] = manifest.encode('utf-8')
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, delete=False) as stream:
        tmp = Path(stream.name)
    try:
        with ZipFile(tmp, 'w') as archive:
            for name, data in files.items():
                entry = ZipInfo(NAME + '/' + name, date_time=(1980, 1, 1, 0, 0, 0))
                entry.create_system = 3
                entry.external_attr = (stat.S_IFREG | 0o644) << 16
                archive.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=9)
        with ZipFile(tmp) as archive:
            if archive.testzip() is not None:
                raise ValueError('压缩包校验失败')
        digest = sha256(tmp.read_bytes()).hexdigest()
        os.replace(tmp, output)
    finally:
        tmp.unlink(missing_ok=True)
    return dict(path=str(output.resolve()), files=len(FILES), sha256=digest)


def main():
    parser = argparse.ArgumentParser(description='按分发名单创建当前工作台的源码包')
    parser.add_argument('--output', type=Path, default=ROOT/'.runtime'/'reports'/(NAME + '.zip'))
    args = parser.parse_args()
    try:
        result = build(ROOT, args.output)
    except (ValueError, OSError, SyntaxError) as exc:
        parser.exit(1, f'未生成压缩包。{exc}\n')
    print(result['path'])
    print(f"{result['files']} 个文件与 SHA256SUMS 校验清单")
    print('SHA-256  ' + result['sha256'])


if __name__ == '__main__':
    main()
