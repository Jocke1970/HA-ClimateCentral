"""Read-only inventory of legacy ClimateCentral files. Never controls HA."""
from pathlib import Path
import argparse
import json

DOMAINS = ('climatecentral_scheduler', 'climatecentral_history', 'climatecentral_performance')
PATTERNS = (
    'packages/lyfco_12k_duo/*',
    '.storage/climatecentral_scheduler.*.json',
    '.storage/climatecentral_history.milestones',
    'www/lyfco_12k_duo/climatecentral-card.js',
    '.storage/core.restore_state',
    '.storage/core.entity_registry',
)


def inventory(config):
    root = Path(config).resolve(strict=True)
    if not root.is_dir():
        raise ValueError('Expected a HA configuration directory')
    legacy = [d for d in DOMAINS if (root / 'custom_components' / d / 'manifest.json').is_file()]
    new_present = (root / 'custom_components/climatecentral/manifest.json').is_file()
    entries, warnings = [], []
    for path in sorted({p for pattern in PATTERNS for p in root.glob(pattern)}):
        relative = path.relative_to(root).as_posix()
        if not path.resolve().is_relative_to(root) or path.is_symlink():
            warnings.append(relative + ': skipped symlink')
            continue
        if not path.is_file():
            continue
        entries.append({'path': relative, 'bytes': path.stat().st_size})
        if relative.startswith('.storage/climatecentral_'):
            try:
                value = json.loads(path.read_text(encoding='utf-8'))
                if not isinstance(value, dict) or value.get('version') != 1 or not isinstance(value.get('data'), dict):
                    raise ValueError('unsupported storage structure')
            except (OSError, ValueError):
                warnings.append(relative + ': unreadable or unsupported storage')
    if legacy and new_present:
        warnings.append('Legacy and new component files coexist; verify only one scheduler is active before migration.')
    return {'legacy_components': legacy, 'new_component_present': new_present,
            'files': entries, 'warnings': warnings}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config', type=Path, help='Home Assistant configuration directory')
    args = parser.parse_args()
    result = inventory(args.config)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return int(bool(result['warnings']))


if __name__ == '__main__':
    raise SystemExit(main())
