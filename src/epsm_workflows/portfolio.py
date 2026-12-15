# SPDX-License-Identifier: MIT
"""Buildings × renovation packages × stages, run locally or on Vera.

EPSM's ``evaluate`` owns the calculation: Core applies each package, the engine
simulates every reached state and LCA assesses climate impact and cost. The rows of
one building never depend on another building, so Workflows splits a portfolio
into one prepared case per building. The cases run with ``run_local`` or
``VeraExecutor`` like any other prepared plan: they resume, keep every attempt and
are checked against the frozen inputs. ``read_portfolio_results`` joins the rows
into the same ``epsm.portfolio_results.PortfolioResults`` that ``Portfolio.evaluate`` returns.
"""

from __future__ import annotations

import json
from pathlib import Path

from .execution import PreparedEvaluation, prepare, read_results, run_local

__all__ = [
    "PORTFOLIO_HANDLER",
    "evaluate_case",
    "evaluate_portfolio",
    "package_from_dict",
    "package_to_dict",
    "portfolio_cases",
    "read_portfolio_results",
]

#: Handler that prepared portfolio cases name; pass it to ``prepare``.
PORTFOLIO_HANDLER = "epsm_workflows.portfolio:evaluate_case"

#: Row columns that ``epsm.evaluate`` keeps as tuples; JSON stores them as lists.
_TUPLE_COLUMNS = ("measures", "missing", "not_applicable", "assumptions")

#: ``Portfolio.evaluate`` keywords a prepared case can carry, all JSON values.
_OPTIONS = (
    "engine",
    "period",
    "prices",
    "factors",
    "discount_rate",
    "replacements",
    "currency",
    "design_outdoor_temperature_c",
    "engine_options",
    "assessment",
)


def _measure(step):
    if isinstance(step, tuple):
        return list(step)
    raise TypeError(
        f"Measure {getattr(step, 'measure_id', step)!r} is an authored measure; "
        "prepared portfolio cases carry catalogue IDs only. Add it to a "
        "renovation catalogue and name its ID."
    )


def package_to_dict(package):
    """JSON form of an ``epsm.RenovationPackage`` or ``epsm.StagedPackage``.

    Parameters
    ----------
    package : epsm.RenovationPackage or epsm.StagedPackage
        A package whose measures are catalogue IDs or lists of alternative IDs.

    Returns
    -------
    dict
        ``{"kind": "package", ...}`` or ``{"kind": "staged", ...}``; read it back
        with ``package_from_dict``.

    Raises
    ------
    TypeError
        A measure is an authored ``RenovationMeasure``, which has no JSON form.
    """
    from epsm import RenovationPackage, StagedPackage

    if isinstance(package, StagedPackage):
        return {
            "kind": "staged",
            "name": package.name,
            "stages": [
                {"year": year, "package": package_to_dict(part)}
                for year, part in package.stages
            ],
        }
    if not isinstance(package, RenovationPackage):
        raise TypeError(
            "packages are RenovationPackage or StagedPackage objects, "
            f"not {type(package).__name__}"
        )
    return {
        "kind": "package",
        "name": package.name,
        "measures": [_measure(step) for step in package.measures],
        "description": package.description,
        "package_id": package.package_id,
    }


def package_from_dict(value):
    """Rebuild a package written by ``package_to_dict``."""
    from epsm import RenovationPackage, StagedPackage

    if value.get("kind") == "staged":
        return StagedPackage(
            value["name"],
            [
                (stage["year"], package_from_dict(stage["package"]))
                for stage in value["stages"]
            ],
        )
    if value.get("kind") != "package":
        raise ValueError(f"Unknown package kind: {value.get('kind')!r}")
    return RenovationPackage(
        value["name"],
        [tuple(step) for step in value["measures"]],
        description=value.get("description", ""),
        package_id=value.get("package_id"),
    )


def _engine_options(options):
    """JSON form of engine options; RC settings become their field values."""
    if not options:
        return None
    options = dict(options)
    settings = options.get("settings")
    if settings is not None and not isinstance(settings, dict):
        from dataclasses import asdict, is_dataclass

        if not is_dataclass(settings):
            raise TypeError(
                "engine_options['settings'] must be a settings dataclass or a mapping"
            )
        options["settings"] = {
            "$type": f"{type(settings).__module__}:{type(settings).__qualname__}",
            **asdict(settings),
        }
    return options


def _restore_engine_options(options):
    if not options or not isinstance(options.get("settings"), dict):
        return options
    from importlib import import_module

    settings = dict(options["settings"])
    reference = settings.pop("$type", None)
    if reference is None:
        return options
    module, name = reference.split(":", 1)
    return {**options, "settings": getattr(import_module(module), name)(**settings)}


def portfolio_cases(buildings, packages, *, weather=None, **options):
    """One prepared case per building for ``prepare(..., handler=PORTFOLIO_HANDLER)``.

    Parameters
    ----------
    buildings : epsm.Portfolio or iterable of epsm.Building
        Buildings with unique identifiers. A portfolio brings its own weather
        and the assumptions behind each building.
    packages : sequence of epsm.RenovationPackage or epsm.StagedPackage
        Packages compared for every building, as for ``Portfolio.evaluate``.
    weather : epsm_core.Weather or path, optional
        Annual weather for every building. Required unless ``buildings`` is a
        portfolio. The file is copied into the plan and checked before each run.
    **options
        ``Portfolio.evaluate`` keywords: ``engine``, ``period``, ``prices``,
        ``factors``, ``discount_rate``, ``replacements``, ``currency``,
        ``design_outdoor_temperature_c``, ``engine_options`` and ``assessment``.
        Values must be JSON values, except RC settings in ``engine_options``.

    Returns
    -------
    list of PreparedEvaluation
        Cases named by building identifier, in building order.

    Raises
    ------
    TypeError
        An option is not one of the keywords above, or is not a JSON value.
    ValueError
        Packages or buildings are invalid; checked by ``epsm.evaluate`` rules
        before anything is written.

    Notes
    -----
    ``workers``, ``directory`` and ``renovations`` are not options here: the
    executor decides parallelism, each attempt saves its evaluations under the
    plan's ``artifacts`` folder, and workers load Data's bundled catalogue.
    The design outdoor temperature, when not given, comes from the weather file
    in every case, so it is the same for all buildings.
    """
    from epsm import Portfolio
    from epsm_core import Weather

    unknown = sorted(set(options) - set(_OPTIONS))
    if unknown:
        raise TypeError(f"Unsupported portfolio options: {', '.join(unknown)}")
    if isinstance(buildings, Portfolio):
        portfolio = buildings
        if weather is not None:
            raise ValueError("A portfolio brings its own weather; leave weather out")
    else:
        if weather is None:
            raise ValueError("weather is required for a list of buildings")
        portfolio = Portfolio(buildings, weather=weather)
    weather = portfolio.weather
    if not isinstance(weather, Weather):  # pragma: no cover - Portfolio inspects it
        weather = Weather.from_epw(weather)
    from epsm import RenovationPackage, StagedPackage

    if isinstance(packages, (RenovationPackage, StagedPackage)):
        packages = [packages]
    written = [package_to_dict(package) for package in packages]
    names = [package["name"] for package in written]
    if len(set(names)) != len(names):
        raise ValueError(f"Package names must be unique; got {', '.join(names)}")
    settings = dict(options)
    if "engine_options" in settings:
        settings["engine_options"] = _engine_options(settings["engine_options"])
    try:
        json.dumps(settings, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise TypeError(f"Portfolio options must be JSON values: {error}") from None
    assumptions = portfolio.assumptions
    return [
        PreparedEvaluation(
            payload={
                "building": building.to_dict(),
                "assumptions": list(assumptions.get(building.identifier, ())),
                "packages": written,
                "weather": {
                    "epw": {"$asset": "weather"},
                    "calendar_year": weather.climate.calendar_year,
                },
                "options": settings,
            },
            inputs={"building": building.identifier, "packages": names},
            name=building.identifier,
            files={"weather": str(weather.path)},
        )
        for building in portfolio.buildings
    ]


def evaluate_case(payload):
    """Evaluate one prepared building with every package; the prepared handler.

    Returns
    -------
    dict
        ``{"rows": [...], "settings": {...}}`` of ``epsm.portfolio_results.PortfolioResults``.
    """
    from epsm import Building
    from epsm_core import Weather
    from epsm.evaluate import evaluate

    building = Building.from_dict(payload["building"])
    weather = Weather.from_epw(
        payload["weather"]["epw"], calendar_year=payload["weather"]["calendar_year"]
    )
    options = dict(payload.get("options", {}))
    options["engine_options"] = _restore_engine_options(options.get("engine_options"))
    if "period" in options and isinstance(options["period"], list):
        options["period"] = tuple(options["period"])
    execution = payload.get("_execution")
    directory = (
        Path(execution["directory"])
        / "artifacts"
        / execution["case_id"]
        / execution["attempt_id"]
        if execution
        else None
    )
    results = evaluate(
        [building],
        [package_from_dict(package) for package in payload["packages"]],
        weather=weather,
        directory=directory,
        assumptions={building.identifier: tuple(payload.get("assumptions", ()))},
        **options,
    )
    return {"rows": results.rows, "settings": results.settings}


def read_portfolio_results(directory):
    """Join a finished portfolio plan into one ``epsm.portfolio_results.PortfolioResults``.

    Parameters
    ----------
    directory : str or pathlib.Path
        A plan prepared from ``portfolio_cases`` with ``PORTFOLIO_HANDLER``.

    Returns
    -------
    epsm.portfolio_results.PortfolioResults
        Rows in building order, then baseline, packages and stages, as from
        ``Portfolio.evaluate``.

    Raises
    ------
    ValueError
        A building has no successful result, the plan was prepared for another
        handler, or the cases ran with different settings.
    """
    from epsm.portfolio_results import PortfolioResults

    from .execution import _manifest

    if _manifest(Path(directory))["handler"] != PORTFOLIO_HANDLER:
        raise ValueError(f"{directory} is not a portfolio plan")
    records = read_results(directory)
    settings = [record["result"]["settings"] for record in records]
    if any(value != settings[0] for value in settings[1:]):
        raise ValueError("Portfolio cases ran with different settings")
    rows = [
        {
            **row,
            **{name: tuple(row[name]) for name in _TUPLE_COLUMNS if name in row},
        }
        for record in records
        for row in record["result"]["rows"]
    ]
    return PortfolioResults(rows, settings=settings[0])


def evaluate_portfolio(
    directory,
    buildings,
    packages,
    *,
    weather=None,
    workers=1,
    environment=None,
    **options,
):
    """Prepare, run on this machine and read a portfolio plan in one call.

    Parameters
    ----------
    directory : str or pathlib.Path
        Plan folder. Rerunning with the same inputs resumes the plan; other
        inputs are refused because a prepared plan never changes.
    buildings, packages, weather, **options
        As for ``portfolio_cases``.
    workers : int, optional
        Buildings run at the same time on this machine.
    environment : mapping, optional
        Package revisions or other identity recorded in the plan manifest.

    Returns
    -------
    epsm.portfolio_results.PortfolioResults
        The same rows ``Portfolio.evaluate`` gives for these inputs.

    Raises
    ------
    RuntimeError
        A building's case failed; its attempt record keeps the traceback and
        ``run_local(directory, retry_failed=True)`` tries it again.
    """
    cases = portfolio_cases(buildings, packages, weather=weather, **options)
    prepare(directory, cases, handler=PORTFOLIO_HANDLER, environment=environment)
    summary = run_local(directory, workers=workers)
    if summary.get("failed"):
        raise RuntimeError(
            f"{summary['failed']} building case(s) failed; see {directory}/attempts"
        )
    return read_portfolio_results(directory)
