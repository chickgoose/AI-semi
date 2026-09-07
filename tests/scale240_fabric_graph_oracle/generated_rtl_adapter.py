#!/usr/bin/env python3
"""Strict adapter from the generated scale240 SV subset to oracle graph v1.

This module parses connectivity from the text emitted by
``generate_scale240_full_fabric.py``.  It is deliberately *not* a general
SystemVerilog parser or an HDL elaborator: unsupported syntax is rejected
instead of guessed.  The resulting integer bit tokens represent aliases
proved by the parsed continuous assignments.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, Sequence

from .oracle import SCHEMA


LEAF_COUNT = 2_700
PIXEL_COUNT = 43_200
TAG_WIDTH = 32
TILE_ID_WIDTH = 12
PAYLOAD_WIDTH = TILE_ID_WIDTH + (4 * TAG_WIDTH) + 10
LANES = 2
ALLOWED_FANINS = (8, 12)

_DECIMAL = r"(?:0|[1-9][0-9]*)"
_INSTANCE_STARTS = (
    "scale240_hybrid_overflow_leaf_4x4 #(",
    "scale240_merge2 #(",
)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _put_unique(table: dict, key: object, value: object, description: str) -> None:
    _require(key not in table, f"duplicate {description}: {key}")
    table[key] = value


def _split_top_level(text: str) -> list[str]:
    """Split a generated named-binding or concatenation list, fail closed."""

    result: list[str] = []
    start = 0
    stack: list[str] = []
    matching = {")": "(", "]": "[", "}": "{"}
    for index, char in enumerate(text):
        if char in "([{":
            stack.append(char)
        elif char in ")]}":
            _require(bool(stack) and stack[-1] == matching[char], "unbalanced delimiter")
            stack.pop()
        elif char == "," and not stack:
            item = text[start:index].strip()
            _require(bool(item), "empty comma-separated item")
            result.append(item)
            start = index + 1
        elif char in "\"'\\`":
            raise ValueError("unsupported character in structural expression")
    _require(not stack, "unbalanced delimiter")
    item = text[start:].strip()
    _require(bool(item), "empty comma-separated item")
    result.append(item)
    return result


def _named_bindings(text: str, description: str) -> dict[str, str]:
    bindings: dict[str, str] = {}
    for item in _split_top_level(text):
        match = re.fullmatch(r"\.([A-Za-z_][A-Za-z0-9_]*)\(([^()]*)\)", item)
        _require(match is not None, f"malformed {description} binding: {item!r}")
        assert match is not None
        name, expression = match.groups()
        _put_unique(bindings, name, expression.strip(), f"{description} binding")
    return bindings


@dataclass(frozen=True, slots=True)
class _Instance:
    module: str
    name: str
    parameters: Mapping[str, str]
    ports: Mapping[str, str]


def _parse_instance(block: str) -> _Instance:
    flat = " ".join(line.strip() for line in block.splitlines())
    match = re.fullmatch(
        r"(scale240_hybrid_overflow_leaf_4x4|scale240_merge2)\s+#\(\s*"
        r"(.*?)\s*\)\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(\s*(.*?)\s*\);",
        flat,
    )
    _require(match is not None, "malformed primitive instance block")
    assert match is not None
    module, parameter_text, name, port_text = match.groups()
    return _Instance(
        module=module,
        name=name,
        parameters=_named_bindings(parameter_text, f"{name} parameter"),
        ports=_named_bindings(port_text, f"{name} port"),
    )


def _topology(fanin: int) -> list[int]:
    _require(fanin in ALLOWED_FANINS, "MERGE_FANIN must be 8 or 12")
    children_per_node = fanin // LANES
    counts: list[int] = []
    source_count = LEAF_COUNT
    while source_count > 1:
        source_count = (source_count + children_per_node - 1) // children_per_node
        counts.append(source_count)
    return counts


def _expected_skeleton(fanin: int, node_counts: list[int]) -> list[str]:
    lines = [
        "`default_nettype none",
        "module scale240_full_fabric_240x180 #(",
        "parameter integer TAG_W = 32,",
        "parameter integer OV_DEPTH = 4,",
        "parameter integer TILE_ID_W = 12",
        ") (",
        "input  logic                                      clk_i,",
        "input  logic                                      rst_i,",
        "input  logic [43199:0]                               arrival_i,",
        "input  logic [43199:0]                               polarity_i,",
        "input  logic [TAG_W-1:0]                          occurrence_tag_i,",
        "output logic [43199:0]                               accepted_o,",
        "output logic [43199:0]                               overrun_o,",
        "output logic                                      idle_o,",
        "output logic [1:0]                                out_valid_o,",
        "input  logic [1:0]                                out_ready_i,",
        "output logic [1:0][(TILE_ID_W+(4*TAG_W)+10)-1:0]  out_payload_o",
        ");",
        "localparam integer PACKET_WIDTH = TILE_ID_W + (4*TAG_W) + 10;",
        "localparam integer LEAF_COUNT = 2700;",
        f"localparam integer MERGE_FANIN = {fanin};",
        "logic [LEAF_COUNT-1:0][15:0] leaf_arrival;",
        "logic [LEAF_COUNT-1:0][15:0] leaf_polarity;",
        "logic [LEAF_COUNT-1:0][15:0] leaf_accepted;",
        "logic [LEAF_COUNT-1:0][15:0] leaf_overrun;",
        "logic [LEAF_COUNT-1:0]       leaf_idle;",
        "logic [LEAF_COUNT-1:0][1:0] leaf_lane_valid;",
        "logic [LEAF_COUNT-1:0][1:0] leaf_lane_ready;",
        "logic [LEAF_COUNT-1:0][1:0][TILE_ID_W-1:0] leaf_lane_tile_id;",
        "logic [LEAF_COUNT-1:0][1:0][1:0] leaf_lane_row;",
        "logic [LEAF_COUNT-1:0][1:0][3:0] leaf_lane_col_mask;",
        "logic [LEAF_COUNT-1:0][1:0][3:0] leaf_lane_polarity_mask;",
        "logic [LEAF_COUNT-1:0][1:0][(4*TAG_W)-1:0] leaf_lane_tags;",
        "logic [LEAF_COUNT-1:0][1:0][PACKET_WIDTH-1:0] leaf_lane_payload;",
    ]
    for level, node_count in enumerate(node_counts):
        top = node_count - 1
        lines.extend(
            [
                f"logic [{top}:0][MERGE_FANIN-1:0] level_{level}_in_valid;",
                f"logic [{top}:0][MERGE_FANIN-1:0] level_{level}_in_ready;",
                f"logic [{top}:0][MERGE_FANIN-1:0][PACKET_WIDTH-1:0] level_{level}_in_payload;",
                f"logic [{top}:0][1:0] level_{level}_valid;",
                f"logic [{top}:0][1:0] level_{level}_ready;",
                f"logic [{top}:0][1:0][PACKET_WIDTH-1:0] level_{level}_payload;",
            ]
        )
    lines.extend(
        [
            "`ifndef SYNTHESIS",
            "initial begin",
            "if (TAG_W < 1)",
            '$fatal(1, "scale240_full_fabric_240x180 requires TAG_W >= 1");',
            "if (OV_DEPTH < 1)",
            '$fatal(1, "scale240_full_fabric_240x180 requires OV_DEPTH >= 1");',
            "if (TILE_ID_W < 12)",
            '$fatal(1, "scale240_full_fabric_240x180 requires TILE_ID_W >= 12");',
            "end",
            "always_ff @(posedge clk_i) begin",
            "if (!rst_i) begin",
            "assert ((accepted_o & overrun_o) == {43200{1'b0}})",
            'else $fatal(1, "full fabric accepted/overrun overlap");',
            "assert ((accepted_o | overrun_o) == arrival_i)",
            'else $fatal(1, "full fabric outcomes do not partition arrivals");',
            "end",
            "end",
            "`endif",
            "endmodule",
            "`default_nettype wire",
        ]
    )
    return lines


def _scan_source(source: str, fanin: int, node_counts: list[int]) -> tuple[list[str], list[_Instance]]:
    _require(isinstance(source, str), "source must be text")
    _require(source.endswith("\n"), "generated source must end with a newline")
    _require("\x00" not in source and "\r" not in source, "unsupported source encoding")
    _require("/*" not in source and "*/" not in source, "block comments are unsupported")
    lines = source.splitlines()
    assignments: list[str] = []
    instances: list[_Instance] = []
    skeleton: list[str] = []
    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        if not stripped or stripped.startswith("//"):
            index += 1
            continue
        if stripped.startswith("assign "):
            statement_lines = [stripped]
            while ";" not in statement_lines[-1]:
                index += 1
                _require(index < len(lines), "unterminated continuous assignment")
                continuation = lines[index].strip()
                _require(not continuation.startswith("//"), "comment inside assignment")
                statement_lines.append(continuation)
            statement = " ".join(statement_lines)
            _require(statement.count(";") == 1 and statement.endswith(";"), "junk after assignment")
            assignments.append(statement)
            index += 1
            continue
        if stripped in _INSTANCE_STARTS:
            block_lines = [lines[index]]
            index += 1
            while index < len(lines) and lines[index].strip() != ");":
                _require(lines[index].strip() not in _INSTANCE_STARTS, "nested primitive instance")
                block_lines.append(lines[index])
                index += 1
            _require(index < len(lines), "unterminated primitive instance")
            block_lines.append(lines[index])
            instances.append(_parse_instance("\n".join(block_lines)))
            index += 1
            continue
        skeleton.append(stripped)
        index += 1

    expected = _expected_skeleton(fanin, node_counts)
    _require(skeleton == expected, "unsupported, missing, reordered, or malformed generated SV text")
    return assignments, instances


def _concat_indices(expression: str, signal: str) -> list[int]:
    _require(expression.startswith("{") and expression.endswith("}"), "expected concatenation")
    result: list[int] = []
    pattern = re.compile(rf"{re.escape(signal)}\[({_DECIMAL})\]")
    for item in _split_top_level(expression[1:-1]):
        match = pattern.fullmatch(item)
        _require(match is not None, f"malformed {signal} concatenation term")
        assert match is not None
        result.append(int(match.group(1)))
    return result


def _leaf_ports(tile_id: int) -> dict[str, str]:
    ports = {
        "clk_i": "clk_i",
        "rst_i": "rst_i",
        "arrival_i": f"leaf_arrival[{tile_id}]",
        "polarity_i": f"leaf_polarity[{tile_id}]",
        "occurrence_tag_i": "occurrence_tag_i",
        "accepted_o": f"leaf_accepted[{tile_id}]",
        "primary_accept_o": "",
        "overflow_accept_o": "",
        "overrun_o": f"leaf_overrun[{tile_id}]",
        "idle_o": f"leaf_idle[{tile_id}]",
        "primary_level_o": "",
        "overflow_level_o": "",
        "overflow_pending_sources_o": "",
        "drop_seen_o": "",
        "accepted_count_o": "",
        "retired_count_o": "",
        "drop_count_o": "",
    }
    fields = {
        "valid": "valid",
        "ready": "ready",
        "tile_id": "tile_id",
        "row": "row",
        "col_mask": "col_mask",
        "polarity_mask": "polarity_mask",
        "tags": "tags",
    }
    for lane in range(LANES):
        for port_field, net_field in fields.items():
            direction = "i" if port_field == "ready" else "o"
            ports[f"lane{lane}_{port_field}_{direction}"] = (
                f"leaf_lane_{net_field}[{tile_id}][{lane}]"
            )
    return ports


def _merge_ports(level: int, node: int) -> dict[str, str]:
    prefix = f"level_{level}"
    return {
        "clk_i": "clk_i",
        "rst_i": "rst_i",
        "in_valid_i": f"{prefix}_in_valid[{node}]",
        "in_ready_o": f"{prefix}_in_ready[{node}]",
        "in_payload_i": f"{prefix}_in_payload[{node}]",
        "out_valid_o": f"{prefix}_valid[{node}]",
        "out_ready_i": f"{prefix}_ready[{node}]",
        "out_payload_o": f"{prefix}_payload[{node}]",
    }


class _TokenTable:
    def __init__(self) -> None:
        self._next = 1
        self._signals: dict[tuple[object, ...], list[int]] = {}

    def signal(self, key: tuple[object, ...], width: int) -> list[int]:
        if key not in self._signals:
            self._signals[key] = list(range(self._next, self._next + width))
            self._next += width
        bits = self._signals[key]
        _require(len(bits) == width, f"inconsistent width for symbolic net {key}")
        return list(bits)


def _signal(direction: str, bits: Iterable[int | str]) -> dict[str, object]:
    return {"direction": direction, "bits": list(bits)}


def _endpoint(
    index_name: str,
    index: int,
    valid: list[int] | list[str],
    payload: list[int] | list[str],
    ready: list[int],
    *,
    producer: bool,
) -> dict[str, object]:
    return {
        index_name: index,
        "valid": _signal("output" if producer else "input", valid),
        "payload": _signal("output" if producer else "input", payload),
        "ready": _signal("input" if producer else "output", ready),
    }


def parse_generated_fabric_rtl(source_text: str) -> dict[str, object]:
    """Parse current generated full-fabric SV into the graph-oracle schema.

    Only the generator's default TAG_W=32/TILE_ID_W=12 source form and the
    explicitly selected fan-in 8 or 12 are accepted.  Parameter overrides
    require real elaboration and are outside this source-text adapter's scope.
    """

    _require(isinstance(source_text, str), "source must be text")
    fanin_match = re.search(
        rf"(?m)^\s*localparam integer MERGE_FANIN = ({_DECIMAL});\s*$", source_text
    )
    _require(fanin_match is not None, "missing literal MERGE_FANIN")
    assert fanin_match is not None
    fanin = int(fanin_match.group(1))
    node_counts = _topology(fanin)
    assignments, instances = _scan_source(source_text, fanin, node_counts)

    leaves: dict[int, _Instance] = {}
    merges: dict[tuple[int, int], _Instance] = {}
    for instance in instances:
        if instance.module == "scale240_hybrid_overflow_leaf_4x4":
            match = re.fullmatch(r"u_leaf_([0-9]{4})", instance.name)
            _require(match is not None, f"malformed leaf instance name {instance.name}")
            assert match is not None
            tile_id = int(match.group(1))
            _require(
                instance.parameters
                == {
                    "TAG_W": "TAG_W",
                    "OV_DEPTH": "OV_DEPTH",
                    "TILE_ID_W": "TILE_ID_W",
                    "TILE_ID": str(tile_id),
                    "STAT_W": "32",
                    "ENABLE_STATS": "0",
                },
                f"{instance.name} parameter bindings differ from contract",
            )
            _require(instance.ports == _leaf_ports(tile_id), f"{instance.name} port bindings differ from contract")
            _put_unique(leaves, tile_id, instance, "leaf tile ID")
        else:
            match = re.fullmatch(r"u_merge_l([0-9]+)_n([0-9]{4})", instance.name)
            _require(match is not None, f"malformed merge instance name {instance.name}")
            assert match is not None
            level, node = (int(value) for value in match.groups())
            _require(
                instance.parameters
                == {"INPUT_COUNT": "MERGE_FANIN", "PAYLOAD_WIDTH": "PACKET_WIDTH"},
                f"{instance.name} parameter bindings differ from contract",
            )
            _require(instance.ports == _merge_ports(level, node), f"{instance.name} port bindings differ from contract")
            _put_unique(merges, (level, node), instance, "merge coordinate")

    _require(set(leaves) == set(range(LEAF_COUNT)), "leaf instances are not exact 0..2699")
    expected_merges = {
        (level, node)
        for level, count in enumerate(node_counts)
        for node in range(count)
    }
    _require(set(merges) == expected_merges, "merge instances differ from declared topology")

    pixels: dict[int, list[int]] = {}
    polarity_pixels: dict[int, list[int]] = {}
    accepted_pixels: dict[int, list[int]] = {}
    overrun_pixels: dict[int, list[int]] = {}
    payload_concats: set[tuple[int, int]] = set()
    valid_inputs: dict[tuple[int, int, int], tuple[str, int, int] | None] = {}
    payload_inputs: dict[tuple[int, int, int], tuple[str, int, int] | None] = {}
    ready_inputs: dict[tuple[int, int, int], tuple[str, int, int]] = {}
    roots: dict[str, int] = {}
    seen_lhs: set[str] = set()

    scatter_re = re.compile(rf"leaf_(arrival|polarity)\[({_DECIMAL})\]")
    gather_re = re.compile(r"\{.*\}")
    payload_lhs_re = re.compile(rf"leaf_lane_payload\[({_DECIMAL})\]\[({_DECIMAL})\]")
    input_lhs_re = re.compile(rf"level_({_DECIMAL})_in_(valid|payload)\[({_DECIMAL})\]\[({_DECIMAL})\]")
    source_re = re.compile(rf"(leaf_lane|level_({_DECIMAL}))_(valid|payload)\[({_DECIMAL})\]\[({_DECIMAL})\]")
    ready_lhs_re = re.compile(rf"(leaf_lane|level_({_DECIMAL}))_ready\[({_DECIMAL})\]\[({_DECIMAL})\]")
    ready_rhs_re = re.compile(rf"level_({_DECIMAL})_in_ready\[({_DECIMAL})\]\[({_DECIMAL})\]")

    for statement in assignments:
        match = re.fullmatch(r"assign\s+(.+?)\s*=\s*(.+);", statement)
        _require(match is not None, "malformed continuous assignment")
        assert match is not None
        lhs, rhs = match.groups()
        _require(lhs not in seen_lhs, f"multiply assigned structural LHS: {lhs}")
        seen_lhs.add(lhs)

        scatter = scatter_re.fullmatch(lhs)
        if scatter is not None:
            kind, tile_text = scatter.groups()
            tile = int(tile_text)
            values = list(reversed(_concat_indices(rhs, f"{kind}_i")))
            _require(len(values) == 16, f"leaf {tile} {kind} width is not 16")
            target = pixels if kind == "arrival" else polarity_pixels
            _put_unique(target, tile, values, f"leaf {kind} mapping")
            continue

        if gather_re.fullmatch(lhs):
            accepted = re.fullmatch(rf"leaf_(accepted|overrun)\[({_DECIMAL})\]", rhs)
            _require(accepted is not None, "unsupported concatenation assignment")
            assert accepted is not None
            kind, tile_text = accepted.groups()
            tile = int(tile_text)
            values = list(reversed(_concat_indices(lhs, f"{kind}_o")))
            _require(len(values) == 16, f"leaf {tile} {kind} width is not 16")
            target = accepted_pixels if kind == "accepted" else overrun_pixels
            _put_unique(target, tile, values, f"leaf {kind} mapping")
            continue

        payload_lhs = payload_lhs_re.fullmatch(lhs)
        if payload_lhs is not None:
            tile, lane = (int(value) for value in payload_lhs.groups())
            expected_terms = [
                f"leaf_lane_tags[{tile}][{lane}]",
                f"leaf_lane_tile_id[{tile}][{lane}]",
                f"leaf_lane_row[{tile}][{lane}]",
                f"leaf_lane_col_mask[{tile}][{lane}]",
                f"leaf_lane_polarity_mask[{tile}][{lane}]",
            ]
            _require(rhs.startswith("{") and rhs.endswith("}"), "leaf payload must be a concatenation")
            _require(_split_top_level(rhs[1:-1]) == expected_terms, f"leaf {tile} lane {lane} payload order mismatch")
            _require((tile, lane) not in payload_concats, "duplicate leaf payload assignment")
            payload_concats.add((tile, lane))
            continue

        input_lhs = input_lhs_re.fullmatch(lhs)
        if input_lhs is not None:
            level_text, signal_kind, node_text, port_text = input_lhs.groups()
            destination = (int(level_text), int(node_text), int(port_text))
            if signal_kind == "valid" and rhs == "1'b0":
                _put_unique(valid_inputs, destination, None, "merge valid destination")
                continue
            if signal_kind == "payload" and rhs == "{PACKET_WIDTH{1'b0}}":
                _put_unique(payload_inputs, destination, None, "merge payload destination")
                continue
            source = source_re.fullmatch(rhs)
            _require(source is not None, f"unsupported merge {signal_kind} source expression")
            assert source is not None
            prefix, source_level_text, source_kind, source_index_text, lane_text = source.groups()
            _require(source_kind == signal_kind, "valid/payload kind mismatch")
            source_name = "leaf" if prefix == "leaf_lane" else f"level_{int(source_level_text)}"
            value = (source_name, int(source_index_text), int(lane_text))
            target = valid_inputs if signal_kind == "valid" else payload_inputs
            _put_unique(target, destination, value, f"merge {signal_kind} destination")
            continue

        ready_lhs = ready_lhs_re.fullmatch(lhs)
        if ready_lhs is not None:
            prefix, source_level_text, source_index_text, lane_text = ready_lhs.groups()
            destination_match = ready_rhs_re.fullmatch(rhs)
            _require(destination_match is not None, "ready assignment must point from parent to child")
            assert destination_match is not None
            destination = tuple(int(value) for value in destination_match.groups())
            source_name = "leaf" if prefix == "leaf_lane" else f"level_{int(source_level_text)}"
            value = (source_name, int(source_index_text), int(lane_text))
            _put_unique(ready_inputs, destination, value, "merge ready destination")
            continue

        root_valid = re.fullmatch(rf"level_({_DECIMAL})_valid\[0\]", rhs)
        if lhs == "out_valid_o" and root_valid is not None:
            _put_unique(roots, "valid", int(root_valid.group(1)), "root valid")
            continue
        root_ready = re.fullmatch(rf"level_({_DECIMAL})_ready\[0\]", lhs)
        if rhs == "out_ready_i" and root_ready is not None:
            _put_unique(roots, "ready", int(root_ready.group(1)), "root ready")
            continue
        root_payload = re.fullmatch(rf"level_({_DECIMAL})_payload\[0\]", rhs)
        if lhs == "out_payload_o" and root_payload is not None:
            _put_unique(roots, "payload", int(root_payload.group(1)), "root payload")
            continue
        if lhs == "idle_o":
            expected_idle = " && ".join(
                ["(&leaf_idle)"] + [f"!(|level_{level}_valid)" for level in range(len(node_counts))]
            )
            _require(rhs == expected_idle, "idle reduction does not cover every merge level")
            _put_unique(roots, "idle", len(node_counts) - 1, "idle assignment")
            continue
        raise ValueError(f"unsupported continuous assignment: {statement}")

    expected_tiles = set(range(LEAF_COUNT))
    for mapping_name, mapping in (
        ("arrival", pixels),
        ("polarity", polarity_pixels),
        ("accepted", accepted_pixels),
        ("overrun", overrun_pixels),
    ):
        _require(set(mapping) == expected_tiles, f"{mapping_name} mappings are incomplete")
    for tile in range(LEAF_COUNT):
        _require(
            pixels[tile] == polarity_pixels[tile] == accepted_pixels[tile] == overrun_pixels[tile],
            f"leaf {tile} scatter/gather mappings disagree",
        )
    _require(
        sorted(pixel for tile_pixels in pixels.values() for pixel in tile_pixels)
        == list(range(PIXEL_COUNT)),
        "parsed pixel mapping is not a 43,200-pixel bijection",
    )
    _require(
        payload_concats == {(tile, lane) for tile in range(LEAF_COUNT) for lane in range(LANES)},
        "leaf payload concatenations are incomplete",
    )

    all_destinations = {
        (level, node, port)
        for level, count in enumerate(node_counts)
        for node in range(count)
        for port in range(fanin)
    }
    _require(set(valid_inputs) == all_destinations, "merge valid destinations are incomplete")
    _require(set(payload_inputs) == all_destinations, "merge payload destinations are incomplete")
    for destination in sorted(all_destinations):
        level, node, port = destination
        valid_source = valid_inputs[destination]
        payload_source = payload_inputs[destination]
        _require(valid_source == payload_source, f"valid/payload source mismatch at {destination}")
        children_per_node = fanin // LANES
        source_index = node * children_per_node + port // LANES
        source_count = LEAF_COUNT if level == 0 else node_counts[level - 1]
        if source_index >= source_count:
            _require(valid_source is None, f"padding port {destination} is active")
            _require(destination not in ready_inputs, f"padding port {destination} has a ready alias")
        else:
            expected_source = (
                "leaf" if level == 0 else f"level_{level - 1}",
                source_index,
                port % LANES,
            )
            _require(valid_source == expected_source, f"wrong source at merge port {destination}")
            _require(ready_inputs.get(destination) == expected_source, f"wrong ready direction/source at {destination}")
    _require(set(ready_inputs).issubset(all_destinations), "ready alias targets unknown merge port")

    root_level = len(node_counts) - 1
    _require(
        roots == {"valid": root_level, "ready": root_level, "payload": root_level, "idle": root_level},
        "root aliases are missing, duplicated, or disagree",
    )

    tokens = _TokenTable()

    def producer_bits(source: tuple[str, int, int]) -> tuple[list[int], list[int], list[int]]:
        prefix, source_index, lane = source
        key = (prefix, source_index, lane)
        return (
            tokens.signal(key + ("valid",), 1),
            tokens.signal(key + ("payload",), PAYLOAD_WIDTH),
            tokens.signal(key + ("ready",), 1),
        )

    graph_leaves: list[dict[str, object]] = []
    for tile in range(LEAF_COUNT):
        output_lanes = []
        for lane in range(LANES):
            valid, payload, ready = producer_bits(("leaf", tile, lane))
            output_lanes.append(_endpoint("lane", lane, valid, payload, ready, producer=True))
        graph_leaves.append(
            {
                "instance_id": leaves[tile].name,
                "kind": "leaf",
                "module": leaves[tile].module,
                "leaf_id": tile,
                "tile_id": tile,
                "tile_x": tile % 60,
                "tile_y": tile // 60,
                "pixel_ids": pixels[tile],
                "output_lanes": output_lanes,
            }
        )

    graph_merges: list[dict[str, object]] = []
    for level, node in sorted(merges):
        input_ports = []
        for port in range(fanin):
            destination = (level, node, port)
            source = valid_inputs[destination]
            if source is None:
                valid: list[str] = ["0"]
                payload: list[str] = ["0"] * PAYLOAD_WIDTH
                ready = tokens.signal(("padding_ready", level, node, port), 1)
            else:
                valid, payload, ready = producer_bits(source)
            input_ports.append(_endpoint("port", port, valid, payload, ready, producer=False))
        output_lanes = []
        for lane in range(LANES):
            valid, payload, ready = producer_bits((f"level_{level}", node, lane))
            output_lanes.append(_endpoint("lane", lane, valid, payload, ready, producer=True))
        graph_merges.append(
            {
                "instance_id": merges[(level, node)].name,
                "kind": "merge",
                "module": "scale240_merge2",
                "parameters": {"INPUT_COUNT": fanin, "PAYLOAD_WIDTH": PAYLOAD_WIDTH},
                "input_ports": input_ports,
                "output_lanes": output_lanes,
            }
        )

    root_inputs = []
    for lane in range(LANES):
        valid, payload, ready = producer_bits((f"level_{root_level}", 0, lane))
        root_inputs.append(_endpoint("lane", lane, valid, payload, ready, producer=False))

    return {
        "schema": SCHEMA,
        "provenance": {
            "kind": "GENERATED_SYSTEMVERILOG_STATIC_CONNECTIVITY_PARSE",
            "actual_sv_elaboration": False,
            "normalization_contract": "PARSED_GENERATED_RTL_INSTANCE_PORT_AND_ASSIGN_BIT_TOKENS",
            "source_sha256": hashlib.sha256(source_text.encode("utf-8")).hexdigest(),
            "limitations": [
                "KNOWN_GENERATOR_SUBSET_ONLY",
                "DEFAULT_PARAMETER_VALUES_ONLY",
                "NOT_HDL_COMPILER_ELABORATION",
                "CONNECTIVITY_ONLY_NOT_SIMULATION_SYNTHESIS_OR_PPA",
            ],
        },
        "parameters": {
            "selected_input_bound": fanin,
            "payload_width": PAYLOAD_WIDTH,
            "lanes_per_producer": LANES,
        },
        "geometry": {
            "sensor_width": 240,
            "sensor_height": 180,
            "pixels": PIXEL_COUNT,
            "leaf_width": 4,
            "leaf_height": 4,
            "leaf_columns": 60,
            "leaf_rows": 45,
            "leaves": LEAF_COUNT,
            "pixels_per_leaf": 16,
            "lanes_per_leaf": LANES,
            "leaf_lane_streams": LEAF_COUNT * LANES,
        },
        "leaves": graph_leaves,
        "merges": graph_merges,
        "root_boundaries": [
            {
                "instance_id": "scale240_full_fabric_240x180/root_boundary",
                "kind": "root_boundary",
                "input_lanes": root_inputs,
            }
        ],
    }


def canonical_graph_json(graph: Mapping[str, object]) -> str:
    """Return the deterministic machine-readable adapter representation."""

    return json.dumps(graph, indent=2, sort_keys=True, separators=(",", ": ")) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sv", type=Path, required=True, help="generated full-fabric SV")
    parser.add_argument("--output", type=Path, help="graph JSON path; stdout if omitted")
    args = parser.parse_args(argv)
    graph = parse_generated_fabric_rtl(args.sv.read_text(encoding="utf-8"))
    encoded = canonical_graph_json(graph)
    if args.output is None:
        print(encoded, end="")
    else:
        args.output.write_text(encoded, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
