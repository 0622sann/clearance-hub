import os
import sys

from dotenv import load_dotenv

from app.manifest import ManifestError, SeenManifests, verify_file

load_dotenv()
key = os.environ["IMPORT_HMAC_KEY"]
seen = SeenManifests("try_manifest.db")

for path in sys.argv[1:]:
    try:
        manifest = verify_file(path, key, seen)
    except ManifestError as exc:
        print(f"REJECTED {path}: {type(exc).__name__}: {exc}")
        continue
    print(f"OK {path}: {manifest['record_count']} records, source={manifest['source']}")
    seen.record(manifest)