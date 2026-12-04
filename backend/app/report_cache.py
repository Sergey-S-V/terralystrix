"""Report caches must describe current scope and actual source epochs."""
from .automatic_sources import fresh


def catalogue_fresh(dataset, project_revision):
    manifest = dataset.manifest or {}
    return (manifest.get('project_revision') == project_revision
            and fresh(manifest, 1) and fresh(manifest, 2, epoch=True))


def geometry_fresh(cached, point):
    return (cached.get('lon') == point.lon and cached.get('lat') == point.lat
            and fresh(cached, 1)
            and fresh(cached.get('manifest', {}), 2, epoch=True))


def property_refresh_needed(feeds, sources):
    # One healthy provider must not conceal an expired alternative.
    return any(not any(row.get('source') == source and fresh(row, 1)
                       for row in feeds) for source in sources)
