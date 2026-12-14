# Render a studio publish with Flamenco

This pilot pairs Blender 5.3.0 with Flamenco 3.9.3 and its built-in **Simple Blender Render** job. The MCP server prepares the versioned Blender files. Flamenco runs and retries render work.

## Stage and submit

1. Verify the shot publish and its pinned assets. Use the exact shot revision listed in `publish.json`. Give workers a read-only copy of the complete `studio/` tree at a shared path, including `assets/`, `shots/`, and their version directories. Relative library links depend on that layout. Open the staged shot in Blender with auto-run disabled, and check the camera and all linked libraries before submission.
2. Set up Manager and Worker on a trusted test network. Set Manager's [shared storage path](https://flamenco.blender.org/usage/shared-storage/) to the worker-visible root, disable Shaman for this pilot, and point its `blender` variable at the worker's Blender 5.3.0 executable. Configure safe Blender arguments such as `-b -Y` to run in background with auto-run disabled. Use [Flamenco's setup and add-on instructions](https://flamenco.blender.org/usage/quickstart/).
3. Submit the exact published `shot.blend` from shared storage. Choose **Simple Blender Render** and a numbered image sequence. Allocate a new writable output directory per shot revision and render specification, outside the read-only publish tree. Keep that directory for retries of the same job. Pin the scene, frame range, engine, device, resolution, and format in the submission record. Keep EXR as the source of truth when preview generation is unavailable.
4. Save the published shot and dependency hashes before submission. Save a frame count, decoded output checks, and the same publish and dependency hashes afterward. Confirm the rendered frames directly, even when the scheduler reports the job complete.

## Recover an interrupted job

In Manager, inspect the failed task and its Blender log. Decode the existing output images and record their hashes. The built-in job skips existing files, so quarantine any truncated or invalid frame from the output directory before retry. Reuse only the same revision, render configuration, frame range, and output path.

When the **job** is failed, select the failed job and use **Requeue**. Manager retries its unfinished tasks and leaves completed tasks completed. Requeueing only a task can leave its failed parent job parked. Avoid requeueing an already completed job, which queues every task again. [Flamenco job and task statuses](https://flamenco.blender.org/usage/jobs-tasks-commands/) · [Simple Blender Render](https://flamenco.blender.org/usage/job-types/builtin/)

After retry, check the exact expected frame set, decode every frame, and compare earlier frame hashes and publish hashes against their recorded values. For supervisor acceptance, also check that the completed task's identity and status stayed fixed and the Worker log shows one execution for that task. Manager can refresh its update timestamp while recalculating progress.

## Exercise the recovery path

Use a disposable Manager, Worker, shared directory, published shot, and output path. Submit frames 1–6 in chunks of three. After the first chunk completes and frame 4 is written, interrupt only the Blender child executing the second chunk before frame 5 is written. Confirm Manager reports the interruption, frames 1–4 decode, and frames 5–6 are absent. Requeue the failed job and verify that frame 4 is skipped during the retry, the first chunk stays completed, and all six frames decode. Frame and publish hashes recorded before retry must match afterward.

## Recover from Worker or Manager loss

Use the same published tree and render output on every host. If mount paths differ, configure a Flamenco **two-way** variable for the share root, with the actual path on each platform. Apply it to both the source and output paths. Before sending a job, verify both hosts can open the shot and resolve its pinned library. Test cross-host reads and writes outside the publish tree. Confirm retained outputs by opening their expected filenames from the replacement host. A cached directory listing can lag behind reads of specific files. Keep the publish directory read-only for workers. Keep Manager's database and local storage on persistent storage local to Manager. Keep the database directory intact across restarts. [Flamenco variables](https://flamenco.blender.org/usage/variables/multi-platform/) · [Shared storage](https://flamenco.blender.org/usage/shared-storage/)

- **Worker and its Blender process are gone.** Keep the job active and leave a healthy replacement Worker online. Let Manager detect the loss and requeue the missing Worker’s active tasks. In Flamenco 3.9.3 the timeout checker starts after a five-minute startup grace and checks at one-minute intervals. For automatic Worker-loss requeue, give the worker timeout enough margin to be detected on an earlier scan than the task timeout. Manager checks task timeouts first and handles them differently. Before manually retrying, confirm the previous renderer has stopped and decode retained EXRs. A worker that only lost network access may still be writing to shared storage. [Timeout configuration](https://flamenco.blender.org/usage/manager-configuration/)
- **Manager is gone and the Worker still has an active task.** Leave that Worker running and keep its local state. Restore Manager at the same endpoint with its existing database and local storage. Give the Worker time to flush its queued task updates. Check whether the original task completes after reconnection before requeueing. Task reassignment can cause stale updates to be discarded. [Worker state](https://flamenco.blender.org/usage/worker-configuration/)

For either incident, compare the hashes of the completed EXRs and the published shot and asset files before and after recovery. Check task IDs and actual Worker launches to tell a retried task from a status refresh. Decode the full expected frame range before delivery.
