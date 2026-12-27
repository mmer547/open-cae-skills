---
name: cae-execution-manager
description: OpenFOAMの格子生成・MPI・監視・再開とOpenCourant、CalculiX、Elmer、SU2の一括実行。 Plan, run and review supported CAE jobs with checkpoints and bounded recovery.
license: MIT
---

# CAE Execution Manager

Use the full repository on Linux. Read [the execution guide](../../EXECUTION.md) and select a matching example under examples/. Keep the original inputs and the run directory separate.

For OpenCourant use [the batch profile](../../EXECUTION.md#opencourant). Preview validates benchmark inputs. Set `OPENCOURANT_PATH` for execution. A job with `"halfway": true` can resume from its verified Engine checkpoint. This profile uses fixed ranks and does not change inputs on failure.

1. Identify the physical model, dimensional units, boundary conditions, expected quantities, acceptance limits, cell budget and available ranks. Confirm STL scale, reference area and flow direction. Reject unsupported physics. Do not infer a flow regime from a filename.
2. Write a JSON jobs list. Preview with `python skills/cae-execution-manager/scripts/run.py examples/batch.json runs/demo`. Preview resolves solver choices only. Treat cases, configs, runtime scripts and resume directories as trusted executable inputs.
3. Install packages only when requested. Use an isolated solver environment. For an authorized run add `--execute`. Monitor events.jsonl and solver logs. Stop on an invalid mesh, inconsistent checkpoint or exhausted recovery budget. Preserve failed attempts.
4. Use `--resume` for a matching manifest. To extend an OpenFOAM run, keep the original end and add extend. Verify the saved fields, solver version, rank count and time before relying on the result.
5. Read batch.json, failure.json if present, each state.json and the corresponding attempt's metrics and report. Report physical units, retries, mesh checks, actual final time, review flags and limits. Distinguish completion from demonstrated convergence. State any missing validation.

実計算を依頼された場合のみ実行してください。未指定の物性、乱流モデル、単位、判定値を例題から実案件へ転用しないでください。計算値と理論値を分け、検証範囲と未確認点を報告します。

## [Operations](../../OPERATIONS.md)

Use supervise.py for resource limits, --recover for verified rollback, cluster.py for Slurm or repartition, and layers.py for bounded SST mesh updates. Check the review status and distinguish regression values from measurements.
