"""Generate a fresh tool manifest using system PATH (or a scoped base manifest)."""
from __future__ import annotations
import argparse
from pathlib import Path
from .tooling import resolve_tools, tool_receipt, write_json_exclusive

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    tools=resolve_tools(args.base)
    write_json_exclusive(args.output, {
        'schema':'worldmap_tool_availability_v1',
        'simulator':{'compiler':str(tools['iverilog'].executable),
                     'runtime':str(tools['vvp'].executable),
                     'required_compile_prefix_args':list(tools['iverilog'].prefix_args),
                     'required_runtime_prefix_args':list(tools['vvp'].prefix_args)},
        'generic_synthesis':{'executable':str(tools['yosys'].executable),
                             'required_environment':dict(tools['yosys'].environment)},
        'probes':{name:tool_receipt(tool) for name,tool in tools.items()}})

if __name__=='__main__':
    main()
