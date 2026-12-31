"""Export FastAPI OpenAPI 3.1 contract to packages/contracts/openapi.json."""

from pathlib import Path
import json
import sys

api_dir = Path(__file__).resolve().parent.parent / "services" / "api"
sys.path.insert(0, str(api_dir))

from app.main import app  # noqa: E402

out_path = Path(__file__).resolve().parent.parent / "packages" / "contracts" / "openapi.json"
out_path.parent.mkdir(parents=True, exist_ok=True)
out_path.write_text(json.dumps(app.openapi(), indent=2), encoding="utf-8")
print(f"Exported OpenAPI schema to {out_path}")
