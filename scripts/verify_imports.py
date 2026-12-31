"""Verify installed Python library versions, imports, and basic functional smoke tests."""

from __future__ import annotations

import importlib
import importlib.metadata
import json
import sys
from typing import Callable


def _smoke_fastapi() -> str:
    import fastapi

    app = fastapi.FastAPI()
    return f"FastAPI({app.title}) ok"


def _smoke_pint() -> str:
    import pint

    ureg = pint.UnitRegistry()
    val = (6.0 * ureg.meter).to("mm").magnitude
    assert abs(val - 6000.0) < 1e-9
    return "6 m == 6000 mm"


def _smoke_ifcopenshell() -> str:
    import ifcopenshell

    model = ifcopenshell.file(schema="IFC4")
    p = model.create_entity("IfcProject", GlobalId=ifcopenshell.guid.new(), Name="SmokeTest")
    return f"IFC4 file created ({p.is_a()})"


def _smoke_shapely() -> str:
    from shapely.geometry import Polygon

    poly = Polygon([(0, 0), (10, 0), (10, 5), (0, 5)])
    assert poly.is_valid and abs(poly.area - 50.0) < 1e-9
    return f"polygon area={poly.area}"


def _smoke_pyproj() -> str:
    from pyproj import Transformer

    tf = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
    x, y = tf.transform(0.0, 0.0)
    assert abs(x) < 1e-6 and abs(y) < 1e-6
    return "EPSG:4326->3857 transform ok"


def _smoke_geopandas() -> str:
    import geopandas as gpd
    from shapely.geometry import Point

    gdf = gpd.GeoDataFrame({"name": ["site"]}, geometry=[Point(0, 0)], crs="EPSG:4326")
    assert len(gdf) == 1
    return f"GeoDataFrame rows={len(gdf)}"


def _smoke_numpy() -> str:
    import numpy as np

    arr = np.array([1.0, 2.0, 3.0])
    assert arr.sum() == 6.0
    return f"sum={arr.sum()}"


def _smoke_scipy() -> str:
    import numpy as np
    from scipy.linalg import solve

    x = solve(np.array([[2.0, 0.0], [0.0, 4.0]]), np.array([4.0, 8.0]))
    assert np.allclose(x, [2.0, 2.0])
    return "linear solve ok"


def _smoke_pandas() -> str:
    import pandas as pd

    df = pd.DataFrame({"qty": [2.0, 3.0], "rate": [10.0, 5.0]})
    total = float((df["qty"] * df["rate"]).sum())
    assert total == 35.0
    return f"BOQ sum={total}"


def _smoke_networkx() -> str:
    import networkx as nx

    g = nx.DiGraph([("A", "B"), ("B", "C")])
    assert nx.is_directed_acyclic_graph(g)
    return "DAG check ok"


def _smoke_ortools() -> str:
    from ortools.sat.python import cp_model

    model = cp_model.CpModel()
    x = model.NewIntVar(0, 10, "x")
    model.Add(x >= 3)
    solver = cp_model.CpSolver()
    status = solver.Solve(model)
    assert status == cp_model.OPTIMAL and solver.Value(x) >= 3
    return f"CP-SAT ok (x={solver.Value(x)})"


def _smoke_openpyxl() -> str:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = "CivilAI"
    assert ws["A1"].value == "CivilAI"
    return "Workbook ok"


def _smoke_reportlab() -> str:
    import io

    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 720, "CivilAI smoke test")
    c.save()
    assert buf.tell() > 0
    return f"PDF bytes={buf.tell()}"


def _smoke_psycopg() -> str:
    import psycopg

    return f"psycopg module loaded ({psycopg.__version__})"


def _smoke_argon2() -> str:
    from argon2 import PasswordHasher

    ph = PasswordHasher()
    h = ph.hash("smoke-test-only")
    assert ph.verify(h, "smoke-test-only")
    return "Argon2 hash/verify ok"


def _smoke_jwt() -> str:
    import jwt

    tok = jwt.encode({"sub": "smoke"}, "dev-only-smoke-secret-32-bytes-min!", algorithm="HS256")
    decoded = jwt.decode(tok, "dev-only-smoke-secret-32-bytes-min!", algorithms=["HS256"])
    assert decoded["sub"] == "smoke"
    return "JWT encode/decode ok"


CHECKS: list[tuple[str, str, str, Callable[[], str] | None]] = [
    ("fastapi", "fastapi", "core", _smoke_fastapi),
    ("uvicorn", "uvicorn", "core", None),
    ("pydantic", "pydantic", "core", None),
    ("pydantic-settings", "pydantic_settings", "core", None),
    ("sqlalchemy", "sqlalchemy", "core", None),
    ("alembic", "alembic", "core", None),
    ("psycopg", "psycopg", "core", _smoke_psycopg),
    ("python-multipart", "python_multipart", "core", None),
    ("pyjwt", "jwt", "core", _smoke_jwt),
    ("argon2-cffi", "argon2", "core", _smoke_argon2),
    ("pint", "pint", "core", _smoke_pint),
    ("email-validator", "email_validator", "core", None),
    ("ifcopenshell", "ifcopenshell", "bim", _smoke_ifcopenshell),
    ("geoalchemy2", "geoalchemy2", "gis", None),
    ("shapely", "shapely", "gis", _smoke_shapely),
    ("pyproj", "pyproj", "gis", _smoke_pyproj),
    ("geopandas", "geopandas", "gis", _smoke_geopandas),
    ("numpy", "numpy", "engineering", _smoke_numpy),
    ("scipy", "scipy", "engineering", _smoke_scipy),
    ("pandas", "pandas", "engineering", _smoke_pandas),
    ("networkx", "networkx", "scheduling", _smoke_networkx),
    ("ortools", "ortools", "scheduling", _smoke_ortools),
    ("openpyxl", "openpyxl", "reporting", _smoke_openpyxl),
    ("jinja2", "jinja2", "reporting", None),
    ("reportlab", "reportlab", "reporting", _smoke_reportlab),
    ("pytest", "pytest", "dev", None),
    ("httpx", "httpx", "dev", None),
    ("ruff", "ruff", "dev", None),
    ("openseespy", "openseespy.opensees", "structural-fea (Py3.12 only)", None),
]


def main() -> None:
    results = []
    for dist_name, mod_name, group, smoke in CHECKS:
        row = {"name": dist_name, "group": group, "version": None, "installed": False, "test": "SKIPPED"}
        try:
            row["version"] = importlib.metadata.version(dist_name)
            row["installed"] = True
        except importlib.metadata.PackageNotFoundError:
            row["test"] = "NOT_INSTALLED"
            results.append(row)
            continue

        try:
            importlib.import_module(mod_name)
            if smoke is not None:
                row["test"] = f"PASS: {smoke()}"
            else:
                row["test"] = "PASS: import ok"
        except Exception as exc:  # noqa: BLE001
            row["test"] = f"FAIL: {type(exc).__name__}: {exc}"
        results.append(row)

    print(json.dumps({"python": sys.version, "results": results}, indent=2))


if __name__ == "__main__":
    main()
