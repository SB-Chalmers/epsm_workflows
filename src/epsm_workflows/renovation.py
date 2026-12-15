"""Bounded exploration of physical renovation trees with two explicit objectives.

Every edge applies an EPSM renovation package (or a resolved measure bundle) to
its parent's building. Data defines the measures, EPSM composes packages and
Core applies them; this module only chooses which paths to try. Intermediate
states remain candidates; dominated prefixes are never pruned. Scientific
energy and carbon calculations belong to the supplied EPSM evaluator.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

from ._events import event
from ._inspection import inspection
from .io import atomic_json, exclusive_lock, read_json
from .records import digest, json_value

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RenovationNode:
    """One physical state reached by one ordered intervention path."""

    id: str
    parent_id: str | None
    depth: int
    action_ids: tuple[str, ...]
    bundle: tuple[dict, ...]
    building: dict
    evaluation: dict
    energy_kwh: float | None
    carbon_kgco2e: float | None
    feasible: bool
    reasons: tuple[str, ...] = ()
    not_applicable: tuple[str, ...] = ()

    def __repr__(self):
        return inspection(
            type(self).__name__,
            id=self.id,
            depth=self.depth,
            actions=len(self.action_ids),
            feasible=self.feasible,
        )

    __str__ = __repr__

    def summary(self):
        """Return loaded identities and objectives without expanding saved inputs."""
        return {
            "id": self.id,
            "parent_id": self.parent_id,
            "depth": self.depth,
            "action_ids": self.action_ids,
            "evaluation_id": self.evaluation_id,
            "energy_id": self.energy_id,
            "lca_id": self.lca_id,
            "energy_kwh": self.energy_kwh,
            "carbon_kgco2e": self.carbon_kgco2e,
            "feasible": self.feasible,
            "reasons": self.reasons,
            "not_applicable": self.not_applicable,
        }

    @property
    def evaluation_id(self):
        return self.evaluation.get("id")

    @property
    def energy_id(self):
        return self.evaluation.get("energy_id")

    @property
    def lca_id(self):
        return self.evaluation.get("lca_id")

    @classmethod
    def from_dict(cls, value):
        data = dict(value)
        for key in ("action_ids", "bundle", "reasons", "not_applicable"):
            data[key] = tuple(data.get(key, ()))
        return cls(**data)


@dataclass(frozen=True)
class RenovationTree:
    """All evaluated nodes, rejected transitions and feasible Pareto alternatives."""

    id: str
    nodes: tuple[RenovationNode, ...]
    rejected: tuple[dict, ...] = ()
    exhausted_budget: bool = False

    def __repr__(self):
        return inspection(
            type(self).__name__,
            "try .table() or .plot()",
            id=self.id,
            nodes=len(self.nodes),
            rejected=len(self.rejected),
            exhausted_budget=self.exhausted_budget,
        )

    __str__ = __repr__

    def _rows(self):
        best = {node.id for node in self.pareto}
        return [
            {
                "node_id": node.id,
                "parent_id": node.parent_id,
                "depth": node.depth,
                "actions": "; ".join(node.action_ids),
                "energy_kwh": node.energy_kwh,
                "carbon_kgco2e": node.carbon_kgco2e,
                "feasible": node.feasible,
                "pareto": node.id in best,
                "reasons": "; ".join(node.reasons),
                "provenance_id": node.evaluation_id,
            }
            for node in self.nodes
        ]

    def table(self):
        """Return the feasible Pareto states as a short, rounded table.

        Returns
        -------
        pandas.DataFrame
            One row per state on the Pareto front, lowest energy first:
            ``actions``, ``depth``, ``energy_kwh`` and ``carbon_kgco2e``.
            ``to_dataframe()`` has every evaluated state. Needs pandas.
        """
        frame = self.to_dataframe()
        frame = frame[frame["pareto"]].sort_values("energy_kwh")
        frame = frame[["actions", "depth", "energy_kwh", "carbon_kgco2e"]]
        return frame.round({"energy_kwh": 0, "carbon_kgco2e": 0}).reset_index(drop=True)

    def to_dataframe(self):
        """Return every evaluated state, unrounded, one row per state.

        Returns
        -------
        pandas.DataFrame
            ``node_id``, ``parent_id``, ``depth``, ``actions``, ``energy_kwh``
            (delivered energy per year), ``carbon_kgco2e``, ``feasible``,
            ``pareto``, ``reasons`` (why a state is not feasible) and
            ``provenance_id`` (the evaluation behind the row). A missing
            objective is empty, never zero. Needs pandas.
        """
        try:
            import pandas
        except ImportError as error:
            raise ImportError("Tables need pandas: pip install pandas") from error
        columns = [
            "node_id",
            "parent_id",
            "depth",
            "actions",
            "energy_kwh",
            "carbon_kgco2e",
            "feasible",
            "pareto",
            "reasons",
            "provenance_id",
        ]
        frame = pandas.DataFrame(self._rows(), columns=columns)
        for name in ("energy_kwh", "carbon_kgco2e"):
            frame[name] = frame[name].astype(float)
        return frame

    def plot(self, kind="pareto", *, ax=None):
        """Draw energy against carbon for every feasible state.

        Parameters
        ----------
        kind : {'pareto'}, optional
            The only plot: feasible states as points, the Pareto front joined
            by a line.
        ax : matplotlib.axes.Axes, optional
            Draw into this axis instead of a new figure.

        Returns
        -------
        matplotlib.figure.Figure
            The figure; nothing is shown or saved. States without both
            objectives are left out. Needs Matplotlib.
        """
        if kind != "pareto":
            raise ValueError(f"kind is 'pareto'; got {kind!r}")
        try:
            from matplotlib.figure import Figure
        except ImportError as error:
            raise ImportError("plot() needs Matplotlib: pip install matplotlib") from error
        if ax is None:
            figure = Figure(figsize=(5.0, 3.6))
            ax = figure.subplots()
        else:
            figure = ax.figure
        feasible = [node for node in self.nodes if node.feasible]
        front = sorted(self.pareto, key=lambda node: node.energy_kwh)
        ax.scatter(
            [node.energy_kwh for node in feasible],
            [node.carbon_kgco2e for node in feasible],
            color="#9aa5b1",
            label="Feasible states",
        )
        ax.plot(
            [node.energy_kwh for node in front],
            [node.carbon_kgco2e for node in front],
            color="#4c78a8",
            marker="o",
            label="Pareto front",
        )
        ax.set_xlabel("Delivered energy, kWh per year")
        ax.set_ylabel("Climate impact, kg CO2e")
        ax.legend()
        figure.tight_layout()
        return figure

    def export(self, path, *, overwrite=False):
        """Write every evaluated state to a file; the extension chooses the format.

        Parameters
        ----------
        path : str or pathlib.Path
            ``.csv`` and ``.xlsx`` write the ``to_dataframe()`` table (Excel
            needs openpyxl). ``.json`` writes ``to_dict()``. The folder must
            exist.
        overwrite : bool, optional
            Replace an existing file. False by default: an existing file is
            refused and left unchanged.

        Returns
        -------
        pathlib.Path
            The file written.
        """
        path = Path(path)
        suffix = path.suffix.lower()
        if not path.parent.is_dir():
            raise FileNotFoundError(f"Folder does not exist: {path.parent}")
        if suffix not in {".csv", ".xlsx", ".json"}:
            raise ValueError(f"Cannot export to {path.suffix!r}; use .csv, .xlsx or .json")
        if path.exists() and not overwrite:
            raise FileExistsError(f"{path} exists; pass overwrite=True to replace it")
        if suffix == ".json":
            atomic_json(path, json_value(self.to_dict()))
        elif suffix == ".csv":
            self.to_dataframe().to_csv(path, index=False)
        else:
            self.to_dataframe().to_excel(path, index=False)
        return path

    def summary(self):
        """Report loaded counts; Pareto calculation remains an explicit operation."""
        return {
            "id": self.id,
            "nodes": len(self.nodes),
            "rejected": len(self.rejected),
            "feasible": sum(node.feasible for node in self.nodes),
            "max_depth": max((node.depth for node in self.nodes), default=0),
            "exhausted_budget": self.exhausted_budget,
        }

    @property
    def pareto(self):
        feasible = [node for node in self.nodes if node.feasible]
        return tuple(
            node
            for node in feasible
            if not any(
                other.energy_kwh <= node.energy_kwh
                and other.carbon_kgco2e <= node.carbon_kgco2e
                and (
                    other.energy_kwh < node.energy_kwh
                    or other.carbon_kgco2e < node.carbon_kgco2e
                )
                for other in feasible
                if other.id != node.id
            )
        )

    def children(self, node):
        identifier = node.id if isinstance(node, RenovationNode) else node
        return tuple(child for child in self.nodes if child.parent_id == identifier)

    def to_dict(self):
        from dataclasses import asdict

        return asdict(self)


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _assessment(evaluation, constraints):
    data = json_value(evaluation)
    energy, carbon = data.get("energy") or {}, data.get("lca") or {}
    energy_object = getattr(evaluation, "energy", energy)
    carbon_object = getattr(evaluation, "lca", carbon)

    def field(value, name, default=None):
        return (
            value.get(name, default)
            if isinstance(value, dict)
            else getattr(value, name, default)
        )

    e = _number(field(energy_object, "annual_delivered_energy_kwh"))
    c = _number(field(carbon_object, "total_gwp_kgco2e"))
    reasons = []
    if e is None:
        reasons.append("missing annual delivered energy objective")
    elif e < 0:
        reasons.append("annual delivered energy cannot be negative")
    if c is None:
        reasons.append("missing life-cycle carbon objective")
    if (
        field(evaluation, "complete") is False
        or field(energy_object, "complete") is False
        or field(carbon_object, "complete") is False
        or field(energy_object, "requirements")
        or field(carbon_object, "requirements")
        or field(carbon_object, "status", "complete") != "complete"
        or field(energy_object, "diagnostics", {}).get("accepted") is False
    ):
        reasons.append("incomplete evaluation")
    for index, constraint in enumerate(constraints):
        verdict = constraint(evaluation)
        if verdict is not True:
            reasons.append(
                str(verdict)
                if isinstance(verdict, str)
                else f"constraint {index} failed"
            )
    return data, e, c, tuple(reasons)


@dataclass(frozen=True)
class _Edge:
    """One atomic transition: its saved definition and how its owner applies it."""

    definition: object
    measure_ids: tuple[str, ...]
    apply: object


def _edges(catalogue, packages, bundles, max_bundle_size, design_outdoor_temperature_c=None):
    """Turn packages, catalogue combinations or resolved bundles into edges.

    Catalogue candidates are composed by EPSM (``RenovationPackage.apply``) and
    applied by Core; resolved measures go straight to ``Building.renovate``.
    """
    if packages is not None and bundles is not None:
        raise ValueError("Supply packages or bundles, not both")
    if bundles is not None:
        bundles = tuple(tuple(bundle) for bundle in bundles)
        if any(not bundle for bundle in bundles):
            raise ValueError("Renovation bundles cannot be empty")
        edges = []
        for bundle in bundles:
            ids = tuple(m.measure_id for m in bundle)
            if len(set(ids)) != len(ids):
                raise ValueError("A bundle cannot contain the same measure twice")
            edges.append(_Edge(
                json_value(bundle), ids,
                lambda building, bundle=bundle, ids=ids: (building.renovate(*bundle), ids, ()),
            ))
        return tuple(edges)
    if catalogue is None:
        raise ValueError("Supply a renovation catalogue with packages, or resolved measure bundles")
    if packages is None:
        from epsm import RenovationPackage

        candidates = tuple(c.candidate_id for c in catalogue if c.kind.standalone)
        packages = [
            RenovationPackage(" + ".join(ids), ids)
            for size in range(1, min(max_bundle_size, len(candidates)) + 1)
            for ids in combinations(candidates, size)
        ]
    edges = []
    for package in packages:
        package.check(catalogue)

        def apply(building, package=package):
            result = package.apply(
                building, renovations=catalogue,
                design_outdoor_temperature_c=design_outdoor_temperature_c,
            )
            if result.building is None:
                raise ValueError("; ".join(result.not_applicable) or f"{package.name}: nothing applies")
            return result.building, result.applied, result.not_applicable

        edges.append(_Edge(
            {"package": package.name, "measures": list(package.measure_ids)},
            tuple(package.measure_ids), apply,
        ))
    if not edges:
        raise ValueError("Renovation search needs at least one package")
    return tuple(edges)


def optimise_renovations(
    building,
    catalogue=None,
    *,
    packages=None,
    bundles=None,
    max_depth=1,
    budget=100,
    max_bundle_size=1,
    allow_repeated=False,
    evaluator=None,
    evaluator_id=None,
    engine="energyplus",
    weather=None,
    assessment=None,
    cache=None,
    constraints=(),
    constraint_id=None,
    directory=None,
    evaluation_options=None,
    design_outdoor_temperature_c=None,
):
    """Explore a renovation tree in deterministic breadth-first order.

    Parameters
    ----------
    building
        EPSM Building exposing ``to_dict``, ``from_dict`` and ``renovate(*measures)``.
    catalogue
        ``epsm_data.RenovationCatalogue``. Without ``packages`` or ``bundles``, every
        combination of its standalone candidates up to ``max_bundle_size`` becomes an
        ``epsm.RenovationPackage``.
    packages
        Iterable of ``epsm.RenovationPackage``. Each package is one atomic edge,
        applied by EPSM with ``catalogue``: EPSM resolves the candidates for the
        parent building, adds companion measures and skips what does not fit.
    bundles
        Iterable of resolved measure tuples, each one edge applied with
        ``Building.renovate``. Use packages for catalogue candidates.
    design_outdoor_temperature_c : float, optional
        Site design outdoor temperature (DVUT) in degrees Celsius, passed to
        package application; heat-pump measures are not applicable without it.
    max_depth, budget : int
        Maximum successive bundles and total evaluated nodes, including baseline.
        Increasing either value resumes an existing directory without repeating
        completed evaluations. Rejected transitions do not consume evaluation budget.
    evaluator
        Optional callable(building) returning an EPSM evaluation. Persistent runs
        require evaluator_id so changing evaluator semantics cannot reuse old results.
    constraints
        Callables returning True, False or a failure explanation. They control
        feasibility, not expansion. Persistent runs require constraint_id.
    directory
        Optional checkpoint directory. A single writer owns a tree. Energy/LCA
        caching remains in the EPSM evaluator and uses independent identities.

    Returns
    -------
    RenovationTree
        Evaluated intermediate states and feasible nondominated alternatives.
    """
    if isinstance(max_depth, bool) or not isinstance(max_depth, int) or max_depth < 0:
        raise ValueError("max_depth must be a nonnegative integer")
    if isinstance(budget, bool) or not isinstance(budget, int) or budget < 1:
        raise ValueError("budget must include at least the baseline evaluation")
    if not isinstance(max_bundle_size, int) or max_bundle_size < 1:
        raise ValueError("max_bundle_size must be positive")
    if directory is not None and evaluator is not None and not evaluator_id:
        raise ValueError("Persistent custom evaluators require evaluator_id")
    if directory is not None and constraints and not constraint_id:
        raise ValueError("Persistent constraints require constraint_id")
    edges = _edges(catalogue, packages, bundles, max_bundle_size, design_outdoor_temperature_c)
    definitions = [edge.definition for edge in edges]
    if len({digest(definition) for definition in definitions}) != len(edges):
        raise ValueError("Duplicate renovation bundle")
    options = dict(evaluation_options or {})
    output_root = options.pop(
        "directory", Path(directory) / "artifacts" if directory else None
    )
    if evaluator is None:
        from epsm.cache import EvaluationCache
        from epsm.provenance import evaluation_identity
        from epsm_core import Weather

        # Search owns an independent working baseline; caller edits and results
        # remain separate from branch execution.
        building = building.copy()
        if assessment is not None:
            from copy import deepcopy

            building.assessment = deepcopy(assessment)
        if cache is None:
            cache = EvaluationCache(Path(directory) / "cache" if directory else None)
        # Capture file content even when the caller supplied only a path. The
        # evaluator then uses this same inspected Weather for every candidate.
        weather = weather if isinstance(weather, Weather) else Weather.from_epw(weather)
        evaluation_config = evaluation_identity(
            engine=engine, weather=weather, **options
        )
    else:
        evaluation_config = {"evaluator_id": evaluator_id}
    config = {
        "schema": 2,
        "baseline": json_value(building),
        "bundles": definitions,
        "allow_repeated": allow_repeated,
        "evaluation": evaluation_config,
        "constraint_id": constraint_id,
    }
    if design_outdoor_temperature_c is not None:
        config["design_outdoor_temperature_c"] = design_outdoor_temperature_c
    identity = digest(config)
    event(
        logger,
        "study.search.started",
        "Started renovation tree exploration",
        context={"study_id": identity},
        details={"budget": budget, "max_depth": max_depth},
    )
    if evaluator is None:

        def evaluator(candidate):
            run_options = dict(options)
            if output_root is not None:
                run_options["directory"] = Path(output_root) / digest(
                    json_value(candidate)
                )
            return candidate.simulate(
                engine=engine, weather=weather, cache=cache, **run_options
            )

    def explore():
        checkpoint = Path(directory) / "tree.json" if directory is not None else None
        nodes, rejected = [], []
        if checkpoint and checkpoint.exists():
            stored = read_json(checkpoint)
            checksum = stored.pop("checksum", None)
            if checksum != digest(stored):
                raise ValueError(
                    "Search checkpoint content has changed or is incomplete"
                )
            if stored["id"] != identity:
                raise ValueError("Search configuration differs from the stored tree")
            nodes = [RenovationNode.from_dict(n) for n in stored["nodes"]]
            rejected = stored["rejected"]
        known = {node.id: node for node in nodes}
        rejected_ids = {entry["id"] for entry in rejected}
        live = {}

        def save():
            if checkpoint:
                stored = {
                    "id": identity,
                    "configuration": config,
                    "nodes": nodes,
                    "rejected": rejected,
                }
                atomic_json(checkpoint, {**stored, "checksum": digest(stored)})

        def evaluate(candidate, identifier, parent, definition, applied, skipped=()):
            failed = False
            try:
                evaluation = evaluator(candidate)
                data, energy, carbon, reasons = _assessment(evaluation, constraints)
            except Exception as error:
                # Keep failure evidence and expand physically valid states; one
                # unsupported state need not make all descendants unsupported.
                data = {
                    "id": None,
                    "failure": type(error).__name__,
                    "message": str(error),
                }
                energy = carbon = None
                reasons = (f"evaluation failed: {error}",)
                failed = True
                event(
                    logger,
                    "study.evaluation.failed",
                    "Renovation candidate evaluation failed",
                    context={"study_id": identity, "case_id": identifier},
                    details={"error_type": type(error).__name__},
                    level=logging.ERROR,
                    exc_info=True,
                )
            node = RenovationNode(
                identifier,
                parent.id if parent else None,
                parent.depth + 1 if parent else 0,
                (parent.action_ids if parent else ()) + tuple(applied),
                tuple(definition) if isinstance(definition, list) else (definition,),
                json_value(candidate),
                data,
                energy,
                carbon,
                not reasons,
                reasons,
                tuple(skipped),
            )
            nodes.append(node)
            known[identifier] = node
            live[identifier] = candidate
            save()
            if not failed:
                event(
                    logger,
                    "study.evaluation.completed",
                    "Evaluated a renovation candidate",
                    context={"study_id": identity, "case_id": identifier},
                    details={
                        "feasible": node.feasible,
                        "depth": node.depth,
                        "unresolved_findings": len(node.reasons),
                    },
                )
            return node

        root_id = digest({"search": identity, "root": config["baseline"]})
        if not nodes:
            evaluate(building, root_id, None, [], ())
        live[root_id] = building
        cursor = 0
        exhausted = False
        while cursor < len(nodes):
            parent = nodes[cursor]
            cursor += 1
            if parent.depth >= max_depth:
                continue
            if parent.id not in live:
                live[parent.id] = type(building).from_dict(parent.building)
            for edge, definition in zip(edges, definitions):
                if not allow_repeated and any(
                    measure_id in parent.action_ids for measure_id in edge.measure_ids
                ):
                    continue
                identifier = digest({"parent": parent.id, "bundle": definition})
                if identifier in known or identifier in rejected_ids:
                    continue
                if len(nodes) >= budget:
                    exhausted = True
                    break
                try:
                    candidate, applied, skipped = edge.apply(live[parent.id])
                except (ValueError, TypeError, KeyError) as error:
                    rejected.append(
                        {
                            "id": identifier,
                            "parent_id": parent.id,
                            "bundle": definition,
                            "reason": str(error),
                        }
                    )
                    rejected_ids.add(identifier)
                    save()
                    continue
                evaluate(candidate, identifier, parent, definition, applied, skipped)
            if exhausted:
                break
        tree = RenovationTree(identity, tuple(nodes), tuple(rejected), exhausted)
        event(
            logger,
            "study.search.completed",
            "Finished renovation tree exploration",
            context={"study_id": identity},
            details={
                "nodes": len(nodes),
                "rejected": len(rejected),
                "exhausted_budget": exhausted,
            },
        )
        return tree

    if directory is None:
        return explore()
    with exclusive_lock(Path(directory) / ".tree.lock"):
        return explore()
