# Factory MuJoCo validation

- layout: `{'step_height': 0.15, 'n_steps': 5, 'step_width': 0.3, 'platform_height': 0.75, 'ramp_slope_deg': 12.0, 'ramp_length': 3.52847258210884, 'nodes': {'start': (3.0, 8.0, 0.0), 'shelf': (3.0, 12.5, 0.0), 'workbench': (7.0, 12.5, 0.0), 'parts_bin': (11.0, 12.5, 0.0), 'assembly_station': (11.0, 9.0, 0.0), 'stairs_bottom': (5.5, 4.0, 0.0), 'ramp_bottom': (3.7715274178911598, 1.5, 0.0), 'platform': (12.5, 4.0, 0.75)}}`
- model: nu=31, nq=38, ngeom=320

## Static node check

| node | base_z | foot clear | tilt° | contacts | COM in support | ok |
|---|---|---|---|---|---|---|
| start | 0.892 | -0.0000 | 0.00 | 4 | True | True |
| shelf | 0.892 | -0.0000 | 0.00 | 4 | True | True |
| workbench | 0.892 | -0.0000 | 0.00 | 4 | True | True |
| parts_bin | 0.892 | -0.0000 | 0.00 | 4 | True | True |
| assembly_station | 0.892 | -0.0000 | 0.00 | 4 | True | True |
| stairs_bottom | 0.892 | -0.0000 | 0.00 | 4 | True | True |
| ramp_bottom | 0.892 | -0.0000 | 0.00 | 4 | True | True |
| platform | 1.642 | -0.0000 | 0.00 | 4 | True | True |

## Route check

- clearance violations: []
- task issues: []

| task | nodes | length m |
|---|---|---|
| tour | start -> shelf -> workbench -> parts_bin -> assembly_station -> workbench -> start | 27.34 |
| parts_to_assembly | start -> shelf -> workbench -> assembly_station | 13.82 |
| bin_to_platform | start -> workbench -> parts_bin -> workbench -> start -> stairs_bottom -> platform | 31.76 |
| workbench_tool | start -> workbench | 6.02 |
| climb_stairs | start -> stairs_bottom -> platform -> stairs_bottom -> start | 23.43 |
| ramp_cycle | start -> ramp_bottom -> platform -> stairs_bottom -> start | 27.72 |

## PD hold (informational; not a balance controller)

| node | survived | fall t (s) | final z | final pitch° |
|---|---|---|---|---|
| start | False | 1.745 | 0.349 | 5.5 |

## Notes

- static/routes are the pass/fail gates; stand is informational.
- Walking/climbing needs the trained DWAQ policy; this module does not port it yet.
