"""Build a shareable archive of the service, model artifacts, and documentation."""

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from backend.paths import ROOT


RELEASE_FILES = (
    'README.md', 'serve.py', 'start.command', 'share.command', 'package_release.py',
    'dataset/calendar/calendar_daily_2024_2026.csv',
    'modeling/common.py', 'modeling/stock_features.py', 'modeling/requirements.lock.txt',
    'modeling/build_demand_profiles.py', 'modeling/build_live_ground_truth.py',
    'modeling/required_stock_model.py', 'modeling/evaluate_rebalance.py',
    'modeling/build_event_adjustment_evidence.py', 'modeling/evaluate_event_retrieval.py',
    'modeling/event_retrieval_cases.json', 'modeling/event_retrieval_test_cases.json',
    'modeling/runs/improvement_v2/RESULTS.md',
    'rag/daejeon_events_hanwha_2026_2027_rag.json',
    'rag/daejeon_events_hanwha_2026_yearend_simulated_rag.json',
    'rag/event_adjustment_evidence.json',
)
RELEASE_DIRECTORIES = (
    'backend', 'frontend', 'scripts', 'docs', 'tests', 'deploy', 'modeling/demand_profiles',
)


def build_release(target):
    files = {ROOT / name for name in RELEASE_FILES}
    for folder in RELEASE_DIRECTORIES:
        files.update(path for path in (ROOT / folder).rglob('*') if path.is_file())
    for horizon in (30, 60):
        files.add(ROOT / f'modeling/runs/improvement_v2/stock/y_stock{horizon}/selected.joblib')
        files.add(ROOT / f'modeling/runs/improvement_v2/shortage/new_shortage_{horizon}m/selected.joblib')
    experiment = ROOT / 'modeling/runs/required_stock_v1'
    files.update(path for path in experiment.iterdir() if path.is_file() and path.suffix in {'.json', '.md', '.csv'})
    files.update(experiment.glob('h*/selected.joblib'))

    target.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(target, 'w', ZIP_DEFLATED) as archive:
        for path in sorted(files):
            relative = path.relative_to(ROOT)
            if (any(part.startswith('.') for part in relative.parts)
                    or '__pycache__' in relative.parts or path.suffix == '.pyc'):
                continue
            if ('apikey' in relative.name.lower() or path.suffix == '.rtf' or path.is_symlink()):
                raise ValueError(f'Unexpected release file: {relative}')
            archive.write(path, Path('tashu-control-center') / relative)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'deliverables/tashu-control-center-v0.8.zip')
    target = parser.parse_args().output
    build_release(target)
    print(target)


if __name__ == '__main__':
    main()
