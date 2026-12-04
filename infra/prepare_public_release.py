"""Export an allowlisted source tree; never copy local data or Git history."""
import argparse
import shutil
from pathlib import Path

ROOT_FILES=('.dockerignore','.env.example','.gitattributes','.gitignore','README.md','SECURITY.md','compose.yaml','start.ps1')
INFRA_FILES=(
    'bestplaces.ps1','start-local-browser.ps1','start-local-browser.cmd',
    'local-browser-supervisor.ps1','local_browser_worker.py','automatic_routing_service.py',
    'nginx.conf','http_range.py','catalogue_extract.py','ghsl_extract.py',
    'build_graph_version.py','activate_graph_version.py','routing_extract.py',
    'routing_manifest.py','city_road_extract.py','register_basemap.py','basemap_download.py',
    'export_openapi.py','init_env.py','prepare_public_release.py',
)
BACKEND_FILES=('Dockerfile','.dockerignore','pyproject.toml','uv.lock','alembic.ini')
FRONTEND_FILES=('Dockerfile','index.html','package.json','pnpm-lock.yaml','tsconfig.json','vite.config.ts')
SUFFIXES={'.py','.sql','.ts','.tsx','.css','.json','.geojson','.md','.mjs','.pem'}
SKIP_PARTS={'__pycache__','.pytest_cache','.ruff_cache','node_modules','.venv','dist'}
CERTIFICATES={'russian_trusted_root_ca.pem','russian_trusted_sub_ca_2024.pem'}


def selected(root):
    paths=[root/name for name in ROOT_FILES]
    paths += [root/'infra'/name for name in INFRA_FILES]
    paths += [root/'backend'/name for name in BACKEND_FILES]
    paths += [root/'frontend'/name for name in FRONTEND_FILES]
    for subtree in ('backend/app','backend/migrations','backend/tests','frontend/src','frontend/scripts'):
        for path in (root/subtree).rglob('*'):
            if path.is_symlink():raise ValueError('Symlinks are not allowed in publication sources')
            if path.is_file() and path.suffix in SUFFIXES and not SKIP_PARTS.intersection(path.relative_to(root).parts):
                if subtree=='backend/tests' and not path.name.startswith(('test_','conftest')):continue
                paths.append(path)
    return sorted(set(paths))


def export(root,destination):
    root=root.resolve();destination=destination.resolve()
    if destination.exists():raise ValueError('Destination exists; refusing to overwrite any files')
    if destination==root or destination.is_relative_to(root) or root.is_relative_to(destination):
        raise ValueError('Choose a separate sibling directory, outside the working checkout')
    paths=selected(root)
    for path in paths:
        if not path.is_file() or path.is_symlink():raise ValueError('Missing or unsafe publication source: '+path.name)
        if path.suffix=='.pem':
            text=path.read_text(encoding='ascii')
            if path.name not in CERTIFICATES or 'PRIVATE KEY' in text or 'BEGIN CERTIFICATE' not in text:
                raise ValueError('Only the two pinned public certificates may be exported')
    destination.mkdir()
    for path in paths:
        target=destination/path.relative_to(root);target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(path,target)
    # Give fresh clones an independent Docker identity; existing local instances
    # keep their current names and volumes in the private working checkout.
    launcher=destination/'infra/bestplaces.ps1'
    text=launcher.read_text(encoding='utf-8-sig')
    text=text.replace("else { 'bestplaces' }","else { 'terralystrix' }")
    text=text.replace("-ne 'bestplaces'","-ne 'terralystrix'")
    launcher.write_text(text,encoding='utf-8-sig')
    compose=destination/'compose.yaml'
    text=compose.read_text(encoding='utf-8-sig')
    text=text.replace(':-bestplaces}',':-terralystrix}').replace(':-bestplaces_pgdata}',':-terralystrix_pgdata}')
    compose.write_text(text,encoding='utf-8')
    docs=destination/'docs';docs.mkdir(exist_ok=True)
    (docs/'BROWSER_COLLECTION.md').write_text(
        '# Local browser companion\n\n'
        'Windows: install Python 3.12, uv and Google Chrome. Run '
        '`uv sync --project backend --frozen` before the first application start.\n\n'
        '`start.ps1` starts the companion in the background. For diagnostics, run '
        '`infra/start-local-browser.cmd`; logs are in the ignored `.tools/` directory. '
        'The source journal shows its connection and pending work.\n\n'
        'The companion uses a separate local browser profile, never your personal '
        'Chrome profile. Profiles, cookies, receipts and collected results must not '
        'be committed. Rate limits cause a delay; access challenges are not bypassed.\n',
        encoding='utf-8')
    return destination,len(paths)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--destination',type=Path,required=True)
    args=parser.parse_args()
    target,count=export(Path(__file__).resolve().parents[1],args.destination)
    print(f'Exported {count} source files to {target.name}; no data, local environment or history copied.')
