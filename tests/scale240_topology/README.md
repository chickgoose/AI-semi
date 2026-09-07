# Scale-240 topology planner tests

The standard-library unit suite checks the deterministic 240x180 hierarchy
manifest at both the default eight-input merge bound and the explicitly
selected twelve-input bound. It exhaustively checks the 43,200-pixel tiling,
all 5,400 leaf lanes, stage padding, stream conservation, unique merge-node
ancestry, raw queue-state arithmetic, validator failure behavior, and
byte-deterministic API/CLI output.

Run from the repository root:

```sh
python3 -m unittest discover -s tests/scale240_topology -p 'test_*.py' -v
```

These checks establish structural connectivity and raw state-bit accounting.
They are not RTL simulation, synthesis, placement/routing, timing, power, or
frequency evidence.
