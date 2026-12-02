"""Draw a C4 design run as an interactive HTML diagram of its containers, components and links.

INTENT: Give the human one page to read the finished architecture: every container with its
    components, the people and external systems around them, each component's calls, and each
    cross-container call labelled with the interface it goes through, with a ? on every
    container, component and outside party that opens its description.
OWNS: The diagram's content (`architecture.html`): which edges exist, their labels, and the
    description texts. The page's look and behaviour live in `references/diagram_template.html`.
INPUTS: A run folder whose model passes `c4_model.check_model(run, "components")`.
OUTPUTS: `diagram(run)` returns the page as a string; `write(run)` writes `architecture.html`.
INVARIANTS: Deterministic: the same model files give the same page. Every edge comes from a
    relation, an implemented interface, or an interface a person or external system consumes;
    nothing is inferred. Model text reaches the page only escaped or JSON-encoded.
EXCLUDES: Model checks and phase gates (c4_model.py); any network access or LLM call.
SOURCE_OF_TRUTH: the skill's SKILL.md (Ending) and references/schema.md.
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

import c4_model as m

TEMPLATE = Path(__file__).resolve().parent.parent / "references" / "diagram_template.html"
COLOURS = 6  # container colours --k0 .. --k5 defined in the template
SHORT = 70  # characters of technology text shown on a card
BRIEF_SECTIONS = ("goals", "constraints", "choices")
PLACEHOLDER = re.compile(r"\{\{[A-Z]+\}\}")


def esc(text) -> str:
    return html.escape(str(text), quote=True)


def short(text: str, limit: int = SHORT) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def as_script(data) -> str:
    """JSON safe to embed in a script element."""
    return json.dumps(data).replace("</", "<\\/")


class Diagram:
    """The model of one run, read once, and the page parts built from it."""

    def __init__(self, run: Path):
        _, model = m.check_model(run, "components")
        self.brief = m.load(run / "brief.json")
        context = m.load(run / "model" / "context.json")
        self.containers = model.containers
        self.interfaces = model.interfaces
        self.components = sorted(model.components.values(), key=lambda c: c["_file"])
        self.outside = {x["id"]: {**x, "_kind": "Person"} for x in context.get("actors", [])}
        self.outside.update(
            {
                x["id"]: {**x, "_kind": "External system"}
                for x in context.get("external_systems", [])
            }
        )
        self.brief_text = {
            e["id"]: e["text"] for s in BRIEF_SECTIONS for e in self.brief.get(s, [])
        }
        self.implementers: dict[str, list[str]] = {}
        for comp in self.components:
            for iid in comp.get("implements", []) or []:
                self.implementers.setdefault(iid, []).append(comp["id"])
        self.edges = self._edges()
        self.calls: dict[str, list[str]] = {}
        for _, src, dst in self.edges:
            targets = self.calls.setdefault(src, [])
            if dst not in targets:
                targets.append(dst)
        self.colour = {cid: f"--k{i % COLOURS}" for i, cid in enumerate(self.containers)}

    # ---- edges: [label, from, to]; label is the interface for a cross-container call

    def _ends(self, iid: str) -> list[str]:
        return self.implementers.get(iid) or [self.interfaces[iid]["provider"]]

    def _edges(self) -> list[list[str]]:
        edges: list[list[str]] = []
        for comp in self.components:
            for rel in comp.get("relations", []) or []:
                target = rel.get("to")
                if target in self.interfaces:
                    edges += [[target, comp["id"], end] for end in self._ends(target)]
                else:
                    edges.append(["", comp["id"], target])
        for iid, iface in self.interfaces.items():
            for consumer in iface.get("consumers", []):
                if consumer in self.outside:
                    edges += [[iid, consumer, end] for end in self._ends(iid)]
        unique: list[list[str]] = []
        for edge in edges:
            if edge[1] != edge[2] and edge not in unique:
                unique.append(edge)
        return unique

    # ---- description texts behind each ?

    def _serves(self, item: dict) -> str:
        return "; ".join(f"{s}: {self.brief_text.get(s, '')}" for s in item.get("serves", []))

    def _outside_help(self, x: dict) -> dict:
        parts = [["Description", x.get("description", "")]]
        parts += [
            [f"Provides {i['id']} ({i['kind']})", i["description"]]
            for i in self.interfaces.values()
            if i["provider"] == x["id"]
        ]
        return {"title": x.get("name", x["id"]), "kind": x["_kind"], "parts": parts}

    def _container_help(self, cid: str, c: dict) -> dict:
        parts = [["Responsibility", c["responsibility"]], ["Technology", c["technology"]]]
        if c.get("data_owned"):
            parts.append(["Data it owns", "; ".join(c["data_owned"])])
        parts.append(["Serves", self._serves(c)])
        for i in self.interfaces.values():
            if i["provider"] == cid:
                to = ", ".join(i["consumers"])
                parts.append([f"Provides {i['id']} ({i['kind']}) to {to}", i["description"]])
        parts += [
            [f"Uses {i['id']} ({i['kind']}) from {i['provider']}", ""]
            for i in self.interfaces.values()
            if cid in i.get("consumers", [])
        ]
        return {"title": c["name"], "kind": "Container", "parts": parts}

    def _component_help(self, comp: dict) -> dict:
        parts = [
            ["Responsibility", comp["responsibility"]],
            ["Technology", comp["technology"]],
            ["Serves", self._serves(comp)],
        ]
        if comp.get("implements"):
            parts.append(["Implements", ", ".join(comp["implements"])])
        relations = [
            f"{r.get('kind')} {r.get('to')}: {r.get('description', '')}"
            for r in comp.get("relations", []) or []
        ]
        if relations:
            parts.append(["Relations", "\n".join(relations)])
        owner = self.containers[comp["container"]]["name"]
        return {"title": comp["name"], "kind": f"Component of {owner}", "parts": parts}

    def help_texts(self) -> dict:
        texts = {x["id"]: self._outside_help(x) for x in self.outside.values()}
        texts.update(
            {f"container:{cid}": self._container_help(cid, c) for cid, c in self.containers.items()}
        )
        texts.update({comp["id"]: self._component_help(comp) for comp in self.components})
        return texts

    # ---- markup

    @staticmethod
    def _qm(uid: str, label: str) -> str:
        return (
            f'<button class="qm" type="button" data-u="{esc(uid)}" '
            f'aria-label="What does {esc(label)} do?" title="What does this do?">?</button>'
        )

    def _card(self, uid: str, title: str, sub: str, colour: str, extra: str = "") -> str:
        calls = self.calls.get(uid, [])
        calls_line = f'<p class="adj"><b>Calls:</b> {esc(", ".join(calls))}</p>' if calls else ""
        return (
            f'<div class="unit" id="{esc(uid)}" data-adj="{esc(" ".join(calls))}" '
            f'style="--c:var({colour})">{self._qm(uid, title)}<span class="id">{esc(uid)}</span>'
            f'<h3>{esc(title)}</h3><p class="tech">{esc(short(sub))}</p>{extra}{calls_line}</div>'
        )

    def _component_card(self, comp: dict) -> str:
        extra = ""
        if comp.get("implements"):
            extra += f'<p class="impl"><b>Implements:</b> {esc(", ".join(comp["implements"]))}</p>'
        extra += f'<p class="serves"><b>Serves:</b> {esc(", ".join(comp.get("serves", [])))}</p>'
        colour = self.colour[comp["container"]]
        return self._card(comp["id"], comp["name"], comp["technology"], colour, extra)

    def _container_section(self, cid: str, c: dict) -> str:
        colour = self.colour[cid]
        cards = "".join(self._component_card(x) for x in self.components if x["container"] == cid)
        provides = [i["id"] for i in self.interfaces.values() if i["provider"] == cid]
        provided = f" · provides {esc(', '.join(provides))}" if provides else ""
        return (
            f'<section class="comp" style="--c:var({colour})"><div class="head">'
            f'<h2>{esc(c["name"])} <span class="cid">{esc(cid)}</span></h2>'
            f"{self._qm('container:' + cid, c['name'])}"
            f'<p class="ctech">{esc(short(c["technology"], 110))}{provided}</p></div>'
            f'<div class="grid">{cards}</div></section>'
        )

    def sections(self) -> str:
        outside = "".join(
            self._card(x["id"], x.get("name", x["id"]), x["_kind"], "--ext")
            for x in self.outside.values()
        )
        head = '<section class="comp"><div class="head"><h2>People and external systems</h2></div>'
        parts = [f'{head}<div class="grid">{outside}</div></section>'] if outside else []
        parts += [self._container_section(cid, c) for cid, c in self.containers.items()]
        return "".join(parts)

    def legend(self) -> str:
        keys = [
            f'<span><i style="background:var({self.colour[cid]})"></i>{esc(c["name"])}</span>'
            for cid, c in self.containers.items()
        ]
        keys.append('<span><i style="background:var(--ext)"></i>Person or external system</span>')
        return "".join(keys)

    def page(self) -> str:
        system = self.brief["system"]
        title = f"{system['name']} — C4 containers and components"
        summary = (
            f"{len(self.containers)} containers and {len(self.components)} components, "
            "designed and audited by the designing-c4-architecture skill."
        )
        values = {
            "{{TITLE}}": esc(title),
            "{{DESCRIPTION}}": esc(system["description"]),
            "{{SUMMARY}}": esc(summary),
            "{{BRIEF}}": "".join(
                f"<li><b>{esc(k)}</b> {esc(v)}</li>" for k, v in self.brief_text.items()
            ),
            "{{LEGEND}}": self.legend(),
            "{{SECTIONS}}": self.sections(),
            "{{EDGES}}": as_script(self.edges),
            "{{HELP}}": as_script(self.help_texts()),
        }
        # One pass, so model text that happens to contain a placeholder is never expanded.
        return PLACEHOLDER.sub(
            lambda hit: values[hit.group(0)], TEMPLATE.read_text(encoding="utf-8")
        )


def diagram(run: Path) -> str:
    return Diagram(run).page()


def write(run: Path) -> Path:
    target = run / "architecture.html"
    target.write_text(diagram(run), encoding="utf-8")
    return target
